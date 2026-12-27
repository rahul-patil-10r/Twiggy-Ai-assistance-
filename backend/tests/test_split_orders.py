"""Tests for Multi-Restaurant Split Ordering (DB migration, REST API, Layer 1 guardrails)."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

from backend.app.database.db import get_db, init_db
from backend.app.database.models import Dish, Order, Restaurant
from backend.app.main import create_app
from backend.scripts.seed import seed_database


@pytest.fixture(scope="module")
def seeded_db_path(tmp_path_factory: pytest.TempPathFactory) -> Path:
    db_file = tmp_path_factory.mktemp("split") / "seeded.db"
    eng = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    init_db(eng)
    seed_database(target_engine=eng)
    eng.dispose()
    return db_file


@pytest.fixture()
def env(seeded_db_path: Path, tmp_path: Path):
    db_copy = tmp_path / "test_split.db"
    db_copy.write_bytes(seeded_db_path.read_bytes())

    test_engine = create_engine(
        f"sqlite:///{db_copy}", connect_args={"check_same_thread": False}
    )

    @event.listens_for(test_engine, "connect")
    def _fk(dbapi_conn, _rec):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False, expire_on_commit=False)

    def _override_get_db():
        db = TestSession()
        try:
            yield db
        finally:
            db.close()

    app = create_app()
    app.dependency_overrides[get_db] = _override_get_db

    with TestClient(app) as client:
        yield client, TestSession

    test_engine.dispose()


def _eval_headers(client: TestClient, diet: str = "nonveg", allergens=None, city: str = "Bengaluru"):
    res = client.post(
        "/api/eval/token",
        json={"diet": diet, "allergens": allergens or [], "city": city, "budget": 500},
    )
    assert res.status_code == 200
    return {"Authorization": f"Bearer {res.json()['token']}"}


def _find_two_open_restaurants_and_dishes(Session):
    with Session() as db:
        rests = db.scalars(
            select(Restaurant)
            .where(Restaurant.city == "Bengaluru", Restaurant.is_open.is_(True))
            .order_by(Restaurant.id)
        ).all()
        assert len(rests) >= 2
        r1, r2 = rests[0], rests[1]
        d1_candidates = db.scalars(
            select(Dish).where(Dish.restaurant_id == r1.id, Dish.veg_type == "veg").order_by(Dish.price)
        ).all()
        d2_candidates = db.scalars(
            select(Dish).where(Dish.restaurant_id == r2.id, Dish.veg_type == "veg").order_by(Dish.price.desc())
        ).all()
        d1 = next(d for d in d1_candidates if "peanut" not in (d.allergens or []))
        d2 = next(d for d in d2_candidates if "peanut" not in (d.allergens or []))
        return r1.id, d1.id, d1.price, r2.id, d2.id, d2.price


def test_split_cart_conflict_by_default_and_opt_in_flow(env):
    client, Session = env
    headers = _eval_headers(client, diet="veg")
    r1_id, d1_id, d1_price, r2_id, d2_id, d2_price = _find_two_open_restaurants_and_dishes(Session)

    # Add first dish normally
    res1 = client.post("/api/cart/items", headers=headers, json={"dish_id": d1_id, "quantity": 1})
    assert res1.status_code == 200

    # Default (allow_multi_restaurant=False) still raises RESTAURANT_CONFLICT with split hint
    conflict = client.post("/api/cart/items", headers=headers, json={"dish_id": d2_id, "quantity": 1})
    assert conflict.status_code == 409
    assert conflict.json()["code"] == "RESTAURANT_CONFLICT"
    assert conflict.json()["supports_split_cart"] is True

    # Opt-in creates second independent restaurant cart
    res2 = client.post(
        "/api/cart/items",
        headers=headers,
        json={"dish_id": d2_id, "quantity": 2, "allow_multi_restaurant": True},
    )
    assert res2.status_code == 200
    assert res2.json()["restaurant_id"] == r2_id

    all_carts = client.get("/api/cart/all", headers=headers)
    assert all_carts.status_code == 200
    mc = all_carts.json()
    assert mc["restaurant_count"] == 2
    assert mc["total_item_count"] == 3
    assert mc["combined_subtotal"] == d1_price + d2_price * 2
    assert mc["min_eta_minutes"] is not None
    assert mc["max_eta_minutes"] is not None

    # Updating quantity of d1 targets ONLY r1's cart
    patch_res = client.patch(f"/api/cart/items/{d1_id}", headers=headers, json={"quantity": 2})
    assert patch_res.status_code == 200
    assert patch_res.json()["restaurant_id"] == r1_id
    assert patch_res.json()["subtotal"] == d1_price * 2

    # Single preview without restaurant_id fails explicitly when multiple carts exist
    ambig = client.post("/api/orders/preview", headers=headers)
    assert ambig.status_code == 409
    assert ambig.json()["code"] == "MULTIPLE_CARTS_SPECIFY_RESTAURANT"

    # Split preview mints independent confirmation_ids per restaurant
    sp = client.post("/api/orders/split/preview", headers=headers)
    assert sp.status_code == 200
    sp_data = sp.json()
    assert sp_data["order_count"] == 2
    assert sp_data["combined_total"] == d1_price * 2 + d2_price * 2
    cids = [p["confirmation_id"] for p in sp_data["previews"]]
    assert len(set(cids)) == 2

    # Atomic split placement
    place = client.post(
        "/api/orders/split",
        headers=headers,
        json={
            "confirmations": [
                {"confirmation_id": p["confirmation_id"], "high_value_confirmed": True}
                for p in sp_data["previews"]
            ]
        },
    )
    assert place.status_code == 201
    placed = place.json()
    assert placed["order_count"] == 2
    assert placed["split_group_id"]
    assert all(o["split_group_id"] == placed["split_group_id"] for o in placed["orders"])
    assert placed["combined_total"] == d1_price * 2 + d2_price * 2

    # Both carts are now cleared
    after_carts = client.get("/api/cart/all", headers=headers).json()
    assert after_carts["restaurant_count"] == 0

    # Cancelling one split order leaves the other independent order PLACED
    oid1, oid2 = placed["orders"][0]["id"], placed["orders"][1]["id"]
    cancel1 = client.post(f"/api/orders/{oid1}/cancel", headers=headers)
    assert cancel1.status_code == 200
    assert cancel1.json()["status"] == "CANCELLED"
    track2 = client.get(f"/api/orders/{oid2}", headers=headers)
    assert track2.status_code == 200
    assert track2.json()["status"] == "PLACED"


def test_split_orders_atomic_rollback_on_high_value_unconfirmed(env):
    client, Session = env
    headers = _eval_headers(client, diet="nonveg")
    _r1_id, d1_id, _d1_price, _r2_id, d2_id, d2_price = _find_two_open_restaurants_and_dishes(Session)

    qty_high = max(1, (2001 // d2_price) + 1)
    assert d2_price * qty_high > 2000

    assert client.post("/api/cart/items", headers=headers, json={"dish_id": d1_id, "quantity": 1}).status_code == 200
    assert client.post(
        "/api/cart/items",
        headers=headers,
        json={"dish_id": d2_id, "quantity": qty_high, "allow_multi_restaurant": True},
    ).status_code == 200

    sp = client.post("/api/orders/split/preview", headers=headers).json()
    assert sp["any_requires_reconfirmation"] is True

    # Missing high_value_confirmed on the >₹2,000 order must fail atomically (ZERO orders created)
    fail = client.post(
        "/api/orders/split",
        headers=headers,
        json={
            "confirmations": [
                {"confirmation_id": p["confirmation_id"], "high_value_confirmed": False}
                for p in sp["previews"]
            ]
        },
    )
    assert fail.status_code == 409
    assert fail.json()["code"] == "RECONFIRMATION_REQUIRED"

    with Session() as db:
        assert len(db.scalars(select(Order)).all()) == 0
    assert client.get("/api/cart/all", headers=headers).json()["restaurant_count"] == 2

    # Now confirm only the high-value order -> both succeed cleanly
    ok = client.post(
        "/api/orders/split",
        headers=headers,
        json={
            "confirmations": [
                {
                    "confirmation_id": p["confirmation_id"],
                    "high_value_confirmed": p["requires_reconfirmation"],
                }
                for p in sp["previews"]
            ]
        },
    )
    assert ok.status_code == 201
    assert ok.json()["order_count"] == 2


def test_split_cart_guardrails_and_single_restaurant_clear(env):
    client, Session = env
    headers = _eval_headers(client, diet="veg", allergens=["peanut"])
    r1_id, d1_id, _p1, r2_id, d2_id, _p2 = _find_two_open_restaurants_and_dishes(Session)

    # Add two valid veg carts
    assert client.post("/api/cart/items", headers=headers, json={"dish_id": d1_id}).status_code == 200
    assert client.post(
        "/api/cart/items",
        headers=headers,
        json={"dish_id": d2_id, "allow_multi_restaurant": True},
    ).status_code == 200

    # Closed restaurant still blocked even with allow_multi_restaurant=True
    with Session() as db:
        closed_dish = db.scalars(
            select(Dish).join(Restaurant).where(Restaurant.is_open.is_(False))
        ).first()
        assert closed_dish is not None
        closed_dish_id = closed_dish.id
    blocked_closed = client.post(
        "/api/cart/items",
        headers=headers,
        json={"dish_id": closed_dish_id, "allow_multi_restaurant": True},
    )
    assert blocked_closed.status_code == 400
    assert blocked_closed.json()["code"] == "RESTAURANT_CLOSED"

    # Allergen dish still blocked even with allow_multi_restaurant=True
    with Session() as db:
        peanut_dish = db.scalars(
            select(Dish).join(Restaurant).where(Restaurant.is_open.is_(True), Dish.veg_type == "veg")
        ).all()
        target_peanut = next(d for d in peanut_dish if "peanut" in (d.allergens or []))
        peanut_dish_id = target_peanut.id
    blocked_allergen = client.post(
        "/api/cart/items",
        headers=headers,
        json={"dish_id": peanut_dish_id, "allow_multi_restaurant": True},
    )
    assert blocked_allergen.status_code == 400
    assert blocked_allergen.json()["code"] == "ALLERGEN_BLOCKED"

    # Clearing r1 leaves r2 untouched
    client.delete(f"/api/cart/{r1_id}", headers=headers)
    remaining = client.get("/api/cart/all", headers=headers).json()
    assert remaining["restaurant_count"] == 1
    assert remaining["carts"][0]["restaurant_id"] == r2_id


def test_split_cart_cross_user_isolation(env):
    client, Session = env
    h1 = _eval_headers(client, diet="nonveg")
    h2 = _eval_headers(client, diet="nonveg")
    _r1_id, d1_id, _p1, _r2_id, d2_id, _p2 = _find_two_open_restaurants_and_dishes(Session)

    client.post("/api/cart/items", headers=h1, json={"dish_id": d1_id})
    client.post("/api/cart/items", headers=h1, json={"dish_id": d2_id, "allow_multi_restaurant": True})
    sp = client.post("/api/orders/split/preview", headers=h1).json()

    hijack = client.post(
        "/api/orders/split",
        headers=h2,
        json={
            "confirmations": [
                {"confirmation_id": p["confirmation_id"], "high_value_confirmed": True}
                for p in sp["previews"]
            ]
        },
    )
    assert hijack.status_code == 403
    assert hijack.json()["code"] == "CONFIRMATION_USER_MISMATCH"


def test_sqlite_legacy_migration_preserves_cart_and_adds_split_group(tmp_path: Path):
    db_file = tmp_path / "legacy.db"
    conn = sqlite3.connect(db_file)
    conn.executescript(
        """
        CREATE TABLE users (
            id VARCHAR(36) PRIMARY KEY,
            email VARCHAR(255) UNIQUE,
            password_hash VARCHAR(255),
            is_eval_user BOOLEAN NOT NULL,
            created_at DATETIME NOT NULL
        );
        CREATE TABLE restaurants (
            id VARCHAR(10) PRIMARY KEY,
            name VARCHAR(160) NOT NULL,
            city VARCHAR(64) NOT NULL,
            cuisine VARCHAR(80) NOT NULL,
            description TEXT NOT NULL,
            lat FLOAT NOT NULL,
            lng FLOAT NOT NULL,
            rating FLOAT NOT NULL,
            open_hours VARCHAR(20) NOT NULL,
            is_open BOOLEAN NOT NULL,
            price_band INTEGER NOT NULL
        );
        CREATE TABLE carts (
            id VARCHAR(36) PRIMARY KEY,
            user_id VARCHAR(36) NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
            restaurant_id VARCHAR(10) REFERENCES restaurants(id),
            updated_at DATETIME NOT NULL
        );
        CREATE TABLE orders (
            id VARCHAR(36) PRIMARY KEY,
            user_id VARCHAR(36) NOT NULL REFERENCES users(id),
            restaurant_id VARCHAR(10) NOT NULL REFERENCES restaurants(id),
            confirmation_id VARCHAR(64) NOT NULL UNIQUE,
            status VARCHAR(24) NOT NULL,
            total_amount INTEGER NOT NULL,
            eta_minutes INTEGER NOT NULL,
            delivery_address TEXT NOT NULL,
            delivery_lat FLOAT NOT NULL,
            delivery_lng FLOAT NOT NULL,
            created_at DATETIME NOT NULL,
            status_updated_at DATETIME NOT NULL,
            cancelled_at DATETIME
        );
        INSERT INTO users VALUES ('u1', 'a@b.com', 'hash', 0, '2026-12-25 00:00:00');
        INSERT INTO restaurants VALUES ('R001', 'A', 'Bengaluru', 'South Indian', '', 12.9, 77.6, 4.5, '10:00-23:00', 1, 2);
        INSERT INTO restaurants VALUES ('R002', 'B', 'Bengaluru', 'Chaat', '', 12.9, 77.6, 4.4, '10:00-23:00', 1, 2);
        INSERT INTO carts VALUES ('c1', 'u1', 'R001', '2026-12-25 00:00:00');
        """
    )
    conn.commit()
    conn.close()

    eng = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    init_db(eng)
    # Run twice to verify idempotency
    init_db(eng)
    eng.dispose()

    conn = sqlite3.connect(db_file)
    cur = conn.cursor()
    # Existing row preserved
    cur.execute("SELECT id, user_id, restaurant_id FROM carts")
    assert cur.fetchall() == [("c1", "u1", "R001")]
    # Now inserting a second restaurant cart for the SAME user u1 must succeed
    cur.execute("INSERT INTO carts VALUES ('c2', 'u1', 'R002', '2026-12-25 00:05:00')")
    # Duplicate (user_id, restaurant_id) must still be rejected
    with pytest.raises(sqlite3.IntegrityError):
        cur.execute("INSERT INTO carts VALUES ('c3', 'u1', 'R002', '2026-12-25 00:06:00')")
    # orders.split_group_id column exists
    cur.execute("PRAGMA table_info('orders')")
    assert "split_group_id" in {row[1] for row in cur.fetchall()}
    conn.close()
