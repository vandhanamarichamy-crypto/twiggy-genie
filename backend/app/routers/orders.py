"""Authenticated order preview, placement, tracking, and cancellation endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User
from app.schemas.commerce import (
    CancelOrderRequest,
    OrderListResponse,
    OrderPreviewResponse,
    OrderResponse,
    OrderStatusUpdateRequest,
    PlaceOrderRequest,
    PreviewOrderRequest,
)
from app.services import commerce
from app.services.auth import get_current_user

router = APIRouter(prefix="/api/orders", tags=["Orders"])


@router.post(
    "/preview",
    response_model=OrderPreviewResponse,
    summary="Revalidate cart and generate an expiring confirmation ID",
)
def preview_order(
    payload: PreviewOrderRequest | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderPreviewResponse:
    data = payload or PreviewOrderRequest()
    return commerce.preview_order(
        db=db,
        user=current_user,
        delivery_address=data.delivery_address,
        delivery_city=data.delivery_city,
        max_total_budget=data.max_total_budget,
    )


@router.post(
    "",
    response_model=OrderResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Place an order using a valid confirmation ID",
)
def place_order(
    payload: PlaceOrderRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderResponse:
    return commerce.place_order(
        db=db,
        user=current_user,
        confirmation_id=payload.confirmation_id,
        extra_confirmation=payload.extra_confirmation,
    )


@router.get(
    "",
    response_model=OrderListResponse,
    summary="List the authenticated user's order history",
)
def list_orders(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderListResponse:
    return commerce.list_orders(db=db, user=current_user)


@router.get(
    "/recent",
    response_model=OrderListResponse,
    summary="List recent owned orders, optionally filtered by restaurant name",
)
def get_recent_orders(
    restaurant: str | None = Query(default=None, max_length=120),
    limit: int = Query(default=5, ge=1, le=20),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderListResponse:
    return commerce.find_recent_orders(
        db=db,
        user=current_user,
        restaurant_query=restaurant,
        limit=limit,
    )


@router.get(
    "/{order_id}",
    response_model=OrderResponse,
    summary="Track an owned order by ID",
)
def track_order(
    order_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderResponse:
    return commerce.track_order(db=db, user=current_user, order_id=order_id)


@router.post(
    "/{order_id}/advance",
    response_model=OrderResponse,
    summary="Advance an order by one valid lifecycle step (status simulator)",
)
def advance_order(
    order_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderResponse:
    return commerce.advance_order_status(db=db, user=current_user, order_id=order_id)


@router.patch(
    "/{order_id}/status",
    response_model=OrderResponse,
    summary="Transition an order to the next valid lifecycle status",
)
def update_order_status(
    order_id: str,
    payload: OrderStatusUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderResponse:
    return commerce.transition_order_status(
        db=db,
        user=current_user,
        order_id=order_id,
        target_status=payload.status,
    )


@router.post(
    "/{order_id}/cancel",
    response_model=OrderResponse,
    summary="Cancel an owned order before it is out for delivery",
)
def cancel_order(
    order_id: str,
    payload: CancelOrderRequest | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderResponse:
    reason = payload.reason if payload else None
    return commerce.cancel_order(
        db=db, user=current_user, order_id=order_id, reason=reason
    )
