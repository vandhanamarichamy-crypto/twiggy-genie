"""Order, OrderItem, and Confirmation models (`orders`, `order_items`, `confirmations`)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base

if TYPE_CHECKING:
    from app.models.cart import Cart
    from app.models.restaurant import Dish, Restaurant
    from app.models.user import User


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _new_order_id() -> str:
    return f"ORD-{uuid.uuid4().hex[:10].upper()}"


def _new_confirmation_id() -> str:
    return f"CNF-{uuid.uuid4().hex[:16].upper()}"


class Confirmation(Base):
    """
    Expiring, user-bound confirmation token created by `preview_order`.

    `place_order` validates ownership, expiry, unused status, cart hash integrity,
    and extra explicit confirmation for totals exceeding INR 2,000.
    """

    __tablename__ = "confirmations"
    __table_args__ = (
        CheckConstraint(
            "status IN ('PENDING', 'USED', 'EXPIRED', 'CANCELLED')",
            name="ck_confirmations_status",
        ),
        CheckConstraint("total_amount >= 0", name="ck_confirmations_total"),
        Index("ix_confirmations_user_status", "user_id", "status"),
    )

    id: Mapped[str] = mapped_column(
        String(64), primary_key=True, default=_new_confirmation_id
    )
    user_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    cart_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("carts.id", ondelete="SET NULL"),
        nullable=True,
    )
    restaurant_id: Mapped[str | None] = mapped_column(
        String(32),
        ForeignKey("restaurants.id", ondelete="SET NULL"),
        nullable=True,
    )

    # Snapshot + SHA-256 hash to guarantee the cart has not changed since preview.
    cart_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    cart_hash: Mapped[str] = mapped_column(String(64), nullable=False)

    subtotal: Mapped[float] = mapped_column(Float, nullable=False)
    delivery_fee: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    total_amount: Mapped[float] = mapped_column(Float, nullable=False)

    requires_extra_confirmation: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )
    extra_confirmed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False
    )

    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="PENDING", index=True
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    used_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )

    user: Mapped[User] = relationship("User", back_populates="confirmations")
    cart: Mapped[Cart | None] = relationship("Cart")
    restaurant: Mapped[Restaurant | None] = relationship("Restaurant")
    order: Mapped[Order | None] = relationship(
        "Order", back_populates="confirmation", uselist=False
    )

    def __repr__(self) -> str:
        return (
            f"<Confirmation id={self.id!r} user={self.user_id!r} "
            f"status={self.status!r} total={self.total_amount}>"
        )


class Order(Base):
    """Placed food order with full lifecycle tracking."""

    __tablename__ = "orders"
    __table_args__ = (
        CheckConstraint(
            "status IN ('PLACED', 'ACCEPTED', 'PREPARING', 'OUT_FOR_DELIVERY', 'DELIVERED', 'CANCELLED')",
            name="ck_orders_status",
        ),
        CheckConstraint("subtotal >= 0", name="ck_orders_subtotal"),
        CheckConstraint("delivery_fee >= 0", name="ck_orders_delivery_fee"),
        CheckConstraint("total_amount >= 0", name="ck_orders_total"),
        Index("ix_orders_user_placed", "user_id", "placed_at"),
    )

    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_new_order_id)
    user_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    restaurant_id: Mapped[str | None] = mapped_column(
        String(32),
        ForeignKey("restaurants.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # Unique FK prevents reusing the same confirmation ID for duplicate orders.
    confirmation_id: Mapped[str | None] = mapped_column(
        String(64),
        ForeignKey("confirmations.id", ondelete="SET NULL"),
        unique=True,
        nullable=True,
    )

    restaurant_name_snapshot: Mapped[str] = mapped_column(String(160), nullable=False)
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="PLACED", index=True
    )

    subtotal: Mapped[float] = mapped_column(Float, nullable=False)
    delivery_fee: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    total_amount: Mapped[float] = mapped_column(Float, nullable=False)

    delivery_address: Mapped[str] = mapped_column(Text, nullable=False)
    delivery_city: Mapped[str] = mapped_column(String(80), nullable=False)
    eta_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    eta_is_estimate: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    cancellation_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    placed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, index=True
    )
    accepted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    preparing_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    out_for_delivery_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    delivered_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    cancelled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )

    user: Mapped[User] = relationship("User", back_populates="orders")
    restaurant: Mapped[Restaurant | None] = relationship("Restaurant")
    confirmation: Mapped[Confirmation | None] = relationship(
        "Confirmation", back_populates="order"
    )
    items: Mapped[list[OrderItem]] = relationship(
        "OrderItem", back_populates="order", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return (
            f"<Order id={self.id!r} user={self.user_id!r} "
            f"status={self.status!r} total={self.total_amount}>"
        )


class OrderItem(Base):
    """Immutable snapshot of a dish ordered inside an Order."""

    __tablename__ = "order_items"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_order_items_quantity"),
        CheckConstraint("unit_price >= 0", name="ck_order_items_unit_price"),
        CheckConstraint("line_total >= 0", name="ck_order_items_line_total"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("orders.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    dish_id: Mapped[str | None] = mapped_column(
        String(32),
        ForeignKey("dishes.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    dish_name: Mapped[str] = mapped_column(String(200), nullable=False)
    unit_price: Mapped[float] = mapped_column(Float, nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    line_total: Mapped[float] = mapped_column(Float, nullable=False)

    order: Mapped[Order] = relationship("Order", back_populates="items")
    dish: Mapped[Dish | None] = relationship("Dish")

    def __repr__(self) -> str:
        return (
            f"<OrderItem id={self.id} order={self.order_id!r} "
            f"dish={self.dish_name!r} qty={self.quantity}>"
        )
