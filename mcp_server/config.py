"""Configuration for the standalone Twiggy MCP Server.

Notice what is intentionally NOT here:
- No DATABASE_URL
- No JWT_SECRET_KEY (tokens are validated authoritatively by the Backend API)
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

MCP_ROOT = Path(__file__).resolve().parent
PROJECT_ROOT = MCP_ROOT.parent
# Load standalone mcp_server/.env first if present, falling back to repo root .env
load_dotenv(MCP_ROOT / ".env")
load_dotenv(PROJECT_ROOT / ".env", override=False)


def _get_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _get_csv_tuple(name: str, default: str) -> tuple[str, ...]:
    raw = os.getenv(name, default)
    return tuple(item.strip() for item in raw.split(",") if item.strip())


@dataclass(frozen=True)
class MCPSettings:
    backend_api_url: str = os.getenv("BACKEND_API_URL", "http://127.0.0.1:8000").rstrip("/")
    backend_timeout_seconds: float = float(os.getenv("BACKEND_TIMEOUT_SECONDS", "30"))
    cors_origins: tuple[str, ...] = _get_csv_tuple(
        "CORS_ORIGINS", "http://localhost:3000,http://localhost:5173"
    )

    mcp_stateless_http: bool = _get_bool("MCP_STATELESS_HTTP", True)
    mcp_json_response: bool = _get_bool("MCP_JSON_RESPONSE", False)
    mcp_enable_dns_rebinding_protection: bool = _get_bool(
        "MCP_ENABLE_DNS_REBINDING_PROTECTION", False
    )
    mcp_allowed_hosts: tuple[str, ...] = _get_csv_tuple(
        "MCP_ALLOWED_HOSTS", "127.0.0.1:*,localhost:*,[::1]:*"
    )
    mcp_allowed_origins: tuple[str, ...] = _get_csv_tuple(
        "MCP_ALLOWED_ORIGINS", "http://127.0.0.1:*,http://localhost:*,http://[::1]:*"
    )


settings = MCPSettings()
