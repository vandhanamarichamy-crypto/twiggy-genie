"""Authentication endpoints: OTP signup, verify, resend, login, refresh, password reset, logout."""

from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import User
from app.schemas.auth import (
    EmailProviderStatusResponse,
    ForgotPasswordRequest,
    LoginRequest,
    LogoutRequest,
    LogoutResponse,
    MessageResponse,
    RefreshTokenRequest,
    ResendOTPRequest,
    ResetPasswordRequest,
    SignupRequest,
    SignupResponse,
    TokenResponse,
    UserProfileResponse,
    VerifyEmailRequest,
)
from app.services.auth import (
    authenticate_user,
    bearer_scheme,
    create_access_token,
    create_refresh_token,
    decode_access_token,
    decode_refresh_token,
    get_current_user,
    initiate_password_reset,
    register_pending_user,
    resend_verification_otp,
    reset_password_with_otp,
    revoke_token_payload,
    verify_email_and_activate,
)
from app.services.email import get_email_provider_status

router = APIRouter(prefix="/api/auth", tags=["Authentication"])


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "local"


@router.get(
    "/email-status",
    response_model=EmailProviderStatusResponse,
    summary="Check whether a real email OTP delivery provider is configured",
)
def email_status() -> EmailProviderStatusResponse:
    info = get_email_provider_status()
    return EmailProviderStatusResponse(
        configured=bool(info["configured"]),
        provider=str(info["provider"]) if info["provider"] else None,
    )


@router.post(
    "/signup",
    response_model=SignupResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Start registration and send a 6-digit email OTP",
)
def signup(
    payload: SignupRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> SignupResponse:
    t0 = time.perf_counter()
    message = register_pending_user(db, payload, client_ip=_client_ip(request))
    response.headers["X-Process-Time-Ms"] = f"{(time.perf_counter() - t0) * 1000.0:.1f}"
    return SignupResponse(
        message=message,
        email=payload.email,
        requires_verification=True,
        expires_in_seconds=int(settings.otp_expire_minutes) * 60,
        resend_cooldown_seconds=int(settings.otp_resend_cooldown_seconds),
    )


@router.post(
    "/verify-email",
    response_model=TokenResponse,
    summary="Verify email OTP, activate account, and issue JWT tokens",
)
def verify_email(
    payload: VerifyEmailRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> TokenResponse:
    t0 = time.perf_counter()
    user = verify_email_and_activate(
        db,
        email=payload.email,
        otp_code=payload.otp,
        client_ip=_client_ip(request),
    )
    token, expires_in = create_access_token(user)
    refresh_token = create_refresh_token(user)
    response.headers["X-Process-Time-Ms"] = f"{(time.perf_counter() - t0) * 1000.0:.1f}"
    return TokenResponse(
        token=token,
        refresh_token=refresh_token,
        expires_in=expires_in,
        user=UserProfileResponse.from_user(user),
    )


@router.post(
    "/resend-otp",
    response_model=MessageResponse,
    summary="Resend a 6-digit email verification OTP (60s cooldown)",
)
def resend_otp(
    payload: ResendOTPRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> MessageResponse:
    msg = resend_verification_otp(db, email=payload.email, client_ip=_client_ip(request))
    return MessageResponse(message=msg)


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="Authenticate a verified user and receive JWT tokens",
)
def login(
    payload: LoginRequest,
    response: Response,
    db: Session = Depends(get_db),
) -> TokenResponse:
    t0 = time.perf_counter()
    user = authenticate_user(db, payload.email, payload.password)
    token, expires_in = create_access_token(user)
    refresh_token = create_refresh_token(user)
    response.headers["X-Process-Time-Ms"] = f"{(time.perf_counter() - t0) * 1000.0:.1f}"
    return TokenResponse(
        token=token,
        refresh_token=refresh_token,
        expires_in=expires_in,
        user=UserProfileResponse.from_user(user),
    )


@router.post(
    "/refresh",
    response_model=TokenResponse,
    summary="Exchange a valid refresh token for a fresh access token",
)
def refresh_token(
    payload: RefreshTokenRequest,
    db: Session = Depends(get_db),
) -> TokenResponse:
    decoded = decode_refresh_token(payload.refresh_token)
    user = db.get(User, str(decoded["sub"]))
    if user is None or not user.is_active or not getattr(user, "email_verified", True):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Account not found or inactive.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    token, expires_in = create_access_token(user)
    return TokenResponse(
        token=token,
        refresh_token=payload.refresh_token,
        expires_in=expires_in,
        user=UserProfileResponse.from_user(user),
    )


@router.post(
    "/forgot-password",
    response_model=MessageResponse,
    summary="Send a 6-digit password reset code to an email address",
)
def forgot_password(
    payload: ForgotPasswordRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> MessageResponse:
    msg = initiate_password_reset(db, email=payload.email, client_ip=_client_ip(request))
    return MessageResponse(message=msg)


@router.post(
    "/reset-password",
    response_model=MessageResponse,
    summary="Verify a reset OTP and update the account password",
)
def reset_password(
    payload: ResetPasswordRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> MessageResponse:
    reset_password_with_otp(
        db,
        email=payload.email,
        otp_code=payload.otp,
        new_password=payload.new_password,
        client_ip=_client_ip(request),
    )
    return MessageResponse(message="Password updated successfully. You can now log in.")


@router.post(
    "/logout",
    response_model=LogoutResponse,
    summary="Revoke the active Bearer JWT (and optional refresh token)",
)
def logout(
    payload: LogoutRequest | None = None,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    _current_user: User = Depends(get_current_user),
) -> LogoutResponse:
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Bearer authentication token.",
        )
    revoke_token_payload(decode_access_token(credentials.credentials))
    if payload and payload.refresh_token:
        try:
            revoke_token_payload(decode_refresh_token(payload.refresh_token))
        except HTTPException:
            pass
    return LogoutResponse(message="Successfully logged out and revoked token.")


@router.get(
    "/me",
    response_model=UserProfileResponse,
    summary="Return the currently authenticated user's profile",
)
def me(current_user: User = Depends(get_current_user)) -> UserProfileResponse:
    return UserProfileResponse.from_user(current_user)
