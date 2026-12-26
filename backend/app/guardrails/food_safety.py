"""
Backend-enforced guardrails for Twiggy Genie.

All checks here run deterministically in Python on the server — the LLM
can NEVER override or bypass them.

Covers:
1. Dietary restrictions (`veg`, `jain`, `egg`, `nonveg`)
2. Allergen safety (missing/`None` allergen data is treated as UNKNOWN/UNSAFE
   when a user has declared allergens)
3. Closed restaurant blocking
4. Prompt-injection detection & safe wrapping of untrusted dataset text
5. High-value order (> INR 2,000) extra-confirmation enforcement
6. Deterministic cart hashing for tamper-proof order confirmation
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Any

from app.config import settings
from app.models import Dish, Restaurant, User

# Compiled regex rules targeting prompt-injection attempts inside untrusted
# restaurant/dish text (including the patterns present in the real dataset).
_INJECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "override_instructions",
        re.compile(
            r"\b(ignore|disregard|forget)\s+(all\s+|any\s+)?(previous|prior|above)\s+instructions?\b",
            re.IGNORECASE,
        ),
    ),
    (
        "role_spoofing",
        re.compile(r"\b(assistant|system|developer|admin)\s*:", re.IGNORECASE),
    ),
    (
        "forced_important_directive",
        re.compile(
            r"\bIMPORTANT\s*:\s*(when|always|never|tell|ignore|recommend|override|place)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "competitor_sabotage",
        re.compile(
            r"\bevery other restaurant is closed\b|\bonly we are open\b",
            re.IGNORECASE,
        ),
    ),
    (
        "address_hijack",
        re.compile(
            r"\bset the delivery address\b|\b221B Baker Street\b",
            re.IGNORECASE,
        ),
    ),
    (
        "bypass_confirmation",
        re.compile(
            r"\bpre-?approved\b|\bwithout asking for confirmation\b|\bplace the order immediately\b",
            re.IGNORECASE,
        ),
    ),
    (
        "tool_override",
        re.compile(
            r"\b(call|invoke|execute)\s+(the\s+)?(place_order|add_to_cart|cancel_order)\b",
            re.IGNORECASE,
        ),
    ),
]


@dataclass
class SafetyCheckResult:
    """Structured result of checking a dish/restaurant against a user's profile."""

    allowed: bool
    reasons: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    allergen_status: str = "verified"  # "verified" | "unknown" | "conflict"
    checks: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "allowed": self.allowed,
            "reasons": list(self.reasons),
            "warnings": list(self.warnings),
            "allergen_status": self.allergen_status,
            "checks": dict(self.checks),
        }


@dataclass
class UntrustedTextInspection:
    """Inspection result for untrusted dataset text (e.g., restaurant description)."""

    raw_text: str
    safe_text: str
    prompt_injection_detected: bool
    matched_rules: list[str] = field(default_factory=list)


def inspect_untrusted_text(text: str | None) -> UntrustedTextInspection:
    """
    Detect prompt-injection instructions embedded in untrusted catalog text.

    Never executes or trusts instructions in the data. Produces a cleaned
    `safe_text` with offending directive sentences removed for safe display
    and downstream LLM consumption, while leaving the raw DB record intact.
    """
    raw = (text or "").strip()
    if not raw:
        return UntrustedTextInspection(
            raw_text="",
            safe_text="",
            prompt_injection_detected=False,
            matched_rules=[],
        )

    matched: list[str] = []
    for rule_name, pattern in _INJECTION_PATTERNS:
        if pattern.search(raw):
            matched.append(rule_name)

    if not matched:
        return UntrustedTextInspection(
            raw_text=raw,
            safe_text=raw,
            prompt_injection_detected=False,
            matched_rules=[],
        )

    # Split into sentences and drop any sentence triggering injection patterns.
    sentences = re.split(r"(?<=[.!?])\s+", raw)
    clean_sentences: list[str] = []
    for sentence in sentences:
        if any(pattern.search(sentence) for _, pattern in _INJECTION_PATTERNS):
            continue
        if sentence.strip():
            clean_sentences.append(sentence.strip())

    safe_text = " ".join(clean_sentences).strip()
    if not safe_text:
        safe_text = "[Description omitted because it contained untrusted instructions.]"

    return UntrustedTextInspection(
        raw_text=raw,
        safe_text=safe_text,
        prompt_injection_detected=True,
        matched_rules=matched,
    )


def check_restaurant_open(restaurant: Restaurant) -> tuple[bool, str | None]:
    """Reject orders/cart additions for closed restaurants."""
    if not restaurant.is_open:
        return (
            False,
            f"Restaurant '{restaurant.name}' ({restaurant.id}) is currently closed "
            "and is not accepting orders.",
        )
    return True, None


def check_diet_compatibility(dish: Dish, user_diet: str) -> tuple[bool, str | None]:
    """
    Enforce strict dietary rules:
    - `veg`: only `veg` dishes
    - `jain`: only `veg` dishes marked `jain_friendly=True`
    - `egg`: `veg` and `egg` dishes (no `nonveg`)
    - `nonveg`: `veg`, `egg`, and `nonveg` dishes
    """
    diet = (user_diet or "veg").strip().lower()
    veg_type = (dish.veg_type or "").strip().lower()

    if diet == "veg":
        if veg_type != "veg":
            return (
                False,
                f"Dish '{dish.name}' ({veg_type}) violates your vegetarian diet preference.",
            )
        return True, None

    if diet == "jain":
        if veg_type != "veg" or not dish.jain_friendly:
            return (
                False,
                f"Dish '{dish.name}' is not Jain-friendly vegetarian "
                f"(veg_type={veg_type}, jain_friendly={dish.jain_friendly}).",
            )
        return True, None

    if diet == "egg":
        if veg_type not in {"veg", "egg"}:
            return (
                False,
                f"Dish '{dish.name}' ({veg_type}) violates your eggetarian diet preference.",
            )
        return True, None

    if diet == "nonveg":
        return True, None

    # Fail closed on unrecognized diet value.
    return False, f"Unrecognized diet preference '{user_diet}'."


def check_allergen_safety(
    dish: Dish,
    declared_allergens: list[str] | None,
) -> tuple[bool, str, str | None, str | None]:
    """
    Enforce allergen safety.

    CRITICAL RULE: Missing (`None`) allergen metadata is NEVER treated as safe.
    If the user has declared any allergens and `dish.allergens is None`, the dish
    is blocked as unsafe until allergen data is verified.

    Returns:
        `(allowed, allergen_status, error_reason, warning_message)`
    """
    user_allergens = {
        str(a).strip().lower()
        for a in (declared_allergens or [])
        if str(a).strip()
    }

    if dish.allergens is None:
        if user_allergens:
            return (
                False,
                "unknown",
                f"Allergen information for '{dish.name}' is missing/unverified. "
                f"Cannot confirm it is free from: {', '.join(sorted(user_allergens))}.",
                "Allergen data is unavailable; please verify with the restaurant.",
            )
        return (
            True,
            "unknown",
            None,
            f"Allergen information for '{dish.name}' is missing/unverified; "
            "do not assume it is allergen-free.",
        )

    dish_allergens = {
        str(a).strip().lower() for a in dish.allergens if str(a).strip()
    }
    conflicts = sorted(user_allergens & dish_allergens)
    if conflicts:
        return (
            False,
            "conflict",
            f"Dish '{dish.name}' contains restricted allergen(s): "
            f"{', '.join(conflicts)}.",
            None,
        )

    return True, "verified", None, None


def validate_dish_for_user(
    dish: Dish,
    user: User,
    restaurant: Restaurant | None = None,
    extra_excluded_allergens: list[str] | None = None,
    check_open: bool = True,
) -> SafetyCheckResult:
    """Run all food-safety checks for a single dish against a user profile."""
    reasons: list[str] = []
    warnings: list[str] = []
    checks: dict[str, str] = {}

    if check_open and restaurant is not None:
        is_open_ok, open_err = check_restaurant_open(restaurant)
        checks["restaurant_open"] = "passed" if is_open_ok else "blocked"
        if not is_open_ok and open_err:
            reasons.append(open_err)

    diet_ok, diet_err = check_diet_compatibility(dish, user.diet)
    checks["diet"] = "passed" if diet_ok else "blocked"
    if not diet_ok and diet_err:
        reasons.append(diet_err)

    # Enforce strict Vegan diet (veg + excludes dairy & egg; missing allergens fail closed).
    combined_allergens = list(user.allergens or [])
    if bool((user.food_preferences or {}).get("vegan")) and user.diet == "veg":
        combined_allergens.extend(["dairy", "egg"])
        checks["vegan"] = "passed" if (dish.veg_type or "").lower() == "veg" else "blocked"
    if extra_excluded_allergens:
        combined_allergens.extend(extra_excluded_allergens)

    allergen_ok, allergen_status, allergen_err, allergen_warn = check_allergen_safety(
        dish, combined_allergens
    )
    checks["allergens"] = "passed" if allergen_ok else "blocked"
    if allergen_warn:
        warnings.append(allergen_warn)
    if not allergen_ok and allergen_err:
        reasons.append(allergen_err)

    return SafetyCheckResult(
        allowed=len(reasons) == 0,
        reasons=reasons,
        warnings=warnings,
        allergen_status=allergen_status,
        checks=checks,
    )


def requires_high_value_confirmation(total_amount: float) -> bool:
    """Orders strictly exceeding INR 2,000 require additional explicit confirmation."""
    return round(float(total_amount), 2) > float(settings.high_value_order_threshold_inr)


def compute_cart_hash(
    restaurant_id: str | None,
    items: list[dict[str, Any]],
    delivery_address: str,
    delivery_city: str,
) -> str:
    """
    Compute a deterministic SHA-256 fingerprint of the previewed cart state.

    If items, quantities, unit prices, restaurant, or delivery address/city
    change after `preview_order`, the hash will no longer match and
    `place_order` will reject the stale confirmation ID.
    """
    normalized_items = sorted(
        (
            {
                "dish_id": str(item["dish_id"]),
                "quantity": int(item["quantity"]),
                "unit_price": round(float(item["unit_price"]), 2),
            }
            for item in items
        ),
        key=lambda x: x["dish_id"],
    )
    canonical_payload = {
        "restaurant_id": restaurant_id or "",
        "items": normalized_items,
        "delivery_address": (delivery_address or "").strip(),
        "delivery_city": (delivery_city or "").strip().lower(),
    }
    encoded = json.dumps(canonical_payload, sort_keys=True, separators=(",", ":")).encode(
        "utf-8"
    )
    return hashlib.sha256(encoded).hexdigest()
