"""Pydantic schemas for restaurants, menus, recommendations, cart, and orders."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ETABreakdown(BaseModel):
    prep_minutes: int
    travel_minutes: int
    eta_minutes: int
    distance_km: float | None = None
    eta_method: str
    eta_is_estimate: bool
    note: str


class DishSafetyInfo(BaseModel):
    allowed: bool
    reasons: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    allergen_status: str
    checks: dict[str, str] = Field(default_factory=dict)


class RestaurantSummaryResponse(BaseModel):
    id: str
    name: str
    city: str
    cuisine: str
    description: str  # Sanitized safe display description (untrusted instructions stripped)
    prompt_injection_detected: bool = False
    lat: float
    lng: float
    rating: float
    open_hours: str
    is_open: bool
    price_band: int
    eta: ETABreakdown


class RestaurantListResponse(BaseModel):
    total: int
    restaurants: list[RestaurantSummaryResponse]


class DishResponse(BaseModel):
    id: str
    restaurant_id: str
    restaurant_name: str | None = None
    restaurant_is_open: bool | None = None
    city: str | None = None
    cuisine: str | None = None
    name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str] | None = None
    allergen_status: str = "verified"
    price: float
    prep_minutes: int
    rating: float
    eta: ETABreakdown | None = None
    safety: DishSafetyInfo | None = None


class MenuResponse(BaseModel):
    restaurant: RestaurantSummaryResponse
    total_dishes: int
    filtered_out_count: int = 0
    guardrail_notes: list[str] = Field(default_factory=list)
    dishes: list[DishResponse]


class RecommendationResponse(BaseModel):
    dish: DishResponse
    explanation: str
    score: float


class RecommendationListResponse(BaseModel):
    total: int
    profile_applied: dict[str, Any]
    recommendations: list[RecommendationResponse]


# --- Cart Schemas ---


class AddToCartRequest(BaseModel):
    dish_id: str = Field(..., min_length=1, max_length=32)
    quantity: int = Field(default=1, ge=1, le=50)
    replace_cart: bool = Field(
        default=False,
        description="When True, atomically clears items from another restaurant after explicit user confirmation.",
    )


class UpdateCartItemRequest(BaseModel):
    quantity: int = Field(..., ge=0, le=50)


class CartItemResponse(BaseModel):
    dish_id: str
    dish_name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str] | None = None
    quantity: int
    unit_price: float
    line_total: float
    prep_minutes: int
    safety: DishSafetyInfo | None = None


class CartResponse(BaseModel):
    cart_id: int
    user_id: str
    restaurant_id: str | None = None
    restaurant_name: str | None = None
    restaurant_is_open: bool | None = None
    item_count: int
    items: list[CartItemResponse]
    subtotal: float
    delivery_fee: float
    total_amount: float
    requires_high_value_confirmation: bool
    eta: ETABreakdown | None = None
    warnings: list[str] = Field(default_factory=list)


# --- Confirmation & Order Schemas ---


class PreviewOrderRequest(BaseModel):
    delivery_address: str | None = Field(default=None, max_length=400)
    delivery_city: str | None = Field(default=None, max_length=80)
    max_total_budget: float | None = Field(default=None, ge=0)


class OrderPreviewResponse(BaseModel):
    confirmation_id: str
    status: str
    expires_at: datetime
    restaurant_id: str
    restaurant_name: str
    delivery_address: str
    delivery_city: str
    items: list[CartItemResponse]
    subtotal: float
    delivery_fee: float
    total_amount: float
    max_total_budget: float | None = None
    requires_extra_confirmation: bool
    extra_confirmation_message: str | None = None
    cart_hash: str
    eta: ETABreakdown
    warnings: list[str] = Field(default_factory=list)


class PlaceOrderRequest(BaseModel):
    confirmation_id: str = Field(..., min_length=1, max_length=64)
    extra_confirmation: bool = Field(
        default=False,
        description="Must be True for orders totaling INR 2,000 or more.",
    )


class OrderItemResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    dish_id: str | None
    dish_name: str
    unit_price: float
    quantity: int
    line_total: float


class OrderResponse(BaseModel):
    id: str
    user_id: str
    restaurant_id: str | None
    restaurant_name: str
    confirmation_id: str | None
    status: str
    subtotal: float
    delivery_fee: float
    total_amount: float
    delivery_address: str
    delivery_city: str
    eta_minutes: int | None
    eta_is_estimate: bool
    cancellation_reason: str | None = None
    items: list[OrderItemResponse]
    placed_at: datetime
    accepted_at: datetime | None = None
    preparing_at: datetime | None = None
    out_for_delivery_at: datetime | None = None
    delivered_at: datetime | None = None
    cancelled_at: datetime | None = None
    updated_at: datetime


class OrderListResponse(BaseModel):
    total: int
    orders: list[OrderResponse]


class OrderStatusUpdateRequest(BaseModel):
    status: str = Field(..., min_length=1, max_length=24)


class CancelOrderRequest(BaseModel):
    reason: str | None = Field(default=None, max_length=300)
