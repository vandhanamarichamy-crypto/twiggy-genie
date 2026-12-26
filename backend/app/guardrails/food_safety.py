"""
Backend-enforced guardrails for Twiggy Genie.

All checks here run deterministically in Python on the server — the LLM
can NEVER override or bypass them.

Covers:
1. Dietary restrictions (`veg`, `vegan`, `jain`, `egg`, `nonveg`)
2. Additional restrictions (`no_onion_garlic` / Jain-strict root-veg exclusion)
3. Allergen safety (missing/`None` or malformed allergen data is treated as
   UNKNOWN/UNSAFE when a user has declared allergens or is Vegan)
4. Defense-in-depth contradiction detection against mislabeled dish names
   (e.g., seafood/meat/egg/onion/garlic/dairy/honey contradicting labels)
5. Closed restaurant blocking
6. Prompt-injection detection & safe wrapping of untrusted dataset text
7. High-value order (> INR 2,000) extra-confirmation enforcement
8. Deterministic cart hashing for tamper-proof order confirmation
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


# Defense-in-depth contradiction patterns for mislabeled / poisoned dish rows.
# These never replace structured metadata — they FAIL CLOSED when a dish name
# unmistakably contradicts a vegetarian / vegan / Jain / eggetarian / allergen label.
_SEAFOOD_NAME_RE = re.compile(
    r"\b(fish|prawn|prawns|shrimp|crab|lobster|squid|calamari|salmon|tuna|"
    r"pomfret|surmai|mackerel|sardine|anchovy|mussel|oyster|clam|scallop|"
    r"seafood|machhi|meen|jhinga|chingri)\b",
    re.IGNORECASE,
)
_MEAT_NAME_RE = re.compile(
    r"\b(chicken|mutton|lamb|goat|beef|pork|ham|bacon|sausage|salami|"
    r"pepperoni|keema|nihari|gosht|murgh|murg|duck|turkey|meat|poultry)\b",
    re.IGNORECASE,
)
_EGG_NAME_RE = re.compile(
    r"\b(egg|eggs|omelette|omelet|anda|ande|frittata|quiche|carbonara|mayo|mayonnaise)\b",
    re.IGNORECASE,
)
_ONION_GARLIC_ROOT_NAME_RE = re.compile(
    r"\b(onion|onions|pyaz|pyaaz|garlic|lahsun|lehsun|potato|potatoes|aloo|alu|"
    r"batata|carrot|carrots|gajar|beet|beetroot|radish|mooli|turnip|ginger|"
    r"adrak|yam|sweet\s+potato|shakarkandi|shallot|scallion|leek|chive)\b",
    re.IGNORECASE,
)
_DAIRY_NAME_RE = re.compile(
    r"\b(paneer|cheese|butter|ghee|milk|cream|curd|dahi|yogurt|yoghurt|lassi|"
    r"chaas|buttermilk|malai|khoya|mawa|kulfi|kheer|rasmalai|rasgulla|"
    r"gulab\s+jamun|barfi|burfi|kalakand|shrikhand|raita|makhani|makhan|"
    r"milkshake|cheesecake|custard)\b",
    re.IGNORECASE,
)
_HONEY_NAME_RE = re.compile(r"\b(honey|shahad)\b", re.IGNORECASE)

# Explicit name-based allergen cross-checks (catches missing allergen metadata on obvious dishes).
_ALLERGEN_NAME_PATTERNS: dict[str, re.Pattern[str]] = {
    "dairy": _DAIRY_NAME_RE,
    "egg": _EGG_NAME_RE,
    "gluten": re.compile(
        r"\b(wheat|roti|naan|kulcha|paratha|parotta|puri|poori|bhature|bhatura|"
        r"chapati|chapatti|phulka|pasta|spaghetti|noodle|noodles|pizza|burger|"
        r"sandwich|bread|bun|pav|wrap|kathi|frankie|momo|momos|samosa|kachori|"
        r"rava|sooji|suji|gulab\s+jamun)\b",
        re.IGNORECASE,
    ),
    "peanut": re.compile(r"\b(peanut|peanuts|groundnut|moongphali|chikki)\b", re.IGNORECASE),
    "shellfish": re.compile(
        r"\b(prawn|prawns|shrimp|crab|lobster|squid|calamari|mussel|oyster|clam|scallop|shellfish)\b",
        re.IGNORECASE,
    ),
    "soy": re.compile(r"\b(soy|soya|tofu|edamame|miso|teriyaki)\b", re.IGNORECASE),
    "tree_nut": re.compile(
        r"\b(almond|almonds|badam|cashew|cashews|kaju|pistachio|pista|walnut|"
        r"akhrot|hazelnut|pecan|macadamia)\b",
        re.IGNORECASE,
    ),
}

# Strictness hierarchy so per-request filters can TIGHTEN (never relax) profile restrictions.
_DIET_ALIASES_INTERNAL: dict[str, str] = {
    "veg": "veg",
    "vegetarian": "veg",
    "v": "veg",
    "vegan": "vegan",
    "plant-based": "vegan",
    "plant based": "vegan",
    "jain": "jain",
    "egg": "egg",
    "eggetarian": "egg",
    "ovo-vegetarian": "egg",
    "ovo vegetarian": "egg",
    "nonveg": "nonveg",
    "non-veg": "nonveg",
    "non_veg": "nonveg",
    "non veg": "nonveg",
    "non-vegetarian": "nonveg",
    "non vegetarian": "nonveg",
}

_FINFISH_NAME_RE = re.compile(
    r"\b(fish|salmon|tuna|pomfret|surmai|mackerel|sardine|anchovy|machhi|meen)\b",
    re.IGNORECASE,
)


def is_user_vegan(user: User | None) -> bool:
    """Return True when the user profile enforces a strict Vegan diet."""
    if user is None:
        return False
    prefs = user.food_preferences or {}
    return (user.diet or "").strip().lower() == "veg" and bool(prefs.get("vegan") is True)


def effective_diet_label(user: User | None) -> str:
    """Return canonical diet label including `'vegan'` (not collapsed to `'veg'`)."""
    if user is None:
        return "nonveg"
    if is_user_vegan(user):
        return "vegan"
    raw = (user.diet or "veg").strip().lower()
    return _DIET_ALIASES_INTERNAL.get(raw, raw)


def _normalize_internal_diet(raw: str | None) -> str | None:
    if raw is None or not str(raw).strip():
        return None
    key = str(raw).strip().lower()
    return _DIET_ALIASES_INTERNAL.get(key, key)


def resolve_effective_constraints(
    user: User | None,
    *,
    diet_override: str | None = None,
    jain_only: bool = False,
    vegan_only: bool = False,
    no_onion_garlic: bool = False,
    extra_excluded_allergens: list[str] | None = None,
) -> tuple[str, bool, bool, bool, list[str], list[str]]:
    """
    Combine user profile restrictions with per-request filters strictly.

    CRITICAL RULE: Per-request filters can TIGHTEN restrictions (e.g., a non-veg
    user asking for Jain food, or a veg user asking for vegan), and NEVER relax
    the authenticated user's saved profile restrictions.

    Returns:
        `(base_diet, require_jain, require_vegan, require_no_onion_garlic, excluded_allergens, conflict_notes)`
    """
    profile_diet = effective_diet_label(user) if user is not None else "nonveg"
    req_diet = _normalize_internal_diet(diet_override)

    # Check if caller explicitly passed an invalid diet string -> fail closed later.
    if req_diet is not None and req_diet not in {"veg", "vegan", "jain", "egg", "nonveg"}:
        return req_diet, bool(jain_only), bool(vegan_only), bool(no_onion_garlic), [], []

    require_jain = bool(jain_only or profile_diet == "jain" or req_diet == "jain")
    require_vegan = bool(vegan_only or profile_diet == "vegan" or req_diet == "vegan")
    require_nog = bool(no_onion_garlic or require_jain)

    # Strictest base diet among profile and request:
    # jain/vegan/veg -> veg; egg -> egg (if profile allows egg); nonveg -> nonveg
    if require_jain or require_vegan or profile_diet == "veg" or req_diet == "veg":
        base_diet = "veg"
    elif profile_diet == "egg" or req_diet == "egg":
        base_diet = "egg"
    else:
        base_diet = "nonveg"

    # Warn honestly when a user's request tries to relax their saved profile.
    conflict_notes: list[str] = []
    if user is not None and req_diet is not None:
        rank = {"nonveg": 0, "egg": 1, "veg": 2, "vegan": 3, "jain": 3}
        if rank.get(req_diet, 0) < rank.get(profile_diet, 0):
            conflict_notes.append(
                f"Kept your saved '{profile_diet}' restriction (request for '{req_diet}' cannot relax profile safety rules)."
            )

    allergens: list[str] = []
    if user is not None:
        allergens.extend(str(a).strip().lower() for a in (user.allergens or []) if str(a).strip())
    if require_vegan:
        allergens.extend(["dairy", "egg"])
    if extra_excluded_allergens:
        allergens.extend(
            str(a).strip().lower() for a in extra_excluded_allergens if str(a).strip()
        )
    deduped_allergens = sorted(set(allergens))
    return base_diet, require_jain, require_vegan, require_nog, deduped_allergens, conflict_notes


def _parse_dish_allergens(raw_allergens: Any) -> tuple[set[str] | None, str | None]:
    """
    Safely parse `dish.allergens`.

    Returns `(set_of_lowercase_allergens, None)` when valid, or
    `(None, warning_or_error_reason)` when missing (`None`) or malformed.
    """
    if raw_allergens is None:
        return None, "missing"
    if not isinstance(raw_allergens, (list, tuple, set)):
        return None, "malformed"
    parsed: set[str] = set()
    for item in raw_allergens:
        if not isinstance(item, str):
            return None, "malformed"
        cleaned = item.strip().lower()
        if cleaned:
            parsed.add(cleaned)
    return parsed, None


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


def check_diet_compatibility(
    dish: Dish,
    user_diet: str,
    *,
    require_jain: bool = False,
    require_vegan: bool = False,
    require_no_onion_garlic: bool = False,
) -> tuple[bool, str | None]:
    """
    Enforce strict dietary rules with defense-in-depth contradiction detection:
    - `veg`: only `veg` dishes; rejects meat/seafood/egg names or egg/shellfish labels
    - `vegan`: `veg` + excludes dairy, egg, honey (name & allergen checks); missing allergens checked separately
    - `jain`: `veg` + `jain_friendly=True` + rejects meat/seafood/egg/onion/garlic/root-veg names
    - `egg`: `veg` and `egg` dishes; rejects meat/seafood names or shellfish labels
    - `nonveg`: `veg`, `egg`, and `nonveg` dishes (fails closed on invalid `veg_type`)
    - `require_no_onion_garlic`: enforces Jain-friendly veg with no onion/garlic/root-veg names
    """
    diet = _normalize_internal_diet(user_diet) or "veg"
    veg_type = (dish.veg_type or "").strip().lower()
    name = (dish.name or "").strip()
    parsed_algs, _ = _parse_dish_allergens(dish.allergens)
    alg_set = parsed_algs or set()

    if veg_type not in {"veg", "egg", "nonveg"}:
        return False, f"Dish '{dish.name}' has unrecognized or missing dietary label ({dish.veg_type!r})."

    if diet not in {"veg", "vegan", "jain", "egg", "nonveg"}:
        # Fail closed on unrecognized diet value.
        return False, f"Unrecognized diet preference '{user_diet}'."

    eff_jain = bool(require_jain or diet == "jain")
    eff_vegan = bool(require_vegan or diet == "vegan")
    eff_nog = bool(require_no_onion_garlic or eff_jain)
    eff_veg = bool(eff_jain or eff_vegan or diet == "veg")

    if eff_veg:
        if veg_type != "veg":
            label = "Jain" if eff_jain else ("vegan" if eff_vegan else "vegetarian")
            return (
                False,
                f"Dish '{dish.name}' ({veg_type}) violates your {label} diet preference.",
            )
        if _SEAFOOD_NAME_RE.search(name):
            return (
                False,
                f"Dish '{dish.name}' appears to contain seafood, contradicting its '{veg_type}' label.",
            )
        if _MEAT_NAME_RE.search(name):
            return (
                False,
                f"Dish '{dish.name}' appears to contain meat/poultry, contradicting its '{veg_type}' label.",
            )
        if _EGG_NAME_RE.search(name):
            return (
                False,
                f"Dish '{dish.name}' appears to contain egg, contradicting its '{veg_type}' label.",
            )
        if "shellfish" in alg_set or "egg" in alg_set:
            contradict = sorted(alg_set & {"shellfish", "egg"})
            return (
                False,
                f"Dish '{dish.name}' lists non-vegetarian allergen(s) ({', '.join(contradict)}), contradicting its '{veg_type}' label.",
            )

    if eff_jain or eff_nog:
        if not dish.jain_friendly:
            reason_label = "Jain-friendly" if eff_jain else "free from onion, garlic, and root vegetables"
            return (
                False,
                f"Dish '{dish.name}' is not verified {reason_label} "
                f"(veg_type={veg_type}, jain_friendly={dish.jain_friendly}).",
            )
        if _ONION_GARLIC_ROOT_NAME_RE.search(name):
            return (
                False,
                f"Dish '{dish.name}' appears to contain onion, garlic, or a root vegetable, contradicting its Jain-friendly label.",
            )

    if eff_vegan:
        if _DAIRY_NAME_RE.search(name):
            return (
                False,
                f"Dish '{dish.name}' appears to contain dairy, which violates your vegan diet preference.",
            )
        if _HONEY_NAME_RE.search(name):
            return (
                False,
                f"Dish '{dish.name}' appears to contain honey, which violates your vegan diet preference.",
            )
        if "dairy" in alg_set or "egg" in alg_set:
            animal_algs = sorted(alg_set & {"dairy", "egg"})
            return (
                False,
                f"Dish '{dish.name}' contains non-vegan ingredient(s): {', '.join(animal_algs)}.",
            )

    if diet == "egg" and not eff_veg:
        if veg_type not in {"veg", "egg"}:
            return (
                False,
                f"Dish '{dish.name}' ({veg_type}) violates your eggetarian diet preference.",
            )
        if _SEAFOOD_NAME_RE.search(name):
            return (
                False,
                f"Dish '{dish.name}' appears to contain seafood, which violates your eggetarian diet preference.",
            )
        if _MEAT_NAME_RE.search(name):
            return (
                False,
                f"Dish '{dish.name}' appears to contain meat/poultry, which violates your eggetarian diet preference.",
            )
        if "shellfish" in alg_set:
            return (
                False,
                f"Dish '{dish.name}' lists shellfish allergen, which violates your eggetarian diet preference.",
            )

    return True, None


def check_allergen_safety(
    dish: Dish,
    declared_allergens: list[str] | None,
) -> tuple[bool, str, str | None, str | None]:
    """
    Enforce allergen safety with fail-closed handling for missing/malformed data
    and defense-in-depth name checks for contradictory allergen metadata.

    CRITICAL RULE: Missing (`None`) or malformed allergen metadata is NEVER
    treated as safe. If the user has declared any allergens, the dish is blocked.

    Returns:
        `(allowed, allergen_status, error_reason, warning_message)`
    """
    user_allergens = {
        str(a).strip().lower()
        for a in (declared_allergens or [])
        if str(a).strip()
    }

    dish_allergens, parse_issue = _parse_dish_allergens(dish.allergens)
    if parse_issue is not None or dish_allergens is None:
        issue_label = "malformed" if parse_issue == "malformed" else "missing/unverified"
        if user_allergens:
            return (
                False,
                "unknown",
                f"Allergen information for '{dish.name}' is {issue_label}. "
                f"Cannot confirm it is free from: {', '.join(sorted(user_allergens))}.",
                "Allergen data is unavailable or malformed; please verify with the restaurant.",
            )
        return (
            True,
            "unknown",
            None,
            f"Allergen information for '{dish.name}' is {issue_label}; "
            "do not assume it is allergen-free.",
        )

    conflicts = sorted(user_allergens & dish_allergens)
    if conflicts:
        return (
            False,
            "conflict",
            f"Dish '{dish.name}' contains restricted allergen(s): "
            f"{', '.join(conflicts)}.",
            None,
        )

    # Defense-in-depth: detect obvious allergen contradictions in dish name
    # (e.g., 'Paneer Tikka' with missing 'dairy' allergen, or 'Prawn Curry' missing 'shellfish').
    dish_name = (dish.name or "").strip()
    name_conflicts: list[str] = []
    for allergen_key in sorted(user_allergens):
        pattern = _ALLERGEN_NAME_PATTERNS.get(allergen_key)
        if pattern and pattern.search(dish_name):
            name_conflicts.append(allergen_key)
    if name_conflicts:
        return (
            False,
            "conflict",
            f"Dish '{dish.name}' appears to contain restricted allergen(s) "
            f"based on its name ({', '.join(name_conflicts)}), contradicting missing allergen metadata.",
            None,
        )

    # Honest warning for finfish dishes (dataset tracks 7 allergens; finfish is not one of them).
    warn: str | None = None
    if _FINFISH_NAME_RE.search(dish_name) and not dish_allergens:
        warn = (
            f"'{dish.name}' is a fish dish; the dataset allergen schema does not include a separate "
            "finfish allergen flag."
        )

    return True, "verified", None, warn


def validate_dish_for_user(
    dish: Dish,
    user: User | None,
    restaurant: Restaurant | None = None,
    extra_excluded_allergens: list[str] | None = None,
    check_open: bool = True,
    *,
    diet_override: str | None = None,
    jain_only: bool = False,
    vegan_only: bool = False,
    no_onion_garlic: bool = False,
) -> SafetyCheckResult:
    """
    Run all food-safety checks for a single dish against a user profile plus any
    stricter per-request filters (never relaxing the user's profile restrictions).
    """
    reasons: list[str] = []
    warnings: list[str] = []
    checks: dict[str, str] = {}

    if check_open and restaurant is not None:
        is_open_ok, open_err = check_restaurant_open(restaurant)
        checks["restaurant_open"] = "passed" if is_open_ok else "blocked"
        if not is_open_ok and open_err:
            reasons.append(open_err)

    (
        base_diet,
        require_jain,
        require_vegan,
        require_nog,
        combined_allergens,
        conflict_notes,
    ) = resolve_effective_constraints(
        user,
        diet_override=diet_override,
        jain_only=jain_only,
        vegan_only=vegan_only,
        no_onion_garlic=no_onion_garlic,
        extra_excluded_allergens=extra_excluded_allergens,
    )
    warnings.extend(conflict_notes)

    diet_ok, diet_err = check_diet_compatibility(
        dish,
        base_diet,
        require_jain=require_jain,
        require_vegan=require_vegan,
        require_no_onion_garlic=require_nog,
    )
    checks["diet"] = "passed" if diet_ok else "blocked"
    if require_jain:
        checks["jain"] = "passed" if diet_ok else "blocked"
    if require_vegan:
        checks["vegan"] = "passed" if diet_ok else "blocked"
    if require_nog and not require_jain:
        checks["no_onion_garlic"] = "passed" if diet_ok else "blocked"
    if not diet_ok and diet_err:
        reasons.append(diet_err)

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


def restaurant_has_safe_dish(
    restaurant: Restaurant,
    dishes: list[Dish],
    user: User | None,
    *,
    diet_override: str | None = None,
    jain_only: bool = False,
    vegan_only: bool = False,
    no_onion_garlic: bool = False,
    extra_excluded_allergens: list[str] | None = None,
) -> tuple[bool, int]:
    """
    Determine whether a restaurant offers at least one dish passing all safety
    checks for the user + per-request constraints.

    Returns `(has_safe_dish, safe_dish_count)`.
    """
    safe_count = 0
    for dish in dishes:
        res = validate_dish_for_user(
            dish=dish,
            user=user,
            restaurant=restaurant,
            extra_excluded_allergens=extra_excluded_allergens,
            check_open=False,
            diet_override=diet_override,
            jain_only=jain_only,
            vegan_only=vegan_only,
            no_onion_garlic=no_onion_garlic,
        )
        if res.allowed:
            safe_count += 1
    return safe_count > 0, safe_count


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
