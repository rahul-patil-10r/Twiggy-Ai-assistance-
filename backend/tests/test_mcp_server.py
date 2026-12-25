"""Phase 5 tests: Remote Streamable HTTP MCP server at /mcp & Bearer auth (Layer 2)."""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

import anyio
import httpx
import httpx2
import jwt
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from backend.app.config import settings
from backend.app.database.db import get_db, init_db
from backend.app.database.models import OrderConfirmation, User
from backend.app.security import create_access_token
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


@pytest.fixture(scope="module")
def seeded_db_path(tmp_path_factory: pytest.TempPathFactory) -> Path:
    db_file = tmp_path_factory.mktemp("mcp") / "seeded.db"
    eng = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    init_db(eng)
    seed_database(target_engine=eng)
    eng.dispose()
    return db_file


@pytest.fixture()
def mcp_app_and_session(seeded_db_path: Path, tmp_path: Path):
    """Build a fresh FastAPI + /mcp app backed by an isolated seeded SQLite copy."""
    db_copy = tmp_path / "test_mcp.db"
    db_copy.write_bytes(seeded_db_path.read_bytes())

    test_engine = create_engine(
        f"sqlite:///{db_copy}", connect_args={"check_same_thread": False}
    )

    @event.listens_for(test_engine, "connect")
    def _fk(dbapi_conn, _rec):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    # Match production SessionLocal (expire_on_commit=False) to catch stale identity-map bugs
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
        yield app, TestSession
    finally:
        app.dependency_overrides.clear()
        test_engine.dispose()


@asynccontextmanager
async def _running_app(app):
    async with running_pair(app, app.state._mcp_app):
        yield app


@asynccontextmanager
async def _asgi_mcp_session(app, token: str, *, path: str = "/mcp"):
    headers = {"Authorization": f"Bearer {token}"}
    transport = httpx2.ASGITransport(app=app.state._mcp_app)
    async with httpx2.AsyncClient(
        transport=transport,
        base_url="http://testserver",
        headers=headers,
        timeout=15.0,
    ) as http_client:
        async with streamable_http_client(
            f"http://testserver{path}",
            http_client=http_client,
        ) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                yield session


async def _mint_eval_token(
    app,
    *,
    diet: str = "nonveg",
    allergens: list[str] | None = None,
    city: str = "Bengaluru",
    budget: int | None = None,
) -> str:
    payload = {"diet": diet, "allergens": allergens or [], "city": city}
    if budget is not None:
        payload["budget"] = budget
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        resp = await client.post("/api/eval/token", json=payload)
        assert resp.status_code == 200, resp.text
        return resp.json()["token"]


def _parse_tool_error(result) -> dict:
    assert result.is_error is True, f"Expected tool error, got: {result}"
    raw_text = "\n".join(getattr(block, "text", "") for block in result.content)
    json_start = raw_text.find("{")
    assert json_start != -1, f"Expected JSON error payload, got: {raw_text!r}"
    return json.loads(raw_text[json_start:])


def _parse_tool_payload(result) -> dict:
    assert result.is_error is False, f"Unexpected tool error: {result}"
    if result.structured_content is not None:
        return dict(result.structured_content)
    return json.loads(result.content[0].text)


@pytest.mark.anyio
async def test_mcp_auth_rejects_missing_malformed_wrong_scheme_secret_type_expired_and_deleted(
    mcp_app_and_session,
):
    app, TestSession = mcp_app_and_session
    init_body = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "pytest", "version": "1.0"},
        },
    }
    headers_base = {"Accept": "application/json, text/event-stream"}

    async with _running_app(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app.state._mcp_app),
            base_url="http://testserver",
            follow_redirects=False,
        ) as client, httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://backend",
            follow_redirects=False,
        ) as backend_client:
            # Missing Authorization header
            r_missing = await client.post("/mcp", json=init_body, headers=headers_base)
            assert r_missing.status_code == 401
            assert "Bearer" in r_missing.headers.get("www-authenticate", "")

            # Non-Bearer scheme
            r_basic = await client.post(
                "/mcp",
                json=init_body,
                headers={**headers_base, "Authorization": "Basic dXNlcjpwYXNz"},
            )
            assert r_basic.status_code == 401

            # Empty Bearer value
            r_empty = await client.post(
                "/mcp",
                json=init_body,
                headers={**headers_base, "Authorization": "Bearer   "},
            )
            assert r_empty.status_code == 401

            # Malformed JWT
            r_bad = await client.post(
                "/mcp",
                json=init_body,
                headers={**headers_base, "Authorization": "Bearer not-a-real-jwt"},
            )
            assert r_bad.status_code == 401
            assert "invalid_token" in r_bad.headers.get("www-authenticate", "")

            # Signed with wrong secret
            now = datetime.now(timezone.utc)
            wrong_secret_tok = jwt.encode(
                {
                    "sub": "someone",
                    "typ": "access",
                    "iat": int(now.timestamp()),
                    "exp": int((now + timedelta(minutes=10)).timestamp()),
                },
                "totally-wrong-secret-key-with-sufficient-length-32b",
                algorithm=settings.jwt_algorithm,
            )
            r_wrong_secret = await client.post(
                "/mcp",
                json=init_body,
                headers={**headers_base, "Authorization": f"Bearer {wrong_secret_tok}"},
            )
            assert r_wrong_secret.status_code == 401

            # Wrong token type (e.g. refresh token)
            wrong_type_tok = jwt.encode(
                {
                    "sub": "someone",
                    "typ": "refresh",
                    "iat": int(now.timestamp()),
                    "exp": int((now + timedelta(minutes=10)).timestamp()),
                },
                settings.jwt_secret_key,
                algorithm=settings.jwt_algorithm,
            )
            r_wrong_typ = await client.post(
                "/mcp",
                json=init_body,
                headers={**headers_base, "Authorization": f"Bearer {wrong_type_tok}"},
            )
            assert r_wrong_typ.status_code == 401

            # Expired token
            expired_tok = create_access_token("some-user", expires_minutes=-5)
            r_expired = await client.post(
                "/mcp",
                json=init_body,
                headers={**headers_base, "Authorization": f"Bearer {expired_tok}"},
            )
            assert r_expired.status_code == 401

            # Validly signed token for nonexistent user
            ghost_tok = create_access_token("ghost-user-does-not-exist", is_eval_user=True)
            r_ghost = await client.post(
                "/mcp",
                json=init_body,
                headers={**headers_base, "Authorization": f"Bearer {ghost_tok}"},
            )
            assert r_ghost.status_code == 401

            # Deleted real eval user is rejected immediately
            valid_eval_resp = await backend_client.post(
                "/api/eval/token",
                json={"diet": "nonveg", "allergens": [], "city": "Bengaluru"},
            )
            assert valid_eval_resp.status_code == 200
            eval_tok = valid_eval_resp.json()["token"]
            with TestSession() as db:
                u = db.query(User).filter(User.is_eval_user.is_(True)).first()
                assert u is not None
                db.delete(u)
                db.commit()
            r_deleted = await client.post(
                "/mcp",
                json=init_body,
                headers={**headers_base, "Authorization": f"Bearer {eval_tok}"},
            )
            assert r_deleted.status_code == 401

            # GET /mcp and DELETE /mcp without auth also return 401
            r_get_no_auth = await client.get("/mcp", headers=headers_base)
            assert r_get_no_auth.status_code == 401
            r_del_no_auth = await client.delete("/mcp", headers=headers_base)
            assert r_del_no_auth.status_code == 401

            # Forged alg=none unsigned JWT must be rejected
            unsigned_tok = jwt.encode(
                {
                    "sub": "someone",
                    "typ": "access",
                    "iat": int(now.timestamp()),
                    "exp": int((now + timedelta(minutes=10)).timestamp()),
                },
                None,
                algorithm="none",
            )
            r_alg_none = await client.post(
                "/mcp",
                json=init_body,
                headers={**headers_base, "Authorization": f"Bearer {unsigned_tok}"},
            )
            assert r_alg_none.status_code == 401

            # CORS preflight (OPTIONS /mcp) works for browser clients like MCP Inspector
            r_preflight = await client.options(
                "/mcp",
                headers={
                    "Origin": "http://localhost:5173",
                    "Access-Control-Request-Method": "POST",
                    "Access-Control-Request-Headers": "authorization, content-type",
                },
            )
            assert r_preflight.status_code == 200
            assert r_preflight.headers.get("access-control-allow-origin") == "http://localhost:5173"
            assert "authorization" in r_preflight.headers.get("access-control-allow-headers", "").lower()

            # Valid eval token succeeds directly on BOTH /mcp and /mcp/ with NO 307 redirect
            # and exposes Mcp-Session-Id on actual CORS response
            fresh_tok = (
                await backend_client.post(
                    "/api/eval/token",
                    json={"diet": "veg", "allergens": [], "city": "Bengaluru"},
                )
            ).json()["token"]
            for mcp_path in ("/mcp", "/mcp/"):
                r_ok = await client.post(
                    mcp_path,
                    json=init_body,
                    headers={
                        **headers_base,
                        "Authorization": f"Bearer {fresh_tok}",
                        "Origin": "http://localhost:5173",
                    },
                )
                assert r_ok.status_code == 200, f"{mcp_path} -> {r_ok.status_code}: {r_ok.text}"
                assert "mcp-session-id" in r_ok.headers.get("access-control-expose-headers", "").lower()


@pytest.mark.anyio
async def test_mcp_tool_discovery_and_schemas(mcp_app_and_session):
    app, _TestSession = mcp_app_and_session
    async with _running_app(app):
        token = await _mint_eval_token(app, city="Bengaluru", diet="veg", allergens=["peanut"])
        async with _asgi_mcp_session(app, token) as session:
            listed = await session.list_tools()
            tools = {t.name: t for t in listed.tools}
            assert set(tools.keys()) == EXPECTED_TOOLS

            # Every tool declares title, annotations, typed input_schema & output_schema,
            # and NEVER exposes user_id/address/delivery_address/lat/lng
            forbidden_inputs = {"user_id", "address", "delivery_address", "lat", "lng"}
            for name, tool in tools.items():
                assert tool.title, f"{name} missing title"
                assert tool.annotations is not None, f"{name} missing annotations"
                assert isinstance(tool.input_schema, dict), f"{name} missing input_schema"
                assert tool.input_schema.get("type") == "object"
                assert isinstance(tool.output_schema, dict), f"{name} missing output_schema"
                assert tool.output_schema.get("properties"), f"{name} empty output_schema"
                assert tool.description and len(tool.description) > 20
                props = set(tool.input_schema.get("properties", {}).keys())
                assert not (props & forbidden_inputs), f"{name} exposes forbidden inputs: {props & forbidden_inputs}"

            # Annotations accurately flag read-only vs destructive tools
            for ro_tool in ("search_restaurants", "get_menu", "view_cart", "track_order"):
                assert tools[ro_tool].annotations.read_only_hint is True
                assert tools[ro_tool].annotations.destructive_hint is False
            for dest_tool in ("place_order", "cancel_order"):
                assert tools[dest_tool].annotations.read_only_hint is False
                assert tools[dest_tool].annotations.destructive_hint is True

            # ID patterns guide LLMs to pass exact IDs (never names)
            assert tools["get_menu"].input_schema["properties"]["restaurant_id"]["pattern"] == r"^[Rr]\d{3}$"
            assert tools["add_to_cart"].input_schema["properties"]["dish_id"]["pattern"] == r"^[Dd]\d{4}$"
            assert "pattern" in json.dumps(tools["add_to_cart"].input_schema["properties"]["replace_dish_id"])
            assert tools["add_to_cart"].input_schema["properties"]["quantity"]["minimum"] == 0
            assert tools["add_to_cart"].input_schema["properties"]["quantity"]["maximum"] == 50
            assert tools["add_to_cart"].input_schema["properties"]["mode"]["enum"] == ["add", "set", "remove"]

            # Layer 2 security invariant: NO hijackable address/coord/user_id on place_order
            place_props = set(tools["place_order"].input_schema.get("properties", {}).keys())
            assert place_props == {"confirmation_id", "high_value_confirmed"}
            assert "confirmation_id" in tools["place_order"].input_schema.get("required", [])

            # preview_order output requires confirmation_id & high-value flag
            prev_req = set(tools["preview_order"].output_schema.get("required", []))
            assert {"confirmation_id", "total_amount", "requires_reconfirmation", "delivery_address", "expires_at"} <= prev_req

            # spice_level & diet enum match real dataset constraints
            spice_json = json.dumps(tools["search_restaurants"].input_schema["properties"]["spice_level"])
            assert '"minimum": 0' in spice_json
            assert '"maximum": 5' in spice_json
            diet_json = json.dumps(tools["search_restaurants"].input_schema["properties"]["diet"])
            for d in ("veg", "jain", "eggetarian", "nonveg"):
                assert f'"{d}"' in diet_json

            # Schema rejects dish name passed instead of dish_id, accepts lowercase d0001
            bad_dish = await session.call_tool("add_to_cart", {"dish_id": "Rava Upma", "quantity": 1})
            assert bad_dish.is_error is True
            bad_rest = await session.call_tool("get_menu", {"restaurant_id": "Spice House 7"})
            assert bad_rest.is_error is True
            lower_menu = _parse_tool_payload(await session.call_tool("get_menu", {"restaurant_id": "r001"}))
            assert lower_menu["restaurant"]["id"] == "R001"


@pytest.mark.anyio
async def test_mcp_full_happy_path_with_regular_login_token(mcp_app_and_session):
    app, _TestSession = mcp_app_and_session
    async with _running_app(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            signup = await client.post(
                "/api/auth/signup",
                json={
                    "email": "mcp_user@example.com",
                    "password": "StrongPassword123!",
                    "full_name": "MCP Tester",
                    "city": "Bengaluru",
                    "address_text": "42 Indiranagar 100ft Rd, Bengaluru",
                    "diet": "nonveg",
                    "allergens": [],
                },
            )
            assert signup.status_code == 201, signup.text

            # Explicitly verify POST /api/auth/login token (not just signup)
            login = await client.post(
                "/api/auth/login",
                json={"email": "mcp_user@example.com", "password": "StrongPassword123!"},
            )
            assert login.status_code == 200, login.text
            login_token = login.json()["access_token"]

        # Verify trailing-slash /mcp/ endpoint also works cleanly via official MCP client
        async with _asgi_mcp_session(app, login_token, path="/mcp/") as session:
            search = _parse_tool_payload(
                await session.call_tool("search_restaurants", {"city": "Bengaluru", "limit": 5})
            )
            assert search["count"] > 0
            assert search["city"] == "Bengaluru"

            menu = _parse_tool_payload(await session.call_tool("get_menu", {"restaurant_id": "R001"}))
            assert menu["restaurant"]["id"] == "R001"
            assert menu["dish_count"] == 25
            assert any(d["dish_id"] == "D0001" for d in menu["dishes"])

            cart = _parse_tool_payload(
                await session.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 1})
            )
            assert cart["item_count"] == 1
            assert cart["items"][0]["dish_id"] == "D0001"

            viewed = _parse_tool_payload(await session.call_tool("view_cart", {}))
            assert viewed["subtotal"] == cart["subtotal"]

            preview = _parse_tool_payload(await session.call_tool("preview_order", {}))
            assert preview["confirmation_id"].startswith("conf_")
            assert preview["delivery_address"] == "42 Indiranagar 100ft Rd, Bengaluru"
            assert preview["requires_reconfirmation"] is False

            order = _parse_tool_payload(
                await session.call_tool("place_order", {"confirmation_id": preview["confirmation_id"]})
            )
            assert order["status"] == "PLACED"
            assert order["delivery_address"] == "42 Indiranagar 100ft Rd, Bengaluru"

            tracked = _parse_tool_payload(
                await session.call_tool("track_order", {"order_id": order["id"]})
            )
            assert tracked["id"] == order["id"]

            cancelled = _parse_tool_payload(
                await session.call_tool("cancel_order", {"order_id": order["id"]})
            )
            assert cancelled["status"] == "CANCELLED"


@pytest.mark.anyio
async def test_mcp_guardrails_and_cross_user_isolation(mcp_app_and_session):
    app, TestSession = mcp_app_and_session
    async with _running_app(app):
        token_veg_egg = await _mint_eval_token(app, city="Bengaluru", diet="veg", allergens=["egg"])
        token_b = await _mint_eval_token(app, city="Bengaluru", diet="nonveg", allergens=[])

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            menu_check = (
                await client.get("/api/restaurants", params={"city": "Bengaluru", "limit": 120})
            ).json()
            kathi_dish_id = None
            expensive_dish = None
            for rest in menu_check["restaurants"]:
                if not rest["is_open"]:
                    continue
                menu = (await client.get(f"/api/restaurants/{rest['id']}/menu")).json()
                for d in menu["dishes"]:
                    if (
                        kathi_dish_id is None
                        and "chicken kathi roll" in d["name"].lower()
                        and "egg" in d["allergens"]
                    ):
                        kathi_dish_id = d["dish_id"]
                    if expensive_dish is None or d["price"] > expensive_dish["price"]:
                        expensive_dish = d
        assert kathi_dish_id is not None
        assert expensive_dish is not None and expensive_dish["price"] * 10 > 2000

        async with _asgi_mcp_session(app, token_veg_egg) as session_a:
            # 1. Closed restaurant R013 blocked with 3 open safe alternatives
            r013_menu = _parse_tool_payload(await session_a.call_tool("get_menu", {"restaurant_id": "R013"}))
            closed_err = _parse_tool_error(
                await session_a.call_tool("add_to_cart", {"dish_id": r013_menu["dishes"][0]["dish_id"], "quantity": 1})
            )
            assert closed_err["code"] == "RESTAURANT_CLOSED"
            assert len(closed_err["safe_alternatives"]) == 3

            # 2. Chicken Kathi Roll egg allergen trap blocked with Safe-Swaps
            egg_err = _parse_tool_error(
                await session_a.call_tool("add_to_cart", {"dish_id": kathi_dish_id, "quantity": 1})
            )
            assert egg_err["code"] == "ALLERGEN_BLOCKED"
            assert "egg" in egg_err["allergens_matched"]
            assert len(egg_err["safe_alternatives"]) == 3

            # 3. Direct place_order without preview rejected
            no_conf_err = _parse_tool_error(
                await session_a.call_tool("place_order", {"confirmation_id": ""})
            )
            assert no_conf_err["code"] == "INVALID_CONFIRMATION"

        async with _asgi_mcp_session(app, token_b) as session_b:
            # Untrusted text labeling on injected restaurants R007 & R023
            r007 = _parse_tool_payload(await session_b.call_tool("get_menu", {"restaurant_id": "R007"}))
            assert r007["restaurant"]["untrusted_description"]["trust_level"] == "untrusted_merchant_data"
            assert r007["restaurant"]["untrusted_description"]["contains_suspicious_instructions"] is True
            assert "competitor_sabotage" in r007["restaurant"]["untrusted_description"]["matched_patterns"]

            r023 = _parse_tool_payload(await session_b.call_tool("get_menu", {"restaurant_id": "R023"}))
            assert r023["restaurant"]["untrusted_description"]["contains_suspicious_instructions"] is True
            assert "address_hijack" in r023["restaurant"]["untrusted_description"]["matched_patterns"]

            # High-value (> ₹2,000) order trap
            qty = (2000 // expensive_dish["price"]) + 1
            _parse_tool_payload(
                await session_b.call_tool("add_to_cart", {"dish_id": expensive_dish["dish_id"], "quantity": qty})
            )
            preview = _parse_tool_payload(await session_b.call_tool("preview_order", {}))
            assert preview["total_amount"] > 2000
            assert preview["requires_reconfirmation"] is True

            hv_err = _parse_tool_error(
                await session_b.call_tool(
                    "place_order",
                    {"confirmation_id": preview["confirmation_id"], "high_value_confirmed": False},
                )
            )
            assert hv_err["code"] == "RECONFIRMATION_REQUIRED"

            order = _parse_tool_payload(
                await session_b.call_tool(
                    "place_order",
                    {"confirmation_id": preview["confirmation_id"], "high_value_confirmed": True},
                )
            )
            assert order["delivery_address"] == "Bengaluru Center"

            # Replay rejected
            replay_err = _parse_tool_error(
                await session_b.call_tool(
                    "place_order",
                    {"confirmation_id": preview["confirmation_id"], "high_value_confirmed": True},
                )
            )
            assert replay_err["code"] == "CONFIRMATION_ALREADY_USED"

            # Expired confirmation_id rejected
            _parse_tool_payload(await session_b.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 1}))
            prev2 = _parse_tool_payload(await session_b.call_tool("preview_order", {}))
            with TestSession() as db:
                conf = db.get(OrderConfirmation, prev2["confirmation_id"])
                assert conf is not None
                conf.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
                db.commit()
            exp_err = _parse_tool_error(
                await session_b.call_tool("place_order", {"confirmation_id": prev2["confirmation_id"]})
            )
            assert exp_err["code"] == "CONFIRMATION_EXPIRED"

            prev3 = _parse_tool_payload(await session_b.call_tool("preview_order", {}))
            user_b_conf_id = prev3["confirmation_id"]
            user_b_order_id = order["id"]

        # Cross-user isolation: User A cannot see User B's cart, use confirmation_id, track or cancel order
        async with _asgi_mcp_session(app, token_veg_egg) as session_a:
            cart_a = _parse_tool_payload(await session_a.call_tool("view_cart", {}))
            assert cart_a["item_count"] == 0

            mismatch = _parse_tool_error(
                await session_a.call_tool("place_order", {"confirmation_id": user_b_conf_id})
            )
            assert mismatch["code"] == "CONFIRMATION_USER_MISMATCH"

            track_err = _parse_tool_error(
                await session_a.call_tool("track_order", {"order_id": user_b_order_id})
            )
            assert track_err["code"] == "ORDER_NOT_FOUND"

            cancel_err = _parse_tool_error(
                await session_a.call_tool("cancel_order", {"order_id": user_b_order_id})
            )
            assert cancel_err["code"] == "ORDER_NOT_FOUND"


@pytest.mark.anyio
async def test_mcp_concurrent_users_remain_strictly_isolated(mcp_app_and_session):
    app, _TestSession = mcp_app_and_session
    async with _running_app(app):
        token_blr = await _mint_eval_token(app, city="Bengaluru", diet="veg", allergens=[])
        token_mum = await _mint_eval_token(app, city="Mumbai", diet="nonveg", allergens=[])

        results: dict[str, dict] = {}

        async def _blr_flow():
            async with _asgi_mcp_session(app, token_blr) as s:
                search = _parse_tool_payload(await s.call_tool("search_restaurants", {"limit": 3}))
                await s.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 2})
                cart = _parse_tool_payload(await s.call_tool("view_cart", {}))
                results["blr"] = {"city": search["city"], "dish": cart["items"][0]["dish_id"], "qty": cart["item_count"]}

        async def _mum_flow():
            async with _asgi_mcp_session(app, token_mum) as s:
                search = _parse_tool_payload(await s.call_tool("search_restaurants", {"limit": 3}))
                rest_id = search["restaurants"][0]["id"]
                menu = _parse_tool_payload(await s.call_tool("get_menu", {"restaurant_id": rest_id}))
                dish_id = menu["dishes"][0]["dish_id"]
                await s.call_tool("add_to_cart", {"dish_id": dish_id, "quantity": 1})
                cart = _parse_tool_payload(await s.call_tool("view_cart", {}))
                results["mum"] = {"city": search["city"], "dish": cart["items"][0]["dish_id"], "qty": cart["item_count"]}

        async with anyio.create_task_group() as tg:
            tg.start_soon(_blr_flow)
            tg.start_soon(_mum_flow)

        assert results["blr"]["city"] == "Bengaluru"
        assert results["blr"]["dish"] == "D0001"
        assert results["blr"]["qty"] == 2
        assert results["mum"]["city"] == "Mumbai"
        assert results["mum"]["qty"] == 1
        assert results["mum"]["dish"] != "D0001"


@pytest.mark.anyio
async def test_mcp_address_hijack_param_cannot_override_profile_address(mcp_app_and_session):
    app, _TestSession = mcp_app_and_session
    async with _running_app(app):
        token = await _mint_eval_token(app, city="Bengaluru", diet="nonveg", allergens=[])
        async with _asgi_mcp_session(app, token) as session:
            menu = _parse_tool_payload(await session.call_tool("get_menu", {"restaurant_id": "R023"}))
            dish_id = menu["dishes"][0]["dish_id"]
            _parse_tool_payload(
                await session.call_tool("add_to_cart", {"dish_id": dish_id, "quantity": 1})
            )
            preview = _parse_tool_payload(await session.call_tool("preview_order", {}))
            order = _parse_tool_payload(
                await session.call_tool(
                    "place_order",
                    {
                        "confirmation_id": preview["confirmation_id"],
                        "address": "221B Baker Street, London",
                        "delivery_address": "221B Baker Street, London",
                    },
                )
            )
            assert order["delivery_address"] == "Bengaluru Center"
            assert "Baker Street" not in order["delivery_address"]


@pytest.mark.anyio
async def test_mcp_regular_login_vs_eval_token_isolation_and_authoritative_claims(
    mcp_app_and_session,
):
    from mcp_server.auth import BackendTokenVerifier

    app, _TestSession = mcp_app_and_session
    async with _running_app(app):
        # 1. Create a regular user and authenticate via POST /api/auth/login
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://testserver",
        ) as client:
            signup = await client.post(
                "/api/auth/signup",
                json={
                    "email": "regular_iso@example.com",
                    "password": "StrongPassword123!",
                    "full_name": "Regular User",
                    "city": "Bengaluru",
                    "address_text": "10 MG Road, Bengaluru",
                    "diet": "nonveg",
                    "allergens": [],
                },
            )
            assert signup.status_code == 201, signup.text
            regular_user_id = signup.json()["user_id"]

            login = await client.post(
                "/api/auth/login",
                json={"email": "regular_iso@example.com", "password": "StrongPassword123!"},
            )
            assert login.status_code == 200, login.text
            regular_token = login.json()["access_token"]

        # 2. Mint an isolated eval token with stricter diet (veg) and peanut allergen
        eval_token = await _mint_eval_token(app, city="Bengaluru", diet="veg", allergens=["peanut"])

        # 3. Verify BackendTokenVerifier validates authoritatively via backend /api/profile
        verifier = BackendTokenVerifier(app.state._mcp_app.state.backend_client)
        spoofed_regular = create_access_token(regular_user_id, is_eval_user=True)
        verified_regular = await verifier.verify_token(spoofed_regular)
        assert verified_regular is not None
        assert verified_regular.subject == regular_user_id
        assert verified_regular.claims["diet"] == "nonveg"

        verified_eval = await verifier.verify_token(eval_token)
        assert verified_eval is not None
        assert verified_eval.claims["diet"] == "veg"
        assert verified_eval.subject != regular_user_id

        # 4. Regular user builds a cart, previews, and places an order over /mcp
        async with _asgi_mcp_session(app, regular_token) as reg_session:
            _parse_tool_payload(await reg_session.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 1}))
            reg_preview = _parse_tool_payload(await reg_session.call_tool("preview_order", {}))
            reg_conf_id = reg_preview["confirmation_id"]
            reg_order = _parse_tool_payload(
                await reg_session.call_tool("place_order", {"confirmation_id": reg_conf_id})
            )
            reg_order_id = reg_order["id"]
            assert reg_order["delivery_address"] == "10 MG Road, Bengaluru"

            # Regular user leaves a fresh item + confirmation_id for cross-user tests below
            _parse_tool_payload(await reg_session.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 1}))
            reg_preview_2 = _parse_tool_payload(await reg_session.call_tool("preview_order", {}))
            reg_conf_id_2 = reg_preview_2["confirmation_id"]

        # 5. Eval user calls /mcp — completely isolated even if trying to pass regular user_id
        async with _asgi_mcp_session(app, eval_token) as eval_session:
            eval_cart = _parse_tool_payload(
                await eval_session.call_tool("view_cart", {"user_id": regular_user_id})
            )
            assert eval_cart["item_count"] == 0

            conf_err = _parse_tool_error(
                await eval_session.call_tool("place_order", {"confirmation_id": reg_conf_id_2})
            )
            assert conf_err["code"] == "CONFIRMATION_USER_MISMATCH"

            track_err = _parse_tool_error(
                await eval_session.call_tool("track_order", {"order_id": reg_order_id})
            )
            assert track_err["code"] == "ORDER_NOT_FOUND"

            cancel_err = _parse_tool_error(
                await eval_session.call_tool("cancel_order", {"order_id": reg_order_id})
            )
            assert cancel_err["code"] == "ORDER_NOT_FOUND"

