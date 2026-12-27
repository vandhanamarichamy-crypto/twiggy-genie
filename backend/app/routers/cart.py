"""Authenticated shopping cart endpoints (strictly scoped to current user)."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User
from app.schemas.commerce import (
    AddToCartRequest,
    CartResponse,
    UpdateCartItemRequest,
)
from app.services import commerce
from app.services.auth import get_current_user

router = APIRouter(prefix="/api/cart", tags=["Cart"])


@router.get(
    "",
    response_model=CartResponse,
    summary="View the authenticated user's cart",
)
def view_cart(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartResponse:
    return commerce.view_cart(db, current_user)


@router.post(
    "/items",
    response_model=CartResponse,
    summary="Add a dish to the cart (enforces diet, allergen, and open-restaurant rules)",
)
def add_item(
    payload: AddToCartRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartResponse:
    return commerce.add_to_cart(
        db=db,
        user=current_user,
        dish_id=payload.dish_id,
        quantity=payload.quantity,
        replace_cart=payload.replace_cart,
    )


@router.patch(
    "/items/{dish_id}",
    response_model=CartResponse,
    summary="Update quantity for a dish in the cart (0 removes it)",
)
def update_item(
    dish_id: str,
    payload: UpdateCartItemRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartResponse:
    return commerce.update_cart_item(
        db=db,
        user=current_user,
        dish_id=dish_id,
        quantity=payload.quantity,
    )


@router.delete(
    "/items/{dish_id}",
    response_model=CartResponse,
    summary="Remove a dish from the cart",
)
def remove_item(
    dish_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartResponse:
    return commerce.remove_from_cart(db=db, user=current_user, dish_id=dish_id)


@router.delete(
    "",
    response_model=CartResponse,
    summary="Clear all items from the cart",
)
def clear_cart(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartResponse:
    return commerce.clear_cart(db=db, user=current_user)
