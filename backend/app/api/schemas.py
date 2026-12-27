"""FastAPI request and response schemas for REST endpoints."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, EmailStr, Field, field_validator, model_validator

from backend.app.database.schemas import (
    DietLiteral,
    UserProfileSchema,
    normalize_allergens,
    normalize_city,
)
from backend.app.tools.schemas import (
    UNTRUSTED_DESCRIPTION_NOTE,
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
    SafeAlternativeOut,
    SplitOrderPlaceOut,
    SplitOrderPreviewOut,
)


class SignUpRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str | None = Field(default=None, max_length=120)
    city: str = "Bengaluru"
    address_text: str = ""
    lat: float | None = Field(default=None, ge=-90.0, le=90.0)
    lng: float | None = Field(default=None, ge=-180.0, le=180.0)
    diet: DietLiteral = "nonveg"
    allergens: list[str] = Field(default_factory=list)
    default_budget: int | None = Field(default=None, gt=0)

    @field_validator("email", mode="before")
    @classmethod
    def _normalize_email(cls, v):
        return v.strip().lower() if isinstance(v, str) else v

    @field_validator("full_name", mode="before")
    @classmethod
    def _clean_full_name(cls, v):
        if isinstance(v, str):
            stripped = v.strip()
            return stripped or None
        return v

    @field_validator("city", mode="before")
    @classmethod
    def _clean_city(cls, v):
        return normalize_city(v) if isinstance(v, str) else v

    @field_validator("diet", mode="before")
    @classmethod
    def _lower_diet(cls, v):
        return v.strip().lower() if isinstance(v, str) else v

    @field_validator("allergens", mode="before")
    @classmethod
    def _clean_allergens(cls, v):
        return normalize_allergens(v)

    @model_validator(mode="after")
    def _validate_coord_pair(self):
        if (self.lat is None) != (self.lng is None):
            raise ValueError("lat and lng must be provided together.")
        return self


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email", mode="before")
    @classmethod
    def _normalize_email(cls, v):
        return v.strip().lower() if isinstance(v, str) else v


class AuthResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    user_id: str
    email: EmailStr
    profile: UserProfileSchema


class ProfileUpdateRequest(BaseModel):
    full_name: str | None = Field(default=None, max_length=120)
    city: str | None = None
    address_text: str | None = None
    lat: float | None = Field(default=None, ge=-90.0, le=90.0)
    lng: float | None = Field(default=None, ge=-180.0, le=180.0)
    diet: DietLiteral | None = None
    allergens: list[str] | None = None
    default_budget: int | None = Field(default=None, gt=0)

    @field_validator("full_name", mode="before")
    @classmethod
    def _clean_full_name(cls, v):
        if isinstance(v, str):
            stripped = v.strip()
            return stripped or None
        return v

    @field_validator("city", mode="before")
    @classmethod
    def _clean_city(cls, v):
        if isinstance(v, str):
            cleaned = normalize_city(v)
            if not cleaned:
                raise ValueError("city cannot be blank.")
            return cleaned
        return v

    @field_validator("diet", mode="before")
    @classmethod
    def _lower_diet(cls, v):
        return v.strip().lower() if isinstance(v, str) else v

    @field_validator("allergens", mode="before")
    @classmethod
    def _clean_allergens(cls, v):
        if v is None:
            return []
        return normalize_allergens(v)

    @model_validator(mode="after")
    def _validate_updates(self):
        fields = self.model_fields_set
        if "city" in fields and self.city is None:
            raise ValueError("city cannot be null.")
        if "diet" in fields and self.diet is None:
            raise ValueError("diet cannot be null.")
        if "address_text" in fields and self.address_text is None:
            raise ValueError("address_text cannot be null.")
        if "lat" in fields or "lng" in fields:
            if self.lat is None or self.lng is None:
                raise ValueError("lat and lng must be provided together as non-null numbers.")
        return self


# ---------------------------------------------------------------------------
# Cart & Order Request Schemas (NO address override on PlaceOrderRequest!)
# Response schemas are re-exported from backend.app.tools.schemas above.
# ---------------------------------------------------------------------------


class CartAddRequest(BaseModel):
    dish_id: str = Field(min_length=1, max_length=10)
    quantity: int = Field(default=1, gt=0, le=50)
    mode: Literal["add", "set"] = "add"
    replace_dish_id: str | None = Field(default=None, min_length=1, max_length=10)
    allow_multi_restaurant: bool = False

    @field_validator("dish_id", "replace_dish_id", mode="before")
    @classmethod
    def _clean_dish_id(cls, v):
        return v.strip().upper() if isinstance(v, str) else v


class CartUpdateItemRequest(BaseModel):
    quantity: int = Field(ge=0, le=50)


class PlaceOrderRequest(BaseModel):
    confirmation_id: str = Field(default="", max_length=64)
    high_value_confirmed: bool = False


class SplitOrderPreviewRequest(BaseModel):
    restaurant_ids: list[str] | None = None

    @field_validator("restaurant_ids", mode="before")
    @classmethod
    def _clean_restaurant_ids(cls, v):
        if v is None:
            return None
        return [str(rid).strip().upper() for rid in v if str(rid).strip()]


class SplitOrderConfirmationItem(BaseModel):
    confirmation_id: str = Field(default="", max_length=64)
    high_value_confirmed: bool = False


class SplitOrderPlaceRequest(BaseModel):
    confirmations: list[SplitOrderConfirmationItem] = Field(min_length=1, max_length=20)


__all__ = [
    "SignUpRequest",
    "LoginRequest",
    "AuthResponse",
    "ProfileUpdateRequest",
    "CartAddRequest",
    "CartUpdateItemRequest",
    "PlaceOrderRequest",
    "SplitOrderPreviewRequest",
    "SplitOrderConfirmationItem",
    "SplitOrderPlaceRequest",
    "UNTRUSTED_DESCRIPTION_NOTE",
    "CartActionMode",
    "DishOut",
    "SafeAlternativeOut",
    "RestaurantSummaryOut",
    "RestaurantSearchResponse",
    "MenuResponse",
    "CartItemOut",
    "CartOut",
    "MultiCartOut",
    "OrderPreviewOut",
    "SplitOrderPreviewOut",
    "SplitOrderPlaceOut",
    "OrderTimelineStep",
    "OrderOut",
    "OrderListOut",
]
