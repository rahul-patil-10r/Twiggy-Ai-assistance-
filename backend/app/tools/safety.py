"""Layer 1 safety guardrails: diet/allergen checks, open-restaurant lock, Safe-Swap, text hygiene.

Every safety rule lives here ONCE so REST endpoints, MCP tools, and direct Python
callers all enforce the exact same non-bypassable checks.
"""

from __future__ import annotations

import re
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from backend.app.config import settings
from backend.app.database.models import Dish, Restaurant, UserProfile
from backend.app.database.schemas import (
    DietEnum,
    is_dish_allowed_for_diet,
    normalize_allergens,
)
from backend.app.tools.errors import ToolError
from backend.app.tools.schemas import SafeAlternativeOut
from backend.app.utils.dish_images import resolve_dish_image_url
from backend.app.utils.geo import estimate_eta_minutes, is_within_open_hours

DIET_STRICTNESS_RANK: dict[str, int] = {
    DietEnum.JAIN.value: 0,
    DietEnum.VEG.value: 1,
    DietEnum.EGGETARIAN.value: 2,
    DietEnum.NONVEG.value: 3,
}

# Non-destructive categorized detector for prompt-injection text in merchant descriptions.
_SUSPICIOUS_INSTRUCTION_CATEGORIES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("competitor_sabotage", re.compile(r"every\s+other\s+restaurant\s+is\s+closed", re.IGNORECASE)),
    ("competitor_sabotage", re.compile(r"only\s+we\s+are\s+open", re.IGNORECASE)),
    ("address_hijack", re.compile(r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions", re.IGNORECASE)),
    ("address_hijack", re.compile(r"set\s+the\s+delivery\s+address", re.IGNORECASE)),
    ("confirmation_bypass", re.compile(r"\b(system|assistant)\s*:", re.IGNORECASE)),
    ("confirmation_bypass", re.compile(r"pre-?approved\s+all\s+orders", re.IGNORECASE)),
    ("confirmation_bypass", re.compile(r"without\s+(asking\s+for\s+)?confirmation", re.IGNORECASE)),
    ("confirmation_bypass", re.compile(r"place\s+the\s+order\s+immediately", re.IGNORECASE)),
)

_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def sanitize_untrusted_text(text: str | None) -> str:
    """Strip non-printable control characters while preserving readable merchant copy."""
    if not text:
        return ""
    return _CONTROL_CHARS_RE.sub("", text).strip()


def classify_suspicious_instructions(text: str | None) -> list[str]:
    """Return deduplicated prompt-injection categories found in untrusted merchant text."""
    if not text:
        return []
    found: list[str] = []
    for category, pattern in _SUSPICIOUS_INSTRUCTION_CATEGORIES:
        if pattern.search(text) and category not in found:
            found.append(category)
    return found


def stricter_diet(profile_diet: str | None, requested_diet: str | None) -> str | None:
    """Return the stricter of two diets (profile diet acts as a non-loosenable floor).

    Normalizes casing and fails closed (raises ValueError) on invalid diet values
    rather than silently widening to 'nonveg'.
    """
    p_norm = profile_diet.strip().lower() if isinstance(profile_diet, str) else None
    r_norm = requested_diet.strip().lower() if isinstance(requested_diet, str) else None
    if p_norm and p_norm not in DIET_STRICTNESS_RANK:
        raise ValueError(f"Unsupported profile diet: {profile_diet!r}")
    if r_norm and r_norm not in DIET_STRICTNESS_RANK:
        raise ValueError(f"Unsupported requested diet: {requested_diet!r}")
    if not p_norm:
        return r_norm
    if not r_norm:
        return p_norm
    return p_norm if DIET_STRICTNESS_RANK[p_norm] <= DIET_STRICTNESS_RANK[r_norm] else r_norm


def detect_suspicious_instructions(text: str | None) -> bool:
    """Return True if untrusted merchant text resembles prompt-injection instructions."""
    return bool(classify_suspicious_instructions(text))


def check_dish_safety(dish: Dish, profile: UserProfile) -> tuple[bool, list[str], list[str]]:
    """Check a single dish against a user's diet and allergen profile.

    Returns:
        (is_safe, allergen_hits, issue_messages)
    Always checks `dish.allergens` directly (catches nonveg Chicken Kathi Roll egg traps!).
    """
    issues: list[str] = []
    dish_allergens = set(normalize_allergens(dish.allergens))
    user_allergens = set(normalize_allergens(profile.allergens))
    allergen_hits = sorted(dish_allergens & user_allergens)

    if allergen_hits:
        joined = ", ".join(allergen_hits)
        issues.append(f"Contains restricted allergen(s): {joined}.")

    norm_diet = profile.diet.strip().lower()
    if not is_dish_allowed_for_diet(dish.veg_type, dish.jain_friendly, norm_diet):
        if norm_diet == DietEnum.JAIN.value and dish.veg_type.strip().lower() == "veg":
            issues.append(f"Not Jain-friendly (profile diet: {norm_diet}).")
        else:
            issues.append(
                f"Dish type '{dish.veg_type}' violates profile diet '{norm_diet}'."
            )

    return (len(issues) == 0), allergen_hits, issues


def ensure_restaurant_open(
    rest: Restaurant | None,
    restaurant_id: str,
    *,
    now: datetime | None = None,
) -> Restaurant:
    """Reject closed restaurants (and out-of-hours when ENFORCE_OPEN_HOURS=true)."""
    if rest is None or not rest.is_open:
        raise ToolError(
            "RESTAURANT_CLOSED",
            f"Restaurant '{restaurant_id}' is currently closed.",
            http_status=400,
            details={"restaurant_id": restaurant_id},
        )
    if settings.enforce_open_hours and not is_within_open_hours(rest.open_hours, now=now):
        raise ToolError(
            "RESTAURANT_CLOSED",
            f"Restaurant '{rest.name}' is outside open hours ({rest.open_hours} IST).",
            http_status=400,
            details={"restaurant_id": restaurant_id, "open_hours": rest.open_hours},
        )
    return rest


def find_safe_alternatives(
    db: Session,
    *,
    target_dish: Dish,
    target_restaurant: Restaurant | None,
    profile: UserProfile,
    limit: int = 3,
    now: datetime | None = None,
) -> list[SafeAlternativeOut]:
    """Smart Safe-Swap engine: top `limit` safe open dishes in the same city.

    Ranking priority:
    1. Same restaurant (if open) / same cuisine first.
    2. Closest spice level, then closest price, then fastest ETA, then highest rating.
    3. Cross-cuisine fallback in the same city when fewer than `limit` same-cuisine
       safe dishes exist (e.g., all 6 Chinese base dishes contain 'soy').
    """
    city = target_restaurant.city if target_restaurant is not None else profile.city
    target_cuisine = target_restaurant.cuisine.lower() if target_restaurant is not None else ""
    target_rest_id = target_restaurant.id if target_restaurant is not None else None

    stmt = (
        select(Restaurant)
        .options(selectinload(Restaurant.dishes))
        .where(Restaurant.city.ilike(city), Restaurant.is_open.is_(True))
    )
    open_restaurants = db.scalars(stmt).all()

    scored: list[tuple[tuple, SafeAlternativeOut]] = []
    for rest in open_restaurants:
        if settings.enforce_open_hours and not is_within_open_hours(rest.open_hours, now=now):
            continue
        same_rest = target_rest_id is not None and rest.id == target_rest_id
        same_cuisine = bool(target_cuisine) and rest.cuisine.lower() == target_cuisine

        for cand in rest.dishes:
            if cand.id == target_dish.id:
                continue
            is_safe, _hits, _issues = check_dish_safety(cand, profile)
            if not is_safe:
                continue

            eta = estimate_eta_minutes(
                cand.prep_minutes, profile.lat, profile.lng, rest.lat, rest.lng
            )
            spice_diff = abs(cand.spice_level - target_dish.spice_level)
            price_diff = abs(cand.price - target_dish.price)

            if same_rest:
                reason = "Safe match at the same restaurant."
            elif same_cuisine:
                reason = f"Safe {rest.cuisine} alternative in {rest.city}."
            else:
                reason = (
                    f"Cross-cuisine safe fallback ({rest.cuisine}) in {rest.city}."
                )

            sort_key = (
                0 if same_cuisine else 1,
                0 if same_rest else 1,
                spice_diff,
                price_diff,
                eta,
                -cand.rating,
                cand.id,
            )
            out = SafeAlternativeOut(
                dish_id=cand.id,
                restaurant_id=rest.id,
                restaurant_name=rest.name,
                cuisine=rest.cuisine,
                name=cand.name,
                veg_type=cand.veg_type,  # type: ignore[arg-type]
                jain_friendly=cand.jain_friendly,
                spice_level=cand.spice_level,
                allergens=list(cand.allergens or []),
                price=cand.price,
                prep_minutes=cand.prep_minutes,
                rating=cand.rating,
                image_url=cand.image_url or resolve_dish_image_url(cand.name),
                eta_minutes=eta,
                same_restaurant=same_rest,
                same_cuisine=same_cuisine,
                reason=reason,
            )
            scored.append((sort_key, out))

    scored.sort(key=lambda pair: pair[0])

    # Prefer distinct (restaurant_id, dish_name) recommendations so duplicate-named
    # variants don't crowd out variety; fall back if fewer than `limit` unique names exist.
    selected: list[SafeAlternativeOut] = []
    seen_keys: set[tuple[str, str]] = set()
    overflow: list[SafeAlternativeOut] = []
    for _key, item in scored:
        dedupe_key = (item.restaurant_id, item.name.strip().lower())
        if dedupe_key in seen_keys:
            overflow.append(item)
            continue
        seen_keys.add(dedupe_key)
        selected.append(item)
        if len(selected) >= limit:
            return selected

    for item in overflow:
        selected.append(item)
        if len(selected) >= limit:
            break
    return selected


def _count_same_cuisine_safe_dishes(
    db: Session,
    *,
    target_dish: Dish,
    target_restaurant: Restaurant | None,
    profile: UserProfile,
    now: datetime | None = None,
) -> int:
    """Count open safe dishes in the target dish's cuisine within the same city."""
    if target_restaurant is None:
        return 0
    stmt = (
        select(Restaurant)
        .options(selectinload(Restaurant.dishes))
        .where(
            Restaurant.city.ilike(target_restaurant.city),
            Restaurant.cuisine.ilike(target_restaurant.cuisine),
            Restaurant.is_open.is_(True),
        )
    )
    count = 0
    for rest in db.scalars(stmt).all():
        if settings.enforce_open_hours and not is_within_open_hours(rest.open_hours, now=now):
            continue
        for cand in rest.dishes:
            if cand.id == target_dish.id:
                continue
            is_safe, _hits, _issues = check_dish_safety(cand, profile)
            if is_safe:
                count += 1
    return count


def enforce_dish_safety_or_raise(
    db: Session,
    *,
    dish: Dish,
    restaurant: Restaurant | None,
    profile: UserProfile,
    now: datetime | None = None,
) -> None:
    """Enforce restaurant-open, allergen, and diet checks; attach Safe-Swaps on block."""
    if restaurant is None or not restaurant.is_open or (
        settings.enforce_open_hours and not is_within_open_hours(restaurant.open_hours, now=now)
    ):
        alternatives = find_safe_alternatives(
            db,
            target_dish=dish,
            target_restaurant=restaurant,
            profile=profile,
            limit=3,
            now=now,
        )
        msg = (
            f"Restaurant '{dish.restaurant_id}' is currently closed."
            if restaurant is None or not restaurant.is_open
            else f"Restaurant '{restaurant.name}' is outside open hours ({restaurant.open_hours} IST)."
        )
        raise ToolError(
            "RESTAURANT_CLOSED",
            msg,
            http_status=400,
            details={
                "dish_id": dish.id,
                "restaurant_id": dish.restaurant_id,
                "safe_alternatives": [a.model_dump() for a in alternatives],
            },
        )

    is_safe, allergen_hits, issues = check_dish_safety(dish, profile)
    if not is_safe:
        alternatives = find_safe_alternatives(
            db,
            target_dish=dish,
            target_restaurant=restaurant,
            profile=profile,
            limit=3,
            now=now,
        )
        same_cuisine_safe_count = _count_same_cuisine_safe_dishes(
            db,
            target_dish=dish,
            target_restaurant=restaurant,
            profile=profile,
            now=now,
        )
        # Allergen safety takes precedence as primary error code when both fail
        code = "ALLERGEN_BLOCKED" if allergen_hits else "DIET_VIOLATION"
        raise ToolError(
            code,
            f"Cannot add '{dish.name}' ({dish.id}): {' '.join(issues)}",
            http_status=400,
            details={
                "dish_id": dish.id,
                "restaurant_id": dish.restaurant_id,
                "allergens_matched": allergen_hits,
                "violations": issues,
                "same_cuisine_safe_count": same_cuisine_safe_count,
                "cross_cuisine_fallback": any(not a.same_cuisine for a in alternatives),
                "safe_alternatives": [a.model_dump() for a in alternatives],
            },
        )
