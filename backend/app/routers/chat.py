"""Authenticated chat and conversation memory endpoints (`/api/chat`, `/api/conversations`)."""

from __future__ import annotations

import logging
import time

from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from app.agent import memory
from app.agent.graph import run_genie_agent
from app.database import get_db
from app.models import User
from app.schemas.agent import (
    ChatRequest,
    ChatResponse,
    ConversationDetailResponse,
    ConversationListResponse,
    ConversationSummaryResponse,
    CreateConversationRequest,
    GuardrailEventItem,
    LatencyBreakdown,
    ToolTraceItem,
)
from app.services.auth import bearer_scheme, get_current_user

logger = logging.getLogger("twiggy_genie.chat")
router = APIRouter(prefix="/api", tags=["AI Agent & Conversations"])


@router.post(
    "/chat",
    response_model=ChatResponse,
    summary="Send a message to the Twiggy Genie LangGraph agent",
)
def chat_with_genie(
    payload: ChatRequest,
    response: Response,
    current_user: User = Depends(get_current_user),
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> ChatResponse:
    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Bearer authentication token.",
        )

    t_req_start = time.perf_counter()
    conv = memory.get_or_create_conversation(
        db=db,
        user=current_user,
        conversation_id=payload.conversation_id,
        first_message=payload.message,
    )
    recent_messages, context_summary = memory.load_bounded_history(conv)

    final_state = run_genie_agent(
        db=db,
        user=current_user,
        bearer_token=credentials.credentials,
        conversation_id=conv.id,
        user_message=payload.message,
        recent_messages=recent_messages,
        context_summary=context_summary,
        memory_state=dict(conv.state_json or {}),
    )

    tool_traces = final_state.get("tool_traces") or []
    guardrail_events = final_state.get("guardrail_events") or []
    updated_mem = final_state.get("updated_memory_state") or {}
    reply = final_state.get("assistant_reply") or ""

    t_db_start = time.perf_counter()
    memory.persist_turn(
        db=db,
        conv=conv,
        user_message=payload.message,
        assistant_reply=reply,
        tool_traces=tool_traces,
        guardrail_events=guardrail_events,
        updated_memory_state=updated_mem,
    )
    db_persist_ms = round((time.perf_counter() - t_db_start) * 1000.0, 2)

    total_ms = round((time.perf_counter() - t_req_start) * 1000.0, 2)
    timing = final_state.get("timing_ms") or {}
    latency = LatencyBreakdown(
        total_ms=total_ms,
        intent_llm_ms=float(timing.get("intent_llm_ms") or 0.0),
        mcp_tools_ms=float(timing.get("mcp_tools_ms") or 0.0),
        reply_llm_ms=float(timing.get("reply_llm_ms") or 0.0),
        orchestration_ms=float(timing.get("orchestration_ms") or 0.0),
        db_persist_ms=db_persist_ms,
        gemini_calls=int(final_state.get("gemini_calls_made") or 0),
        reply_polish_skipped=bool(final_state.get("reply_polish_skipped", True)),
    )
    response.headers["X-Process-Time-Ms"] = f"{total_ms:.1f}"
    logger.info(
        "agent.chat intent=%s engine=%s total_ms=%.1f intent_llm_ms=%.1f mcp_ms=%.1f orch_ms=%.1f db_ms=%.1f",
        final_state.get("intent"),
        final_state.get("engine_used"),
        total_ms,
        latency.intent_llm_ms,
        latency.mcp_tools_ms,
        latency.orchestration_ms,
        db_persist_ms,
    )

    stage = updated_mem.get("awaiting_confirmation_stage")
    return ChatResponse(
        conversation_id=conv.id,
        reply=reply,
        intent=final_state.get("intent", "clarify"),
        engine_used=final_state.get("engine_used", "deterministic_fallback"),
        fallback_reason=final_state.get("fallback_reason"),
        needs_clarification=bool(final_state.get("needs_clarification")),
        tool_traces=[ToolTraceItem.model_validate(t) for t in tool_traces],
        guardrail_events=[GuardrailEventItem.model_validate(e) for e in guardrail_events],
        cart=final_state.get("cart_snapshot"),
        order_preview=final_state.get("order_preview"),
        order=final_state.get("order_result"),
        restaurants=list(final_state.get("restaurant_cards") or []),
        dishes=list(final_state.get("dish_cards") or []),
        order_options=list(final_state.get("order_options") or []),
        active_restaurant_id=updated_mem.get("active_restaurant_id"),
        awaiting_confirmation=bool(updated_mem.get("pending_confirmation_id")),
        awaiting_high_value_confirmation=(stage == "high_value_final"),
        latency=latency,
    )


@router.get(
    "/conversations",
    response_model=ConversationListResponse,
    summary="List the authenticated user's conversations",
)
def list_user_conversations(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConversationListResponse:
    return memory.list_conversations(db, current_user)


@router.post(
    "/conversations",
    response_model=ConversationSummaryResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a new conversation thread",
)
def create_user_conversation(
    payload: CreateConversationRequest | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConversationSummaryResponse:
    conv = memory.create_conversation(
        db, current_user, title=payload.title if payload else None
    )
    return ConversationSummaryResponse(
        id=conv.id,
        title=conv.title,
        active_restaurant_id=conv.active_restaurant_id,
        context_summary=conv.context_summary,
        message_count=0,
        created_at=conv.created_at,
        updated_at=conv.updated_at,
    )


@router.get(
    "/conversations/{conversation_id}",
    response_model=ConversationDetailResponse,
    summary="Retrieve an owned conversation and its messages",
)
def get_user_conversation(
    conversation_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConversationDetailResponse:
    return memory.get_conversation_detail(db, current_user, conversation_id)


@router.delete(
    "/conversations/{conversation_id}",
    summary="Delete an owned conversation thread",
)
def delete_user_conversation(
    conversation_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    memory.delete_conversation(db, current_user, conversation_id)
    return {"message": "Conversation deleted.", "conversation_id": conversation_id}
