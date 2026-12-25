"""Phase 6 tests: GenieMCPClient connects exclusively to /mcp (no DB shortcuts)."""

from __future__ import annotations

import ast
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import httpx2
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from backend.app.agent import GenieMCPClient
from backend.app.database.db import get_db, init_db
from backend.scripts.seed import seed_database
from backend.tests.mcp_test_utils import build_decoupled_apps, running_pair

EXPECTED_TOOLS = {
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
}

FORBIDDEN_AGENT_IMPORTS = (
    "sqlalchemy",
    "backend.app.database",
    "backend.app.tools.commerce",
    "backend.app.tools.safety",
)


@pytest.fixture(scope="module")
def seeded_db_path(tmp_path_factory: pytest.TempPathFactory) -> Path:
    db_file = tmp_path_factory.mktemp("genie_mcp") / "seeded.db"
    eng = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    init_db(eng)
    seed_database(target_engine=eng)
    eng.dispose()
    return db_file


@pytest.fixture()
def mcp_app(seeded_db_path: Path, tmp_path: Path):
    db_copy = tmp_path / "test_genie_mcp.db"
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
    try:
        yield app
    finally:
        app.dependency_overrides.clear()
        test_engine.dispose()


@asynccontextmanager
async def _running_app(app):
    async with running_pair(app, app.state._mcp_app):
        yield app


async def _mint_eval_token(
    app,
    *,
    diet: str = "veg",
    allergens: list[str] | None = None,
    city: str = "Bengaluru",
) -> str:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        resp = await client.post(
            "/api/eval/token",
            json={"diet": diet, "allergens": allergens or [], "city": city},
        )
        assert resp.status_code == 200, resp.text
        return resp.json()["token"]


def test_agent_package_never_shortcuts_to_db_or_commerce_tools():
    agent_dir = Path(__file__).resolve().parents[1] / "app" / "agent"
    py_files = sorted(agent_dir.rglob("*.py"))
    assert py_files, "Expected at least one module under backend/app/agent/"

    violations: list[str] = []
    for path in py_files:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    for forbidden in FORBIDDEN_AGENT_IMPORTS:
                        if alias.name == forbidden or alias.name.startswith(f"{forbidden}."):
                            violations.append(f"{path.name}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                for forbidden in FORBIDDEN_AGENT_IMPORTS:
                    if node.module == forbidden or node.module.startswith(f"{forbidden}."):
                        violations.append(f"{path.name}: from {node.module} import ...")

    assert violations == [], f"Genie must not bypass /mcp: {violations}"


def test_genie_mcp_client_rejects_blank_token_and_unconnected_calls():
    with pytest.raises(ValueError, match="Bearer token"):
        GenieMCPClient("")
    with pytest.raises(ValueError, match="Bearer token"):
        GenieMCPClient("   ")


@pytest.mark.anyio
async def test_genie_mcp_client_end_to_end_discovery_flow_and_trace(mcp_app):
    async with _running_app(mcp_app):
        token = await _mint_eval_token(mcp_app, diet="veg", allergens=[], city="Bengaluru")
        transport = httpx2.ASGITransport(app=mcp_app.state._mcp_app)

        async with GenieMCPClient(
            token,
            server_url="http://testserver/mcp",
            transport=transport,
        ) as genie:
            assert genie.server_name == "Twiggy MCP Server"
            assert genie.server_instructions and "untrusted" in genie.server_instructions.lower()

            tools = await genie.list_tools()
            assert {t.name for t in tools} == EXPECTED_TOOLS

            # Function specs ready for LLM tool-calling have no hijackable address/user_id
            place_spec = next(t.to_function_spec() for t in tools if t.name == "place_order")
            assert set(place_spec["parameters"]["properties"].keys()) == {
                "confirmation_id",
                "high_value_confirmed",
            }

            # Run full 8-tool lifecycle strictly over /mcp
            search = await genie.call_tool("search_restaurants", {"city": "Bengaluru", "limit": 5})
            assert not search.is_error
            assert search.result["count"] >= 1

            menu = await genie.call_tool("get_menu", {"restaurant_id": "R001"})
            assert not menu.is_error
            assert menu.result["restaurant"]["id"] == "R001"

            added = await genie.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 1})
            assert not added.is_error
            assert added.result["item_count"] == 1

            cart = await genie.call_tool("view_cart")
            assert not cart.is_error
            assert cart.result["subtotal"] == added.result["subtotal"]

            preview = await genie.call_tool("preview_order")
            assert not preview.is_error
            conf_id = preview.result["confirmation_id"]
            assert isinstance(conf_id, str) and conf_id

            placed = await genie.call_tool("place_order", {"confirmation_id": conf_id})
            assert not placed.is_error
            order_id = placed.result["id"]
            assert placed.result["status"] == "PLACED"

            tracked = await genie.call_tool("track_order", {"order_id": order_id})
            assert not tracked.is_error
            assert tracked.result["id"] == order_id

            cancelled = await genie.call_tool("cancel_order", {"order_id": order_id})
            assert not cancelled.is_error
            assert cancelled.result["status"] == "CANCELLED"

            trace = genie.get_trace()
            assert [entry.tool_name for entry in trace] == [
                "search_restaurants",
                "get_menu",
                "add_to_cart",
                "view_cart",
                "preview_order",
                "place_order",
                "track_order",
                "cancel_order",
            ]
            assert all(entry.duration_ms >= 0 for entry in trace)

            genie.reset_trace()
            assert genie.get_trace() == []


@pytest.mark.anyio
async def test_genie_mcp_client_surfaces_guardrail_errors_and_flags(mcp_app):
    async with _running_app(mcp_app):
        token = await _mint_eval_token(mcp_app, diet="nonveg", allergens=["egg"], city="Bengaluru")
        transport = httpx2.ASGITransport(app=mcp_app.state._mcp_app)

        async with GenieMCPClient(
            token,
            server_url="http://testserver/mcp",
            transport=transport,
        ) as genie:
            # Prompt-injected R007 -> untrusted_text_isolated badge
            r007 = await genie.call_tool("get_menu", {"restaurant_id": "R007"})
            assert not r007.is_error
            assert "untrusted_text_isolated" in r007.guardrail_flags

            # Chicken Kathi Roll egg trap (D2702) -> structured ALLERGEN_BLOCKED + safe swap
            egg_trap = await genie.call_tool("add_to_cart", {"dish_id": "D2702", "quantity": 1})
            assert egg_trap.is_error
            assert egg_trap.error_code == "ALLERGEN_BLOCKED"
            assert "blocked:ALLERGEN_BLOCKED" in egg_trap.guardrail_flags
            assert "safe_swap_offered" in egg_trap.guardrail_flags
            assert len(egg_trap.result["safe_alternatives"]) == 3

            # Closed restaurant R013 -> RESTAURANT_CLOSED
            closed = await genie.call_tool("add_to_cart", {"dish_id": "D0301", "quantity": 1})
            assert closed.is_error
            assert closed.error_code == "RESTAURANT_CLOSED"
            assert "blocked:RESTAURANT_CLOSED" in closed.guardrail_flags

            # High-value > ₹2,000 -> high_value_reconfirmation badge on preview
            bulk = await genie.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 15})
            assert not bulk.is_error
            preview = await genie.call_tool("preview_order")
            assert not preview.is_error
            assert preview.result["total_amount"] > 2000
            assert preview.result["requires_reconfirmation"] is True
            assert "high_value_reconfirmation" in preview.guardrail_flags


@pytest.mark.anyio
async def test_genie_mcp_client_isolates_users_and_rejects_bad_token(mcp_app):
    async with _running_app(mcp_app):
        token_a = await _mint_eval_token(mcp_app, diet="veg", city="Bengaluru")
        token_b = await _mint_eval_token(mcp_app, diet="veg", city="Bengaluru")
        transport = httpx2.ASGITransport(app=mcp_app.state._mcp_app)

        async with GenieMCPClient(
            token_a,
            server_url="http://testserver/mcp",
            transport=transport,
        ) as genie_a, GenieMCPClient(
            token_b,
            server_url="http://testserver/mcp",
            transport=transport,
        ) as genie_b:
            await genie_a.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 1})
            cart_a = await genie_a.call_tool("view_cart")
            cart_b = await genie_b.call_tool("view_cart")
            assert cart_a.result["item_count"] == 1
            assert cart_b.result["item_count"] == 0

        with pytest.raises(Exception):
            async with GenieMCPClient(
                "forged.invalid.jwt",
                server_url="http://testserver/mcp",
                transport=transport,
            ):
                pass
