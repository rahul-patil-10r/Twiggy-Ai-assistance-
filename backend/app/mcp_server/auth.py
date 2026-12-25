"""Bearer token authentication for the Twiggy MCP Server (Layer 2).

Validates the exact same HS256 JWT Bearer tokens issued by:
- POST /api/auth/login
- POST /api/auth/signup
- POST /api/eval/token

Uses the official MCP Python SDK TokenVerifier protocol and AuthContextMiddleware
so every tool call is strictly isolated to the authenticated user's `user_id`.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Iterator

import anyio
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import AccessToken
from mcp.server.mcpserver.exceptions import ToolError as MCPToolError
from sqlalchemy.orm import Session

from backend.app.database.models import User
from backend.app.security import InvalidTokenError, decode_access_token


class TwiggyTokenVerifier:
    """Official MCP SDK TokenVerifier validating Twiggy JWT Bearer tokens."""

    def __init__(self, open_db: Callable[[], Iterator[Session]]) -> None:
        self._open_db = open_db

    def _lookup_user_is_eval(self, user_id: str) -> bool | None:
        """Return authoritative user.is_eval_user from DB, or None if user does not exist."""
        gen = self._open_db()
        try:
            db = next(gen)
            user = db.get(User, user_id)
            return None if user is None else bool(user.is_eval_user)
        finally:
            try:
                next(gen)
            except StopIteration:
                pass

    async def verify_token(self, token: str) -> AccessToken | None:
        """Verify JWT signature/expiry and confirm the subject User still exists."""
        cleaned = token.strip() if token else ""
        if not cleaned:
            return None

        try:
            payload = decode_access_token(cleaned)
        except InvalidTokenError:
            return None

        user_id = payload["sub"]
        is_eval_user = await anyio.to_thread.run_sync(self._lookup_user_is_eval, user_id)
        if is_eval_user is None:
            return None

        exp = payload.get("exp")
        expires_at = int(exp) if isinstance(exp, (int, float)) else None

        return AccessToken(
            token=cleaned,
            client_id=user_id,
            subject=user_id,
            scopes=[],
            expires_at=expires_at,
            claims={
                "is_eval_user": is_eval_user,
            },
        )


def require_authenticated_user_id() -> str:
    """Return the authenticated user's ID from the MCP auth context, failing closed."""
    access_token = get_access_token()
    if access_token is None:
        raise MCPToolError("Authentication required: missing Bearer token context.")
    user_id = access_token.subject or access_token.client_id
    if not user_id or not user_id.strip():
        raise MCPToolError("Authentication required: invalid token subject.")
    return user_id
