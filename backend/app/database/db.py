"""SQLAlchemy 2.0 sync database engine, session factory, and declarative Base."""

from __future__ import annotations

from collections.abc import Generator

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from backend.app.config import PROJECT_ROOT, settings


def _normalize_database_url(url: str) -> str:
    """Resolve relative sqlite paths and normalize Postgres URLs for psycopg3."""
    if url.startswith("sqlite:///./"):
        rel = url.removeprefix("sqlite:///./")
        return f"sqlite:///{PROJECT_ROOT / rel}"
    # Neon / Railway / Heroku expose postgres:// or postgresql:// — use psycopg3 driver
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url.removeprefix("postgres://")
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url.removeprefix("postgresql://")
    return url


DATABASE_URL = _normalize_database_url(settings.database_url)
IS_SQLITE = DATABASE_URL.startswith("sqlite")

engine_kwargs: dict = {"pool_pre_ping": True}
if IS_SQLITE:
    engine_kwargs["connect_args"] = {"check_same_thread": False}

engine: Engine = create_engine(DATABASE_URL, **engine_kwargs)


@event.listens_for(engine, "connect")
def _set_sqlite_pragmas(dbapi_connection, _connection_record) -> None:
    if IS_SQLITE:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


class Base(DeclarativeBase):
    """Base class for all SQLAlchemy ORM models."""


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a scoped DB session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _run_sqlite_split_cart_migrations(target_engine: Engine) -> None:
    """Idempotently migrate existing SQLite DBs to multi-restaurant split carts."""
    with target_engine.connect() as conn:
        raw_conn = conn.connection
        cursor = raw_conn.cursor()

        # 1. Rebuild `carts` if it still has a single-column UNIQUE(user_id) constraint
        cursor.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='carts'")
        row = cursor.fetchone()
        if row and row[0]:
            ddl = row[0]
            has_user_only_unique = "uq_carts_user_restaurant" not in ddl and (
                "UNIQUE (user_id)" in ddl or "UNIQUE(user_id)" in ddl or "user_id VARCHAR(36) NOT NULL UNIQUE" in ddl
            )
            if not has_user_only_unique and "uq_carts_user_restaurant" not in ddl:
                cursor.execute("PRAGMA index_list('carts')")
                for idx in cursor.fetchall():
                    # idx: (seq, name, unique, origin, partial)
                    if idx[2] == 1:
                        cursor.execute(f"PRAGMA index_info('{idx[1]}')")
                        cols = [c[2] for c in cursor.fetchall()]
                        if cols == ["user_id"]:
                            has_user_only_unique = True
                            break

            if has_user_only_unique:
                cursor.execute("PRAGMA foreign_keys=OFF")
                try:
                    cursor.execute(
                        """
                        CREATE TABLE carts_new (
                            id VARCHAR(36) NOT NULL PRIMARY KEY,
                            user_id VARCHAR(36) NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                            restaurant_id VARCHAR(10) REFERENCES restaurants(id),
                            updated_at DATETIME NOT NULL,
                            CONSTRAINT uq_carts_user_restaurant UNIQUE (user_id, restaurant_id)
                        )
                        """
                    )
                    cursor.execute(
                        """
                        INSERT INTO carts_new (id, user_id, restaurant_id, updated_at)
                        SELECT id, user_id, restaurant_id, updated_at FROM carts
                        """
                    )
                    cursor.execute("DROP TABLE carts")
                    cursor.execute("ALTER TABLE carts_new RENAME TO carts")
                    cursor.execute("CREATE INDEX IF NOT EXISTS ix_carts_user_id ON carts (user_id)")
                    raw_conn.commit()
                except Exception:
                    raw_conn.rollback()
                    raise
                finally:
                    cursor.execute("PRAGMA foreign_keys=ON")

        # 2. Add `split_group_id` column on `orders` if missing
        cursor.execute("PRAGMA table_info('orders')")
        order_cols = {c[1] for c in cursor.fetchall()}
        if order_cols and "split_group_id" not in order_cols:
            cursor.execute("ALTER TABLE orders ADD COLUMN split_group_id VARCHAR(36)")
            cursor.execute(
                "CREATE INDEX IF NOT EXISTS ix_orders_split_group_id ON orders (split_group_id)"
            )
            raw_conn.commit()

        # 3. Add & backfill `image_url` column on `dishes` if missing
        cursor.execute("PRAGMA table_info('dishes')")
        dish_cols = {c[1] for c in cursor.fetchall()}
        if dish_cols and "image_url" not in dish_cols:
            from backend.app.utils.dish_images import resolve_dish_image_url

            cursor.execute("ALTER TABLE dishes ADD COLUMN image_url VARCHAR(255)")
            cursor.execute("SELECT id, name FROM dishes")
            rows = cursor.fetchall()
            cursor.executemany(
                "UPDATE dishes SET image_url = ? WHERE id = ?",
                [(resolve_dish_image_url(name), did) for did, name in rows],
            )
            raw_conn.commit()

        cursor.close()


def init_db(target_engine: Engine | None = None) -> None:
    """Create all tables defined on Base.metadata and apply lightweight migrations."""
    from backend.app.database import models  # noqa: F401 — ensure models are registered

    eng = target_engine or engine
    Base.metadata.create_all(bind=eng)
    if eng.dialect.name == "sqlite":
        _run_sqlite_split_cart_migrations(eng)
