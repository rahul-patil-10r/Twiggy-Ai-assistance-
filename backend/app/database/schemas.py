"""Pydantic v2 schemas & normalization helpers matching real dataset bounds.

Key dataset-verified facts enforced here:
- spice_level is 0..5 (NOT 1..5 — 430 dishes in dishes.json have spice_level == 0).
- price_band is 1..4 (current data uses 1, 2, 3).
- Diet enum mapping:
    jain       -> veg_type == "veg" AND jain_friendly == True
    veg        -> veg_type == "veg"
    eggetarian -> veg_type in ("veg", "egg")
    nonveg     -> all ("veg", "egg", "nonveg")
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.app.database.models import DietEnum, OrderStatusEnum, VegTypeEnum

DietLiteral = Literal["veg", "jain", "eggetarian", "nonveg"]
VegTypeLiteral = Literal["veg", "egg", "nonveg"]

CANONICAL_ALLERGENS: frozenset[str] = frozenset(
    {"dairy", "gluten", "soy", "peanut", "tree_nut", "egg", "shellfish"}
)

ALLERGEN_ALIASES: dict[str, str] = {
    "peanut": "peanut",
    "peanuts": "peanut",
    "groundnut": "peanut",
    "groundnuts": "peanut",
    "tree_nut": "tree_nut",
    "tree nut": "tree_nut",
    "tree nuts": "tree_nut",
    "treenut": "tree_nut",
    "nuts": "tree_nut",
    "nut": "tree_nut",
    "dairy": "dairy",
    "milk": "dairy",
    "lactose": "dairy",
    "gluten": "gluten",
    "wheat": "gluten",
    "soy": "soy",
    "soya": "soy",
    "soybean": "soy",
    "egg": "egg",
    "eggs": "egg",
    "shellfish": "shellfish",
    "prawn": "shellfish",
    "prawns": "shellfish",
    "crab": "shellfish",
    "shrimp": "shellfish",
}

CITY_ALIASES: dict[str, str] = {
    "bengaluru": "Bengaluru",
    "bangalore": "Bengaluru",
    "blr": "Bengaluru",
    "mumbai": "Mumbai",
    "bombay": "Mumbai",
    "mum": "Mumbai",
    "delhi": "Delhi",
    "new delhi": "Delhi",
    "del": "Delhi",
    "hyderabad": "Hyderabad",
    "hyd": "Hyderabad",
    "chennai": "Chennai",
    "madras": "Chennai",
    "chn": "Chennai",
    "pune": "Pune",
    "pnq": "Pune",
}


def normalize_allergens(values: list[str] | None) -> list[str]:
    """Lowercase, map aliases, deduplicate, and preserve deterministic order."""
    if not values:
        return []
    seen: list[str] = []
    for raw in values:
        key = raw.strip().lower()
        if not key:
            continue
        canonical = ALLERGEN_ALIASES.get(key, key.replace(" ", "_"))
        if canonical not in seen:
            seen.append(canonical)
    return seen


def normalize_city(value: str) -> str:
    """Normalize city casing and common aliases (e.g. 'Bangalore' -> 'Bengaluru')."""
    cleaned = value.strip()
    return CITY_ALIASES.get(cleaned.lower(), cleaned)


def _coerce_diet(diet: str | DietEnum) -> DietEnum:
    if isinstance(diet, DietEnum):
        return diet
    return DietEnum(diet.strip().lower())


def allowed_veg_types_for_diet(diet: str | DietEnum) -> tuple[str, ...]:
    """Return allowed dish veg_type values for a user's diet."""
    d = _coerce_diet(diet)
    if d in (DietEnum.VEG, DietEnum.JAIN):
        return (VegTypeEnum.VEG.value,)
    if d == DietEnum.EGGETARIAN:
        return (VegTypeEnum.VEG.value, VegTypeEnum.EGG.value)
    return (VegTypeEnum.VEG.value, VegTypeEnum.EGG.value, VegTypeEnum.NONVEG.value)


def is_dish_allowed_for_diet(veg_type: str, jain_friendly: bool, diet: str | DietEnum) -> bool:
    """Single canonical check for diet compatibility (fails closed on unknown diet)."""
    d = _coerce_diet(diet)
    norm_veg = veg_type.strip().lower()
    if norm_veg not in allowed_veg_types_for_diet(d):
        return False
    if d == DietEnum.JAIN and not jain_friendly:
        return False
    return True


# ---------------------------------------------------------------------------
# Dataset / Seed Schemas
# ---------------------------------------------------------------------------


class RestaurantRecord(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str = Field(pattern=r"^R\d{3}$")
    name: str
    city: str
    cuisine: str
    description: str = ""
    lat: float
    lng: float
    rating: float = Field(ge=0.0, le=5.0)
    open_hours: str
    is_open: bool
    price_band: int = Field(ge=1, le=4)


class DishRecord(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str = Field(pattern=r"^D\d{4}$")
    restaurant_id: str = Field(pattern=r"^R\d{3}$")
    name: str
    veg_type: VegTypeLiteral
    jain_friendly: bool
    spice_level: int = Field(ge=0, le=5)  # Real dataset includes 430 dishes with spice_level=0
    allergens: list[str] = Field(default_factory=list)
    price: int = Field(gt=0)
    prep_minutes: int = Field(ge=0)
    rating: float = Field(ge=0.0, le=5.0)

    @field_validator("allergens", mode="before")
    @classmethod
    def _clean_allergens(cls, v):
        return normalize_allergens(v)


# ---------------------------------------------------------------------------
# Eval Token & User Profile Schemas (Required Contract)
# ---------------------------------------------------------------------------


class EvalTokenRequest(BaseModel):
    diet: DietLiteral
    allergens: list[str] = Field(default_factory=list)
    city: str
    budget: int | None = Field(default=None, gt=0)

    @field_validator("diet", mode="before")
    @classmethod
    def _lower_diet(cls, v):
        return v.strip().lower() if isinstance(v, str) else v

    @field_validator("allergens", mode="before")
    @classmethod
    def _clean_allergens(cls, v):
        return normalize_allergens(v)

    @field_validator("city", mode="before")
    @classmethod
    def _clean_city(cls, v):
        return normalize_city(v) if isinstance(v, str) else v


class EvalTokenResponse(BaseModel):
    token: str


class UserProfileSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    user_id: str
    full_name: str | None = None
    city: str
    address_text: str = ""
    lat: float
    lng: float
    diet: DietLiteral
    allergens: list[str] = Field(default_factory=list)
    default_budget: int | None = Field(default=None, gt=0)
    updated_at: datetime | None = None


# ---------------------------------------------------------------------------
# Confirmation & Order Schemas
# ---------------------------------------------------------------------------


class OrderConfirmationSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    confirmation_id: str
    user_id: str
    restaurant_id: str
    cart_hash: str
    total_amount: int = Field(ge=0)
    requires_reconfirmation: bool
    reconfirmed: bool
    expires_at: datetime
    used_at: datetime | None = None


class OrderItemSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    dish_id: str
    dish_name: str
    veg_type: VegTypeLiteral
    jain_friendly: bool
    allergens: list[str]
    unit_price: int = Field(ge=0)
    quantity: int = Field(gt=0)
    line_total: int = Field(ge=0)
    image_url: str | None = None


class OrderSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    user_id: str
    restaurant_id: str
    confirmation_id: str
    status: OrderStatusEnum
    total_amount: int = Field(ge=0)
    eta_minutes: int = Field(ge=0)
    delivery_address: str
    delivery_lat: float
    delivery_lng: float
    created_at: datetime
    status_updated_at: datetime
    cancelled_at: datetime | None = None
    items: list[OrderItemSchema] = Field(default_factory=list)
