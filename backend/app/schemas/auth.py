"""
Pydantic schemas and strict validation rules for authentication,
user profiles, and competition evaluation tokens.
"""

from __future__ import annotations

import math
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

# Canonical diet values stored in DB (matches `ck_users_diet` constraint).
CANONICAL_DIETS = frozenset({"veg", "nonveg", "jain", "egg"})

DIET_ALIASES: dict[str, str] = {
    "veg": "veg",
    "vegetarian": "veg",
    "v": "veg",
    "nonveg": "nonveg",
    "non-veg": "nonveg",
    "non_veg": "nonveg",
    "non veg": "nonveg",
    "non-vegetarian": "nonveg",
    "non vegetarian": "nonveg",
    "jain": "jain",
    "egg": "egg",
    "eggetarian": "egg",
    "ovo-vegetarian": "egg",
    "ovo vegetarian": "egg",
}

# Exact 7 allergens present in the competition dataset.
CANONICAL_ALLERGENS = frozenset(
    {"dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut"}
)

ALLERGEN_ALIASES: dict[str, str] = {
    "dairy": "dairy",
    "milk": "dairy",
    "lactose": "dairy",
    "egg": "egg",
    "eggs": "egg",
    "gluten": "gluten",
    "wheat": "gluten",
    "peanut": "peanut",
    "peanuts": "peanut",
    "groundnut": "peanut",
    "shellfish": "shellfish",
    "shell fish": "shellfish",
    "prawn": "shellfish",
    "prawns": "shellfish",
    "shrimp": "shellfish",
    "soy": "soy",
    "soya": "soy",
    "tree_nut": "tree_nut",
    "tree nut": "tree_nut",
    "tree nuts": "tree_nut",
    "tree-nut": "tree_nut",
    "tree-nuts": "tree_nut",
    "treenut": "tree_nut",
    "treenuts": "tree_nut",
}

# Exact 6 cities present in the competition dataset.
CITY_CANONICAL_MAP: dict[str, str] = {
    "bengaluru": "Bengaluru",
    "bangalore": "Bengaluru",
    "mumbai": "Mumbai",
    "bombay": "Mumbai",
    "delhi": "Delhi",
    "new delhi": "Delhi",
    "hyderabad": "Hyderabad",
    "pune": "Pune",
    "chennai": "Chennai",
    "madras": "Chennai",
}

MAX_BUDGET_INR = 100_000.0


def normalize_diet(value: str) -> str:
    """Normalize and validate dietary preference."""
    key = value.strip().lower()
    canonical = DIET_ALIASES.get(key)
    if canonical is None:
        allowed = ", ".join(sorted(CANONICAL_DIETS))
        raise ValueError(
            f"Unsupported diet {value!r}. Allowed values: {allowed} "
            "(aliases like 'vegetarian', 'eggetarian', 'non-vegetarian' are accepted)."
        )
    return canonical


def normalize_allergens(values: list[str]) -> list[str]:
    """Normalize and validate a list of allergen identifiers."""
    normalized: list[str] = []
    seen: set[str] = set()
    for raw in values:
        key = str(raw).strip().lower()
        if not key:
            continue
        canonical = ALLERGEN_ALIASES.get(key)
        if canonical is None:
            allowed = ", ".join(sorted(CANONICAL_ALLERGENS))
            raise ValueError(
                f"Unsupported allergen {raw!r}. Allowed values: {allowed}."
            )
        if canonical not in seen:
            seen.add(canonical)
            normalized.append(canonical)
    return sorted(normalized)


def normalize_city(value: str) -> str:
    """Normalize and validate delivery city against the 6 supported cities."""
    key = value.strip().lower()
    canonical = CITY_CANONICAL_MAP.get(key)
    if canonical is None:
        supported = ", ".join(sorted(set(CITY_CANONICAL_MAP.values())))
        raise ValueError(
            f"Unsupported city {value!r}. Supported cities: {supported}."
        )
    return canonical


def validate_budget(value: float | None) -> float | None:
    """Ensure budget is finite, non-negative, and within a sane upper limit."""
    if value is None:
        return None
    if not math.isfinite(value):
        raise ValueError("Budget must be a finite number.")
    if value < 0:
        raise ValueError("Budget cannot be negative.")
    if value > MAX_BUDGET_INR:
        raise ValueError(f"Budget cannot exceed INR {int(MAX_BUDGET_INR)}.")
    return round(float(value), 2)


def validate_coordinates(
    lat: float | None, lng: float | None
) -> tuple[float | None, float | None]:
    """Validate latitude/longitude pairs when provided."""
    if (lat is None) != (lng is None):
        raise ValueError("Both 'lat' and 'lng' must be provided together.")
    if lat is not None and not (-90.0 <= lat <= 90.0):
        raise ValueError("Latitude must be between -90 and 90.")
    if lng is not None and not (-180.0 <= lng <= 180.0):
        raise ValueError("Longitude must be between -180 and 180.")
    return lat, lng


class SignupRequest(BaseModel):
    """Payload to register a new Twiggy Genie account."""

    name: str = Field(..., min_length=2, max_length=120)
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=128)
    city: str = Field(default="Bengaluru", min_length=2, max_length=80)
    delivery_address: str | None = Field(default=None, max_length=400)
    lat: float | None = None
    lng: float | None = None
    diet: str = Field(default="veg")
    allergens: list[str] = Field(default_factory=list)
    default_budget: float | None = Field(default=None)
    food_preferences: dict[str, Any] = Field(default_factory=dict)

    @field_validator("name")
    @classmethod
    def _clean_name(cls, v: str) -> str:
        cleaned = v.strip()
        if len(cleaned) < 2:
            raise ValueError("Name must contain at least 2 characters.")
        return cleaned

    @field_validator("email")
    @classmethod
    def _clean_email(cls, v: EmailStr) -> str:
        return str(v).strip().lower()

    @field_validator("city")
    @classmethod
    def _val_city(cls, v: str) -> str:
        return normalize_city(v)

    @field_validator("diet")
    @classmethod
    def _val_diet(cls, v: str) -> str:
        return normalize_diet(v)

    @field_validator("allergens")
    @classmethod
    def _val_allergens(cls, v: list[str]) -> list[str]:
        return normalize_allergens(v)

    @field_validator("default_budget")
    @classmethod
    def _val_budget(cls, v: float | None) -> float | None:
        return validate_budget(v)

    @field_validator("delivery_address")
    @classmethod
    def _clean_address(cls, v: str | None) -> str | None:
        return v.strip() if v and v.strip() else None

    def model_post_init(self, __context: Any) -> None:
        validate_coordinates(self.lat, self.lng)


class LoginRequest(BaseModel):
    """Payload to authenticate an existing user."""

    email: EmailStr
    password: str = Field(..., min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def _clean_email(cls, v: EmailStr) -> str:
        return str(v).strip().lower()


class UserProfileResponse(BaseModel):
    """Public-safe representation of the authenticated user's profile."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    email: str
    delivery_address: str | None = None
    city: str
    lat: float | None = None
    lng: float | None = None
    diet: str
    allergens: list[str] = Field(default_factory=list)
    default_budget: float | None = None
    food_preferences: dict[str, Any] = Field(default_factory=dict)
    is_eval_user: bool
    created_at: datetime
    updated_at: datetime


class UserProfileUpdateRequest(BaseModel):
    """
    Allowed profile fields a user can update.
    Security: `id`, `email`, `password_hash`, and `is_eval_user` cannot be modified here.
    """

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=2, max_length=120)
    delivery_address: str | None = Field(default=None, max_length=400)
    city: str | None = Field(default=None, min_length=2, max_length=80)
    lat: float | None = None
    lng: float | None = None
    diet: str | None = None
    allergens: list[str] | None = None
    default_budget: float | None = None
    food_preferences: dict[str, Any] | None = None

    @field_validator("name")
    @classmethod
    def _clean_name(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip()
        if len(cleaned) < 2:
            raise ValueError("Name must contain at least 2 characters.")
        return cleaned

    @field_validator("city")
    @classmethod
    def _val_city(cls, v: str | None) -> str | None:
        return None if v is None else normalize_city(v)

    @field_validator("diet")
    @classmethod
    def _val_diet(cls, v: str | None) -> str | None:
        return None if v is None else normalize_diet(v)

    @field_validator("allergens")
    @classmethod
    def _val_allergens(cls, v: list[str] | None) -> list[str] | None:
        return None if v is None else normalize_allergens(v)

    @field_validator("default_budget")
    @classmethod
    def _val_budget(cls, v: float | None) -> float | None:
        return validate_budget(v)

    @field_validator("delivery_address")
    @classmethod
    def _clean_address(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return v.strip() if v.strip() else None


class TokenResponse(BaseModel):
    """Bearer JWT response returned on signup and login."""

    token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserProfileResponse


class LogoutResponse(BaseModel):
    """Response confirming token revocation."""

    message: str


class EvalTokenRequest(BaseModel):
    """
    Competition evaluation profile payload for `POST /api/eval/token`.

    Example:
        {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}
    """

    diet: str = Field(default="veg")
    allergens: list[str] = Field(default_factory=list)
    city: str = Field(default="Bengaluru")
    budget: float | None = Field(default=None)
    name: str | None = Field(default=None, min_length=2, max_length=120)
    delivery_address: str | None = Field(default=None, max_length=400)
    lat: float | None = None
    lng: float | None = None
    food_preferences: dict[str, Any] = Field(default_factory=dict)

    @field_validator("diet")
    @classmethod
    def _val_diet(cls, v: str) -> str:
        return normalize_diet(v)

    @field_validator("allergens")
    @classmethod
    def _val_allergens(cls, v: list[str]) -> list[str]:
        return normalize_allergens(v)

    @field_validator("city")
    @classmethod
    def _val_city(cls, v: str) -> str:
        return normalize_city(v)

    @field_validator("budget")
    @classmethod
    def _val_budget(cls, v: float | None) -> float | None:
        return validate_budget(v)

    def model_post_init(self, __context: Any) -> None:
        validate_coordinates(self.lat, self.lng)


class EvalTokenResponse(BaseModel):
    """Response from `POST /api/eval/token` (top-level `token` required by spec)."""

    token: str
    token_type: str = "bearer"
    expires_in: int
    user_id: str
    profile: UserProfileResponse
