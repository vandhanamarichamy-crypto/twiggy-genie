"""Mandatory competition evaluation endpoint (`POST /api/eval/token`)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas.auth import (
    EvalTokenRequest,
    EvalTokenResponse,
    UserProfileResponse,
)
from app.services.auth import create_access_token, create_eval_user

router = APIRouter(prefix="/api/eval", tags=["Evaluation"])


@router.post(
    "/token",
    response_model=EvalTokenResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a fresh evaluation user and return a valid Bearer token",
)
def issue_eval_token(
    payload: EvalTokenRequest,
    db: Session = Depends(get_db),
) -> EvalTokenResponse:
    """
    Creates an isolated evaluation user configured with the requested dietary
    profile, allergens, city, and budget, and returns a Bearer JWT valid for
    both REST endpoints and the remote MCP server (`/mcp`).
    """
    user = create_eval_user(db, payload)
    token, expires_in = create_access_token(user)
    return EvalTokenResponse(
        token=token,
        expires_in=expires_in,
        user_id=user.id,
        profile=UserProfileResponse.model_validate(user),
    )
