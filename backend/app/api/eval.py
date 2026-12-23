"""Automated-test token endpoint: POST /api/eval/token."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from backend.app.api.deps import resolve_city_center
from backend.app.database.db import get_db
from backend.app.database.models import User, UserProfile
from backend.app.database.schemas import EvalTokenRequest, EvalTokenResponse
from backend.app.security import create_access_token

router = APIRouter(prefix="/api/eval", tags=["eval"])


@router.post("/token", response_model=EvalTokenResponse)
def create_eval_token(
    payload: EvalTokenRequest,
    db: Session = Depends(get_db),
) -> EvalTokenResponse:
    """Create a fresh isolated eval user + profile and return a Bearer JWT."""
    canonical_city, center_lat, center_lng = resolve_city_center(db, payload.city)

    user = User(email=None, password_hash=None, is_eval_user=True)
    profile = UserProfile(
        full_name="Eval User",
        city=canonical_city,
        address_text=f"{canonical_city} Center",
        lat=center_lat,
        lng=center_lng,
        diet=payload.diet,
        allergens=payload.allergens,
        default_budget=payload.budget,
    )
    user.profile = profile
    db.add(user)
    db.commit()
    db.refresh(user)

    token = create_access_token(user.id, is_eval_user=True)
    return EvalTokenResponse(token=token)
