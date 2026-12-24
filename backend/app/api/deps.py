"""Shared FastAPI dependencies: strict Bearer auth and canonical city lookup."""

from __future__ import annotations

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.database.db import get_db
from backend.app.database.models import Restaurant, User
from backend.app.database.schemas import normalize_city
from backend.app.security import InvalidTokenError, decode_access_token

bearer_scheme = HTTPBearer(auto_error=False)


def _unauthorized(detail: str = "Authentication required.") -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    """Validate Authorization: Bearer <jwt> and return the authenticated User."""
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise _unauthorized("Missing or malformed Bearer token.")

    try:
        payload = decode_access_token(credentials.credentials)
    except InvalidTokenError as exc:
        raise _unauthorized(str(exc)) from exc

    user = db.get(User, payload["sub"])
    if user is None:
        raise _unauthorized("User account not found.")
    return user


def get_optional_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User | None:
    """Return the authenticated User when a valid Bearer header is sent, else None.

    If a Bearer header IS supplied but invalid/expired, still fails strictly with 401.
    """
    if credentials is None:
        return None
    return get_current_user(credentials=credentials, db=db)


def resolve_city_center(db: Session, city: str) -> tuple[str, float, float]:
    """Normalize a city name and return (canonical_city, avg_lat, avg_lng) from restaurants."""
    normalized = normalize_city(city)
    if not normalized:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="City is required.",
        )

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
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Unsupported city '{city}'. Supported cities: {supported_label}.",
        )

    canonical_city, avg_lat, avg_lng = row
    return canonical_city, round(float(avg_lat), 6), round(float(avg_lng), 6)
