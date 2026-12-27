"""Weather-based safe food suggestions API (Bonus)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from backend.app.api.deps import get_current_user
from backend.app.database.db import get_db
from backend.app.database.models import Restaurant, User, UserProfile
from backend.app.tools.safety import check_dish_safety
from backend.app.utils.dish_images import resolve_dish_image_url
from backend.app.utils.geo import estimate_eta_minutes

router = APIRouter(prefix="/api/suggestions", tags=["suggestions"])

WeatherCondition = Literal["auto", "rainy", "hot", "cold", "pleasant"]

WEATHER_PROFILES: dict[str, dict[str, object]] = {
    "rainy": {
        "label": "Rainy & Cozy",
        "emoji": "🌧️",
        "temp_c": 23,
        "headline": "Hot, crispy & spiced comfort food for rainy weather",
        "preferred_cuisines": ["Chaat", "South Indian", "Biryani", "North Indian", "Chinese"],
        "min_spice": 2,
        "max_spice": 5,
    },
    "hot": {
        "label": "Hot & Sunny",
        "emoji": "☀️",
        "temp_c": 36,
        "headline": "Cool, light & low-spice picks to beat the heat",
        "preferred_cuisines": ["Desserts", "Healthy", "South Indian", "Seafood"],
        "min_spice": 0,
        "max_spice": 2,
    },
    "cold": {
        "label": "Chilly Evening",
        "emoji": "❄️",
        "temp_c": 14,
        "headline": "Rich, hearty & warming bowls for chilly weather",
        "preferred_cuisines": ["North Indian", "Biryani", "Chinese", "South Indian"],
        "min_spice": 2,
        "max_spice": 5,
    },
    "pleasant": {
        "label": "Pleasant & Breezy",
        "emoji": "🌤️",
        "temp_c": 26,
        "headline": "Top-rated safe favorites across open kitchens",
        "preferred_cuisines": [],
        "min_spice": 0,
        "max_spice": 5,
    },
}


class WeatherDishSuggestion(BaseModel):
    dish_id: str
    restaurant_id: str
    restaurant_name: str
    cuisine: str
    name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    price: int
    prep_minutes: int
    rating: float
    image_url: str | None = None
    eta_minutes: int
    weather_reason: str


class WeatherSuggestionsResponse(BaseModel):
    city: str
    condition: str
    label: str
    emoji: str
    temp_c: int
    headline: str
    source: str
    count: int
    suggestions: list[WeatherDishSuggestion]


def _resolve_auto_condition(city: str) -> str:
    """Deterministic IST month + hour weather heuristic (zero external API flakiness)."""
    now_ist = datetime.now(ZoneInfo("Asia/Kolkata"))
    month = now_ist.month
    hour = now_ist.hour
    if month in (6, 7, 8, 9):
        return "rainy"
    if month in (12, 1, 2) and (hour >= 18 or hour <= 8):
        return "cold"
    if month in (3, 4, 5) and 10 <= hour <= 17:
        return "hot"
    if city == "Mumbai" and month in (6, 7, 8, 9, 10):
        return "rainy"
    return "pleasant"


@router.get("/weather", response_model=WeatherSuggestionsResponse)
def get_weather_suggestions(
    condition: WeatherCondition = Query(default="auto"),
    city: str | None = Query(default=None),
    limit: int = Query(default=6, ge=1, le=12),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> WeatherSuggestionsResponse:
    profile = db.get(UserProfile, current_user.id)
    target_city = (city.strip() if city else None) or (profile.city if profile else "Bengaluru")
    resolved = _resolve_auto_condition(target_city) if condition == "auto" else condition
    cfg = WEATHER_PROFILES[resolved]

    preferred = set(cfg["preferred_cuisines"])  # type: ignore[arg-type]
    min_spice = int(cfg["min_spice"])  # type: ignore[arg-type]
    max_spice = int(cfg["max_spice"])  # type: ignore[arg-type]

    rests = db.scalars(
        select(Restaurant)
        .options(selectinload(Restaurant.dishes))
        .where(Restaurant.city == target_city, Restaurant.is_open.is_(True))
    ).all()

    scored: list[tuple[tuple[int, int, float, int], WeatherDishSuggestion]] = []
    seen_names: set[tuple[str, str]] = set()

    for rest in rests:
        cuisine_match = 1 if (not preferred or rest.cuisine in preferred) else 0
        for dish in rest.dishes:
            if profile is not None:
                safe, _hits, _issues = check_dish_safety(dish, profile)
                if not safe:
                    continue
            if profile and profile.default_budget and dish.price > profile.default_budget:
                continue

            spice_match = 1 if min_spice <= dish.spice_level <= max_spice else 0
            key = (rest.id, dish.name)
            if key in seen_names:
                continue
            seen_names.add(key)

            eta = estimate_eta_minutes(
                dish.prep_minutes,
                profile.lat if profile else rest.lat,
                profile.lng if profile else rest.lng,
                rest.lat,
                rest.lng,
            )
            reason = (
                f"{cfg['emoji']} {rest.cuisine} match · spice {dish.spice_level}/5"
                if cuisine_match and spice_match
                else f"{cfg['emoji']} Safe {cfg['label'].lower()} pick ({rest.cuisine})"
            )
            scored.append(
                (
                    (cuisine_match, spice_match, dish.rating, -eta),
                    WeatherDishSuggestion(
                        dish_id=dish.id,
                        restaurant_id=rest.id,
                        restaurant_name=rest.name,
                        cuisine=rest.cuisine,
                        name=dish.name,
                        veg_type=dish.veg_type,
                        jain_friendly=dish.jain_friendly,
                        spice_level=dish.spice_level,
                        allergens=list(dish.allergens or []),
                        price=dish.price,
                        prep_minutes=dish.prep_minutes,
                        rating=dish.rating,
                        image_url=dish.image_url or resolve_dish_image_url(dish.name),
                        eta_minutes=eta,
                        weather_reason=reason,
                    ),
                )
            )

    scored.sort(key=lambda pair: pair[0], reverse=True)
    top = [item for _score, item in scored[:limit]]

    return WeatherSuggestionsResponse(
        city=target_city,
        condition=resolved,
        label=str(cfg["label"]),
        emoji=str(cfg["emoji"]),
        temp_c=int(cfg["temp_c"]),  # type: ignore[arg-type]
        headline=str(cfg["headline"]),
        source="simulated_ist_heuristic" if condition == "auto" else "user_selected",
        count=len(top),
        suggestions=top,
    )
