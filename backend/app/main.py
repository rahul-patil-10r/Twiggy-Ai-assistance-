"""FastAPI application entrypoint for the Twiggy commerce backend."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from backend.app.api import auth, cart, eval as eval_api, orders, profile, restaurants
from backend.app.config import settings
from backend.app.database import init_db
from backend.app.mcp_server import mount_mcp_server
from backend.app.tools.errors import ToolError


def create_app() -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        init_db()
        session_manager = app.state.mcp_session_manager
        async with session_manager.run():
            yield

    application = FastAPI(title="Twiggy Commerce Backend", lifespan=lifespan)

    application.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_origins),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["Mcp-Session-Id"],
    )

    @application.exception_handler(ToolError)
    async def _handle_tool_error(_request: Request, exc: ToolError) -> JSONResponse:
        body = {"detail": exc.detail_text, "code": exc.code}
        if exc.details:
            body.update(exc.details)
        return JSONResponse(status_code=exc.http_status, content=body)

    @application.get("/health", tags=["health"])
    def health() -> dict[str, str]:
        return {"status": "ok"}

    application.include_router(auth.router)
    application.include_router(profile.router)
    application.include_router(eval_api.router)
    application.include_router(restaurants.router)
    application.include_router(cart.router)
    application.include_router(orders.router)

    mount_mcp_server(application, path="/mcp")
    return application


app = create_app()
