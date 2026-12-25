"""Standalone FastAPI ASGI entrypoint for the Twiggy MCP Server (`/mcp`).

Run locally:
    uvicorn mcp_server.main:app --port 8001 --reload
"""

from __future__ import annotations

from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from mcp.server.auth.middleware.auth_context import AuthContextMiddleware
from mcp.server.auth.middleware.bearer_auth import BearerAuthBackend, RequireAuthMiddleware
from mcp.server.lowlevel.server import StreamableHTTPASGIApp
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.server.transport_security import TransportSecuritySettings
from starlette.middleware.authentication import AuthenticationMiddleware
from starlette.routing import Route

from mcp_server.auth import BackendTokenVerifier
from mcp_server.backend_client import BackendAPIClient
from mcp_server.config import settings
from mcp_server.server import create_mcp_server


def create_mcp_app(
    *,
    backend_api_url: str | None = None,
    backend_transport: httpx.AsyncBaseTransport | None = None,
    stateless_http: bool | None = None,
    json_response: bool | None = None,
    transport_security: TransportSecuritySettings | None = None,
    path: str = "/mcp",
) -> FastAPI:
    """Create the standalone Streamable HTTP MCP server app."""
    backend_client = BackendAPIClient(
        base_url=backend_api_url,
        transport=backend_transport,
    )
    mcp_server = create_mcp_server(backend_client=backend_client)
    token_verifier = BackendTokenVerifier(backend_client)

    if transport_security is None:
        transport_security = TransportSecuritySettings(
            enable_dns_rebinding_protection=settings.mcp_enable_dns_rebinding_protection,
            allowed_hosts=list(settings.mcp_allowed_hosts),
            allowed_origins=list(settings.mcp_allowed_origins),
        )

    session_manager = StreamableHTTPSessionManager(
        app=mcp_server._lowlevel_server,  # type: ignore[attr-defined]
        event_store=None,
        json_response=settings.mcp_json_response if json_response is None else json_response,
        stateless=settings.mcp_stateless_http if stateless_http is None else stateless_http,
        security_settings=transport_security,
    )
    mcp_server._lowlevel_server._session_manager = session_manager  # type: ignore[attr-defined]

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        async with session_manager.run():
            yield

    application = FastAPI(title="Twiggy Standalone MCP Server", lifespan=lifespan)

    application.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_origins),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["Mcp-Session-Id"],
    )

    @application.get("/health", tags=["health"])
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "mcp_server", "backend_url": backend_client.base_url}

    mcp_asgi = StreamableHTTPASGIApp(session_manager)
    protected_mcp = RequireAuthMiddleware(mcp_asgi, required_scopes=[])
    protected_mcp = AuthContextMiddleware(protected_mcp)
    protected_mcp = AuthenticationMiddleware(
        protected_mcp,
        backend=BearerAuthBackend(token_verifier),
    )

    normalized_path = "/" + path.strip("/")
    application.router.routes.append(Route(normalized_path, endpoint=protected_mcp))
    application.router.routes.append(Route(f"{normalized_path}/", endpoint=protected_mcp))

    application.state.mcp_server = mcp_server
    application.state.mcp_session_manager = session_manager
    application.state.backend_client = backend_client
    return application


app = create_mcp_app()
