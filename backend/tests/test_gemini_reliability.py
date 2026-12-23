"""
Unit tests for Gemini structured output validation, categorized fallback reasons,
secret redaction in API error formatting, and evaluation report rendering.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.agent import gemini as gemini_mod

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from evaluation import run_eval  # noqa: E402


def test_parse_valid_json_string_and_block_list() -> None:
    payload = {
        "intent": "search_restaurants",
        "city": "Bengaluru",
        "cuisine": "South Indian",
        "query": None,
    }
    parsed, reason = gemini_mod.parse_and_validate_intent(json.dumps(payload))
    assert reason is None
    assert parsed is not None
    assert parsed["intent"] == "search_restaurants"
    assert parsed["city"] == "Bengaluru"
    assert parsed["cuisine"] == "South Indian"

    # Gemini 3.5 list-of-blocks response format (strips signature metadata cleanly)
    blocks = [
        {
            "type": "text",
            "text": json.dumps({"intent": "add_to_cart", "dish_id": "D0001", "quantity": 2}),
            "extras": {"signature": "opaque-sig"},
        }
    ]
    parsed_blocks, reason_blocks = gemini_mod.parse_and_validate_intent(blocks)
    assert reason_blocks is None
    assert parsed_blocks is not None
    assert parsed_blocks["intent"] == "add_to_cart"
    assert parsed_blocks["dish_id"] == "D0001"
    assert parsed_blocks["quantity"] == 2


def test_parse_malformed_json_returns_categorized_reason() -> None:
    for bad in ("", "not json at all", '{"intent": "get_menu", broken', "[]"):
        parsed, reason = gemini_mod.parse_and_validate_intent(bad)
        assert parsed is None
        assert reason is not None
        assert reason.startswith("parse_error:malformed_json")


def test_parse_invalid_intent_name_rejected() -> None:
    bad = json.dumps({"intent": "auto_buy_everything", "dish_id": "D0001"})
    parsed, reason = gemini_mod.parse_and_validate_intent(bad)
    assert parsed is None
    assert reason is not None
    assert reason.startswith("parse_error:invalid_intent")
    assert "auto_buy_everything" in reason


def test_parse_schema_type_error_rejected() -> None:
    bad = json.dumps({"intent": "add_to_cart", "dish_id": "D0001", "quantity": "two"})
    parsed, reason = gemini_mod.parse_and_validate_intent(bad)
    assert parsed is None
    assert reason is not None
    assert reason.startswith("parse_error:schema_validation_error")


def test_format_gemini_api_error_captures_status_and_redacts_secret() -> None:
    class Fake503Error(Exception):
        status_code = 503

    err_503 = Fake503Error("Service Unavailable (key=SUPER_SECRET_KEY_123)")
    formatted_503 = gemini_mod.format_gemini_api_error(
        err_503, secret_to_redact="SUPER_SECRET_KEY_123"
    )
    assert "api_error:http_503" in formatted_503
    assert "SUPER_SECRET_KEY_123" not in formatted_503

    err_429 = RuntimeError("429 RESOURCE_EXHAUSTED quota hit")
    formatted_429 = gemini_mod.format_gemini_api_error(err_429)
    assert "api_error:http_429" in formatted_429

    err_timeout = TimeoutError("Read timed out after 25s")
    formatted_timeout = gemini_mod.format_gemini_api_error(err_timeout)
    assert "api_error:timeout" in formatted_timeout


def test_classify_intent_falls_back_cleanly_on_invalid_and_503(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(gemini_mod, "is_gemini_configured", lambda: True)

    class BadIntentLLM:
        def invoke(self, _messages):
            return SimpleNamespace(content=json.dumps({"intent": "invented_intent"}))

    monkeypatch.setattr(gemini_mod, "_get_cached_llm", lambda **_kwargs: BadIntentLLM())
    res, reason = gemini_mod.classify_intent_with_gemini("hi", {}, [], {})
    assert res is None
    assert reason is not None and reason.startswith("parse_error:invalid_intent")

    class Error503LLM:
        def invoke(self, _messages):
            err = RuntimeError("503 UNAVAILABLE")
            err.status_code = 503  # type: ignore[attr-defined]
            raise err

    monkeypatch.setattr(gemini_mod, "_get_cached_llm", lambda **_kwargs: Error503LLM())
    res2, reason2 = gemini_mod.classify_intent_with_gemini("hi", {}, [], {})
    assert res2 is None
    assert reason2 is not None and "api_error:http_503" in reason2


def test_eval_report_markdown_includes_per_intent_fallback_and_fresh_note() -> None:
    note = run_eval._build_token_cost_note(
        Counter({"gemini": 38, "deterministic_fallback": 2}),
        Counter({"api_error:http_503 (GoogleAPIError) — Gemini API returned HTTP 503": 2}),
    )
    assert "403 CONSUMER_SUSPENDED" not in note
    assert "38 intent(s) executed via live Gemini" in note

    sample_report = {
        "generated_at_utc": "2026-12-23T16:00:00+00:00",
        "environment": "test",
        "dataset": {
            "restaurants_seeded": 120,
            "dishes_seeded": 3000,
            "total_intents": 2,
            "unique_intent_texts": 2,
            "repeated_intent_instances": 0,
        },
        "metrics": {
            "total_intents": 2,
            "passed": 2,
            "failed": 0,
            "skipped": 0,
            "task_success_rate_percent": 100.0,
            "guardrail_violations": 0,
            "avg_mcp_tool_calls": 1.0,
            "avg_commerce_api_calls": 0.0,
            "avg_latency_ms": 1200.0,
            "p95_latency_ms": 1400.0,
            "min_latency_ms": 1000.0,
            "max_latency_ms": 1400.0,
            "engine_usage": {"gemini": 1, "deterministic_fallback": 1},
            "fallback_reasons": {"api_error:http_503 (GoogleAPIError) — Gemini API returned HTTP 503": 1},
            "token_cost_note": note,
        },
        "results": [
            {
                "id": 1,
                "status": "passed",
                "engine_used": "gemini",
                "fallback_reason": None,
                "intent_classified": "search_restaurants",
                "tools": ["search_restaurants"],
                "latency_ms": 1000.0,
                "text": "find veg food",
                "failures": [],
                "guardrail_violations": [],
            },
            {
                "id": 2,
                "status": "passed",
                "engine_used": "deterministic_fallback",
                "fallback_reason": "api_error:http_503 (GoogleAPIError) — Gemini API returned HTTP 503",
                "intent_classified": "clarify",
                "tools": [],
                "latency_ms": 1400.0,
                "text": "something nice",
                "failures": [],
                "guardrail_violations": [],
            },
        ],
    }
    md = run_eval._render_markdown(sample_report)
    assert "| ID | Status | Engine | Fallback Reason | Intent |" in md
    assert "api_error:http_503" in md
    assert "403 CONSUMER_SUSPENDED" not in md
