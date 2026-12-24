"""Restaurant search and menu endpoints with dish-level filters, ETA, and IST hours."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from backend.app.api.deps import get_optional_user, resolve_city_center
from backend.app.api.schemas import (
    DishOut,
    MenuResponse,
    RestaurantSearchResponse,
    RestaurantSummaryOut,
)
from backend.app.config import settings
from backend.app.database.db import get_db
from backend.app.database.models import Dish, Restaurant, User, UserProfile
from backend.app.database.schemas import (
    DietLiteral,
    VegTypeLiteral,
    is_dish_allowed_for_diet,
    normalize_allergens,
    normalize_city,
)
from backend.app.utils.geo import (
    estimate_eta_minutes,
    haversine_km,
    is_late_night_hours,
    is_within_open_hours,
)

router = APIRouter(prefix="/api/restaurants", tags=["restaurants"])


def _parse_excluded_allergens(raw: list[str] | None) -> set[str]:
    if not raw:
        return set()
    tokens: list[str] = []
    for entry in raw:
        tokens.extend(part for part in entry.split(","))
    return set(normalize_allergens(tokens))


def _parse_at_time(at_time: str | None) -> datetime | None:
    if not at_time:
        return None
    try:
        return datetime.fromisoformat(at_time.replace("Z", "+00:00"))
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Invalid at_time ISO timestamp: {at_time!r}.",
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
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="lat and lng must be provided together.",
        )
    if lat is not None and lng is not None:
        return lat, lng

    if profile is not None:
        # Use saved profile coords when no different city was requested
        if city is None or normalize_city(city).lower() == profile.city.lower():
            return profile.lat, profile.lng

    if city is not None:
        _canonical, center_lat, center_lng = resolve_city_center(db, city)
        return center_lat, center_lng

    return None, None


def _dish_matches(
    dish: Dish,
    *,
    diet: DietLiteral | None,
    veg_type: VegTypeLiteral | None,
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


def _build_dish_out(dish: Dish, eta_minutes: int | None) -> DishOut:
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
        eta_minutes=eta_minutes,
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

    within_hours = is_within_open_hours(rest.open_hours, now=ref_time)
    late_night = is_late_night_hours(rest.open_hours)

    return RestaurantSummaryOut(
        id=rest.id,
        name=rest.name,
        city=rest.city,
        cuisine=rest.cuisine,
        description=rest.description,
        lat=rest.lat,
        lng=rest.lng,
        rating=rest.rating,
        open_hours=rest.open_hours,
        is_open=rest.is_open,
        within_open_hours=within_hours,
        is_late_night=late_night,
        price_band=rest.price_band,
        distance_km=dist_km,
        min_eta_minutes=min_eta,
        matching_dish_count=len(matching_dishes),
        sample_dishes=matching_dishes[:3],
    )


@router.get("", response_model=RestaurantSearchResponse)
def search_restaurants(
    city: str | None = None,
    cuisine: str | None = None,
    diet: DietLiteral | None = None,
    veg_type: VegTypeLiteral | None = None,
    max_price: int | None = Query(default=None, gt=0),
    min_rating: float | None = Query(default=None, ge=0.0, le=5.0),
    max_eta_minutes: int | None = Query(default=None, gt=0),
    is_open: bool | None = None,
    late_night: bool | None = None,
    spice_level: int | None = Query(default=None, ge=0, le=5),
    max_spice_level: int | None = Query(default=None, ge=0, le=5),
    exclude_allergens: list[str] | None = Query(default=None),
    q: str | None = None,
    lat: float | None = Query(default=None, ge=-90.0, le=90.0),
    lng: float | None = Query(default=None, ge=-180.0, le=180.0),
    at_time: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> RestaurantSearchResponse:
    profile = db.get(UserProfile, current_user.id) if current_user is not None else None
    ref_time = _parse_at_time(at_time)
    excluded = _parse_excluded_allergens(exclude_allergens)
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
            diet is not None,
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

        # Free-text q matches restaurant name, cuisine, OR dish names (42% name/cuisine mismatch)
        rest_text_matched = False
        if query_text is not None:
            rest_text_matched = (
                query_text in rest.name.lower() or query_text in rest.cuisine.lower()
            )
        dish_name_q = query_text if (query_text is not None and not rest_text_matched) else None

        # Use city centroid per restaurant if neither user nor query provided coordinates
        r_origin_lat = origin_lat if origin_lat is not None else rest.lat
        r_origin_lng = origin_lng if origin_lng is not None else rest.lng
        has_real_origin = origin_lat is not None and origin_lng is not None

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
                diet=diet,
                veg_type=veg_type,
                max_price=max_price,
                spice_level=spice_level,
                max_spice_level=max_spice_level,
                excluded_allergens=excluded,
                dish_name_query=dish_name_q,
                max_eta_minutes=max_eta_minutes,
                eta_minutes=eta,
            ):
                matching.append(_build_dish_out(dish, eta))

        if dish_filter_active and not matching:
            continue

        matching.sort(key=lambda d: (d.eta_minutes if d.eta_minutes is not None else 9999, d.price, -d.rating))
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


@router.get("/{restaurant_id}/menu", response_model=MenuResponse)
def get_restaurant_menu(
    restaurant_id: str,
    diet: DietLiteral | None = None,
    veg_type: VegTypeLiteral | None = None,
    max_price: int | None = Query(default=None, gt=0),
    spice_level: int | None = Query(default=None, ge=0, le=5),
    max_spice_level: int | None = Query(default=None, ge=0, le=5),
    exclude_allergens: list[str] | None = Query(default=None),
    q: str | None = None,
    lat: float | None = Query(default=None, ge=-90.0, le=90.0),
    lng: float | None = Query(default=None, ge=-180.0, le=180.0),
    at_time: str | None = None,
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> MenuResponse:
    rest = db.scalar(
        select(Restaurant)
        .options(selectinload(Restaurant.dishes))
        .where(Restaurant.id == restaurant_id.strip().upper())
    )
    if rest is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Restaurant '{restaurant_id}' not found.",
        )

    profile = db.get(UserProfile, current_user.id) if current_user is not None else None
    ref_time = _parse_at_time(at_time)
    excluded = _parse_excluded_allergens(exclude_allergens)
    dish_q = q.strip().lower() if q and q.strip() else None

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
            diet=diet,
            veg_type=veg_type,
            max_price=max_price,
            spice_level=spice_level,
            max_spice_level=max_spice_level,
            excluded_allergens=excluded,
            dish_name_query=dish_q,
            max_eta_minutes=None,
            eta_minutes=eta,
        ):
            dishes_out.append(_build_dish_out(dish, eta))

    dishes_out.sort(key=lambda d: d.dish_id)
    summary = _build_restaurant_summary(
        rest,
        origin_lat=origin_lat,
        origin_lng=origin_lng,
        matching_dishes=dishes_out,
        ref_time=ref_time,
    )
    return MenuResponse(restaurant=summary, dish_count=len(dishes_out), dishes=dishes_out)
