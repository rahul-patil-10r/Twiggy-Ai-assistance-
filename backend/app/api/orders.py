"""Authenticated order REST endpoints delegating to Phase 4 core tools.

NO address override parameter is accepted on PlaceOrderRequest; delivery address
and coordinates are always read strictly from DB `user_profiles` inside Layer 1.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from backend.app.api.deps import get_current_user
from backend.app.api.schemas import (
    OrderListOut,
    OrderOut,
    OrderPreviewOut,
    PlaceOrderRequest,
)
from backend.app.database.db import get_db
from backend.app.database.models import User
from backend.app.tools import commerce as tools
from backend.app.tools.commerce import compute_cart_hash

router = APIRouter(prefix="/api/orders", tags=["orders"])

__all__ = ["router", "compute_cart_hash"]


@router.post("/preview", response_model=OrderPreviewOut)
def preview_order(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderPreviewOut:
    return tools.preview_order(db, current_user.id)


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


@router.post("/{order_id}/cancel", response_model=OrderOut)
def cancel_order(
    order_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderOut:
    return tools.cancel_order(db, current_user.id, order_id=order_id)
