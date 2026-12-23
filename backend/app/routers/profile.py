"""Authenticated user profile endpoints with strict ownership enforcement."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User
from app.schemas.auth import UserProfileResponse, UserProfileUpdateRequest
from app.services.auth import get_current_user, update_user_profile

router = APIRouter(prefix="/api/profile", tags=["User Profile"])


@router.get(
    "",
    response_model=UserProfileResponse,
    summary="Get the authenticated user's profile",
)
def get_profile(
    current_user: User = Depends(get_current_user),
) -> UserProfileResponse:
    return UserProfileResponse.model_validate(current_user)


@router.put(
    "",
    response_model=UserProfileResponse,
    summary="Update the authenticated user's profile",
)
def replace_profile(
    payload: UserProfileUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserProfileResponse:
    updated = update_user_profile(db, current_user, payload)
    return UserProfileResponse.model_validate(updated)


@router.patch(
    "",
    response_model=UserProfileResponse,
    summary="Partially update the authenticated user's profile",
)
def patch_profile(
    payload: UserProfileUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserProfileResponse:
    updated = update_user_profile(db, current_user, payload)
    return UserProfileResponse.model_validate(updated)


@router.get(
    "/{user_id}",
    response_model=UserProfileResponse,
    summary="Get profile by user ID (strictly restricted to owner)",
)
def get_profile_by_id(
    user_id: str,
    current_user: User = Depends(get_current_user),
) -> UserProfileResponse:
    if user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not allowed to access another user's profile.",
        )
    return UserProfileResponse.model_validate(current_user)
