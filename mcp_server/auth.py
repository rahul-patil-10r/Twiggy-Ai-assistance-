"""Bearer token verification for the standalone Twiggy MCP Server.

Zero JWT secret or DB access required in this service: every Bearer token is
verified authoritatively against the Backend API's `GET /api/profile` endpoint.
"""

from __future__ import annotations

import base64
import json

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.auth.provider import AccessToken
from mcp.server.mcpserver.exceptions import ToolError as MCPToolError

from mcp_server.backend_client import BackendAPIClient


def _peek_exp_claim(token: str) -> int | None:
    """Read `exp` purely for AccessToken metadata AFTER backend validation succeeds."""
    parts = token.split(".")
    if len(parts) != 3:
        return None
    try:
        padded = parts[1] + "=" * ((4 - len(parts[1]) % 4) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
        exp = payload.get("exp")
        return int(exp) if isinstance(exp, (int, float)) else None
    except Exception:
        return None


class BackendTokenVerifier:
    """Official MCP SDK TokenVerifier delegating JWT validation to the Backend REST API."""

    def __init__(self, backend_client: BackendAPIClient) -> None:
        self._backend = backend_client

    async def verify_token(self, token: str) -> AccessToken | None:
        cleaned = token.strip() if token else ""
        if not cleaned:
            return None

        profile = await self._backend.verify_bearer_token(cleaned)
        if not profile:
            return None

        user_id = profile.get("user_id")
        if not isinstance(user_id, str) or not user_id.strip():
            return None

        return AccessToken(
            token=cleaned,
            client_id=user_id,
            subject=user_id,
            scopes=[],
            expires_at=_peek_exp_claim(cleaned),
            claims={
                "city": profile.get("city"),
                "diet": profile.get("diet"),
            },
        )


def require_bearer_token() -> str:
    """Return the verified caller Bearer JWT to forward to the Backend REST API."""
    access_token = get_access_token()
    if access_token is None or not access_token.token or not access_token.token.strip():
        raise MCPToolError("Authentication required: missing Bearer token context.")
    return access_token.token.strip()
