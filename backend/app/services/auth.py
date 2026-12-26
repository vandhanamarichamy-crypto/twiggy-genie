"""
Authentication, password hashing (Argon2id), JWT access + refresh token
issuance/verification, token revocation (logout), rate limiting, public demo
account seeding, and user profile/onboarding service helpers.

The `get_user_from_bearer_token()` helper is reused directly by the remote
MCP server (`/mcp`) and Live Voice WebSocket (`/api/voice/ws`).
"""

from __future__ import annotations

import logging
import secrets
import threading
import time
import uuid
from collections import deque
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import ExpiredSignatureError, InvalidTokenError
from pwdlib import PasswordHash
from pwdlib.hashers.argon2 import Argon2Hasher
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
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

logger = logging.getLogger("twiggy_genie.auth")

# Dedicated public demo user for competition judges (normal user role, no admin privileges).
# Clearly labeled as public credentials on /project-walkthrough and /login.
DEMO_USER_ID = "USR-DEMO-JUDGE01"
DEMO_USER_EMAIL = "demo@twiggygenie.app"
DEMO_USER_PASSWORD = "TwiggyDemo@2026"

# OWASP-recommended interactive Argon2id baseline (19 MiB, t=2, p=1):
# - Avoids thread/memory contention on single-vCPU hosting (e.g., Render Free Tier).
# - Fully backwards-compatible: continues verifying previously stored m=65536 hashes.
_password_hasher = PasswordHash(
    (Argon2Hasher(memory_cost=19456, time_cost=2, parallelism=1),)
)

# Pre-computed dummy hash for constant-time rejection of unknown emails.
_DUMMY_HASH = _password_hasher.hash("dummy-timing-equalizer-password")

# Bearer scheme with auto_error=False so we control the exact 401 response.
bearer_scheme = HTTPBearer(auto_error=False)

# Thread-safe in-memory revoked JWT ID store (jti -> exp unix timestamp).
_revoked_jtis_lock = threading.Lock()
_revoked_jtis: dict[str, int] = {}

# Thread-safe in-memory sliding-window rate limiter for auth endpoints.
_rate_limit_lock = threading.Lock()
_rate_buckets: dict[str, deque[float]] = {}


def _get_jwt_secret() -> str:
    """Return the configured JWT signing secret or fail closed."""
    secret = (settings.jwt_secret_key or "").strip()
    if not secret or "replace-with" in secret:
        raise RuntimeError(
            "JWT_SECRET_KEY is not configured. Set a strong random secret in `.env`."
        )
    return secret


def _derive_default_name(email: str) -> str:
    local = email.split("@", 1)[0].replace(".", " ").replace("_", " ").replace("-", " ").strip()
    cleaned = " ".join(part.capitalize() for part in local.split() if part)
    return cleaned[:120] if len(cleaned) >= 2 else "Twiggy User"


def check_auth_rate_limit(bucket_key: str, *, max_calls: int, window_seconds: int) -> None:
    now = time.monotonic()
    cutoff = now - window_seconds
    with _rate_limit_lock:
        q = _rate_buckets.setdefault(bucket_key, deque())
        while q and q[0] <= cutoff:
            q.popleft()
        if len(q) >= max_calls:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many authentication attempts. Please wait a few minutes and try again.",
            )
        q.append(now)


def clear_rate_limits() -> None:
    """Clear in-memory auth rate limit buckets (used by test teardown)."""
    with _rate_limit_lock:
        _rate_buckets.clear()


def hash_password(plain_password: str) -> str:
    """Hash a plaintext password using Argon2id."""
    return _password_hasher.hash(plain_password)


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Verify a plaintext password against a stored Argon2id hash."""
    return _password_hasher.verify(plain_password, password_hash)


def _prune_revoked_jtis(now_ts: int) -> None:
    expired = [jti for jti, exp in _revoked_jtis.items() if exp <= now_ts]
    for jti in expired:
        _revoked_jtis.pop(jti, None)


def revoke_token_payload(payload: dict[str, Any]) -> None:
    jti = payload.get("jti")
    exp = payload.get("exp")
    if not jti or exp is None:
        return
    now_ts = int(datetime.now(timezone.utc).timestamp())
    with _revoked_jtis_lock:
        _prune_revoked_jtis(now_ts)
        _revoked_jtis[str(jti)] = int(exp)


def is_jti_revoked(jti: str | None) -> bool:
    if not jti:
        return False
    now_ts = int(datetime.now(timezone.utc).timestamp())
    with _revoked_jtis_lock:
        _prune_revoked_jtis(now_ts)
        return str(jti) in _revoked_jtis


def clear_revoked_tokens() -> None:
    with _revoked_jtis_lock:
        _revoked_jtis.clear()


def create_access_token(
    user: User,
    expires_minutes: int | None = None,
) -> tuple[str, int]:
    """Create a signed JWT Bearer access token bound to `user.id`."""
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


def create_refresh_token(user: User) -> str:
    """Create a signed long-lived refresh JWT for seamless session renewal."""
    secret = _get_jwt_secret()
    now = datetime.now(timezone.utc)
    exp = now + timedelta(minutes=settings.jwt_refresh_expire_minutes)
    payload: dict[str, Any] = {
        "sub": user.id,
        "jti": uuid.uuid4().hex,
        "type": "refresh",
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    return jwt.encode(payload, secret, algorithm=settings.jwt_algorithm)


def _decode_jwt(token: str, *, expected_type: str) -> dict[str, Any]:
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

    if payload.get("type") != expected_type:
        raise unauthorized

    if is_jti_revoked(payload.get("jti")):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token has been revoked (logged out).",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return payload


def decode_access_token(token: str) -> dict[str, Any]:
    return _decode_jwt(token, expected_type="access")


def decode_refresh_token(token: str) -> dict[str, Any]:
    return _decode_jwt(token, expected_type="refresh")


def get_user_from_bearer_token(token: str, db: Session) -> User:
    """Validate a raw Bearer token and return the active owning `User`."""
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
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Bearer authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return get_user_from_bearer_token(credentials.credentials, db)


def get_user_by_email(db: Session, email: str) -> User | None:
    return db.scalar(select(User).where(User.email == email.strip().lower()))


def create_user(
    db: Session,
    data: SignupRequest,
    *,
    client_ip: str = "local",
) -> User:
    """Create a new active user account immediately with an empty isolated cart."""
    check_auth_rate_limit(f"signup_ip:{client_ip}", max_calls=30, window_seconds=900)

    clean_email = data.email.strip().lower()
    t0 = time.perf_counter()
    existing_id = db.scalar(select(User.id).where(User.email == clean_email))
    t_lookup = (time.perf_counter() - t0) * 1000.0
    if existing_id is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )

    t_h0 = time.perf_counter()
    pw_hash = hash_password(data.password)
    t_hash = (time.perf_counter() - t_h0) * 1000.0

    now = datetime.now(timezone.utc)
    user_id = f"USR-{uuid.uuid4().hex[:12].upper()}"
    prefs = dict(data.food_preferences or {})
    if data.diet and data.diet.strip().lower() == "vegan":
        prefs["vegan"] = True

    user = User(
        id=user_id,
        name=data.name or _derive_default_name(clean_email),
        email=clean_email,
        password_hash=pw_hash,
        city=data.city or "Bengaluru",
        delivery_address=data.delivery_address,
        lat=data.lat,
        lng=data.lng,
        diet=data.diet or "veg",
        allergens=list(data.allergens or []),
        default_budget=data.default_budget,
        food_preferences=prefs,
        is_eval_user=False,
        is_active=True,
        email_verified=True,
        email_verified_at=now,
        onboarding_completed=False,
        created_at=now,
        updated_at=now,
    )
    t_db0 = time.perf_counter()
    try:
        db.add(user)
        db.add(Cart(user_id=user_id, created_at=now, updated_at=now))
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        ) from exc
    t_db = (time.perf_counter() - t_db0) * 1000.0

    logger.info(
        "auth.signup timings lookup_ms=%.1f hash_ms=%.1f db_write_ms=%.1f total_ms=%.1f",
        t_lookup,
        t_hash,
        t_db,
        (time.perf_counter() - t0) * 1000.0,
    )
    return user


def ensure_demo_user(db: Session) -> bool:
    """Idempotently create the single dedicated public judge demo account.

    Returns True if created, False if it already existed (never overwrites or
    resets existing demo user preferences, cart, orders, or other users' data).
    """
    existing = get_user_by_email(db, DEMO_USER_EMAIL) or db.get(User, DEMO_USER_ID)
    if existing is not None:
        # Ensure the demo user always has a cart row without resetting preferences/orders.
        has_cart = db.scalar(select(Cart.id).where(Cart.user_id == existing.id))
        if has_cart is None:
            now = datetime.now(timezone.utc)
            db.add(Cart(user_id=existing.id, created_at=now, updated_at=now))
            db.commit()
        return False

    now = datetime.now(timezone.utc)
    demo_user = User(
        id=DEMO_USER_ID,
        name="Judge Demo",
        email=DEMO_USER_EMAIL,
        password_hash=hash_password(DEMO_USER_PASSWORD),
        city="Bengaluru",
        delivery_address="Indiranagar 100 Feet Road, Bengaluru, Karnataka - 560038",
        lat=None,
        lng=None,
        diet="veg",
        allergens=["peanut"],
        default_budget=500.0,
        food_preferences={
            "preferred_cuisines": ["South Indian", "Street Food"],
            "favorite_dishes": ["Masala Dosa", "Idli Sambar"],
            "delivery_address_details": {
                "door_no": "Demo Suite 1",
                "address_line_1": "Indiranagar 100 Feet Road",
                "address_line_2": "Indiranagar",
                "landmark": "Near Metro Station",
                "city": "Bengaluru",
                "state": "Karnataka",
                "pin_code": "560038",
            },
        },
        is_eval_user=False,
        is_active=True,
        email_verified=True,
        email_verified_at=now,
        onboarding_completed=True,
        created_at=now,
        updated_at=now,
    )
    try:
        db.add(demo_user)
        db.add(Cart(user_id=DEMO_USER_ID, created_at=now, updated_at=now))
        db.commit()
        logger.info("auth.demo_user created id=%s", DEMO_USER_ID)
        return True
    except IntegrityError:
        db.rollback()
        return False


def authenticate_user(
    db: Session,
    email: str,
    password: str,
    *,
    client_ip: str = "local",
) -> User:
    """Verify email/password credentials without leaking which field failed."""
    check_auth_rate_limit(f"login_ip:{client_ip}", max_calls=60, window_seconds=900)

    t0 = time.perf_counter()
    user = get_user_by_email(db, email)
    t_lookup = (time.perf_counter() - t0) * 1000.0
    if user is None:
        verify_password(password, _DUMMY_HASH)
        logger.info("auth.login unknown_user lookup_ms=%.1f", t_lookup)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    t_v0 = time.perf_counter()
    pw_ok = verify_password(password, user.password_hash)
    t_verify = (time.perf_counter() - t_v0) * 1000.0
    logger.info(
        "auth.login timings ok=%s lookup_ms=%.1f verify_ms=%.1f",
        pw_ok,
        t_lookup,
        t_verify,
    )
    if not pw_ok or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return user


def create_eval_user(db: Session, data: EvalTokenRequest) -> User:
    """Create a fresh, isolated evaluation user for `POST /api/eval/token`."""
    unique_suffix = uuid.uuid4().hex[:12]
    eval_email = f"eval-{unique_suffix}@twiggy-genie.local"
    display_name = data.name.strip() if data.name else f"Eval User ({unique_suffix[:6]})"
    default_address = (
        data.delivery_address.strip()
        if data.delivery_address and data.delivery_address.strip()
        else f"{data.city} (city-level estimate)"
    )

    now = datetime.now(timezone.utc)
    user_id = f"USR-{uuid.uuid4().hex[:12].upper()}"
    user = User(
        id=user_id,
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
        email_verified=True,
        email_verified_at=now,
        onboarding_completed=True,
        created_at=now,
        updated_at=now,
    )
    db.add(user)
    db.add(Cart(user_id=user_id, created_at=now, updated_at=now))
    db.commit()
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
        "onboarding_completed",
    )
    for field_name in allowed_fields:
        if field_name in fields_set:
            value = getattr(updates, field_name)
            if field_name in {"name", "city", "diet", "allergens", "onboarding_completed"} and value is None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=f"Field '{field_name}' cannot be null.",
                )
            setattr(user, field_name, value)

    # Merge food_preferences safely and keep Vegan flag synchronized cleanly.
    prefs = dict(user.food_preferences or {})
    prefs_changed = False
    if "food_preferences" in fields_set:
        if updates.food_preferences is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Field 'food_preferences' cannot be null.",
            )
        prefs.update(updates.food_preferences)
        prefs_changed = True
    if "is_vegan" in fields_set and updates.is_vegan is not None:
        prefs["vegan"] = bool(updates.is_vegan)
        if updates.is_vegan:
            user.diet = "veg"
        prefs_changed = True
    elif "diet" in fields_set and updates.diet and updates.diet != "veg":
        if prefs.get("vegan"):
            prefs["vegan"] = False
            prefs_changed = True

    if prefs_changed:
        user.food_preferences = prefs

    user.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(user)
    return user
