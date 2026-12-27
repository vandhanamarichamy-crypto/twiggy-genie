"""Structured LangGraph state definition for Twiggy Genie."""

from __future__ import annotations

from typing import Any, TypedDict


class GenieState(TypedDict, total=False):
    """State passed across all nodes of the Twiggy Genie LangGraph workflow."""

    # Request identity & context (bearer_token is NEVER logged or persisted)
    user_id: str
    user_profile: dict[str, Any]
    bearer_token: str
    conversation_id: str
    user_message: str

    # Bounded conversation history & structured thread memory
    recent_messages: list[dict[str, str]]
    context_summary: str | None
    memory_state: dict[str, Any]

    # Intent understanding & routing
    intent: str
    extracted_params: dict[str, Any]
    needs_clarification: bool
    clarification_question: str | None
    engine_used: str  # "gemini" | "deterministic_fallback"
    fallback_reason: str | None

    # Execution & transparency
    tool_traces: list[dict[str, Any]]
    guardrail_events: list[dict[str, Any]]
    tool_outputs: dict[str, Any]

    # Structured artifacts returned to the frontend UI
    cart_snapshot: dict[str, Any] | None
    order_preview: dict[str, Any] | None
    order_result: dict[str, Any] | None
    restaurant_cards: list[dict[str, Any]]
    dish_cards: list[dict[str, Any]]
    order_options: list[dict[str, Any]]

    # Performance & latency telemetry (milliseconds, no secrets)
    timing_ms: dict[str, float]
    gemini_calls_made: int
    reply_polish_skipped: bool
    voice_mode: bool

    # Final outputs
    assistant_reply: str
    updated_memory_state: dict[str, Any]
