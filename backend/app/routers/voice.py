"""Authenticated WebSocket router for Twiggy Genie Live Voice Conversation Mode.

Architecture note:
The configured Gemini API key currently exposes generateContent models only
(zero models expose bidiGenerateContent / Gemini Live native audio).
This WebSocket therefore provides a secure, persistent, authenticated real-time
transport connecting the full-screen browser voice interface (SpeechRecognition +
SpeechSynthesis) directly to the EXISTING LangGraph + Gemini + MCP + guardrails
agent. The Gemini API key NEVER leaves the backend, and every order still
requires explicit user confirmation and backend food-safety validation.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from typing import Any

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect
from sqlalchemy.orm import Session

from app.agent import memory
from app.agent.graph import run_genie_agent
from app.database import get_db
from app.models import Conversation, User
from app.schemas.agent import LatencyBreakdown
from app.services.auth import get_user_from_bearer_token

logger = logging.getLogger("twiggy_genie.voice")

router = APIRouter(tags=["voice"])


def _resolve_db_session() -> tuple[Session, Any]:
    """Open a DB session honoring FastAPI dependency overrides (e.g., pytest temp DB)."""
    from app.main import app  # local import avoids circular dependency

    dep = app.dependency_overrides.get(get_db, get_db)
    gen = dep()
    db = next(gen)
    return db, gen


def _close_db_session(gen: Any) -> None:
    try:
        next(gen)
    except StopIteration:
        pass
    except Exception:
        pass


def _authenticate_token(token: str) -> tuple[User, Session, Any] | tuple[None, None, None]:
    if not token or not token.strip():
        return None, None, None
    db, gen = _resolve_db_session()
    try:
        user = get_user_from_bearer_token(token.strip(), db)
        return user, db, gen
    except HTTPException:
        _close_db_session(gen)
        return None, None, None
    except Exception:
        _close_db_session(gen)
        return None, None, None


_VOICE_TRANSCRIPT_FIXES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\b(chaatt|chatt)\b", re.IGNORECASE), "chaat"),
    (re.compile(r"\b(idly|idle|idlee)\b", re.IGNORECASE), "idli"),
    (re.compile(r"\b(biriyani|briyani|biriyaani|biriani)\b", re.IGNORECASE), "biryani"),
    (re.compile(r"\b(dosai|dhosa|dhosai)\b", re.IGNORECASE), "dosa"),
    (re.compile(r"\b(paani\s+puri|pani\s+poori|golgappa|golgappe|puchka|phuchka)\b", re.IGNORECASE), "pani puri"),
    (re.compile(r"\b(paneer\s+tika|panir\s+tikka|panner\s+tikka)\b", re.IGNORECASE), "paneer tikka"),
    (re.compile(r"\b(sambhar|sambarr)\b", re.IGNORECASE), "sambar"),
    (re.compile(r"\b(bangalore)\b", re.IGNORECASE), "Bengaluru"),
    (re.compile(r"\b(bombay)\b", re.IGNORECASE), "Mumbai"),
    (re.compile(r"\b(madras)\b", re.IGNORECASE), "Chennai"),
]


def normalize_voice_transcript(text: str) -> str:
    """Normalize common speech-to-text transcription errors for Indian dishes & cities."""
    normalized = (text or "").strip()
    for pat, repl in _VOICE_TRANSCRIPT_FIXES:
        normalized = pat.sub(repl, normalized)
    return normalized


def _run_voice_turn_sync(
    *,
    token: str,
    user_id: str,
    message: str,
    conversation_id: str | None,
) -> dict[str, Any]:
    """Run one authenticated LangGraph + MCP turn on a worker thread with a fresh DB session."""
    t_req = time.perf_counter()
    db, gen = _resolve_db_session()
    try:
        user = get_user_from_bearer_token(token, db)
        if user.id != user_id:
            raise HTTPException(status_code=403, detail="User mismatch on voice session.")

        clean_message = normalize_voice_transcript(message)
        conv: Conversation = memory.get_or_create_conversation(
            db=db,
            user=user,
            conversation_id=conversation_id,
            first_message=clean_message,
        )
        recent, context_summary = memory.load_bounded_history(conv)
        memory_state = dict(conv.state_json or {})

        result = run_genie_agent(
            db=db,
            user=user,
            bearer_token=token,
            conversation_id=conv.id,
            user_message=clean_message,
            recent_messages=recent,
            context_summary=context_summary,
            memory_state=memory_state,
            voice_mode=True,
        )

        reply = result.get("assistant_reply") or "How can I help with your food order?"
        tool_traces = result.get("tool_traces") or []
        guardrail_events = result.get("guardrail_events") or []
        updated_mem = result.get("updated_memory_state") or {}

        t_db = time.perf_counter()
        memory.persist_turn(
            db=db,
            conv=conv,
            user_message=message,
            assistant_reply=reply,
            tool_traces=tool_traces,
            guardrail_events=guardrail_events,
            updated_memory_state=updated_mem,
        )
        db_persist_ms = round((time.perf_counter() - t_db) * 1000.0, 2)
        total_ms = round((time.perf_counter() - t_req) * 1000.0, 2)

        timing = result.get("timing_ms") or {}
        latency = LatencyBreakdown(
            total_ms=total_ms,
            intent_llm_ms=float(timing.get("intent_llm_ms") or 0.0),
            mcp_tools_ms=float(timing.get("mcp_tools_ms") or 0.0),
            reply_llm_ms=float(timing.get("reply_llm_ms") or 0.0),
            orchestration_ms=float(timing.get("orchestration_ms") or 0.0),
            db_persist_ms=db_persist_ms,
            gemini_calls=int(result.get("gemini_calls_made") or 0),
            reply_polish_skipped=bool(result.get("reply_polish_skipped", True)),
        )

        logger.info(
            "voice.ws.turn intent=%s engine=%s total_ms=%.1f mcp_ms=%.1f",
            result.get("intent", "unknown"),
            result.get("engine_used", "unknown"),
            total_ms,
            latency.mcp_tools_ms,
        )

        return {
            "type": "response",
            "conversation_id": conv.id,
            "reply": reply,
            "intent": result.get("intent") or "unknown",
            "engine_used": result.get("engine_used") or "deterministic_fallback",
            "fallback_reason": result.get("fallback_reason"),
            "needs_clarification": bool(result.get("needs_clarification")),
            "tool_traces": tool_traces,
            "guardrail_events": guardrail_events,
            "cart": result.get("cart_snapshot"),
            "order_preview": result.get("order_preview"),
            "order": result.get("order_result"),
            "restaurants": result.get("restaurant_cards") or [],
            "dishes": result.get("dish_cards") or [],
            "order_options": result.get("order_options") or [],
            "active_restaurant_id": updated_mem.get("active_restaurant_id"),
            "awaiting_confirmation": bool(updated_mem.get("pending_confirmation_id")),
            "awaiting_high_value_confirmation": (
                updated_mem.get("awaiting_confirmation_stage") == "high_value_final"
            ),
            "latency": latency.model_dump(),
        }
    finally:
        _close_db_session(gen)


@router.websocket("/api/voice/ws")
async def voice_websocket(websocket: WebSocket) -> None:
    """Authenticated WebSocket connecting Live Voice Mode to the LangGraph + MCP agent."""
    await websocket.accept()

    # Authenticate via query parameter `?token=...` OR first JSON auth frame `{"type":"auth","token":"..."}`
    token = (websocket.query_params.get("token") or "").strip()
    if not token:
        try:
            first_frame = await asyncio.wait_for(websocket.receive_json(), timeout=10.0)
        except Exception:
            await websocket.send_json({"type": "error", "detail": "Authentication frame required."})
            await websocket.close(code=4401)
            return
        if isinstance(first_frame, dict) and first_frame.get("type") == "auth":
            token = str(first_frame.get("token") or "").strip()
        else:
            await websocket.send_json({"type": "error", "detail": "First message must authenticate."})
            await websocket.close(code=4401)
            return

    user, _db, gen = _authenticate_token(token)
    if user is None:
        await websocket.send_json({"type": "error", "detail": "Invalid or expired Bearer token."})
        await websocket.close(code=4401)
        return

    user_id = user.id
    first_name = (user.name or "there").strip().split()[0]
    _close_db_session(gen)

    active_conv_id = (websocket.query_params.get("conversation_id") or "").strip() or None
    greeting = f"Hi {first_name}! I'm Twiggy Genie. What would you like to eat today?"

    await websocket.send_json(
        {
            "type": "ready",
            "transport": "websocket",
            "native_audio": False,
            "voice_engine": "browser_stt_tts_over_langgraph_ws",
            "greeting": greeting,
            "conversation_id": active_conv_id,
        }
    )

    try:
        while True:
            payload = await websocket.receive_json()
            if not isinstance(payload, dict):
                continue

            msg_type = payload.get("type")
            if msg_type == "ping":
                await websocket.send_json({"type": "pong"})
                continue
            if msg_type == "end":
                await websocket.send_json({"type": "ended"})
                await websocket.close(code=1000)
                return
            if msg_type != "utterance":
                await websocket.send_json(
                    {"type": "error", "detail": f"Unsupported frame type: {msg_type}"}
                )
                continue

            text = str(payload.get("text") or "").strip()
            if not text:
                continue
            if len(text) > 2000:
                await websocket.send_json(
                    {"type": "error", "detail": "Utterance is too long (max 2000 characters)."}
                )
                continue

            conv_override = payload.get("conversation_id")
            if isinstance(conv_override, str) and conv_override.strip():
                active_conv_id = conv_override.strip()

            await websocket.send_json({"type": "status", "status": "processing"})

            try:
                response_payload = await asyncio.to_thread(
                    _run_voice_turn_sync,
                    token=token,
                    user_id=user_id,
                    message=text,
                    conversation_id=active_conv_id,
                )
                active_conv_id = response_payload["conversation_id"]
                await websocket.send_json(response_payload)
            except HTTPException as exc:
                if exc.status_code == 401:
                    await websocket.send_json(
                        {"type": "error", "detail": "Session expired. Please log in again."}
                    )
                    await websocket.close(code=4401)
                    return
                await websocket.send_json({"type": "error", "detail": str(exc.detail)})
            except Exception:
                logger.exception("voice.ws.turn_error")
                await websocket.send_json(
                    {"type": "error", "detail": "Could not process voice request right now."}
                )
    except WebSocketDisconnect:
        return
    except Exception:
        logger.debug("voice.ws.closed_with_exception")
        return
