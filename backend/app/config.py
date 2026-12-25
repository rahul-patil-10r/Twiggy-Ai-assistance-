"""Application configuration loaded from environment variables / .env."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env")


def _get_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _get_csv_tuple(name: str, default: str) -> tuple[str, ...]:
    raw = os.getenv(name, default)
    return tuple(item.strip() for item in raw.split(",") if item.strip())


@dataclass(frozen=True)
class Settings:
    app_env: str = os.getenv("APP_ENV", "development")
    database_url: str = os.getenv("DATABASE_URL", f"sqlite:///{PROJECT_ROOT / 'twiggy.db'}")
    data_dir: Path = PROJECT_ROOT / "Data"
    cors_origins: tuple[str, ...] = _get_csv_tuple(
        "CORS_ORIGINS", "http://localhost:3000,http://localhost:5173"
    )

    # Auth
    jwt_secret_key: str = os.getenv("JWT_SECRET_KEY", "change-me-to-a-long-random-secret")
    jwt_algorithm: str = os.getenv("JWT_ALGORITHM", "HS256")
    access_token_expire_minutes: int = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "1440"))

    # Business rules & guardrails
    default_timezone: str = os.getenv("DEFAULT_TIMEZONE", "Asia/Kolkata")
    enforce_open_hours: bool = _get_bool("ENFORCE_OPEN_HOURS", False)
    confirmation_ttl_minutes: int = int(os.getenv("CONFIRMATION_TTL_MINUTES", "10"))
    high_value_threshold_inr: int = int(os.getenv("HIGH_VALUE_THRESHOLD_INR", "2000"))
    order_status_step_seconds: int = int(os.getenv("ORDER_STATUS_STEP_SECONDS", "15"))

    # Genie Agent -> Standalone MCP Server HTTP connection & LLM (Phase 6)
    mcp_server_url: str = os.getenv("MCP_SERVER_URL", "http://localhost:8001/mcp")
    mcp_client_timeout_seconds: float = float(os.getenv("MCP_CLIENT_TIMEOUT_SECONDS", "30"))
    llm_provider: str = os.getenv("LLM_PROVIDER", "gemini")
    gemini_api_key: str = os.getenv("GEMINI_API_KEY", "")
    gemini_model: str = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
    gemini_base_url: str = os.getenv(
        "GEMINI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta"
    )
    agent_max_tool_turns: int = int(os.getenv("AGENT_MAX_TOOL_TURNS", "8"))


settings = Settings()
