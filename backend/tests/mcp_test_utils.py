"""Shared test helper wiring the decoupled Backend API and Standalone MCP Server."""

from __future__ import annotations

from contextlib import asynccontextmanager

import httpx

from backend.app.database.db import get_db
from backend.app.main import create_app
from mcp_server.main import create_mcp_app


def build_decoupled_apps(override_get_db):
    """Return (backend_app, mcp_app) connected strictly over HTTP (ASGITransport)."""
    backend_app = create_app()
    backend_app.dependency_overrides[get_db] = override_get_db
    mcp_app = create_mcp_app(
        backend_api_url="http://backend",
        backend_transport=httpx.ASGITransport(app=backend_app),
    )
    return backend_app, mcp_app


@asynccontextmanager
async def running_pair(backend_app, mcp_app):
    """Run both independent ASGI lifespans concurrently."""
    async with backend_app.router.lifespan_context(backend_app):
        async with mcp_app.router.lifespan_context(mcp_app):
            yield
