"""Authenticated order REST endpoints delegating to Phase 4 core tools.

NO address override parameter is accepted on PlaceOrderRequest; delivery address
and coordinates are always read strictly from DB `user_profiles` inside Layer 1.
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from backend.app.api.deps import get_current_user
from backend.app.api.schemas import (
    OrderListOut,
    OrderOut,
    OrderPreviewOut,
    PlaceOrderRequest,
    SplitOrderPlaceOut,
    SplitOrderPlaceRequest,
    SplitOrderPreviewOut,
    SplitOrderPreviewRequest,
)
from backend.app.config import settings
from backend.app.database.db import get_db
from backend.app.database.models import User
from backend.app.tools import commerce as tools
from backend.app.tools.commerce import compute_cart_hash
from backend.app.utils.order_lifecycle import TERMINAL_STATUSES, ensure_utc

router = APIRouter(prefix="/api/orders", tags=["orders"])

__all__ = ["router", "compute_cart_hash"]


@router.post("/preview", response_model=OrderPreviewOut)
def preview_order(
    restaurant_id: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderPreviewOut:
    return tools.preview_order(db, current_user.id, restaurant_id=restaurant_id)


@router.post("/split/preview", response_model=SplitOrderPreviewOut)
def preview_split_orders(
    payload: SplitOrderPreviewRequest | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SplitOrderPreviewOut:
    return tools.preview_split_orders(
        db,
        current_user.id,
        restaurant_ids=payload.restaurant_ids if payload else None,
    )


@router.post("/split", response_model=SplitOrderPlaceOut, status_code=status.HTTP_201_CREATED)
def place_split_orders(
    payload: SplitOrderPlaceRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SplitOrderPlaceOut:
    return tools.place_split_orders(
        db,
        current_user.id,
        confirmations=[
            (item.confirmation_id, item.high_value_confirmed)
            for item in payload.confirmations
        ],
    )


@router.post("", response_model=OrderOut, status_code=status.HTTP_201_CREATED)
def place_order(
    payload: PlaceOrderRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderOut:
    return tools.place_order(
        db,
        current_user.id,
        confirmation_id=payload.confirmation_id,
        high_value_confirmed=payload.high_value_confirmed,
    )


@router.get("", response_model=OrderListOut)
def list_orders(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderListOut:
    return tools.list_orders(db, current_user.id)


@router.get("/{order_id}", response_model=OrderOut)
def track_order(
    order_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderOut:
    return tools.track_order(db, current_user.id, order_id=order_id)


def _status_value(order: OrderOut) -> str:
    return order.status.value if hasattr(order.status, "value") else str(order.status)


def _format_order_sse(order: OrderOut, *, event: str = "order_update") -> str:
    step = max(1, settings.order_status_step_seconds)
    now = datetime.now(timezone.utc)
    created = ensure_utc(order.created_at)
    elapsed = max(0.0, (now - created).total_seconds())
    total_sim_seconds = step * 4  # 4 transitions: PLACED->ACCEPTED->PREPARING->OUT_FOR_DELIVERY->DELIVERED
    progress_ratio = min(1.0, elapsed / total_sim_seconds) if total_sim_seconds > 0 else 1.0
    if _status_value(order) in TERMINAL_STATUSES:
        remaining_minutes = 0
        next_step_seconds = 0
    else:
        remaining_minutes = max(1, round(order.eta_minutes * (1.0 - progress_ratio)))
        next_step_seconds = max(0, round(step - (elapsed % step)))

    payload = order.model_dump(mode="json")
    payload["eta_remaining_minutes"] = remaining_minutes
    payload["next_step_in_seconds"] = next_step_seconds
    payload["step_seconds"] = step
    return f"event: {event}\ndata: {json.dumps(payload, default=str)}\n\n"


@router.get("/{order_id}/stream")
async def stream_order_status(
    order_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    """SSE stream (G3) emitting live order lifecycle transitions & ETA countdown."""
    # Validate ownership & existence upfront before starting the SSE stream (returns 404/403 cleanly)
    initial_order = tools.track_order(db, current_user.id, order_id=order_id)
    user_id = current_user.id
    db_factory = request.app.dependency_overrides.get(get_db, get_db)

    async def _generator():
        last_status = _status_value(initial_order)
        yield _format_order_sse(initial_order, event="order_update")
        if last_status in TERMINAL_STATUSES:
            yield _format_order_sse(initial_order, event="done")
            return

        # Cap stream lifetime generously (~3 minutes or 12 * step_seconds)
        max_ticks = max(60, settings.order_status_step_seconds * 12)
        for _tick in range(max_ticks):
            if await request.is_disconnected():
                break
            await asyncio.sleep(1.0)
            gen = db_factory()
            try:
                tick_db = next(gen)
                current = tools.track_order(tick_db, user_id, order_id=order_id)
            finally:
                try:
                    next(gen)
                except StopIteration:
                    pass

            status_val = _status_value(current)
            if status_val != last_status or _tick % 3 == 0:
                last_status = status_val
                yield _format_order_sse(current, event="order_update")

            if status_val in TERMINAL_STATUSES:
                yield _format_order_sse(current, event="done")
                break

    return StreamingResponse(
        _generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/{order_id}/cancel", response_model=OrderOut)
def cancel_order(
    order_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderOut:
    return tools.cancel_order(db, current_user.id, order_id=order_id)
