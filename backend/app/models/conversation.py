"""Conversation memory models (`conversations` and `conversation_messages`)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base

if TYPE_CHECKING:
    from app.models.restaurant import Restaurant
    from app.models.user import User


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _new_thread_id() -> str:
    return f"THR-{uuid.uuid4().hex[:14].upper()}"


class Conversation(Base):
    """Per-user LangGraph conversation thread with structured memory state."""

    __tablename__ = "conversations"
    __table_args__ = (Index("ix_conversations_user_updated", "user_id", "updated_at"),)

    id: Mapped[str] = mapped_column(
        String(64), primary_key=True, default=_new_thread_id
    )
    user_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(
        String(200), nullable=False, default="New Genie Chat"
    )
    active_restaurant_id: Mapped[str | None] = mapped_column(
        String(32),
        ForeignKey("restaurants.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Controlled summary to avoid unbounded prompt growth in long chats.
    context_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Structured memory: last discussed dishes, pending confirmation_id, etc.
    state_json: Mapped[dict[str, Any]] = mapped_column(
        JSON, nullable=False, default=dict
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now, onupdate=_utc_now
    )

    user: Mapped[User] = relationship("User", back_populates="conversations")
    active_restaurant: Mapped[Restaurant | None] = relationship("Restaurant")
    messages: Mapped[list[ConversationMessage]] = relationship(
        "ConversationMessage",
        back_populates="conversation",
        cascade="all, delete-orphan",
        order_by="ConversationMessage.created_at",
    )

    def __repr__(self) -> str:
        return f"<Conversation id={self.id!r} user={self.user_id!r}>"


class ConversationMessage(Base):
    """Single message turn inside a user's conversation thread."""

    __tablename__ = "conversation_messages"
    __table_args__ = (
        CheckConstraint(
            "role IN ('user', 'assistant', 'tool', 'system')",
            name="ck_conv_messages_role",
        ),
        Index("ix_conv_messages_conv_created", "conversation_id", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    conversation_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("conversations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    # Safe, secret-free tool execution traces & guardrail outcomes for UI display.
    tool_traces: Mapped[list[dict[str, Any]] | None] = mapped_column(
        JSON, nullable=True
    )
    guardrail_events: Mapped[list[dict[str, Any]] | None] = mapped_column(
        JSON, nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=_utc_now
    )

    conversation: Mapped[Conversation] = relationship(
        "Conversation", back_populates="messages"
    )

    def __repr__(self) -> str:
        return (
            f"<ConversationMessage id={self.id} "
            f"conv={self.conversation_id!r} role={self.role!r}>"
        )
