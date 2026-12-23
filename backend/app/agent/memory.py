"""
Persistent conversation memory backed by `conversations` and `conversation_messages`.

Guarantees:
- Strict per-user isolation (accessing another user's conversation returns 403).
- Bounded prompt history (`MAX_RECENT_MESSAGES = 10`). Older messages are folded
  into `context_summary` (capped at `MAX_SUMMARY_CHARS`) so prompt size never grows
  without bound.
- Stores real `tool_traces`, `guardrail_events`, active restaurant, and pending
  order confirmation context.
"""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.models import Conversation, ConversationMessage, User
from app.schemas.agent import (
    ConversationDetailResponse,
    ConversationListResponse,
    ConversationMessageResponse,
    ConversationSummaryResponse,
)

MAX_RECENT_MESSAGES = 10
MAX_SUMMARY_CHARS = 1200


def get_owned_conversation(
    db: Session,
    user: User,
    conversation_id: str,
    *,
    include_messages: bool = True,
) -> Conversation:
    stmt = select(Conversation).where(Conversation.id == conversation_id.strip())
    if include_messages:
        stmt = stmt.options(selectinload(Conversation.messages))
    conv = db.scalar(stmt)
    if conv is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Conversation '{conversation_id}' not found.",
        )
    if conv.user_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not authorized to access another user's conversation.",
        )
    return conv


def create_conversation(
    db: Session,
    user: User,
    title: str | None = None,
) -> Conversation:
    clean_title = (title or "").strip()[:120] or "New Genie Chat"
    conv = Conversation(
        user_id=user.id,
        title=clean_title,
        state_json={},
    )
    db.add(conv)
    db.commit()
    db.refresh(conv)
    return conv


def get_or_create_conversation(
    db: Session,
    user: User,
    conversation_id: str | None,
    first_message: str,
) -> Conversation:
    if conversation_id and conversation_id.strip():
        return get_owned_conversation(db, user, conversation_id, include_messages=True)
    title = first_message.strip()[:60] or "New Genie Chat"
    return create_conversation(db, user, title=title)


def list_conversations(db: Session, user: User) -> ConversationListResponse:
    convs = db.scalars(
        select(Conversation)
        .where(Conversation.user_id == user.id)
        .order_by(Conversation.updated_at.desc())
    ).all()

    summaries: list[ConversationSummaryResponse] = []
    for conv in convs:
        count = int(
            db.scalar(
                select(func.count(ConversationMessage.id)).where(
                    ConversationMessage.conversation_id == conv.id
                )
            )
            or 0
        )
        summaries.append(
            ConversationSummaryResponse(
                id=conv.id,
                title=conv.title,
                active_restaurant_id=conv.active_restaurant_id,
                context_summary=conv.context_summary,
                message_count=count,
                created_at=conv.created_at,
                updated_at=conv.updated_at,
            )
        )
    return ConversationListResponse(total=len(summaries), conversations=summaries)


def get_conversation_detail(
    db: Session, user: User, conversation_id: str
) -> ConversationDetailResponse:
    conv = get_owned_conversation(db, user, conversation_id, include_messages=True)
    return ConversationDetailResponse(
        id=conv.id,
        title=conv.title,
        active_restaurant_id=conv.active_restaurant_id,
        context_summary=conv.context_summary,
        state_json=dict(conv.state_json or {}),
        messages=[
            ConversationMessageResponse.model_validate(m) for m in conv.messages
        ],
        created_at=conv.created_at,
        updated_at=conv.updated_at,
    )


def delete_conversation(db: Session, user: User, conversation_id: str) -> None:
    conv = get_owned_conversation(db, user, conversation_id, include_messages=False)
    db.delete(conv)
    db.commit()


def load_bounded_history(
    conv: Conversation,
) -> tuple[list[dict[str, str]], str | None]:
    """
    Return at most the latest `MAX_RECENT_MESSAGES` turns plus any stored
    `context_summary` of older turns.
    """
    msgs = list(conv.messages or [])
    recent = [
        {"role": m.role, "content": m.content[:600]}
        for m in msgs[-MAX_RECENT_MESSAGES:]
    ]
    return recent, conv.context_summary


def _fold_into_summary(
    existing_summary: str | None,
    overflow_messages: list[ConversationMessage],
) -> str:
    """Compact older conversation turns into a bounded plain-text summary."""
    parts: list[str] = []
    if existing_summary and existing_summary.strip():
        parts.append(existing_summary.strip())

    for msg in overflow_messages:
        snippet = msg.content.replace("\n", " ").strip()[:140]
        parts.append(f"{msg.role}: {snippet}")

    combined = " | ".join(parts)
    if len(combined) > MAX_SUMMARY_CHARS:
        combined = "..." + combined[-(MAX_SUMMARY_CHARS - 3) :]
    return combined


def persist_turn(
    db: Session,
    conv: Conversation,
    *,
    user_message: str,
    assistant_reply: str,
    tool_traces: list[dict[str, Any]],
    guardrail_events: list[dict[str, Any]],
    updated_memory_state: dict[str, Any],
) -> None:
    """Save the user & assistant messages, update state, and compact old history."""
    db.add(
        ConversationMessage(
            conversation_id=conv.id,
            role="user",
            content=user_message,
        )
    )
    db.add(
        ConversationMessage(
            conversation_id=conv.id,
            role="assistant",
            content=assistant_reply,
            tool_traces=tool_traces,
            guardrail_events=guardrail_events,
        )
    )

    conv.state_json = dict(updated_memory_state)
    active_rest = updated_memory_state.get("active_restaurant_id")
    if isinstance(active_rest, str) and active_rest.strip():
        conv.active_restaurant_id = active_rest.strip()

    db.flush()

    # Keep `context_summary` updated once history exceeds the bounded window.
    all_msgs = db.scalars(
        select(ConversationMessage)
        .where(ConversationMessage.conversation_id == conv.id)
        .order_by(ConversationMessage.created_at, ConversationMessage.id)
    ).all()
    if len(all_msgs) > MAX_RECENT_MESSAGES:
        overflow = all_msgs[:-MAX_RECENT_MESSAGES]
        conv.context_summary = _fold_into_summary(
            conv.context_summary, overflow[-2:]
        )

    db.commit()
    db.refresh(conv)
