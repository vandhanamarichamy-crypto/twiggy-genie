"""Authentication endpoints: direct signup, login, refresh, logout, and current user."""

from __future__ import annotations

import time

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User
from app.schemas.auth import (
    LoginRequest,
    LogoutRequest,
    LogoutResponse,
    RefreshTokenRequest,
    SignupRequest,
    TokenResponse,
    UserProfileResponse,
)
from app.services.auth import (
    authenticate_user,
    bearer_scheme,
    create_access_token,
    create_refresh_token,
    create_user,
    decode_access_token,
    decode_refresh_token,
    get_current_user,
    revoke_token_payload,
)

router = APIRouter(prefix="/api/auth", tags=["Authentication"])


def _client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "local"


@router.post(
    "/signup",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new user account and return JWT tokens immediately",
)
def signup(
    payload: SignupRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> TokenResponse:
    t0 = time.perf_counter()
    user = create_user(db, payload, client_ip=_client_ip(request))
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
    "/login",
    response_model=TokenResponse,
    summary="Authenticate and receive JWT access + refresh tokens",
)
def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
) -> TokenResponse:
    t0 = time.perf_counter()
    user = authenticate_user(
        db, payload.email, payload.password, client_ip=_client_ip(request)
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
    if user is None or not user.is_active:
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
