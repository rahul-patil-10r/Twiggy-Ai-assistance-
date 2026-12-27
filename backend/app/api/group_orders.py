"""Shared Group Cart Link API (Bonus): multi-user ordering with per-member safety checks."""

from __future__ import annotations

import secrets
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from backend.app.api.deps import get_current_user
from backend.app.config import settings
from backend.app.database.db import get_db
from backend.app.database.models import (
    Dish,
    GroupOrder,
    GroupOrderItem,
    Order,
    OrderConfirmation,
    OrderItem,
    OrderStatusEnum,
    Restaurant,
    User,
    UserProfile,
)
from backend.app.tools.commerce import compute_cart_hash
from backend.app.tools.errors import ToolError
from backend.app.tools.safety import enforce_dish_safety_or_raise, ensure_restaurant_open
from backend.app.utils.dish_images import resolve_dish_image_url
from backend.app.utils.geo import estimate_eta_minutes

router = APIRouter(prefix="/api/groups", tags=["group-orders"])


class CreateGroupRequest(BaseModel):
    restaurant_id: str = Field(min_length=1, max_length=10)
    title: str = Field(default="Team Group Order", min_length=1, max_length=120)


class GroupAddItemRequest(BaseModel):
    dish_id: str = Field(min_length=1, max_length=10)
    quantity: int = Field(default=1, gt=0, le=50)


class GroupCheckoutRequest(BaseModel):
    high_value_confirmed: bool = False


class GroupItemOut(BaseModel):
    id: int
    user_id: str
    member_name: str
    dish_id: str
    dish_name: str
    veg_type: str
    jain_friendly: bool
    unit_price: int
    quantity: int
    line_total: int
    image_url: str | None = None


class GroupMemberSplit(BaseModel):
    user_id: str
    member_name: str
    item_count: int
    subtotal: int


class GroupOrderOut(BaseModel):
    id: str
    code: str
    title: str
    share_path: str
    host_user_id: str
    is_host: bool
    restaurant_id: str
    restaurant_name: str
    is_open: bool
    status: str
    order_id: str | None = None
    item_count: int
    combined_total: int
    requires_reconfirmation: bool
    high_value_threshold_inr: int
    items: list[GroupItemOut]
    member_splits: list[GroupMemberSplit]


def _load_group(db: Session, code: str) -> GroupOrder:
    cleaned = code.strip()
    group = db.scalar(
        select(GroupOrder)
        .options(
            selectinload(GroupOrder.restaurant),
            selectinload(GroupOrder.items).selectinload(GroupOrderItem.dish),
        )
        .where(GroupOrder.code == cleaned)
        .execution_options(populate_existing=True)
    )
    if group is None:
        raise ToolError("GROUP_NOT_FOUND", f"Group order '{cleaned}' not found.", http_status=404)
    return group


def _build_group_out(group: GroupOrder, viewer_user_id: str) -> GroupOrderOut:
    items_out: list[GroupItemOut] = []
    by_member: dict[str, dict[str, object]] = {}
    total = 0
    count = 0

    for gi in sorted(group.items, key=lambda x: x.id):
        line_total = gi.unit_price * gi.quantity
        total += line_total
        count += gi.quantity
        items_out.append(
            GroupItemOut(
                id=gi.id,
                user_id=gi.user_id,
                member_name=gi.member_name,
                dish_id=gi.dish_id,
                dish_name=gi.dish.name if gi.dish else gi.dish_id,
                veg_type=gi.dish.veg_type if gi.dish else "veg",
                jain_friendly=bool(gi.dish.jain_friendly) if gi.dish else False,
                unit_price=gi.unit_price,
                quantity=gi.quantity,
                line_total=line_total,
                image_url=(gi.dish.image_url if gi.dish else None)
                or resolve_dish_image_url(gi.dish.name if gi.dish else None),
            )
        )
        bucket = by_member.setdefault(
            gi.user_id,
            {"user_id": gi.user_id, "member_name": gi.member_name, "item_count": 0, "subtotal": 0},
        )
        bucket["item_count"] = int(bucket["item_count"]) + gi.quantity
        bucket["subtotal"] = int(bucket["subtotal"]) + line_total

    rest = group.restaurant
    return GroupOrderOut(
        id=group.id,
        code=group.code,
        title=group.title,
        share_path=f"/?group={group.code}",
        host_user_id=group.host_user_id,
        is_host=group.host_user_id == viewer_user_id,
        restaurant_id=group.restaurant_id,
        restaurant_name=rest.name if rest else group.restaurant_id,
        is_open=bool(rest.is_open) if rest else False,
        status=group.status,
        order_id=group.order_id,
        item_count=count,
        combined_total=total,
        requires_reconfirmation=total > settings.high_value_threshold_inr,
        high_value_threshold_inr=settings.high_value_threshold_inr,
        items=items_out,
        member_splits=[GroupMemberSplit(**m) for m in by_member.values()],
    )


def _require_profile(db: Session, user_id: str) -> UserProfile:
    profile = db.get(UserProfile, user_id)
    if profile is None:
        raise ToolError("PROFILE_NOT_FOUND", "User profile not found.", http_status=404)
    return profile


@router.get("", response_model=list[GroupOrderOut])
def list_my_groups(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[GroupOrderOut]:
    groups = db.scalars(
        select(GroupOrder)
        .options(
            selectinload(GroupOrder.restaurant),
            selectinload(GroupOrder.items).selectinload(GroupOrderItem.dish),
        )
        .where(GroupOrder.host_user_id == current_user.id)
        .order_by(GroupOrder.created_at.desc())
    ).all()
    return [_build_group_out(g, current_user.id) for g in groups]


@router.post("", response_model=GroupOrderOut, status_code=status.HTTP_201_CREATED)
def create_group_order(
    payload: CreateGroupRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> GroupOrderOut:
    rest_id = payload.restaurant_id.strip().upper()
    rest = ensure_restaurant_open(db.get(Restaurant, rest_id), rest_id)
    code = f"grp_{secrets.token_urlsafe(6).replace('-', '').replace('_', '')[:8]}"
    group = GroupOrder(
        code=code,
        title=payload.title.strip() or "Team Group Order",
        host_user_id=current_user.id,
        restaurant_id=rest.id,
        status="OPEN",
    )
    db.add(group)
    db.commit()
    return _build_group_out(_load_group(db, code), current_user.id)


@router.get("/{code}", response_model=GroupOrderOut)
def get_group_order(
    code: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> GroupOrderOut:
    return _build_group_out(_load_group(db, code), current_user.id)


@router.post("/{code}/items", response_model=GroupOrderOut)
def add_group_item(
    code: str,
    payload: GroupAddItemRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> GroupOrderOut:
    group = _load_group(db, code)
    if group.status != "OPEN":
        raise ToolError("GROUP_CLOSED", "This group order has already been placed.", http_status=409)

    profile = _require_profile(db, current_user.id)
    dish_id = payload.dish_id.strip().upper()
    dish = db.get(Dish, dish_id)
    if dish is None:
        raise ToolError("DISH_NOT_FOUND", f"Dish '{dish_id}' not found.", http_status=404)
    if dish.restaurant_id != group.restaurant_id:
        raise ToolError(
            "RESTAURANT_CONFLICT",
            f"This group order is locked to restaurant '{group.restaurant_id}'.",
            http_status=409,
        )

    # Layer 1 safety check against the ADDING MEMBER's own diet & allergens!
    rest = db.get(Restaurant, dish.restaurant_id)
    enforce_dish_safety_or_raise(db, dish=dish, restaurant=rest, profile=profile)

    member_name = (profile.full_name or current_user.email or "Guest").split("@")[0][:120]
    item = GroupOrderItem(
        group_id=group.id,
        user_id=current_user.id,
        member_name=member_name,
        dish_id=dish.id,
        quantity=payload.quantity,
        unit_price=dish.price,
    )
    db.add(item)
    group.updated_at = datetime.now(timezone.utc)
    db.commit()
    return _build_group_out(_load_group(db, code), current_user.id)


@router.delete("/{code}/items/{item_id}", response_model=GroupOrderOut)
def remove_group_item(
    code: str,
    item_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> GroupOrderOut:
    group = _load_group(db, code)
    if group.status != "OPEN":
        raise ToolError("GROUP_CLOSED", "This group order has already been placed.", http_status=409)

    item = next((i for i in group.items if i.id == item_id), None)
    if item is None:
        raise ToolError("ITEM_NOT_FOUND", "Group order item not found.", http_status=404)
    if item.user_id != current_user.id and group.host_user_id != current_user.id:
        raise ToolError(
            "FORBIDDEN",
            "Only the member who added this item or the group host can remove it.",
            http_status=403,
        )

    db.delete(item)
    db.commit()
    return _build_group_out(_load_group(db, code), current_user.id)


@router.post("/{code}/checkout", response_model=GroupOrderOut)
def checkout_group_order(
    code: str,
    payload: GroupCheckoutRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> GroupOrderOut:
    group = _load_group(db, code)
    if group.host_user_id != current_user.id:
        raise ToolError("FORBIDDEN", "Only the group host can check out this group order.", http_status=403)
    if group.status != "OPEN":
        raise ToolError("GROUP_CLOSED", "This group order has already been placed.", http_status=409)
    if not group.items:
        raise ToolError("EMPTY_CART", "Add at least one item before checking out.", http_status=400)

    host_profile = _require_profile(db, current_user.id)
    rest = ensure_restaurant_open(group.restaurant, group.restaurant_id)

    total_amount = sum(i.dish.price * i.quantity for i in group.items)
    if total_amount > settings.high_value_threshold_inr and payload.high_value_confirmed is not True:
        raise ToolError(
            "RECONFIRMATION_REQUIRED",
            (
                f"Group order total ₹{total_amount} exceeds ₹{settings.high_value_threshold_inr}. "
                "Explicit high_value_confirmed=true required."
            ),
            http_status=409,
            details={
                "total_amount": total_amount,
                "high_value_threshold_inr": settings.high_value_threshold_inr,
                "requires_reconfirmation": True,
            },
        )

    now = datetime.now(timezone.utc)
    aggregated: dict[str, int] = {}
    for gi in group.items:
        aggregated[gi.dish_id] = aggregated.get(gi.dish_id, 0) + gi.quantity
    cart_hash = compute_cart_hash(rest.id, sorted(aggregated.items()), total_amount)
    conf_id = f"grpconf_{secrets.token_urlsafe(14)}"
    conf = OrderConfirmation(
        confirmation_id=conf_id,
        user_id=current_user.id,
        cart_id=None,
        restaurant_id=rest.id,
        cart_hash=cart_hash,
        total_amount=total_amount,
        requires_reconfirmation=total_amount > settings.high_value_threshold_inr,
        reconfirmed=payload.high_value_confirmed is True,
        expires_at=now,
        used_at=now,
    )
    db.add(conf)
    db.flush()

    max_prep = max(i.dish.prep_minutes for i in group.items)
    eta_minutes = estimate_eta_minutes(max_prep, host_profile.lat, host_profile.lng, rest.lat, rest.lng)
    order = Order(
        user_id=current_user.id,
        restaurant_id=rest.id,
        confirmation_id=conf_id,
        status=OrderStatusEnum.PLACED.value,
        total_amount=total_amount,
        eta_minutes=eta_minutes,
        delivery_address=host_profile.address_text,
        delivery_lat=host_profile.lat,
        delivery_lng=host_profile.lng,
        created_at=now,
        status_updated_at=now,
    )
    for gi in group.items:
        d = gi.dish
        order.items.append(
            OrderItem(
                dish_id=d.id,
                dish_name=f"{d.name} ({gi.member_name})",
                veg_type=d.veg_type,
                jain_friendly=d.jain_friendly,
                allergens=list(d.allergens or []),
                unit_price=d.price,
                quantity=gi.quantity,
                line_total=d.price * gi.quantity,
            )
        )
    db.add(order)
    db.flush()

    group.status = "ORDERED"
    group.order_id = order.id
    group.updated_at = now
    db.commit()
    return _build_group_out(_load_group(db, code), current_user.id)
