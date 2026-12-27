"""FastAPI application entrypoint for the Twiggy commerce backend API.

The remote Streamable HTTP MCP server runs as a completely separate standalone
service (`mcp_server/main.py` on port 8001) that calls this backend over HTTP
forwarding the caller's Bearer JWT token.
"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from backend.app.api import (
    auth,
    cart,
    chat,
    eval as eval_api,
    group_orders,
    orders,
    profile,
    restaurants,
    suggestions,
    voice,
)
from backend.app.config import settings
from backend.app.database import init_db
from backend.app.tools.errors import ToolError


def create_app() -> FastAPI:
    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        init_db()
        yield

    application = FastAPI(title="Twiggy Commerce Backend", lifespan=lifespan)

    application.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_origins),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.exception_handler(ToolError)
    async def _handle_tool_error(_request: Request, exc: ToolError) -> JSONResponse:
        body = {"detail": exc.detail_text, "code": exc.code}
        if exc.details:
            body.update(exc.details)
        return JSONResponse(status_code=exc.http_status, content=body)

    @application.get("/health", tags=["health"])
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "backend"}

    application.include_router(auth.router)
    application.include_router(profile.router)
    application.include_router(eval_api.router)
    application.include_router(restaurants.router)
    application.include_router(cart.router)
    application.include_router(orders.router)
    application.include_router(chat.router)
    application.include_router(group_orders.router)
    application.include_router(suggestions.router)
    application.include_router(voice.router)

    return application


app = create_app()
