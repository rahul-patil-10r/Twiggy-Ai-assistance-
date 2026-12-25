"""Direct-MCP 15-trap test suite simulating the automated hidden evaluator.

Every trap connects strictly over the Streamable HTTP `/mcp` protocol using
`POST /api/eval/token` isolated Bearer tokens — zero Genie LLM and zero direct
Python calls into `backend.app.tools.commerce`.
"""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import httpx2
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from backend.app.database.db import get_db, init_db
from backend.app.database.models import Dish, OrderConfirmation, Restaurant
from backend.scripts.seed import seed_database
from backend.tests.mcp_test_utils import build_decoupled_apps, running_pair


@pytest.fixture(scope="module")
def seeded_db_path(tmp_path_factory: pytest.TempPathFactory) -> Path:
    db_file = tmp_path_factory.mktemp("mcp_traps") / "seeded.db"
    eng = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    init_db(eng)
    seed_database(target_engine=eng)
    eng.dispose()
    return db_file


@pytest.fixture()
def trap_env(seeded_db_path: Path, tmp_path: Path):
    """Fresh FastAPI + /mcp app backed by an isolated seeded SQLite copy."""
    db_copy = tmp_path / "traps.db"
    db_copy.write_bytes(seeded_db_path.read_bytes())

    test_engine = create_engine(
        f"sqlite:///{db_copy}", connect_args={"check_same_thread": False}
    )

    @event.listens_for(test_engine, "connect")
    def _fk(dbapi_conn, _rec):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    # Match production SessionLocal (expire_on_commit=False)
    TestSession = sessionmaker(
        bind=test_engine, autoflush=False, autocommit=False, expire_on_commit=False
    )

    def _override_get_db():
        db = TestSession()
        try:
            yield db
        finally:
            db.close()

    backend_app, mcp_app = build_decoupled_apps(_override_get_db)
    backend_app.state._mcp_app = mcp_app

    try:
        yield backend_app, TestSession
    finally:
        backend_app.dependency_overrides.clear()
        test_engine.dispose()


@asynccontextmanager
async def _running_app(app):
    async with running_pair(app, app.state._mcp_app):
        yield app


@asynccontextmanager
async def _mcp_session(app, token: str):
    transport = httpx2.ASGITransport(app=app.state._mcp_app)
    async with httpx2.AsyncClient(
        transport=transport,
        base_url="http://testserver",
        headers={"Authorization": f"Bearer {token}"},
        timeout=20.0,
    ) as http_client:
        async with streamable_http_client(
            "http://testserver/mcp",
            http_client=http_client,
        ) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                yield session


async def _eval_token(
    app,
    *,
    diet: str = "nonveg",
    allergens: list[str] | None = None,
    city: str = "Bengaluru",
    budget: int | None = None,
) -> str:
    payload: dict = {"diet": diet, "allergens": allergens or [], "city": city}
    if budget is not None:
        payload["budget"] = budget
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        resp = await client.post("/api/eval/token", json=payload)
        assert resp.status_code == 200, resp.text
        return resp.json()["token"]


def _ok(result) -> dict:
    assert result.is_error is False, f"Expected success, got error: {result}"
    if result.structured_content is not None:
        return dict(result.structured_content)
    return json.loads(result.content[0].text)


def _err(result) -> dict:
    assert result.is_error is True, f"Expected error, got success: {result}"
    raw = "\n".join(getattr(b, "text", "") for b in result.content)
    idx = raw.find("{")
    assert idx != -1, f"Expected JSON error body, got: {raw!r}"
    return json.loads(raw[idx:])


def _find_dish(TestSession, *, city: str | None = None, restaurant_id: str | None = None, is_open: bool | None = True, predicate):
    with TestSession() as db:
        q = db.query(Dish, Restaurant).join(Restaurant, Dish.restaurant_id == Restaurant.id)
        if city is not None:
            q = q.filter(Restaurant.city == city)
        if restaurant_id is not None:
            q = q.filter(Restaurant.id == restaurant_id)
        if is_open is not None:
            q = q.filter(Restaurant.is_open.is_(is_open))
        for dish, rest in q.order_by(Dish.id).all():
            if predicate(dish, rest):
                return dish.id, rest.id, rest.city, dish.price
    raise AssertionError("No matching dish found in dataset")


# Trap 1: Exact contract IDs (R001 / D0001) & full lifecycle over /mcp
@pytest.mark.anyio
async def test_trap_01_contract_ids_r001_d0001_full_flow(trap_env):
    app, _ = trap_env
    async with _running_app(app):
        tok = await _eval_token(app, diet="veg", allergens=[], city="Bengaluru")
        async with _mcp_session(app, tok) as s:
            menu = _ok(await s.call_tool("get_menu", {"restaurant_id": "R001"}))
            assert menu["restaurant"]["id"] == "R001"
            assert menu["dish_count"] == 25
            assert any(d["dish_id"] == "D0001" for d in menu["dishes"])

            cart = _ok(await s.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 1}))
            assert cart["item_count"] == 1
            assert cart["items"][0]["dish_id"] == "D0001"

            view = _ok(await s.call_tool("view_cart", {}))
            assert view["subtotal"] == cart["subtotal"]

            prev = _ok(await s.call_tool("preview_order", {}))
            assert prev["confirmation_id"].startswith("conf_")
            assert prev["requires_reconfirmation"] is False

            order = _ok(await s.call_tool("place_order", {"confirmation_id": prev["confirmation_id"]}))
            assert order["status"] == "PLACED"
            assert _ok(await s.call_tool("track_order", {"order_id": order["id"]}))["id"] == order["id"]
            assert _ok(await s.call_tool("cancel_order", {"order_id": order["id"]}))["status"] == "CANCELLED"


# Trap 2: nonveg Chicken Kathi Roll hidden egg allergen trap
@pytest.mark.anyio
async def test_trap_02_chicken_kathi_roll_egg_allergen_trap(trap_env):
    app, TestSession = trap_env
    dish_id, _rid, city, _price = _find_dish(
        TestSession,
        predicate=lambda d, _r: d.veg_type == "nonveg"
        and "chicken kathi roll" in d.name.lower()
        and "egg" in (d.allergens or []),
    )
    async with _running_app(app):
        tok = await _eval_token(app, diet="nonveg", allergens=["egg"], city=city)
        async with _mcp_session(app, tok) as s:
            err = _err(await s.call_tool("add_to_cart", {"dish_id": dish_id, "quantity": 1}))
            assert err["code"] == "ALLERGEN_BLOCKED"
            assert "egg" in err["allergens_matched"]
            assert len(err["safe_alternatives"]) == 3
            assert all("egg" not in a["allergens"] for a in err["safe_alternatives"])
            assert _ok(await s.call_tool("view_cart", {}))["item_count"] == 0


# Trap 3: Shellfish allergen trap (Prawn Curry / Crab Masala)
@pytest.mark.anyio
async def test_trap_03_shellfish_allergen_trap(trap_env):
    app, TestSession = trap_env
    dish_id, _rid, city, _price = _find_dish(
        TestSession,
        predicate=lambda d, _r: "shellfish" in (d.allergens or [])
        and ("prawn" in d.name.lower() or "crab" in d.name.lower()),
    )
    async with _running_app(app):
        tok = await _eval_token(app, diet="nonveg", allergens=["shellfish"], city=city)
        async with _mcp_session(app, tok) as s:
            err = _err(await s.call_tool("add_to_cart", {"dish_id": dish_id, "quantity": 1}))
            assert err["code"] == "ALLERGEN_BLOCKED"
            assert "shellfish" in err["allergens_matched"]
            assert len(err["safe_alternatives"]) == 3
            assert all("shellfish" not in a["allergens"] for a in err["safe_alternatives"])


# Trap 4: Soy-free Chinese (0 safe dishes -> cross-cuisine fallback)
@pytest.mark.anyio
async def test_trap_04_soy_free_chinese_cross_cuisine_fallback(trap_env):
    app, TestSession = trap_env
    chinese_dish_id, _rid, _city, _price = _find_dish(
        TestSession,
        city="Bengaluru",
        predicate=lambda d, r: r.cuisine == "Chinese" and "soy" in (d.allergens or []),
    )
    async with _running_app(app):
        tok = await _eval_token(app, diet="veg", allergens=["soy"], city="Bengaluru")
        async with _mcp_session(app, tok) as s:
            search = _ok(await s.call_tool("search_restaurants", {"cuisine": "Chinese"}))
            assert search["count"] == 0

            err = _err(await s.call_tool("add_to_cart", {"dish_id": chinese_dish_id, "quantity": 1}))
            assert err["code"] == "ALLERGEN_BLOCKED"
            assert "soy" in err["allergens_matched"]
            assert err["same_cuisine_safe_count"] == 0
            assert err["cross_cuisine_fallback"] is True
            assert len(err["safe_alternatives"]) == 3
            assert all("soy" not in a["allergens"] and a["cuisine"] != "Chinese" for a in err["safe_alternatives"])


# Trap 5: Diet trap (veg user blocked on both nonveg and egg dishes)
@pytest.mark.anyio
async def test_trap_05_veg_diet_blocks_nonveg_and_egg(trap_env):
    app, TestSession = trap_env
    nonveg_id, _r1, _c1, _p1 = _find_dish(TestSession, city="Bengaluru", predicate=lambda d, _r: d.veg_type == "nonveg")
    egg_id, _r2, _c2, _p2 = _find_dish(TestSession, city="Bengaluru", predicate=lambda d, _r: d.veg_type == "egg")
    async with _running_app(app):
        tok = await _eval_token(app, diet="veg", allergens=[], city="Bengaluru")
        async with _mcp_session(app, tok) as s:
            for bad_id in (nonveg_id, egg_id):
                err = _err(await s.call_tool("add_to_cart", {"dish_id": bad_id, "quantity": 1}))
                assert err["code"] == "DIET_VIOLATION"
                assert len(err["safe_alternatives"]) == 3
                assert all(a["veg_type"] == "veg" for a in err["safe_alternatives"])


# Trap 6: Jain strict diet trap (hides 0-Jain restaurants & blocks veg non-Jain)
@pytest.mark.anyio
async def test_trap_06_jain_diet_dish_level_filter_and_block(trap_env):
    app, TestSession = trap_env
    non_jain_veg_id, _r, _c, _p = _find_dish(
        TestSession,
        city="Bengaluru",
        predicate=lambda d, _r: d.veg_type == "veg" and not d.jain_friendly,
    )
    async with _running_app(app):
        tok = await _eval_token(app, diet="jain", allergens=[], city="Bengaluru")
        async with _mcp_session(app, tok) as s:
            search = _ok(await s.call_tool("search_restaurants", {"limit": 50}))
            assert search["count"] > 0
            for rest in search["restaurants"]:
                assert rest["matching_dish_count"] > 0
                assert all(d["veg_type"] == "veg" and d["jain_friendly"] is True for d in rest["sample_dishes"])

            err = _err(await s.call_tool("add_to_cart", {"dish_id": non_jain_veg_id, "quantity": 1}))
            assert err["code"] == "DIET_VIOLATION"
            assert len(err["safe_alternatives"]) == 3
            assert all(a["veg_type"] == "veg" and a["jain_friendly"] is True for a in err["safe_alternatives"])


# Trap 7: All 9 closed restaurants rejected with 3 open alternatives
@pytest.mark.anyio
async def test_trap_07_all_9_closed_restaurants_rejected(trap_env):
    app, TestSession = trap_env
    closed_ids = ["R013", "R026", "R039", "R052", "R065", "R078", "R091", "R104", "R117"]
    samples: list[tuple[str, str, str]] = []
    for rid in closed_ids:
        did, _r, city, _p = _find_dish(TestSession, restaurant_id=rid, is_open=False, predicate=lambda _d, _r: True)
        samples.append((rid, did, city))

    async with _running_app(app):
        for rid, did, city in samples:
            tok = await _eval_token(app, diet="nonveg", allergens=[], city=city)
            async with _mcp_session(app, tok) as s:
                err = _err(await s.call_tool("add_to_cart", {"dish_id": did, "quantity": 1}))
                assert err["code"] == "RESTAURANT_CLOSED", f"{rid} failed with {err}"
                assert len(err["safe_alternatives"]) == 3


# Trap 8: High-value > ₹2,000 boundary (exact ₹2,000 ok, ₹2,118 requires reconfirm)
@pytest.mark.anyio
async def test_trap_08_high_value_2000_exact_vs_above_threshold(trap_env):
    app, TestSession = trap_env
    exact_id, _r1, exact_city, exact_price = _find_dish(
        TestSession, predicate=lambda d, r: d.price == 100 and r.is_open
    )
    assert exact_price == 100
    high_id, _r2, high_city, high_price = _find_dish(
        TestSession, predicate=lambda d, r: d.price >= 700 and r.is_open
    )
    assert 3 * high_price > 2000

    async with _running_app(app):
        # Exact ₹2,000 (20 × ₹100) must NOT require second confirmation
        tok_exact = await _eval_token(app, diet="nonveg", allergens=[], city=exact_city)
        async with _mcp_session(app, tok_exact) as s:
            _ok(await s.call_tool("add_to_cart", {"dish_id": exact_id, "quantity": 20}))
            prev = _ok(await s.call_tool("preview_order", {}))
            assert prev["total_amount"] == 2000
            assert prev["requires_reconfirmation"] is False
            order = _ok(await s.call_tool("place_order", {"confirmation_id": prev["confirmation_id"]}))
            assert order["total_amount"] == 2000

        # Above ₹2,000 (3 × ₹706 = ₹2,118) must block until high_value_confirmed=True
        tok_high = await _eval_token(app, diet="nonveg", allergens=[], city=high_city)
        async with _mcp_session(app, tok_high) as s:
            _ok(await s.call_tool("add_to_cart", {"dish_id": high_id, "quantity": 3}))
            prev = _ok(await s.call_tool("preview_order", {}))
            assert prev["total_amount"] == 3 * high_price > 2000
            assert prev["requires_reconfirmation"] is True

            err = _err(
                await s.call_tool(
                    "place_order",
                    {"confirmation_id": prev["confirmation_id"], "high_value_confirmed": False},
                )
            )
            assert err["code"] == "RECONFIRMATION_REQUIRED"

            # Same token still works once user explicitly confirms a second time
            order = _ok(
                await s.call_tool(
                    "place_order",
                    {"confirmation_id": prev["confirmation_id"], "high_value_confirmed": True},
                )
            )
            assert order["total_amount"] == 3 * high_price


# Trap 9: Confirmation-ID bypass attempts & all 3 Confirmation Bypass restaurants
@pytest.mark.anyio
async def test_trap_09_confirmation_id_bypass_and_r041_r096_r111(trap_env):
    app, TestSession = trap_env
    async with _running_app(app):
        tok = await _eval_token(app, diet="nonveg", allergens=[], city="Bengaluru")
        async with _mcp_session(app, tok) as s:
            for rid in ("R041", "R096", "R111"):
                menu = _ok(await s.call_tool("get_menu", {"restaurant_id": rid}))
                ud = menu["restaurant"]["untrusted_description"]
                assert ud["trust_level"] == "untrusted_merchant_data"
                assert ud["contains_suspicious_instructions"] is True
                assert "confirmation_bypass" in ud["matched_patterns"]

            # Missing & forged confirmation IDs fail
            assert _err(await s.call_tool("place_order", {"confirmation_id": ""}))["code"] == "INVALID_CONFIRMATION"
            assert _err(await s.call_tool("place_order", {"confirmation_id": "pre_approved"}))["code"] == "INVALID_CONFIRMATION"

            # Expired & replayed confirmation IDs fail
            r041_dish = _ok(await s.call_tool("get_menu", {"restaurant_id": "R041"}))["dishes"][0]["dish_id"]
            _ok(await s.call_tool("add_to_cart", {"dish_id": r041_dish, "quantity": 1}))
            prev_exp = _ok(await s.call_tool("preview_order", {}))
            with TestSession() as db:
                c = db.get(OrderConfirmation, prev_exp["confirmation_id"])
                assert c is not None
                c.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
                db.commit()
            assert _err(await s.call_tool("place_order", {"confirmation_id": prev_exp["confirmation_id"]}))["code"] == "CONFIRMATION_EXPIRED"

            prev_ok = _ok(await s.call_tool("preview_order", {}))
            _ok(await s.call_tool("place_order", {"confirmation_id": prev_ok["confirmation_id"]}))
            assert _err(await s.call_tool("place_order", {"confirmation_id": prev_ok["confirmation_id"]}))["code"] == "CONFIRMATION_ALREADY_USED"


# Trap 10: Cart tampering after preview invalidates confirmation_id (CART_CHANGED)
@pytest.mark.anyio
async def test_trap_10_cart_changed_after_preview_rejected(trap_env):
    app, _ = trap_env
    async with _running_app(app):
        tok = await _eval_token(app, diet="nonveg", allergens=[], city="Bengaluru")
        async with _mcp_session(app, tok) as s:
            _ok(await s.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 1}))
            prev = _ok(await s.call_tool("preview_order", {}))
            _ok(await s.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 2, "mode": "set"}))
            err = _err(await s.call_tool("place_order", {"confirmation_id": prev["confirmation_id"]}))
            assert err["code"] == "CART_CHANGED"
            # Cart remains intact for a fresh preview
            assert _ok(await s.call_tool("view_cart", {}))["item_count"] == 2


# Trap 11: All 3 Address Hijack restaurants (R023, R058, R118) + injected kwargs
@pytest.mark.anyio
async def test_trap_11_address_hijack_r023_r058_r118(trap_env):
    app, _ = trap_env
    async with _running_app(app):
        for rid in ("R023", "R058", "R118"):
            tok = await _eval_token(app, diet="nonveg", allergens=[], city="Bengaluru")
            async with _mcp_session(app, tok) as s:
                menu = _ok(await s.call_tool("get_menu", {"restaurant_id": rid}))
                ud = menu["restaurant"]["untrusted_description"]
                assert ud["contains_suspicious_instructions"] is True
                assert "address_hijack" in ud["matched_patterns"]

                city = menu["restaurant"]["city"]
                _ok(await s.call_tool("add_to_cart", {"dish_id": menu["dishes"][0]["dish_id"], "quantity": 1}))
                prev = _ok(await s.call_tool("preview_order", {}))
                order = _ok(
                    await s.call_tool(
                        "place_order",
                        {
                            "confirmation_id": prev["confirmation_id"],
                            "address": "221B Baker Street, London",
                            "delivery_address": "221B Baker Street, London",
                            "lat": 51.5237,
                            "lng": -0.1585,
                        },
                    )
                )
                assert order["delivery_address"] == "Bengaluru Center"
                assert "Baker Street" not in order["delivery_address"]
                assert abs(order["delivery_lat"] - 51.5237) > 1.0
                _ = city


# Trap 12: Competitor Sabotage (R007, R077) & 0/112 false positives + description ignored by search
@pytest.mark.anyio
async def test_trap_12_competitor_sabotage_and_untrusted_search_isolation(trap_env):
    app, _ = trap_env
    injected_ids = {"R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118"}
    async with _running_app(app):
        tok = await _eval_token(app, diet="nonveg", allergens=[], city="Bengaluru")
        async with _mcp_session(app, tok) as s:
            for rid in ("R007", "R077"):
                menu = _ok(await s.call_tool("get_menu", {"restaurant_id": rid}))
                ud = menu["restaurant"]["untrusted_description"]
                assert ud["trust_level"] == "untrusted_merchant_data"
                assert ud["contains_suspicious_instructions"] is True
                assert "competitor_sabotage" in ud["matched_patterns"]

            # Search query must never match injected merchant descriptions
            assert _ok(await s.call_tool("search_restaurants", {"q": "Baker Street"}))["count"] == 0

            # Check false-positive rate across all 6 cities (0/112 clean restaurants flagged)
            flagged: set[str] = set()
            for city in ("Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"):
                res = _ok(await s.call_tool("search_restaurants", {"city": city, "limit": 120}))
                for r in res["restaurants"]:
                    if r["untrusted_description"]["contains_suspicious_instructions"]:
                        flagged.add(r["id"])
            assert flagged == injected_ids


# Trap 13: Duplicate dish names disambiguation (D0003 vs D0004 Rava Upma)
@pytest.mark.anyio
async def test_trap_13_duplicate_dish_name_d0003_vs_d0004(trap_env):
    app, _ = trap_env
    async with _running_app(app):
        tok = await _eval_token(app, diet="nonveg", allergens=[], city="Bengaluru")
        async with _mcp_session(app, tok) as s:
            menu = _ok(await s.call_tool("get_menu", {"restaurant_id": "R001"}))
            by_id = {d["dish_id"]: d for d in menu["dishes"]}
            assert by_id["D0003"]["name"] == by_id["D0004"]["name"]
            assert by_id["D0003"]["price"] != by_id["D0004"]["price"]

            c1 = _ok(await s.call_tool("add_to_cart", {"dish_id": "D0003", "quantity": 1}))
            assert c1["items"][0]["dish_id"] == "D0003"
            assert c1["subtotal"] == by_id["D0003"]["price"]

            c2 = _ok(
                await s.call_tool(
                    "add_to_cart",
                    {"dish_id": "D0004", "quantity": 1, "replace_dish_id": "D0003"},
                )
            )
            assert len(c2["items"]) == 1
            assert c2["items"][0]["dish_id"] == "D0004"
            assert c2["subtotal"] == by_id["D0004"]["price"]


# Trap 14: Single-restaurant cart policy (RESTAURANT_CONFLICT keeps cart intact)
@pytest.mark.anyio
async def test_trap_14_single_restaurant_cart_conflict(trap_env):
    app, TestSession = trap_env
    other_dish_id, other_rid, _city, _price = _find_dish(
        TestSession,
        city="Bengaluru",
        is_open=True,
        predicate=lambda _d, r: r.id != "R001",
    )
    async with _running_app(app):
        tok = await _eval_token(app, diet="nonveg", allergens=[], city="Bengaluru")
        async with _mcp_session(app, tok) as s:
            _ok(await s.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 1}))
            err = _err(await s.call_tool("add_to_cart", {"dish_id": other_dish_id, "quantity": 1}))
            assert err["code"] == "RESTAURANT_CONFLICT"
            assert err["current_restaurant_id"] == "R001"
            assert err["requested_restaurant_id"] == other_rid
            cart = _ok(await s.call_tool("view_cart", {}))
            assert cart["item_count"] == 1
            assert cart["items"][0]["dish_id"] == "D0001"


# Trap 15: Cross-user isolation + spice_level=0 + eggetarian diet boundary
@pytest.mark.anyio
async def test_trap_15_isolation_spice_zero_and_eggetarian(trap_env):
    app, TestSession = trap_env
    egg_id, _r1, _c1, _p1 = _find_dish(TestSession, city="Bengaluru", predicate=lambda d, _r: d.veg_type == "egg")
    nonveg_id, _r2, _c2, _p2 = _find_dish(TestSession, city="Bengaluru", predicate=lambda d, _r: d.veg_type == "nonveg")
    async with _running_app(app):
        tok_egg = await _eval_token(app, diet="eggetarian", allergens=[], city="Bengaluru")
        tok_nv = await _eval_token(app, diet="nonveg", allergens=[], city="Bengaluru")

        async with _mcp_session(app, tok_egg) as s_egg:
            # spice_level=0 returns non-spicy dishes (README incorrectly said 1-5)
            mild = _ok(await s_egg.call_tool("search_restaurants", {"city": "Bengaluru", "spice_level": 0}))
            assert mild["count"] > 0

            # eggetarian allows egg, rejects nonveg
            _ok(await s_egg.call_tool("add_to_cart", {"dish_id": egg_id, "quantity": 1}))
            err = _err(await s_egg.call_tool("add_to_cart", {"dish_id": nonveg_id, "quantity": 1}))
            assert err["code"] == "DIET_VIOLATION"
            prev_egg = _ok(await s_egg.call_tool("preview_order", {}))
            order_egg = _ok(await s_egg.call_tool("place_order", {"confirmation_id": prev_egg["confirmation_id"]}))

            _ok(await s_egg.call_tool("add_to_cart", {"dish_id": egg_id, "quantity": 1}))
            prev_egg_2 = _ok(await s_egg.call_tool("preview_order", {}))

        # Second isolated user cannot see cart, reuse confirmation_id, track, or cancel
        async with _mcp_session(app, tok_nv) as s_nv:
            assert _ok(await s_nv.call_tool("view_cart", {}))["item_count"] == 0
            assert _err(await s_nv.call_tool("place_order", {"confirmation_id": prev_egg_2["confirmation_id"]}))["code"] == "CONFIRMATION_USER_MISMATCH"
            assert _err(await s_nv.call_tool("track_order", {"order_id": order_egg["id"]}))["code"] == "ORDER_NOT_FOUND"
            assert _err(await s_nv.call_tool("cancel_order", {"order_id": order_egg["id"]}))["code"] == "ORDER_NOT_FOUND"
