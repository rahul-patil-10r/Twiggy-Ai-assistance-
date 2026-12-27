"""Tests for Bonus features: Shared Group Cart Links and Weather-Based Suggestions."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

from backend.app.database.db import get_db, init_db
from backend.app.database.models import Dish, Restaurant
from backend.app.main import create_app
from backend.scripts.seed import seed_database


@pytest.fixture(scope="module")
def seeded_db_path(tmp_path_factory: pytest.TempPathFactory) -> Path:
    db_file = tmp_path_factory.mktemp("bonus") / "seeded.db"
    eng = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    init_db(eng)
    seed_database(target_engine=eng)
    eng.dispose()
    return db_file


@pytest.fixture()
def env(seeded_db_path: Path, tmp_path: Path):
    db_copy = tmp_path / "test_bonus.db"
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


def _eval_headers(client: TestClient, diet: str = "nonveg", allergens=None, city: str = "Bengaluru", budget: int | None = None):
    payload = {"diet": diet, "allergens": allergens or [], "city": city}
    if budget is not None:
        payload["budget"] = budget
    res = client.post("/api/eval/token", json=payload)
    assert res.status_code == 200
    return {"Authorization": f"Bearer {res.json()['token']}"}


def test_shared_group_order_lifecycle_safety_and_permissions(env):
    client, Session = env
    host_h = _eval_headers(client, diet="nonveg")
    guest_h = _eval_headers(client, diet="veg", allergens=["peanut"])

    with Session() as db:
        rest = db.scalars(
            select(Restaurant).where(Restaurant.city == "Bengaluru", Restaurant.is_open.is_(True)).order_by(Restaurant.id)
        ).first()
        other_rest = db.scalars(
            select(Restaurant).where(Restaurant.city == "Bengaluru", Restaurant.is_open.is_(True), Restaurant.id != rest.id)
        ).first()
        dishes = db.scalars(select(Dish).where(Dish.restaurant_id == rest.id)).all()
        safe_veg = next(d for d in dishes if d.veg_type == "veg" and not d.allergens)
        unsafe_nonveg = next((d for d in dishes if d.veg_type != "veg"), None)
        other_dish = db.scalars(select(Dish).where(Dish.restaurant_id == other_rest.id)).first()
        rest_id = rest.id
        safe_veg_id, safe_veg_price = safe_veg.id, safe_veg.price
        unsafe_id = unsafe_nonveg.id if unsafe_nonveg else None
        other_dish_id = other_dish.id

    # Host creates shareable group order
    created = client.post(
        "/api/groups",
        headers=host_h,
        json={"restaurant_id": rest_id, "title": "Friday Team Lunch"},
    )
    assert created.status_code == 201
    code = created.json()["code"]
    assert created.json()["share_path"] == f"/?group={code}"

    # Host adds safe dish
    g1 = client.post(
        f"/api/groups/{code}/items",
        headers=host_h,
        json={"dish_id": safe_veg_id, "quantity": 1},
    )
    assert g1.status_code == 200
    host_item_id = g1.json()["items"][0]["id"]

    # Guest joins via code and sees group
    joined = client.get(f"/api/groups/{code}", headers=guest_h)
    assert joined.status_code == 200
    assert joined.json()["is_host"] is False

    # Guest cannot add dish from a different restaurant
    conflict = client.post(
        f"/api/groups/{code}/items",
        headers=guest_h,
        json={"dish_id": other_dish_id, "quantity": 1},
    )
    assert conflict.status_code == 409
    assert conflict.json()["code"] == "RESTAURANT_CONFLICT"

    # Guest's own diet is enforced when adding to shared group
    if unsafe_id:
        blocked = client.post(
            f"/api/groups/{code}/items",
            headers=guest_h,
            json={"dish_id": unsafe_id, "quantity": 1},
        )
        assert blocked.status_code == 400
        assert blocked.json()["code"] in ("DIET_BLOCKED", "DIET_VIOLATION", "ALLERGEN_BLOCKED")

    # Guest adds safe veg item
    g2 = client.post(
        f"/api/groups/{code}/items",
        headers=guest_h,
        json={"dish_id": safe_veg_id, "quantity": 2},
    )
    assert g2.status_code == 200
    assert g2.json()["combined_total"] == safe_veg_price * 3
    assert len(g2.json()["member_splits"]) == 2

    # Guest cannot remove host's item or check out
    assert client.delete(f"/api/groups/{code}/items/{host_item_id}", headers=guest_h).status_code == 403
    assert client.post(f"/api/groups/{code}/checkout", headers=guest_h, json={}).status_code == 403

    # Host checks out group order
    done = client.post(
        f"/api/groups/{code}/checkout",
        headers=host_h,
        json={"high_value_confirmed": True},
    )
    assert done.status_code == 200
    assert done.json()["status"] == "ORDERED"
    assert done.json()["order_id"] is not None

    # Adding after checkout is rejected
    after = client.post(
        f"/api/groups/{code}/items",
        headers=guest_h,
        json={"dish_id": safe_veg_id, "quantity": 1},
    )
    assert after.status_code == 409
    assert after.json()["code"] == "GROUP_CLOSED"


def test_weather_suggestions_respect_diet_allergens_and_budget(env):
    client, _Session = env
    headers = _eval_headers(client, diet="jain", allergens=["peanut", "dairy"], city="Bengaluru", budget=400)

    for cond in ("auto", "rainy", "hot", "cold", "pleasant"):
        res = client.get(f"/api/suggestions/weather?condition={cond}&city=Bengaluru&limit=6", headers=headers)
        assert res.status_code == 200
        data = res.json()
        assert data["city"] == "Bengaluru"
        assert data["condition"] in ("rainy", "hot", "cold", "pleasant")
        for s in data["suggestions"]:
            assert s["veg_type"] == "veg"
            assert s["jain_friendly"] is True
            assert "peanut" not in s["allergens"]
            assert "dairy" not in s["allergens"]
            assert s["price"] <= 400
