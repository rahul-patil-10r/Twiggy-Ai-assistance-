"""Authenticated order endpoints: preview, place, list/history, track, and cancel.

Security & integrity baked in:
- Every query filters strictly by authenticated `current_user.id`.
- Delivery address and coordinates ALWAYS come from DB `user_profiles` (never request payload).
- `POST /api/orders` requires a valid, unexpired, unused, cart-matched `confirmation_id`.
- Orders above `HIGH_VALUE_THRESHOLD_INR` (default ₹2,000) require `high_value_confirmed=True`.
- Closed restaurants are rejected on both preview AND placement.
"""

from __future__ import annotations

import hashlib
import json
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from backend.app.api.cart import build_cart_out, load_user_cart
from backend.app.api.deps import get_current_user
from backend.app.api.schemas import (
    OrderListOut,
    OrderOut,
    OrderPreviewOut,
    OrderTimelineStep,
    PlaceOrderRequest,
)
from backend.app.config import settings
from backend.app.database.db import get_db
from backend.app.database.models import (
    Order,
    OrderConfirmation,
    OrderItem,
    OrderStatusEnum,
    Restaurant,
    User,
    UserProfile,
)
from backend.app.database.schemas import OrderItemSchema
from backend.app.utils.geo import estimate_eta_minutes, is_within_open_hours
from backend.app.utils.order_lifecycle import (
    CANCELLABLE_STATUSES,
    advance_order_status,
    build_order_timeline,
    ensure_utc,
)

router = APIRouter(prefix="/api/orders", tags=["orders"])


def compute_cart_hash(restaurant_id: str, items: list[tuple[str, int]], total_amount: int) -> str:
    """Deterministic SHA-256 hash binding a confirmation_id to the exact cart snapshot."""
    canonical = {
        "restaurant_id": restaurant_id,
        "items": sorted([[dish_id, qty] for dish_id, qty in items]),
        "total_amount": total_amount,
    }
    raw = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _load_user_order(db: Session, user_id: str, order_id: str) -> Order:
    order = db.scalar(
        select(Order)
        .options(selectinload(Order.items), selectinload(Order.restaurant))
        .where(Order.id == order_id, Order.user_id == user_id)
    )
    if order is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Order not found.",
        )
    return order


def _build_order_out(order: Order) -> OrderOut:
    timeline = [OrderTimelineStep(**step) for step in build_order_timeline(order)]
    return OrderOut(
        id=order.id,
        user_id=order.user_id,
        restaurant_id=order.restaurant_id,
        restaurant_name=order.restaurant.name if order.restaurant else order.restaurant_id,
        confirmation_id=order.confirmation_id,
        status=OrderStatusEnum(order.status),
        total_amount=order.total_amount,
        eta_minutes=order.eta_minutes,
        delivery_address=order.delivery_address,
        delivery_lat=order.delivery_lat,
        delivery_lng=order.delivery_lng,
        created_at=ensure_utc(order.created_at),
        status_updated_at=ensure_utc(order.status_updated_at),
        cancelled_at=ensure_utc(order.cancelled_at) if order.cancelled_at else None,
        can_cancel=order.status in CANCELLABLE_STATUSES,
        items=[OrderItemSchema.model_validate(i) for i in order.items],
        timeline=timeline,
    )


def _ensure_restaurant_open(rest: Restaurant | None, restaurant_id: str) -> Restaurant:
    if rest is None or not rest.is_open:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"RESTAURANT_CLOSED: Restaurant '{restaurant_id}' is currently closed.",
        )
    if settings.enforce_open_hours and not is_within_open_hours(rest.open_hours):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"RESTAURANT_CLOSED: Restaurant '{rest.name}' is outside open hours "
                f"({rest.open_hours} IST)."
            ),
        )
    return rest


@router.post("/preview", response_model=OrderPreviewOut)
def preview_order(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderPreviewOut:
    cart = load_user_cart(db, current_user.id)
    if cart is None or not cart.items or not cart.restaurant_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cart is empty.",
        )

    rest = _ensure_restaurant_open(cart.restaurant, cart.restaurant_id)
    profile = db.get(UserProfile, current_user.id)
    if profile is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User profile not found.")

    cart_out = build_cart_out(cart, profile)
    total_amount = cart_out.subtotal
    max_prep = max(ci.dish.prep_minutes for ci in cart.items)
    eta_minutes = estimate_eta_minutes(max_prep, profile.lat, profile.lng, rest.lat, rest.lng)
    cart_hash = compute_cart_hash(
        rest.id, [(ci.dish_id, ci.quantity) for ci in cart.items], total_amount
    )

    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(minutes=settings.confirmation_ttl_minutes)
    requires_reconfirm = total_amount > settings.high_value_threshold_inr
    confirmation_id = f"conf_{secrets.token_urlsafe(18)}"

    conf = OrderConfirmation(
        confirmation_id=confirmation_id,
        user_id=current_user.id,
        cart_id=cart.id,
        restaurant_id=rest.id,
        cart_hash=cart_hash,
        total_amount=total_amount,
        requires_reconfirmation=requires_reconfirm,
        reconfirmed=False,
        expires_at=expires_at,
        used_at=None,
    )
    db.add(conf)
    db.commit()

    return OrderPreviewOut(
        confirmation_id=confirmation_id,
        restaurant_id=rest.id,
        restaurant_name=rest.name,
        items=cart_out.items,
        total_amount=total_amount,
        eta_minutes=eta_minutes,
        requires_reconfirmation=requires_reconfirm,
        high_value_threshold_inr=settings.high_value_threshold_inr,
        expires_at=expires_at,
        delivery_address=profile.address_text,
    )


@router.post("", response_model=OrderOut, status_code=status.HTTP_201_CREATED)
def place_order(
    payload: PlaceOrderRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderOut:
    conf = db.get(OrderConfirmation, payload.confirmation_id)
    if conf is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="INVALID_CONFIRMATION: Call preview_order before placing an order.",
        )
    if conf.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="CONFIRMATION_USER_MISMATCH: Confirmation token belongs to another user.",
        )
    if conf.used_at is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="CONFIRMATION_ALREADY_USED: This confirmation token was already used.",
        )

    now = datetime.now(timezone.utc)
    if ensure_utc(conf.expires_at) <= now:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="CONFIRMATION_EXPIRED: Preview expired. Call preview_order again.",
        )

    cart = load_user_cart(db, current_user.id)
    if cart is None or not cart.items or not cart.restaurant_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="CART_CHANGED: Cart is empty.",
        )

    rest = _ensure_restaurant_open(cart.restaurant, cart.restaurant_id)
    total_amount = sum(ci.dish.price * ci.quantity for ci in cart.items)
    current_hash = compute_cart_hash(
        rest.id, [(ci.dish_id, ci.quantity) for ci in cart.items], total_amount
    )
    if rest.id != conf.restaurant_id or current_hash != conf.cart_hash:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="CART_CHANGED: Cart changed after preview. Call preview_order again.",
        )

    if total_amount > settings.high_value_threshold_inr and not payload.high_value_confirmed:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"RECONFIRMATION_REQUIRED: Order total ₹{total_amount} exceeds "
                f"₹{settings.high_value_threshold_inr}. Explicit high_value_confirmed=true required."
            ),
        )

    profile = db.get(UserProfile, current_user.id)
    if profile is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User profile not found.")

    max_prep = max(ci.dish.prep_minutes for ci in cart.items)
    eta_minutes = estimate_eta_minutes(max_prep, profile.lat, profile.lng, rest.lat, rest.lng)

    conf.reconfirmed = payload.high_value_confirmed
    conf.used_at = now

    order = Order(
        user_id=current_user.id,
        restaurant_id=rest.id,
        confirmation_id=conf.confirmation_id,
        status=OrderStatusEnum.PLACED.value,
        total_amount=total_amount,
        eta_minutes=eta_minutes,
        # Address integrity: strictly from DB profile, never from request payload
        delivery_address=profile.address_text,
        delivery_lat=profile.lat,
        delivery_lng=profile.lng,
        created_at=now,
        status_updated_at=now,
    )
    for ci in sorted(cart.items, key=lambda x: x.dish_id):
        dish = ci.dish
        order.items.append(
            OrderItem(
                dish_id=dish.id,
                dish_name=dish.name,
                veg_type=dish.veg_type,
                jain_friendly=dish.jain_friendly,
                allergens=list(dish.allergens or []),
                unit_price=dish.price,
                quantity=ci.quantity,
                line_total=dish.price * ci.quantity,
            )
        )

    db.add(order)
    for ci in list(cart.items):
        db.delete(ci)
    cart.restaurant_id = None

    db.commit()
    loaded = _load_user_order(db, current_user.id, order.id)
    return _build_order_out(loaded)


@router.get("", response_model=OrderListOut)
def list_orders(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderListOut:
    orders = db.scalars(
        select(Order)
        .options(selectinload(Order.items), selectinload(Order.restaurant))
        .where(Order.user_id == current_user.id)
        .order_by(Order.created_at.desc())
    ).all()

    out = [_build_order_out(advance_order_status(order, db)) for order in orders]
    return OrderListOut(count=len(out), orders=out)


@router.get("/{order_id}", response_model=OrderOut)
def track_order(
    order_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderOut:
    order = _load_user_order(db, current_user.id, order_id)
    order = advance_order_status(order, db)
    return _build_order_out(order)


@router.post("/{order_id}/cancel", response_model=OrderOut)
def cancel_order(
    order_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderOut:
    order = _load_user_order(db, current_user.id, order_id)
    order = advance_order_status(order, db)

    if order.status not in CANCELLABLE_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot cancel order in status '{order.status}'.",
        )

    now = datetime.now(timezone.utc)
    order.status = OrderStatusEnum.CANCELLED.value
    order.status_updated_at = now
    order.cancelled_at = now
    db.add(order)
    db.commit()
    db.refresh(order)
    return _build_order_out(order)
