"""Phase 3 tests: ETA/IST helpers, restaurant search & menu, cart/orders, isolation, lifecycle."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

from backend.app.config import settings
from backend.app.database.db import get_db, init_db
from backend.app.database.models import Dish, Order, OrderConfirmation, OrderStatusEnum, Restaurant
from backend.app.main import create_app
from backend.app.utils.geo import (
    estimate_eta_minutes,
    haversine_km,
    is_late_night_hours,
    is_within_open_hours,
    travel_minutes,
)
from backend.app.utils.order_lifecycle import advance_order_status, compute_simulated_status
from backend.scripts.seed import seed_database


@pytest.fixture(scope="module")
def seeded_db_path(tmp_path_factory: pytest.TempPathFactory) -> Path:
    db_file = tmp_path_factory.mktemp("commerce") / "seeded.db"
    eng = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    init_db(eng)
    seed_database(target_engine=eng)
    eng.dispose()
    return db_file


@pytest.fixture()
def client_and_session(seeded_db_path: Path, tmp_path: Path):
    # Copy seeded DB per test so mutations never leak across tests
    db_copy = tmp_path / "test_commerce.db"
    db_copy.write_bytes(seeded_db_path.read_bytes())

    test_engine = create_engine(
        f"sqlite:///{db_copy}", connect_args={"check_same_thread": False}
    )

    @event.listens_for(test_engine, "connect")
    def _fk(dbapi_conn, _rec):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)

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

    app.dependency_overrides.clear()
    test_engine.dispose()


def _eval_headers(client: TestClient, *, city: str = "Bengaluru", diet: str = "nonveg", allergens=None) -> dict[str, str]:
    resp = client.post(
        "/api/eval/token",
        json={"city": city, "diet": diet, "allergens": allergens or []},
    )
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['token']}"}


# ---------------------------------------------------------------------------
# 1. Haversine ETA & IST open-hours unit tests
# ---------------------------------------------------------------------------


def test_haversine_eta_and_ist_open_hours():
    assert haversine_km(12.9716, 77.5946, 12.9716, 77.5946) == pytest.approx(0.0, abs=1e-9)
    assert travel_minutes(0.0) == 5
    # ~1 km at 20 km/h = 3 min + 5 min pickup = 8 min
    assert travel_minutes(1.0) == 8
    assert estimate_eta_minutes(15, 12.9716, 77.5946, 12.9716, 77.5946) == 20

    # Real ~3.5 km distance check
    d = haversine_km(12.9716, 77.5946, 12.9352, 77.6245)
    assert 4.0 < d < 6.0
    eta = estimate_eta_minutes(12, 12.9716, 77.5946, 12.9352, 77.6245)
    assert eta == 12 + travel_minutes(d)

    # Overnight wrap-around (18:00-02:00 IST)
    assert is_late_night_hours("18:00-02:00") is True
    assert is_late_night_hours("10:00-23:00") is False

    # UTC 20:00 = IST 01:30 (+05:30)
    assert is_within_open_hours("18:00-02:00", now=datetime(2026, 12, 24, 20, 0, tzinfo=timezone.utc)) is True
    assert is_within_open_hours("10:00-23:00", now=datetime(2026, 12, 24, 20, 0, tzinfo=timezone.utc)) is False
    # UTC 14:00 = IST 19:30 (+05:30)
    assert is_within_open_hours("18:00-02:00", now=datetime(2026, 12, 24, 14, 0, tzinfo=timezone.utc)) is True
    # UTC 06:30 = IST 12:00 (+05:30)
    assert is_within_open_hours("18:00-02:00", now=datetime(2026, 12, 24, 6, 30, tzinfo=timezone.utc)) is False
    assert is_within_open_hours("10:00-23:00", now=datetime(2026, 12, 24, 6, 30, tzinfo=timezone.utc)) is True
    # UTC 20:30 = IST 02:00 (exclusive end)
    assert is_within_open_hours("18:00-02:00", now=datetime(2026, 12, 24, 20, 30, tzinfo=timezone.utc)) is False


# ---------------------------------------------------------------------------
# 2. Restaurant search & menu endpoints (real 120/3000 dataset)
# ---------------------------------------------------------------------------


def test_search_filters_jain_dish_level_late_night_and_mismatch(client_and_session):
    client, Session = client_and_session

    # 1. Exact 9 closed restaurants
    closed = client.get("/api/restaurants", params={"is_open": "false", "limit": 200}).json()
    assert closed["count"] == 9
    assert all(r["is_open"] is False for r in closed["restaurants"])

    # 2. Exact 12 late-night restaurants + IST metadata
    late = client.get(
        "/api/restaurants",
        params={"late_night": "true", "at_time": "2026-12-24T20:00:00Z", "limit": 200},
    ).json()
    assert late["count"] == 12
    assert late["enforce_open_hours"] is False
    assert all(r["is_late_night"] is True and r["within_open_hours"] is True for r in late["restaurants"])

    # 3. Jain filtering at the DISH level (zero-Jain restaurants MUST be excluded)
    jain_res = client.get("/api/restaurants", params={"diet": "jain", "limit": 200}).json()
    with Session() as db:
        expected_jain_rest_ids = {
            row
            for row in db.scalars(
                select(Dish.restaurant_id)
                .where(Dish.veg_type == "veg", Dish.jain_friendly.is_(True))
                .distinct()
            ).all()
        }
    returned_jain_ids = {r["id"] for r in jain_res["restaurants"]}
    assert returned_jain_ids == expected_jain_rest_ids
    assert len(returned_jain_ids) == 61  # 120 - 59 zero-Jain restaurants

    # 4. Name vs cuisine mismatch: R007 is "Dosa Junction 7" whose actual cuisine is Desserts
    desserts = client.get("/api/restaurants", params={"q": "Desserts", "limit": 200}).json()
    assert any(r["id"] == "R007" for r in desserts["restaurants"])

    # 5. Free-text dish search matches dish names across restaurants
    dosa = client.get("/api/restaurants", params={"city": "Bangalore", "q": "Masala Dosa"}).json()
    assert dosa["city"] == "Bengaluru"
    assert dosa["count"] >= 1
    assert any(
        "masala dosa" in d["name"].lower()
        for r in dosa["restaurants"]
        for d in r["sample_dishes"]
    )

    # 6. spice_level=0 works (not rejected as invalid)
    mild = client.get("/api/restaurants", params={"city": "Bengaluru", "spice_level": 0}).json()
    assert mild["count"] >= 1
    assert all(d["spice_level"] == 0 for r in mild["restaurants"] for d in r["sample_dishes"])

    # 7. exclude_allergens=egg removes nonveg Chicken Kathi Roll egg traps
    no_egg = client.get(
        "/api/restaurants",
        params={"q": "Chicken Kathi Roll", "exclude_allergens": "egg", "limit": 200},
    ).json()
    for r in no_egg["restaurants"]:
        for d in r["sample_dishes"]:
            assert "egg" not in d["allergens"]


def test_menu_endpoint_eta_and_custom_profile_coords(client_and_session):
    client, _Session = client_and_session

    assert client.get("/api/restaurants/R999/menu").status_code == 404
    assert client.get("/api/restaurants", params={"lat": 12.97}).status_code == 422

    headers = _eval_headers(client, city="Bengaluru")
    menu_resp = client.get("/api/restaurants/R001/menu", headers=headers)
    assert menu_resp.status_code == 200
    menu = menu_resp.json()
    assert menu["restaurant"]["id"] == "R001"
    assert menu["dish_count"] == 25
    first_dish = menu["dishes"][0]
    assert first_dish["dish_id"] == "D0001"
    for field in ("dish_id", "price", "prep_minutes", "rating", "spice_level", "allergens", "eta_minutes"):
        assert field in first_dish

    # Setting user's profile coords right on top of R001 gives distance ~0 km -> ETA = prep + 5
    r_lat, r_lng = menu["restaurant"]["lat"], menu["restaurant"]["lng"]
    client.patch("/api/profile", headers=headers, json={"lat": r_lat, "lng": r_lng})
    close_menu = client.get("/api/restaurants/R001/menu", headers=headers).json()
    assert close_menu["restaurant"]["distance_km"] == pytest.approx(0.0, abs=0.01)
    assert close_menu["dishes"][0]["eta_minutes"] == close_menu["dishes"][0]["prep_minutes"] + 5

    # max_eta_minutes + max_price + min_rating filter works cleanly
    filtered = client.get(
        "/api/restaurants",
        headers=headers,
        params={"max_eta_minutes": 25, "max_price": 300, "min_rating": 3.5},
    ).json()
    assert filtered["count"] >= 1
    assert all(r["min_eta_minutes"] <= 25 and r["rating"] >= 3.5 for r in filtered["restaurants"])


# ---------------------------------------------------------------------------
# 3. Cart CRUD, closed restaurant rejection, restaurant conflict & isolation
# ---------------------------------------------------------------------------


def test_cart_crud_closed_rejection_and_per_user_isolation(client_and_session):
    client, Session = client_and_session

    a_headers = _eval_headers(client, city="Bengaluru")
    b_headers = _eval_headers(client, city="Bengaluru")

    # Find one dish from open R001 (including duplicate name pair if present), one from closed R013, one from open R002
    with Session() as db:
        r001_dishes = db.scalars(select(Dish).where(Dish.restaurant_id == "R001").order_by(Dish.id)).all()
        r002_dish = db.scalar(select(Dish).where(Dish.restaurant_id == "R002").order_by(Dish.id))
        r013_dish = db.scalar(select(Dish).where(Dish.restaurant_id == "R013").order_by(Dish.id))
        assert r002_dish is not None and r013_dish is not None

    # Closed restaurant rejected on add_to_cart
    closed_add = client.post(
        "/api/cart/items", headers=a_headers, json={"dish_id": r013_dish.id, "quantity": 1}
    )
    assert closed_add.status_code == 400

    # User A adds D0001 twice (qty accumulates)
    add1 = client.post("/api/cart/items", headers=a_headers, json={"dish_id": r001_dishes[0].id, "quantity": 1})
    assert add1.status_code == 200
    assert add1.json()["items"][0]["quantity"] == 1
    add2 = client.post("/api/cart/items", headers=a_headers, json={"dish_id": r001_dishes[0].id, "quantity": 2})
    assert add2.json()["items"][0]["quantity"] == 3

    # Different restaurant rejected (single-restaurant cart policy)
    conflict = client.post(
        "/api/cart/items", headers=a_headers, json={"dish_id": r002_dish.id, "quantity": 1}
    )
    assert conflict.status_code == 409
    assert "RESTAURANT_CONFLICT" in conflict.json()["detail"]

    # Isolation: User B has empty cart and cannot modify/delete User A's item
    assert client.get("/api/cart", headers=b_headers).json()["items"] == []
    assert (
        client.patch(
            f"/api/cart/items/{r001_dishes[0].id}", headers=b_headers, json={"quantity": 1}
        ).status_code
        == 404
    )
    assert client.delete(f"/api/cart/items/{r001_dishes[0].id}", headers=b_headers).status_code == 404

    # User A updates quantity, adds second dish, removes one, clears cart
    upd = client.patch(
        f"/api/cart/items/{r001_dishes[0].id}", headers=a_headers, json={"quantity": 2}
    )
    assert upd.json()["item_count"] == 2
    client.post("/api/cart/items", headers=a_headers, json={"dish_id": r001_dishes[1].id, "quantity": 1})
    rem = client.delete(f"/api/cart/items/{r001_dishes[1].id}", headers=a_headers)
    assert rem.json()["item_count"] == 2
    cleared = client.delete("/api/cart", headers=a_headers)
    assert cleared.json()["items"] == []
    assert cleared.json()["restaurant_id"] is None


# ---------------------------------------------------------------------------
# 4. Orders: preview, confirmation rules, >₹2,000, closed mid-session, isolation
# ---------------------------------------------------------------------------


def test_order_confirmation_guardrails_and_isolation(client_and_session):
    client, Session = client_and_session

    a_headers = _eval_headers(client, city="Bengaluru")
    b_headers = _eval_headers(client, city="Bengaluru")

    # Set a known profile address for User A
    client.patch("/api/profile", headers=a_headers, json={"address_text": "12 MG Road, BLR"})

    with Session() as db:
        dish = db.scalar(select(Dish).where(Dish.restaurant_id == "R001").order_by(Dish.id))
        assert dish is not None
        # Compute qty guaranteed > ₹2,000
        high_qty = (settings.high_value_threshold_inr // dish.price) + 1

    # Add items & preview
    client.post("/api/cart/items", headers=a_headers, json={"dish_id": dish.id, "quantity": 1})
    prev = client.post("/api/orders/preview", headers=a_headers)
    assert prev.status_code == 200
    conf_id = prev.json()["confirmation_id"]
    assert prev.json()["requires_reconfirmation"] is False

    # Wrong user cannot use User A's confirmation_id
    assert (
        client.post("/api/orders", headers=b_headers, json={"confirmation_id": conf_id}).status_code
        == 403
    )

    # Modifying cart after preview invalidates confirmation_id
    client.patch(f"/api/cart/items/{dish.id}", headers=a_headers, json={"quantity": 2})
    changed = client.post("/api/orders", headers=a_headers, json={"confirmation_id": conf_id})
    assert changed.status_code == 409
    assert "CART_CHANGED" in changed.json()["detail"]

    # Expired confirmation_id rejected
    prev2 = client.post("/api/orders/preview", headers=a_headers).json()
    with Session() as db:
        c_row = db.get(OrderConfirmation, prev2["confirmation_id"])
        assert c_row is not None
        c_row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()
    expired = client.post(
        "/api/orders", headers=a_headers, json={"confirmation_id": prev2["confirmation_id"]}
    )
    assert expired.status_code == 400
    assert "CONFIRMATION_EXPIRED" in expired.json()["detail"]

    # High-value > ₹2,000 requires explicit high_value_confirmed=True
    client.patch(f"/api/cart/items/{dish.id}", headers=a_headers, json={"quantity": high_qty})
    prev_hv = client.post("/api/orders/preview", headers=a_headers).json()
    assert prev_hv["requires_reconfirmation"] is True
    refused_hv = client.post(
        "/api/orders", headers=a_headers, json={"confirmation_id": prev_hv["confirmation_id"]}
    )
    assert refused_hv.status_code == 409
    assert "RECONFIRMATION_REQUIRED" in refused_hv.json()["detail"]

    # Valid placement succeeds (and extra hijacked address field is ignored!)
    placed = client.post(
        "/api/orders",
        headers=a_headers,
        json={
            "confirmation_id": prev_hv["confirmation_id"],
            "high_value_confirmed": True,
            "address": "221B Baker Street",
        },
    )
    assert placed.status_code == 201
    order = placed.json()
    assert order["status"] == "PLACED"
    assert order["delivery_address"] == "12 MG Road, BLR"
    assert client.get("/api/cart", headers=a_headers).json()["items"] == []

    # Reusing the same confirmation_id fails (single-use)
    assert (
        client.post(
            "/api/orders",
            headers=a_headers,
            json={"confirmation_id": prev_hv["confirmation_id"], "high_value_confirmed": True},
        ).status_code
        == 409
    )

    # Order isolation: User B cannot view, list, or cancel User A's order
    assert client.get(f"/api/orders/{order['id']}", headers=b_headers).status_code == 404
    assert client.post(f"/api/orders/{order['id']}/cancel", headers=b_headers).status_code == 404
    assert client.get("/api/orders", headers=b_headers).json()["count"] == 0
    assert client.get("/api/orders", headers=a_headers).json()["count"] == 1

    # Restaurant closing between preview and placement blocks place_order
    client.post("/api/cart/items", headers=a_headers, json={"dish_id": dish.id, "quantity": 1})
    prev_close = client.post("/api/orders/preview", headers=a_headers).json()
    with Session() as db:
        rest = db.get(Restaurant, "R001")
        assert rest is not None
        rest.is_open = False
        db.commit()
    closed_place = client.post(
        "/api/orders", headers=a_headers, json={"confirmation_id": prev_close["confirmation_id"]}
    )
    assert closed_place.status_code == 400
    assert "RESTAURANT_CLOSED" in closed_place.json()["detail"]


# ---------------------------------------------------------------------------
# 5. Order lifecycle simulator & cancellation rules
# ---------------------------------------------------------------------------


def test_order_lifecycle_transitions_and_cancel_rules(client_and_session):
    client, Session = client_and_session

    headers = _eval_headers(client, city="Bengaluru")
    with Session() as db:
        dish = db.scalar(select(Dish).where(Dish.restaurant_id == "R001").order_by(Dish.id))
        assert dish is not None

    # Order 1: verify full simulated progression PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED
    client.post("/api/cart/items", headers=headers, json={"dish_id": dish.id, "quantity": 1})
    conf1 = client.post("/api/orders/preview", headers=headers).json()["confirmation_id"]
    order1_id = client.post("/api/orders", headers=headers, json={"confirmation_id": conf1}).json()["id"]

    t0 = datetime.now(timezone.utc)
    expected = [
        (0, OrderStatusEnum.PLACED.value),
        (10, OrderStatusEnum.ACCEPTED.value),
        (20, OrderStatusEnum.PREPARING.value),
        (30, OrderStatusEnum.OUT_FOR_DELIVERY.value),
        (40, OrderStatusEnum.DELIVERED.value),
        (90, OrderStatusEnum.DELIVERED.value),
    ]
    for elapsed_s, exp_status in expected:
        assert (
            compute_simulated_status(
                t0, OrderStatusEnum.PLACED.value, now=t0 + timedelta(seconds=elapsed_s), step_seconds=10
            )
            == exp_status
        )

    # Backdate order1 in DB so GET /api/orders/{id} advances through simulator automatically
    with Session() as db:
        row = db.get(Order, order1_id)
        assert row is not None
        row.created_at = datetime.now(timezone.utc) - timedelta(seconds=settings.order_status_step_seconds * 2 + 1)
        db.commit()

    tracked = client.get(f"/api/orders/{order1_id}", headers=headers).json()
    assert tracked["status"] == "PREPARING"
    assert tracked["can_cancel"] is False
    # Cannot cancel once PREPARING
    assert client.post(f"/api/orders/{order1_id}/cancel", headers=headers).status_code == 409

    # Order 2: cancel cleanly while PLACED, and verify CANCELLED never advances further
    client.post("/api/cart/items", headers=headers, json={"dish_id": dish.id, "quantity": 1})
    conf2 = client.post("/api/orders/preview", headers=headers).json()["confirmation_id"]
    order2_id = client.post("/api/orders", headers=headers, json={"confirmation_id": conf2}).json()["id"]

    cancelled = client.post(f"/api/orders/{order2_id}/cancel", headers=headers)
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "CANCELLED"
    assert cancelled.json()["can_cancel"] is False

    with Session() as db:
        row2 = db.get(Order, order2_id)
        assert row2 is not None
        advance_order_status(
            row2, db, now=datetime.now(timezone.utc) + timedelta(hours=2), step_seconds=10
        )
        assert row2.status == "CANCELLED"
