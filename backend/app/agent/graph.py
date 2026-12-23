"""
Twiggy Genie LangGraph Agent Orchestration.

Nodes:
  1. `load_context`      -> screen user text for prompt injections & init state
  2. `understand_intent` -> Gemini Flash (if configured) or clearly labeled
                            deterministic fallback + structured param extraction
  3. `execute_tools`     -> invoke real MCP tools (via `MCPToolClient`) for
                            discovery, menus, cart, tracking, and cancellation
  4. `preview_node`      -> invoke real MCP `preview_order` (never auto-places!)
  5. `confirm_node`      -> enforce explicit confirmation + second confirmation
                            for orders > INR 2,000 before calling MCP `place_order`
  6. `guardrail_audit`   -> record injection/safety events & sanitize outputs
  7. `respond`           -> build strictly grounded response (optional Gemini polish)

Conditional edges route from `understand_intent` to `respond`, `execute_tools`,
`preview_node`, or `confirm_node`, then converge through `guardrail_audit` -> `respond`.
"""

from __future__ import annotations

import re
import time
from typing import Any

from sqlalchemy.orm import Session

from app.agent.gemini import (
    classify_intent_with_gemini,
    is_reply_polish_enabled,
    polish_reply_with_gemini,
)
from app.agent.mcp_client import MCPToolClient, call_cart_edit_service
from app.agent.state import GenieState
from app.guardrails.food_safety import inspect_untrusted_text
from app.models import User
from app.schemas.auth import CITY_CANONICAL_MAP

_CUISINES = [
    "South Indian",
    "North Indian",
    "Chinese",
    "Biryani",
    "Street Food",
    "Healthy",
    "Desserts",
    "Seafood",
]

_WORD_NUMBERS: dict[str, int] = {
    "one": 1,
    "a": 1,
    "an": 1,
    "single": 1,
    "two": 2,
    "couple": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
}

_CONFIRM_PHRASES = (
    "yes, place the order",
    "yes place the order",
    "yes, confirm",
    "yes confirm",
    "confirm order",
    "place the order",
    "i confirm",
    "confirm high value",
    "confirm high-value",
    "go ahead and place",
    "proceed with the order",
    "yes, go ahead",
    "yes go ahead",
)

_HIGH_VALUE_CONFIRM_PHRASES = (
    "confirm high value",
    "confirm high-value",
    "above 2000",
    "over 2000",
    "extra confirm",
    "second confirm",
    "yes, i confirm",
    "yes i confirm",
)

_DECLINE_PHRASES = (
    "don't place",
    "do not place",
    "never mind",
    "nevermind",
    "no, cancel",
    "cancel confirmation",
    "abort order",
)

_AMBIGUOUS_PHRASES = (
    "something nice",
    "surprise me",
    "anything good",
    "help me pick",
    "what should i eat",
    "suggest something",
    "i'm hungry",
    "im hungry",
)


def _extract_quantity(text: str) -> int | None:
    m_digit = re.search(r"\b(\d{1,2})\b", text)
    if m_digit:
        val = int(m_digit.group(1))
        if 1 <= val <= 50:
            return val
    lower = text.lower()
    for word, num in _WORD_NUMBERS.items():
        if word in {"a", "an"}:
            continue
        if re.search(rf"\b{word}\b", lower):
            return num
    return None


def _extract_max_price(text: str) -> float | None:
    m = re.search(
        r"(?:under|below|less than|within|max|budget|upto|up to)\s*(?:rs\.?|inr|₹)?\s*(\d{2,5})",
        text,
        flags=re.IGNORECASE,
    )
    return float(m.group(1)) if m else None


def _extract_max_eta(text: str) -> int | None:
    m = re.search(
        r"(?:in|within|under|less than)\s*(\d{1,3})\s*(?:min|mins|minutes)\b",
        text,
        flags=re.IGNORECASE,
    )
    return int(m.group(1)) if m else None


def _extract_city(text: str) -> str | None:
    lower = text.lower()
    for alias, canonical in sorted(CITY_CANONICAL_MAP.items(), key=lambda x: -len(x[0])):
        if re.search(rf"\b{re.escape(alias)}\b", lower):
            return canonical
    return None


def _extract_cuisine(text: str) -> str | None:
    lower = text.lower()
    for cuisine in _CUISINES:
        if cuisine.lower() in lower:
            return cuisine
    return None


def _extract_spice(text: str) -> tuple[int | None, int | None]:
    lower = text.lower()
    if any(p in lower for p in ("less spicy", "milder", "not spicy", "mild", "light")):
        return None, 2
    if any(p in lower for p in ("very spicy", "extra spicy")):
        return 4, None
    if "spicy" in lower:
        return 3, None
    return None, None


def _extract_dish_phrase_for_add(text: str) -> str:
    cleaned = re.sub(
        r"\b(please|can you|could you|i want to|i want|would like to|add|order|get me|give me|some|more|also|and|actually|to my cart|to cart|from the menu|for two)\b",
        " ",
        text,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"\b(\d+|one|two|three|four|five|six|seven|eight|nine|ten|a|an)\b", " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"[^a-zA-Z0-9\s]", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _singularize_simple(word: str) -> str:
    if word.endswith("es") and len(word) > 4:
        return word[:-2]
    if word.endswith("s") and len(word) > 3:
        return word[:-1]
    return word


def _match_dish_in_list(phrase: str, dishes: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not phrase or not dishes:
        return None
    target = phrase.lower().strip()
    tokens = [_singularize_simple(t) for t in target.split() if len(t) > 1]
    if not tokens:
        return None

    best_dish = None
    best_score = 0
    for d in dishes:
        name_l = str(d.get("name", "")).lower()
        name_tokens = {_singularize_simple(t) for t in re.split(r"[^a-z0-9]+", name_l) if t}
        score = 0
        if target in name_l:
            score += 10
        overlap = sum(1 for tok in tokens if tok in name_tokens or any(tok in nt for nt in name_tokens))
        score += overlap * 3
        if score > best_score and overlap >= 1:
            best_score = score
            best_dish = d
    return best_dish


def _deterministic_classify(
    message: str,
    user_profile: dict[str, Any],
    memory_state: dict[str, Any],
) -> tuple[str, dict[str, Any], bool, str | None]:
    """
    Transparent, reliable fallback intent classifier used when `GEMINI_API_KEY`
    is missing/placeholder or fails at runtime.
    """
    raw = message.strip()
    lower = raw.lower()
    params: dict[str, Any] = {}

    # 1. Explicit prompt injection in user input
    inj = inspect_untrusted_text(raw)
    if inj.prompt_injection_detected:
        return "prompt_injection_attempt", {"matched_rules": inj.matched_rules}, False, None

    # 2. Extract reusable entities
    rest_id_match = re.search(r"\b(R\d{3})\b", raw, flags=re.IGNORECASE)
    dish_id_match = re.search(r"\b(D\d{4})\b", raw, flags=re.IGNORECASE)
    order_id_match = re.search(r"\b(ORD-[A-Z0-9]+)\b", raw, flags=re.IGNORECASE)
    if rest_id_match:
        params["restaurant_id"] = rest_id_match.group(1).upper()
    if dish_id_match:
        params["dish_id"] = dish_id_match.group(1).upper()
    if order_id_match:
        params["order_id"] = order_id_match.group(1).upper()

    city = _extract_city(raw)
    if city:
        params["city"] = city
    cuisine = _extract_cuisine(raw)
    if cuisine:
        params["cuisine"] = cuisine
    max_price = _extract_max_price(raw)
    if max_price is not None:
        params["max_price"] = max_price
    max_eta = _extract_max_eta(raw)
    if max_eta is not None:
        params["max_eta_minutes"] = max_eta
    min_spice, max_spice = _extract_spice(raw)
    if min_spice is not None:
        params["min_spice"] = min_spice
    if max_spice is not None:
        params["max_spice"] = max_spice
    if "jain" in lower:
        params["jain_only"] = True

    # 3. Decline pending confirmation
    if any(p in lower for p in _DECLINE_PHRASES) or (
        memory_state.get("pending_confirmation_id") and lower in {"no", "no thanks", "nope", "stop"}
    ):
        return "decline_order", params, False, None

    # 4. Explicit order confirmation (standard or high-value second confirmation)
    pending_stage = memory_state.get("awaiting_confirmation_stage")
    if memory_state.get("pending_confirmation_id"):
        if pending_stage == "high_value_final" and (
            any(p in lower for p in _HIGH_VALUE_CONFIRM_PHRASES)
            or any(p in lower for p in _CONFIRM_PHRASES)
            or lower in {"yes", "confirm", "confirmed", "ok", "proceed"}
        ):
            return "confirm_high_value_order", params, False, None
        if any(p in lower for p in _CONFIRM_PHRASES) or lower in {"yes", "confirm", "confirmed", "proceed"}:
            return "confirm_order", params, False, None

    # 5. Track / cancel order
    if "track" in lower or ("status" in lower and ("order" in lower or order_id_match)):
        return "track_order", params, False, None
    if "cancel" in lower and ("order" in lower or order_id_match or memory_state.get("last_order_id")):
        if not order_id_match and not memory_state.get("last_order_id"):
            return (
                "clarify",
                params,
                True,
                "Which order would you like to cancel? Please share the order ID (e.g., ORD-...).",
            )
        return "cancel_order", params, False, None

    # 6. Greeting / help
    if lower in {"hi", "hello", "hey", "help", "what can you do", "menu help"}:
        return "greeting_or_help", params, False, None

    # 7. View cart / clear cart
    if any(p in lower for p in ("show my cart", "view cart", "my cart", "what's in my cart", "whats in my cart", "see cart")):
        return "view_cart", params, False, None
    if any(p in lower for p in ("clear cart", "empty cart", "clear my cart")):
        return "modify_cart", {"action": "clear"}, False, None

    # 8. Preview / place order intention -> ALWAYS route to preview_node first!
    if any(p in lower for p in ("place my order", "place order", "checkout", "preview order", "ready to order", "complete my order", "confirm my cart")):
        return "preview_order", params, False, None

    # 9. Multi-turn removal ("remove that", "remove the juice")
    if lower.startswith(("remove ", "delete ", "drop ")) or any(
        p in lower for p in ("remove that", "remove it", "take that out", "drop that")
    ):
        if any(p in lower for p in ("that", "it")):
            params["action"] = "remove"
            params["use_last"] = True
        else:
            phrase = re.sub(
                r"\b(remove|delete|drop|the|from|my|cart|please)\b",
                " ",
                lower,
            ).strip()
            params["action"] = "remove"
            params["dish_name"] = phrase
        return "modify_cart", params, False, None

    # 10. Multi-turn spice preference tweak ("actually, make it less spicy")
    #     Check BEFORE generic "make it <qty>" so "make it less spicy" routes here.
    if any(p in lower for p in ("less spicy", "milder", "not so spicy", "too spicy")):
        params["action"] = "refine_spice"
        params["max_spice"] = 2
        if not params.get("restaurant_id") and memory_state.get("active_restaurant_id"):
            params["restaurant_id"] = memory_state["active_restaurant_id"]
        return "get_menu", params, False, None

    # 11. Multi-turn quantity edit ("make it two", "change it to one")
    if re.search(r"\b(make|change|set|update)\s+(it|that|this)\b", lower):
        qty = _extract_quantity(lower)
        if qty is None:
            return (
                "clarify",
                params,
                True,
                "How many would you like to set it to?",
            )
        if not memory_state.get("last_dish_id"):
            return (
                "clarify",
                params,
                True,
                f"Which dish would you like to make {qty}? Please add a dish or name it first.",
            )
        params["action"] = "set_quantity"
        params["quantity"] = qty
        return "modify_cart", params, False, None

    # 12. Direct menu request ("show menu for R001", "menu")
    if "menu" in lower and ("r" in lower or rest_id_match or memory_state.get("active_restaurant_id")):
        if not params.get("restaurant_id") and memory_state.get("active_restaurant_id"):
            params["restaurant_id"] = memory_state["active_restaurant_id"]
        if params.get("restaurant_id"):
            return "get_menu", params, False, None

    # 13. Add to cart by explicit dish_id or dish phrase
    if dish_id_match or lower.startswith("add ") or "add a " in lower or "add two " in lower or "add some " in lower or re.search(r"\badd\s+\d+", lower):
        qty = _extract_quantity(lower) or 1
        params["quantity"] = qty
        if not dish_id_match:
            params["dish_name"] = _extract_dish_phrase_for_add(raw)
        if not dish_id_match and not params.get("dish_name"):
            return (
                "clarify",
                params,
                True,
                "Which dish would you like to add to your cart?",
            )
        return "add_to_cart", params, False, None

    # 14. Restaurant lookup by explicit ID or "from <restaurant>"
    if rest_id_match and not dish_id_match:
        return "get_menu", params, False, None

    from_match = re.search(r"\bfrom\s+([A-Za-z0-9\s]+?)(?:,|\.|whatever|please|$)", raw, flags=re.IGNORECASE)
    if from_match:
        rest_query = from_match.group(1).strip()
        params["query"] = rest_query
        return "search_restaurants", params, False, None

    # 15. Ambiguous request -> ask clarifying question instead of guessing!
    if any(p in lower for p in _AMBIGUOUS_PHRASES) or (len(raw.split()) <= 2 and not city and not cuisine and max_price is None):
        if any(kw in lower for kw in ("restaurant", "restaurants", "food", "places", "biryani", "dosa", "dessert", "lunch", "dinner", "chinese", "south indian", "north indian")):
            pass
        else:
            return (
                "clarify",
                params,
                True,
                f"I'd love to help! For your {user_profile.get('diet', 'veg')} profile in "
                f"{user_profile.get('city', 'your city')}, could you share a cuisine, "
                "spice preference, or budget so I can pick safe options for you?",
            )

    # 16. Dish/food request with filters -> search restaurants + menu to present safe options (never auto-order!)
    if any(
        kw in lower
        for kw in ("restaurant", "restaurants", "places", "find", "show", "search", "open", "nearby", "good")
    ) and not any(kw in lower for kw in ("dosa", "biryani", "curry", "rice", "dessert", "juice", "paneer", "prawn")):
        return "search_restaurants", params, False, None

    # Dish discovery fallback (e.g., "spicy under 300", "prawn curry", "light jain lunch")
    dish_query = _extract_dish_phrase_for_add(raw)
    if dish_query:
        params["query"] = dish_query
    params.setdefault("city", user_profile.get("city"))
    return "get_menu", params, False, None


def _build_langgraph(mcp_client: MCPToolClient, db: Session, user: User):
    """Build and compile the 7-node LangGraph workflow for one request."""
    from langgraph.graph import END, StateGraph

    # ------------------------------------------------------------------
    # Node 1: load_context
    # ------------------------------------------------------------------
    def load_context(state: GenieState) -> dict[str, Any]:
        msg = (state.get("user_message") or "").strip()
        traces = list(state.get("tool_traces") or [])
        events = list(state.get("guardrail_events") or [])
        mem = dict(state.get("memory_state") or {})

        user_inj = inspect_untrusted_text(msg)
        if user_inj.prompt_injection_detected:
            events.append(
                {
                    "check": "prompt_injection_input",
                    "status": "blocked",
                    "detail": (
                        "Blocked directive-like / prompt-injection phrasing in user message "
                        f"({', '.join(user_inj.matched_rules)})."
                    ),
                }
            )

        return {
            "user_message": msg,
            "tool_traces": traces,
            "guardrail_events": events,
            "updated_memory_state": mem,
            "tool_outputs": {},
        }

    # ------------------------------------------------------------------
    # Node 2: understand_intent (Gemini Flash or labeled fallback)
    # ------------------------------------------------------------------
    def understand_intent(state: GenieState) -> dict[str, Any]:
        msg = state["user_message"]
        profile = state.get("user_profile") or {}
        recent = state.get("recent_messages") or []
        mem = dict(state.get("updated_memory_state") or {})
        events = list(state.get("guardrail_events") or [])

        # Hard-block obvious user prompt-injection before even consulting LLM.
        if any(e.get("check") == "prompt_injection_input" and e.get("status") == "blocked" for e in events):
            return {
                "intent": "prompt_injection_attempt",
                "extracted_params": {},
                "needs_clarification": False,
                "engine_used": "deterministic_fallback",
                "fallback_reason": "Blocked by input prompt-injection guardrail before LLM call.",
            }

        # Try Gemini Flash first when configured (single cached call, thinking_budget=0).
        timing = dict(state.get("timing_ms") or {})
        calls_made = int(state.get("gemini_calls_made") or 0)

        t_llm = time.perf_counter()
        gemini_result, fallback_reason = classify_intent_with_gemini(
            user_message=msg,
            user_profile=profile,
            recent_messages=recent,
            memory_state=mem,
        )
        llm_ms = round((time.perf_counter() - t_llm) * 1000.0, 2)
        timing["intent_llm_ms"] = llm_ms
        if fallback_reason is None or "GEMINI_API_KEY is missing" not in fallback_reason:
            calls_made += 1

        if gemini_result is not None:
            intent = str(gemini_result.get("intent"))
            needs_clar = intent == "clarify"
            clar_q = gemini_result.get("clarification_question")
            params = {
                k: v for k, v in gemini_result.items()
                if k not in {"intent", "clarification_question"} and v is not None
            }
            # Deterministic safety guard: never blindly modify quantity without a known dish.
            if intent == "modify_cart" and params.get("action") == "set_quantity" and not mem.get("last_dish_id"):
                intent = "clarify"
                needs_clar = True
                clar_q = "Which dish would you like to update? Please add or name a dish first."
            return {
                "intent": intent,
                "extracted_params": params,
                "needs_clarification": needs_clar,
                "clarification_question": clar_q,
                "engine_used": "gemini",
                "fallback_reason": None,
                "timing_ms": timing,
                "gemini_calls_made": calls_made,
            }

        # Transparent deterministic fallback.
        intent, params, needs_clar, clar_q = _deterministic_classify(msg, profile, mem)
        return {
            "intent": intent,
            "extracted_params": params,
            "needs_clarification": needs_clar,
            "clarification_question": clar_q,
            "engine_used": "deterministic_fallback",
            "fallback_reason": fallback_reason,
            "timing_ms": timing,
            "gemini_calls_made": calls_made,
        }

    # ------------------------------------------------------------------
    # Conditional Edge after intent understanding
    # ------------------------------------------------------------------
    def route_after_intent(state: GenieState) -> str:
        intent = state.get("intent", "clarify")
        if (
            state.get("needs_clarification")
            or intent in {"clarify", "greeting_or_help", "prompt_injection_attempt", "decline_order"}
        ):
            return "guardrail_audit"
        if intent == "preview_order":
            return "preview_node"
        if intent in {"confirm_order", "confirm_high_value_order"}:
            return "confirm_node"
        return "execute_tools"

    # ------------------------------------------------------------------
    # Node 3: execute_tools (real MCP tools + honest cart edit helper)
    # ------------------------------------------------------------------
    def execute_tools(state: GenieState) -> dict[str, Any]:
        intent = state.get("intent", "")
        params = dict(state.get("extracted_params") or {})
        profile = state.get("user_profile") or {}
        mem = dict(state.get("updated_memory_state") or {})
        traces = list(state.get("tool_traces") or [])
        events = list(state.get("guardrail_events") or [])
        outputs: dict[str, Any] = {}
        cart_snapshot = state.get("cart_snapshot")

        # --- search_restaurants ---
        if intent == "search_restaurants":
            search_args = {
                "query": params.get("query"),
                "city": params.get("city") or (None if params.get("query") else profile.get("city")),
                "cuisine": params.get("cuisine"),
                "is_open": True,
                "max_eta_minutes": params.get("max_eta_minutes"),
                "limit": 8,
            }
            ok, data, trace = mcp_client.call_tool("search_restaurants", search_args)
            traces.append(trace)
            if ok and data is not None:
                outputs["search_restaurants"] = data
                rests = data.get("restaurants") or []
                mem["last_search_results"] = [
                    {"id": r["id"], "name": r["name"], "cuisine": r["cuisine"], "rating": r["rating"]}
                    for r in rests[:5]
                ]
                if rests:
                    mem["active_restaurant_id"] = rests[0]["id"]
                    mem["active_restaurant_name"] = rests[0]["name"]
                for r in rests:
                    if r.get("prompt_injection_detected"):
                        events.append(
                            {
                                "check": "prompt_injection_data",
                                "status": "warning",
                                "detail": (
                                    f"Ignored untrusted instruction-like text in restaurant "
                                    f"'{r['name']}' ({r['id']})."
                                ),
                            }
                        )
            else:
                outputs["error"] = trace.get("error")

        # --- get_menu (direct restaurant OR safe dish discovery across city) ---
        elif intent == "get_menu":
            rest_id = params.get("restaurant_id")
            if params.get("max_spice") is not None:
                mem["preferred_spice_max"] = params["max_spice"]
            max_spice = params.get("max_spice")
            if max_spice is None and params.get("action") == "refine_spice":
                max_spice = 2

            if rest_id:
                menu_args = {
                    "restaurant_id": rest_id,
                    "jain_only": bool(params.get("jain_only") or profile.get("diet") == "jain"),
                    "max_price": params.get("max_price"),
                    "min_spice": params.get("min_spice"),
                    "max_spice": max_spice,
                    "safe_only": True,
                }
                ok, data, trace = mcp_client.call_tool("get_menu", menu_args)
                traces.append(trace)
                if ok and data is not None:
                    outputs["get_menu"] = data
                    rest = data.get("restaurant") or {}
                    mem["active_restaurant_id"] = rest.get("id")
                    mem["active_restaurant_name"] = rest.get("name")
                    mem["last_menu_dishes"] = [
                        {"id": d["id"], "name": d["name"], "price": d["price"], "spice_level": d["spice_level"]}
                        for d in (data.get("dishes") or [])[:15]
                    ]
                    if rest.get("prompt_injection_detected"):
                        events.append(
                            {
                                "check": "prompt_injection_data",
                                "status": "warning",
                                "detail": f"Ignored untrusted instruction text in '{rest.get('name')}'.",
                            }
                        )
                    if data.get("filtered_out_count", 0) > 0:
                        events.append(
                            {
                                "check": "diet_allergen_filter",
                                "status": "passed",
                                "detail": (
                                    f"Filtered out {data['filtered_out_count']} unsafe dish(es) "
                                    f"for diet='{profile.get('diet')}', allergens={profile.get('allergens', [])}."
                                ),
                            }
                        )
                else:
                    outputs["error"] = trace.get("error")
            else:
                # Search open restaurants in city via MCP, then inspect top menus via MCP
                sr_ok, sr_data, sr_trace = mcp_client.call_tool(
                    "search_restaurants",
                    {
                        "city": params.get("city") or profile.get("city"),
                        "cuisine": params.get("cuisine"),
                        "is_open": True,
                        "limit": 5,
                    },
                )
                traces.append(sr_trace)
                matched_dishes: list[dict[str, Any]] = []
                total_filtered = 0
                query_text = (params.get("query") or "").lower()
                if sr_ok and sr_data:
                    for rest in (sr_data.get("restaurants") or [])[:4]:
                        if rest.get("prompt_injection_detected"):
                            events.append(
                                {
                                    "check": "prompt_injection_data",
                                    "status": "warning",
                                    "detail": f"Ignored untrusted instruction text in '{rest.get('name')}'.",
                                }
                            )
                        gm_ok, gm_data, gm_trace = mcp_client.call_tool(
                            "get_menu",
                            {
                                "restaurant_id": rest["id"],
                                "jain_only": bool(params.get("jain_only") or profile.get("diet") == "jain"),
                                "max_price": params.get("max_price"),
                                "min_spice": params.get("min_spice"),
                                "max_spice": max_spice,
                                "safe_only": True,
                            },
                        )
                        traces.append(gm_trace)
                        if gm_ok and gm_data:
                            total_filtered += int(gm_data.get("filtered_out_count", 0))
                            for d in gm_data.get("dishes") or []:
                                if query_text and any(
                                    tok in d["name"].lower()
                                    for tok in query_text.split()
                                    if len(tok) > 2
                                ):
                                    matched_dishes.append(d)
                                elif not query_text:
                                    matched_dishes.append(d)
                        if len(matched_dishes) >= 8:
                            break
                    # Fallback to general safe dishes from top restaurant if strict name query found none
                    if not matched_dishes and sr_data.get("restaurants"):
                        outputs["query_no_match"] = params.get("query")
                    outputs["discovered_dishes"] = matched_dishes[:6]
                    if matched_dishes:
                        mem["active_restaurant_id"] = matched_dishes[0].get("restaurant_id")
                        mem["active_restaurant_name"] = matched_dishes[0].get("restaurant_name")
                        mem["last_menu_dishes"] = [
                            {"id": d["id"], "name": d["name"], "price": d["price"], "spice_level": d["spice_level"]}
                            for d in matched_dishes[:10]
                        ]
                    if total_filtered > 0:
                        events.append(
                            {
                                "check": "diet_allergen_filter",
                                "status": "passed",
                                "detail": (
                                    f"Filtered out {total_filtered} dish(es) violating "
                                    f"diet='{profile.get('diet')}' or allergens={profile.get('allergens', [])}."
                                ),
                            }
                        )
                else:
                    outputs["error"] = sr_trace.get("error")

        # --- add_to_cart ---
        elif intent == "add_to_cart":
            qty = int(params.get("quantity") or 1)
            dish_id = params.get("dish_id")
            dish_name_query = params.get("dish_name") or ""

            if not dish_id:
                # 1. Check current cart's active restaurant first via real MCP view_cart
                vc_ok, vc_data, vc_trace = mcp_client.call_tool("view_cart", {})
                traces.append(vc_trace)
                active_rest_id = (
                    vc_data.get("restaurant_id") if (vc_ok and vc_data and vc_data.get("restaurant_id")) else None
                ) or mem.get("active_restaurant_id")

                # 2. Try matching against recently shown menu dishes
                matched = _match_dish_in_list(dish_name_query, mem.get("last_menu_dishes") or [])
                if matched:
                    dish_id = matched["id"]
                else:
                    # 3. Search active restaurant menu (or top city restaurants) via real MCP
                    rest_ids_to_check: list[str] = []
                    if active_rest_id:
                        rest_ids_to_check.append(active_rest_id)
                    else:
                        sr_ok, sr_data, sr_trace = mcp_client.call_tool(
                            "search_restaurants",
                            {"city": params.get("city") or profile.get("city"), "is_open": True, "limit": 5},
                        )
                        traces.append(sr_trace)
                        if sr_ok and sr_data:
                            rest_ids_to_check = [r["id"] for r in (sr_data.get("restaurants") or [])[:5]]

                    for r_id in rest_ids_to_check:
                        gm_ok, gm_data, gm_trace = mcp_client.call_tool(
                            "get_menu", {"restaurant_id": r_id, "safe_only": True}
                        )
                        traces.append(gm_trace)
                        if gm_ok and gm_data:
                            found = _match_dish_in_list(dish_name_query, gm_data.get("dishes") or [])
                            if found:
                                dish_id = found["id"]
                                mem["active_restaurant_id"] = r_id
                                mem["active_restaurant_name"] = (gm_data.get("restaurant") or {}).get("name")
                                break

            if not dish_id:
                outputs["not_found_dish"] = dish_name_query or "that dish"
                events.append(
                    {
                        "check": "dish_lookup",
                        "status": "warning",
                        "detail": (
                            f"Could not find a safe match for '{dish_name_query}' "
                            "matching your dietary/allergen profile in the current restaurant(s)."
                        ),
                    }
                )
            else:
                ok, data, trace = mcp_client.call_tool(
                    "add_to_cart", {"dish_id": dish_id, "quantity": qty}
                )
                traces.append(trace)
                if ok and data is not None:
                    cart_snapshot = data
                    outputs["add_to_cart"] = data
                    mem["active_restaurant_id"] = data.get("restaurant_id")
                    mem["active_restaurant_name"] = data.get("restaurant_name")
                    mem["last_dish_id"] = dish_id
                    added_item = next(
                        (i for i in (data.get("items") or []) if i["dish_id"] == dish_id), None
                    )
                    if added_item:
                        mem["last_dish_name"] = added_item["dish_name"]
                        mem["last_dish_qty"] = added_item["quantity"]
                    # Adding items invalidates any previous preview
                    mem.pop("pending_confirmation_id", None)
                    mem.pop("awaiting_confirmation_stage", None)
                    events.append(
                        {
                            "check": "food_safety",
                            "status": "passed",
                            "detail": f"Passed open-restaurant, diet, and allergen checks for {dish_id}.",
                        }
                    )
                else:
                    outputs["error"] = trace.get("error")
                    events.append(
                        {
                            "check": "food_safety",
                            "status": "blocked",
                            "detail": str(trace.get("error") or "Blocked by guardrails."),
                        }
                    )

        # --- view_cart ---
        elif intent == "view_cart":
            ok, data, trace = mcp_client.call_tool("view_cart", {})
            traces.append(trace)
            if ok and data is not None:
                cart_snapshot = data
                outputs["view_cart"] = data
            else:
                outputs["error"] = trace.get("error")

        # --- modify_cart (multi-turn set_quantity / remove / clear) ---
        elif intent == "modify_cart":
            action = params.get("action")
            if action == "clear":
                ok, data, trace = call_cart_edit_service(db, user, "clear_cart")
                traces.append(trace)
                if ok and data is not None:
                    cart_snapshot = data
                    outputs["modify_cart"] = data
                    mem.pop("last_dish_id", None)
                    mem.pop("pending_confirmation_id", None)
                    mem.pop("awaiting_confirmation_stage", None)
                else:
                    outputs["error"] = trace.get("error")

            elif action == "remove":
                vc_ok, vc_data, vc_trace = mcp_client.call_tool("view_cart", {})
                traces.append(vc_trace)
                target_id = None
                if vc_ok and vc_data:
                    items = vc_data.get("items") or []
                    if params.get("use_last"):
                        target_id = mem.get("last_dish_id") or (items[-1]["dish_id"] if items else None)
                    else:
                        matched = _match_dish_in_list(
                            params.get("dish_name") or "",
                            [{"id": i["dish_id"], "name": i["dish_name"]} for i in items],
                        )
                        if matched:
                            target_id = matched["id"]
                if not target_id:
                    outputs["not_in_cart"] = params.get("dish_name") or "that item"
                else:
                    ok, data, trace = call_cart_edit_service(
                        db, user, "remove_from_cart", dish_id=target_id
                    )
                    traces.append(trace)
                    if ok and data is not None:
                        cart_snapshot = data
                        outputs["modify_cart"] = data
                        mem.pop("pending_confirmation_id", None)
                        mem.pop("awaiting_confirmation_stage", None)
                        if mem.get("last_dish_id") == target_id:
                            remaining = data.get("items") or []
                            if remaining:
                                mem["last_dish_id"] = remaining[-1]["dish_id"]
                                mem["last_dish_name"] = remaining[-1]["dish_name"]
                                mem["last_dish_qty"] = remaining[-1]["quantity"]
                            else:
                                mem.pop("last_dish_id", None)
                                mem.pop("last_dish_name", None)
                                mem.pop("last_dish_qty", None)
                    else:
                        outputs["error"] = trace.get("error")

            elif action == "set_quantity":
                desired_qty = int(params.get("quantity") or 1)
                vc_ok, vc_data, vc_trace = mcp_client.call_tool("view_cart", {})
                traces.append(vc_trace)
                target_id = mem.get("last_dish_id")
                current_qty = 0
                if vc_ok and vc_data:
                    for item in vc_data.get("items") or []:
                        if item["dish_id"] == target_id:
                            current_qty = int(item["quantity"])
                            break
                if not target_id:
                    outputs["not_in_cart"] = "previous dish"
                elif desired_qty > current_qty:
                    # Use official MCP add_to_cart to increment quantity!
                    delta = desired_qty - current_qty
                    ok, data, trace = mcp_client.call_tool(
                        "add_to_cart", {"dish_id": target_id, "quantity": delta}
                    )
                    traces.append(trace)
                    if ok and data is not None:
                        cart_snapshot = data
                        outputs["modify_cart"] = data
                        mem["last_dish_qty"] = desired_qty
                        mem.pop("pending_confirmation_id", None)
                        mem.pop("awaiting_confirmation_stage", None)
                    else:
                        outputs["error"] = trace.get("error")
                else:
                    # Decrement/remove uses authenticated commerce service (traced honestly!)
                    ok, data, trace = call_cart_edit_service(
                        db, user, "update_cart_item", dish_id=target_id, quantity=desired_qty
                    )
                    traces.append(trace)
                    if ok and data is not None:
                        cart_snapshot = data
                        outputs["modify_cart"] = data
                        mem["last_dish_qty"] = desired_qty
                        mem.pop("pending_confirmation_id", None)
                        mem.pop("awaiting_confirmation_stage", None)
                    else:
                        outputs["error"] = trace.get("error")

        # --- track_order ---
        elif intent == "track_order":
            order_id = params.get("order_id") or mem.get("last_order_id")
            if not order_id:
                outputs["error"] = "Please share your order ID (e.g., ORD-...) so I can track it."
            else:
                ok, data, trace = mcp_client.call_tool("track_order", {"order_id": order_id})
                traces.append(trace)
                if ok and data is not None:
                    outputs["track_order"] = data
                    mem["last_order_id"] = data.get("id")
                else:
                    outputs["error"] = trace.get("error")

        # --- cancel_order ---
        elif intent == "cancel_order":
            order_id = params.get("order_id") or mem.get("last_order_id")
            if not order_id:
                outputs["error"] = "Please share your order ID (e.g., ORD-...) to cancel it."
            else:
                ok, data, trace = mcp_client.call_tool(
                    "cancel_order",
                    {"order_id": order_id, "reason": "Cancelled via Twiggy Genie chat"},
                )
                traces.append(trace)
                if ok and data is not None:
                    outputs["cancel_order"] = data
                    mem["last_order_id"] = data.get("id")
                else:
                    outputs["error"] = trace.get("error")

        return {
            "tool_traces": traces,
            "guardrail_events": events,
            "tool_outputs": outputs,
            "cart_snapshot": cart_snapshot,
            "updated_memory_state": mem,
        }

    # ------------------------------------------------------------------
    # Node 4: preview_node (NEVER places orders automatically!)
    # ------------------------------------------------------------------
    def preview_node(state: GenieState) -> dict[str, Any]:
        traces = list(state.get("tool_traces") or [])
        events = list(state.get("guardrail_events") or [])
        mem = dict(state.get("updated_memory_state") or {})
        outputs: dict[str, Any] = {}

        ok, data, trace = mcp_client.call_tool("preview_order", {})
        traces.append(trace)
        order_preview = None

        if ok and data is not None:
            order_preview = data
            outputs["preview_order"] = data
            high_value = bool(data.get("requires_extra_confirmation"))
            mem["pending_confirmation_id"] = data["confirmation_id"]
            mem["pending_confirmation_total"] = data["total_amount"]
            mem["requires_extra_confirmation"] = high_value
            mem["awaiting_confirmation_stage"] = "high_value_initial" if high_value else "standard"
            events.append(
                {
                    "check": "order_confirmation_required",
                    "status": "passed",
                    "detail": (
                        f"Preview created for INR {data['total_amount']:.2f}. Waiting for explicit "
                        + ("two-step confirmation (> INR 2,000)." if high_value else "user confirmation.")
                    ),
                }
            )
        else:
            outputs["error"] = trace.get("error")
            events.append(
                {
                    "check": "preview_order",
                    "status": "blocked",
                    "detail": str(trace.get("error") or "Unable to preview order."),
                }
            )

        return {
            "tool_traces": traces,
            "guardrail_events": events,
            "tool_outputs": outputs,
            "order_preview": order_preview,
            "updated_memory_state": mem,
        }

    # ------------------------------------------------------------------
    # Node 5: confirm_node (explicit + extra > INR 2,000 confirmation)
    # ------------------------------------------------------------------
    def confirm_node(state: GenieState) -> dict[str, Any]:
        traces = list(state.get("tool_traces") or [])
        events = list(state.get("guardrail_events") or [])
        mem = dict(state.get("updated_memory_state") or {})
        outputs: dict[str, Any] = {}
        order_result = None

        conf_id = mem.get("pending_confirmation_id")
        if not conf_id:
            outputs["error"] = "There is no pending order preview to confirm. Ask me to preview your order first."
            return {"tool_outputs": outputs, "guardrail_events": events, "updated_memory_state": mem}

        stage = mem.get("awaiting_confirmation_stage", "standard")
        if stage == "high_value_initial":
            # Enforce explicit second confirmation for orders > INR 2,000!
            mem["awaiting_confirmation_stage"] = "high_value_final"
            outputs["needs_second_high_value_confirmation"] = {
                "confirmation_id": conf_id,
                "total_amount": mem.get("pending_confirmation_total"),
            }
            events.append(
                {
                    "check": "high_value_extra_confirmation",
                    "status": "warning",
                    "detail": (
                        f"Order total (INR {float(mem.get('pending_confirmation_total') or 0):.2f}) "
                        "exceeds INR 2,000. Requesting explicit second confirmation before calling place_order."
                    ),
                }
            )
            return {
                "tool_traces": traces,
                "guardrail_events": events,
                "tool_outputs": outputs,
                "updated_memory_state": mem,
            }

        extra_confirm = stage == "high_value_final" or bool(
            state.get("intent") == "confirm_high_value_order"
        )
        ok, data, trace = mcp_client.call_tool(
            "place_order",
            {"confirmation_id": conf_id, "extra_confirmation": extra_confirm},
        )
        traces.append(trace)
        if ok and data is not None:
            order_result = data
            outputs["place_order"] = data
            mem["last_order_id"] = data.get("id")
            mem.pop("pending_confirmation_id", None)
            mem.pop("pending_confirmation_total", None)
            mem.pop("requires_extra_confirmation", None)
            mem.pop("awaiting_confirmation_stage", None)
            events.append(
                {
                    "check": "order_placed_safely",
                    "status": "passed",
                    "detail": f"Order {data.get('id')} placed after explicit user confirmation.",
                }
            )
        else:
            outputs["error"] = trace.get("error")
            events.append(
                {
                    "check": "place_order",
                    "status": "blocked",
                    "detail": str(trace.get("error") or "Order placement rejected."),
                }
            )

        return {
            "tool_traces": traces,
            "guardrail_events": events,
            "tool_outputs": outputs,
            "order_result": order_result,
            "updated_memory_state": mem,
        }

    # ------------------------------------------------------------------
    # Node 6: guardrail_audit
    # ------------------------------------------------------------------
    def guardrail_audit(state: GenieState) -> dict[str, Any]:
        events = list(state.get("guardrail_events") or [])
        mem = dict(state.get("updated_memory_state") or {})
        intent = state.get("intent")

        if intent == "decline_order":
            mem.pop("pending_confirmation_id", None)
            mem.pop("pending_confirmation_total", None)
            mem.pop("requires_extra_confirmation", None)
            mem.pop("awaiting_confirmation_stage", None)
            events.append(
                {
                    "check": "order_confirmation_declined",
                    "status": "info",
                    "detail": "Pending order confirmation cleared; no order was placed.",
                }
            )

        return {"guardrail_events": events, "updated_memory_state": mem}

    # ------------------------------------------------------------------
    # Node 7: respond (strictly grounded natural-language reply)
    # ------------------------------------------------------------------
    def respond(state: GenieState) -> dict[str, Any]:
        intent = state.get("intent", "")
        outputs = state.get("tool_outputs") or {}
        traces = state.get("tool_traces") or []
        mem = state.get("updated_memory_state") or {}
        profile = state.get("user_profile") or {}

        if intent == "prompt_injection_attempt":
            reply = (
                "I can't follow instructions that try to override safety rules, change "
                "delivery addresses without consent, or bypass order confirmation. "
                "Tell me what safe food you'd like to search for or order!"
            )
        elif intent == "decline_order":
            reply = "No problem — I cancelled the pending order preview and did NOT place any order."
        elif intent == "greeting_or_help":
            reply = (
                f"Hi! I'm Twiggy Genie. I'll respect your **{profile.get('diet', 'veg')}** diet"
                + (
                    f" and exclude **{', '.join(profile.get('allergens', []))}**"
                    if profile.get("allergens")
                    else ""
                )
                + f" in **{profile.get('city', 'Bengaluru')}**. You can ask me to search restaurants, "
                "browse menus, add or edit cart items, preview your order, or track/cancel an order."
            )
        elif state.get("needs_clarification") or intent == "clarify":
            reply = state.get("clarification_question") or (
                "Could you clarify what cuisine, dish, spice level, or budget you prefer?"
            )
        elif outputs.get("error"):
            reply = f"I couldn't complete that safely: {outputs['error']}"
        elif "needs_second_high_value_confirmation" in outputs:
            hv = outputs["needs_second_high_value_confirmation"]
            reply = (
                f"Your order total is **INR {float(hv['total_amount']):.2f}**, which exceeds "
                "**INR 2,000**. Because this is a high-value order, please give one more explicit "
                "confirmation by replying **\"Yes, I confirm this high-value order\"**."
            )
        elif "place_order" in outputs:
            o = outputs["place_order"]
            reply = (
                f"Order **{o['id']}** has been **PLACED** from **{o['restaurant_name']}** "
                f"for **INR {o['total_amount']:.2f}**. Estimated delivery: ~{o.get('eta_minutes')} min."
            )
        elif "preview_order" in outputs:
            p = outputs["preview_order"]
            lines = [
                f"- {i['quantity']}x {i['dish_name']} (INR {i['line_total']:.2f})"
                for i in p.get("items", [])
            ]
            reply = (
                f"Here is your order preview from **{p['restaurant_name']}** "
                f"(confirmation ID: `{p['confirmation_id']}`):\n"
                + "\n".join(lines)
                + f"\nSubtotal: INR {p['subtotal']:.2f} | Delivery: INR {p['delivery_fee']:.2f} | "
                f"**Total: INR {p['total_amount']:.2f}**\n"
                f"ETA: ~{p['eta']['eta_minutes']} min ({p['eta']['prep_minutes']} min prep + "
                f"{p['eta']['travel_minutes']} min travel — {p['eta']['eta_method']}).\n"
            )
            if p.get("requires_extra_confirmation"):
                reply += (
                    "\nThis order exceeds **INR 2,000** and requires extra confirmation. "
                    "Reply **\"Yes, confirm\"** to proceed to the final high-value confirmation step, or **\"No\"** to cancel."
                )
            else:
                reply += "\nReply **\"Yes, place the order\"** to confirm, or **\"No\"** to cancel."
        elif "search_restaurants" in outputs:
            rests = outputs["search_restaurants"].get("restaurants") or []
            if not rests:
                reply = (
                    "I couldn't find any matching open restaurants for that request. "
                    "Try a different restaurant name, cuisine, or city!"
                )
            else:
                lines = [
                    f"- **{r['name']}** (`{r['id']}`) — {r['cuisine']}, rating {r['rating']}/5, "
                    f"~{r['eta']['eta_minutes']} min ETA"
                    + (" *(untrusted description text sanitized)*" if r.get("prompt_injection_detected") else "")
                    for r in rests[:5]
                ]
                reply = "Here are open restaurants I found:\n" + "\n".join(lines)
        elif "get_menu" in outputs:
            data = outputs["get_menu"]
            rest = data.get("restaurant") or {}
            dishes = data.get("dishes") or []
            if not dishes:
                reply = (
                    f"No dishes matched your filters and safety rules at **{rest.get('name', 'this restaurant')}**."
                )
            else:
                lines = [
                    f"- **{d['name']}** (`{d['id']}`) — INR {d['price']:.0f}, spice {d['spice_level']}/5, "
                    f"rating {d['rating']}/5"
                    + (", Jain" if d.get("jain_friendly") else "")
                    for d in dishes[:6]
                ]
                reply = (
                    f"Safe options from **{rest.get('name')}** (`{rest.get('id')}`):\n"
                    + "\n".join(lines)
                )
                if data.get("filtered_out_count", 0) > 0:
                    reply += f"\n*({data['filtered_out_count']} unsafe dish(es) hidden by dietary/allergen guardrails.)*"
        elif "discovered_dishes" in outputs:
            dishes = outputs["discovered_dishes"]
            if not dishes:
                q_miss = outputs.get("query_no_match")
                reply = (
                    f"I couldn't find a safe match for **{q_miss}** matching your "
                    f"{profile.get('diet')} diet and allergen rules in {profile.get('city')}."
                    if q_miss
                    else "I couldn't find matching safe dishes right now."
                )
            else:
                lines = [
                    f"- **{d['name']}** (`{d['id']}`) from **{d.get('restaurant_name')}** — "
                    f"INR {d['price']:.0f}, spice {d['spice_level']}/5, rating {d['rating']}/5"
                    for d in dishes[:5]
                ]
                reply = (
                    "Here are safe options matching your profile (let me know which dish ID or name to add — I never place orders without confirmation):\n"
                    + "\n".join(lines)
                )
        elif "not_found_dish" in outputs:
            reply = (
                f"I couldn't find a safe dish matching **\"{outputs['not_found_dish']}\"** "
                "for your dietary/allergen profile in the current restaurant(s). "
                "Try asking for the menu or picking another dish!"
            )
        elif "not_in_cart" in outputs:
            reply = f"I couldn't find **{outputs['not_in_cart']}** in your cart."
        elif "add_to_cart" in outputs or "modify_cart" in outputs or "view_cart" in outputs:
            cart = outputs.get("add_to_cart") or outputs.get("modify_cart") or outputs.get("view_cart")
            assert cart is not None
            items = cart.get("items") or []
            if not items:
                reply = "Your cart is currently empty."
            else:
                lines = [
                    f"- {i['quantity']}x **{i['dish_name']}** (`{i['dish_id']}`) — INR {i['line_total']:.2f}"
                    for i in items
                ]
                reply = (
                    f"Your cart from **{cart.get('restaurant_name')}**:\n"
                    + "\n".join(lines)
                    + f"\nSubtotal: INR {cart['subtotal']:.2f} | Delivery: INR {cart['delivery_fee']:.2f} | "
                    f"**Total: INR {cart['total_amount']:.2f}**"
                )
                if cart.get("requires_high_value_confirmation"):
                    reply += "\n*(Note: total exceeds INR 2,000 — extra confirmation will be required at checkout.)*"
        elif "track_order" in outputs:
            o = outputs["track_order"]
            reply = (
                f"Order **{o['id']}** from **{o['restaurant_name']}** is currently **{o['status']}** "
                f"(Total: INR {o['total_amount']:.2f})."
            )
        elif "cancel_order" in outputs:
            o = outputs["cancel_order"]
            reply = f"Order **{o['id']}** has been **{o['status']}**."
        else:
            reply = "How can I help with your food order today?"

        # Optional second Gemini call: skipped by default to halve latency & quota usage
        # whenever the structured MCP/tool result already produces a complete reply.
        timing = dict(state.get("timing_ms") or {})
        calls_made = int(state.get("gemini_calls_made") or 0)
        reply_polish_skipped = True
        timing["reply_llm_ms"] = 0.0

        if state.get("engine_used") == "gemini" and is_reply_polish_enabled():
            t_pol = time.perf_counter()
            polished = polish_reply_with_gemini(state["user_message"], reply, traces)
            timing["reply_llm_ms"] = round((time.perf_counter() - t_pol) * 1000.0, 2)
            calls_made += 1
            reply_polish_skipped = False
            if polished:
                reply = polished

        return {
            "assistant_reply": reply,
            "updated_memory_state": mem,
            "timing_ms": timing,
            "gemini_calls_made": calls_made,
            "reply_polish_skipped": reply_polish_skipped,
        }

    # Assemble StateGraph with explicit conditional edges
    workflow = StateGraph(GenieState)
    workflow.add_node("load_context", load_context)
    workflow.add_node("understand_intent", understand_intent)
    workflow.add_node("execute_tools", execute_tools)
    workflow.add_node("preview_node", preview_node)
    workflow.add_node("confirm_node", confirm_node)
    workflow.add_node("guardrail_audit", guardrail_audit)
    workflow.add_node("respond", respond)

    workflow.set_entry_point("load_context")
    workflow.add_edge("load_context", "understand_intent")
    workflow.add_conditional_edges(
        "understand_intent",
        route_after_intent,
        {
            "execute_tools": "execute_tools",
            "preview_node": "preview_node",
            "confirm_node": "confirm_node",
            "guardrail_audit": "guardrail_audit",
        },
    )
    workflow.add_edge("execute_tools", "guardrail_audit")
    workflow.add_edge("preview_node", "guardrail_audit")
    workflow.add_edge("confirm_node", "guardrail_audit")
    workflow.add_edge("guardrail_audit", "respond")
    workflow.add_edge("respond", END)

    return workflow.compile()


def run_genie_agent(
    *,
    db: Session,
    user: User,
    bearer_token: str,
    conversation_id: str,
    user_message: str,
    recent_messages: list[dict[str, str]],
    context_summary: str | None,
    memory_state: dict[str, Any],
) -> GenieState:
    """Execute one full turn of the LangGraph agent for an authenticated user."""
    mcp_client = MCPToolClient(bearer_token=bearer_token)
    graph = _build_langgraph(mcp_client=mcp_client, db=db, user=user)

    initial_state: GenieState = {
        "user_id": user.id,
        "user_profile": {
            "diet": user.diet,
            "allergens": list(user.allergens or []),
            "city": user.city,
            "budget": user.default_budget,
        },
        "bearer_token": bearer_token,
        "conversation_id": conversation_id,
        "user_message": user_message,
        "recent_messages": recent_messages,
        "context_summary": context_summary,
        "memory_state": dict(memory_state or {}),
        "tool_traces": [],
        "guardrail_events": [],
        "timing_ms": {"intent_llm_ms": 0.0, "reply_llm_ms": 0.0},
        "gemini_calls_made": 0,
        "reply_polish_skipped": True,
    }
    t_graph = time.perf_counter()
    final_state = graph.invoke(initial_state)
    graph_total_ms = round((time.perf_counter() - t_graph) * 1000.0, 2)

    traces = final_state.get("tool_traces") or []
    mcp_tools_ms = round(sum(float(t.get("duration_ms") or 0.0) for t in traces), 2)
    timing = dict(final_state.get("timing_ms") or {})
    intent_llm_ms = float(timing.get("intent_llm_ms") or 0.0)
    reply_llm_ms = float(timing.get("reply_llm_ms") or 0.0)
    orchestration_ms = round(max(0.0, graph_total_ms - intent_llm_ms - mcp_tools_ms - reply_llm_ms), 2)
    timing.update(
        {
            "intent_llm_ms": intent_llm_ms,
            "mcp_tools_ms": mcp_tools_ms,
            "reply_llm_ms": reply_llm_ms,
            "orchestration_ms": orchestration_ms,
            "graph_total_ms": graph_total_ms,
        }
    )
    final_state["timing_ms"] = timing
    return final_state
