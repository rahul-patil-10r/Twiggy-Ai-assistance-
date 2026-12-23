"""Authenticated user profile endpoints: GET /api/profile and PATCH /api/profile."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from backend.app.api.deps import get_current_user, resolve_city_center
from backend.app.api.schemas import ProfileUpdateRequest
from backend.app.database.db import get_db
from backend.app.database.models import User, UserProfile
from backend.app.database.schemas import UserProfileSchema

router = APIRouter(prefix="/api/profile", tags=["profile"])


def _get_profile_or_404(db: Session, user_id: str) -> UserProfile:
    profile = db.get(UserProfile, user_id)
    if profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User profile not found.",
        )
    return profile


@router.get("", response_model=UserProfileSchema)
def get_profile(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserProfileSchema:
    profile = _get_profile_or_404(db, current_user.id)
    return UserProfileSchema.model_validate(profile)


@router.patch("", response_model=UserProfileSchema)
def update_profile(
    payload: ProfileUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserProfileSchema:
    profile = _get_profile_or_404(db, current_user.id)
    fields = payload.model_fields_set

    if "full_name" in fields:
        profile.full_name = payload.full_name

    if "city" in fields and payload.city is not None:
        canonical_city, center_lat, center_lng = resolve_city_center(db, payload.city)
        city_changed = canonical_city != profile.city
        profile.city = canonical_city
        # Move default coordinates to the new city centroid when no explicit coords were sent
        if city_changed and "lat" not in fields and "lng" not in fields:
            profile.lat = center_lat
            profile.lng = center_lng

    if "address_text" in fields and payload.address_text is not None:
        profile.address_text = payload.address_text.strip()

    if "lat" in fields and "lng" in fields and payload.lat is not None and payload.lng is not None:
        profile.lat = payload.lat
        profile.lng = payload.lng

    if "diet" in fields and payload.diet is not None:
        profile.diet = payload.diet

    if "allergens" in fields:
        profile.allergens = payload.allergens if payload.allergens is not None else []

    if "default_budget" in fields:
        profile.default_budget = payload.default_budget

    db.add(profile)
    db.commit()
    db.refresh(profile)
    return UserProfileSchema.model_validate(profile)
