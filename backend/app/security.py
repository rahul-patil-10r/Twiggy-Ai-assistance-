"""Password hashing (Argon2id) and stateless signed JWT Bearer token helpers."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from backend.app.config import settings

_password_hasher = PasswordHasher()


class InvalidTokenError(Exception):
    """Raised when a Bearer JWT is malformed, expired, or fails verification."""


def hash_password(password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    return _password_hasher.hash(password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify a plaintext password against a stored Argon2 hash."""
    try:
        return _password_hasher.verify(password_hash, plain_password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def create_access_token(
    user_id: str,
    *,
    is_eval_user: bool = False,
    expires_minutes: int | None = None,
) -> str:
    """Mint a signed HS256 JWT Bearer token bound to user_id."""
    now = datetime.now(timezone.utc)
    ttl_minutes = (
        settings.access_token_expire_minutes if expires_minutes is None else expires_minutes
    )
    payload: dict[str, Any] = {
        "sub": user_id,
        "is_eval_user": is_eval_user,
        "typ": "access",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=ttl_minutes)).timestamp()),
    }
    return jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str) -> dict[str, Any]:
    """Decode and validate a signed Bearer JWT, returning its claims."""
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
            options={"require": ["sub", "exp", "iat"]},
        )
    except jwt.PyJWTError as exc:
        raise InvalidTokenError("Invalid or expired access token.") from exc

    if payload.get("typ") != "access":
        raise InvalidTokenError("Invalid token type.")
    sub = payload.get("sub")
    if not isinstance(sub, str) or not sub.strip():
        raise InvalidTokenError("Invalid token subject.")
    return payload
