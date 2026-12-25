"""Async HTTP client forwarding authenticated MCP calls to the Twiggy Backend API."""

from __future__ import annotations

import json
from typing import Any

import httpx
from mcp.server.mcpserver.exceptions import ToolError as MCPToolError

from mcp_server.config import settings


class BackendAPIClient:
    """Thin HTTP client calling the standalone Backend REST API with caller Bearer JWT."""

    def __init__(
        self,
        *,
        base_url: str | None = None,
        timeout_seconds: float | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = (settings.backend_api_url if base_url is None else base_url).rstrip("/")
        self.timeout_seconds = (
            settings.backend_timeout_seconds if timeout_seconds is None else timeout_seconds
        )
        self._transport = transport

    def _client(self) -> httpx.AsyncClient:
        kwargs: dict[str, Any] = {
            "base_url": self.base_url,
            "timeout": self.timeout_seconds,
        }
        if self._transport is not None:
            kwargs["transport"] = self._transport
        return httpx.AsyncClient(**kwargs)

    async def verify_bearer_token(self, token: str) -> dict[str, Any] | None:
        """Authoritatively validate a Bearer JWT against Backend `GET /api/profile`."""
        try:
            async with self._client() as client:
                resp = await client.get(
                    "/api/profile",
                    headers={"Authorization": f"Bearer {token}"},
                )
        except httpx.RequestError:
            return None

        if resp.status_code != 200:
            return None
        try:
            data = resp.json()
        except ValueError:
            return None
        return data if isinstance(data, dict) else None

    async def request_json(
        self,
        method: str,
        path: str,
        *,
        token: str,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> Any:
        """Execute an authenticated REST request; convert backend errors to structured MCPToolError."""
        headers = {"Authorization": f"Bearer {token}"}
        cleaned_params: list[tuple[str, str]] = []
        if params:
            for k, v in params.items():
                if v is None:
                    continue
                if isinstance(v, list):
                    for item in v:
                        if item is not None:
                            cleaned_params.append((k, str(item)))
                elif isinstance(v, bool):
                    cleaned_params.append((k, "true" if v else "false"))
                else:
                    cleaned_params.append((k, str(v)))

        try:
            async with self._client() as client:
                resp = await client.request(
                    method,
                    path,
                    headers=headers,
                    params=cleaned_params or None,
                    json=json_body,
                )
        except httpx.RequestError as exc:
            raise MCPToolError(
                json.dumps(
                    {
                        "code": "BACKEND_UNAVAILABLE",
                        "message": f"Twiggy backend API is unreachable at {self.base_url}: {exc}",
                    }
                )
            ) from exc

        if 200 <= resp.status_code < 300:
            return resp.json()

        # Normalize backend ToolError / FastAPI error JSON into the exact MCP ToolError envelope
        try:
            body = resp.json()
        except ValueError:
            body = None

        if isinstance(body, dict):
            code = str(body.get("code") or f"HTTP_{resp.status_code}")
            message = str(body.get("detail") or body.get("message") or resp.text or "Request failed.")
            error_obj: dict[str, Any] = {"code": code, "message": message}
            for k, v in body.items():
                if k not in ("code", "detail", "message"):
                    error_obj[k] = v
            raise MCPToolError(json.dumps(error_obj))

        raise MCPToolError(
            json.dumps(
                {
                    "code": f"HTTP_{resp.status_code}",
                    "message": resp.text or f"Backend returned HTTP {resp.status_code}.",
                }
            )
        )
