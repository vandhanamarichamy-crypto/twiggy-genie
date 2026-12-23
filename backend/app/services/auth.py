"""
Authentication, password hashing (Argon2), JWT issuance/verification,
token revocation (logout), and user profile service helpers.

The `get_user_from_bearer_token()` helper is designed to be reused directly
by the remote MCP server (`/mcp`) in Phase 5 so REST and MCP share one
single source of truth for authentication and user isolation.
"""

from __future__ import annotations

import secrets
import threading
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import ExpiredSignatureError, InvalidTokenError
from pwdlib import PasswordHash
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import Cart, User
from app.schemas.auth import (
    EvalTokenRequest,
    SignupRequest,
    UserProfileUpdateRequest,
    validate_coordinates,
)

# Argon2 password hasher via pwdlib (OWASP-recommended modern algorithm).
_password_hasher = PasswordHash.recommended()

# Pre-computed dummy hash for constant-time rejection of unknown emails.
_DUMMY_HASH = _password_hasher.hash("dummy-timing-equalizer-password")

# Bearer scheme with auto_error=False so we control the exact 401 response.
bearer_scheme = HTTPBearer(auto_error=False)

# Thread-safe in-memory revoked JWT ID store (jti -> exp unix timestamp).
# NOTE: For multi-worker production deployments, replace with Redis or a DB table.
_revoked_jtis_lock = threading.Lock()
_revoked_jtis: dict[str, int] = {}


def _get_jwt_secret() -> str:
    """Return the configured JWT signing secret or fail closed."""
    secret = (settings.jwt_secret_key or "").strip()
    if not secret or "replace-with" in secret:
        raise RuntimeError(
            "JWT_SECRET_KEY is not configured. Set a strong random secret in `.env`."
        )
    return secret


def hash_password(plain_password: str) -> str:
    """Hash a plaintext password using Argon2."""
    return _password_hasher.hash(plain_password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify a plaintext password against a stored Argon2 hash."""
    return _password_hasher.verify(plain_password, password_hash)


def _prune_revoked_jtis(now_ts: int) -> None:
    """Drop expired JTIs so the in-memory revocation map stays bounded."""
    expired = [jti for jti, exp in _revoked_jtis.items() if exp <= now_ts]
    for jti in expired:
        _revoked_jtis.pop(jti, None)


def revoke_token_payload(payload: dict[str, Any]) -> None:
    """Mark a decoded JWT's `jti` as revoked until its natural expiry."""
    jti = payload.get("jti")
    exp = payload.get("exp")
    if not jti or exp is None:
        return
    now_ts = int(datetime.now(timezone.utc).timestamp())
    with _revoked_jtis_lock:
        _prune_revoked_jtis(now_ts)
        _revoked_jtis[str(jti)] = int(exp)


def is_jti_revoked(jti: str | None) -> bool:
    """Check whether a JWT ID has been revoked via logout."""
    if not jti:
        return False
    now_ts = int(datetime.now(timezone.utc).timestamp())
    with _revoked_jtis_lock:
        _prune_revoked_jtis(now_ts)
        return str(jti) in _revoked_jtis


def clear_revoked_tokens() -> None:
    """Clear the in-memory revocation store (used by test teardown)."""
    with _revoked_jtis_lock:
        _revoked_jtis.clear()


def create_access_token(
    user: User,
    expires_minutes: int | None = None,
) -> tuple[str, int]:
    """
    Create a signed JWT Bearer token bound to `user.id`.

    Returns:
        `(token_string, expires_in_seconds)`
    """
    secret = _get_jwt_secret()
    ttl_minutes = (
        expires_minutes
        if expires_minutes is not None
        else (
            settings.eval_token_expire_minutes
            if user.is_eval_user
            else settings.jwt_expire_minutes
        )
    )
    now = datetime.now(timezone.utc)
    expires_delta = timedelta(minutes=ttl_minutes)
    exp = now + expires_delta

    payload: dict[str, Any] = {
        "sub": user.id,
        "jti": uuid.uuid4().hex,
        "type": "access",
        "is_eval": bool(user.is_eval_user),
        "diet": user.diet,
        "city": user.city,
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    token = jwt.encode(payload, secret, algorithm=settings.jwt_algorithm)
    return token, int(expires_delta.total_seconds())


def decode_access_token(token: str) -> dict[str, Any]:
    """
    Strictly decode and validate a Bearer JWT.

    Raises `HTTPException(401)` on missing claims, tampering, wrong algorithm,
    expiry, or prior logout revocation.
    """
    secret = _get_jwt_secret()
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or expired authentication token.",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(
            token,
            secret,
            algorithms=[settings.jwt_algorithm],
            options={"require": ["sub", "exp", "iat", "jti"]},
        )
    except ExpiredSignatureError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token has expired.",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc
    except InvalidTokenError as exc:
        raise unauthorized from exc

    if payload.get("type") != "access":
        raise unauthorized

    if is_jti_revoked(payload.get("jti")):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token has been revoked (logged out).",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return payload


def get_user_from_bearer_token(token: str, db: Session) -> User:
    """
    Validate a raw Bearer token and return the active owning `User`.

    Reusable by both FastAPI REST endpoints and the Phase 5 MCP server (`/mcp`).
    """
    payload = decode_access_token(token)
    user_id = str(payload["sub"])
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authenticated user account not found or inactive.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    """FastAPI dependency returning the authenticated user for the current request."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Bearer authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return get_user_from_bearer_token(credentials.credentials, db)


def get_user_by_email(db: Session, email: str) -> User | None:
    """Case-insensitive user lookup by email."""
    return db.scalar(select(User).where(User.email == email.strip().lower()))


def create_user(db: Session, data: SignupRequest) -> User:
    """Create a new regular user account with an empty isolated cart."""
    existing = get_user_by_email(db, data.email)
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )

    user = User(
        name=data.name,
        email=data.email,
        password_hash=hash_password(data.password),
        city=data.city,
        delivery_address=data.delivery_address,
        lat=data.lat,
        lng=data.lng,
        diet=data.diet,
        allergens=list(data.allergens),
        default_budget=data.default_budget,
        food_preferences=dict(data.food_preferences),
        is_eval_user=False,
        is_active=True,
    )
    db.add(user)
    db.flush()

    # Initialize the user's independent shopping cart.
    db.add(Cart(user_id=user.id))
    db.commit()
    db.refresh(user)
    return user


def authenticate_user(db: Session, email: str, password: str) -> User:
    """Verify email/password credentials without leaking which field failed."""
    user = get_user_by_email(db, email)
    if user is None:
        # Equalize timing for unknown email lookups.
        verify_password(password, _DUMMY_HASH)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.is_active or not verify_password(password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return user


def create_eval_user(db: Session, data: EvalTokenRequest) -> User:
    """
    Create a fresh, isolated evaluation user for `POST /api/eval/token`.

    Each evaluation call gets its own unique user row, unique email, random
    unguessable password hash, and dedicated empty cart so eval runs never bleed
    state into each other.
    """
    unique_suffix = uuid.uuid4().hex[:12]
    eval_email = f"eval-{unique_suffix}@twiggy-genie.local"
    display_name = data.name.strip() if data.name else f"Eval User ({unique_suffix[:6]})"
    default_address = (
        data.delivery_address.strip()
        if data.delivery_address and data.delivery_address.strip()
        else f"{data.city} (city-level estimate)"
    )

    user = User(
        name=display_name,
        email=eval_email,
        password_hash=hash_password(secrets.token_urlsafe(32)),
        city=data.city,
        delivery_address=default_address,
        lat=data.lat,
        lng=data.lng,
        diet=data.diet,
        allergens=list(data.allergens),
        default_budget=data.budget,
        food_preferences=dict(data.food_preferences),
        is_eval_user=True,
        is_active=True,
    )
    db.add(user)
    db.flush()

    db.add(Cart(user_id=user.id))
    db.commit()
    db.refresh(user)
    return user


def update_user_profile(
    db: Session,
    user: User,
    updates: UserProfileUpdateRequest,
) -> User:
    """Apply validated updates exclusively to the authenticated user's profile."""
    fields_set = updates.model_fields_set
    if not fields_set:
        return user

    new_lat = updates.lat if "lat" in fields_set else user.lat
    new_lng = updates.lng if "lng" in fields_set else user.lng
    if "lat" in fields_set or "lng" in fields_set:
        try:
            validate_coordinates(new_lat, new_lng)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=str(exc),
            ) from exc

    allowed_fields = (
        "name",
        "delivery_address",
        "city",
        "lat",
        "lng",
        "diet",
        "allergens",
        "default_budget",
        "food_preferences",
    )
    for field_name in allowed_fields:
        if field_name in fields_set:
            value = getattr(updates, field_name)
            # Non-nullable DB columns ignore accidental nulls safely.
            if field_name in {"name", "city", "diet", "allergens", "food_preferences"} and value is None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=f"Field '{field_name}' cannot be null.",
                )
            setattr(user, field_name, value)

    db.commit()
    db.refresh(user)
    return user
