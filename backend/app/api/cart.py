"""Authenticated cart CRUD endpoints (strict per-user isolation, single-restaurant MVP)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from backend.app.api.deps import get_current_user
from backend.app.api.schemas import CartAddRequest, CartItemOut, CartOut, CartUpdateItemRequest
from backend.app.config import settings
from backend.app.database.db import get_db
from backend.app.database.models import Cart, CartItem, Dish, Restaurant, User, UserProfile
from backend.app.utils.geo import estimate_eta_minutes, is_within_open_hours

router = APIRouter(prefix="/api/cart", tags=["cart"])


def load_user_cart(db: Session, user_id: str) -> Cart | None:
    return db.scalar(
        select(Cart)
        .options(
            selectinload(Cart.restaurant),
            selectinload(Cart.items).selectinload(CartItem.dish),
        )
        .where(Cart.user_id == user_id)
    )


def build_cart_out(cart: Cart | None, profile: UserProfile | None) -> CartOut:
    if cart is None or not cart.items:
        return CartOut(
            cart_id=cart.id if cart else None,
            restaurant_id=None,
            restaurant_name=None,
            is_open=None,
            items=[],
            item_count=0,
            subtotal=0,
            eta_minutes=None,
        )

    items_out: list[CartItemOut] = []
    subtotal = 0
    item_count = 0
    max_prep = 0

    for ci in sorted(cart.items, key=lambda x: x.dish_id):
        dish = ci.dish
        line_total = dish.price * ci.quantity
        subtotal += line_total
        item_count += ci.quantity
        max_prep = max(max_prep, dish.prep_minutes)
        items_out.append(
            CartItemOut(
                dish_id=dish.id,
                dish_name=dish.name,
                veg_type=dish.veg_type,  # type: ignore[arg-type]
                jain_friendly=dish.jain_friendly,
                spice_level=dish.spice_level,
                allergens=list(dish.allergens or []),
                unit_price=dish.price,
                prep_minutes=dish.prep_minutes,
                quantity=ci.quantity,
                line_total=line_total,
            )
        )

    rest = cart.restaurant
    eta: int | None = None
    if rest is not None and profile is not None:
        eta = estimate_eta_minutes(max_prep, profile.lat, profile.lng, rest.lat, rest.lng)

    return CartOut(
        cart_id=cart.id,
        restaurant_id=rest.id if rest else cart.restaurant_id,
        restaurant_name=rest.name if rest else None,
        is_open=rest.is_open if rest else None,
        items=items_out,
        item_count=item_count,
        subtotal=subtotal,
        eta_minutes=eta,
    )


@router.get("", response_model=CartOut)
def view_cart(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartOut:
    cart = load_user_cart(db, current_user.id)
    profile = db.get(UserProfile, current_user.id)
    return build_cart_out(cart, profile)


@router.post("/items", response_model=CartOut)
def add_cart_item(
    payload: CartAddRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartOut:
    dish = db.get(Dish, payload.dish_id)
    if dish is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Dish '{payload.dish_id}' not found.",
        )

    rest = db.get(Restaurant, dish.restaurant_id)
    if rest is None or not rest.is_open:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Restaurant '{dish.restaurant_id}' is currently closed and cannot accept orders.",
        )
    if settings.enforce_open_hours and not is_within_open_hours(rest.open_hours):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Restaurant '{rest.name}' is outside open hours ({rest.open_hours} IST).",
        )

    cart = load_user_cart(db, current_user.id)
    if cart is None:
        cart = Cart(user_id=current_user.id, restaurant_id=rest.id)
        db.add(cart)
        db.flush()
    elif cart.items and cart.restaurant_id and cart.restaurant_id != rest.id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"RESTAURANT_CONFLICT: Cart currently has items from '{cart.restaurant_id}'. "
                f"Clear the cart before adding dishes from '{rest.id}'."
            ),
        )
    else:
        cart.restaurant_id = rest.id

    existing_item = next((i for i in cart.items if i.dish_id == dish.id), None)
    if existing_item is not None:
        new_qty = existing_item.quantity + payload.quantity
        if new_qty > 50:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Item quantity cannot exceed 50.",
            )
        existing_item.quantity = new_qty
    else:
        db.add(CartItem(cart_id=cart.id, dish_id=dish.id, quantity=payload.quantity))

    db.commit()
    cart = load_user_cart(db, current_user.id)
    profile = db.get(UserProfile, current_user.id)
    return build_cart_out(cart, profile)


@router.patch("/items/{dish_id}", response_model=CartOut)
def update_cart_item(
    dish_id: str,
    payload: CartUpdateItemRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartOut:
    cart = load_user_cart(db, current_user.id)
    target_id = dish_id.strip().upper()
    if cart is None or not cart.items:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Dish '{target_id}' is not in your cart.",
        )

    item = next((i for i in cart.items if i.dish_id == target_id), None)
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Dish '{target_id}' is not in your cart.",
        )

    if payload.quantity == 0:
        db.delete(item)
        db.flush()
        remaining = [i for i in cart.items if i.dish_id != target_id]
        if not remaining:
            cart.restaurant_id = None
    else:
        item.quantity = payload.quantity

    db.commit()
    cart = load_user_cart(db, current_user.id)
    profile = db.get(UserProfile, current_user.id)
    return build_cart_out(cart, profile)


@router.delete("/items/{dish_id}", response_model=CartOut)
def remove_cart_item(
    dish_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartOut:
    cart = load_user_cart(db, current_user.id)
    target_id = dish_id.strip().upper()
    if cart is None or not cart.items:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Dish '{target_id}' is not in your cart.",
        )

    item = next((i for i in cart.items if i.dish_id == target_id), None)
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Dish '{target_id}' is not in your cart.",
        )

    db.delete(item)
    db.flush()
    remaining = [i for i in cart.items if i.dish_id != target_id]
    if not remaining:
        cart.restaurant_id = None

    db.commit()
    cart = load_user_cart(db, current_user.id)
    profile = db.get(UserProfile, current_user.id)
    return build_cart_out(cart, profile)


@router.delete("", response_model=CartOut)
def clear_cart(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartOut:
    cart = load_user_cart(db, current_user.id)
    if cart is not None:
        for item in list(cart.items):
            db.delete(item)
        cart.restaurant_id = None
        db.commit()
        cart = load_user_cart(db, current_user.id)

    profile = db.get(UserProfile, current_user.id)
    return build_cart_out(cart, profile)
