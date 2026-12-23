"""Authentication endpoints: sign up and log in with Argon2 + JWT Bearer tokens."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.api.deps import resolve_city_center
from backend.app.api.schemas import AuthResponse, LoginRequest, SignUpRequest
from backend.app.database.db import get_db
from backend.app.database.models import User, UserProfile
from backend.app.database.schemas import UserProfileSchema
from backend.app.security import create_access_token, hash_password, verify_password

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/signup", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def signup(payload: SignUpRequest, db: Session = Depends(get_db)) -> AuthResponse:
    email = payload.email.lower()
    canonical_city, center_lat, center_lng = resolve_city_center(db, payload.city)

    existing = db.scalar(select(User).where(User.email == email))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )

    lat = payload.lat if payload.lat is not None else center_lat
    lng = payload.lng if payload.lng is not None else center_lng

    user = User(
        email=email,
        password_hash=hash_password(payload.password),
        is_eval_user=False,
    )
    profile = UserProfile(
        full_name=payload.full_name,
        city=canonical_city,
        address_text=payload.address_text.strip(),
        lat=lat,
        lng=lng,
        diet=payload.diet,
        allergens=payload.allergens,
        default_budget=payload.default_budget,
    )
    user.profile = profile
    db.add(user)

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        ) from exc

    db.refresh(user)
    db.refresh(profile)

    token = create_access_token(user.id, is_eval_user=False)
    return AuthResponse(
        access_token=token,
        user_id=user.id,
        email=user.email,  # type: ignore[arg-type]
        profile=UserProfileSchema.model_validate(profile),
    )


@router.post("/login", response_model=AuthResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> AuthResponse:
    email = payload.email.lower()
    user = db.scalar(select(User).where(User.email == email))

    if (
        user is None
        or user.is_eval_user
        or not user.password_hash
        or not verify_password(payload.password, user.password_hash)
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    profile = db.get(UserProfile, user.id)
    if profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User profile not found.",
        )

    token = create_access_token(user.id, is_eval_user=user.is_eval_user)
    return AuthResponse(
        access_token=token,
        user_id=user.id,
        email=user.email,  # type: ignore[arg-type]
        profile=UserProfileSchema.model_validate(profile),
    )
