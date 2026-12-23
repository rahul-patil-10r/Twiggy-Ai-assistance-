"""Phase 3 (Milestone 3.2) tests: POST /api/eval/token contract."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from backend.app.database.db import get_db, init_db
from backend.app.database.models import Restaurant, User
from backend.app.main import create_app


def _seed_cities(session) -> None:
    session.add_all(
        [
            Restaurant(
                id="R001",
                name="Test BLR 1",
                city="Bengaluru",
                cuisine="South Indian",
                description="",
                lat=12.97,
                lng=77.59,
                rating=4.3,
                open_hours="10:00-23:00",
                is_open=True,
                price_band=2,
            ),
            Restaurant(
                id="R002",
                name="Test BLR 2",
                city="Bengaluru",
                cuisine="North Indian",
                description="",
                lat=12.95,
                lng=77.61,
                rating=4.1,
                open_hours="10:00-23:00",
                is_open=True,
                price_band=2,
            ),
            Restaurant(
                id="R003",
                name="Test MUM 1",
                city="Mumbai",
                cuisine="Street Food",
                description="",
                lat=19.06,
                lng=72.88,
                rating=4.4,
                open_hours="18:00-02:00",
                is_open=True,
                price_band=1,
            ),
        ]
    )
    session.commit()


@pytest.fixture()
def client_and_session(tmp_path: Path):
    db_file = tmp_path / "test_eval.db"
    test_engine = create_engine(
        f"sqlite:///{db_file}", connect_args={"check_same_thread": False}
    )

    @event.listens_for(test_engine, "connect")
    def _fk(dbapi_conn, _rec):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    init_db(test_engine)
    TestSession = sessionmaker(bind=test_engine, autoflush=False, autocommit=False)
    seed_session = TestSession()
    _seed_cities(seed_session)
    seed_session.close()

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


def test_eval_token_full_payload_and_profile_works_with_bearer(client_and_session):
    client, Session = client_and_session

    resp = client.post(
        "/api/eval/token",
        json={
            "diet": "Jain",
            "allergens": ["Peanuts", "groundnuts", "soy"],
            "city": "Bangalore",
            "budget": 500,
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert list(body.keys()) == ["token"]
    token = body["token"]
    assert isinstance(token, str) and len(token) > 20

    prof_resp = client.get("/api/profile", headers={"Authorization": f"Bearer {token}"})
    assert prof_resp.status_code == 200
    profile = prof_resp.json()
    assert profile["diet"] == "jain"
    assert profile["allergens"] == ["peanut", "soy"]
    assert profile["city"] == "Bengaluru"
    assert profile["default_budget"] == 500
    assert profile["lat"] == pytest.approx(12.96, abs=1e-6)
    assert profile["lng"] == pytest.approx(77.60, abs=1e-6)

    with Session() as db:
        user = db.get(User, profile["user_id"])
        assert user is not None
        assert user.is_eval_user is True
        assert user.email is None
        assert user.password_hash is None


def test_eval_token_handles_omitted_empty_and_null_allergens_and_budget(client_and_session):
    client, _Session = client_and_session

    for payload in (
        {"diet": "veg", "city": "Mumbai"},
        {"diet": "eggetarian", "allergens": [], "city": "bombay", "budget": None},
        {"diet": "nonveg", "allergens": None, "city": "Mumbai"},
    ):
        resp = client.post("/api/eval/token", json=payload)
        assert resp.status_code == 200, resp.text
        token = resp.json()["token"]
        prof = client.get("/api/profile", headers={"Authorization": f"Bearer {token}"}).json()
        assert prof["allergens"] == []
        assert prof["default_budget"] is None
        assert prof["city"] == "Mumbai"
        assert prof["lat"] == pytest.approx(19.06, abs=1e-6)
        assert prof["lng"] == pytest.approx(72.88, abs=1e-6)


def test_eval_token_creates_distinct_isolated_users_each_call(client_and_session):
    client, _Session = client_and_session

    payload = {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 400}
    t1 = client.post("/api/eval/token", json=payload).json()["token"]
    t2 = client.post("/api/eval/token", json=payload).json()["token"]

    assert t1 != t2
    p1 = client.get("/api/profile", headers={"Authorization": f"Bearer {t1}"}).json()
    p2 = client.get("/api/profile", headers={"Authorization": f"Bearer {t2}"}).json()
    assert p1["user_id"] != p2["user_id"]

    # Mutating eval user 1 must not affect eval user 2
    client.patch(
        "/api/profile",
        headers={"Authorization": f"Bearer {t1}"},
        json={"allergens": ["dairy"], "default_budget": 900},
    )
    p2_after = client.get("/api/profile", headers={"Authorization": f"Bearer {t2}"}).json()
    assert p2_after["allergens"] == ["peanut"]
    assert p2_after["default_budget"] == 400


def test_eval_token_rejects_invalid_inputs(client_and_session):
    client, _Session = client_and_session

    assert (
        client.post("/api/eval/token", json={"diet": "keto", "city": "Bengaluru"}).status_code
        == 422
    )
    assert (
        client.post("/api/eval/token", json={"diet": "veg", "city": "Gotham"}).status_code == 422
    )
    assert (
        client.post(
            "/api/eval/token", json={"diet": "veg", "city": "Bengaluru", "budget": 0}
        ).status_code
        == 422
    )
