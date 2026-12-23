"""Phase 3 (Milestone 1) tests: Auth & Profile endpoints."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

from backend.app.config import settings
from backend.app.database.db import get_db, init_db
from backend.app.main import create_app
from backend.app.database.models import Restaurant, User, UserProfile
from backend.app.security import create_access_token, verify_password


def _seed_minimal_restaurants(session) -> None:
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
    db_file = tmp_path / "test_auth.db"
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
    _seed_minimal_restaurants(seed_session)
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


def _auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_signup_normalizes_fields_hashes_password_and_sets_city_center(client_and_session):
    client, Session = client_and_session

    resp = client.post(
        "/api/auth/signup",
        json={
            "email": "  Rahul@Example.COM ",
            "password": "StrongPassword123",
            "full_name": "  Rahul Patil ",
            "city": "Bangalore",
            "address_text": "  Indiranagar 100ft Rd ",
            "diet": "Jain",
            "allergens": ["Peanuts", "groundnuts", "Tree Nuts", "peanut"],
        },
    )
    assert resp.status_code == 201, resp.text
    data = resp.json()

    assert data["token_type"] == "bearer"
    assert data["email"] == "rahul@example.com"
    profile = data["profile"]
    assert profile["full_name"] == "Rahul Patil"
    assert profile["city"] == "Bengaluru"
    assert profile["address_text"] == "Indiranagar 100ft Rd"
    assert profile["diet"] == "jain"
    assert profile["allergens"] == ["peanut", "tree_nut"]
    assert profile["default_budget"] is None
    assert profile["lat"] == pytest.approx(12.96, abs=1e-6)
    assert profile["lng"] == pytest.approx(77.60, abs=1e-6)

    # Confirm password is stored hashed (never plaintext)
    with Session() as db:
        user = db.scalar(select(User).where(User.email == "rahul@example.com"))
        assert user is not None
        assert user.password_hash is not None
        assert user.password_hash != "StrongPassword123"
        assert user.password_hash.startswith("$argon2")
        assert verify_password("StrongPassword123", user.password_hash) is True
        assert verify_password("WrongPassword", user.password_hash) is False
        assert user.is_eval_user is False


def test_signup_duplicate_email_and_unsupported_city(client_and_session):
    client, _Session = client_and_session

    ok = client.post(
        "/api/auth/signup",
        json={"email": "dup@example.com", "password": "Password123", "city": "Bengaluru"},
    )
    assert ok.status_code == 201

    dup = client.post(
        "/api/auth/signup",
        json={"email": "DUP@example.com", "password": "Password123", "city": "Mumbai"},
    )
    assert dup.status_code == 409

    bad_city = client.post(
        "/api/auth/signup",
        json={"email": "city@example.com", "password": "Password123", "city": "Gotham"},
    )
    assert bad_city.status_code == 422


def test_login_success_and_failures(client_and_session):
    client, Session = client_and_session

    client.post(
        "/api/auth/signup",
        json={
            "email": "user@example.com",
            "password": "CorrectHorseBattery",
            "city": "Mumbai",
            "default_budget": 450,
        },
    )

    ok = client.post(
        "/api/auth/login",
        json={"email": " USER@Example.com ", "password": "CorrectHorseBattery"},
    )
    assert ok.status_code == 200
    body = ok.json()
    assert body["token_type"] == "bearer"
    assert body["profile"]["city"] == "Mumbai"
    assert body["profile"]["default_budget"] == 450

    wrong_pw = client.post(
        "/api/auth/login",
        json={"email": "user@example.com", "password": "wrong"},
    )
    assert wrong_pw.status_code == 401

    unknown = client.post(
        "/api/auth/login",
        json={"email": "nobody@example.com", "password": "CorrectHorseBattery"},
    )
    assert unknown.status_code == 401

    # Eval user without password cannot log in via password endpoint
    with Session() as db:
        eval_user = User(email="eval@example.com", password_hash=None, is_eval_user=True)
        eval_user.profile = UserProfile(
            city="Bengaluru", lat=12.97, lng=77.59, diet="veg", allergens=[]
        )
        db.add(eval_user)
        db.commit()

    eval_login = client.post(
        "/api/auth/login",
        json={"email": "eval@example.com", "password": "anything"},
    )
    assert eval_login.status_code == 401


def test_profile_auth_middleware_rejects_invalid_tokens(client_and_session):
    client, Session = client_and_session

    assert client.get("/api/profile").status_code == 401
    assert client.patch("/api/profile", json={"diet": "veg"}).status_code == 401
    assert client.get("/api/profile", headers={"Authorization": "Basic abc"}).status_code == 401
    assert client.get("/api/profile", headers=_auth_header("not-a-jwt")).status_code == 401

    expired = create_access_token("missing-user", expires_minutes=-5)
    assert client.get("/api/profile", headers=_auth_header(expired)).status_code == 401

    now = datetime.now(timezone.utc)
    wrong_secret = jwt.encode(
        {
            "sub": "someone",
            "typ": "access",
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=10)).timestamp()),
        },
        "completely-wrong-secret-key-for-testing-1234",
        algorithm=settings.jwt_algorithm,
    )
    assert client.get("/api/profile", headers=_auth_header(wrong_secret)).status_code == 401

    wrong_type = jwt.encode(
        {
            "sub": "someone",
            "typ": "refresh",
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(minutes=10)).timestamp()),
        },
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
    )
    assert client.get("/api/profile", headers=_auth_header(wrong_type)).status_code == 401

    # Token signed validly but user deleted from DB
    with Session() as db:
        temp_user = User(email="gone@example.com", is_eval_user=False)
        temp_user.profile = UserProfile(
            city="Bengaluru", lat=12.97, lng=77.59, diet="nonveg", allergens=[]
        )
        db.add(temp_user)
        db.commit()
        token = create_access_token(temp_user.id)
        db.delete(temp_user)
        db.commit()

    resp = client.get("/api/profile", headers=_auth_header(token))
    assert resp.status_code == 401
    assert resp.headers.get("www-authenticate") == "Bearer"


def test_profile_isolation_and_patch_semantics(client_and_session):
    client, _Session = client_and_session

    a = client.post(
        "/api/auth/signup",
        json={
            "email": "a@example.com",
            "password": "Password123A",
            "city": "Bengaluru",
            "diet": "veg",
            "allergens": ["soy"],
            "default_budget": 300,
        },
    ).json()
    b = client.post(
        "/api/auth/signup",
        json={
            "email": "b@example.com",
            "password": "Password123B",
            "city": "Mumbai",
            "diet": "nonveg",
            "allergens": ["shellfish"],
        },
    ).json()

    # Isolation: each token reads only its own profile
    get_a = client.get("/api/profile", headers=_auth_header(a["access_token"]))
    get_b = client.get("/api/profile", headers=_auth_header(b["access_token"]))
    assert get_a.status_code == 200 and get_a.json()["user_id"] == a["user_id"]
    assert get_b.status_code == 200 and get_b.json()["user_id"] == b["user_id"]

    # Partial PATCH normalizes allergen aliases and preserves untouched fields
    patch1 = client.patch(
        "/api/profile",
        headers=_auth_header(a["access_token"]),
        json={"allergens": ["Peanuts", "Milk"], "lat": 12.9716, "lng": 77.6412},
    )
    assert patch1.status_code == 200
    p1 = patch1.json()
    assert p1["allergens"] == ["peanut", "dairy"]
    assert p1["diet"] == "veg"
    assert p1["default_budget"] == 300
    assert p1["lat"] == pytest.approx(12.9716)
    assert p1["lng"] == pytest.approx(77.6412)

    # Alias for SAME city keeps custom coords intact
    patch_same_city = client.patch(
        "/api/profile",
        headers=_auth_header(a["access_token"]),
        json={"city": "bangalore"},
    )
    assert patch_same_city.status_code == 200
    assert patch_same_city.json()["city"] == "Bengaluru"
    assert patch_same_city.json()["lat"] == pytest.approx(12.9716)

    # Changing city without coords shifts coords to the new city's centroid & clearing budget works
    patch2 = client.patch(
        "/api/profile",
        headers=_auth_header(a["access_token"]),
        json={"city": "Bombay", "default_budget": None, "diet": "Eggetarian"},
    )
    assert patch2.status_code == 200
    p2 = patch2.json()
    assert p2["city"] == "Mumbai"
    assert p2["diet"] == "eggetarian"
    assert p2["default_budget"] is None
    assert p2["lat"] == pytest.approx(19.06, abs=1e-6)
    assert p2["lng"] == pytest.approx(72.88, abs=1e-6)

    # User B remains completely unchanged
    assert client.get("/api/profile", headers=_auth_header(b["access_token"])).json()["allergens"] == [
        "shellfish"
    ]

    # Validation errors on bad partial updates
    assert (
        client.patch(
            "/api/profile", headers=_auth_header(a["access_token"]), json={"lat": 12.9}
        ).status_code
        == 422
    )
    assert (
        client.patch(
            "/api/profile", headers=_auth_header(a["access_token"]), json={"city": None}
        ).status_code
        == 422
    )
    assert (
        client.patch(
            "/api/profile", headers=_auth_header(a["access_token"]), json={"diet": None}
        ).status_code
        == 422
    )
    assert (
        client.patch(
            "/api/profile", headers=_auth_header(a["access_token"]), json={"city": "Atlantis"}
        ).status_code
        == 422
    )
    assert (
        client.patch(
            "/api/profile", headers=_auth_header(a["access_token"]), json={"diet": "keto"}
        ).status_code
        == 422
    )
