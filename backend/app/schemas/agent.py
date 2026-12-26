"""Pydantic schemas for AI chat, tool traces, and conversation memory."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ToolTraceItem(BaseModel):
    tool: str
    via: str = Field(description="'mcp' for the 8 official MCP tools, 'commerce_api' for non-MCP cart edits")
    arguments: dict[str, Any] = Field(default_factory=dict)
    status: str  # "success" | "error" | "blocked"
    duration_ms: float = 0.0
    summary: str = ""
    error: str | None = None


class GuardrailEventItem(BaseModel):
    check: str
    status: str  # "passed" | "blocked" | "warning" | "info"
    detail: str


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    conversation_id: str | None = Field(default=None, max_length=64)


class LatencyBreakdown(BaseModel):
    total_ms: float = 0.0
    intent_llm_ms: float = 0.0
    mcp_tools_ms: float = 0.0
    reply_llm_ms: float = 0.0
    orchestration_ms: float = 0.0
    db_persist_ms: float = 0.0
    gemini_calls: int = 0
    reply_polish_skipped: bool = True


class ChatResponse(BaseModel):
    conversation_id: str
    reply: str
    intent: str
    engine_used: str  # "gemini" | "deterministic_fallback"
    fallback_reason: str | None = None
    needs_clarification: bool = False
    tool_traces: list[ToolTraceItem] = Field(default_factory=list)
    guardrail_events: list[GuardrailEventItem] = Field(default_factory=list)
    cart: dict[str, Any] | None = None
    order_preview: dict[str, Any] | None = None
    order: dict[str, Any] | None = None
    restaurants: list[dict[str, Any]] = Field(default_factory=list)
    dishes: list[dict[str, Any]] = Field(default_factory=list)
    order_options: list[dict[str, Any]] = Field(default_factory=list)
    active_restaurant_id: str | None = None
    awaiting_confirmation: bool = False
    awaiting_high_value_confirmation: bool = False
    latency: LatencyBreakdown = Field(default_factory=LatencyBreakdown)


class CreateConversationRequest(BaseModel):
    title: str | None = Field(default=None, max_length=200)


class ConversationMessageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    role: str
    content: str
    tool_traces: list[dict[str, Any]] | None = None
    guardrail_events: list[dict[str, Any]] | None = None
    created_at: datetime


class ConversationSummaryResponse(BaseModel):
    id: str
    title: str
    active_restaurant_id: str | None = None
    context_summary: str | None = None
    message_count: int = 0
    created_at: datetime
    updated_at: datetime


class ConversationListResponse(BaseModel):
    total: int
    conversations: list[ConversationSummaryResponse]


class ConversationDetailResponse(BaseModel):
    id: str
    title: str
    active_restaurant_id: str | None = None
    context_summary: str | None = None
    state_json: dict[str, Any] = Field(default_factory=dict)
    messages: list[ConversationMessageResponse] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime
