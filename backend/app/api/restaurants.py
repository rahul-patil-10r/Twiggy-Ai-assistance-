"""Restaurant search and menu REST endpoints delegating to Phase 4 core tools."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from backend.app.api.deps import get_optional_user
from backend.app.api.schemas import MenuResponse, RestaurantSearchResponse
from backend.app.database.db import get_db
from backend.app.database.models import User
from backend.app.database.schemas import DietLiteral, VegTypeLiteral
from backend.app.tools import commerce as tools

router = APIRouter(prefix="/api/restaurants", tags=["restaurants"])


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
    return tools.search_restaurants(
        db,
        user_id=current_user.id if current_user is not None else None,
        city=city,
        cuisine=cuisine,
        diet=diet,
        veg_type=veg_type,
        max_price=max_price,
        min_rating=min_rating,
        max_eta_minutes=max_eta_minutes,
        is_open=is_open,
        late_night=late_night,
        spice_level=spice_level,
        max_spice_level=max_spice_level,
        exclude_allergens=exclude_allergens,
        q=q,
        lat=lat,
        lng=lng,
        at_time=at_time,
        limit=limit,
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
    only_safe: bool = False,
    lat: float | None = Query(default=None, ge=-90.0, le=90.0),
    lng: float | None = Query(default=None, ge=-180.0, le=180.0),
    at_time: str | None = None,
    current_user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
) -> MenuResponse:
    return tools.get_menu(
        db,
        user_id=current_user.id if current_user is not None else None,
        restaurant_id=restaurant_id,
        diet=diet,
        veg_type=veg_type,
        max_price=max_price,
        spice_level=spice_level,
        max_spice_level=max_spice_level,
        exclude_allergens=exclude_allergens,
        q=q,
        lat=lat,
        lng=lng,
        at_time=at_time,
        only_safe=only_safe,
    )
