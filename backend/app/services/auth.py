"""
Authentication, password hashing (Argon2id), email OTP verification,
JWT access + refresh token issuance/verification, token revocation (logout),
and user profile/onboarding service helpers.

The `get_user_from_bearer_token()` helper is reused directly by the remote
MCP server (`/mcp`) and Live Voice WebSocket (`/api/voice/ws`).
"""

from __future__ import annotations

import hashlib
import hmac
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
from app.models import Cart, EmailOTP, User
from app.schemas.auth import (
    EvalTokenRequest,
    SignupRequest,
    UserProfileUpdateRequest,
    validate_coordinates,
)
from app.services.email import (
    EmailDeliveryError,
    EmailNotConfiguredError,
    send_otp_email,
)

logger = logging.getLogger("twiggy_genie.auth")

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

# Thread-safe in-memory sliding-window rate limiter for OTP endpoints.
_rate_limit_lock = threading.Lock()
_rate_buckets: dict[str, deque[float]] = {}

GENERIC_SIGNUP_MESSAGE = (
    "If this email can be registered, we have sent a 6-digit verification code. "
    "Please check your inbox."
)
GENERIC_RESEND_MESSAGE = (
    "If an unverified account exists for this email, a fresh verification code has been sent."
)
GENERIC_FORGOT_MESSAGE = (
    "If an active account exists for this email, a 6-digit password reset code has been sent."
)


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _get_jwt_secret() -> str:
    """Return the configured JWT signing secret or fail closed."""
    secret = (settings.jwt_secret_key or "").strip()
    if not secret or "replace-with" in secret:
        raise RuntimeError(
            "JWT_SECRET_KEY is not configured. Set a strong random secret in `.env`."
        )
    return secret


def _hash_otp(*, user_id: str, email: str, purpose: str, otp_code: str) -> str:
    """Compute a keyed HMAC-SHA256 digest of a 6-digit OTP (never stores plaintext)."""
    secret = _get_jwt_secret().encode("utf-8")
    message = f"{user_id}:{purpose}:{email.strip().lower()}:{otp_code.strip()}".encode("utf-8")
    return hmac.new(secret, message, hashlib.sha256).hexdigest()


def _generate_otp() -> str:
    """Cryptographically secure 6-digit numeric OTP."""
    return f"{secrets.randbelow(1_000_000):06d}"


def _derive_default_name(email: str) -> str:
    local = email.split("@", 1)[0].replace(".", " ").replace("_", " ").replace("-", " ").strip()
    cleaned = " ".join(part.capitalize() for part in local.split() if part)
    return cleaned[:120] if len(cleaned) >= 2 else "Twiggy User"


def _check_rate_limit(bucket_key: str, *, max_calls: int, window_seconds: int) -> None:
    now = time.monotonic()
    cutoff = now - window_seconds
    with _rate_limit_lock:
        q = _rate_buckets.setdefault(bucket_key, deque())
        while q and q[0] <= cutoff:
            q.popleft()
        if len(q) >= max_calls:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many requests. Please wait a few minutes and try again.",
            )
        q.append(now)


def clear_rate_limits() -> None:
    """Clear in-memory OTP rate limit buckets (used by test teardown)."""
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
    """Validate a raw Bearer token and return the active, verified owning `User`."""
    payload = decode_access_token(token)
    user_id = str(payload["sub"])
    user = db.get(User, user_id)
    if user is None or not user.is_active or not getattr(user, "email_verified", True):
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


def _invalidate_previous_otps(db: Session, email: str, purpose: str, now: datetime) -> None:
    prev = db.scalars(
        select(EmailOTP).where(
            EmailOTP.email == email,
            EmailOTP.purpose == purpose,
            EmailOTP.consumed_at.is_(None),
        )
    ).all()
    for row in prev:
        row.consumed_at = now


def _enforce_resend_cooldown(db: Session, email: str, purpose: str, now: datetime) -> None:
    latest = db.scalar(
        select(EmailOTP)
        .where(EmailOTP.email == email, EmailOTP.purpose == purpose)
        .order_by(EmailOTP.created_at.desc(), EmailOTP.id.desc())
        .limit(1)
    )
    if latest is None:
        return
    elapsed = (now - _ensure_utc(latest.created_at)).total_seconds()
    cooldown = int(settings.otp_resend_cooldown_seconds)
    if elapsed < cooldown:
        remaining = max(1, int(round(cooldown - elapsed)))
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Please wait {remaining} seconds before requesting a new code.",
        )


def _issue_and_send_otp(
    db: Session,
    *,
    user: User,
    purpose: str,
    check_cooldown: bool = True,
) -> None:
    """
    Generate a 6-digit OTP, invalidate prior OTPs, persist HMAC hash, and send email.
    Never logs or returns the plaintext OTP.
    """
    now = datetime.now(timezone.utc)
    if check_cooldown:
        _enforce_resend_cooldown(db, user.email, purpose, now)

    _invalidate_previous_otps(db, user.email, purpose, now)

    otp_code = _generate_otp()
    otp_row = EmailOTP(
        user_id=user.id,
        email=user.email,
        purpose=purpose,
        otp_hash=_hash_otp(user_id=user.id, email=user.email, purpose=purpose, otp_code=otp_code),
        attempts=0,
        max_attempts=int(settings.otp_max_attempts),
        expires_at=now + timedelta(minutes=int(settings.otp_expire_minutes)),
        consumed_at=None,
        created_at=now,
    )
    db.add(otp_row)
    db.flush()

    try:
        send_otp_email(to_email=user.email, otp_code=otp_code, purpose=purpose)
    except EmailNotConfiguredError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except EmailDeliveryError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    db.commit()


def _verify_otp_record(
    db: Session,
    *,
    email: str,
    otp_code: str,
    purpose: str,
    client_ip: str = "local",
) -> User:
    """Strictly verify an active OTP record (expiry, single-use, attempt limits, HMAC digest)."""
    clean_email = email.strip().lower()
    _check_rate_limit(f"otp_verify:{clean_email}", max_calls=15, window_seconds=900)
    _check_rate_limit(f"otp_verify_ip:{client_ip}", max_calls=40, window_seconds=900)

    user = get_user_by_email(db, clean_email)
    invalid_exc = HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Invalid or expired verification code.",
    )
    if user is None:
        raise invalid_exc

    otp_row = db.scalar(
        select(EmailOTP)
        .where(
            EmailOTP.user_id == user.id,
            EmailOTP.email == clean_email,
            EmailOTP.purpose == purpose,
            EmailOTP.consumed_at.is_(None),
        )
        .order_by(EmailOTP.created_at.desc(), EmailOTP.id.desc())
        .limit(1)
    )
    if otp_row is None:
        raise invalid_exc

    now = datetime.now(timezone.utc)
    if now > _ensure_utc(otp_row.expires_at):
        otp_row.consumed_at = now
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Verification code has expired. Please request a new code.",
        )

    if otp_row.attempts >= otp_row.max_attempts:
        otp_row.consumed_at = now
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Maximum verification attempts exceeded. Please request a new code.",
        )

    expected_hash = _hash_otp(
        user_id=user.id, email=clean_email, purpose=purpose, otp_code=otp_code
    )
    if not hmac.compare_digest(otp_row.otp_hash, expected_hash):
        otp_row.attempts += 1
        remaining = max(0, otp_row.max_attempts - otp_row.attempts)
        if otp_row.attempts >= otp_row.max_attempts:
            otp_row.consumed_at = now
        db.commit()
        if remaining == 0:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Maximum verification attempts exceeded. Please request a new code.",
            )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Incorrect verification code. {remaining} attempt(s) remaining.",
        )

    # Mark single-use OTP consumed immediately!
    otp_row.consumed_at = now
    return user


def register_pending_user(
    db: Session,
    data: SignupRequest,
    *,
    client_ip: str = "local",
) -> str:
    """
    Create or refresh an UNVERIFIED pending registration and send a 6-digit OTP email.

    Security:
    - Does NOT reveal whether an email is already registered (returns generic message).
    - Uses IntegrityError guard against concurrent duplicate signups.
    - Leaves existing verified users completely untouched.
    """
    clean_email = data.email.strip().lower()
    _check_rate_limit(f"otp_gen:{clean_email}", max_calls=8, window_seconds=900)
    _check_rate_limit(f"otp_gen_ip:{client_ip}", max_calls=30, window_seconds=900)

    t0 = time.perf_counter()
    existing = get_user_by_email(db, clean_email)

    if existing is not None:
        if getattr(existing, "email_verified", True):
            # Do NOT leak account existence; return generic response!
            logger.info("auth.signup duplicate_verified_masked total_ms=%.1f", (time.perf_counter() - t0) * 1000.0)
            return GENERIC_SIGNUP_MESSAGE
        # Existing pending unverified registration: safely update password and resend OTP (cooldown enforced).
        existing.password_hash = hash_password(data.password)
        existing.updated_at = datetime.now(timezone.utc)
        _issue_and_send_otp(db, user=existing, purpose="email_verify", check_cooldown=True)
        logger.info("auth.signup pending_refreshed total_ms=%.1f", (time.perf_counter() - t0) * 1000.0)
        return GENERIC_SIGNUP_MESSAGE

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
        is_active=False,  # Inactive until OTP verification succeeds!
        email_verified=False,
        email_verified_at=None,
        onboarding_completed=False,
        created_at=now,
        updated_at=now,
    )
    try:
        db.add(user)
        db.add(Cart(user_id=user_id, created_at=now, updated_at=now))
        db.flush()
    except IntegrityError:
        db.rollback()
        return GENERIC_SIGNUP_MESSAGE

    _issue_and_send_otp(db, user=user, purpose="email_verify", check_cooldown=False)
    logger.info(
        "auth.signup pending_created hash_ms=%.1f total_ms=%.1f",
        t_hash,
        (time.perf_counter() - t0) * 1000.0,
    )
    return GENERIC_SIGNUP_MESSAGE


def verify_email_and_activate(
    db: Session,
    *,
    email: str,
    otp_code: str,
    client_ip: str = "local",
) -> User:
    """Verify email OTP and activate the user account atomically."""
    user = _verify_otp_record(
        db, email=email, otp_code=otp_code, purpose="email_verify", client_ip=client_ip
    )
    now = datetime.now(timezone.utc)
    user.email_verified = True
    user.email_verified_at = now
    user.is_active = True
    user.updated_at = now

    # Ensure isolated empty cart exists.
    existing_cart = db.scalar(select(Cart.id).where(Cart.user_id == user.id))
    if existing_cart is None:
        db.add(Cart(user_id=user.id, created_at=now, updated_at=now))

    db.commit()
    db.refresh(user)
    logger.info("auth.verify_email activated")
    return user


def resend_verification_otp(
    db: Session,
    *,
    email: str,
    client_ip: str = "local",
) -> str:
    """Resend email verification OTP for an unverified account (cooldown + non-enumerating)."""
    clean_email = email.strip().lower()
    _check_rate_limit(f"otp_gen:{clean_email}", max_calls=8, window_seconds=900)
    _check_rate_limit(f"otp_gen_ip:{client_ip}", max_calls=30, window_seconds=900)

    user = get_user_by_email(db, clean_email)
    if user is None or getattr(user, "email_verified", True):
        return GENERIC_RESEND_MESSAGE

    _issue_and_send_otp(db, user=user, purpose="email_verify", check_cooldown=True)
    return GENERIC_RESEND_MESSAGE


def initiate_password_reset(
    db: Session,
    *,
    email: str,
    client_ip: str = "local",
) -> str:
    """Send a password-reset OTP for an active account (non-enumerating)."""
    clean_email = email.strip().lower()
    _check_rate_limit(f"otp_gen:{clean_email}", max_calls=8, window_seconds=900)
    _check_rate_limit(f"otp_gen_ip:{client_ip}", max_calls=30, window_seconds=900)

    user = get_user_by_email(db, clean_email)
    if user is None or not user.is_active or user.is_eval_user:
        return GENERIC_FORGOT_MESSAGE

    _issue_and_send_otp(db, user=user, purpose="password_reset", check_cooldown=True)
    return GENERIC_FORGOT_MESSAGE


def reset_password_with_otp(
    db: Session,
    *,
    email: str,
    otp_code: str,
    new_password: str,
    client_ip: str = "local",
) -> None:
    """Verify reset OTP and update the user's Argon2id password hash."""
    user = _verify_otp_record(
        db, email=email, otp_code=otp_code, purpose="password_reset", client_ip=client_ip
    )
    user.password_hash = hash_password(new_password)
    user.updated_at = datetime.now(timezone.utc)
    db.commit()
    logger.info("auth.password_reset completed")


def create_user(db: Session, data: SignupRequest) -> User:
    """Legacy internal helper preserved for direct test setups that need an active user."""
    clean_email = data.email.strip().lower()
    if get_user_by_email(db, clean_email) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )
    now = datetime.now(timezone.utc)
    user_id = f"USR-{uuid.uuid4().hex[:12].upper()}"
    user = User(
        id=user_id,
        name=data.name or _derive_default_name(clean_email),
        email=clean_email,
        password_hash=hash_password(data.password),
        city=data.city or "Bengaluru",
        delivery_address=data.delivery_address,
        lat=data.lat,
        lng=data.lng,
        diet=data.diet or "veg",
        allergens=list(data.allergens or []),
        default_budget=data.default_budget,
        food_preferences=dict(data.food_preferences or {}),
        is_eval_user=False,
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


def authenticate_user(db: Session, email: str, password: str) -> User:
    """Verify credentials; block unverified accounts cleanly after password match."""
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
        "auth.login timings ok=%s verified=%s lookup_ms=%.1f verify_ms=%.1f",
        pw_ok,
        bool(getattr(user, "email_verified", True)),
        t_lookup,
        t_verify,
    )
    if not pw_ok:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not getattr(user, "email_verified", True):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "EMAIL_NOT_VERIFIED",
                "message": "Please verify your email address with the 6-digit code before logging in.",
            },
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return user


def create_eval_user(db: Session, data: EvalTokenRequest) -> User:
    """Create a fresh, isolated verified evaluation user for `POST /api/eval/token`."""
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

    # Merge food_preferences safely and keep Vegan flag synchronized cleanly!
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
