"""Shared FastAPI dependencies: strict Bearer auth and canonical city lookup."""

from __future__ import annotations

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from backend.app.database.db import get_db
from backend.app.database.models import User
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
    from backend.app.tools.commerce import lookup_city_center
    from backend.app.tools.errors import ToolError

    try:
        return lookup_city_center(db, city)
    except ToolError as exc:
        raise HTTPException(
            status_code=exc.http_status,
            detail=exc.message,
        ) from exc
