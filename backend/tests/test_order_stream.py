"""Tests for SSE live order tracking stream (GET /api/orders/{order_id}/stream)."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from backend.app.database.db import get_db, init_db
from backend.app.database.models import Order, OrderStatusEnum
from backend.app.main import create_app
from backend.scripts.seed import seed_database


def _parse_sse(raw: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    event_name = "message"
    for line in raw.splitlines():
        if line.startswith("event:"):
            event_name = line.split(":", 1)[1].strip()
        elif line.startswith("data:"):
            data_str = line.split(":", 1)[1].strip()
            events.append((event_name, json.loads(data_str)))
            event_name = "message"
    return events


@pytest.fixture()
def stream_client(tmp_path: Path):
    db_file = tmp_path / "stream.db"
    eng = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})

    @event.listens_for(eng, "connect")
    def _fk(dbapi_conn, _rec):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    init_db(eng)
    seed_database(target_engine=eng)
    SessionLocal = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    def _override():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    app = create_app()
    app.dependency_overrides[get_db] = _override
    with TestClient(app) as client:
        yield client, SessionLocal
    eng.dispose()


def test_order_stream_emits_terminal_done_and_enforces_owner(stream_client):
    client, SessionLocal = stream_client

    tok1 = client.post(
        "/api/eval/token", json={"diet": "nonveg", "allergens": [], "city": "Bengaluru"}
    ).json()["token"]
    tok2 = client.post(
        "/api/eval/token", json={"diet": "nonveg", "allergens": [], "city": "Bengaluru"}
    ).json()["token"]

    h1 = {"Authorization": f"Bearer {tok1}"}
    h2 = {"Authorization": f"Bearer {tok2}"}

    # Add a dish from R001 and place order
    assert client.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=h1).status_code == 200
    preview = client.post("/api/orders/preview", headers=h1).json()
    placed = client.post(
        "/api/orders", json={"confirmation_id": preview["confirmation_id"]}, headers=h1
    )
    assert placed.status_code == 201
    order_id = placed.json()["id"]

    # Another user cannot stream someone else's order
    assert client.get(f"/api/orders/{order_id}/stream", headers=h2).status_code == 404

    # Fast-forward created_at so order advances to DELIVERED and stream closes cleanly
    with SessionLocal() as db:
        order = db.get(Order, order_id)
        order.created_at = datetime.now(timezone.utc) - timedelta(minutes=10)
        db.commit()

    resp = client.get(f"/api/orders/{order_id}/stream", headers=h1)
    assert resp.status_code == 200
    assert "text/event-stream" in resp.headers["content-type"]

    events = _parse_sse(resp.text)
    assert len(events) == 2
    assert events[0][0] == "order_update"
    assert events[0][1]["status"] == OrderStatusEnum.DELIVERED.value
    assert events[0][1]["eta_remaining_minutes"] == 0
    assert events[1][0] == "done"
    assert events[1][1]["status"] == OrderStatusEnum.DELIVERED.value


def test_order_stream_cancelled_closes_immediately(stream_client):
    client, _SessionLocal = stream_client
    tok = client.post(
        "/api/eval/token", json={"diet": "nonveg", "allergens": [], "city": "Bengaluru"}
    ).json()["token"]
    h = {"Authorization": f"Bearer {tok}"}

    client.post("/api/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=h)
    preview = client.post("/api/orders/preview", headers=h).json()
    order_id = client.post(
        "/api/orders", json={"confirmation_id": preview["confirmation_id"]}, headers=h
    ).json()["id"]
    client.post(f"/api/orders/{order_id}/cancel", headers=h)

    resp = client.get(f"/api/orders/{order_id}/stream", headers=h)
    assert resp.status_code == 200
    events = _parse_sse(resp.text)
    assert [e[0] for e in events] == ["order_update", "done"]
    assert events[0][1]["status"] == "CANCELLED"
