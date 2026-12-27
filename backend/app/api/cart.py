"""Authenticated cart REST endpoints delegating to Phase 4 core tools."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from backend.app.api.deps import get_current_user
from backend.app.api.schemas import CartAddRequest, CartOut, CartUpdateItemRequest, MultiCartOut
from backend.app.database.db import get_db
from backend.app.database.models import User
from backend.app.tools import commerce as tools

router = APIRouter(prefix="/api/cart", tags=["cart"])


@router.get("", response_model=CartOut)
def view_cart(
    restaurant_id: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartOut:
    return tools.view_cart(db, current_user.id, restaurant_id=restaurant_id)


@router.get("/all", response_model=MultiCartOut)
def view_all_carts(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MultiCartOut:
    return tools.view_carts(db, current_user.id)


@router.post("/items", response_model=CartOut)
def add_cart_item(
    payload: CartAddRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartOut:
    return tools.add_to_cart(
        db,
        current_user.id,
        dish_id=payload.dish_id,
        quantity=payload.quantity,
        mode=payload.mode,
        replace_dish_id=payload.replace_dish_id,
        allow_multi_restaurant=payload.allow_multi_restaurant,
    )


@router.patch("/items/{dish_id}", response_model=CartOut)
def update_cart_item(
    dish_id: str,
    payload: CartUpdateItemRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartOut:
    return tools.add_to_cart(
        db,
        current_user.id,
        dish_id=dish_id,
        quantity=payload.quantity,
        mode="set",
    )


@router.delete("/items/{dish_id}", response_model=CartOut)
def remove_cart_item(
    dish_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartOut:
    return tools.add_to_cart(
        db,
        current_user.id,
        dish_id=dish_id,
        mode="remove",
    )


@router.delete("/{restaurant_id}", response_model=CartOut)
def clear_restaurant_cart(
    restaurant_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartOut:
    return tools.clear_cart(db, current_user.id, restaurant_id=restaurant_id)


@router.delete("", response_model=CartOut)
def clear_cart(
    restaurant_id: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartOut:
    return tools.clear_cart(db, current_user.id, restaurant_id=restaurant_id)
