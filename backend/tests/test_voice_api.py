"""Lightweight tests for the open-source local Voice API (`/api/voice`)."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.api.voice import _clean_text_for_tts
from backend.app.database.db import get_db, init_db
from backend.app.main import create_app


@pytest.fixture()
def voice_client(tmp_path: Path):
    db_file = tmp_path / "voice.db"
    eng = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    init_db(eng)
    TestSession = sessionmaker(bind=eng, autoflush=False, autocommit=False)

    def _override_get_db():
        db = TestSession()
        try:
            yield db
        finally:
            db.close()

    app = create_app()
    app.dependency_overrides[get_db] = _override_get_db
    from backend.app.database.models import Restaurant

    with TestSession() as db:
        db.add(
            Restaurant(
                id="R001",
                name="Test Kitchen",
                city="Bengaluru",
                cuisine="South Indian",
                description="",
                lat=12.9716,
                lng=77.5946,
                rating=4.5,
                open_hours="10:00-23:00",
                is_open=True,
                price_band=2,
            )
        )
        db.commit()
    with TestClient(app) as client:
        yield client
    eng.dispose()


def test_voice_status_endpoint_is_public_and_typed(voice_client: TestClient):
    res = voice_client.get("/api/voice/status")
    assert res.status_code == 200
    data = res.json()
    assert data["stt_engine"] == "faster-whisper"
    assert "edge-tts" in data["tts_engine"] or "kokoro-onnx" in data["tts_engine"]
    assert isinstance(data["stt_ready"], bool)
    assert isinstance(data["tts_ready"], bool)


def test_voice_stt_and_tts_require_bearer_auth(voice_client: TestClient):
    stt_res = voice_client.post(
        "/api/voice/stt",
        files={"file": ("clip.webm", b"x" * 256, "audio/webm")},
    )
    assert stt_res.status_code == 401

    tts_res = voice_client.post("/api/voice/tts", json={"text": "Hello Twiggy"})
    assert tts_res.status_code == 401


def test_voice_stt_rejects_empty_clip(voice_client: TestClient):
    tok = voice_client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": "Bengaluru"},
    ).json()["token"]
    res = voice_client.post(
        "/api/voice/stt",
        headers={"Authorization": f"Bearer {tok}"},
        files={"file": ("empty.webm", b"tiny", "audio/webm")},
    )
    assert res.status_code == 400


def test_clean_text_for_tts_strips_markdown_and_formats_rupees():
    cleaned = _clean_text_for_tts("**Mysore Dosa** `D0001` — ₹272\n```json\n{\"a\":1}\n```")
    assert "272 rupees" in cleaned
    assert "**" not in cleaned
    assert "```" not in cleaned
    assert "D0001" not in cleaned
