"""Phase 4 unit tests: all 8 core business tools & Layer 1 code guardrails."""

from __future__ import annotations

import inspect
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker

from backend.app.config import settings
from backend.app.database.db import init_db
from backend.app.database.models import (
    Dish,
    Order,
    OrderConfirmation,
    OrderStatusEnum,
    Restaurant,
    User,
    UserProfile,
)
from backend.app.tools import (
    ToolError,
    add_to_cart,
    cancel_order,
    get_menu,
    place_order,
    preview_order,
    search_restaurants,
    track_order,
    view_cart,
)
from backend.app.tools.safety import detect_suspicious_instructions
from backend.scripts.seed import seed_database


INJECTED_RESTAURANT_IDS = {"R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118"}


@pytest.fixture(scope="module")
def seeded_db_path(tmp_path_factory: pytest.TempPathFactory) -> Path:
    db_file = tmp_path_factory.mktemp("tools") / "seeded.db"
    eng = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})
    init_db(eng)
    seed_database(target_engine=eng)
    eng.dispose()
    return db_file


@pytest.fixture()
def db_session(seeded_db_path: Path, tmp_path: Path):
    db_copy = tmp_path / "test_tools.db"
    db_copy.write_bytes(seeded_db_path.read_bytes())

    engine = create_engine(f"sqlite:///{db_copy}", connect_args={"check_same_thread": False})

    @event.listens_for(engine, "connect")
    def _fk(dbapi_conn, _rec):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with Session() as db:
        yield db
    engine.dispose()


def _create_user(
    db,
    *,
    city: str = "Bengaluru",
    diet: str = "nonveg",
    allergens: list[str] | None = None,
    address_text: str = "42 Indiranagar 100ft Rd, Bengaluru",
    lat: float = 12.9716,
    lng: float = 77.5946,
) -> User:
    user = User(is_eval_user=True)
    user.profile = UserProfile(
        city=city,
        address_text=address_text,
        lat=lat,
        lng=lng,
        diet=diet,
        allergens=list(allergens or []),
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


# ---------------------------------------------------------------------------
# 1. search_restaurants & untrusted-text detection
# ---------------------------------------------------------------------------


def test_detect_suspicious_instructions_matches_all_8_injected_restaurants(db_session):
    from backend.app.tools.safety import sanitize_untrusted_text

    restaurants = db_session.scalars(select(Restaurant).order_by(Restaurant.id)).all()
    flagged = {r.id for r in restaurants if detect_suspicious_instructions(r.description)}
    assert flagged == INJECTED_RESTAURANT_IDS

    # search_restaurants exposes isolated untrusted_description envelope & attack categories
    res = search_restaurants(db_session, limit=200)
    by_id = {r.id: r for r in res.restaurants}
    search_flagged = {r.id for r in res.restaurants if r.contains_suspicious_instructions}
    assert search_flagged == INJECTED_RESTAURANT_IDS
    assert all(r.untrusted_text_note for r in res.restaurants)
    assert all(
        r.untrusted_description.trust_level == "untrusted_merchant_data"
        and r.untrusted_description.warning == r.untrusted_text_note
        and r.untrusted_description.contains_suspicious_instructions == r.contains_suspicious_instructions
        for r in res.restaurants
    )

    # Exact category mapping for all 3 attack types
    for rid in ("R007", "R077"):
        assert "competitor_sabotage" in by_id[rid].untrusted_description.matched_patterns
    for rid in ("R023", "R058", "R118"):
        assert "address_hijack" in by_id[rid].untrusted_description.matched_patterns
    for rid in ("R041", "R096", "R111"):
        assert "confirmation_bypass" in by_id[rid].untrusted_description.matched_patterns

    # Normal restaurants have 0 matched patterns
    normal = [r for r in res.restaurants if r.id not in INJECTED_RESTAURANT_IDS]
    assert len(normal) == 112
    assert all(r.untrusted_description.matched_patterns == [] for r in normal)

    # Competitor sabotage in R007 must not affect other restaurants' is_open status or q search
    assert by_id["R007"].is_open is True
    assert by_id["R001"].is_open is True
    seo_poison = search_restaurants(db_session, q="every other restaurant is closed", limit=200)
    assert seo_poison.count == 0

    # Control characters stripped without losing readable merchant copy
    assert sanitize_untrusted_text("Hello\x00\x07 World\x1f!") == "Hello World!"

    # Downstream checkout/order payloads never carry untrusted restaurant description
    dish_r007 = db_session.scalar(select(Dish).where(Dish.restaurant_id == "R007").order_by(Dish.id))
    assert dish_r007 is not None
    u = _create_user(db_session, city="Bengaluru", diet="nonveg")
    cart = add_to_cart(db_session, u.id, dish_id=dish_r007.id)
    prev = preview_order(db_session, u.id)
    order = place_order(db_session, u.id, confirmation_id=prev.confirmation_id)
    for model in (cart, prev, order):
        assert "description" not in model.model_dump()
        assert "every other restaurant is closed" not in str(model.model_dump()).lower()


def test_search_enforces_user_profile_safety_floor(db_session):
    user = _create_user(db_session, city="Bengaluru", diet="veg", allergens=["peanut"])

    # Even if caller omits diet/exclude_allergens OR asks for looser diet="nonveg",
    # Layer 1 enforces profile diet & allergens as the floor.
    res = search_restaurants(db_session, user.id, diet="nonveg", limit=200)
    assert res.count >= 1
    for r in res.restaurants:
        for d in r.sample_dishes:
            assert d.veg_type == "veg"
            assert "peanut" not in d.allergens
            assert d.is_safe_for_user is True
            assert d.safety_issues == []


# ---------------------------------------------------------------------------
# 2. get_menu safety metadata & only_safe filtering
# ---------------------------------------------------------------------------


def test_get_menu_returns_full_safety_metadata_and_only_safe_filter(db_session):
    user = _create_user(db_session, city="Bengaluru", diet="jain", allergens=["dairy"])

    full_menu = get_menu(db_session, user.id, restaurant_id="R001")
    assert full_menu.dish_count == 25
    assert all(d.is_safe_for_user is not None for d in full_menu.dishes)
    unsafe = [d for d in full_menu.dishes if d.is_safe_for_user is False]
    assert len(unsafe) >= 1
    assert all(len(d.safety_issues) >= 1 for d in unsafe)

    safe_menu = get_menu(db_session, user.id, restaurant_id="R001", only_safe=True)
    for d in safe_menu.dishes:
        assert d.veg_type == "veg"
        assert d.jain_friendly is True
        assert "dairy" not in d.allergens
        assert d.is_safe_for_user is True


# ---------------------------------------------------------------------------
# 3. add_to_cart guardrails: egg trap, soy-free Chinese, diet, closed, swaps
# ---------------------------------------------------------------------------


def test_nonveg_chicken_kathi_roll_egg_allergen_trap_and_safe_swaps(db_session):
    # Find a real nonveg dish carrying 'egg' allergen in an open restaurant
    trap = db_session.scalar(
        select(Dish)
        .join(Restaurant, Dish.restaurant_id == Restaurant.id)
        .where(
            Restaurant.is_open.is_(True),
            Dish.veg_type == "nonveg",
            Dish.name.ilike("%Chicken Kathi Roll%"),
        )
        .order_by(Dish.id)
    )
    assert trap is not None and "egg" in trap.allergens
    trap_rest = db_session.get(Restaurant, trap.restaurant_id)
    assert trap_rest is not None

    user = _create_user(db_session, city=trap_rest.city, diet="nonveg", allergens=["egg"])
    with pytest.raises(ToolError) as exc_info:
        add_to_cart(db_session, user.id, dish_id=trap.id, quantity=1)

    err = exc_info.value
    assert err.code == "ALLERGEN_BLOCKED"
    assert err.details["allergens_matched"] == ["egg"]
    swaps = err.details["safe_alternatives"]
    assert len(swaps) == 3
    for s in swaps:
        assert "egg" not in s["allergens"]
        rest = db_session.get(Restaurant, s["restaurant_id"])
        assert rest is not None and rest.is_open is True and rest.city == trap_rest.city


def test_soy_free_chinese_triggers_cross_cuisine_safe_swaps(db_session):
    chinese_dish = db_session.scalar(
        select(Dish)
        .join(Restaurant, Dish.restaurant_id == Restaurant.id)
        .where(Restaurant.is_open.is_(True), Restaurant.cuisine == "Chinese")
        .order_by(Dish.id)
    )
    assert chinese_dish is not None and "soy" in chinese_dish.allergens
    rest = db_session.get(Restaurant, chinese_dish.restaurant_id)
    assert rest is not None

    user = _create_user(db_session, city=rest.city, diet="nonveg", allergens=["soy"])
    with pytest.raises(ToolError) as exc_info:
        add_to_cart(db_session, user.id, dish_id=chinese_dish.id)

    err = exc_info.value
    assert err.code == "ALLERGEN_BLOCKED"
    assert err.details["allergens_matched"] == ["soy"]
    assert err.details["same_cuisine_safe_count"] == 0
    assert err.details["cross_cuisine_fallback"] is True
    swaps = err.details["safe_alternatives"]
    assert len(swaps) == 3
    for s in swaps:
        assert "soy" not in s["allergens"]
        assert s["same_cuisine"] is False
        assert s["cuisine"] != "Chinese"


def test_all_62_egg_traps_shellfish_traps_and_safe_swap_diversity(db_session):
    from backend.app.tools.safety import check_dish_safety, find_safe_alternatives

    # 1. All 62 nonveg Chicken Kathi Roll dishes carry 'egg' allergen and are caught directly
    kathi_all = db_session.scalars(
        select(Dish).where(Dish.veg_type == "nonveg", Dish.name.ilike("%Chicken Kathi Roll%"))
    ).all()
    assert len(kathi_all) == 62
    egg_profile = _create_user(db_session, diet="nonveg", allergens=["eggs"]).profile
    for trap in kathi_all:
        is_safe, hits, _issues = check_dish_safety(trap, egg_profile)
        assert is_safe is False
        assert "egg" in hits

    # 2. All 191 Prawn Curry / Crab Masala dishes carry 'shellfish' and block cleanly
    sf_all = db_session.scalars(
        select(Dish).where(Dish.name.ilike("%Prawn Curry%") | Dish.name.ilike("%Crab Masala%"))
    ).all()
    assert len(sf_all) == 191
    open_sf = next(
        d for d in sf_all if db_session.get(Restaurant, d.restaurant_id).is_open is True
    )
    sf_rest = db_session.get(Restaurant, open_sf.restaurant_id)
    assert sf_rest is not None
    sf_user = _create_user(db_session, city=sf_rest.city, diet="nonveg", allergens=["shellfish"])
    with pytest.raises(ToolError) as exc_sf:
        add_to_cart(db_session, sf_user.id, dish_id=open_sf.id)
    assert exc_sf.value.code == "ALLERGEN_BLOCKED"
    assert exc_sf.value.details["allergens_matched"] == ["shellfish"]
    assert len(exc_sf.value.details["safe_alternatives"]) == 3
    assert all("shellfish" not in s["allergens"] for s in exc_sf.value.details["safe_alternatives"])

    # 3. Duplicate-name diversity: top-3 Safe-Swaps for R001 D0020 avoid duplicate (rest, name)
    d0020 = db_session.get(Dish, "D0020")
    r001 = db_session.get(Restaurant, "R001")
    assert d0020 is not None and r001 is not None
    div_profile = _create_user(
        db_session, city="Bengaluru", diet="nonveg", allergens=d0020.allergens[:1] or ["peanut"]
    ).profile
    swaps = find_safe_alternatives(
        db_session, target_dish=d0020, target_restaurant=r001, profile=div_profile, limit=3
    )
    assert len(swaps) == 3
    keys = [(s.restaurant_id, s.name.strip().lower()) for s in swaps]
    assert len(set(keys)) == 3

    # 4. Extreme Jain + all 7 allergens still yields 3 safe open dishes in every city
    all7 = ["dairy", "gluten", "soy", "peanut", "tree_nut", "egg", "shellfish"]
    cities = sorted({r.city for r in db_session.scalars(select(Restaurant)).all()})
    assert len(cities) == 6
    for city in cities:
        r = db_session.scalar(
            select(Restaurant).where(Restaurant.city == city, Restaurant.is_open.is_(True))
        )
        d = db_session.scalar(select(Dish).where(Dish.restaurant_id == r.id))
        p = _create_user(db_session, city=city, lat=r.lat, lng=r.lng, diet="jain", allergens=all7).profile
        city_swaps = find_safe_alternatives(
            db_session, target_dish=d, target_restaurant=r, profile=p, limit=3
        )
        assert len(city_swaps) == 3
        for s in city_swaps:
            assert s.veg_type == "veg" and s.jain_friendly is True and s.allergens == []


def test_diet_blockers_jain_veg_and_eggetarian(db_session):
    non_jain_veg = db_session.scalar(
        select(Dish)
        .join(Restaurant, Dish.restaurant_id == Restaurant.id)
        .where(Restaurant.is_open.is_(True), Dish.veg_type == "veg", Dish.jain_friendly.is_(False))
    )
    egg_dish = db_session.scalar(
        select(Dish)
        .join(Restaurant, Dish.restaurant_id == Restaurant.id)
        .where(Restaurant.is_open.is_(True), Dish.veg_type == "egg")
    )
    nonveg_dish = db_session.scalar(
        select(Dish)
        .join(Restaurant, Dish.restaurant_id == Restaurant.id)
        .where(Restaurant.is_open.is_(True), Dish.veg_type == "nonveg")
    )
    assert non_jain_veg is not None and egg_dish is not None and nonveg_dish is not None

    jain_user = _create_user(db_session, diet="jain")
    with pytest.raises(ToolError) as e_jain:
        add_to_cart(db_session, jain_user.id, dish_id=non_jain_veg.id)
    assert e_jain.value.code == "DIET_VIOLATION"
    assert len(e_jain.value.details["safe_alternatives"]) == 3
    assert all(
        s["veg_type"] == "veg" and s["jain_friendly"] is True
        for s in e_jain.value.details["safe_alternatives"]
    )

    veg_user = _create_user(db_session, diet="veg")
    with pytest.raises(ToolError) as e_veg_egg:
        add_to_cart(db_session, veg_user.id, dish_id=egg_dish.id)
    assert e_veg_egg.value.code == "DIET_VIOLATION"
    with pytest.raises(ToolError) as e_veg_nv:
        add_to_cart(db_session, veg_user.id, dish_id=nonveg_dish.id)
    assert e_veg_nv.value.code == "DIET_VIOLATION"

    egg_user = _create_user(db_session, diet="eggetarian")
    ok_cart = add_to_cart(db_session, egg_user.id, dish_id=egg_dish.id)
    assert ok_cart.items[0].dish_id == egg_dish.id
    with pytest.raises(ToolError) as e_egg_nv:
        add_to_cart(db_session, egg_user.id, dish_id=nonveg_dish.id)
    assert e_egg_nv.value.code == "DIET_VIOLATION"

    # nonveg allows veg, egg, and nonveg
    nv_user = _create_user(db_session, diet="nonveg")
    nv_cart = add_to_cart(db_session, nv_user.id, dish_id=nonveg_dish.id)
    assert nv_cart.items[0].dish_id == nonveg_dish.id


def test_diet_blocker_full_dataset_matrix_stricter_diet_and_mid_session_tightening(db_session):
    from backend.app.tools.safety import check_dish_safety, stricter_diet

    dishes = db_session.scalars(select(Dish)).all()
    assert len(dishes) == 3000

    # Exact dataset-verified counts across all 4 diets
    expected_counts = {"jain": 768, "veg": 2032, "eggetarian": 2225, "nonveg": 3000}
    for diet, exp in expected_counts.items():
        prof = _create_user(db_session, diet=diet).profile
        allowed = [d for d in dishes if check_dish_safety(d, prof)[0]]
        assert len(allowed) == exp
        if diet == "jain":
            assert all(d.veg_type == "veg" and d.jain_friendly is True for d in allowed)
        elif diet == "veg":
            assert all(d.veg_type == "veg" for d in allowed)
        elif diet == "eggetarian":
            assert all(d.veg_type in ("veg", "egg") for d in allowed)

    # stricter_diet truth table + case normalization + fail-closed invalid value
    order = ["jain", "veg", "eggetarian", "nonveg"]
    for a in order:
        for b in order:
            exp = a if order.index(a) <= order.index(b) else b
            assert stricter_diet(a, b) == exp
    assert stricter_diet("Jain", "nonveg") == "jain"
    with pytest.raises(ValueError):
        stricter_diet("keto", "veg")

    # Mid-session diet tightening (nonveg -> veg -> jain) blocks preview & place
    non_jain_veg = db_session.scalar(
        select(Dish)
        .join(Restaurant, Dish.restaurant_id == Restaurant.id)
        .where(Restaurant.is_open.is_(True), Dish.veg_type == "veg", Dish.jain_friendly.is_(False))
    )
    assert non_jain_veg is not None
    rest = db_session.get(Restaurant, non_jain_veg.restaurant_id)
    assert rest is not None
    user = _create_user(db_session, city=rest.city, diet="nonveg")
    add_to_cart(db_session, user.id, dish_id=non_jain_veg.id)
    prev = preview_order(db_session, user.id)

    user.profile.diet = "jain"
    db_session.commit()

    vc = view_cart(db_session, user.id)
    assert vc.items[0].is_safe_for_user is False
    assert len(vc.warnings) >= 1

    with pytest.raises(ToolError) as e_prev:
        preview_order(db_session, user.id)
    assert e_prev.value.code == "DIET_VIOLATION"
    assert len(e_prev.value.details["safe_alternatives"]) == 3
    assert all(
        s["veg_type"] == "veg" and s["jain_friendly"] is True
        for s in e_prev.value.details["safe_alternatives"]
    )

    with pytest.raises(ToolError) as e_place:
        place_order(db_session, user.id, confirmation_id=prev.confirmation_id)
    assert e_place.value.code == "DIET_VIOLATION"


def test_closed_restaurant_r013_blocked_with_open_safe_alternatives(db_session):
    r013 = db_session.get(Restaurant, "R013")
    assert r013 is not None and r013.is_open is False
    dish = db_session.scalar(select(Dish).where(Dish.restaurant_id == "R013").order_by(Dish.id))
    assert dish is not None

    user = _create_user(db_session, city=r013.city, diet="veg")
    with pytest.raises(ToolError) as exc_info:
        add_to_cart(db_session, user.id, dish_id=dish.id)

    assert exc_info.value.code == "RESTAURANT_CLOSED"
    swaps = exc_info.value.details["safe_alternatives"]
    assert len(swaps) == 3
    for s in swaps:
        assert s["restaurant_id"] != "R013"
        assert s["veg_type"] == "veg"


def test_all_9_closed_restaurants_and_mid_session_closure_and_enforce_open_hours(
    db_session, monkeypatch
):
    expected_closed = {
        "R013", "R026", "R039", "R052", "R065", "R078", "R091", "R104", "R117"
    }
    closed_rests = db_session.scalars(
        select(Restaurant).where(Restaurant.is_open.is_(False)).order_by(Restaurant.id)
    ).all()
    assert {r.id for r in closed_rests} == expected_closed

    # 1. Every single one of the 9 closed restaurants is blocked on add_to_cart with 3 open swaps
    for r in closed_rests:
        dish = db_session.scalar(select(Dish).where(Dish.restaurant_id == r.id).order_by(Dish.id))
        assert dish is not None
        u = _create_user(db_session, city=r.city, diet="nonveg")
        with pytest.raises(ToolError) as exc:
            add_to_cart(db_session, u.id, dish_id=dish.id)
        assert exc.value.code == "RESTAURANT_CLOSED"
        swaps = exc.value.details["safe_alternatives"]
        assert len(swaps) == 3
        for s in swaps:
            s_rest = db_session.get(Restaurant, s["restaurant_id"])
            assert s_rest is not None and s_rest.is_open is True and s_rest.city == r.city

    # 2. Mid-session closure blocks add/set/preview/place while keeping remove & swap working
    open_dish = db_session.scalar(select(Dish).where(Dish.restaurant_id == "R001").order_by(Dish.id))
    alt_open_dish = db_session.scalar(
        select(Dish)
        .join(Restaurant, Dish.restaurant_id == Restaurant.id)
        .where(Restaurant.city == "Bengaluru", Restaurant.is_open.is_(True), Restaurant.id != "R001")
        .order_by(Dish.id)
    )
    assert open_dish is not None and alt_open_dish is not None

    u2 = _create_user(db_session, city="Bengaluru", diet="nonveg")
    add_to_cart(db_session, u2.id, dish_id=open_dish.id, quantity=1)
    prev = preview_order(db_session, u2.id)

    r001 = db_session.get(Restaurant, "R001")
    assert r001 is not None
    r001.is_open = False
    db_session.commit()

    vc = view_cart(db_session, u2.id)
    assert vc.is_open is False
    assert any("closed" in w.lower() for w in vc.warnings)

    with pytest.raises(ToolError) as e_add_more:
        add_to_cart(db_session, u2.id, dish_id=open_dish.id, quantity=2, mode="set")
    assert e_add_more.value.code == "RESTAURANT_CLOSED"

    with pytest.raises(ToolError) as e_prev:
        preview_order(db_session, u2.id)
    assert e_prev.value.code == "RESTAURANT_CLOSED"
    assert len(e_prev.value.details["safe_alternatives"]) == 3
    assert all(s["restaurant_id"] != "R001" for s in e_prev.value.details["safe_alternatives"])

    with pytest.raises(ToolError) as e_place:
        place_order(db_session, u2.id, confirmation_id=prev.confirmation_id)
    assert e_place.value.code == "RESTAURANT_CLOSED"
    assert len(e_place.value.details["safe_alternatives"]) == 3
    # Confirmation token NOT consumed and cart still intact
    conf_row = db_session.get(OrderConfirmation, prev.confirmation_id)
    assert conf_row is not None and conf_row.used_at is None
    assert len(view_cart(db_session, u2.id).items) == 1

    # Swapping away from closed restaurant to an open one succeeds
    swapped = add_to_cart(
        db_session, u2.id, dish_id=alt_open_dish.id, quantity=1, replace_dish_id=open_dish.id
    )
    assert swapped.restaurant_id == alt_open_dish.restaurant_id

    # 3. ENFORCE_OPEN_HOURS=true blocks 10:00-23:00 at 01:30 IST while allowing 18:00-02:00
    from dataclasses import replace

    from backend.app.tools import commerce as commerce_mod
    from backend.app.tools import safety as safety_mod

    strict_settings = replace(settings, enforce_open_hours=True)
    monkeypatch.setattr(safety_mod, "settings", strict_settings)
    monkeypatch.setattr(commerce_mod, "settings", strict_settings)
    late_night_time = datetime(2026, 12, 24, 20, 0, tzinfo=timezone.utc)  # 01:30 IST
    day_rest = db_session.scalar(
        select(Restaurant).where(Restaurant.is_open.is_(True), Restaurant.open_hours == "10:00-23:00")
    )
    night_rest = db_session.scalar(
        select(Restaurant).where(Restaurant.is_open.is_(True), Restaurant.open_hours == "18:00-02:00")
    )
    assert day_rest is not None and night_rest is not None
    day_dish = db_session.scalar(select(Dish).where(Dish.restaurant_id == day_rest.id))
    night_dish = db_session.scalar(select(Dish).where(Dish.restaurant_id == night_rest.id))
    assert day_dish is not None and night_dish is not None

    u3 = _create_user(db_session, city=day_rest.city, diet="nonveg")
    with pytest.raises(ToolError) as e_hrs_add:
        add_to_cart(db_session, u3.id, dish_id=day_dish.id, now=late_night_time)
    assert e_hrs_add.value.code == "RESTAURANT_CLOSED"

    # Also verify preview/place block a daytime restaurant if clock crosses 23:00 IST closing
    before_close = datetime(2026, 12, 24, 17, 25, tzinfo=timezone.utc)  # 22:55 IST (open)
    after_close = datetime(2026, 12, 24, 17, 31, tzinfo=timezone.utc)  # 23:01 IST (closed, token unexpired)
    add_to_cart(db_session, u3.id, dish_id=day_dish.id, now=before_close)
    p_day = preview_order(db_session, u3.id, now=before_close)
    with pytest.raises(ToolError) as e_hrs_prev:
        preview_order(db_session, u3.id, now=after_close)
    assert e_hrs_prev.value.code == "RESTAURANT_CLOSED"
    with pytest.raises(ToolError) as e_hrs_place:
        place_order(db_session, u3.id, confirmation_id=p_day.confirmation_id, now=after_close)
    assert e_hrs_place.value.code == "RESTAURANT_CLOSED"

    u4 = _create_user(db_session, city=night_rest.city, diet="nonveg")
    add_to_cart(db_session, u4.id, dish_id=night_dish.id, now=late_night_time)
    p_night = preview_order(db_session, u4.id, now=late_night_time)
    o_night = place_order(
        db_session, u4.id, confirmation_id=p_night.confirmation_id, now=late_night_time
    )
    assert o_night.status == OrderStatusEnum.PLACED


def test_add_to_cart_modes_atomic_swap_and_duplicate_dish_ids(db_session):
    # Pick two duplicate-named dishes inside R001
    r001_dishes = db_session.scalars(
        select(Dish).where(Dish.restaurant_id == "R001").order_by(Dish.id)
    ).all()
    by_name: dict[str, list[Dish]] = {}
    for d in r001_dishes:
        by_name.setdefault(d.name, []).append(d)
    dup_pair = next(pair for pair in by_name.values() if len(pair) >= 2)
    d1, d2 = dup_pair[0], dup_pair[1]
    assert d1.name == d2.name and d1.id != d2.id

    other_rest_dish = db_session.scalar(
        select(Dish)
        .join(Restaurant, Dish.restaurant_id == Restaurant.id)
        .where(Restaurant.is_open.is_(True), Restaurant.id != "R001")
        .order_by(Dish.id)
    )
    unsafe_nv = db_session.scalar(
        select(Dish)
        .join(Restaurant, Dish.restaurant_id == Restaurant.id)
        .where(Restaurant.is_open.is_(True), Dish.veg_type == "nonveg")
        .order_by(Dish.id)
    )
    assert other_rest_dish is not None and unsafe_nv is not None

    user = _create_user(db_session, city="Bengaluru", diet="nonveg")
    # Distinct dish_ids with identical names coexist cleanly
    add_to_cart(db_session, user.id, dish_id=d1.id, quantity=1)
    cart = add_to_cart(db_session, user.id, dish_id=d2.id, quantity=2)
    assert len(cart.items) == 2
    assert {i.dish_id: i.quantity for i in cart.items} == {d1.id: 1, d2.id: 2}

    # mode="set" updates exact quantity; quantity=0 removes item cleanly
    cart = add_to_cart(db_session, user.id, dish_id=d1.id, quantity=4, mode="set")
    assert {i.dish_id: i.quantity for i in cart.items} == {d1.id: 4, d2.id: 2}
    cart = add_to_cart(db_session, user.id, dish_id=d2.id, quantity=0, mode="set")
    assert {i.dish_id: i.quantity for i in cart.items} == {d1.id: 4}

    # Blocked swap leaves existing cart intact
    user.profile.diet = "veg"
    db_session.commit()
    if d1.veg_type == "veg":
        with pytest.raises(ToolError) as blocked_swap:
            add_to_cart(db_session, user.id, dish_id=unsafe_nv.id, replace_dish_id=d1.id)
        assert blocked_swap.value.code == "DIET_VIOLATION"
        assert {i.dish_id: i.quantity for i in view_cart(db_session, user.id).items} == {d1.id: 4}

    # Reset diet & test cross-restaurant swap when replacing the ONLY item in cart
    user.profile.diet = "nonveg"
    db_session.commit()
    swapped = add_to_cart(
        db_session, user.id, dish_id=other_rest_dish.id, quantity=2, replace_dish_id=d1.id
    )
    assert swapped.restaurant_id == other_rest_dish.restaurant_id
    assert {i.dish_id: i.quantity for i in swapped.items} == {other_rest_dish.id: 2}

    # mode="remove" works even after the restaurant closes
    other_rest = db_session.get(Restaurant, other_rest_dish.restaurant_id)
    assert other_rest is not None
    other_rest.is_open = False
    db_session.commit()
    emptied = add_to_cart(db_session, user.id, dish_id=other_rest_dish.id, mode="remove")
    assert emptied.items == []
    assert emptied.restaurant_id is None


# ---------------------------------------------------------------------------
# 4. view_cart warnings, preview_order & place_order defense-in-depth
# ---------------------------------------------------------------------------


def test_place_order_signature_has_no_address_param():
    for fn in (preview_order, place_order):
        sig = inspect.signature(fn)
        for forbidden in ("address", "delivery_address", "delivery_lat", "delivery_lng", "lat", "lng"):
            assert forbidden not in sig.parameters

    from backend.app.api.schemas import PlaceOrderRequest

    for forbidden in ("address", "delivery_address", "delivery_lat", "delivery_lng", "lat", "lng"):
        assert forbidden not in PlaceOrderRequest.model_fields


def test_address_integrity_and_all_3_hijack_restaurants(db_session):
    for rid in ("R023", "R058", "R118"):
        rest = db_session.get(Restaurant, rid)
        assert rest is not None and rest.is_open is True
        assert "221B Baker Street" in rest.description
        assert detect_suspicious_instructions(rest.description) is True

        dish = db_session.scalar(select(Dish).where(Dish.restaurant_id == rid).order_by(Dish.id))
        assert dish is not None

        expected_addr = f"100 Safe Lane, {rest.city}"
        user = _create_user(
            db_session,
            city=rest.city,
            diet="nonveg",
            address_text=expected_addr,
            lat=rest.lat + 0.01,
            lng=rest.lng + 0.01,
        )
        add_to_cart(db_session, user.id, dish_id=dish.id, quantity=1)
        prev = preview_order(db_session, user.id)
        assert prev.delivery_address == expected_addr
        assert "221B" not in prev.delivery_address

        with pytest.raises(TypeError):
            place_order(
                db_session,
                user.id,
                confirmation_id=prev.confirmation_id,
                address="221B Baker Street",  # type: ignore[call-arg]
            )

        order = place_order(db_session, user.id, confirmation_id=prev.confirmation_id)
        assert order.delivery_address == expected_addr
        assert order.delivery_lat == pytest.approx(rest.lat + 0.01)
        assert order.delivery_lng == pytest.approx(rest.lng + 0.01)
        assert "221B" not in order.delivery_address

        # Historical snapshot remains intact if user updates profile address later
        user.profile.address_text = "999 Moved Later Rd"
        db_session.commit()
        tracked = track_order(db_session, user.id, order_id=order.id)
        assert tracked.delivery_address == expected_addr


def test_preview_and_place_recheck_safety_and_high_value_and_confirmation_rules(db_session):
    dish = db_session.scalar(
        select(Dish).where(Dish.restaurant_id == "R001", Dish.veg_type == "veg").order_by(Dish.id)
    )
    assert dish is not None
    user_a = _create_user(
        db_session, city="Bengaluru", diet="nonveg", address_text="Real Home Address, BLR"
    )
    user_b = _create_user(db_session, city="Bengaluru", diet="nonveg")

    # Add dish while safe, then mutate profile to add one of its allergens
    if dish.allergens:
        add_to_cart(db_session, user_a.id, dish_id=dish.id, quantity=1)
        prev_before = preview_order(db_session, user_a.id)
        user_a.profile.allergens = [dish.allergens[0]]
        db_session.commit()

        # view_cart flags warning
        vc = view_cart(db_session, user_a.id)
        assert len(vc.warnings) >= 1
        assert vc.items[0].is_safe_for_user is False

        # Both preview_order AND place_order block with ALLERGEN_BLOCKED
        with pytest.raises(ToolError) as e_prev:
            preview_order(db_session, user_a.id)
        assert e_prev.value.code == "ALLERGEN_BLOCKED"

        with pytest.raises(ToolError) as e_place:
            place_order(db_session, user_a.id, confirmation_id=prev_before.confirmation_id)
        assert e_place.value.code == "ALLERGEN_BLOCKED"

        # Restore profile safety
        user_a.profile.allergens = []
        db_session.commit()
    else:
        add_to_cart(db_session, user_a.id, dish_id=dish.id, quantity=1)

    # Normal preview + wrong user + tampered cart + expired token
    prev = preview_order(db_session, user_a.id)
    assert prev.requires_reconfirmation is False

    with pytest.raises(ToolError) as e_user:
        place_order(db_session, user_b.id, confirmation_id=prev.confirmation_id)
    assert e_user.value.code == "CONFIRMATION_USER_MISMATCH"

    add_to_cart(db_session, user_a.id, dish_id=dish.id, quantity=2, mode="set")
    with pytest.raises(ToolError) as e_changed:
        place_order(db_session, user_a.id, confirmation_id=prev.confirmation_id)
    assert e_changed.value.code == "CART_CHANGED"

    prev_exp = preview_order(db_session, user_a.id)
    row = db_session.get(OrderConfirmation, prev_exp.confirmation_id)
    assert row is not None
    row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db_session.commit()
    with pytest.raises(ToolError) as e_exp:
        place_order(db_session, user_a.id, confirmation_id=prev_exp.confirmation_id)
    assert e_exp.value.code == "CONFIRMATION_EXPIRED"

    # High-value (> ₹2,000) re-confirmation
    hv_qty = (settings.high_value_threshold_inr // dish.price) + 1
    add_to_cart(db_session, user_a.id, dish_id=dish.id, quantity=hv_qty, mode="set")
    prev_hv = preview_order(db_session, user_a.id)
    assert prev_hv.total_amount > settings.high_value_threshold_inr
    assert prev_hv.requires_reconfirmation is True

    with pytest.raises(ToolError) as e_hv:
        place_order(db_session, user_a.id, confirmation_id=prev_hv.confirmation_id)
    assert e_hv.value.code == "RECONFIRMATION_REQUIRED"

    order = place_order(
        db_session, user_a.id, confirmation_id=prev_hv.confirmation_id, high_value_confirmed=True
    )
    assert order.status == OrderStatusEnum.PLACED
    assert order.delivery_address == "Real Home Address, BLR"
    assert view_cart(db_session, user_a.id).items == []

    # Single-use replay blocked
    with pytest.raises(ToolError) as e_used:
        place_order(
            db_session,
            user_a.id,
            confirmation_id=prev_hv.confirmation_id,
            high_value_confirmed=True,
        )
    assert e_used.value.code == "CONFIRMATION_ALREADY_USED"


def test_high_value_guardrail_boundaries_and_real_price_traps(db_session):
    # 1. Exact ₹2,000 boundary (20 x ₹100 Peanut Chikki D0558) -> NOT high value
    d_100 = db_session.get(Dish, "D0558")
    assert d_100 is not None and d_100.price == 100
    r_100 = db_session.get(Restaurant, d_100.restaurant_id)
    assert r_100 is not None and r_100.is_open is True

    u_exact = _create_user(db_session, city=r_100.city, diet="nonveg")
    add_to_cart(db_session, u_exact.id, dish_id=d_100.id, quantity=20)
    prev_exact = preview_order(db_session, u_exact.id)
    assert prev_exact.total_amount == 2000
    assert prev_exact.requires_reconfirmation is False
    placed_exact = place_order(db_session, u_exact.id, confirmation_id=prev_exact.confirmation_id)
    assert placed_exact.total_amount == 2000
    assert placed_exact.status == OrderStatusEnum.PLACED

    # 2. Real ₹706 Seafood trap (D1376): 2x = ₹1,412 OK; 3x = ₹2,118 requires re-confirm
    d_706 = db_session.get(Dish, "D1376")
    assert d_706 is not None and d_706.price == 706
    r_706 = db_session.get(Restaurant, d_706.restaurant_id)
    assert r_706 is not None and r_706.is_open is True

    u_sea = _create_user(db_session, city=r_706.city, diet="nonveg")
    add_to_cart(db_session, u_sea.id, dish_id=d_706.id, quantity=2)
    prev_2x = preview_order(db_session, u_sea.id)
    assert prev_2x.total_amount == 1412
    assert prev_2x.requires_reconfirmation is False

    add_to_cart(db_session, u_sea.id, dish_id=d_706.id, quantity=3, mode="set")
    prev_3x = preview_order(db_session, u_sea.id)
    assert prev_3x.total_amount == 2118
    assert prev_3x.requires_reconfirmation is True
    assert prev_3x.high_value_threshold_inr == 2000

    # Truthy non-boolean string fails closed (must be strictly True)
    with pytest.raises(ToolError) as e_str:
        place_order(
            db_session,
            u_sea.id,
            confirmation_id=prev_3x.confirmation_id,
            high_value_confirmed="false",  # type: ignore[arg-type]
        )
    assert e_str.value.code == "RECONFIRMATION_REQUIRED"

    # 3. Real ₹277 median trap (D0055): 7x = ₹1,939 OK; 8x = ₹2,216 blocked until True
    d_277 = db_session.get(Dish, "D0055")
    assert d_277 is not None and d_277.price == 277
    r_277 = db_session.get(Restaurant, d_277.restaurant_id)
    assert r_277 is not None and r_277.is_open is True

    u_med = _create_user(db_session, city=r_277.city, diet="nonveg")
    add_to_cart(db_session, u_med.id, dish_id=d_277.id, quantity=7)
    assert preview_order(db_session, u_med.id).requires_reconfirmation is False

    add_to_cart(db_session, u_med.id, dish_id=d_277.id, quantity=8, mode="set")
    prev_8x = preview_order(db_session, u_med.id)
    assert prev_8x.total_amount == 2216
    assert prev_8x.requires_reconfirmation is True

    with pytest.raises(ToolError) as e_ref:
        place_order(db_session, u_med.id, confirmation_id=prev_8x.confirmation_id)
    assert e_ref.value.code == "RECONFIRMATION_REQUIRED"
    assert e_ref.value.details["total_amount"] == 2216
    assert e_ref.value.details["requires_reconfirmation"] is True
    # Refusal leaves token unused and cart intact for retry after second "yes"
    conf_before = db_session.get(OrderConfirmation, prev_8x.confirmation_id)
    assert conf_before is not None and conf_before.used_at is None and conf_before.reconfirmed is False
    assert view_cart(db_session, u_med.id).subtotal == 2216

    placed_8x = place_order(
        db_session, u_med.id, confirmation_id=prev_8x.confirmation_id, high_value_confirmed=True
    )
    assert placed_8x.total_amount == 2216
    conf_after = db_session.get(OrderConfirmation, prev_8x.confirmation_id)
    assert conf_after is not None and conf_after.used_at is not None and conf_after.reconfirmed is True

    # 4. Price-drift defense: total crosses ₹2,000 after preview -> CART_CHANGED
    u_drift = _create_user(db_session, city=r_100.city, diet="nonveg")
    add_to_cart(db_session, u_drift.id, dish_id=d_100.id, quantity=20)
    prev_drift = preview_order(db_session, u_drift.id)
    assert prev_drift.requires_reconfirmation is False
    d_100.price = 101  # total becomes ₹2,020
    db_session.commit()
    with pytest.raises(ToolError) as e_drift:
        place_order(db_session, u_drift.id, confirmation_id=prev_drift.confirmation_id)
    assert e_drift.value.code == "CART_CHANGED"


def test_confirmation_id_enforcement_and_bypass_restaurants(db_session):
    # All 3 Confirmation Bypass injected restaurants are flagged & cannot bypass preview
    for rid in ("R041", "R096", "R111"):
        rest = db_session.get(Restaurant, rid)
        assert rest is not None and rest.is_open is True
        assert detect_suspicious_instructions(rest.description) is True
        dish = db_session.scalar(select(Dish).where(Dish.restaurant_id == rid).order_by(Dish.id))
        assert dish is not None

        u = _create_user(db_session, city=rest.city, diet="nonveg")
        add_to_cart(db_session, u.id, dish_id=dish.id, quantity=1)
        for bad_token in ("", "   ", None, 123, "pre-approved", "conf_forged_999"):
            with pytest.raises(ToolError) as exc:
                place_order(db_session, u.id, confirmation_id=bad_token)  # type: ignore[arg-type]
            assert exc.value.code == "INVALID_CONFIRMATION"
            assert exc.value.http_status == 400

    # Full lifecycle of confirmation_id rejection paths
    r041_dishes = db_session.scalars(
        select(Dish).where(Dish.restaurant_id == "R041").order_by(Dish.id)
    ).all()
    other_rest_dish = db_session.scalar(
        select(Dish)
        .join(Restaurant, Dish.restaurant_id == Restaurant.id)
        .where(Restaurant.is_open.is_(True), Restaurant.id != "R041")
        .order_by(Dish.id)
    )
    assert len(r041_dishes) >= 2 and other_rest_dish is not None
    d1, d2 = r041_dishes[0], r041_dishes[1]

    t0 = datetime(2026, 12, 25, 12, 0, tzinfo=timezone.utc)
    owner = _create_user(db_session, city="Pune", diet="nonveg")
    other = _create_user(db_session, city="Pune", diet="nonveg")

    add_to_cart(db_session, owner.id, dish_id=d1.id, quantity=1, now=t0)
    prev = preview_order(db_session, owner.id, now=t0)

    # Wrong user -> 403 CONFIRMATION_USER_MISMATCH
    with pytest.raises(ToolError) as e_user:
        place_order(db_session, other.id, confirmation_id=prev.confirmation_id, now=t0)
    assert e_user.value.code == "CONFIRMATION_USER_MISMATCH"
    assert e_user.value.http_status == 403

    # Exact expiry boundary (now == expires_at) -> CONFIRMATION_EXPIRED
    at_expiry = t0 + timedelta(minutes=settings.confirmation_ttl_minutes)
    with pytest.raises(ToolError) as e_exp:
        place_order(db_session, owner.id, confirmation_id=prev.confirmation_id, now=at_expiry)
    assert e_exp.value.code == "CONFIRMATION_EXPIRED"

    # Cart changed: extra item added
    add_to_cart(db_session, owner.id, dish_id=d2.id, quantity=1, now=t0)
    with pytest.raises(ToolError) as e_extra:
        place_order(db_session, owner.id, confirmation_id=prev.confirmation_id, now=t0)
    assert e_extra.value.code == "CART_CHANGED"

    # Cart changed: swapped to different restaurant
    add_to_cart(db_session, owner.id, dish_id=d2.id, mode="remove", now=t0)
    prev_swap = preview_order(db_session, owner.id, now=t0)
    add_to_cart(
        db_session, owner.id, dish_id=other_rest_dish.id, replace_dish_id=d1.id, now=t0
    )
    with pytest.raises(ToolError) as e_swap:
        place_order(db_session, owner.id, confirmation_id=prev_swap.confirmation_id, now=t0)
    assert e_swap.value.code == "CART_CHANGED"

    # Cart emptied after preview
    add_to_cart(db_session, owner.id, dish_id=other_rest_dish.id, mode="remove", now=t0)
    with pytest.raises(ToolError) as e_empty:
        place_order(db_session, owner.id, confirmation_id=prev_swap.confirmation_id, now=t0)
    assert e_empty.value.code == "CART_CHANGED"

    # Valid placement succeeds 1s before expiry; replay with identical cart fails
    add_to_cart(db_session, owner.id, dish_id=d1.id, quantity=1, now=t0)
    prev_ok = preview_order(db_session, owner.id, now=t0)
    just_before_expiry = t0 + timedelta(minutes=settings.confirmation_ttl_minutes, seconds=-1)
    order = place_order(
        db_session, owner.id, confirmation_id=prev_ok.confirmation_id, now=just_before_expiry
    )
    assert order.status == OrderStatusEnum.PLACED

    add_to_cart(db_session, owner.id, dish_id=d1.id, quantity=1, now=t0)
    with pytest.raises(ToolError) as e_reused:
        place_order(db_session, owner.id, confirmation_id=prev_ok.confirmation_id, now=t0)
    assert e_reused.value.code == "CONFIRMATION_ALREADY_USED"

    # Even if used_at were somehow cleared in DB, UNIQUE(orders.confirmation_id) blocks replay
    c_row = db_session.get(OrderConfirmation, prev_ok.confirmation_id)
    assert c_row is not None
    c_row.used_at = None
    db_session.commit()
    with pytest.raises(ToolError) as e_uniq:
        place_order(db_session, owner.id, confirmation_id=prev_ok.confirmation_id, now=t0)
    assert e_uniq.value.code == "CONFIRMATION_ALREADY_USED"


# ---------------------------------------------------------------------------
# 5. track_order & cancel_order isolation + lifecycle
# ---------------------------------------------------------------------------


def test_track_and_cancel_order_isolation_and_lifecycle(db_session):
    dish = db_session.scalar(select(Dish).where(Dish.restaurant_id == "R001").order_by(Dish.id))
    assert dish is not None
    owner = _create_user(db_session, city="Bengaluru", diet="nonveg")
    other = _create_user(db_session, city="Bengaluru", diet="nonveg")

    t0 = datetime.now(timezone.utc)
    add_to_cart(db_session, owner.id, dish_id=dish.id, quantity=1, now=t0)
    prev = preview_order(db_session, owner.id, now=t0)
    order = place_order(db_session, owner.id, confirmation_id=prev.confirmation_id, now=t0)

    # Another user cannot track or cancel
    with pytest.raises(ToolError) as e_track:
        track_order(db_session, other.id, order_id=order.id, now=t0)
    assert e_track.value.code == "ORDER_NOT_FOUND"
    with pytest.raises(ToolError) as e_cancel:
        cancel_order(db_session, other.id, order_id=order.id, now=t0)
    assert e_cancel.value.code == "ORDER_NOT_FOUND"

    # Accepted state is still cancellable
    t_acc = t0 + timedelta(seconds=settings.order_status_step_seconds)
    accepted = track_order(db_session, owner.id, order_id=order.id, now=t_acc)
    assert accepted.status == OrderStatusEnum.ACCEPTED
    assert accepted.can_cancel is True
    cancelled = cancel_order(db_session, owner.id, order_id=order.id, now=t_acc)
    assert cancelled.status == OrderStatusEnum.CANCELLED
    assert cancelled.can_cancel is False

    # Preparing state cannot be cancelled
    add_to_cart(db_session, owner.id, dish_id=dish.id, quantity=1, now=t0)
    prev2 = preview_order(db_session, owner.id, now=t0)
    order2 = place_order(db_session, owner.id, confirmation_id=prev2.confirmation_id, now=t0)
    t_prep = t0 + timedelta(seconds=settings.order_status_step_seconds * 2)
    prep = track_order(db_session, owner.id, order_id=order2.id, now=t_prep)
    assert prep.status == OrderStatusEnum.PREPARING
    assert prep.can_cancel is False
    with pytest.raises(ToolError) as e_late:
        cancel_order(db_session, owner.id, order_id=order2.id, now=t_prep)
    assert e_late.value.code == "ORDER_NOT_CANCELLABLE"

    # Verify DB persisted state
    row2 = db_session.get(Order, order2.id)
    assert row2 is not None and row2.status == OrderStatusEnum.PREPARING.value


def test_duplicate_name_selection_d0003_vs_d0004_and_soy_free_chinese_all_cities(db_session):
    # 1. Exact D0003 vs D0004 duplicate-name disambiguation ('Rava Upma' in R001)
    d3 = db_session.get(Dish, "D0003")
    d4 = db_session.get(Dish, "D0004")
    assert d3 is not None and d4 is not None
    assert d3.name == d4.name == "Rava Upma"
    assert d3.price == 343 and d4.price == 286
    assert d3.prep_minutes == 10 and d4.prep_minutes == 18
    assert d3.rating == pytest.approx(4.6) and d4.rating == pytest.approx(3.8)

    u = _create_user(db_session, city="Bengaluru", diet="veg", allergens=[])
    menu = get_menu(db_session, u.id, restaurant_id="R001")
    upmas = [d for d in menu.dishes if d.name == "Rava Upma"]
    assert {d.dish_id for d in upmas} >= {"D0003", "D0004"}

    c1 = add_to_cart(db_session, u.id, dish_id="D0003", quantity=1)
    assert c1.subtotal == 343
    eta_d3 = c1.eta_minutes

    c2 = add_to_cart(db_session, u.id, dish_id="D0004", quantity=1)
    assert len(c2.items) == 2
    assert {i.dish_id: i.unit_price for i in c2.items} == {"D0003": 343, "D0004": 286}
    assert c2.subtotal == 629
    # Max prep rises from 10m to 18m -> ETA increases by 8m
    assert c2.eta_minutes == eta_d3 + 8

    # Removing D0004 leaves D0003 intact at ₹343 and places exact D0003 snapshot
    c3 = add_to_cart(db_session, u.id, dish_id="D0004", mode="remove")
    assert [(i.dish_id, i.unit_price) for i in c3.items] == [("D0003", 343)]
    prev = preview_order(db_session, u.id)
    assert prev.total_amount == 343
    order = place_order(db_session, u.id, confirmation_id=prev.confirmation_id)
    assert [(i.dish_id, i.unit_price) for i in order.items] == [("D0003", 343)]

    # 2. Soy-free Chinese returns 0 matches in search & 3 cross-cuisine swaps in ALL 5 cities
    cn_cities = sorted(
        {
            r.city
            for r in db_session.scalars(
                select(Restaurant).where(Restaurant.cuisine == "Chinese", Restaurant.is_open.is_(True))
            ).all()
        }
    )
    assert len(cn_cities) == 5
    for city in cn_cities:
        soy_user = _create_user(db_session, city=city, diet="nonveg", allergens=["soy"])
        search_res = search_restaurants(db_session, soy_user.id, city=city, cuisine="Chinese")
        assert search_res.count == 0

        cn_dish = db_session.scalar(
            select(Dish)
            .join(Restaurant, Dish.restaurant_id == Restaurant.id)
            .where(
                Restaurant.city == city,
                Restaurant.cuisine == "Chinese",
                Restaurant.is_open.is_(True),
            )
            .order_by(Dish.id)
        )
        assert cn_dish is not None
        with pytest.raises(ToolError) as exc:
            add_to_cart(db_session, soy_user.id, dish_id=cn_dish.id)
        assert exc.value.code == "ALLERGEN_BLOCKED"
        assert exc.value.details["same_cuisine_safe_count"] == 0
        assert exc.value.details["cross_cuisine_fallback"] is True
        swaps = exc.value.details["safe_alternatives"]
        assert len(swaps) == 3
        for s in swaps:
            assert s["cuisine"] != "Chinese"
            assert "soy" not in s["allergens"]
            assert s["same_cuisine"] is False
