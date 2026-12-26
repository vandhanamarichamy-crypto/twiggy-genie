"""
Pydantic schemas and strict validation rules for authentication,
email OTP verification, password reset, user profiles, onboarding,
and competition evaluation tokens.
"""

from __future__ import annotations

import math
import re
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

# Canonical diet values stored in DB (matches existing `ck_users_diet` constraint).
# Vegan is stored cleanly as `diet="veg"` + `food_preferences["vegan"] = True`
# so existing PostgreSQL/SQLite CHECK constraints require zero destructive migration.
CANONICAL_DIETS = frozenset({"veg", "nonveg", "jain", "egg"})

DIET_ALIASES: dict[str, str] = {
    "veg": "veg",
    "vegetarian": "veg",
    "vegan": "veg",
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
_OTP_RE = re.compile(r"^\d{6}$")


def normalize_diet(value: str) -> str:
    """Normalize and validate dietary preference."""
    key = value.strip().lower()
    canonical = DIET_ALIASES.get(key)
    if canonical is None:
        allowed = ", ".join(sorted(CANONICAL_DIETS | {"vegan"}))
        raise ValueError(
            f"Unsupported diet {value!r}. Allowed values: {allowed} "
            "(aliases like 'vegetarian', 'eggetarian', 'non-vegetarian' are accepted)."
        )
    return canonical


def is_vegan_diet_input(value: str | None) -> bool:
    return bool(value and value.strip().lower() == "vegan")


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
    """Minimal registration payload — onboarding collects diet/city/allergens later."""

    email: EmailStr
    password: str = Field(..., min_length=8, max_length=128)
    confirm_password: str | None = Field(default=None, min_length=8, max_length=128)

    # Optional backward-compatible fields (NOT required during simplified signup)
    name: str | None = Field(default=None, max_length=120)
    city: str | None = Field(default=None, max_length=80)
    delivery_address: str | None = Field(default=None, max_length=400)
    lat: float | None = None
    lng: float | None = None
    diet: str | None = None
    allergens: list[str] = Field(default_factory=list)
    default_budget: float | None = Field(default=None)
    food_preferences: dict[str, Any] = Field(default_factory=dict)

    @field_validator("email")
    @classmethod
    def _clean_email(cls, v: EmailStr) -> str:
        return str(v).strip().lower()

    @field_validator("name")
    @classmethod
    def _clean_name(cls, v: str | None) -> str | None:
        if v is None or not v.strip():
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
        if self.confirm_password is not None and self.password != self.confirm_password:
            raise ValueError("Passwords do not match.")
        validate_coordinates(self.lat, self.lng)


class SignupResponse(BaseModel):
    """Response after initiating email OTP verification (no JWT issued yet)."""

    message: str
    email: str
    requires_verification: bool = True
    expires_in_seconds: int
    resend_cooldown_seconds: int


class VerifyEmailRequest(BaseModel):
    """Payload to verify a 6-digit email OTP and activate the account."""

    email: EmailStr
    otp: str = Field(..., min_length=6, max_length=6)

    @field_validator("email")
    @classmethod
    def _clean_email(cls, v: EmailStr) -> str:
        return str(v).strip().lower()

    @field_validator("otp")
    @classmethod
    def _clean_otp(cls, v: str) -> str:
        cleaned = v.strip()
        if not _OTP_RE.match(cleaned):
            raise ValueError("Verification code must be a 6-digit number.")
        return cleaned


class ResendOTPRequest(BaseModel):
    """Payload to request a fresh 6-digit verification code."""

    email: EmailStr

    @field_validator("email")
    @classmethod
    def _clean_email(cls, v: EmailStr) -> str:
        return str(v).strip().lower()


class ForgotPasswordRequest(BaseModel):
    """Payload to request a password reset OTP."""

    email: EmailStr

    @field_validator("email")
    @classmethod
    def _clean_email(cls, v: EmailStr) -> str:
        return str(v).strip().lower()


class ResetPasswordRequest(BaseModel):
    """Payload to verify a reset OTP and set a new password."""

    email: EmailStr
    otp: str = Field(..., min_length=6, max_length=6)
    new_password: str = Field(..., min_length=8, max_length=128)
    confirm_password: str | None = Field(default=None, min_length=8, max_length=128)

    @field_validator("email")
    @classmethod
    def _clean_email(cls, v: EmailStr) -> str:
        return str(v).strip().lower()

    @field_validator("otp")
    @classmethod
    def _clean_otp(cls, v: str) -> str:
        cleaned = v.strip()
        if not _OTP_RE.match(cleaned):
            raise ValueError("Verification code must be a 6-digit number.")
        return cleaned

    def model_post_init(self, __context: Any) -> None:
        if self.confirm_password is not None and self.new_password != self.confirm_password:
            raise ValueError("Passwords do not match.")


class RefreshTokenRequest(BaseModel):
    """Payload to exchange a valid refresh token for a fresh access token."""

    refresh_token: str = Field(..., min_length=10)


class LogoutRequest(BaseModel):
    """Optional payload so logout can revoke the refresh token as well."""

    refresh_token: str | None = None


class LoginRequest(BaseModel):
    """Payload to authenticate an existing verified user."""

    email: EmailStr
    password: str = Field(..., min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def _clean_email(cls, v: EmailStr) -> str:
        return str(v).strip().lower()


class MessageResponse(BaseModel):
    """Simple non-sensitive confirmation response."""

    message: str


class EmailProviderStatusResponse(BaseModel):
    """Non-secret email provider availability status."""

    configured: bool
    provider: str | None = None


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
    is_vegan: bool = False
    allergens: list[str] = Field(default_factory=list)
    default_budget: float | None = None
    food_preferences: dict[str, Any] = Field(default_factory=dict)
    is_eval_user: bool
    email_verified: bool = True
    onboarding_completed: bool = True
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_user(cls, user: Any) -> "UserProfileResponse":
        prefs = dict(user.food_preferences or {})
        return cls(
            id=user.id,
            name=user.name,
            email=user.email,
            delivery_address=user.delivery_address,
            city=user.city,
            lat=user.lat,
            lng=user.lng,
            diet=user.diet,
            is_vegan=bool(prefs.get("vegan") is True and user.diet == "veg"),
            allergens=list(user.allergens or []),
            default_budget=user.default_budget,
            food_preferences=prefs,
            is_eval_user=bool(user.is_eval_user),
            email_verified=bool(getattr(user, "email_verified", True)),
            onboarding_completed=bool(getattr(user, "onboarding_completed", True)),
            created_at=user.created_at,
            updated_at=user.updated_at,
        )


class UserProfileUpdateRequest(BaseModel):
    """
    Allowed profile & onboarding fields a user can update.
    Security: `id`, `email`, `password_hash`, `email_verified`, and `is_eval_user`
    cannot be modified here.
    """

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=2, max_length=120)
    delivery_address: str | None = Field(default=None, max_length=400)
    city: str | None = Field(default=None, min_length=2, max_length=80)
    lat: float | None = None
    lng: float | None = None
    diet: str | None = None
    is_vegan: bool | None = None
    allergens: list[str] | None = None
    default_budget: float | None = None
    food_preferences: dict[str, Any] | None = None
    onboarding_completed: bool | None = None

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

    @field_validator("food_preferences")
    @classmethod
    def _val_food_preferences(cls, v: dict[str, Any] | None) -> dict[str, Any] | None:
        if v is None or "delivery_address_details" not in v:
            return v
        details = v["delivery_address_details"]
        if details is None:
            return v
        if not isinstance(details, dict):
            raise ValueError("delivery_address_details must be an object.")
        door_no = str(details.get("door_no") or "").strip()
        line1 = str(details.get("address_line_1") or "").strip()
        line2 = str(details.get("address_line_2") or "").strip()
        landmark = str(details.get("landmark") or "").strip()
        city_val = str(details.get("city") or "").strip()
        state_val = str(details.get("state") or "").strip()
        pin = str(details.get("pin_code") or "").strip()
        if not door_no:
            raise ValueError("Door / Flat Number is required for delivery address.")
        if not line1:
            raise ValueError("Address Line 1 is required for delivery address.")
        if not state_val:
            raise ValueError("State is required for delivery address.")
        if not re.match(r"^[1-9]\d{5}$", pin):
            raise ValueError("PIN code must be a valid 6-digit Indian PIN code.")
        cleaned = dict(v)
        cleaned["delivery_address_details"] = {
            "door_no": door_no[:80],
            "address_line_1": line1[:160],
            "address_line_2": line2[:160] or None,
            "landmark": landmark[:120] or None,
            "city": city_val[:80] if city_val else None,
            "state": state_val[:80],
            "pin_code": pin,
        }
        return cleaned


class TokenResponse(BaseModel):
    """Bearer JWT response returned on verified login / OTP verification / refresh."""

    token: str
    refresh_token: str | None = None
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
