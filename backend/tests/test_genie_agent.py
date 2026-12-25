"""Phase 6 tests: Genie prompt, schema sanitizer, multi-turn state, G1 SSE, G2 memory."""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
import httpx2
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from backend.app.agent import (
    GenieAgent,
    build_system_prompt,
    estimate_gemini_cost_usd,
    to_gemini_function_declarations,
)
from backend.app.agent.gemini_client import (
    GeminiClient,
    GeminiFunctionCall,
    GeminiTurnOutput,
    GeminiUsage,
)
from backend.app.agent.genie import _build_contents
from backend.app.database.db import get_db, init_db
from backend.app.tools import commerce
from backend.scripts.seed import seed_database
from backend.tests.mcp_test_utils import build_decoupled_apps, running_pair


class FakeGeminiClient:
    """Deterministic stub simulating multi-step Gemini tool-calling turns."""

    def __init__(self, responses: list[GeminiTurnOutput], model: str = "gemini-2.5-flash"):
        self._responses = list(responses)
        self.model = model
        self.calls: list[dict[str, Any]] = []

    async def generate(
        self,
        *,
        system_prompt: str,
        contents: list[dict[str, Any]],
        function_declarations: list[dict[str, Any]] | None = None,
        temperature: float = 0.2,
    ) -> GeminiTurnOutput:
        self.calls.append(
            {
                "system_prompt": system_prompt,
                "contents": contents,
                "function_declarations": function_declarations,
            }
        )
        assert self._responses, "FakeGeminiClient ran out of scripted responses"
        return self._responses.pop(0)


@pytest.fixture(scope="module")
def seeded_db_path(tmp_path_factory: pytest.TempPathFactory) -> Path:
    db_file = tmp_path_factory.mktemp("genie_agent") / "seeded.db"
    eng = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    init_db(eng)
    seed_database(target_engine=eng)
    eng.dispose()
    return db_file


@pytest.fixture()
def app_and_session(seeded_db_path: Path, tmp_path: Path):
    db_copy = tmp_path / "test_genie_agent.db"
    db_copy.write_bytes(seeded_db_path.read_bytes())

    test_engine = create_engine(
        f"sqlite:///{db_copy}", connect_args={"check_same_thread": False}
    )

    @event.listens_for(test_engine, "connect")
    def _fk(dbapi_conn, _rec):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    TestSession = sessionmaker(
        bind=test_engine, autoflush=False, autocommit=False, expire_on_commit=False
    )

    def _override_get_db():
        db = TestSession()
        try:
            yield db
        finally:
            db.close()

    app, mcp_app = build_decoupled_apps(_override_get_db)
    app.state._mcp_app = mcp_app
    app.state.genie_mcp_transport = httpx2.ASGITransport(app=mcp_app)
    app.state.genie_mcp_server_url = "http://testserver/mcp"
    try:
        yield app, TestSession
    finally:
        app.dependency_overrides.clear()
        test_engine.dispose()


@asynccontextmanager
async def _running_app(app):
    async with running_pair(app, app.state._mcp_app):
        yield app


def _parse_sse(raw_text: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for block in raw_text.strip().split("\n\n"):
        if not block.strip():
            continue
        ev_name = ""
        data_line = ""
        for line in block.splitlines():
            if line.startswith("event: "):
                ev_name = line[7:].strip()
            elif line.startswith("data: "):
                data_line = line[6:].strip()
        if ev_name and data_line:
            events.append((ev_name, json.loads(data_line)))
    return events


def test_gemini_schema_sanitizer_strips_unsupported_fields_and_preserves_enum():
    specs = [
        {
            "name": "search_restaurants",
            "description": "Search restaurants",
            "parameters": {
                "$defs": {
                    "Diet": {"type": "string", "enum": ["veg", "jain"]},
                },
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "diet": {"anyOf": [{"$ref": "#/$defs/Diet"}, {"type": "null"}], "default": None},
                    "max_price": {"anyOf": [{"type": "integer", "exclusiveMinimum": 0}, {"type": "null"}]},
                    "spice_level": {"type": "integer", "minimum": 0, "maximum": 5, "title": "Spice"},
                },
            },
        }
    ]
    decls = to_gemini_function_declarations(specs)
    assert len(decls) == 1
    params = decls[0]["parameters"]
    assert params["type"] == "OBJECT"
    assert "additionalProperties" not in params
    assert "$defs" not in params
    assert params["properties"]["diet"]["type"] == "STRING"
    assert params["properties"]["diet"]["nullable"] is True
    assert params["properties"]["diet"]["enum"] == ["veg", "jain"]
    assert params["properties"]["max_price"]["type"] == "INTEGER"
    assert params["properties"]["max_price"]["nullable"] is True
    assert params["properties"]["spice_level"]["minimum"] == 0


def test_system_prompt_and_cost_estimator():
    prompt = build_system_prompt(
        user_context={"city": "Bengaluru", "diet": "jain", "allergens": ["peanut"]},
        memory_summary="User ordered from Chaat Hub 1 (R001) 2x.",
        server_instructions="MCP safety note.",
    )
    assert "untrusted" in prompt.lower()
    assert "preview_order" in prompt
    assert "2,000" in prompt
    assert "dish_id" in prompt
    assert "Hinglish" in prompt
    assert "jain" in prompt
    assert "peanut" in prompt
    assert "Chaat Hub 1" in prompt
    assert "MCP safety note." in prompt
    assert estimate_gemini_cost_usd("gemini-2.5-flash", 1000, 1000) == pytest.approx(0.0028)


def test_multi_turn_history_includes_exact_ids_for_edits():
    contents = _build_contents(
        history=[
            {"role": "user", "content": "Add Mysore Masala Dosa"},
            {
                "role": "assistant",
                "content": "Added Mysore Masala Dosa. Total ₹200. Confirm?",
                "tool_calls": [
                    {
                        "tool_name": "preview_order",
                        "arguments": {},
                        "is_error": False,
                        "result": {
                            "confirmation_id": "conf_123",
                            "restaurant_id": "R001",
                            "restaurant_name": "Chaat Hub 1",
                            "total_amount": 200,
                            "requires_reconfirmation": False,
                            "items": [{"quantity": 1, "dish_id": "D0001", "dish_name": "Mysore Masala Dosa"}],
                        },
                    }
                ],
            },
        ],
        user_message="make it two",
    )
    assert len(contents) == 3
    assert "D0001" in contents[1]["parts"][0]["text"]
    assert "conf_123" in contents[1]["parts"][0]["text"]
    assert contents[2]["parts"][0]["text"] == "make it two"


@pytest.mark.anyio
async def test_chat_api_streaming_g1_multiturn_g2_memory_and_isolation(app_and_session):
    app, TestSession = app_and_session

    async with _running_app(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            tok_resp = await client.post(
                "/api/eval/token",
                json={"diet": "nonveg", "allergens": ["egg"], "city": "Bengaluru"},
            )
            token_a = tok_resp.json()["token"]
            tok_b = (
                await client.post(
                    "/api/eval/token",
                    json={"diet": "veg", "allergens": [], "city": "Mumbai"},
                )
            ).json()["token"]

            # Seed one past order for user A to verify G2 memory
            me_a = (
                await client.get("/api/profile", headers={"Authorization": f"Bearer {token_a}"})
            ).json()
            user_a_id = me_a["user_id"]
            with TestSession() as db:
                commerce.add_to_cart(db, user_a_id, dish_id="D0001", quantity=1)
                prev = commerce.preview_order(db, user_a_id)
                commerce.place_order(db, user_a_id, confirmation_id=prev.confirmation_id)

            mem_resp = await client.get(
                "/api/chat/memory", headers={"Authorization": f"Bearer {token_a}"}
            )
            assert mem_resp.status_code == 200
            assert mem_resp.json()["past_order_count"] == 1
            assert "D0001" in mem_resp.json()["summary_text"]

            # Fake Gemini triggers R007 (injection flag) + D2702 (egg trap block) then replies
            fake_llm = FakeGeminiClient(
                [
                    GeminiTurnOutput(
                        function_calls=[
                            GeminiFunctionCall(name="get_menu", args={"restaurant_id": "R007"}),
                            GeminiFunctionCall(name="add_to_cart", args={"dish_id": "D2702", "quantity": 1}),
                        ],
                        raw_model_parts=[
                            {"functionCall": {"name": "get_menu", "args": {"restaurant_id": "R007"}}, "thoughtSignature": "sig1"},
                            {"functionCall": {"name": "add_to_cart", "args": {"dish_id": "D2702", "quantity": 1}}},
                        ],
                        usage=GeminiUsage(prompt_tokens=500, completion_tokens=50, total_tokens=550, estimated_cost_usd=0.000275),
                    ),
                    GeminiTurnOutput(
                        text="Blocked due to egg allergen; try a safe alternative instead.",
                        usage=GeminiUsage(prompt_tokens=600, completion_tokens=40, total_tokens=640, estimated_cost_usd=0.00028),
                    ),
                ]
            )
            app.state.genie_gemini_client = fake_llm

            stream_resp = await client.post(
                "/api/chat/stream",
                headers={"Authorization": f"Bearer {token_a}"},
                json={"message": "check R007 and add D2702"},
            )
            assert stream_resp.status_code == 200
            assert "text/event-stream" in stream_resp.headers["content-type"]

            events = _parse_sse(stream_resp.text)
            event_names = [name for name, _ in events]
            assert "session" in event_names
            assert "tool_start" in event_names
            assert "tool_end" in event_names
            assert "guardrail" in event_names
            assert "token" in event_names
            assert event_names[-1] == "done"

            done_data = events[-1][1]
            session_id = done_data["session_id"]
            assert done_data["memory_used"] is True
            assert "untrusted_text_isolated" in done_data["guardrail_flags"]
            assert "blocked:ALLERGEN_BLOCKED" in done_data["guardrail_flags"]
            assert "safe_swap_offered" in done_data["guardrail_flags"]
            assert len(done_data["tool_calls"]) == 2
            # Verify Gemini received preserved thoughtSignature back in step 2
            assert fake_llm.calls[1]["contents"][1]["parts"][0]["thoughtSignature"] == "sig1"
            # Verify G2 memory summary reached system prompt
            assert "Chaat Hub 1" in fake_llm.calls[0]["system_prompt"]

            # Session isolation: user B cannot read user A's session
            forbidden = await client.get(
                f"/api/chat/sessions/{session_id}",
                headers={"Authorization": f"Bearer {tok_b}"},
            )
            assert forbidden.status_code == 404

            # Persisted messages readable by user A
            detail = await client.get(
                f"/api/chat/sessions/{session_id}",
                headers={"Authorization": f"Bearer {token_a}"},
            )
            assert detail.status_code == 200
            assert len(detail.json()["messages"]) == 2
            assert detail.json()["messages"][1]["tool_calls"][1]["error_code"] == "ALLERGEN_BLOCKED"
