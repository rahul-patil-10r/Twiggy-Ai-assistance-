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


def init_db(target_engine: Engine | None = None) -> None:
    """Create all tables defined on Base.metadata (idempotent)."""
    from backend.app.database import models  # noqa: F401 — ensure models are registered

    Base.metadata.create_all(bind=target_engine or engine)
