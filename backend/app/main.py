"""FastAPI application entrypoint for the Twiggy commerce backend."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.app.api import auth, cart, eval as eval_api, orders, profile, restaurants
from backend.app.config import settings
from backend.app.database import init_db


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    yield


def create_app() -> FastAPI:
    application = FastAPI(title="Twiggy Commerce Backend", lifespan=lifespan)

    application.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_origins),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.get("/health", tags=["health"])
    def health() -> dict[str, str]:
        return {"status": "ok"}

    application.include_router(auth.router)
    application.include_router(profile.router)
    application.include_router(eval_api.router)
    application.include_router(restaurants.router)
    application.include_router(cart.router)
    application.include_router(orders.router)
    return application


app = create_app()
