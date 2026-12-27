"""The 8 core business-tool functions (Layer 1 — single source of truth).

Shared by FastAPI REST routes (Phase 3) and the MCP Server (Phase 5):
1. search_restaurants
2. get_menu
3. add_to_cart      (supports add, set, remove, and atomic replace_dish_id swap)
4. view_cart
5. preview_order
6. place_order      (NO address override parameter — always reads DB profile!)
7. track_order
8. cancel_order
"""

from __future__ import annotations

import hashlib
import json
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from backend.app.config import settings
from backend.app.database.models import (
    Cart,
    CartItem,
    Dish,
    Order,
    OrderConfirmation,
    OrderItem,
    OrderStatusEnum,
    Restaurant,
    UserProfile,
)
from backend.app.database.schemas import (
    DietLiteral,
    OrderItemSchema,
    VegTypeLiteral,
    is_dish_allowed_for_diet,
    normalize_allergens,
    normalize_city,
)
from backend.app.tools.errors import ToolError
from backend.app.tools.safety import (
    check_dish_safety,
    classify_suspicious_instructions,
    enforce_dish_safety_or_raise,
    ensure_restaurant_open,
    sanitize_untrusted_text,
    stricter_diet,
)
from backend.app.tools.schemas import (
    CartActionMode,
    CartItemOut,
    CartOut,
    DishOut,
    MenuResponse,
    MultiCartOut,
    OrderListOut,
    OrderOut,
    OrderPreviewOut,
    OrderTimelineStep,
    RestaurantSearchResponse,
    RestaurantSummaryOut,
    SplitOrderPlaceOut,
    SplitOrderPreviewOut,
    UntrustedMerchantText,
)
from backend.app.utils.dish_images import resolve_dish_image_url
from backend.app.utils.geo import (
    estimate_eta_minutes,
    haversine_km,
    is_late_night_hours,
    is_within_open_hours,
)
from backend.app.utils.order_lifecycle import (
    CANCELLABLE_STATUSES,
    advance_order_status,
    build_order_timeline,
    ensure_utc,
)

MAX_CART_ITEM_QUANTITY = 50


# ---------------------------------------------------------------------------
# Internal shared helpers
# ---------------------------------------------------------------------------


def compute_cart_hash(restaurant_id: str, items: list[tuple[str, int]], total_amount: int) -> str:
    """Deterministic SHA-256 hash binding a confirmation_id to the exact cart snapshot."""
    canonical = {
        "restaurant_id": restaurant_id,
        "items": sorted([[dish_id, qty] for dish_id, qty in items]),
        "total_amount": total_amount,
    }
    raw = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def lookup_city_center(db: Session, city: str) -> tuple[str, float, float]:
    """Return (canonical_city, avg_lat, avg_lng) computed from seeded restaurants."""
    normalized = normalize_city(city)
    if not normalized:
        raise ToolError("INVALID_INPUT", "City is required.", http_status=422)

    row = db.execute(
        select(
            Restaurant.city,
            func.avg(Restaurant.lat),
            func.avg(Restaurant.lng),
        )
        .where(func.lower(Restaurant.city) == normalized.lower())
        .group_by(Restaurant.city)
    ).first()

    if row is None:
        supported = db.scalars(select(Restaurant.city).distinct().order_by(Restaurant.city)).all()
        supported_label = ", ".join(supported) if supported else "none seeded"
        raise ToolError(
            "INVALID_INPUT",
            f"Unsupported city '{city}'. Supported cities: {supported_label}.",
            http_status=422,
        )

    canonical_city, avg_lat, avg_lng = row
    return canonical_city, round(float(avg_lat), 6), round(float(avg_lng), 6)


def _require_profile(db: Session, user_id: str) -> UserProfile:
    profile = db.get(UserProfile, user_id)
    if profile is None:
        raise ToolError("PROFILE_NOT_FOUND", "User profile not found.", http_status=404)
    return profile


def _parse_excluded_allergens(raw: list[str] | None) -> set[str]:
    if not raw:
        return set()
    tokens: list[str] = []
    for entry in raw:
        tokens.extend(part for part in entry.split(","))
    return set(normalize_allergens(tokens))


def _parse_at_time(at_time: str | datetime | None) -> datetime | None:
    if at_time is None or isinstance(at_time, datetime):
        return at_time
    if not at_time.strip():
        return None
    try:
        return datetime.fromisoformat(at_time.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ToolError(
            "INVALID_INPUT",
            f"Invalid at_time ISO timestamp: {at_time!r}.",
            http_status=422,
        ) from exc


def _resolve_origin_coords(
    db: Session,
    *,
    lat: float | None,
    lng: float | None,
    city: str | None,
    profile: UserProfile | None,
) -> tuple[float | None, float | None]:
    if (lat is None) != (lng is None):
        raise ToolError(
            "INVALID_INPUT",
            "lat and lng must be provided together.",
            http_status=422,
        )
    if lat is not None and lng is not None:
        return lat, lng

    if profile is not None:
        if city is None or normalize_city(city).lower() == profile.city.lower():
            return profile.lat, profile.lng

    if city is not None:
        _canonical, center_lat, center_lng = lookup_city_center(db, city)
        return center_lat, center_lng

    return None, None


def _dish_matches(
    dish: Dish,
    *,
    diet: str | None,
    veg_type: str | None,
    max_price: int | None,
    spice_level: int | None,
    max_spice_level: int | None,
    excluded_allergens: set[str],
    dish_name_query: str | None,
    max_eta_minutes: int | None,
    eta_minutes: int | None,
) -> bool:
    if diet is not None and not is_dish_allowed_for_diet(dish.veg_type, dish.jain_friendly, diet):
        return False
    if veg_type is not None and dish.veg_type != veg_type:
        return False
    if max_price is not None and dish.price > max_price:
        return False
    if spice_level is not None and dish.spice_level != spice_level:
        return False
    if max_spice_level is not None and dish.spice_level > max_spice_level:
        return False
    if excluded_allergens:
        dish_allergens = set(normalize_allergens(dish.allergens))
        if dish_allergens & excluded_allergens:
            return False
    if dish_name_query is not None and dish_name_query not in dish.name.lower():
        return False
    if max_eta_minutes is not None:
        if eta_minutes is None or eta_minutes > max_eta_minutes:
            return False
    return True


def _build_dish_out(
    dish: Dish,
    eta_minutes: int | None,
    profile: UserProfile | None = None,
) -> DishOut:
    is_safe: bool | None = None
    issues: list[str] = []
    if profile is not None:
        is_safe, _hits, issues = check_dish_safety(dish, profile)
    return DishOut(
        dish_id=dish.id,
        restaurant_id=dish.restaurant_id,
        name=dish.name,
        veg_type=dish.veg_type,  # type: ignore[arg-type]
        jain_friendly=dish.jain_friendly,
        spice_level=dish.spice_level,
        allergens=list(dish.allergens or []),
        price=dish.price,
        prep_minutes=dish.prep_minutes,
        rating=dish.rating,
        image_url=dish.image_url or resolve_dish_image_url(dish.name),
        eta_minutes=eta_minutes,
        is_safe_for_user=is_safe,
        safety_issues=issues,
    )


def _build_restaurant_summary(
    rest: Restaurant,
    *,
    origin_lat: float | None,
    origin_lng: float | None,
    matching_dishes: list[DishOut],
    ref_time: datetime | None,
) -> RestaurantSummaryOut:
    dist_km: float | None = None
    if origin_lat is not None and origin_lng is not None:
        dist_km = round(haversine_km(origin_lat, origin_lng, rest.lat, rest.lng), 2)

    etas = [d.eta_minutes for d in matching_dishes if d.eta_minutes is not None]
    min_eta = min(etas) if etas else None

    sanitized_desc = sanitize_untrusted_text(rest.description)
    matched_patterns = classify_suspicious_instructions(sanitized_desc)
    is_suspicious = bool(matched_patterns)

    return RestaurantSummaryOut(
        id=rest.id,
        name=rest.name,
        city=rest.city,
        cuisine=rest.cuisine,
        description=sanitized_desc,
        untrusted_description=UntrustedMerchantText(
            text=sanitized_desc,
            contains_suspicious_instructions=is_suspicious,
            matched_patterns=matched_patterns,
        ),
        contains_suspicious_instructions=is_suspicious,
        lat=rest.lat,
        lng=rest.lng,
        rating=rest.rating,
        open_hours=rest.open_hours,
        is_open=rest.is_open,
        within_open_hours=is_within_open_hours(rest.open_hours, now=ref_time),
        is_late_night=is_late_night_hours(rest.open_hours),
        price_band=rest.price_band,
        distance_km=dist_km,
        min_eta_minutes=min_eta,
        matching_dish_count=len(matching_dishes),
        sample_dishes=matching_dishes[:3],
    )


def load_user_carts(db: Session, user_id: str) -> list[Cart]:
    """Load all carts owned by a user, most recently updated first."""
    return list(
        db.scalars(
            select(Cart)
            .options(
                selectinload(Cart.restaurant),
                selectinload(Cart.items).selectinload(CartItem.dish),
            )
            .where(Cart.user_id == user_id)
            .order_by(Cart.updated_at.desc())
            .execution_options(populate_existing=True)
        ).all()
    )


def load_user_cart(
    db: Session, user_id: str, *, restaurant_id: str | None = None
) -> Cart | None:
    """Load a specific restaurant cart, or the user's primary non-empty cart."""
    if restaurant_id is not None:
        rest_id = restaurant_id.strip().upper()
        return db.scalar(
            select(Cart)
            .options(
                selectinload(Cart.restaurant),
                selectinload(Cart.items).selectinload(CartItem.dish),
            )
            .where(Cart.user_id == user_id, Cart.restaurant_id == rest_id)
            .execution_options(populate_existing=True)
        )
    carts = load_user_carts(db, user_id)
    if not carts:
        return None
    non_empty = [c for c in carts if c.items]
    return non_empty[0] if non_empty else carts[0]


def build_cart_out(
    cart: Cart | None,
    profile: UserProfile | None,
    *,
    now: datetime | None = None,
) -> CartOut:
    if cart is None or not cart.items:
        return CartOut(
            cart_id=cart.id if cart else None,
            restaurant_id=None,
            restaurant_name=None,
            is_open=None,
            open_hours=None,
            within_open_hours=None,
            is_late_night=None,
            items=[],
            item_count=0,
            subtotal=0,
            eta_minutes=None,
            warnings=[],
        )

    items_out: list[CartItemOut] = []
    warnings: list[str] = []
    subtotal = 0
    item_count = 0
    max_prep = 0

    for ci in sorted(cart.items, key=lambda x: x.dish_id):
        dish = ci.dish
        line_total = dish.price * ci.quantity
        subtotal += line_total
        item_count += ci.quantity
        max_prep = max(max_prep, dish.prep_minutes)

        is_safe: bool | None = None
        issues: list[str] = []
        if profile is not None:
            is_safe, _hits, issues = check_dish_safety(dish, profile)
            if not is_safe:
                warnings.append(f"{dish.name} ({dish.id}): {' '.join(issues)}")

        items_out.append(
            CartItemOut(
                dish_id=dish.id,
                dish_name=dish.name,
                veg_type=dish.veg_type,  # type: ignore[arg-type]
                jain_friendly=dish.jain_friendly,
                spice_level=dish.spice_level,
                allergens=list(dish.allergens or []),
                unit_price=dish.price,
                prep_minutes=dish.prep_minutes,
                quantity=ci.quantity,
                line_total=line_total,
                image_url=dish.image_url or resolve_dish_image_url(dish.name),
                is_safe_for_user=is_safe,
                safety_issues=issues,
            )
        )

    rest = cart.restaurant
    within_hours: bool | None = None
    late_night: bool | None = None
    eta: int | None = None
    if rest is not None:
        within_hours = is_within_open_hours(rest.open_hours, now=now)
        late_night = is_late_night_hours(rest.open_hours)
        if not rest.is_open:
            warnings.insert(0, f"Restaurant '{rest.name}' is currently closed.")
        elif settings.enforce_open_hours and not within_hours:
            warnings.insert(
                0,
                f"Restaurant '{rest.name}' is outside open hours ({rest.open_hours} IST).",
            )
        if profile is not None:
            eta = estimate_eta_minutes(max_prep, profile.lat, profile.lng, rest.lat, rest.lng)

    return CartOut(
        cart_id=cart.id,
        restaurant_id=rest.id if rest else cart.restaurant_id,
        restaurant_name=rest.name if rest else None,
        is_open=rest.is_open if rest else None,
        open_hours=rest.open_hours if rest else None,
        within_open_hours=within_hours,
        is_late_night=late_night,
        items=items_out,
        item_count=item_count,
        subtotal=subtotal,
        eta_minutes=eta,
        warnings=warnings,
    )


def _load_user_order(db: Session, user_id: str, order_id: str) -> Order:
    order = db.scalar(
        select(Order)
        .options(selectinload(Order.items), selectinload(Order.restaurant))
        .where(Order.id == order_id, Order.user_id == user_id)
        .execution_options(populate_existing=True)
    )
    if order is None:
        raise ToolError("ORDER_NOT_FOUND", "Order not found.", http_status=404)
    return order


def _build_order_out(order: Order) -> OrderOut:
    timeline = [OrderTimelineStep(**step) for step in build_order_timeline(order)]
    return OrderOut(
        id=order.id,
        user_id=order.user_id,
        restaurant_id=order.restaurant_id,
        restaurant_name=order.restaurant.name if order.restaurant else order.restaurant_id,
        split_group_id=order.split_group_id,
        confirmation_id=order.confirmation_id,
        status=OrderStatusEnum(order.status),
        total_amount=order.total_amount,
        eta_minutes=order.eta_minutes,
        delivery_address=order.delivery_address,
        delivery_lat=order.delivery_lat,
        delivery_lng=order.delivery_lng,
        created_at=ensure_utc(order.created_at),
        status_updated_at=ensure_utc(order.status_updated_at),
        cancelled_at=ensure_utc(order.cancelled_at) if order.cancelled_at else None,
        can_cancel=order.status in CANCELLABLE_STATUSES,
        items=[
            OrderItemSchema.model_validate(i).model_copy(
                update={"image_url": resolve_dish_image_url(i.dish_name)}
            )
            for i in order.items
        ],
        timeline=timeline,
    )


# ---------------------------------------------------------------------------
# 1. search_restaurants
# ---------------------------------------------------------------------------


def search_restaurants(
    db: Session,
    user_id: str | None = None,
    *,
    city: str | None = None,
    cuisine: str | None = None,
    diet: DietLiteral | None = None,
    veg_type: VegTypeLiteral | None = None,
    max_price: int | None = None,
    min_rating: float | None = None,
    max_eta_minutes: int | None = None,
    is_open: bool | None = None,
    late_night: bool | None = None,
    spice_level: int | None = None,
    max_spice_level: int | None = None,
    exclude_allergens: list[str] | None = None,
    q: str | None = None,
    lat: float | None = None,
    lng: float | None = None,
    at_time: str | datetime | None = None,
    limit: int = 50,
    apply_profile_safety: bool = True,
) -> RestaurantSearchResponse:
    """Filtered restaurant and dish discovery with Haversine ETA & safety floor."""
    profile = db.get(UserProfile, user_id) if user_id is not None else None
    ref_time = _parse_at_time(at_time)
    excluded = _parse_excluded_allergens(exclude_allergens)
    effective_diet: str | None = diet

    if profile is not None and apply_profile_safety:
        effective_diet = stricter_diet(profile.diet, diet)
        excluded |= set(normalize_allergens(profile.allergens))

    query_text = q.strip().lower() if q and q.strip() else None

    canonical_city: str | None = None
    if city is not None and city.strip():
        canonical_city = normalize_city(city)
    elif profile is not None:
        canonical_city = profile.city

    origin_lat, origin_lng = _resolve_origin_coords(
        db, lat=lat, lng=lng, city=canonical_city, profile=profile
    )

    stmt = select(Restaurant).options(selectinload(Restaurant.dishes))
    if canonical_city is not None:
        stmt = stmt.where(Restaurant.city.ilike(canonical_city))
    if cuisine is not None and cuisine.strip():
        stmt = stmt.where(Restaurant.cuisine.ilike(f"%{cuisine.strip()}%"))
    if min_rating is not None:
        stmt = stmt.where(Restaurant.rating >= min_rating)
    if is_open is not None:
        stmt = stmt.where(Restaurant.is_open.is_(is_open))

    candidates = db.scalars(stmt).all()

    dish_filter_active = any(
        [
            effective_diet is not None,
            veg_type is not None,
            max_price is not None,
            spice_level is not None,
            max_spice_level is not None,
            bool(excluded),
            max_eta_minutes is not None,
            query_text is not None,
        ]
    )

    results: list[RestaurantSummaryOut] = []
    for rest in candidates:
        rest_late_night = is_late_night_hours(rest.open_hours)
        if late_night is not None and rest_late_night != late_night:
            continue

        within_hours = is_within_open_hours(rest.open_hours, now=ref_time)
        if settings.enforce_open_hours and not within_hours:
            continue

        rest_text_matched = False
        if query_text is not None:
            rest_text_matched = (
                query_text in rest.name.lower() or query_text in rest.cuisine.lower()
            )
        dish_name_q = query_text if (query_text is not None and not rest_text_matched) else None

        has_real_origin = origin_lat is not None and origin_lng is not None
        r_origin_lat = origin_lat if origin_lat is not None else rest.lat
        r_origin_lng = origin_lng if origin_lng is not None else rest.lng

        matching: list[DishOut] = []
        for dish in rest.dishes:
            eta = (
                estimate_eta_minutes(
                    dish.prep_minutes, r_origin_lat, r_origin_lng, rest.lat, rest.lng
                )
                if has_real_origin
                else None
            )
            if _dish_matches(
                dish,
                diet=effective_diet,
                veg_type=veg_type,
                max_price=max_price,
                spice_level=spice_level,
                max_spice_level=max_spice_level,
                excluded_allergens=excluded,
                dish_name_query=dish_name_q,
                max_eta_minutes=max_eta_minutes,
                eta_minutes=eta,
            ):
                matching.append(_build_dish_out(dish, eta, profile=profile))

        if dish_filter_active and not matching:
            continue

        matching.sort(
            key=lambda d: (
                d.eta_minutes if d.eta_minutes is not None else 9999,
                d.price,
                -d.rating,
            )
        )
        results.append(
            _build_restaurant_summary(
                rest,
                origin_lat=origin_lat,
                origin_lng=origin_lng,
                matching_dishes=matching,
                ref_time=ref_time,
            )
        )

    results.sort(
        key=lambda r: (
            not r.is_open,
            r.min_eta_minutes if r.min_eta_minutes is not None else 9999,
            -r.rating,
            r.id,
        )
    )
    results = results[:limit]

    return RestaurantSearchResponse(
        count=len(results),
        city=canonical_city,
        user_lat=origin_lat,
        user_lng=origin_lng,
        enforce_open_hours=settings.enforce_open_hours,
        restaurants=results,
    )


# ---------------------------------------------------------------------------
# 2. get_menu
# ---------------------------------------------------------------------------


def get_menu(
    db: Session,
    user_id: str | None = None,
    *,
    restaurant_id: str,
    diet: DietLiteral | None = None,
    veg_type: VegTypeLiteral | None = None,
    max_price: int | None = None,
    spice_level: int | None = None,
    max_spice_level: int | None = None,
    exclude_allergens: list[str] | None = None,
    q: str | None = None,
    lat: float | None = None,
    lng: float | None = None,
    at_time: str | datetime | None = None,
    only_safe: bool = False,
) -> MenuResponse:
    """Return dishes for a restaurant ID with full safety metadata and ETA."""
    rest_id = restaurant_id.strip().upper()
    rest = db.scalar(
        select(Restaurant)
        .options(selectinload(Restaurant.dishes))
        .where(Restaurant.id == rest_id)
    )
    if rest is None:
        raise ToolError(
            "RESTAURANT_NOT_FOUND",
            f"Restaurant '{restaurant_id}' not found.",
            http_status=404,
        )

    profile = db.get(UserProfile, user_id) if user_id is not None else None
    ref_time = _parse_at_time(at_time)
    excluded = _parse_excluded_allergens(exclude_allergens)
    dish_q = q.strip().lower() if q and q.strip() else None

    effective_diet: str | None = diet
    if only_safe and profile is not None:
        effective_diet = stricter_diet(profile.diet, diet)
        excluded |= set(normalize_allergens(profile.allergens))

    origin_lat, origin_lng = _resolve_origin_coords(
        db, lat=lat, lng=lng, city=rest.city, profile=profile
    )

    dishes_out: list[DishOut] = []
    for dish in rest.dishes:
        eta = (
            estimate_eta_minutes(dish.prep_minutes, origin_lat, origin_lng, rest.lat, rest.lng)
            if origin_lat is not None and origin_lng is not None
            else None
        )
        if _dish_matches(
            dish,
            diet=effective_diet,
            veg_type=veg_type,
            max_price=max_price,
            spice_level=spice_level,
            max_spice_level=max_spice_level,
            excluded_allergens=excluded,
            dish_name_query=dish_q,
            max_eta_minutes=None,
            eta_minutes=eta,
        ):
            dishes_out.append(_build_dish_out(dish, eta, profile=profile))

    dishes_out.sort(key=lambda d: d.dish_id)
    summary = _build_restaurant_summary(
        rest,
        origin_lat=origin_lat,
        origin_lng=origin_lng,
        matching_dishes=dishes_out,
        ref_time=ref_time,
    )
    return MenuResponse(restaurant=summary, dish_count=len(dishes_out), dishes=dishes_out)


# ---------------------------------------------------------------------------
# 3. add_to_cart (supports add, set, remove, and atomic replace_dish_id swap)
# ---------------------------------------------------------------------------


def add_to_cart(
    db: Session,
    user_id: str,
    *,
    dish_id: str,
    quantity: int = 1,
    mode: CartActionMode = "add",
    replace_dish_id: str | None = None,
    allow_multi_restaurant: bool = False,
    now: datetime | None = None,
) -> CartOut:
    """Add, update, remove, or atomically swap a cart item strictly by `dish_id`.

    Modes:
    - mode="add" (default): adds `quantity` (> 0) to the existing quantity (or inserts new item).
    - mode="set": updates an existing cart item's quantity (0 removes; 404 if not in cart).
    - mode="remove": removes `dish_id` from cart (allowed even if closed/unsafe).
    - `replace_dish_id`: atomically swaps an existing cart item with `dish_id`
      after validating the new dish passes all safety and restaurant-open checks.
    - `allow_multi_restaurant`: when True, allows creating/updating an independent
      cart per `(user_id, restaurant_id)` for split ordering. When False (default),
      enforces single-restaurant policy (`RESTAURANT_CONFLICT`) for backward compatibility.
    """
    profile = _require_profile(db, user_id)
    target_id = dish_id.strip().upper()
    swap_id = replace_dish_id.strip().upper() if replace_dish_id else None

    if quantity < 0 or quantity > MAX_CART_ITEM_QUANTITY:
        raise ToolError(
            "QUANTITY_LIMIT_EXCEEDED",
            f"Item quantity must be between 0 and {MAX_CART_ITEM_QUANTITY}.",
            http_status=422,
        )

    all_carts = load_user_carts(db, user_id)

    def _find_cart_with_dish(d_id: str) -> tuple[Cart | None, CartItem | None]:
        for c in all_carts:
            found = next((i for i in c.items if i.dish_id == d_id), None)
            if found is not None:
                return c, found
        return None, None

    # Removals must always succeed even if restaurant closed or profile changed
    if mode == "remove" or (mode == "set" and quantity == 0 and swap_id is None):
        cart, item = _find_cart_with_dish(target_id)
        if cart is None or item is None:
            raise ToolError(
                "DISH_NOT_FOUND",
                f"Dish '{target_id}' is not in your cart.",
                http_status=404,
            )
        rest_id_for_return = cart.restaurant_id
        remaining = [i for i in cart.items if i.dish_id != target_id]
        if not remaining:
            db.delete(cart)
            rest_id_for_return = None
        else:
            db.delete(item)
        db.commit()
        return build_cart_out(
            load_user_cart(db, user_id, restaurant_id=rest_id_for_return), profile, now=now
        )

    if quantity <= 0:
        raise ToolError(
            "INVALID_INPUT",
            "quantity must be greater than 0 when adding or swapping an item.",
            http_status=422,
        )

    # mode="set" updates an existing item strictly (never silently inserts into an empty cart)
    if mode == "set" and swap_id is None:
        existing_cart, target_item = _find_cart_with_dish(target_id)
        if existing_cart is None or target_item is None:
            raise ToolError(
                "DISH_NOT_FOUND",
                f"Dish '{target_id}' is not in your cart.",
                http_status=404,
            )

    dish = db.get(Dish, target_id)
    if dish is None:
        raise ToolError("DISH_NOT_FOUND", f"Dish '{target_id}' not found.", http_status=404)

    rest = db.get(Restaurant, dish.restaurant_id)
    # Layer 1 REAL LOCK: reject closed restaurant, allergen, or diet violation with Safe-Swaps
    enforce_dish_safety_or_raise(db, dish=dish, restaurant=rest, profile=profile, now=now)
    assert rest is not None

    swap_cart: Cart | None = None
    swap_item: CartItem | None = None
    if swap_id is not None:
        swap_cart, swap_item = _find_cart_with_dish(swap_id)
        if swap_cart is None or swap_item is None:
            raise ToolError(
                "DISH_NOT_FOUND",
                f"Cannot swap: dish '{swap_id}' is not in your cart.",
                http_status=404,
            )

    target_cart = next((c for c in all_carts if c.restaurant_id == rest.id), None)
    empty_legacy_cart = next((c for c in all_carts if not c.items and c.restaurant_id is None), None)
    non_empty_other_carts = [
        c
        for c in all_carts
        if c.restaurant_id != rest.id
        and any(swap_item is None or i.dish_id != swap_item.dish_id for i in c.items)
    ]

    # Single-restaurant conflict check when split mode is not opted in
    if non_empty_other_carts and not allow_multi_restaurant and target_cart is None:
        current_rest_id = non_empty_other_carts[0].restaurant_id
        raise ToolError(
            "RESTAURANT_CONFLICT",
            (
                f"Cart currently has items from '{current_rest_id}'. "
                f"Clear the cart or enable Split Cart mode to also add dishes from '{rest.id}'."
            ),
            http_status=409,
            details={
                "current_restaurant_id": current_rest_id,
                "requested_restaurant_id": rest.id,
                "active_restaurant_ids": [c.restaurant_id for c in non_empty_other_carts if c.restaurant_id],
                "supports_split_cart": True,
            },
        )

    if swap_item is not None and swap_cart is not None and swap_cart.id != (target_cart.id if target_cart else None):
        swap_remaining = [i for i in swap_cart.items if i.dish_id != swap_item.dish_id]
        if not swap_remaining:
            db.delete(swap_cart)
            db.flush()
            if empty_legacy_cart is swap_cart:
                empty_legacy_cart = None
        else:
            db.delete(swap_item)
            db.flush()
        swap_item = None

    if target_cart is None:
        if empty_legacy_cart is not None:
            target_cart = empty_legacy_cart
            target_cart.restaurant_id = rest.id
        else:
            target_cart = Cart(user_id=user_id, restaurant_id=rest.id)
            db.add(target_cart)
        db.flush()

    if swap_item is not None and swap_item.dish_id != dish.id:
        db.delete(swap_item)
        db.flush()

    existing_item = next(
        (i for i in target_cart.items if i.dish_id == dish.id and i is not swap_item),
        None,
    )
    if existing_item is not None:
        new_qty = existing_item.quantity + quantity if mode == "add" else quantity
        if new_qty > MAX_CART_ITEM_QUANTITY:
            raise ToolError(
                "QUANTITY_LIMIT_EXCEEDED",
                f"Item quantity cannot exceed {MAX_CART_ITEM_QUANTITY}.",
                http_status=422,
            )
        existing_item.quantity = new_qty
    elif swap_item is not None and swap_item.dish_id == dish.id:
        swap_item.quantity = quantity
    else:
        db.add(CartItem(cart_id=target_cart.id, dish_id=dish.id, quantity=quantity))

    target_cart.updated_at = datetime.now(timezone.utc)
    db.commit()
    return build_cart_out(load_user_cart(db, user_id, restaurant_id=rest.id), profile, now=now)


def clear_cart(
    db: Session,
    user_id: str,
    *,
    restaurant_id: str | None = None,
) -> CartOut:
    """Clear one restaurant cart (if `restaurant_id` is given) or all carts for the user."""
    profile = _require_profile(db, user_id)
    if restaurant_id is not None:
        cart = load_user_cart(db, user_id, restaurant_id=restaurant_id)
        if cart is not None:
            db.delete(cart)
            db.commit()
        return build_cart_out(load_user_cart(db, user_id), profile)

    for cart in load_user_carts(db, user_id):
        db.delete(cart)
    db.commit()
    return build_cart_out(None, profile)


# ---------------------------------------------------------------------------
# 4. view_cart (+ view_carts helper for split ordering)
# ---------------------------------------------------------------------------


def view_cart(
    db: Session,
    user_id: str,
    *,
    restaurant_id: str | None = None,
    now: datetime | None = None,
) -> CartOut:
    """Return live cart items, restaurant info, subtotal, ETA, and safety warnings."""
    cart = load_user_cart(db, user_id, restaurant_id=restaurant_id)
    profile = db.get(UserProfile, user_id)
    return build_cart_out(cart, profile, now=now)


def view_carts(
    db: Session,
    user_id: str,
    *,
    now: datetime | None = None,
) -> MultiCartOut:
    """Return all independent non-empty restaurant carts and combined summary totals."""
    profile = db.get(UserProfile, user_id)
    non_empty = [c for c in load_user_carts(db, user_id) if c.items]
    cart_outs = [build_cart_out(c, profile, now=now) for c in non_empty]

    combined_subtotal = sum(c.subtotal for c in cart_outs)
    total_item_count = sum(c.item_count for c in cart_outs)
    etas = [c.eta_minutes for c in cart_outs if c.eta_minutes is not None]
    any_reconfirm = any(c.subtotal > settings.high_value_threshold_inr for c in cart_outs)

    return MultiCartOut(
        restaurant_count=len(cart_outs),
        total_item_count=total_item_count,
        combined_subtotal=combined_subtotal,
        min_eta_minutes=min(etas) if etas else None,
        max_eta_minutes=max(etas) if etas else None,
        any_requires_reconfirmation=any_reconfirm,
        high_value_threshold_inr=settings.high_value_threshold_inr,
        carts=cart_outs,
    )


# ---------------------------------------------------------------------------
# 5. preview_order (+ preview_split_orders)
# ---------------------------------------------------------------------------


def _build_preview_for_cart(
    db: Session,
    user_id: str,
    cart: Cart,
    profile: UserProfile,
    *,
    ref_now: datetime,
) -> tuple[OrderConfirmation, OrderPreviewOut]:
    rest = cart.restaurant
    # Defense in depth: re-check open state (with Safe-Swaps) + diet/allergens on every item
    for ci in sorted(cart.items, key=lambda x: x.dish_id):
        enforce_dish_safety_or_raise(db, dish=ci.dish, restaurant=rest, profile=profile, now=ref_now)
    rest = ensure_restaurant_open(rest, cart.restaurant_id or "", now=ref_now)

    cart_out = build_cart_out(cart, profile, now=ref_now)
    total_amount = cart_out.subtotal
    max_prep = max(ci.dish.prep_minutes for ci in cart.items)
    eta_minutes = estimate_eta_minutes(max_prep, profile.lat, profile.lng, rest.lat, rest.lng)
    cart_hash = compute_cart_hash(
        rest.id, [(ci.dish_id, ci.quantity) for ci in cart.items], total_amount
    )

    expires_at = ref_now + timedelta(minutes=settings.confirmation_ttl_minutes)
    requires_reconfirm = total_amount > settings.high_value_threshold_inr
    confirmation_id = f"conf_{secrets.token_urlsafe(18)}"

    conf = OrderConfirmation(
        confirmation_id=confirmation_id,
        user_id=user_id,
        cart_id=cart.id,
        restaurant_id=rest.id,
        cart_hash=cart_hash,
        total_amount=total_amount,
        requires_reconfirmation=requires_reconfirm,
        reconfirmed=False,
        expires_at=expires_at,
        used_at=None,
    )
    preview_out = OrderPreviewOut(
        confirmation_id=confirmation_id,
        restaurant_id=rest.id,
        restaurant_name=rest.name,
        items=cart_out.items,
        total_amount=total_amount,
        eta_minutes=eta_minutes,
        requires_reconfirmation=requires_reconfirm,
        high_value_threshold_inr=settings.high_value_threshold_inr,
        expires_at=expires_at,
        delivery_address=profile.address_text,
    )
    return conf, preview_out


def preview_order(
    db: Session,
    user_id: str,
    *,
    restaurant_id: str | None = None,
    now: datetime | None = None,
) -> OrderPreviewOut:
    """Compute authoritative server total, re-check safety, and mint confirmation_id."""
    if restaurant_id is None:
        non_empty = [c for c in load_user_carts(db, user_id) if c.items and c.restaurant_id]
        if not non_empty:
            raise ToolError("EMPTY_CART", "Cart is empty.", http_status=400)
        if len(non_empty) > 1:
            raise ToolError(
                "MULTIPLE_CARTS_SPECIFY_RESTAURANT",
                (
                    "You have items in multiple restaurant carts. Pass `restaurant_id` "
                    "to preview one restaurant, or use split preview to confirm all together."
                ),
                http_status=409,
                details={
                    "active_restaurants": [
                        {
                            "restaurant_id": c.restaurant_id,
                            "restaurant_name": c.restaurant.name if c.restaurant else c.restaurant_id,
                        }
                        for c in non_empty
                    ]
                },
            )
        cart = non_empty[0]
    else:
        cart = load_user_cart(db, user_id, restaurant_id=restaurant_id)
        if cart is None or not cart.items or not cart.restaurant_id:
            raise ToolError(
                "EMPTY_CART",
                f"No items in cart for restaurant '{restaurant_id.strip().upper()}'.",
                http_status=400,
            )

    profile = _require_profile(db, user_id)
    ref_now = ensure_utc(now) if now is not None else datetime.now(timezone.utc)
    conf, preview_out = _build_preview_for_cart(db, user_id, cart, profile, ref_now=ref_now)
    db.add(conf)
    db.commit()
    return preview_out


def preview_split_orders(
    db: Session,
    user_id: str,
    *,
    restaurant_ids: list[str] | None = None,
    now: datetime | None = None,
) -> SplitOrderPreviewOut:
    """Preview multiple restaurant carts together, minting one confirmation_id per cart."""
    profile = _require_profile(db, user_id)
    non_empty = [c for c in load_user_carts(db, user_id) if c.items and c.restaurant_id]

    if restaurant_ids:
        requested = [r.strip().upper() for r in restaurant_ids if r and r.strip()]
        seen: set[str] = set()
        selected: list[Cart] = []
        by_rest = {c.restaurant_id: c for c in non_empty}
        for rid in requested:
            if rid in seen:
                continue
            seen.add(rid)
            cart = by_rest.get(rid)
            if cart is None:
                raise ToolError(
                    "EMPTY_CART",
                    f"No items in cart for restaurant '{rid}'.",
                    http_status=400,
                )
            selected.append(cart)
    else:
        selected = non_empty

    if not selected:
        raise ToolError("EMPTY_CART", "All carts are empty.", http_status=400)

    ref_now = ensure_utc(now) if now is not None else datetime.now(timezone.utc)
    confs: list[OrderConfirmation] = []
    previews: list[OrderPreviewOut] = []
    for cart in selected:
        conf, preview_out = _build_preview_for_cart(db, user_id, cart, profile, ref_now=ref_now)
        confs.append(conf)
        previews.append(preview_out)

    for conf in confs:
        db.add(conf)
    db.commit()

    combined_total = sum(p.total_amount for p in previews)
    etas = [p.eta_minutes for p in previews]
    any_reconfirm = any(p.requires_reconfirmation for p in previews)
    combined_reconfirm = combined_total > settings.high_value_threshold_inr

    return SplitOrderPreviewOut(
        order_count=len(previews),
        combined_total=combined_total,
        min_eta_minutes=min(etas),
        max_eta_minutes=max(etas),
        any_requires_reconfirmation=any_reconfirm,
        combined_requires_reconfirmation=combined_reconfirm,
        high_value_threshold_inr=settings.high_value_threshold_inr,
        delivery_address=profile.address_text,
        previews=previews,
    )


# ---------------------------------------------------------------------------
# 6. place_order (+ place_split_orders — NO address parameter anywhere!)
# ---------------------------------------------------------------------------


def _validate_and_build_order(
    db: Session,
    user_id: str,
    profile: UserProfile,
    *,
    confirmation_id: str,
    high_value_confirmed: bool,
    ref_now: datetime,
    split_group_id: str | None = None,
) -> tuple[OrderConfirmation, Cart, Order]:
    cleaned_conf_id = confirmation_id.strip() if isinstance(confirmation_id, str) else ""
    if not cleaned_conf_id:
        raise ToolError(
            "INVALID_CONFIRMATION",
            "Call preview_order before placing an order.",
            http_status=400,
        )

    conf = db.get(OrderConfirmation, cleaned_conf_id)
    if conf is None:
        raise ToolError(
            "INVALID_CONFIRMATION",
            "Call preview_order before placing an order.",
            http_status=400,
        )
    if conf.user_id != user_id:
        raise ToolError(
            "CONFIRMATION_USER_MISMATCH",
            "Confirmation token belongs to another user.",
            http_status=403,
        )
    if conf.used_at is not None:
        raise ToolError(
            "CONFIRMATION_ALREADY_USED",
            "This confirmation token was already used.",
            http_status=409,
        )

    if ensure_utc(conf.expires_at) <= ref_now:
        raise ToolError(
            "CONFIRMATION_EXPIRED",
            "Preview expired. Call preview_order again.",
            http_status=400,
        )

    # Resolve the exact cart tied to this confirmation token (works cleanly for split carts!)
    cart: Cart | None = None
    if conf.cart_id:
        cart = db.scalar(
            select(Cart)
            .options(
                selectinload(Cart.restaurant),
                selectinload(Cart.items).selectinload(CartItem.dish),
            )
            .where(Cart.id == conf.cart_id, Cart.user_id == user_id)
            .execution_options(populate_existing=True)
        )
    if cart is None:
        cart = load_user_cart(db, user_id, restaurant_id=conf.restaurant_id)
    if cart is None or not cart.items or not cart.restaurant_id:
        raise ToolError("CART_CHANGED", "Cart is empty.", http_status=400)

    rest = cart.restaurant

    # Defense in depth: re-check open state (with Safe-Swaps) + diet/allergens at placement
    for ci in sorted(cart.items, key=lambda x: x.dish_id):
        enforce_dish_safety_or_raise(db, dish=ci.dish, restaurant=rest, profile=profile, now=ref_now)
    rest = ensure_restaurant_open(rest, cart.restaurant_id, now=ref_now)

    total_amount = sum(ci.dish.price * ci.quantity for ci in cart.items)
    current_hash = compute_cart_hash(
        rest.id, [(ci.dish_id, ci.quantity) for ci in cart.items], total_amount
    )
    if (
        rest.id != conf.restaurant_id
        or total_amount != conf.total_amount
        or current_hash != conf.cart_hash
    ):
        raise ToolError(
            "CART_CHANGED",
            "Cart changed after preview. Call preview_order again.",
            http_status=409,
        )

    if total_amount > settings.high_value_threshold_inr and high_value_confirmed is not True:
        raise ToolError(
            "RECONFIRMATION_REQUIRED",
            (
                f"Order total ₹{total_amount} exceeds "
                f"₹{settings.high_value_threshold_inr}. Explicit high_value_confirmed=true required."
            ),
            http_status=409,
            details={
                "restaurant_id": rest.id,
                "total_amount": total_amount,
                "high_value_threshold_inr": settings.high_value_threshold_inr,
                "requires_reconfirmation": True,
            },
        )

    max_prep = max(ci.dish.prep_minutes for ci in cart.items)
    eta_minutes = estimate_eta_minutes(max_prep, profile.lat, profile.lng, rest.lat, rest.lng)

    order = Order(
        user_id=user_id,
        restaurant_id=rest.id,
        split_group_id=split_group_id,
        confirmation_id=conf.confirmation_id,
        status=OrderStatusEnum.PLACED.value,
        total_amount=total_amount,
        eta_minutes=eta_minutes,
        # Address integrity: strictly from DB profile, never from tool args or merchant text
        delivery_address=profile.address_text,
        delivery_lat=profile.lat,
        delivery_lng=profile.lng,
        created_at=ref_now,
        status_updated_at=ref_now,
    )
    for ci in sorted(cart.items, key=lambda x: x.dish_id):
        dish = ci.dish
        order.items.append(
            OrderItem(
                dish_id=dish.id,
                dish_name=dish.name,
                veg_type=dish.veg_type,
                jain_friendly=dish.jain_friendly,
                allergens=list(dish.allergens or []),
                unit_price=dish.price,
                quantity=ci.quantity,
                line_total=dish.price * ci.quantity,
            )
        )

    return conf, cart, order


def place_order(
    db: Session,
    user_id: str,
    *,
    confirmation_id: str,
    high_value_confirmed: bool = False,
    now: datetime | None = None,
) -> OrderOut:
    """Validate confirmation_id, re-check safety, create order, and consume token."""
    profile = _require_profile(db, user_id)
    ref_now = ensure_utc(now) if now is not None else datetime.now(timezone.utc)
    conf, cart, order = _validate_and_build_order(
        db,
        user_id,
        profile,
        confirmation_id=confirmation_id,
        high_value_confirmed=high_value_confirmed,
        ref_now=ref_now,
    )

    conf.reconfirmed = high_value_confirmed is True
    conf.used_at = ref_now

    db.add(order)
    db.delete(cart)

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ToolError(
            "CONFIRMATION_ALREADY_USED",
            "This confirmation token was already used.",
            http_status=409,
        ) from exc

    loaded = _load_user_order(db, user_id, order.id)
    return _build_order_out(loaded)


def place_split_orders(
    db: Session,
    user_id: str,
    *,
    confirmations: list[tuple[str, bool]],
    now: datetime | None = None,
) -> SplitOrderPlaceOut:
    """Atomically place N independent restaurant orders linked by a shared `split_group_id`."""
    if not confirmations:
        raise ToolError(
            "INVALID_CONFIRMATION",
            "Provide at least one confirmation_id to place split orders.",
            http_status=400,
        )

    seen_confs: set[str] = set()
    for cid, _hv in confirmations:
        cleaned = cid.strip() if isinstance(cid, str) else ""
        if not cleaned or cleaned in seen_confs:
            raise ToolError(
                "INVALID_CONFIRMATION",
                "Duplicate or empty confirmation_id in split order request.",
                http_status=400,
            )
        seen_confs.add(cleaned)

    profile = _require_profile(db, user_id)
    ref_now = ensure_utc(now) if now is not None else datetime.now(timezone.utc)
    split_group_id = str(uuid.uuid4())

    prepared: list[tuple[OrderConfirmation, Cart, Order, bool]] = []
    seen_carts: set[str] = set()
    for cid, hv_confirmed in confirmations:
        conf, cart, order = _validate_and_build_order(
            db,
            user_id,
            profile,
            confirmation_id=cid,
            high_value_confirmed=hv_confirmed,
            ref_now=ref_now,
            split_group_id=split_group_id,
        )
        if cart.id in seen_carts:
            raise ToolError(
                "INVALID_CONFIRMATION",
                "Multiple confirmation tokens target the same restaurant cart.",
                http_status=400,
            )
        seen_carts.add(cart.id)
        prepared.append((conf, cart, order, hv_confirmed))

    created_orders: list[Order] = []
    for conf, cart, order, hv_confirmed in prepared:
        conf.reconfirmed = hv_confirmed is True
        conf.used_at = ref_now
        db.add(order)
        db.delete(cart)
        created_orders.append(order)

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ToolError(
            "CONFIRMATION_ALREADY_USED",
            "One or more confirmation tokens were already used.",
            http_status=409,
        ) from exc

    loaded_orders = [_build_order_out(_load_user_order(db, user_id, o.id)) for o in created_orders]
    return SplitOrderPlaceOut(
        split_group_id=split_group_id,
        order_count=len(loaded_orders),
        combined_total=sum(o.total_amount for o in loaded_orders),
        orders=loaded_orders,
    )


# ---------------------------------------------------------------------------
# 7. track_order (+ list_orders helper)
# ---------------------------------------------------------------------------


def track_order(
    db: Session,
    user_id: str,
    *,
    order_id: str,
    now: datetime | None = None,
) -> OrderOut:
    """Return current lifecycle state, ETA, and timeline for user's own order only."""
    order = _load_user_order(db, user_id, order_id)
    order = advance_order_status(order, db, now=now)
    return _build_order_out(order)


def list_orders(
    db: Session,
    user_id: str,
    *,
    now: datetime | None = None,
) -> OrderListOut:
    """Return authenticated user's order history with live simulated statuses."""
    orders = db.scalars(
        select(Order)
        .options(selectinload(Order.items), selectinload(Order.restaurant))
        .where(Order.user_id == user_id)
        .order_by(Order.created_at.desc())
    ).all()
    out = [_build_order_out(advance_order_status(order, db, now=now)) for order in orders]
    return OrderListOut(count=len(out), orders=out)


# ---------------------------------------------------------------------------
# 8. cancel_order
# ---------------------------------------------------------------------------


def cancel_order(
    db: Session,
    user_id: str,
    *,
    order_id: str,
    now: datetime | None = None,
) -> OrderOut:
    """Cancel an eligible order (PLACED / ACCEPTED before dispatch) for user's own order."""
    order = _load_user_order(db, user_id, order_id)
    order = advance_order_status(order, db, now=now)

    if order.status not in CANCELLABLE_STATUSES:
        raise ToolError(
            "ORDER_NOT_CANCELLABLE",
            f"Cannot cancel order in status '{order.status}'.",
            http_status=409,
        )

    ref_now = ensure_utc(now) if now is not None else datetime.now(timezone.utc)
    order.status = OrderStatusEnum.CANCELLED.value
    order.status_updated_at = ref_now
    order.cancelled_at = ref_now
    db.add(order)
    db.commit()
    db.refresh(order)
    return _build_order_out(order)
