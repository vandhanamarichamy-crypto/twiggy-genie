"""Authentication endpoints: signup, login, logout, and current-user lookup."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User
from app.schemas.auth import (
    LoginRequest,
    LogoutResponse,
    SignupRequest,
    TokenResponse,
    UserProfileResponse,
)
from app.services.auth import (
    authenticate_user,
    bearer_scheme,
    create_access_token,
    create_user,
    decode_access_token,
    get_current_user,
    revoke_token_payload,
)

router = APIRouter(prefix="/api/auth", tags=["Authentication"])


@router.post(
    "/signup",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new user account",
)
def signup(payload: SignupRequest, db: Session = Depends(get_db)) -> TokenResponse:
    user = create_user(db, payload)
    token, expires_in = create_access_token(user)
    return TokenResponse(
        token=token,
        expires_in=expires_in,
        user=UserProfileResponse.model_validate(user),
    )


@router.post(
    "/login",
    response_model=TokenResponse,
    summary="Authenticate and receive a Bearer JWT",
)
def login(payload: LoginRequest, db: Session = Depends(get_db)) -> TokenResponse:
    user = authenticate_user(db, payload.email, payload.password)
    token, expires_in = create_access_token(user)
    return TokenResponse(
        token=token,
        expires_in=expires_in,
        user=UserProfileResponse.model_validate(user),
    )


@router.post(
    "/logout",
    response_model=LogoutResponse,
    summary="Revoke the active Bearer JWT",
)
def logout(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    _current_user: User = Depends(get_current_user),
) -> LogoutResponse:
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Bearer authentication token.",
        )
    token_payload = decode_access_token(credentials.credentials)
    revoke_token_payload(token_payload)
    return LogoutResponse(message="Successfully logged out and revoked token.")


@router.get(
    "/me",
    response_model=UserProfileResponse,
    summary="Return the currently authenticated user's profile",
)
def me(current_user: User = Depends(get_current_user)) -> UserProfileResponse:
    return UserProfileResponse.model_validate(current_user)
