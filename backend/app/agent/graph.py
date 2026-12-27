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
from app.agent.mcp_client import (
    MCPToolClient,
    call_cart_edit_service,
    call_dish_search_service,
    call_recent_orders_service,
    call_recommendations_service,
)
from app.agent.state import GenieState
from app.guardrails.food_safety import (
    effective_diet_label,
    inspect_untrusted_text,
    is_user_vegan,
)
from app.models import User
from app.services import commerce
from app.schemas.auth import ALLERGEN_ALIASES, CITY_CANONICAL_MAP
from app.services.commerce import (
    _base_dish_name,
    calculate_payable_total,
    expand_food_query_terms,
    format_allergen_label,
)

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
        r"(?:under|below|less than|within|max(?:imum)?(?:\s+total)?|budget|upto|up to)\s*(?:including\s+delivery\s*)?(?:is\s*)?(?:rs\.?|inr|₹)?\s*(\d{2,5})",
        text,
        flags=re.IGNORECASE,
    )
    return float(m.group(1)) if m else None


def _extract_budget_spec(text: str) -> dict[str, Any]:
    """
    Distinguish explicit budget semantics cleanly:
    - per_person: '2 people, ₹200 per person' -> combined total budget N * Y
    - dish: 'under ₹100 each' / 'per dish' / 'dish price'
    - subtotal: 'subtotal under ₹300'
    - total_with_delivery: 'total including delivery is ₹80', 'max total ₹80', or bare 'under ₹300'
    """
    lower = text.lower()

    m_pp = re.search(
        r"\b(\d{1,2})\s*(?:people|persons|guests|diners|folks)\b.*?(?:rs\.?|inr|₹)\s*(\d{2,5})\s*(?:per\s+person|each|pp)\b",
        lower,
    )
    if m_pp:
        people = int(m_pp.group(1))
        per_p = float(m_pp.group(2))
        if 1 <= people <= 20:
            return {
                "budget_scope": "per_person",
                "people_count": people,
                "per_person_budget": per_p,
                "max_total_budget": round(people * per_p, 2),
                "max_price": None,
                "max_subtotal": None,
            }

    # Find an explicit budget amount with flexible phrasing (including "maximum total including delivery is ₹80")
    amount: float | None = None
    for pat in (
        r"(?:maximum|max)\s+(?:total\s+)?(?:budget\s+)?(?:including\s+delivery\s+|with\s+delivery\s+|all[- ]?in\s+)?(?:is\s+|of\s+|at\s+)?(?:rs\.?|inr|₹)\s*(\d{2,5})",
        r"(?:total\s+budget|subtotal|budget)\s*(?:including\s+delivery\s+|with\s+delivery\s+)?(?:is\s+|of\s+)?(?:rs\.?|inr|₹)\s*(\d{2,5})",
        r"(?:under|below|less\s+than|within|upto|up\s+to|at\s+most|not\s+more\s+than|no\s+more\s+than)\s*(?:rs\.?|inr|₹)?\s*(\d{2,5})",
        r"(?:rs\.?|inr|₹)\s*(\d{2,5})\s*(?:each|per\s+dish|per\s+item|total|all[- ]?in|including\s+delivery|with\s+delivery|max(?:imum)?|instead)\b",
        r"(?:what\s+about|how\s+about|make\s+it|try|change\s+(?:it\s+)?to)\s+(?:rs\.?|inr|₹)\s*(\d{2,5})\b",
        r"(?:what\s+about|how\s+about)\s+(\d{2,5})\s*(?:rupees|rs|inr)\b",
    ):
        m = re.search(pat, lower)
        if m:
            amount = float(m.group(1))
            break

    if amount is None:
        return {}

    if re.search(r"\b(each|per\s+dish|per\s+item|dish\s+price|item\s+price|individual\s+dish)\b", lower):
        return {
            "budget_scope": "dish",
            "max_price": amount,
            "max_total_budget": None,
            "max_subtotal": None,
        }
    if re.search(r"\bsubtotal\b", lower):
        return {
            "budget_scope": "subtotal",
            "max_subtotal": amount,
            "max_price": None,
            "max_total_budget": None,
        }
    return {
        "budget_scope": "total_with_delivery",
        "max_total_budget": amount,
        "max_price": None,
        "max_subtotal": None,
    }


def _extract_suggestions_only(text: str) -> bool:
    lower = text.lower()
    return any(
        p in lower
        for p in (
            "suggestions only",
            "suggestion only",
            "show options only",
            "options only",
            "do not add anything",
            "don't add anything",
            "dont add anything",
            "do not order",
            "don't order",
            "dont order",
            "just show",
            "just suggest",
            "without adding",
            "do not add to cart",
            "don't add to cart",
        )
    )


def _is_reset_request(text: str) -> bool:
    lower = text.lower().strip()
    return any(
        p in lower
        for p in (
            "start over",
            "reset search",
            "reset filters",
            "clear filters",
            "fresh search",
            "new search",
            "cancel that request",
            "forget previous",
        )
    )


def _is_followup_edit(text: str, prev: dict[str, Any]) -> bool:
    if not prev:
        return False
    lower = text.lower()
    return any(
        p in lower
        for p in (
            "keep those",
            "keep the same",
            "same constraints",
            "same rules",
            "same filters",
            "keep everything else",
            "everything else the same",
            "same restaurant",
            "instead",
            "actually",
            "make it",
            "now my",
            "maximum total",
            "max total",
            "change budget",
            "change it",
            "spicier",
            "more spicy",
            "less spicy",
            "milder",
            "cheaper",
            "faster",
            "quicker",
            "show options only",
            "options only",
            "no, i meant",
            "no i meant",
            "something else",
        )
    )


def _extract_dish_replacement_phrase(text: str) -> str | None:
    """Detect explicit dish swaps like 'Actually show dosa instead' or 'Actually, show me biryani'."""
    m = re.search(
        r"(?:actually|instead|show|try|find|want)\s+(?:me\s+)?([a-zA-Z][a-zA-Z\s]{1,30}?)\s+instead\b",
        text,
        flags=re.IGNORECASE,
    )
    if m:
        cleaned = _extract_dish_phrase_for_add(m.group(1))
        if cleaned:
            return cleaned
    # Also handle "Actually, show me biryani" / "Actually I want dosa" (no trailing "instead").
    m2 = re.search(
        r"^\s*(?:actually|no,?\s*instead|instead)[,\s]+(?:show|give|get|find|try|i\s+want|want|order|make\s+it)\s+(?:me\s+|some\s+)?([a-zA-Z][a-zA-Z\s]{1,28}?)(?:[.!?]|$)",
        text,
        flags=re.IGNORECASE,
    )
    if m2:
        cleaned = _extract_dish_phrase_for_add(m2.group(1))
        if cleaned and not any(w in cleaned.lower() for w in ("less", "more", "spicy", "cheaper", "faster", "under", "budget", "rupees")):
            return cleaned
    return None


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


_NOG_TERMS: tuple[str, ...] = (
    "root vegetables",
    "root vegetable",
    "root veg",
    "sweet potato",
    "shakarkandi",
    "beetroot",
    "potatoes",
    "potato",
    "onions",
    "onion",
    "garlic",
    "lahsun",
    "lehsun",
    "pyaaz",
    "pyaz",
    "aloo",
    "alu",
    "batata",
    "carrots",
    "carrot",
    "gajar",
    "radish",
    "mooli",
    "turnip",
    "ginger",
    "adrak",
    "beet",
    "yam",
    "shallot",
    "scallion",
    "leek",
    "chive",
)


def _extract_dietary_and_allergen_constraints(text: str) -> tuple[dict[str, Any], str]:
    """
    Extract explicit dietary & allergen exclusions in a single unified pass so
    mixed negation lists (e.g. 'Vegetarian food without peanut and onion',
    'No dairy, soy, onion or garlic', 'Food without peanuts or gluten',
    'No onion and garlic, please') capture EVERY excluded term without leaking
    negated ingredients into positive dish queries.
    """
    lower = text.lower()
    constraints: dict[str, Any] = {}
    cleaned = text

    # Unified negation clause matcher covering ALL 7 allergen aliases AND onion/garlic/root terms.
    alias_keys = sorted(ALLERGEN_ALIASES.keys(), key=len, reverse=True)
    nog_keys = sorted(_NOG_TERMS, key=len, reverse=True)
    combined_keys = sorted(set(alias_keys) | set(nog_keys), key=len, reverse=True)
    combined_alt = "|".join(re.escape(k) for k in combined_keys)

    neg_clause_re = re.compile(
        rf"\b(?:no|without|avoid|allergic\s+to|free\s+(?:of|from))\s+(?:any\s+)?((?:{combined_alt})(?:\s*(?:,|and|or|&|/)\s*(?:{combined_alt}))*)\b"
        rf"|\b((?:{combined_alt})(?:\s*(?:,|and|or|&|/)\s*(?:{combined_alt}))*)[- ]free\b",
        re.IGNORECASE,
    )

    excluded_allergens: list[str] = []
    has_nog = False
    for m in neg_clause_re.finditer(cleaned):
        phrase = (m.group(1) or m.group(2) or "").lower()
        # Check onion/garlic/root terms inside this negated clause
        for nog_term in nog_keys:
            if re.search(rf"\b{re.escape(nog_term)}\b", phrase):
                has_nog = True
                break
        # Check allergen aliases inside this negated clause (mask matched spans so
        # 'tree nut' doesn't leave partial tokens, and multi-allergen lists capture all)
        for key in alias_keys:
            if re.search(rf"\b{re.escape(key)}\b", phrase):
                canon = ALLERGEN_ALIASES[key]
                if canon not in excluded_allergens:
                    excluded_allergens.append(canon)

    if has_nog:
        constraints["no_onion_garlic"] = True
    if excluded_allergens:
        constraints["exclude_allergens"] = sorted(excluded_allergens)
    if has_nog or excluded_allergens:
        cleaned = neg_clause_re.sub(" ", cleaned)

    # Explicit dietary flags (never relax profile; backend takes strictest intersection).
    # Avoid matching 'vegan' inside 'non-vegan'.
    if re.search(r"\bjain\b", lower):
        constraints["jain_only"] = True
        cleaned = re.sub(r"\bjain\b", " ", cleaned, flags=re.IGNORECASE)
    if re.search(r"(?<!non[- ])\b(vegan|plant[- ]based)\b", lower):
        constraints["vegan_only"] = True
        cleaned = re.sub(r"(?<!non[- ])\b(vegan|plant[- ]based)\b", " ", cleaned, flags=re.IGNORECASE)
    if re.search(r"\b(non[- ]?veg(?:etarian)?)\b", lower):
        constraints["diet_filter"] = "nonveg"
        cleaned = re.sub(r"\b(non[- ]?veg(?:etarian)?)\b", " ", cleaned, flags=re.IGNORECASE)
    elif re.search(r"\b(eggetarian|egg[- ]only)\b", lower):
        constraints["diet_filter"] = "egg"
        cleaned = re.sub(r"\b(eggetarian|egg[- ]only)\b", " ", cleaned, flags=re.IGNORECASE)
    elif re.search(r"\b(pure\s+veg|vegetarian|veg)\b", lower):
        constraints["diet_filter"] = "veg"
        cleaned = re.sub(r"\b(pure\s+veg|vegetarian|veg)\b", " ", cleaned, flags=re.IGNORECASE)

    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return constraints, cleaned


_ORDINAL_MAP: dict[str, int] = {
    "first": 0,
    "1st": 0,
    "second": 1,
    "2nd": 1,
    "third": 2,
    "3rd": 2,
    "fourth": 3,
    "4th": 3,
    "fifth": 4,
    "5th": 4,
    "sixth": 5,
    "6th": 5,
    "last": -1,
}


def _extract_ordinal_index(text: str) -> int | None:
    lower = text.lower()
    m = re.search(r"\b(first|1st|second|2nd|third|3rd|fourth|4th|fifth|5th|sixth|6th|last)\s+(?:one|dish|item|option)?\b", lower)
    if m:
        return _ORDINAL_MAP.get(m.group(1))
    return None


def _extract_category_intent_params(text: str) -> dict[str, Any] | None:
    """Map natural category/mood/availability food requests to real menu metadata filters."""
    lower = text.lower().strip()
    if any(p in lower for p in ("show me more", "what else", "more options", "other options", "different options", "suggest something else", "instead of that", "something different")):
        return {"_wants_more": True}
    if any(
        p in lower
        for p in (
            "currently available",
            "what is available",
            "what's available",
            "whats available",
            "available right now",
            "available now",
            "what is open",
            "what's open",
            "whats open",
            "open right now",
            "open restaurants",
            "restaurants open",
            "restaurants available",
            "what can i order",
        )
    ):
        return {"_is_category": True, "_open_picks": True, "_general_discovery": True}
    if any(p in lower for p in ("surprise me", "i am hungry", "i'm hungry", "im hungry")):
        return {"_is_category": True, "_open_picks": True, "_general_discovery": True}
    if any(p in lower for p in ("healthy breakfast", "light breakfast")):
        return {"cuisine": "Healthy", "max_spice": 2, "_is_category": True}
    if any(p in lower for p in ("affordable snack", "cheap snack", "budget snack")):
        return {"cuisine": "Street Food", "max_price": 200.0, "budget_scope": "dish", "_is_category": True}
    if any(p in lower for p in ("something affordable", "affordable food", "cheap food", "budget food", "affordable meal")):
        return {"max_price": 250.0, "budget_scope": "dish", "_is_category": True}
    if "street food" in lower:
        return {"cuisine": "Street Food", "_is_category": True}
    if any(p in lower for p in ("something light", "light meal", "light food", "light lunch", "light dinner")):
        return {"max_spice": 2, "_is_category": True}
    if any(p in lower for p in ("something spicy", "spicy food", "spicy dish", "want spicy")):
        return {"min_spice": 3, "_is_category": True}
    if any(p in lower for p in ("breakfast",)):
        return {"cuisine": "South Indian", "max_spice": 2, "_is_category": True}
    if any(p in lower for p in ("snack", "snacks")):
        return {"cuisine": "Street Food", "_is_category": True}
    return None


def _to_voice_friendly_reply(reply: str) -> str:
    """Produce a short, natural spoken reply for voice conversations."""
    clean = re.sub(r"`[^`]+`", "", reply)
    clean = re.sub(r"\*\*([^*]+)\*\*", r"\1", clean)
    clean = re.sub(r"\*([^*]+)\*", r"\1", clean)
    clean = re.sub(r"\s*\(\s*\)", "", clean)
    lines = [ln.strip().lstrip("-• ").strip() for ln in clean.splitlines() if ln.strip()]
    if not lines:
        return "How can I help with your order?"
    # Keep spoken response concise: intro + up to 2 short option lines.
    spoken = " ".join(lines[:3])
    spoken = re.sub(r"\s+", " ", spoken).strip()
    if len(spoken) > 280:
        spoken = spoken[:277].rsplit(" ", 1)[0] + "."
    return spoken


def _extract_dish_phrase_for_add(text: str) -> str:
    _, without_constraints = _extract_dietary_and_allergen_constraints(text)
    cleaned = re.sub(r"[^a-zA-Z0-9\s]", " ", without_constraints)
    cleaned = re.sub(
        r"\b(please|can you|could you|i need to|need to|i need|i d like to|i would like to|would like to eat|would like to|i want to eat|i want to order|i want to|i want|want to|like to|craving|feeling like|eat|plates? of|bowls? of|cups? of|orders? of|servings? of|put|add|order|get me|give me|find me|find|show me|show|search for|search|some|more|also|and|actually|instead|into my cart|in my cart|into cart|in cart|to my cart|to cart|from the menu|for two|for me|near me|nearby|cart)\b",
        " ",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(
        r"\b(suggestions?|options?|only|keep|those|same|constraints?|filters?|rules?|everything|else|but|now|maximum|total|including|delivery|charge|fee|do|not|dont|didnt|anything|or|is|are|it|that|this|make|change|update|set|cheaper|spicier|faster|quicker|milder|each|per|person|people|guests?|subtotal|all|in|reset|start|over|cancel|request|bengaluru|bangalore|mumbai|bombay|delhi|hyderabad|pune|chennai|madras)\b",
        " ",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(
        r"\b(something|anything|everything|food|foods|dish|dishes|item|items|option|options|meal|meals|places?|restaurants?|good|best|safe|friendly|style|under|below|less than|within|max|budget|without|no|free|with|in|at|from|of|to|my|the|arrives?|minutes?|mins?|rs|inr)\b",
        " ",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(r"\b(\d+|one|two|three|four|five|six|seven|eight|nine|ten|a|an)\b", " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"[^a-zA-Z0-9\s]", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def _extract_track_restaurant_query(text: str) -> str | None:
    """Extract optional restaurant name from phrases like 'Track my Chaat Hub order'."""
    m = re.search(
        r"\b(?:track|status of|where(?:'s| is))\s+(?:my\s+)?(?:latest|last|recent\s+)?([A-Za-z0-9][A-Za-z0-9\s]{1,40}?)\s+order\b",
        text,
        flags=re.IGNORECASE,
    )
    if m:
        candidate = m.group(1).strip()
        if candidate.lower() not in {"my", "the", "latest", "last", "recent", "current", "previous", "new"}:
            return candidate
    m_from = re.search(
        r"\border\s+from\s+([A-Za-z0-9][A-Za-z0-9\s]{1,40}?)(?:\?|\.|please|$)",
        text,
        flags=re.IGNORECASE,
    )
    if m_from:
        return m_from.group(1).strip()
    return None


def _singularize_simple(word: str) -> str:
    if word.endswith("es") and len(word) > 4:
        return word[:-2]
    if word.endswith("s") and len(word) > 3:
        return word[:-1]
    return word


def _find_matching_dishes_in_list(phrase: str, dishes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    Find dishes matching `phrase` using exact normalized tokens and curated
    Indian dish spelling aliases (`expand_food_query_terms`), e.g. `idly -> idli`,
    `dosai -> dosa`. Never uses unrestricted fuzzy edit-distance matching.
    """
    if not phrase or not dishes:
        return []
    expanded_terms = expand_food_query_terms(phrase)
    if not expanded_terms:
        return []

    scored: list[tuple[int, dict[str, Any]]] = []
    for d in dishes:
        name_l = re.sub(r"[^a-z0-9\s]", " ", str(d.get("name", "")).lower())
        name_l = " ".join(name_l.split())
        name_tokens = {_singularize_simple(t) for t in name_l.split() if t}
        best_term_score = 0
        for term in expanded_terms:
            term_tokens = [_singularize_simple(t) for t in term.split() if len(t) > 1]
            if not term_tokens:
                continue
            score = 0
            if name_l == term:
                score = 20
            elif re.search(rf"\b{re.escape(term)}\b", name_l):
                score = 12
            elif all(tok in name_tokens for tok in term_tokens):
                score = 8 + len(term_tokens)
            if score > best_term_score:
                best_term_score = score
        if best_term_score > 0:
            scored.append((best_term_score, d))

    scored.sort(key=lambda pair: (-pair[0], -float(pair[1].get("rating") or 0), float(pair[1].get("price") or 0)))
    return [d for _, d in scored]


def _match_dish_in_list(phrase: str, dishes: list[dict[str, Any]]) -> dict[str, Any] | None:
    matches = _find_matching_dishes_in_list(phrase, dishes)
    return matches[0] if matches else None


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
    budget_spec = _extract_budget_spec(raw)
    if budget_spec:
        params.update(budget_spec)
    else:
        max_price = _extract_max_price(raw)
        if max_price is not None:
            params["max_price"] = max_price
    if _extract_suggestions_only(raw):
        params["suggestions_only"] = True
    max_eta = _extract_max_eta(raw)
    if max_eta is not None:
        params["max_eta_minutes"] = max_eta
    min_spice, max_spice = _extract_spice(raw)
    if min_spice is not None:
        params["min_spice"] = min_spice
    if max_spice is not None:
        params["max_spice"] = max_spice
    diet_constraints, _ = _extract_dietary_and_allergen_constraints(raw)
    params.update(diet_constraints)

    # Reset request clears temporary search constraints cleanly.
    if _is_reset_request(raw):
        return "clarify", {"_reset_constraints": True}, True, "I've cleared your previous search filters while keeping your profile safety settings active. What would you like to look for now?"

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

    # 5. Track / cancel order (supports natural-language latest & restaurant-based tracking!)
    is_track_phrase = (
        "track" in lower
        or "where is my order" in lower
        or "where's my order" in lower
        or ("order" in lower and any(p in lower for p in ("delivered", "status", "latest", "recent", "last order")))
    )
    if is_track_phrase and "cancel" not in lower:
        if not order_id_match:
            rest_q = _extract_track_restaurant_query(raw)
            if rest_q:
                params["restaurant_name"] = rest_q
            if any(p in lower for p in ("latest", "last", "recent", "most recent", "where is my order", "where's my order")):
                params["use_latest"] = True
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
    #     Exclude budget refinements like "make it under 200" or "make it cheaper" so they merge cleanly!
    is_budget_make = bool(budget_spec) or "cheaper" in lower or "faster" in lower
    if re.search(r"\b(make|change|set|update)\s+(it|that|this)\b", lower) and not is_budget_make:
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

    # 12b. Natural ordinal cart add ("add the second one", "add the first one")
    ord_idx = _extract_ordinal_index(raw)
    if ord_idx is not None and re.search(r"\b(add|order|pick|choose|take|select)\b", lower):
        last_dishes = memory_state.get("last_menu_dishes") or []
        if last_dishes:
            try:
                chosen = last_dishes[ord_idx]
                params["dish_id"] = chosen["id"]
                params["quantity"] = _extract_quantity(lower) or 1
                return "add_to_cart", params, False, None
            except IndexError:
                return (
                    "clarify",
                    params,
                    True,
                    f"I only showed {len(last_dishes)} option(s) — please pick a number between 1 and {len(last_dishes)}.",
                )
        return (
            "clarify",
            params,
            True,
            "I don't have a recent list of dishes to pick from yet. Tell me what you're craving and I'll find safe options!",
        )

    # 12c. Category & natural discovery queries ("something spicy", "street food", "show me more", "I'm hungry")
    cat_params = _extract_category_intent_params(raw)
    if cat_params is not None:
        if cat_params.get("_wants_more"):
            params["_wants_more"] = True
        else:
            for k, v in cat_params.items():
                if not k.startswith("_") and k not in params:
                    params[k] = v
            params["_is_category"] = True
            params.pop("query", None)
        params.setdefault("city", user_profile.get("city"))
        return "get_menu", params, False, None

    # 13. Add to cart by explicit dish_id or natural-language add/put-in-cart request
    has_add_intent = bool(
        dish_id_match
        or re.search(r"\badd\b", lower)
        and not re.search(r"\baddress\b", lower)
        or re.search(r"\bput\b.+\bcart\b", lower)
    )
    if has_add_intent:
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
    #     NOTE: Never treat explicit dietary/allergen queries OR follow-up edits as ambiguous!
    has_explicit_dietary = bool(
        params.get("jain_only")
        or params.get("vegan_only")
        or params.get("no_onion_garlic")
        or params.get("diet_filter")
        or params.get("exclude_allergens")
    )
    prev_constraints = memory_state.get("active_constraints") or {}
    is_followup = _is_followup_edit(raw, prev_constraints)
    if not has_explicit_dietary and not is_followup and (
        any(p in lower for p in _AMBIGUOUS_PHRASES)
        or (len(raw.split()) <= 2 and not city and not cuisine and not budget_spec)
    ):
        if any(kw in lower for kw in ("restaurant", "restaurants", "food", "places", "biryani", "dosa", "idly", "idli", "chaat", "chaatt", "chatt", "chat", "pani", "puri", "vada", "paneer", "prawn", "fish", "crab", "seafood", "chicken", "mutton", "dessert", "lunch", "dinner", "chinese", "south indian", "north indian")):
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

    # Follow-up edits with active constraints always route cleanly through dish discovery!
    if is_followup and (prev_constraints.get("query") or prev_constraints.get("cuisine")):
        swap = _extract_dish_replacement_phrase(raw)
        if swap:
            params["query"] = swap
        return "get_menu", params, False, None

    # 16. Dish/food request with filters -> search restaurants + menu to present safe options (never auto-order!)
    _DISH_TERMS = ("dosa", "idly", "idli", "vada", "chaat", "pani puri", "biryani", "curry", "rice", "dessert", "juice", "paneer", "prawn", "prawns", "fish", "crab", "shrimp", "seafood", "chicken", "mutton", "egg", "noodles", "tikka", "pizza", "sushi", "burger", "paratha", "chole", "sambar", "upma", "khichdi", "rasmalai", "brownie", "chikki", "salad", "dal", "dabeli", "pav")
    if any(
        kw in lower
        for kw in ("restaurant", "restaurants", "places", "open", "nearby")
    ) and not any(kw in lower for kw in _DISH_TERMS) and not budget_spec:
        return "search_restaurants", params, False, None

    # Dish discovery fallback (e.g., "I want to eat chaat", "I want Jain food", "without onion and garlic")
    qty = _extract_quantity(lower)
    if qty is not None and any(p in lower for p in ("plate", "plates", "bowl", "bowls", "cup", "cups", "serving", "servings", "i want")):
        params["quantity"] = qty
    dish_query = _extract_dish_phrase_for_add(raw)
    if dish_query:
        params["query"] = dish_query
    params.setdefault("city", user_profile.get("city"))
    return "get_menu", params, False, None


def _try_fast_deterministic_intent(message: str) -> tuple[str, dict[str, Any]] | None:
    """
    Fast deterministic router for strictly unambiguous, single-purpose commands
    so routine actions never pay a 5–13s Gemini round-trip (BUG 06).

    Actual cart and order operations STILL execute through authenticated,
    user-isolated MCP tools and shared commerce services.
    """
    cleaned = re.sub(r"[?.!,]+$", "", message.strip().lower()).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)

    if cleaned in {
        "show my cart",
        "view my cart",
        "view cart",
        "show cart",
        "my cart",
        "what's in my cart",
        "whats in my cart",
        "open my cart",
        "see my cart",
        "see cart",
    }:
        return "view_cart", {}

    if cleaned in {
        "track my latest order",
        "track my last order",
        "track my recent order",
        "track latest order",
        "track last order",
        "where is my order",
        "where's my order",
        "where is my latest order",
    }:
        return "track_order", {"use_latest": True}

    if cleaned in {
        "show recent orders",
        "show my recent orders",
        "my recent orders",
        "recent orders",
        "show my orders",
        "my orders",
        "order history",
    }:
        return "track_order", {"list_all": True}

    if cleaned in {
        "show my preferences",
        "my preferences",
        "view my preferences",
        "show my profile",
        "my profile",
        "what is my diet",
        "what are my allergies",
        "what are my restrictions",
    }:
        return "show_preferences", {}

    if cleaned in {"hi", "hello", "hey", "help", "what can you do", "menu help"}:
        return "greeting_or_help", {}

    # Unambiguous general availability questions (always clear prior dish constraint,
    # skip redundant 6–8s Gemini round-trip, and run real MCP search_restaurants!).
    avail_match = re.match(
        r"^(?:what(?:'s| is) (?:currently )?available|what restaurants are open|show (?:me )?open restaurants)"
        r"(?:\s+(?:in|near)\s+([a-zA-Z\s]+?))?(?:\s+right now|\s+now)?$",
        cleaned,
    )
    if avail_match:
        raw_city = (avail_match.group(1) or "").strip()
        city_val = _extract_city(f"in {raw_city}") if raw_city else None
        out_p: dict[str, Any] = {"_is_category": True, "_open_picks": True, "_general_discovery": True}
        if city_val:
            out_p["city"] = city_val
        return "search_restaurants", out_p

    return None


def _merge_turn_constraints(
    prev_constraints: dict[str, Any],
    turn_params: dict[str, Any],
    raw_message: str,
    intent: str,
    user_profile: dict[str, Any],
) -> tuple[str, dict[str, Any], dict[str, Any], bool]:
    """
    Single deterministic constraint-merger applied identically after BOTH Gemini
    and deterministic fallback classification.

    Preserves previous query/diet/allergen/city/budget/spice/ETA constraints
    during follow-up edits ('keep those same constraints', 'make it under ₹200',
    'something spicier', 'actually show dosa instead', 'show options only').
    Always enforces profile safety restrictions and prevents suggestions-only
    turns from ever mutating the cart or placing orders.

    Returns: `(effective_intent, effective_params, next_active_constraints, constraints_changed)`
    """
    lower = raw_message.lower()
    if turn_params.get("_reset_constraints") or _is_reset_request(raw_message):
        return intent, {}, {}, True

    # Only carry over constraints for discovery/edit/preview turns (never greeting/track/cancel/help).
    discovery_intents = {"search_restaurants", "get_menu", "add_to_cart", "preview_order"}
    prev = dict(prev_constraints or {})
    budget_spec = _extract_budget_spec(raw_message)
    suggestions_only_flag = bool(turn_params.get("suggestions_only") or _extract_suggestions_only(raw_message))
    swap_dish = _extract_dish_replacement_phrase(raw_message)
    is_followup = _is_followup_edit(raw_message, prev)

    # Extract explicit "cheaper" / "spicier" / "faster" modifiers cleanly.
    wants_spicier = "spicier" in lower or "more spicy" in lower or "make it spicy" in lower
    wants_milder = any(p in lower for p in ("less spicy", "milder", "not spicy", "not so spicy"))
    wants_cheaper = "cheaper" in lower
    wants_faster = "faster" in lower or "quicker" in lower

    # Treat explicit follow-up refinements as safe discovery updates even if an LLM picked search_restaurants or clarify.
    effective_intent = intent
    effective_params = dict(turn_params)
    if budget_spec:
        effective_params.update(budget_spec)

    if is_followup and (prev.get("query") or prev.get("cuisine") or prev.get("restaurant_id")):
        if effective_intent in {"search_restaurants", "clarify"} and (
            prev.get("query") or swap_dish or budget_spec or wants_spicier or wants_milder or wants_cheaper or wants_faster
        ):
            effective_intent = "get_menu"
            effective_params.pop("clarification_question", None)

    # Hard guardrail: suggestions-only / "do not add anything or order" NEVER mutates cart or orders!
    if suggestions_only_flag and effective_intent in {"add_to_cart", "modify_cart", "preview_order", "confirm_order", "confirm_high_value_order"}:
        effective_intent = "get_menu"
        if effective_params.get("dish_name") and not effective_params.get("query"):
            effective_params["query"] = effective_params.pop("dish_name")

    if effective_intent not in discovery_intents and not is_followup:
        return effective_intent, effective_params, prev, False

    # Decide whether this turn carries a new dish query.
    has_new_query = bool(effective_params.get("query") or effective_params.get("dish_name") or swap_dish)

    # Detect general discovery / availability questions ("What is currently available in Bangalore?"):
    # ALWAYS clear previous dish/cuisine/restaurant/budget/spice constraints while NEVER clearing
    # persistent profile diet/allergens!
    cat_detect = _extract_category_intent_params(raw_message) or {}
    is_general_discovery = bool(
        effective_params.get("_general_discovery")
        or cat_detect.get("_general_discovery")
        or (effective_params.get("_open_picks") and not has_new_query)
    )
    if is_general_discovery and not budget_spec and not swap_dish and not wants_cheaper and not wants_spicier and not wants_milder and not wants_faster:
        fresh: dict[str, Any] = {}
        if effective_params.get("city"):
            fresh["city"] = effective_params["city"]
        elif user_profile.get("city"):
            fresh["city"] = user_profile["city"]
        if effective_params.get("exclude_allergens"):
            fresh["exclude_allergens"] = sorted(set(effective_params["exclude_allergens"]))
        for flag in ("jain_only", "vegan_only", "no_onion_garlic"):
            if effective_params.get(flag):
                fresh[flag] = True
        fresh["_is_category"] = True
        fresh["_open_picks"] = True
        fresh["_general_discovery"] = True
        # Clear stale constraint keys explicitly from effective_params as well.
        for stale_key in (
            "query", "dish_name", "cuisine", "restaurant_id", "restaurant_name",
            "max_price", "max_subtotal", "max_total_budget", "budget_scope",
            "min_spice", "max_spice", "max_eta_minutes", "people_count", "per_person_budget",
        ):
            effective_params.pop(stale_key, None)
        for k, v in fresh.items():
            effective_params[k] = v
        # Keep stored memory clean (no internal flags or stale dish query!)
        stored_clean = {k: v for k, v in fresh.items() if not k.startswith("_")}
        return effective_intent, effective_params, stored_clean, stored_clean != prev

    # Decide whether to inherit prior active constraints or start a fresh constraint set.
    inherit_prev = bool(
        prev
        and (
            is_followup
            or (
                effective_intent in {"get_menu", "search_restaurants"}
                and (
                    not has_new_query
                    or bool(swap_dish)
                )
            )
            or (
                effective_intent == "preview_order"
                and (prev.get("max_total_budget") is not None or prev.get("max_subtotal") is not None)
            )
        )
    )

    merged: dict[str, Any] = dict(prev) if inherit_prev else {}
    # Always preserve allergen exclusions across follow-ups within the same conversation thread
    # when the user is modifying search criteria (never silently drop safety exclusions!).
    if inherit_prev and prev.get("exclude_allergens"):
        merged["exclude_allergens"] = sorted(
            set(prev.get("exclude_allergens") or [])
            | set(effective_params.get("exclude_allergens") or [])
        )

    # Replace dish query ONLY when explicitly specified or swapped.
    if swap_dish:
        merged["query"] = swap_dish
        merged.pop("restaurant_id", None)
        merged.pop("restaurant_name", None)
        if not effective_params.get("cuisine"):
            merged.pop("cuisine", None)
    elif effective_params.get("query"):
        # Clean stray filler words out of LLM query on follow-ups ("same constraints" etc.)
        cleaned_q = _extract_dish_phrase_for_add(str(effective_params["query"]))
        if cleaned_q:
            merged["query"] = cleaned_q
        elif not inherit_prev:
            merged.pop("query", None)
    elif effective_params.get("dish_name"):
        merged["query"] = str(effective_params["dish_name"]).strip()

    if "something else" in lower and not swap_dish and not effective_params.get("query"):
        merged.pop("query", None)

    for key in (
        "city",
        "cuisine",
        "restaurant_id",
        "restaurant_name",
        "diet_filter",
        "quantity",
        "max_eta_minutes",
        "people_count",
        "per_person_budget",
    ):
        if effective_params.get(key) is not None:
            merged[key] = effective_params[key]

    # Dietary tightening flags
    for flag in ("jain_only", "vegan_only", "no_onion_garlic"):
        if effective_params.get(flag):
            merged[flag] = True

    # Merge explicit allergens (union; never relax within same search edit)
    if effective_params.get("exclude_allergens"):
        merged["exclude_allergens"] = sorted(
            set(merged.get("exclude_allergens") or [])
            | set(effective_params.get("exclude_allergens") or [])
        )

    # Handle explicit budget updates cleanly (clearing conflicting scope keys!).
    if budget_spec:
        merged["budget_scope"] = budget_spec["budget_scope"]
        merged["max_price"] = budget_spec.get("max_price")
        merged["max_subtotal"] = budget_spec.get("max_subtotal")
        merged["max_total_budget"] = budget_spec.get("max_total_budget")
        if budget_spec.get("people_count"):
            merged["people_count"] = budget_spec["people_count"]
            merged["per_person_budget"] = budget_spec["per_person_budget"]
    elif effective_params.get("max_total_budget") is not None:
        merged["budget_scope"] = effective_params.get("budget_scope") or "total_with_delivery"
        merged["max_total_budget"] = float(effective_params["max_total_budget"])
        merged["max_price"] = None
        merged["max_subtotal"] = None
    elif effective_params.get("max_subtotal") is not None:
        merged["budget_scope"] = "subtotal"
        merged["max_subtotal"] = float(effective_params["max_subtotal"])
        merged["max_price"] = None
        merged["max_total_budget"] = None
    elif effective_params.get("max_price") is not None:
        # Preserve explicit per-dish scope from category intents or "each"/"per dish".
        if effective_params.get("budget_scope") == "dish" or re.search(r"\b(each|per\s+dish|per\s+item|dish\s+price)\b", lower):
            merged["budget_scope"] = "dish"
            merged["max_price"] = float(effective_params["max_price"])
            merged["max_total_budget"] = None
            merged["max_subtotal"] = None
        else:
            merged["budget_scope"] = "total_with_delivery"
            merged["max_total_budget"] = float(effective_params["max_price"])
            merged["max_price"] = None
            merged["max_subtotal"] = None

    if wants_cheaper:
        cur_total = merged.get("max_total_budget") or merged.get("max_price") or user_profile.get("budget")
        if cur_total:
            new_cap = round(max(50.0, float(cur_total) * 0.8), 0)
            merged["budget_scope"] = "total_with_delivery"
            merged["max_total_budget"] = new_cap
            merged["max_price"] = None
            merged["max_subtotal"] = None

    if wants_spicier:
        prev_min = int(merged.get("min_spice") or 2)
        merged["min_spice"] = min(5, max(3, prev_min + 1))
        if merged.get("max_spice") is not None and int(merged["max_spice"]) < merged["min_spice"]:
            merged.pop("max_spice", None)
    elif wants_milder:
        merged["max_spice"] = 2
        merged.pop("min_spice", None)
        if effective_intent == "get_menu":
            effective_params["action"] = "refine_spice"
    else:
        if effective_params.get("min_spice") is not None:
            merged["min_spice"] = effective_params["min_spice"]
        if effective_params.get("max_spice") is not None:
            merged["max_spice"] = effective_params["max_spice"]

    if wants_faster and effective_params.get("max_eta_minutes") is None:
        prev_eta = merged.get("max_eta_minutes")
        merged["max_eta_minutes"] = max(20, int(prev_eta) - 10) if prev_eta else 35

    if suggestions_only_flag:
        merged["suggestions_only"] = True
    elif not is_followup and effective_intent == "add_to_cart":
        merged["suggestions_only"] = False

    # Copy merged constraint fields back into `effective_params` for downstream execution.
    if effective_params.get("_wants_more"):
        merged.pop("query", None)
    if effective_params.get("_general_discovery") and effective_intent == "search_restaurants":
        effective_params.pop("query", None)
    if effective_params.get("_is_category"):
        merged.pop("query", None)
        effective_params.pop("query", None)
    for key in (
        "query",
        "city",
        "cuisine",
        "restaurant_id",
        "restaurant_name",
        "diet_filter",
        "jain_only",
        "vegan_only",
        "no_onion_garlic",
        "exclude_allergens",
        "quantity",
        "max_price",
        "max_subtotal",
        "max_total_budget",
        "budget_scope",
        "people_count",
        "per_person_budget",
        "min_spice",
        "max_spice",
        "max_eta_minutes",
        "suggestions_only",
    ):
        if key in merged and merged[key] is not None:
            effective_params[key] = merged[key]
        elif key in {"max_price", "max_subtotal", "max_total_budget"} and key in merged and merged[key] is None:
            effective_params.pop(key, None)

    changed = merged != prev
    return effective_intent, effective_params, merged, changed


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

        # Fast deterministic routing for strictly unambiguous commands (BUG 06).
        # Skips redundant LLM call while preserving MCP tool execution & memory.
        timing = dict(state.get("timing_ms") or {})
        calls_made = int(state.get("gemini_calls_made") or 0)

        fast_route = _try_fast_deterministic_intent(msg)
        if fast_route is not None:
            fast_intent, fast_params = fast_route
            fast_intent, fast_params, next_active, constraints_changed = _merge_turn_constraints(
                prev_constraints=mem.get("active_constraints") or {},
                turn_params=fast_params,
                raw_message=msg,
                intent=fast_intent,
                user_profile=profile,
            )
            if constraints_changed:
                mem["active_constraints"] = next_active
            timing["intent_llm_ms"] = 0.0
            return {
                "intent": fast_intent,
                "extracted_params": fast_params,
                "needs_clarification": False,
                "clarification_question": None,
                "engine_used": "deterministic_router",
                "fallback_reason": None,
                "timing_ms": timing,
                "gemini_calls_made": calls_made,
                "updated_memory_state": mem,
            }

        # Try Gemini Flash first when configured (single cached call, thinking_budget=0).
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

        # ALWAYS merge deterministic dietary/allergen safety exclusions extracted from raw user text
        # so an LLM mistake can NEVER drop "jain", "vegan", "no onion/garlic", or "no peanut"!
        text_constraints, _ = _extract_dietary_and_allergen_constraints(msg)

        if gemini_result is not None:
            intent = str(gemini_result.get("intent"))
            needs_clar = intent == "clarify"
            clar_q = gemini_result.get("clarification_question")
            params = {
                k: v for k, v in gemini_result.items()
                if k not in {"intent", "clarification_question"} and v is not None
            }
            # Merge deterministic dietary/allergen constraints strictly (never relax)
            if text_constraints.get("jain_only"):
                params["jain_only"] = True
            if text_constraints.get("vegan_only"):
                params["vegan_only"] = True
            if text_constraints.get("no_onion_garlic"):
                params["no_onion_garlic"] = True
            # Explicit diet filter from user text ALWAYS overrides Gemini's diet_filter
            # for this turn (saved profile restrictions remain strictest on the backend).
            if text_constraints.get("diet_filter"):
                params["diet_filter"] = text_constraints["diet_filter"]
            merged_excl = sorted(
                set(params.get("exclude_allergens") or [])
                | set(text_constraints.get("exclude_allergens") or [])
            )
            if merged_excl:
                params["exclude_allergens"] = merged_excl
            # Clean negated/diet-only strings out of LLM `query` (e.g. 'Jain food' -> None)
            if params.get("query") and not _extract_dish_phrase_for_add(str(params["query"])):
                params.pop("query", None)
            # Deterministic constraint merge (identical for Gemini & fallback paths!)
            prev_active = dict(mem.get("active_constraints") or {})
            intent, params, next_active, changed = _merge_turn_constraints(
                prev_active, params, msg, intent, profile
            )
            mem["active_constraints"] = next_active
            if changed and (
                prev_active.get("max_total_budget") != next_active.get("max_total_budget")
                or prev_active.get("city") != next_active.get("city")
                or prev_active.get("quantity") != next_active.get("quantity")
            ):
                mem.pop("pending_confirmation_id", None)
                mem.pop("pending_confirmation_total", None)
                mem.pop("awaiting_confirmation_stage", None)
            needs_clar = intent == "clarify"
            # Deterministic safety guard: never blindly modify quantity without a known dish.
            if intent == "modify_cart" and params.get("action") == "set_quantity" and not mem.get("last_dish_id"):
                intent = "clarify"
                needs_clar = True
                clar_q = "Which dish would you like to update? Please add or name a dish first."
            # Deterministic guard: if user says "place my order" with NO pending preview, always preview first.
            if (
                intent in {"confirm_order", "confirm_high_value_order"}
                and not mem.get("pending_confirmation_id")
            ) or (
                not mem.get("pending_confirmation_id")
                and any(p in msg.lower() for p in ("place my order", "place order", "preview order", "checkout"))
                and not _extract_suggestions_only(msg)
            ):
                intent = "preview_order"
                needs_clar = False
            # Deterministic guard: explicit "make it <qty>" with an active last dish never drops action/quantity.
            if (
                mem.get("last_dish_id")
                and re.search(r"\b(make|change|set|update)\s+(it|that|this)\b", msg.lower())
                and not _extract_budget_spec(msg)
                and not any(p in msg.lower() for p in ("spicy", "milder", "mild", "cheaper", "faster"))
            ):
                q_val = _extract_quantity(msg)
                if q_val is not None:
                    intent = "modify_cart"
                    params["action"] = "set_quantity"
                    params["quantity"] = q_val
                    needs_clar = False
            return {
                "intent": intent,
                "extracted_params": params,
                "needs_clarification": needs_clar,
                "clarification_question": clar_q,
                "engine_used": "gemini",
                "fallback_reason": None,
                "updated_memory_state": mem,
                "timing_ms": timing,
                "gemini_calls_made": calls_made,
            }

        # Transparent deterministic fallback.
        intent, params, needs_clar, clar_q = _deterministic_classify(msg, profile, mem)
        prev_active = dict(mem.get("active_constraints") or {})
        intent, params, next_active, changed = _merge_turn_constraints(
            prev_active, params, msg, intent, profile
        )
        mem["active_constraints"] = next_active
        if changed and (
            prev_active.get("max_total_budget") != next_active.get("max_total_budget")
            or prev_active.get("city") != next_active.get("city")
            or prev_active.get("quantity") != next_active.get("quantity")
        ):
            mem.pop("pending_confirmation_id", None)
            mem.pop("pending_confirmation_total", None)
            mem.pop("awaiting_confirmation_stage", None)
        needs_clar = intent == "clarify" and not (
            params.get("query") and _is_followup_edit(msg, prev_active)
        )
        if not needs_clar and intent == "clarify":
            intent = "get_menu"
            clar_q = None
        return {
            "intent": intent,
            "extracted_params": params,
            "needs_clarification": needs_clar,
            "clarification_question": clar_q,
            "engine_used": "deterministic_fallback",
            "fallback_reason": fallback_reason,
            "updated_memory_state": mem,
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
            or intent in {
                "clarify",
                "greeting_or_help",
                "show_preferences",
                "prompt_injection_attempt",
                "decline_order",
            }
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
        restaurant_cards: list[dict[str, Any]] = []
        dish_cards: list[dict[str, Any]] = []
        order_options: list[dict[str, Any]] = []
        order_result = state.get("order_result")

        # Unified per-turn safety & budget constraints (strictly intersected with user profile on backend!)
        turn_diet = params.get("diet_filter") or params.get("diet")
        turn_jain = bool(params.get("jain_only") or profile.get("diet") == "jain")
        turn_vegan = bool(params.get("vegan_only") or profile.get("is_vegan") or profile.get("diet") == "vegan")
        turn_nog = bool(params.get("no_onion_garlic") or turn_jain)
        # Always include authenticated profile allergens alongside per-turn allergens
        # so BOTH backend enforcement AND execution traces explicitly show them!
        merged_turn_algs = sorted(
            {
                str(a).strip().lower()
                for a in (list(profile.get("allergens") or []) + list(params.get("exclude_allergens") or []))
                if str(a).strip()
            }
        )
        turn_excl_algs = merged_turn_algs or None
        turn_max_price = params.get("max_price")
        turn_max_subtotal = params.get("max_subtotal")
        turn_max_total_budget = params.get("max_total_budget")
        turn_budget_scope = params.get("budget_scope")
        turn_qty = int(params.get("quantity") or 1)
        suggestions_only = bool(params.get("suggestions_only"))

        # Fetch live cart subtotal via authenticated commerce service (same DB session,
        # skips redundant extra MCP session spin-up saving ~1.5–2s on Render/Neon!).
        existing_cart_subtotal = 0.0
        if (turn_max_total_budget is not None or turn_max_subtotal is not None) and intent in {"search_restaurants", "get_menu"}:
            live_cart = commerce.view_cart(db, user)
            if live_cart and int(live_cart.item_count or 0) > 0:
                existing_cart_subtotal = float(live_cart.subtotal or 0.0)

        # --- search_restaurants ---
        if intent == "search_restaurants":
            search_args = {
                "query": params.get("query"),
                "city": params.get("city") or (None if params.get("query") else profile.get("city")),
                "cuisine": params.get("cuisine"),
                "is_open": True,
                "max_eta_minutes": params.get("max_eta_minutes"),
                "diet": turn_diet,
                "jain_only": turn_jain or None,
                "vegan_only": turn_vegan or None,
                "no_onion_garlic": turn_nog or None,
                "exclude_allergens": turn_excl_algs,
                "limit": 8,
            }
            ok, data, trace = mcp_client.call_tool("search_restaurants", search_args)
            traces.append(trace)
            if ok and data is not None:
                outputs["search_restaurants"] = data
                rests = data.get("restaurants") or []
                total_rests_found = int(data.get("total", len(rests)))
                restaurant_cards = list(rests[:4])
                outputs["search_restaurants_total_found"] = total_rests_found
                mem["last_search_results"] = [
                    {"id": r["id"], "name": r["name"], "cuisine": r["cuisine"], "rating": r["rating"]}
                    for r in rests[:4]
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
                # When query is a food/dish term (e.g. "chaat", "idly", "pani puri", "seafood"), also search actual dishes!
                q_str = (params.get("query") or "").strip()
                if q_str and len(q_str.split()) <= 3:
                    eff_city = params.get("city") or profile.get("city")
                    d_ok, d_data, d_trace = call_dish_search_service(
                        db=db,
                        user=user,
                        query=q_str,
                        city=eff_city,
                        cuisine=params.get("cuisine"),
                        diet=turn_diet,
                        jain_only=turn_jain,
                        vegan_only=turn_vegan,
                        no_onion_garlic=turn_nog,
                        exclude_allergens=turn_excl_algs,
                        max_price=turn_max_price,
                        max_subtotal=turn_max_subtotal,
                        max_total_budget=turn_max_total_budget,
                        quantity=turn_qty,
                        existing_cart_subtotal=existing_cart_subtotal,
                        min_spice=params.get("min_spice"),
                        max_spice=params.get("max_spice"),
                        max_eta_minutes=params.get("max_eta_minutes"),
                        strict_dish_name=True,
                        limit=6,
                    )
                    if d_ok and d_data:
                        traces.append(d_trace)
                        sugg_qty = turn_qty
                        found_d = d_data.get("dishes") or []
                        if found_d:
                            dish_cards = [
                                {**d, "suggested_quantity": sugg_qty}
                                for d in found_d
                            ]
                            outputs["discovered_dishes"] = dish_cards
                            mem["last_menu_dishes"] = [
                                {"id": d["id"], "name": d["name"], "price": d["price"], "spice_level": d["spice_level"]}
                                for d in dish_cards[:10]
                            ]
                            # If restaurant search by dish term was empty, hydrate ONLY matching restaurants!
                            if not rests:
                                seen_rids = []
                                for d in dish_cards:
                                    if d.get("restaurant_id") and d["restaurant_id"] not in seen_rids:
                                        seen_rids.append(d["restaurant_id"])
                                sr2_ok, sr2_data, sr2_trace = mcp_client.call_tool(
                                    "search_restaurants",
                                    {
                                        "city": eff_city,
                                        "is_open": True,
                                        "diet": turn_diet,
                                        "jain_only": turn_jain or None,
                                        "vegan_only": turn_vegan or None,
                                        "no_onion_garlic": turn_nog or None,
                                        "exclude_allergens": turn_excl_algs,
                                        "limit": 30,
                                    },
                                )
                                traces.append(sr2_trace)
                                if sr2_ok and sr2_data:
                                    by_id = {r["id"]: r for r in (sr2_data.get("restaurants") or [])}
                                    restaurant_cards = [by_id[rid] for rid in seen_rids if rid in by_id][:4]
                                    outputs["search_restaurants"] = {
                                        "total": len(restaurant_cards),
                                        "restaurants": restaurant_cards,
                                    }
                                    outputs["search_restaurants_total_found"] = len(restaurant_cards)
                        elif not rests:
                            # No matching restaurants AND no safe/affordable matching dishes — record full
                            # diagnostics (including cross-city dietary/allergen notes) AND fetch dynamic
                            # eligible alternatives so Gemini and deterministic paths behave identically!
                            diag_sr = {
                                "query": q_str,
                                "cuisine": params.get("cuisine"),
                                "city": eff_city,
                                "total_db_matches": int(d_data.get("total_db_matches") or 0),
                                "closed_matches": int(d_data.get("closed_matches") or 0),
                                "city_closed_matches": int(d_data.get("city_closed_matches") or 0),
                                "available_in_cities": list(d_data.get("available_in_cities") or []),
                                "other_city_safety_notes": list(d_data.get("other_city_safety_notes") or []),
                                "city_matches": int(d_data.get("city_matches") or 0),
                                "excluded_by_safety": int(d_data.get("excluded_by_safety") or 0),
                                "missing_allergen_matches": int(d_data.get("missing_allergen_matches") or 0),
                                "diet_excluded_matches": int(d_data.get("diet_excluded_matches") or 0),
                                "allergen_excluded_matches": int(d_data.get("allergen_excluded_matches") or 0),
                                "excluded_by_filters": int(d_data.get("excluded_by_filters") or 0),
                                "excluded_by_budget": int(d_data.get("excluded_by_budget") or 0),
                                "budget_rejections": list(d_data.get("budget_rejections") or []),
                                "max_total_budget": turn_max_total_budget,
                                "max_price": turn_max_price,
                                "max_subtotal": turn_max_subtotal,
                                "budget_scope": turn_budget_scope,
                                "excluded_reasons": list(d_data.get("excluded_reasons") or []),
                            }
                            outputs["dish_search_diagnostics"] = diag_sr
                            outputs["discovered_dishes"] = []
                            outputs["query_no_match"] = q_str
                            restaurant_cards = []
                            dish_cards = []
                            should_suggest_alts = bool(
                                diag_sr["excluded_by_budget"] == 0
                                and params.get("max_eta_minutes") is None
                                and not (diag_sr["excluded_by_safety"] > 0 and turn_max_total_budget is not None)
                            )
                            if should_suggest_alts:
                                alt_ok, alt_data, alt_trace = call_recommendations_service(
                                    db=db,
                                    user=user,
                                    city=eff_city,
                                    max_price=turn_max_price,
                                    max_total_budget=turn_max_total_budget,
                                    existing_cart_subtotal=existing_cart_subtotal,
                                    min_spice=params.get("min_spice"),
                                    max_spice=params.get("max_spice"),
                                    jain_only=turn_jain,
                                    vegan_only=turn_vegan,
                                    no_onion_garlic=turn_nog,
                                    exclude_allergens=turn_excl_algs,
                                    exclude_dish_terms=[q_str],
                                    limit=3,
                                )
                                if alt_ok and alt_data and alt_data.get("recommendations"):
                                    traces.append(alt_trace)
                                    alt_dishes = [
                                        {**r["dish"], "suggested_quantity": turn_qty}
                                        for r in alt_data["recommendations"]
                                    ]
                                    outputs["alternative_dishes"] = alt_dishes
                                    mem["last_menu_dishes"] = [
                                        {"id": d["id"], "name": d["name"], "price": d["price"], "spice_level": d["spice_level"]}
                                        for d in alt_dishes
                                    ]
            else:
                outputs["error"] = trace.get("error")

        # --- get_menu (direct restaurant OR safe dish discovery across city) ---
        elif intent == "get_menu":
            rest_id = params.get("restaurant_id")
            if not rest_id and params.get("action") == "refine_spice" and mem.get("active_restaurant_id"):
                rest_id = mem["active_restaurant_id"]
            if params.get("max_spice") is not None:
                mem["preferred_spice_max"] = params["max_spice"]
            max_spice = params.get("max_spice")
            if max_spice is None and params.get("action") == "refine_spice":
                max_spice = 2
            sugg_qty = int(params.get("quantity") or 1)

            if rest_id:
                menu_args = {
                    "restaurant_id": rest_id,
                    "veg_type": turn_diet,
                    "jain_only": turn_jain,
                    "vegan_only": turn_vegan,
                    "no_onion_garlic": turn_nog,
                    "exclude_allergens": turn_excl_algs,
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
                    if rest:
                        restaurant_cards = [rest]
                    dish_cards = [
                        {**d, "suggested_quantity": sugg_qty}
                        for d in (data.get("dishes") or [])[:8]
                    ]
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
                query_text = (params.get("query") or "").strip()
                eff_city = params.get("city") or profile.get("city")
            # Track previously shown dishes so "show me more" / "what else" never repeats them!
            if params.get("_wants_more"):
                prev_shown = list(mem.get("shown_base_dishes") or [])
                alt_ok, alt_data, alt_trace = call_recommendations_service(
                    db=db,
                    user=user,
                    city=params.get("city") or profile.get("city"),
                    cuisine=params.get("cuisine"),
                    max_price=turn_max_price,
                    max_total_budget=turn_max_total_budget,
                    existing_cart_subtotal=existing_cart_subtotal,
                    min_spice=params.get("min_spice"),
                    max_spice=max_spice,
                    jain_only=turn_jain,
                    vegan_only=turn_vegan,
                    no_onion_garlic=turn_nog,
                    exclude_allergens=turn_excl_algs,
                    exclude_dish_terms=prev_shown,
                    limit=4,
                )
                traces.append(alt_trace)
                recs = (alt_data or {}).get("recommendations") or [] if alt_ok else []
                # If the current cuisine has no unshown dishes left, broaden to other cuisines
                # in the same city while preserving ALL safety, allergen, budget, and spice rules.
                if not recs and params.get("cuisine"):
                    alt_ok2, alt_data2, alt_trace2 = call_recommendations_service(
                        db=db,
                        user=user,
                        city=params.get("city") or profile.get("city"),
                        cuisine=None,
                        max_price=turn_max_price,
                        max_total_budget=turn_max_total_budget,
                        existing_cart_subtotal=existing_cart_subtotal,
                        min_spice=params.get("min_spice"),
                        max_spice=max_spice,
                        jain_only=turn_jain,
                        vegan_only=turn_vegan,
                        no_onion_garlic=turn_nog,
                        exclude_allergens=turn_excl_algs,
                        exclude_dish_terms=prev_shown,
                        limit=4,
                    )
                    traces.append(alt_trace2)
                    if alt_ok2:
                        recs = (alt_data2 or {}).get("recommendations") or []
                if recs:
                    dish_cards = [{**r["dish"], "suggested_quantity": sugg_qty} for r in recs]
                    outputs["discovered_dishes"] = dish_cards
                    outputs["is_dynamic_more"] = True
                    new_bases = [_base_dish_name(d["name"]) for d in dish_cards]
                    mem["shown_base_dishes"] = list(dict.fromkeys(prev_shown + new_bases))[-20:]
                    mem["last_menu_dishes"] = [
                        {"id": d["id"], "name": d["name"], "price": d["price"], "spice_level": d["spice_level"]}
                        for d in dish_cards[:10]
                    ]
                    mem["active_restaurant_id"] = dish_cards[0].get("restaurant_id")
                    mem["active_restaurant_name"] = dish_cards[0].get("restaurant_name")
                else:
                    outputs["no_more_options"] = True
                return {
                    "tool_traces": traces,
                    "guardrail_events": events,
                    "tool_outputs": outputs,
                    "cart_snapshot": cart_snapshot,
                    "order_result": order_result,
                    "restaurant_cards": [],
                    "dish_cards": dish_cards,
                    "order_options": order_options,
                    "updated_memory_state": mem,
                }

            else:
                query_text = (params.get("query") or "").strip()
                eff_city = params.get("city") or profile.get("city")
                # Fast cross-restaurant real-DB dish search (strictly enforces all guardrails + budget!)
                d_ok, d_data, d_trace = call_dish_search_service(
                    db=db,
                    user=user,
                    query=query_text or None,
                    city=eff_city,
                    cuisine=params.get("cuisine"),
                    diet=turn_diet,
                    jain_only=turn_jain,
                    vegan_only=turn_vegan,
                    no_onion_garlic=turn_nog,
                    exclude_allergens=turn_excl_algs,
                    max_price=turn_max_price,
                    max_subtotal=turn_max_subtotal,
                    max_total_budget=turn_max_total_budget,
                    quantity=sugg_qty,
                    existing_cart_subtotal=existing_cart_subtotal,
                    min_spice=params.get("min_spice"),
                    max_spice=max_spice,
                    max_eta_minutes=params.get("max_eta_minutes"),
                    strict_dish_name=bool(query_text),
                    limit=8,
                )
                traces.append(d_trace)
                found_dishes = (d_data or {}).get("dishes") or [] if d_ok else []

                if found_dishes:
                    # For category requests with no specific dish query, diversify in-memory across
                    # restaurants and base dish names — avoids a redundant DB scan (~150–450ms) and
                    # strictly preserves ALL ETA, budget, spice, diet, and allergen filters!
                    if not query_text and params.get("_is_category") and len(found_dishes) > 1:
                        diverse: list[dict[str, Any]] = []
                        rest_counts: dict[str, int] = {}
                        seen_bases: set[str] = set()
                        for cand in found_dishes:
                            rid = str(cand.get("restaurant_id") or "")
                            bname = _base_dish_name(cand.get("name", ""))
                            if bname not in seen_bases and rest_counts.get(rid, 0) < 1:
                                diverse.append(cand)
                                seen_bases.add(bname)
                                rest_counts[rid] = rest_counts.get(rid, 0) + 1
                        if len(diverse) < min(5, len(found_dishes)):
                            used_ids = {d["id"] for d in diverse}
                            for cand in found_dishes:
                                if cand["id"] not in used_ids:
                                    diverse.append(cand)
                                    used_ids.add(cand["id"])
                                if len(diverse) >= 5:
                                    break
                        found_dishes = diverse
                    dish_cards = [{**d, "suggested_quantity": sugg_qty} for d in found_dishes[:6]]
                    outputs["discovered_dishes"] = dish_cards
                    outputs["suggested_quantity"] = sugg_qty
                    outputs["budget_context"] = {
                        "budget_scope": turn_budget_scope,
                        "max_price": turn_max_price,
                        "max_subtotal": turn_max_subtotal,
                        "max_total_budget": turn_max_total_budget,
                        "suggestions_only": suggestions_only,
                    }
                    # Track shown base names for follow-ups like "show me more"
                    prev_shown = list(mem.get("shown_base_dishes") or [])
                    new_bases = [_base_dish_name(d["name"]) for d in dish_cards]
                    mem["shown_base_dishes"] = list(dict.fromkeys(prev_shown + new_bases))[-20:]
                    # Hydrate ONLY the open restaurants that own those verified safe dishes!
                    seen_rest_ids: list[str] = []
                    for d in dish_cards:
                        rid = d.get("restaurant_id")
                        if rid and rid not in seen_rest_ids:
                            seen_rest_ids.append(rid)
                    sr_ok, sr_data, sr_trace = mcp_client.call_tool(
                        "search_restaurants",
                        {
                            "city": eff_city,
                            "is_open": True,
                            "diet": turn_diet,
                            "jain_only": turn_jain or None,
                            "vegan_only": turn_vegan or None,
                            "no_onion_garlic": turn_nog or None,
                            "exclude_allergens": turn_excl_algs,
                            "limit": 40,
                        },
                    )
                    traces.append(sr_trace)
                    if sr_ok and sr_data:
                        rest_by_id = {r["id"]: r for r in (sr_data.get("restaurants") or [])}
                        restaurant_cards = [rest_by_id[rid] for rid in seen_rest_ids if rid in rest_by_id][:4]
                        for r in restaurant_cards:
                            if r.get("prompt_injection_detected"):
                                events.append(
                                    {
                                        "check": "prompt_injection_data",
                                        "status": "warning",
                                        "detail": f"Ignored untrusted instruction text in '{r.get('name')}'.",
                                    }
                                )
                    mem["active_restaurant_id"] = dish_cards[0].get("restaurant_id")
                    mem["active_restaurant_name"] = dish_cards[0].get("restaurant_name")
                    mem["last_menu_dishes"] = [
                        {"id": d["id"], "name": d["name"], "price": d["price"], "spice_level": d["spice_level"]}
                        for d in dish_cards[:10]
                    ]
                    events.append(
                        {
                            "check": "diet_allergen_filter",
                            "status": "passed",
                            "detail": (
                                f"Verified {len(dish_cards)} safe dish(es) for "
                                f"diet='{profile.get('diet')}', allergens={profile.get('allergens', [])}."
                            ),
                        }
                    )
                else:
                    # NO safe/affordable matching dish found! Capture exact root-cause diagnostics.
                    diag = {
                        "query": query_text,
                        "cuisine": params.get("cuisine"),
                        "city": eff_city,
                        "total_db_matches": int((d_data or {}).get("total_db_matches") or 0),
                        "closed_matches": int((d_data or {}).get("closed_matches") or 0),
                        "city_closed_matches": int((d_data or {}).get("city_closed_matches") or 0),
                        "available_in_cities": list((d_data or {}).get("available_in_cities") or []),
                        "other_city_safety_notes": list((d_data or {}).get("other_city_safety_notes") or []),
                        "city_matches": int((d_data or {}).get("city_matches") or 0),
                        "excluded_by_safety": int((d_data or {}).get("excluded_by_safety") or 0),
                        "missing_allergen_matches": int((d_data or {}).get("missing_allergen_matches") or 0),
                        "diet_excluded_matches": int((d_data or {}).get("diet_excluded_matches") or 0),
                        "allergen_excluded_matches": int((d_data or {}).get("allergen_excluded_matches") or 0),
                        "excluded_by_filters": int((d_data or {}).get("excluded_by_filters") or 0),
                        "excluded_by_budget": int((d_data or {}).get("excluded_by_budget") or 0),
                        "budget_rejections": list((d_data or {}).get("budget_rejections") or []),
                        "max_total_budget": turn_max_total_budget,
                        "max_price": turn_max_price,
                        "max_subtotal": turn_max_subtotal,
                        "budget_scope": turn_budget_scope,
                        "excluded_reasons": list((d_data or {}).get("excluded_reasons") or []),
                    }
                    outputs["dish_search_diagnostics"] = diag
                    outputs["discovered_dishes"] = []
                    outputs["query_no_match"] = query_text
                    restaurant_cards = []
                    dish_cards = []

                    # Fetch dynamic, verified alternatives from eligible open kitchens — NEVER
                    # re-suggesting the rejected dish! Skip auto-attaching dishes for strict
                    # explicit total-budget rejections so zero unaffordable items leak into cards.
                    should_suggest_alts = bool(
                        diag["excluded_by_budget"] == 0
                        and params.get("max_eta_minutes") is None
                        and not (diag["excluded_by_safety"] > 0 and turn_max_total_budget is not None)
                    )
                    if should_suggest_alts:
                        excl_terms = [t for t in [query_text] if t]
                        alt_ok, alt_data, alt_trace = call_recommendations_service(
                            db=db,
                            user=user,
                            city=eff_city,
                            max_price=turn_max_price,
                            max_total_budget=turn_max_total_budget,
                            existing_cart_subtotal=existing_cart_subtotal,
                            min_spice=params.get("min_spice"),
                            max_spice=max_spice,
                            jain_only=turn_jain,
                            vegan_only=turn_vegan,
                            no_onion_garlic=turn_nog,
                            exclude_allergens=turn_excl_algs,
                            exclude_dish_terms=excl_terms,
                            limit=3,
                        )
                        if alt_ok and alt_data and alt_data.get("recommendations"):
                            traces.append(alt_trace)
                            alt_dishes = [
                                {**r["dish"], "suggested_quantity": sugg_qty}
                                for r in alt_data["recommendations"]
                            ]
                            outputs["alternative_dishes"] = alt_dishes
                            mem["last_menu_dishes"] = [
                                {"id": d["id"], "name": d["name"], "price": d["price"], "spice_level": d["spice_level"]}
                                for d in alt_dishes
                            ]

                    if diag["excluded_by_budget"] > 0:
                        events.append(
                            {
                                "check": "budget_enforcement",
                                "status": "blocked",
                                "detail": (
                                    f"Excluded {diag['excluded_by_budget']} safe dish(es) exceeding the active budget "
                                    f"(including delivery where applicable)."
                                ),
                            }
                        )
                    elif diag["excluded_by_safety"] > 0:
                        events.append(
                            {
                                "check": "diet_allergen_filter",
                                "status": "blocked",
                                "detail": (
                                    f"Excluded {diag['excluded_by_safety']} matching dish(es) for "
                                    f"'{query_text or 'your query'}' due to: "
                                    f"{', '.join(diag['excluded_reasons']) or 'dietary/allergen rules'}."
                                ),
                            }
                        )
                    elif diag["total_db_matches"] == 0 and query_text:
                        events.append(
                            {
                                "check": "dish_relevance",
                                "status": "info",
                                "detail": f"No matching menu item found for '{query_text}'.",
                            }
                        )

        # --- add_to_cart ---
        elif intent == "add_to_cart":
            qty = int(params.get("quantity") or 1)
            dish_id = params.get("dish_id")
            dish_name_query = (params.get("dish_name") or "").strip()
            eff_city = params.get("city") or profile.get("city")

            # Explicit dish_id -> call official MCP add_to_cart directly (preserves all guardrails).
            if dish_id:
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
                    if isinstance(mem.get("active_constraints"), dict):
                        mem["active_constraints"].pop("query", None)
                        mem["active_constraints"]["restaurant_id"] = data.get("restaurant_id")
                    added_item = next(
                        (i for i in (data.get("items") or []) if i["dish_id"] == dish_id), None
                    )
                    if added_item:
                        mem["last_dish_name"] = added_item["dish_name"]
                        mem["last_dish_qty"] = added_item["quantity"]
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
            else:
                # Natural-language named dish lookup with alias normalization & city-wide fallback.
                # NEVER auto-adds an unverified/ambiguous dish; shows restaurant, price, and safety info!
                vc_ok, vc_data, vc_trace = mcp_client.call_tool("view_cart", {})
                traces.append(vc_trace)
                cart_rest_id = (
                    vc_data.get("restaurant_id")
                    if (vc_ok and vc_data and vc_data.get("item_count", 0) > 0)
                    else None
                )
                active_rest_id = cart_rest_id or mem.get("active_restaurant_id")
                safe_matches: list[dict[str, Any]] = []
                used_city_fallback = False

                # Step 1: Check currently selected restaurant via real MCP get_menu (if any).
                if active_rest_id:
                    gm_ok, gm_data, gm_trace = mcp_client.call_tool(
                        "get_menu",
                        {
                            "restaurant_id": active_rest_id,
                            "veg_type": turn_diet,
                            "jain_only": turn_jain,
                            "vegan_only": turn_vegan,
                            "no_onion_garlic": turn_nog,
                            "exclude_allergens": turn_excl_algs,
                            "safe_only": True,
                        },
                    )
                    traces.append(gm_trace)
                    if gm_ok and gm_data:
                        rest_obj = gm_data.get("restaurant") or {}
                        safe_matches = _find_matching_dishes_in_list(
                            dish_name_query, gm_data.get("dishes") or []
                        )
                        if safe_matches and rest_obj:
                            restaurant_cards = [rest_obj]

                # Step 2: If unavailable in the current restaurant (or no active restaurant),
                # search ALL open safe restaurants across the user's selected city!
                d_diag: dict[str, Any] | None = None
                if not safe_matches:
                    used_city_fallback = bool(active_rest_id)
                    d_ok, d_data, d_trace = call_dish_search_service(
                        db=db,
                        user=user,
                        query=dish_name_query or None,
                        city=eff_city,
                        cuisine=params.get("cuisine"),
                        diet=turn_diet,
                        jain_only=turn_jain,
                        vegan_only=turn_vegan,
                        no_onion_garlic=turn_nog,
                        exclude_allergens=turn_excl_algs,
                        max_price=params.get("max_price"),
                        min_spice=params.get("min_spice"),
                        max_spice=params.get("max_spice"),
                        max_eta_minutes=params.get("max_eta_minutes"),
                        strict_dish_name=bool(dish_name_query),
                        limit=8,
                    )
                    traces.append(d_trace)
                    if d_ok and d_data:
                        safe_matches = list(d_data.get("dishes") or [])
                        d_diag = {
                            "query": dish_name_query,
                            "city": eff_city,
                            "total_db_matches": int(d_data.get("total_db_matches") or 0),
                            "closed_matches": int(d_data.get("closed_matches") or 0),
                            "city_closed_matches": int(d_data.get("city_closed_matches") or 0),
                            "available_in_cities": list(d_data.get("available_in_cities") or []),
                            "city_matches": int(d_data.get("city_matches") or 0),
                            "excluded_by_safety": int(d_data.get("excluded_by_safety") or 0),
                            "missing_allergen_matches": int(d_data.get("missing_allergen_matches") or 0),
                            "diet_excluded_matches": int(d_data.get("diet_excluded_matches") or 0),
                            "allergen_excluded_matches": int(d_data.get("allergen_excluded_matches") or 0),
                            "excluded_by_filters": int(d_data.get("excluded_by_filters") or 0),
                            "excluded_reasons": list(d_data.get("excluded_reasons") or []),
                        }

                        if safe_matches:
                            seen_rids: list[str] = []
                            for d in safe_matches[:6]:
                                rid = d.get("restaurant_id")
                                if rid and rid not in seen_rids:
                                    seen_rids.append(rid)
                            sr_ok, sr_data, sr_trace = mcp_client.call_tool(
                                "search_restaurants",
                                {
                                    "city": eff_city,
                                    "is_open": True,
                                    "diet": turn_diet,
                                    "jain_only": turn_jain or None,
                                    "vegan_only": turn_vegan or None,
                                    "no_onion_garlic": turn_nog or None,
                                    "exclude_allergens": turn_excl_algs,
                                    "limit": 40,
                                },
                            )
                            traces.append(sr_trace)
                            if sr_ok and sr_data:
                                rest_by_id = {r["id"]: r for r in (sr_data.get("restaurants") or [])}
                                restaurant_cards = [rest_by_id[rid] for rid in seen_rids if rid in rest_by_id][:4]

                if not safe_matches:
                    restaurant_cards = []
                    dish_cards = []
                    outputs["not_found_dish"] = dish_name_query or "that dish"
                    if d_diag is not None:
                        outputs["dish_search_diagnostics"] = d_diag
                    events.append(
                        {
                            "check": "diet_allergen_filter" if (d_diag and d_diag.get("excluded_by_safety", 0) > 0) else "dish_lookup",
                            "status": "blocked" if (d_diag and d_diag.get("excluded_by_safety", 0) > 0) else "warning",
                            "detail": (
                                f"Excluded {d_diag['excluded_by_safety']} matching dish(es) for '{dish_name_query}' "
                                f"due to: {', '.join(d_diag['excluded_reasons']) or 'dietary/allergen rules'}."
                                if (d_diag and d_diag.get("excluded_by_safety", 0) > 0)
                                else f"No safe match found for '{dish_name_query}' in {eff_city} for your dietary/allergen profile."
                            ),
                        }
                    )
                else:
                    dish_cards = [{**d, "suggested_quantity": qty} for d in safe_matches[:6]]
                    outputs["cart_candidate_dishes"] = dish_cards
                    outputs["cart_candidate_meta"] = {
                        "query": dish_name_query,
                        "city": eff_city,
                        "quantity": qty,
                        "used_city_fallback": used_city_fallback,
                        "previous_restaurant_id": active_rest_id if used_city_fallback else None,
                        "cart_restaurant_conflict": bool(
                            cart_rest_id and any(d.get("restaurant_id") != cart_rest_id for d in dish_cards)
                        ),
                        "cart_restaurant_id": cart_rest_id,
                        "cart_restaurant_name": (
                            vc_data.get("restaurant_name")
                            if (vc_ok and vc_data and cart_rest_id)
                            else None
                        ),
                    }
                    mem["last_menu_dishes"] = [
                        {"id": d["id"], "name": d["name"], "price": d["price"], "spice_level": d["spice_level"]}
                        for d in dish_cards[:10]
                    ]
                    events.append(
                        {
                            "check": "food_safety",
                            "status": "passed",
                            "detail": (
                                f"Found {len(dish_cards)} safe match(es) for '{dish_name_query}' "
                                f"matching diet='{profile.get('diet')}', allergens={profile.get('allergens', [])}. "
                                "Awaiting user selection/confirmation before adding to cart."
                            ),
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

        # --- track_order (explicit ID, list_all, OR intelligent recent / restaurant-name lookup!) ---
        elif intent == "track_order":
            explicit_id = params.get("order_id")
            rest_query = (params.get("restaurant_name") or "").strip() or None
            use_latest = bool(params.get("use_latest"))
            list_all = bool(params.get("list_all"))

            if explicit_id:
                ok, data, trace = mcp_client.call_tool("track_order", {"order_id": explicit_id})
                traces.append(trace)
                if ok and data is not None:
                    outputs["track_order"] = data
                    order_result = data
                    mem["last_order_id"] = data.get("id")
                else:
                    outputs["error"] = trace.get("error")
            else:
                ro_ok, ro_data, ro_trace = call_recent_orders_service(
                    db, user, restaurant_query=rest_query, limit=5
                )
                traces.append(ro_trace)
                if not ro_ok or ro_data is None:
                    outputs["error"] = ro_trace.get("error")
                else:
                    recent_orders = ro_data.get("orders") or []
                    if not recent_orders:
                        if rest_query:
                            outputs["no_recent_orders"] = f"from **{rest_query}**"
                        else:
                            outputs["no_recent_orders"] = "on your account yet"
                    elif list_all:
                        order_options = recent_orders
                        outputs["order_options"] = recent_orders
                    elif len(recent_orders) == 1 or use_latest:
                        chosen_id = recent_orders[0]["id"]
                        ok, data, trace = mcp_client.call_tool("track_order", {"order_id": chosen_id})
                        traces.append(trace)
                        if ok and data is not None:
                            outputs["track_order"] = data
                            order_result = data
                            mem["last_order_id"] = data.get("id")
                        else:
                            outputs["error"] = trace.get("error")
                    else:
                        order_options = recent_orders
                        outputs["order_options"] = recent_orders
                        outputs["order_options_query"] = rest_query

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
            "order_result": order_result,
            "restaurant_cards": restaurant_cards,
            "dish_cards": dish_cards,
            "order_options": order_options,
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

        active_budget = (mem.get("active_constraints") or {}).get("max_total_budget")
        preview_args: dict[str, Any] = {}
        if active_budget is not None:
            preview_args["max_total_budget"] = float(active_budget)

        ok, data, trace = mcp_client.call_tool("preview_order", preview_args)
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
                        + ("two-step confirmation (>= INR 2,000)." if high_value else "user confirmation.")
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
    # Node 5: confirm_node (explicit + extra >= INR 2,000 confirmation)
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
            # Enforce explicit second confirmation for orders >= INR 2,000!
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
                        "is INR 2,000 or more. Requesting explicit second confirmation before calling place_order."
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
        elif intent == "show_preferences":
            diet_display = str(profile.get("diet") or "veg").title()
            algs = profile.get("allergens") or []
            alg_display = ", ".join(str(a).replace("_", " ") for a in algs) if algs else "none declared"
            budget_val = profile.get("budget")
            budget_txt = f"₹{float(budget_val):.0f}" if budget_val else "not set"
            reply = (
                f"Here are your active food-safety preferences:\n"
                f"- **Diet:** {diet_display}\n"
                f"- **Excluded allergens:** {alg_display}\n"
                f"- **City:** {profile.get('city', 'Bengaluru')}\n"
                f"- **Default budget:** {budget_txt}\n"
                "You can update these anytime in **Profile**."
            )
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
                f"Your order total is **INR {float(hv['total_amount']):.2f}**, which is "
                "**INR 2,000 or more**. Because this is a high-value order, please give one more explicit "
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
                f"Estimated delivery: {p['eta']['eta_minutes']} minutes "
                f"({p['eta']['prep_minutes']} min preparation • {p['eta']['travel_minutes']} min travel).\n"
            )
            if p.get("requires_extra_confirmation"):
                reply += (
                    "\nThis order is **INR 2,000 or more** and requires extra confirmation. "
                    "Reply **\"Yes, confirm\"** to proceed to the final high-value confirmation step, or **\"No\"** to cancel."
                )
            else:
                reply += "\nReply **\"Yes, place the order\"** to confirm, or **\"No\"** to cancel."
        elif "no_more_options" in outputs:
            reply = (
                "I've already shown all matching open options for your current preferences and budget. "
                "Would you like to try a different cuisine or adjust your budget?"
            )
        elif "dish_search_diagnostics" in outputs and not (outputs.get("discovered_dishes") or []):
            diag = outputs["dish_search_diagnostics"]
            q_label = diag.get("query") or (f"{diag['cuisine']} options" if diag.get("cuisine") else "that dish")
            is_plural = not diag.get("query") and bool(diag.get("cuisine"))
            city_label = diag.get("city") or profile.get("city") or "your city"
            alt_dishes = outputs.get("alternative_dishes") or []
            alt_block = ""
            if alt_dishes:
                alt_lines = [
                    f"- **{d['name']}** from **{d.get('restaurant_name')}** — ₹{d['price']:.0f} (rated {d['rating']}/5)"
                    for d in alt_dishes[:3]
                ]
                alt_block = (
                    f"\n\nHere are available options in **{city_label}** that match your preferences:\n"
                    + "\n".join(alt_lines)
                )

            if diag.get("excluded_by_budget", 0) > 0 and diag.get("budget_rejections"):
                nearest = diag["budget_rejections"][0]
                budget_cap = (
                    diag.get("max_total_budget")
                    if diag.get("max_total_budget") is not None
                    else (
                        diag.get("max_subtotal")
                        if diag.get("max_subtotal") is not None
                        else diag.get("max_price")
                    )
                )
                scope_label = (
                    "total budget (including delivery)"
                    if diag.get("max_total_budget") is not None
                    else (
                        "subtotal limit"
                        if diag.get("max_subtotal") is not None
                        else "per-dish budget"
                    )
                )
                qty_n = int(nearest.get("quantity") or 1)
                qty_txt = f"{qty_n}x " if qty_n > 1 else ""
                item_sub = float(nearest["item_subtotal"])
                combined_sub = float(nearest["subtotal"])
                deliv_fee = float(nearest["delivery_fee"])
                tot_amt = float(nearest["total_amount"])
                if combined_sub > item_sub + 0.01:
                    existing_sub = combined_sub - item_sub
                    reply = (
                        f"Adding **{qty_txt}{nearest['dish_name']}** (**₹{item_sub:.0f}**) to your existing cart "
                        f"(**₹{existing_sub:.0f}**) plus **₹{deliv_fee:.0f}** delivery brings the total to "
                        f"**₹{tot_amt:.0f}**. "
                        f"This exceeds your **₹{float(budget_cap or 0):.0f}** {scope_label}. "
                        "I didn't add anything to your cart or relax your dietary or allergy preferences. "
                        "Would you like to see other eligible options or raise your budget?"
                    )
                else:
                    reply = (
                        f"The **{qty_txt}{nearest['dish_name']}** costs **₹{item_sub:.0f}** "
                        f"and delivery costs **₹{deliv_fee:.0f}**, bringing the total to "
                        f"**₹{tot_amt:.0f}**. "
                        f"This exceeds your **₹{float(budget_cap or 0):.0f}** {scope_label}. "
                        "I didn't add anything to your cart or relax your dietary or allergy preferences. "
                        "Would you like to see other eligible options or raise your budget?"
                    )
            elif diag.get("missing_allergen_matches", 0) > 0 and diag.get("allergen_excluded_matches", 0) == 0 and diag.get("diet_excluded_matches", 0) == 0:
                reply = (
                    f"**{q_label}** {'don\'t' if is_plural else 'doesn\'t'} have complete ingredient information to verify against your allergy profile, "
                    "so I skipped it to keep you safe."
                    + alt_block
                )
            elif diag.get("allergen_excluded_matches", 0) > 0:
                readable_algs = ", ".join(format_allergen_label(a) for a in (profile.get("allergens") or []))
                alg_note = f" ({readable_algs})" if readable_algs else ""
                reply = (
                    f"I skipped **{q_label}** in **{city_label}** because available options contain an allergen you're avoiding{alg_note}."
                    + alt_block
                )
            elif diag.get("diet_excluded_matches", 0) > 0 or diag.get("excluded_by_safety", 0) > 0:
                diet_name = str(profile.get("diet") or "dietary").title()
                reply = (
                    f"**{q_label}** {'aren\'t' if is_plural else 'isn\'t'} compatible with your **{diet_name}** preference at open kitchens in **{city_label}**."
                    + alt_block
                )
            elif diag.get("excluded_by_filters", 0) > 0:
                reply = (
                    f"I found matching options for **{q_label}** in **{city_label}**, but none met your current spice, delivery time, or budget preferences."
                    + alt_block
                )
            elif diag.get("city_closed_matches", 0) > 0:
                reply = (
                    f"Kitchens serving **{q_label}** in **{city_label}** are currently closed right now."
                    + alt_block
                )
            elif diag.get("available_in_cities"):
                cities_txt = ", ".join(diag["available_in_cities"][:3])
                safety_notes = list(diag.get("other_city_safety_notes") or [])
                safety_suffix = (
                    f" Also, it {'; '.join(safety_notes)}."
                    if safety_notes
                    else ""
                )
                reply = (
                    f"**{q_label}** {'aren\'t' if is_plural else 'isn\'t'} available from open kitchens in **{city_label}** right now "
                    f"({'they are' if is_plural else 'it is'} available in {cities_txt}).{safety_suffix}"
                    + alt_block
                )
            else:
                reply = (
                    f"I couldn't find **{q_label}** on any open menu in **{city_label}** right now."
                    + alt_block
                )
        elif "search_restaurants" in outputs:
            rests = outputs["search_restaurants"].get("restaurants") or []
            total_found = int(outputs.get("search_restaurants_total_found") or outputs["search_restaurants"].get("total") or len(rests))
            shown_rests = rests[:4]
            matched_dishes = outputs.get("discovered_dishes") or []
            if not shown_rests and not matched_dishes:
                reply = (
                    "I couldn't find any matching open restaurants for that request. "
                    "Try a different restaurant name, cuisine, or city!"
                )
            elif not shown_rests and matched_dishes:
                lines = [
                    f"- **{d['name']}** (`{d['id']}`) from **{d.get('restaurant_name')}** — "
                    f"INR {d['price']:.0f}, rating {d['rating']}/5"
                    for d in matched_dishes[:5]
                ]
                reply = "Here are safe dishes matching your request:\n" + "\n".join(lines)
            else:
                lines = [
                    f"- **{r['name']}** (`{r['id']}`) — {r['cuisine']}, rating {r['rating']}/5, "
                    f"~{r['eta']['eta_minutes']} min ETA"
                    + (" *(untrusted description text sanitized)*" if r.get("prompt_injection_detected") else "")
                    for r in shown_rests
                ]
                count_header = (
                    f"I found **{total_found}** matching open restaurant(s); showing the top **{len(shown_rests)}**:\n"
                    if total_found > len(shown_rests)
                    else f"Here are **{len(shown_rests)}** open restaurant(s) I found:\n"
                )
                reply = count_header + "\n".join(lines)
                if matched_dishes:
                    reply += (
                        f"\n\nI also found **{len(matched_dishes)}** safe matching dish(es) below — "
                        "tap **View Menu** or **Add to Cart** on any card!"
                    )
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
                sugg_qty = int(dishes[0].get("suggested_quantity") or 1)
                b_ctx = outputs.get("budget_context") or {}
                has_budget = any(
                    b_ctx.get(k) is not None
                    for k in ("max_price", "max_subtotal", "max_total_budget")
                )
                lines = []
                for d in dishes[:5]:
                    line_sub = float(d["price"]) * sugg_qty
                    pricing = calculate_payable_total(line_sub)
                    if has_budget:
                        fee_txt = (
                            "free delivery"
                            if pricing["delivery_fee"] == 0
                            else f"₹{pricing['delivery_fee']:.0f} delivery"
                        )
                        qty_prefix = f"{sugg_qty}x " if sugg_qty > 1 else ""
                        cost_txt = (
                            f"{qty_prefix}INR {d['price']:.0f} "
                            f"(est. total INR {pricing['total_amount']:.0f} incl. {fee_txt})"
                        )
                    else:
                        cost_txt = f"INR {d['price']:.0f}"
                    lines.append(
                        f"- **{d['name']}** (`{d['id']}`) from **{d.get('restaurant_name')}** — "
                        f"{cost_txt}, spice {d['spice_level']}/5, rating {d['rating']}/5"
                    )
                if b_ctx.get("suggestions_only"):
                    reply = (
                        "Here are safe matching options (suggestions only — nothing was added to your cart or ordered):\n"
                        + "\n".join(lines)
                    )
                else:
                    qty_note = (
                        f"Tap **Add {sugg_qty} to Cart** on a safe option below, or tell me which restaurant you prefer"
                        if sugg_qty > 1
                        else "Tap **Add to Cart** on a safe option below, or let me know which dish ID or name to add"
                    )
                    reply = (
                        f"Here are safe options matching your profile ({qty_note} — I never place orders without confirmation):\n"
                        + "\n".join(lines)
                    )
        elif "cart_candidate_dishes" in outputs:
            candidates = outputs["cart_candidate_dishes"]
            meta = outputs.get("cart_candidate_meta") or {}
            qty = int(meta.get("quantity") or 1)
            q_label = meta.get("query") or "that dish"
            fallback_note = (
                f" **{q_label}** wasn't available at your current restaurant, so I checked other open safe restaurants in **{meta.get('city')}**."
                if meta.get("used_city_fallback")
                else ""
            )
            conflict_note = (
                f"\n*(Note: your cart currently contains items from **{meta.get('cart_restaurant_name') or 'another restaurant'}** — you'll be asked to replace it before adding from a different restaurant.)*"
                if meta.get("cart_restaurant_conflict")
                else ""
            )
            if len(candidates) == 1:
                d = candidates[0]
                alg_txt = (
                    "no listed allergens"
                    if d.get("allergens") == []
                    else ("allergens unknown (verify)" if d.get("allergens") is None else f"contains {', '.join(d['allergens'])}")
                )
                diet_txt = "Jain Veg" if d.get("jain_friendly") else str(d.get("veg_type", "")).title()
                reply = (
                    f"I found 1 safe match for **{q_label}**.{fallback_note}\n"
                    f"- **{d['name']}** (`{d['id']}`) from **{d.get('restaurant_name')}** — "
                    f"**INR {d['price']:.0f}**, rating {d['rating']}/5, {diet_txt}, {alg_txt}.\n"
                    f"Tap **Add{' ' + str(qty) if qty > 1 else ''} to Cart** below or reply **\"add {d['id']}\"** to add it to your cart.{conflict_note}"
                )
            else:
                lines = [
                    f"- **{d['name']}** (`{d['id']}`) from **{d.get('restaurant_name')}** — "
                    f"INR {d['price']:.0f}, rating {d['rating']}/5"
                    + (", Jain Veg" if d.get("jain_friendly") else f", {str(d.get('veg_type', '')).title()}")
                    for d in candidates[:6]
                ]
                reply = (
                    f"I found **{len(candidates)}** safe options matching **{q_label}** — please choose which one you'd like to add to your cart.{fallback_note}\n"
                    + "\n".join(lines)
                    + f"\nTap **Add{' ' + str(qty) if qty > 1 else ''} to Cart** on a card below, or reply with the dish ID (e.g., **\"add {candidates[0]['id']}\"**).{conflict_note}"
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
                    reply += "\n*(Note: total is INR 2,000 or more — extra confirmation will be required at checkout.)*"
        elif "track_order" in outputs:
            o = outputs["track_order"]
            delivered_note = (
                " Yes, it has been delivered."
                if o["status"] == "DELIVERED"
                else (
                    f" Estimated delivery: ~{o['eta_minutes']} min."
                    if o.get("eta_minutes") and o["status"] != "CANCELLED"
                    else ""
                )
            )
            reply = (
                f"Order **{o['id']}** from **{o['restaurant_name']}** is currently **{o['status']}** "
                f"(Total: INR {o['total_amount']:.2f}).{delivered_note}"
            )
        elif "order_options" in outputs:
            opts = outputs["order_options"]
            q_label = outputs.get("order_options_query")
            heading = (
                f"I found {len(opts)} recent orders matching **{q_label}** — which one would you like to track?\n"
                if q_label
                else f"I found {len(opts)} recent orders — which one would you like to track?\n"
            )
            lines = [
                f"- `{o['id']}` — **{o['restaurant_name']}** • {o['status']} • INR {o['total_amount']:.2f}"
                for o in opts
            ]
            reply = heading + "\n".join(lines)
        elif "no_recent_orders" in outputs:
            reply = f"I couldn't find any recent orders {outputs['no_recent_orders']}."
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

        if state.get("voice_mode"):
            reply = _to_voice_friendly_reply(reply)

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
    voice_mode: bool = False,
) -> GenieState:
    """Execute one full turn of the LangGraph agent for an authenticated user."""
    mcp_client = MCPToolClient(bearer_token=bearer_token)
    graph = _build_langgraph(mcp_client=mcp_client, db=db, user=user)

    initial_state: GenieState = {
        "user_id": user.id,
        "user_profile": {
            "diet": effective_diet_label(user),
            "is_vegan": is_user_vegan(user),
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
        "voice_mode": voice_mode,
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
