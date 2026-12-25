"""Structured errors raised by Phase 4 core business-tool functions (Layer 1)."""

from __future__ import annotations

from typing import Any


class ToolError(Exception):
    """Structured domain error shared by REST endpoints and the MCP server.

    `code` is a stable machine-readable string (e.g. ALLERGEN_BLOCKED,
    CONFIRMATION_EXPIRED). `details` carries optional structured context such
    as `violations` or `safe_alternatives`.
    """

    def __init__(
        self,
        code: str,
        message: str,
        *,
        http_status: int = 400,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status
        self.details: dict[str, Any] = details or {}

    @property
    def detail_text(self) -> str:
        prefix = f"{self.code}: "
        return self.message if self.message.startswith(prefix) else f"{prefix}{self.message}"

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "error": True,
            "code": self.code,
            "message": self.message,
        }
        if self.details:
            payload.update(self.details)
        return payload
