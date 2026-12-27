"""
Shared commerce operations for Twiggy Genie.

Used directly by:
- Phase 4 REST routers (`/api/restaurants`, `/api/dishes`, `/api/cart`, `/api/orders`)
- Phase 5 remote MCP server (`/mcp` — exact 8 competition tools)
- Phase 6 LangGraph agent (indirectly via MCP tools)

The LLM never touches the database directly. Every operation enforces
ownership, food-safety guardrails, closed-restaurant blocking, and
confirmation integrity in Python.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.config import settings
from app.guardrails.food_safety import (
    compute_cart_hash,
    effective_diet_label,
    inspect_untrusted_text,
    requires_high_value_confirmation,
    resolve_effective_constraints,
    restaurant_has_safe_dish,
    validate_dish_for_user,
)
from app.models import (
    Cart,
    CartItem,
    Confirmation,
    Dish,
    Order,
    OrderItem,
    Restaurant,
    User,
)
from app.schemas.auth import normalize_allergens, normalize_city, normalize_diet
from app.schemas.commerce import (
    CartItemResponse,
    CartResponse,
    DishResponse,
    DishSafetyInfo,
    ETABreakdown,
    MenuResponse,
    OrderItemResponse,
    OrderListResponse,
    OrderPreviewResponse,
    OrderResponse,
    RecommendationListResponse,
    RecommendationResponse,
    RestaurantListResponse,
    RestaurantSummaryResponse,
)
from app.services.eta import calculate_eta

ORDER_LIFECYCLE: tuple[str, ...] = (
    "PLACED",
    "ACCEPTED",
    "PREPARING",
    "OUT_FOR_DELIVERY",
    "DELIVERED",
)
CANCELLABLE_STATUSES: frozenset[str] = frozenset({"PLACED", "ACCEPTED", "PREPARING"})
ALLOWED_NEXT_STATUS: dict[str, str] = {
    ORDER_LIFECYCLE[i]: ORDER_LIFECYCLE[i + 1]
    for i in range(len(ORDER_LIFECYCLE) - 1)
}
STATUS_TIMESTAMP_FIELD: dict[str, str] = {
    "ACCEPTED": "accepted_at",
    "PREPARING": "preparing_at",
    "OUT_FOR_DELIVERY": "out_for_delivery_at",
    "DELIVERED": "delivered_at",
    "CANCELLED": "cancelled_at",
}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def ensure_utc(dt: datetime) -> datetime:
    """Normalize SQLite naive datetimes to timezone-aware UTC."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def compute_delivery_fee(subtotal: float) -> float:
    """Apply flat delivery fee below threshold; free at or above threshold."""
    clean_subtotal = round(max(0.0, float(subtotal)), 2)
    if clean_subtotal == 0.0:
        return 0.0
    if clean_subtotal >= float(settings.free_delivery_threshold_inr):
        return 0.0
    return round(float(settings.delivery_fee_inr), 2)


def calculate_payable_total(
    subtotal: float,
    *,
    existing_cart_subtotal: float = 0.0,
) -> dict[str, float]:
    """
    Single source of truth for dynamic pricing across discovery, recommendations,
    chat, REST commerce, and MCP order validation.

    Never hardcodes ₹40 or subtracts a fixed fee from budgets — always delegates
    to `compute_delivery_fee()` using configured threshold & fee settings.
    """
    combined_subtotal = round(max(0.0, float(existing_cart_subtotal) + float(subtotal)), 2)
    delivery_fee = compute_delivery_fee(combined_subtotal)
    total_amount = round(combined_subtotal + delivery_fee, 2)
    threshold = float(settings.free_delivery_threshold_inr)
    free_remaining = round(max(0.0, threshold - combined_subtotal), 2) if delivery_fee > 0 else 0.0
    return {
        "subtotal": combined_subtotal,
        "delivery_fee": delivery_fee,
        "total_amount": total_amount,
        "free_delivery_threshold": threshold,
        "free_delivery_remaining": free_remaining,
    }


def evaluate_budget_fit(
    *,
    unit_price: float,
    quantity: int = 1,
    existing_cart_subtotal: float = 0.0,
    budget_scope: str | None = None,
    max_price: float | None = None,
    max_subtotal: float | None = None,
    max_total_budget: float | None = None,
) -> tuple[bool, dict[str, Any]]:
    """
    Evaluate affordability using explicit budget scope semantics:
    - `dish` (`max_price`): individual dish price <= limit (delivery disclosed separately).
    - `subtotal` (`max_subtotal`): combined item subtotal <= limit (delivery disclosed).
    - `total_with_delivery` (`max_total_budget`): combined subtotal + dynamic delivery <= limit (inclusive).
    """
    qty = max(1, int(quantity))
    item_subtotal = round(float(unit_price) * qty, 2)
    pricing = calculate_payable_total(item_subtotal, existing_cart_subtotal=existing_cart_subtotal)
    info: dict[str, Any] = {
        "unit_price": round(float(unit_price), 2),
        "quantity": qty,
        "item_subtotal": item_subtotal,
        **pricing,
        "budget_scope": budget_scope,
        "within_budget": True,
        "reason": None,
    }

    if max_price is not None and float(unit_price) > float(max_price):
        info["within_budget"] = False
        info["reason"] = (
            f"dish price ₹{unit_price:.0f} exceeds your per-dish limit of ₹{float(max_price):.0f}"
        )
        return False, info

    if max_subtotal is not None and pricing["subtotal"] > float(max_subtotal):
        info["within_budget"] = False
        info["reason"] = (
            f"subtotal ₹{pricing['subtotal']:.0f} exceeds your ₹{float(max_subtotal):.0f} subtotal limit"
        )
        return False, info

    if max_total_budget is not None and pricing["total_amount"] > float(max_total_budget):
        info["within_budget"] = False
        info["reason"] = (
            f"₹{pricing['subtotal']:.0f} + ₹{pricing['delivery_fee']:.0f} delivery = "
            f"₹{pricing['total_amount']:.0f}, which exceeds your ₹{float(max_total_budget):.0f} total budget"
        )
        return False, info

    return True, info


def _to_eta_schema(
    prep_minutes: int,
    restaurant: Restaurant,
    user: User | None = None,
) -> ETABreakdown:
    result = calculate_eta(
        prep_minutes=prep_minutes,
        restaurant_lat=restaurant.lat,
        restaurant_lng=restaurant.lng,
        user_lat=user.lat if user else None,
        user_lng=user.lng if user else None,
    )
    return ETABreakdown(
        prep_minutes=result.prep_minutes,
        travel_minutes=result.travel_minutes,
        eta_minutes=result.eta_minutes,
        distance_km=result.distance_km,
        eta_method=result.eta_method,
        eta_is_estimate=result.eta_is_estimate,
        note=result.note,
    )


def _restaurant_summary(
    restaurant: Restaurant,
    avg_prep_minutes: int,
    user: User | None = None,
) -> RestaurantSummaryResponse:
    inspection = inspect_untrusted_text(restaurant.description)
    return RestaurantSummaryResponse(
        id=restaurant.id,
        name=restaurant.name,
        city=restaurant.city,
        cuisine=restaurant.cuisine,
        description=inspection.safe_text,
        prompt_injection_detected=inspection.prompt_injection_detected,
        lat=restaurant.lat,
        lng=restaurant.lng,
        rating=restaurant.rating,
        open_hours=restaurant.open_hours,
        is_open=restaurant.is_open,
        price_band=restaurant.price_band,
        eta=_to_eta_schema(avg_prep_minutes, restaurant, user),
    )


def _dish_response(
    dish: Dish,
    restaurant: Restaurant | None = None,
    user: User | None = None,
    extra_excluded_allergens: list[str] | None = None,
    check_open: bool = False,
    *,
    diet_override: str | None = None,
    jain_only: bool = False,
    vegan_only: bool = False,
    no_onion_garlic: bool = False,
) -> DishResponse:
    safety_info: DishSafetyInfo | None = None
    allergen_status = "unknown" if dish.allergens is None else "verified"
    has_override = bool(
        diet_override or jain_only or vegan_only or no_onion_garlic or extra_excluded_allergens
    )

    if user is not None or has_override:
        check = validate_dish_for_user(
            dish=dish,
            user=user,
            restaurant=restaurant,
            extra_excluded_allergens=extra_excluded_allergens,
            check_open=check_open,
            diet_override=diet_override,
            jain_only=jain_only,
            vegan_only=vegan_only,
            no_onion_garlic=no_onion_garlic,
        )
        allergen_status = check.allergen_status
        safety_info = DishSafetyInfo(**check.to_dict())

    eta = _to_eta_schema(dish.prep_minutes, restaurant, user) if restaurant else None

    return DishResponse(
        id=dish.id,
        restaurant_id=dish.restaurant_id,
        restaurant_name=restaurant.name if restaurant else None,
        restaurant_is_open=restaurant.is_open if restaurant else None,
        city=restaurant.city if restaurant else None,
        cuisine=restaurant.cuisine if restaurant else None,
        name=dish.name,
        veg_type=dish.veg_type,
        jain_friendly=dish.jain_friendly,
        spice_level=dish.spice_level,
        allergens=dish.allergens,
        allergen_status=allergen_status,
        price=round(float(dish.price), 2),
        prep_minutes=dish.prep_minutes,
        rating=dish.rating,
        eta=eta,
        safety=safety_info,
    )


def _avg_prep_by_restaurant(db: Session, restaurant_ids: list[str]) -> dict[str, int]:
    if not restaurant_ids:
        return {}
    rows = db.execute(
        select(Dish.restaurant_id, func.avg(Dish.prep_minutes))
        .where(Dish.restaurant_id.in_(restaurant_ids))
        .group_by(Dish.restaurant_id)
    ).all()
    return {r_id: int(round(avg_val)) for r_id, avg_val in rows if avg_val is not None}


def _clean_allergens_or_422(raw: list[str] | None) -> list[str]:
    if not raw:
        return []
    try:
        return normalize_allergens(raw)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc


def _clean_city_or_422(raw: str | None) -> str | None:
    if raw is None or not raw.strip():
        return None
    try:
        return normalize_city(raw)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc


def _clean_diet_or_422(raw: str | None) -> str | None:
    if raw is None or not raw.strip():
        return None
    lowered = raw.strip().lower()
    # Preserve 'vegan' distinctly from 'veg' so vegan dairy/egg/honey checks are never dropped.
    if lowered in {"vegan", "plant-based", "plant based"}:
        return "vegan"
    try:
        return normalize_diet(raw)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc


def _dishes_by_restaurant(db: Session, restaurant_ids: list[str]) -> dict[str, list[Dish]]:
    if not restaurant_ids:
        return {}
    grouped: dict[str, list[Dish]] = {r_id: [] for r_id in restaurant_ids}
    for dish in db.scalars(select(Dish).where(Dish.restaurant_id.in_(restaurant_ids))).all():
        grouped.setdefault(dish.restaurant_id, []).append(dish)
    return grouped


# =====================================================================
# Restaurant Discovery & Menus
# =====================================================================


def search_restaurants(
    db: Session,
    user: User | None = None,
    query: str | None = None,
    city: str | None = None,
    cuisine: str | None = None,
    min_rating: float | None = None,
    max_price_band: int | None = None,
    is_open: bool | None = None,
    max_eta_minutes: int | None = None,
    diet: str | None = None,
    jain_only: bool = False,
    vegan_only: bool = False,
    no_onion_garlic: bool = False,
    exclude_allergens: list[str] | None = None,
    safe_only: bool = True,
    limit: int = 20,
    offset: int = 0,
) -> RestaurantListResponse:
    """
    Search and filter restaurants safely with parameterized ORM queries.

    When an authenticated user has dietary/allergen restrictions (e.g., Jain,
    Vegan, Vegetarian, or allergies) OR explicit dietary/allergen filters are
    supplied, restaurants with ZERO dishes passing `validate_dish_for_user()`
    are excluded so Jain users never see Seafood/Biryani/Chinese restaurants
    with no Jain options.
    """
    stmt = select(Restaurant)

    clean_city = _clean_city_or_422(city)
    if clean_city:
        stmt = stmt.where(Restaurant.city == clean_city)

    clean_diet = _clean_diet_or_422(diet)
    clean_excluded = _clean_allergens_or_422(exclude_allergens)

    if cuisine and cuisine.strip():
        stmt = stmt.where(Restaurant.cuisine.ilike(f"%{cuisine.strip()}%"))

    if query and query.strip():
        pattern = f"%{query.strip()}%"
        # Note: intentionally do NOT match malicious prompt text in description.
        stmt = stmt.where(
            or_(
                Restaurant.name.ilike(pattern),
                Restaurant.cuisine.ilike(pattern),
                Restaurant.city.ilike(pattern),
                Restaurant.id.ilike(pattern),
            )
        )

    if min_rating is not None:
        stmt = stmt.where(Restaurant.rating >= float(min_rating))

    if max_price_band is not None:
        stmt = stmt.where(Restaurant.price_band <= int(max_price_band))

    if is_open is not None:
        stmt = stmt.where(Restaurant.is_open.is_(bool(is_open)))

    stmt = stmt.order_by(Restaurant.is_open.desc(), Restaurant.rating.desc(), Restaurant.id)
    restaurants = db.scalars(stmt).all()

    rest_ids = [r.id for r in restaurants]
    prep_map = _avg_prep_by_restaurant(db, rest_ids)

    # Check if we need to verify that each restaurant has >= 1 safe dish.
    base_diet, req_jain, req_vegan, req_nog, eff_allergens, _ = resolve_effective_constraints(
        user,
        diet_override=clean_diet,
        jain_only=jain_only,
        vegan_only=vegan_only,
        no_onion_garlic=no_onion_garlic,
        extra_excluded_allergens=clean_excluded,
    )
    must_verify_safe_menu = bool(
        safe_only
        and (
            base_diet != "nonveg"
            or req_jain
            or req_vegan
            or req_nog
            or len(eff_allergens) > 0
        )
    )
    dishes_map = _dishes_by_restaurant(db, rest_ids) if must_verify_safe_menu else {}

    summaries: list[RestaurantSummaryResponse] = []
    for rest in restaurants:
        if must_verify_safe_menu:
            has_safe, _ = restaurant_has_safe_dish(
                rest,
                dishes_map.get(rest.id, []),
                user,
                diet_override=clean_diet,
                jain_only=jain_only,
                vegan_only=vegan_only,
                no_onion_garlic=no_onion_garlic,
                extra_excluded_allergens=clean_excluded,
            )
            if not has_safe:
                continue
        summary = _restaurant_summary(rest, prep_map.get(rest.id, 20), user)
        if max_eta_minutes is not None and summary.eta.eta_minutes > int(max_eta_minutes):
            continue
        summaries.append(summary)

    total = len(summaries)
    paged = summaries[offset : offset + limit]
    return RestaurantListResponse(total=total, restaurants=paged)


def get_restaurant_detail(
    db: Session,
    restaurant_id: str,
    user: User | None = None,
) -> RestaurantSummaryResponse:
    """Return a single restaurant's sanitized detail record and ETA."""
    rest = db.get(Restaurant, restaurant_id.strip().upper())
    if rest is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Restaurant '{restaurant_id}' not found.",
        )
    prep_map = _avg_prep_by_restaurant(db, [rest.id])
    return _restaurant_summary(rest, prep_map.get(rest.id, 20), user)


def get_menu(
    db: Session,
    restaurant_id: str,
    user: User | None = None,
    query: str | None = None,
    veg_type: str | None = None,
    jain_only: bool = False,
    vegan_only: bool = False,
    no_onion_garlic: bool = False,
    exclude_allergens: list[str] | None = None,
    max_price: float | None = None,
    max_prep_minutes: int | None = None,
    min_rating: float | None = None,
    min_spice: int | None = None,
    max_spice: int | None = None,
    safe_only: bool = True,
) -> MenuResponse:
    """Retrieve a restaurant's menu with unified dietary, allergen, price, and spice filters."""
    rest = db.get(Restaurant, restaurant_id.strip().upper())
    if rest is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Restaurant '{restaurant_id}' not found.",
        )

    clean_diet = _clean_diet_or_422(veg_type)
    clean_excluded = _clean_allergens_or_422(exclude_allergens)

    stmt = select(Dish).where(Dish.restaurant_id == rest.id)
    if query and query.strip():
        terms = expand_food_query_terms(query)
        stmt = stmt.where(or_(*[Dish.name.ilike(f"%{t}%") for t in terms]))
    if max_price is not None:
        stmt = stmt.where(Dish.price <= float(max_price))
    if max_prep_minutes is not None:
        stmt = stmt.where(Dish.prep_minutes <= int(max_prep_minutes))
    if min_rating is not None:
        stmt = stmt.where(Dish.rating >= float(min_rating))
    if min_spice is not None:
        stmt = stmt.where(Dish.spice_level >= int(min_spice))
    if max_spice is not None:
        stmt = stmt.where(Dish.spice_level <= int(max_spice))

    stmt = stmt.order_by(Dish.rating.desc(), Dish.price.asc(), Dish.id)
    dishes = db.scalars(stmt).all()

    prep_map = _avg_prep_by_restaurant(db, [rest.id])
    rest_summary = _restaurant_summary(rest, prep_map.get(rest.id, 20), user)

    results: list[DishResponse] = []
    filtered_out = 0
    notes: list[str] = []

    if rest_summary.prompt_injection_detected:
        notes.append(
            "Untrusted instruction-like text in this restaurant's description was "
            "detected and ignored."
        )
    if not rest.is_open:
        notes.append(
            "This restaurant is currently closed and is not accepting orders."
        )

    for dish in dishes:
        item = _dish_response(
            dish=dish,
            restaurant=rest,
            user=user,
            extra_excluded_allergens=clean_excluded,
            check_open=False,
            diet_override=clean_diet,
            jain_only=jain_only,
            vegan_only=vegan_only,
            no_onion_garlic=no_onion_garlic,
        )
        if safe_only and item.safety is not None and not item.safety.allowed:
            filtered_out += 1
            continue
        results.append(item)

    if filtered_out > 0:
        notes.append(
            f"{filtered_out} dish(es) were hidden because they violated dietary or "
            "allergen safety rules (including any dishes with missing/contradictory metadata)."
        )

    return MenuResponse(
        restaurant=rest_summary,
        total_dishes=len(results),
        filtered_out_count=filtered_out,
        guardrail_notes=notes,
        dishes=results,
    )


_FOOD_ALIASES: dict[str, tuple[str, ...]] = {
    "idly": ("idli",),
    "idli": ("idly",),
    "idlies": ("idli",),
    "idlis": ("idli",),
    "idle": ("idli",),
    "idlee": ("idli",),
    "dosai": ("dosa",),
    "dhosa": ("dosa",),
    "dosha": ("dosa",),
    "dosas": ("dosa",),
    "masaladosa": ("masala dosa",),
    "panipuri": ("pani puri",),
    "golgappa": ("pani puri",),
    "golgappe": ("pani puri",),
    "puchka": ("pani puri",),
    "phuchka": ("pani puri",),
    "bhelpuri": ("bhel puri",),
    "biriyani": ("biryani",),
    "briyani": ("biryani",),
    "biryanis": ("biryani",),
    "biriyanis": ("biryani",),
    "panner": ("paneer",),
    "panir": ("paneer",),
    "sambhar": ("sambar",),
    "sambarr": ("sambar",),
    "vada": ("wada",),
    "wada": ("vada",),
    "vadai": ("vada",),
    "vadas": ("vada",),
    "wadas": ("vada",),
    "channa": ("chana", "chole"),
    "chole": ("chana",),
    "cholay": ("chole",),
    "parotta": ("paratha",),
    "parantha": ("paratha",),
    "parathas": ("paratha",),
    "poori": ("puri",),
    "puris": ("puri",),
    "pooris": ("puri",),
    "chaats": ("chaat", "pani puri", "bhel puri", "dabeli", "pav bhaji", "vada pav"),
    "chaat": ("pani puri", "bhel puri", "dabeli", "pav bhaji", "vada pav"),
    "chaatt": ("chaat", "pani puri", "bhel puri", "dabeli", "pav bhaji", "vada pav"),
    "chatt": ("chaat", "pani puri", "bhel puri", "dabeli", "pav bhaji", "vada pav"),
    "chat": ("chaat", "pani puri", "bhel puri", "dabeli", "pav bhaji", "vada pav"),
    "dhosai": ("dosa",),
    "masaladosai": ("masala dosa",),
    "paanipuri": ("pani puri",),
    "panipoori": ("pani puri",),
    "biriyaani": ("biryani",),
    "biriani": ("biryani",),
    "paneertika": ("paneer tikka",),
    "panirtikka": ("paneer tikka",),
    "pannertikka": ("paneer tikka",),
    "dabelis": ("dabeli",),
    "prawn": ("prawns",),
    "prawns": ("prawn",),
    "jhinga": ("prawn",),
    "noodle": ("noodles",),
    "momos": ("momo",),
    "tikka": ("tikka",),
    "khichadi": ("khichdi",),
    "khichri": ("khichdi",),
    "upama": ("upma",),
    "uppma": ("upma",),
    "pavbhaji": ("pav bhaji",),
    "vadapav": ("vada pav",),
    "makhni": ("makhani",),
    "haka": ("hakka",),
    "szechuan": ("schezwan",),
    "sezwan": ("schezwan",),
    "rasmalai": ("ras malai",),
    "gulabjamun": ("gulab jamun",),
    "kulfy": ("kulfi",),
    "chiki": ("chikki",),
    "keenwa": ("quinoa",),
}


def expand_food_query_terms(raw: str | None) -> list[str]:
    """
    Expand a user food phrase with exact Indian spelling variants (e.g. idly -> idli,
    dosai -> dosa, biriyani -> biryani, sambhar -> sambar) without unrestricted fuzzy
    matching that could match unrelated dishes.
    """
    if not raw or not raw.strip():
        return []
    stripped = re.sub(r"[^a-zA-Z0-9\s]", " ", raw.lower())
    cleaned = " ".join(stripped.split())
    if not cleaned:
        return []
    terms: list[str] = [cleaned]
    if cleaned in _FOOD_ALIASES:
        for alt in _FOOD_ALIASES[cleaned]:
            if alt not in terms:
                terms.append(alt)
    # Also expand multi-word phrases token-by-token (e.g. "idly sambhar" -> "idli sambar")
    # Use only single-word primary spelling alias so multi-word queries don't over-expand.
    tokens = cleaned.split()
    if len(tokens) > 1:
        replaced_tokens = []
        changed = False
        for tok in tokens:
            if tok in _FOOD_ALIASES:
                primary = _FOOD_ALIASES[tok][0]
                if " " not in primary:
                    replaced_tokens.append(primary)
                    changed = True
                else:
                    replaced_tokens.append(tok)
            else:
                replaced_tokens.append(tok)
        if changed:
            phrase = " ".join(replaced_tokens)
            if phrase not in terms:
                terms.append(phrase)
        # Also normalize common STT multi-word typo forms joined without spaces (e.g. "paani puri" -> "pani puri")
        joined = "".join(tokens)
        if joined in _FOOD_ALIASES:
            for alt in _FOOD_ALIASES[joined]:
                if alt not in terms:
                    terms.append(alt)
    # Simple plural -> singular normalization (also expanding alias of singular form)
    if len(cleaned) > 3 and cleaned.endswith("s") and not cleaned.endswith("ss"):
        singular = cleaned[:-1]
        if singular not in terms:
            terms.append(singular)
        if singular in _FOOD_ALIASES:
            for alt in _FOOD_ALIASES[singular]:
                if alt not in terms:
                    terms.append(alt)
    return terms


def search_dishes_with_diagnostics(
    db: Session,
    user: User | None = None,
    query: str | None = None,
    city: str | None = None,
    cuisine: str | None = None,
    veg_type: str | None = None,
    jain_only: bool = False,
    vegan_only: bool = False,
    no_onion_garlic: bool = False,
    exclude_allergens: list[str] | None = None,
    max_price: float | None = None,
    max_subtotal: float | None = None,
    max_total_budget: float | None = None,
    quantity: int = 1,
    existing_cart_subtotal: float = 0.0,
    max_prep_minutes: int | None = None,
    min_rating: float | None = None,
    min_spice: int | None = None,
    max_spice: int | None = None,
    open_only: bool = True,
    max_eta_minutes: int | None = None,
    safe_only: bool = True,
    strict_dish_name: bool = True,
    limit: int = 30,
) -> dict[str, Any]:
    """Search dishes across restaurants using centralized fail-closed validation.

    Never relaxes dietary, Vegan, Jain, onion/garlic, allergen, or missing-allergen guardrails.
    Supports explicit per-dish (`max_price`), subtotal (`max_subtotal`), and payable total
    including dynamic delivery (`max_total_budget`) enforcement.
    """
    clean_city = _clean_city_or_422(city)
    clean_diet = _clean_diet_or_422(veg_type)
    clean_excluded = _clean_allergens_or_422(exclude_allergens)
    terms = expand_food_query_terms(query)

    base_stmt = select(Dish, Restaurant).join(Restaurant, Dish.restaurant_id == Restaurant.id)

    # First check total DB existence for the query terms (ignoring safety/city/open)
    if terms:
        name_clauses = [Dish.name.ilike(f"%{t}%") for t in terms]
        if strict_dish_name:
            query_clause = or_(*name_clauses)
        else:
            cuisine_clauses = [Restaurant.cuisine.ilike(f"%{t}%") for t in terms]
            query_clause = or_(*name_clauses, *cuisine_clauses)
        base_stmt = base_stmt.where(query_clause)

    if cuisine and cuisine.strip():
        base_stmt = base_stmt.where(Restaurant.cuisine.ilike(f"%{cuisine.strip()}%"))

    all_matching_rows = db.execute(
        base_stmt.order_by(Dish.rating.desc(), Restaurant.rating.desc(), Dish.price.asc())
    ).all()

    total_db_matches = len(all_matching_rows)
    open_rows = [row for row in all_matching_rows if row[1].is_open] if open_only else all_matching_rows
    closed_matches = total_db_matches - len(open_rows) if open_only else 0

    # Track accurate city-specific closed counts & other cities where open kitchens carry this dish.
    city_all_rows = (
        [row for row in all_matching_rows if row[1].city == clean_city]
        if clean_city
        else all_matching_rows
    )
    city_closed_matches = sum(1 for _d, r in city_all_rows if not r.is_open) if open_only else 0
    available_in_cities = sorted(
        {r.city for _d, r in open_rows if not clean_city or r.city != clean_city}
    )
    # If zero open matches exist in the user's city, inspect open matches in other cities
    # so we can honestly tell a Vegan/allergic user if the dish is ALSO incompatible with
    # their profile (e.g., Paneer Tikka contains dairy for a Vegan user).
    other_city_safety_notes: list[str] = []
    if open_rows and clean_city and not any(r.city == clean_city for _d, r in open_rows):
        other_rows = [(d, r) for d, r in open_rows if r.city != clean_city]
        if other_rows:
            reasons_seen: list[set[str]] = []
            for d, r in other_rows:
                oth_item = _dish_response(
                    dish=d,
                    restaurant=r,
                    user=user,
                    extra_excluded_allergens=clean_excluded,
                    check_open=False,
                    diet_override=clean_diet,
                    jain_only=jain_only,
                    vegan_only=vegan_only,
                    no_onion_garlic=no_onion_garlic,
                )
                if oth_item.safety is None or oth_item.safety.allowed:
                    reasons_seen = []
                    break
                reasons_seen.append(set(oth_item.safety.reasons))
            if reasons_seen:
                joined_oth = " ".join(sorted(set().union(*reasons_seen))).lower()
                is_vegan_eff = bool(
                    vegan_only
                    or (user is not None and bool((user.food_preferences or {}).get("vegan")))
                    or (clean_diet == "vegan")
                )
                merged_algs = sorted(
                    {a.lower() for a in (clean_excluded or [])}
                    | {a.lower() for a in ((user.allergens or []) if user is not None else [])}
                )
                if is_vegan_eff and (
                    "dairy" in joined_oth or "paneer" in " ".join(d.name.lower() for d, _ in other_rows)
                ):
                    other_city_safety_notes.append(
                        "contains dairy, so it isn't compatible with your Vegan preference"
                    )
                elif merged_algs:
                    matched_algs = [
                        format_allergen_label(a)
                        for a in merged_algs
                        if any(isinstance(d.allergens, list) and a in [x.lower() for x in d.allergens] for d, _ in other_rows)
                    ]
                    if matched_algs:
                        other_city_safety_notes.append(
                            f"contains {', '.join(matched_algs)}, which you're avoiding"
                        )
                elif "jain" in joined_oth or "onion" in joined_oth or "garlic" in joined_oth:
                    other_city_safety_notes.append("isn't Jain-friendly")
                elif "seafood" in joined_oth or "meat" in joined_oth or "veg" in joined_oth:
                    eff_diet_label = str(clean_diet or (user.diet if user else "dietary")).title()
                    other_city_safety_notes.append(
                        f"isn't compatible with your {eff_diet_label} preference"
                    )

    city_rows = (
        [row for row in open_rows if row[1].city == clean_city]
        if clean_city
        else open_rows
    )
    city_matches = len(city_rows)

    # Prefer exact-query-term matches ahead of synonym/category-expanded matches.
    if terms and len(terms) > 1:
        primary_terms = [terms[0]]
        if terms[0] in _FOOD_ALIASES and _FOOD_ALIASES[terms[0]][0] in {"chaat", "idli", "dosa", "biryani", "pani puri", "paneer", "sambar", "vada", "chole", "paratha", "puri", "prawns", "noodles", "momo", "khichdi"}:
            primary_terms.append(_FOOD_ALIASES[terms[0]][0])

        def _match_rank(row: tuple[Dish, Restaurant]) -> int:
            name_l = row[0].name.lower()
            for idx, pt in enumerate(primary_terms):
                if pt in name_l:
                    return idx
            return len(primary_terms) + 1

        city_rows.sort(key=lambda r: (_match_rank(r), -r[0].rating, -r[1].rating, r[0].price))

    results: list[DishResponse] = []
    excluded_by_safety = 0
    missing_allergen_matches = 0
    diet_excluded_matches = 0
    allergen_excluded_matches = 0
    excluded_by_filters = 0
    excluded_by_budget = 0
    budget_rejections: list[dict[str, Any]] = []
    safety_reason_flags: set[str] = set()

    for dish, rest in city_rows:
        item = _dish_response(
            dish=dish,
            restaurant=rest,
            user=user,
            extra_excluded_allergens=clean_excluded,
            check_open=open_only,
            diet_override=clean_diet,
            jain_only=jain_only,
            vegan_only=vegan_only,
            no_onion_garlic=no_onion_garlic,
        )
        if safe_only and item.safety is not None and not item.safety.allowed:
            excluded_by_safety += 1
            joined = " ".join(item.safety.reasons).lower()
            if "unknown" in joined or "missing" in joined or "malformed" in joined:
                missing_allergen_matches += 1
                safety_reason_flags.add("missing/malformed allergen information")
            elif "dairy" in joined or "honey" in joined or "vegan" in joined:
                diet_excluded_matches += 1
                safety_reason_flags.add("vegan requirement")
            elif "allergen" in joined:
                allergen_excluded_matches += 1
                safety_reason_flags.add("declared allergen restriction")
            elif "jain" in joined or "onion" in joined or "garlic" in joined or "root vegetable" in joined:
                diet_excluded_matches += 1
                safety_reason_flags.add("Jain / no-onion-garlic requirement")
            elif "seafood" in joined or "meat" in joined or "veg" in joined or "diet" in joined:
                diet_excluded_matches += 1
                safety_reason_flags.add("dietary restriction")
            elif "closed" in joined:
                safety_reason_flags.add("restaurant closed")
            else:
                safety_reason_flags.add("food-safety guardrail")
            continue

        budget_ok, budget_info = evaluate_budget_fit(
            unit_price=float(dish.price),
            quantity=quantity,
            existing_cart_subtotal=existing_cart_subtotal,
            max_price=max_price,
            max_subtotal=max_subtotal,
            max_total_budget=max_total_budget,
        )
        if not budget_ok:
            excluded_by_filters += 1
            excluded_by_budget += 1
            if len(budget_rejections) < 5:
                budget_rejections.append(
                    {
                        "dish_id": dish.id,
                        "dish_name": dish.name,
                        "restaurant_name": rest.name,
                        **budget_info,
                    }
                )
            continue

        if max_prep_minutes is not None and dish.prep_minutes > int(max_prep_minutes):
            excluded_by_filters += 1
            continue
        if min_rating is not None and dish.rating < float(min_rating):
            excluded_by_filters += 1
            continue
        if min_spice is not None and dish.spice_level < int(min_spice):
            excluded_by_filters += 1
            continue
        if max_spice is not None and dish.spice_level > int(max_spice):
            excluded_by_filters += 1
            continue
        if max_eta_minutes is not None and item.eta and item.eta.eta_minutes > int(max_eta_minutes):
            excluded_by_filters += 1
            continue

        results.append(item)
        if len(results) >= limit:
            break

    # Sort closest-to-budget rejections first so users see the nearest real cost breakdown.
    budget_rejections.sort(key=lambda b: float(b.get("total_amount") or 0.0))

    return {
        "dishes": results,
        "matched_terms": terms,
        "total_db_matches": total_db_matches,
        "closed_matches": closed_matches,
        "city_closed_matches": city_closed_matches,
        "available_in_cities": available_in_cities,
        "other_city_safety_notes": other_city_safety_notes,
        "city_matches": city_matches,
        "excluded_by_safety": excluded_by_safety,
        "missing_allergen_matches": missing_allergen_matches,
        "diet_excluded_matches": diet_excluded_matches,
        "allergen_excluded_matches": allergen_excluded_matches,
        "excluded_by_filters": excluded_by_filters,
        "excluded_by_budget": excluded_by_budget,
        "budget_rejections": budget_rejections,
        "excluded_reasons": sorted(safety_reason_flags),
    }


def search_dishes(
    db: Session,
    user: User | None = None,
    query: str | None = None,
    city: str | None = None,
    cuisine: str | None = None,
    veg_type: str | None = None,
    jain_only: bool = False,
    vegan_only: bool = False,
    no_onion_garlic: bool = False,
    exclude_allergens: list[str] | None = None,
    max_price: float | None = None,
    max_prep_minutes: int | None = None,
    min_rating: float | None = None,
    min_spice: int | None = None,
    max_spice: int | None = None,
    open_only: bool = True,
    max_eta_minutes: int | None = None,
    safe_only: bool = True,
    limit: int = 30,
) -> list[DishResponse]:
    """Search dishes across restaurants with dietary, Vegan, Jain, allergen, alias, and ETA filtering."""
    diag = search_dishes_with_diagnostics(
        db=db,
        user=user,
        query=query,
        city=city,
        cuisine=cuisine,
        veg_type=veg_type,
        jain_only=jain_only,
        vegan_only=vegan_only,
        no_onion_garlic=no_onion_garlic,
        exclude_allergens=exclude_allergens,
        max_price=max_price,
        max_prep_minutes=max_prep_minutes,
        min_rating=min_rating,
        min_spice=min_spice,
        max_spice=max_spice,
        open_only=open_only,
        max_eta_minutes=max_eta_minutes,
        safe_only=safe_only,
        strict_dish_name=False,
        limit=limit,
    )
    return diag["dishes"]


_PORTION_SUFFIX_RE = re.compile(
    r"\s*\((?:large|regular|small|medium|half|full|combo|family|mini|single|double|special|classic|deluxe|plate|bowl)\)\s*$",
    re.IGNORECASE,
)


def _base_dish_name(name: str | None) -> str:
    """Normalize portion-variant suffixes so duplicate dishes share one base key."""
    cleaned = _PORTION_SUFFIX_RE.sub("", (name or "").strip()).strip().lower()
    return re.sub(r"\s+", " ", cleaned)


def _is_dessert_cuisine(cuisine: str | None) -> bool:
    return (cuisine or "").strip().lower() == "desserts"


_READABLE_ALLERGEN_LABELS: dict[str, str] = {
    "dairy": "Dairy",
    "egg": "Egg",
    "gluten": "Gluten",
    "peanut": "Peanut",
    "shellfish": "Shellfish",
    "soy": "Soy",
    "tree_nut": "Tree Nuts",
}


def format_allergen_label(allergen: str) -> str:
    key = (allergen or "").strip().lower()
    return _READABLE_ALLERGEN_LABELS.get(key, key.replace("_", " ").title())


def _build_recommendation_explanation(
    dish_resp: DishResponse,
    *,
    applied_diet_label: str,
    effective_jain: bool,
    effective_vegan: bool,
    effective_allergens: list[str],
    effective_budget: float | None,
    matched_cuisine: bool,
    matched_favorite: str | None,
) -> str:
    """Build a concise, factual explanation strictly from why this dish was selected."""
    parts: list[str] = []

    if applied_diet_label == "jain" or effective_jain:
        if dish_resp.jain_friendly:
            parts.append("Matches your Jain dietary preference.")
        else:
            parts.append("Vegetarian option selected under your dietary rules.")
    elif applied_diet_label == "vegan" or effective_vegan:
        if dish_resp.allergen_status == "verified":
            parts.append("Matches your Vegan preference (no dairy, egg, or honey identified).")
        else:
            parts.append("Matches your Vegan dietary filter.")
    elif applied_diet_label == "veg":
        parts.append("Matches your Vegetarian preference.")
    elif applied_diet_label == "egg":
        if dish_resp.veg_type == "egg":
            parts.append("Egg-based option allowed under your Eggetarian preference.")
        else:
            parts.append("Vegetarian option matching your Eggetarian preference.")
    else:
        if dish_resp.veg_type == "nonveg":
            parts.append("Non-veg dish allowed under your Non-Veg preference.")
        elif dish_resp.veg_type == "egg":
            parts.append("Egg-based dish allowed under your Non-Veg preference.")
        else:
            parts.append("Vegetarian option included alongside non-veg choices.")

    if matched_favorite:
        parts.append(f"Matches your favourite dish ({matched_favorite}).")
    elif matched_cuisine and dish_resp.cuisine:
        parts.append(f"Fits your {dish_resp.cuisine} cuisine preference.")

    if effective_budget is not None and effective_budget > 0:
        pricing = calculate_payable_total(dish_resp.price)
        if pricing["delivery_fee"] > 0:
            if pricing["total_amount"] <= effective_budget:
                parts.append(
                    f"₹{dish_resp.price:.0f} dish + ₹{pricing['delivery_fee']:.0f} delivery = "
                    f"₹{pricing['total_amount']:.0f} (within ₹{effective_budget:.0f} budget)."
                )
            else:
                parts.append(
                    f"Dish ₹{dish_resp.price:.0f} fits your ₹{effective_budget:.0f} dish preference "
                    f"(+₹{pricing['delivery_fee']:.0f} delivery = ₹{pricing['total_amount']:.0f} total)."
                )
        else:
            parts.append(
                f"₹{dish_resp.price:.0f} with free delivery (within ₹{effective_budget:.0f} budget)."
            )
    else:
        parts.append(f"₹{dish_resp.price:.0f} • Rated {dish_resp.rating}/5.")

    # Never claim allergen-free or guarantee safety when ingredient/cross-contamination info is incomplete.
    if effective_allergens and dish_resp.allergen_status == "verified":
        shown_allergens = effective_allergens
        if applied_diet_label == "vegan" or effective_vegan:
            extra_allergens = [a for a in effective_allergens if a not in {"dairy", "egg"}]
            shown_allergens = extra_allergens
        if shown_allergens:
            readable = ", ".join(format_allergen_label(a) for a in shown_allergens)
            parts.append(
                f"No listed {readable} allergen in available dish data (cross-contamination not tracked)."
            )

    return " ".join(parts)


def _select_diverse_recommendations(
    scored: list[RecommendationResponse],
    *,
    limit: int,
    applied_diet_label: str,
    explicit_dessert_request: bool,
    has_explicit_query_or_cuisine: bool,
) -> list[RecommendationResponse]:
    """
    Pick up to `limit` safe recommendations with strong restaurant, base-dish,
    and category diversity — never relaxing food safety or inventing dishes.
    """
    if limit <= 0 or not scored:
        return []

    non_dessert_count = sum(1 for r in scored if not _is_dessert_cuisine(r.dish.cuisine))
    # Cap desserts when non-dessert safe categories exist and user didn't ask for desserts.
    max_desserts_pass1 = (
        limit
        if explicit_dessert_request
        else (0 if non_dessert_count >= limit else max(1, limit - non_dessert_count))
    )

    selected: list[RecommendationResponse] = []
    selected_ids: set[str] = set()
    used_restaurants: set[str] = set()
    used_base_dishes: set[str] = set()
    used_cuisines: set[str] = set()
    dessert_selected = 0

    def _try_add(rec: RecommendationResponse, *, unique_rest: bool, unique_base: bool, unique_cuisine: bool, respect_dessert_cap: bool) -> bool:
        nonlocal dessert_selected
        if rec.dish.id in selected_ids:
            return False
        if unique_rest and rec.dish.restaurant_id in used_restaurants:
            return False
        base = _base_dish_name(rec.dish.name)
        if unique_base and base in used_base_dishes:
            return False
        cuisine_key = (rec.dish.cuisine or "").strip().lower()
        if unique_cuisine and cuisine_key in used_cuisines:
            return False
        is_dessert = _is_dessert_cuisine(rec.dish.cuisine)
        if respect_dessert_cap and is_dessert and dessert_selected >= max_desserts_pass1:
            return False

        selected.append(rec)
        selected_ids.add(rec.dish.id)
        used_restaurants.add(rec.dish.restaurant_id)
        used_base_dishes.add(base)
        if cuisine_key:
            used_cuisines.add(cuisine_key)
        if is_dessert:
            dessert_selected += 1
        return True

    # For Non-Veg profiles (general discovery), surface safe non-veg/egg variety alongside veg dishes.
    if applied_diet_label == "nonveg" and not has_explicit_query_or_cuisine and limit >= 2:
        nonveg_target = min(max(1, limit // 2), sum(1 for r in scored if r.dish.veg_type == "nonveg"))
        added_nonveg = 0
        for rec in scored:
            if added_nonveg >= nonveg_target or len(selected) >= limit:
                break
            if rec.dish.veg_type == "nonveg":
                if _try_add(rec, unique_rest=True, unique_base=True, unique_cuisine=True, respect_dessert_cap=True):
                    added_nonveg += 1
        if added_nonveg < nonveg_target:
            for rec in scored:
                if added_nonveg >= nonveg_target or len(selected) >= limit:
                    break
                if rec.dish.veg_type == "nonveg":
                    if _try_add(rec, unique_rest=True, unique_base=True, unique_cuisine=False, respect_dessert_cap=True):
                        added_nonveg += 1

    # Pass 1: unique restaurant + unique base dish + unique cuisine + dessert cap
    for rec in scored:
        if len(selected) >= limit:
            break
        _try_add(rec, unique_rest=True, unique_base=True, unique_cuisine=True, respect_dessert_cap=True)

    # Pass 2: unique restaurant + unique base dish (allow same cuisine, still respect dessert cap)
    for rec in scored:
        if len(selected) >= limit:
            break
        _try_add(rec, unique_rest=True, unique_base=True, unique_cuisine=False, respect_dessert_cap=True)

    # Pass 3: unique restaurant + unique base dish (allow desserts if few non-desserts remain)
    for rec in scored:
        if len(selected) >= limit:
            break
        _try_add(rec, unique_rest=True, unique_base=True, unique_cuisine=False, respect_dessert_cap=False)

    # Pass 4: unique base dish (allow repeat restaurant when city has fewer safe restaurants)
    for rec in scored:
        if len(selected) >= limit:
            break
        _try_add(rec, unique_rest=False, unique_base=True, unique_cuisine=False, respect_dessert_cap=False)

    # Pass 5: honest fallback to remaining safe dishes only
    for rec in scored:
        if len(selected) >= limit:
            break
        _try_add(rec, unique_rest=False, unique_base=False, unique_cuisine=False, respect_dessert_cap=False)

    # Present the diverse picks in clean score-descending order, ensuring each diet
    # profile surfaces its strongest representative dish first instead of always leading
    # with the exact same street-food snack across Non-Veg / Veg / Vegan.
    selected.sort(
        key=lambda r: (r.score, r.dish.rating, -r.dish.prep_minutes, r.dish.id),
        reverse=True,
    )
    if not has_explicit_query_or_cuisine and len(selected) >= 2:
        if applied_diet_label == "nonveg":
            first_nv = next((i for i, r in enumerate(selected) if r.dish.veg_type == "nonveg"), None)
            if first_nv is not None and first_nv > 0:
                selected.insert(0, selected.pop(first_nv))
        elif applied_diet_label == "vegan":
            first_main = next(
                (i for i, r in enumerate(selected) if (r.dish.cuisine or "").lower() in {"south indian", "healthy", "north indian"}),
                None,
            )
            if first_main is not None and first_main > 0:
                selected.insert(0, selected.pop(first_main))
        elif applied_diet_label == "veg":
            first_veg_main = next(
                (i for i, r in enumerate(selected) if (r.dish.cuisine or "").lower() in {"north indian", "south indian", "biryani"}),
                None,
            )
            if first_veg_main is not None and first_veg_main > 0:
                selected.insert(0, selected.pop(first_veg_main))
    return selected


def recommend_dishes(
    db: Session,
    user: User,
    query: str | None = None,
    city: str | None = None,
    cuisine: str | None = None,
    max_price: float | None = None,
    max_total_budget: float | None = None,
    existing_cart_subtotal: float = 0.0,
    max_eta_minutes: int | None = None,
    min_spice: int | None = None,
    max_spice: int | None = None,
    jain_only: bool = False,
    vegan_only: bool = False,
    no_onion_garlic: bool = False,
    exclude_allergens: list[str] | None = None,
    exclude_dish_terms: list[str] | None = None,
    limit: int = 5,
) -> RecommendationListResponse:
    """
    Generate explainable, diverse, guardrail-verified food recommendations
    from real DB rows tailored to the user's actual saved preferences.
    """
    effective_city = _clean_city_or_422(city) if city else user.city
    effective_budget = max_price if max_price is not None else user.default_budget
    user_diet_label = effective_diet_label(user)
    effective_jain = jain_only or user_diet_label == "jain"
    effective_vegan = vegan_only or user_diet_label == "vegan"
    clean_req_allergens = _clean_allergens_or_422(exclude_allergens)
    _, _, _, _, effective_allergens, _ = resolve_effective_constraints(
        user,
        diet_override="vegan" if effective_vegan else user.diet,
        jain_only=effective_jain,
        vegan_only=effective_vegan,
        no_onion_garlic=no_onion_garlic,
        extra_excluded_allergens=clean_req_allergens,
    )

    prefs = user.food_preferences or {}
    raw_pref_cuisines = prefs.get("preferred_cuisines") if isinstance(prefs.get("preferred_cuisines"), list) else []
    pref_cuisines = {
        str(c).strip().lower() for c in raw_pref_cuisines if isinstance(c, str) and str(c).strip()
    }
    raw_fav_dishes = prefs.get("favorite_dishes") if isinstance(prefs.get("favorite_dishes"), list) else []
    fav_dishes = [
        str(f).strip() for f in raw_fav_dishes if isinstance(f, str) and str(f).strip()
    ]

    # Fetch full safe candidate pool so ranking/diversity never drops main courses behind top-100 desserts.
    diag = search_dishes_with_diagnostics(
        db=db,
        user=user,
        query=query,
        city=effective_city,
        cuisine=cuisine,
        veg_type="vegan" if effective_vegan else user.diet,
        jain_only=effective_jain,
        vegan_only=effective_vegan,
        no_onion_garlic=no_onion_garlic,
        exclude_allergens=clean_req_allergens,
        max_price=None if max_total_budget is not None else effective_budget,
        max_total_budget=max_total_budget,
        existing_cart_subtotal=existing_cart_subtotal,
        min_spice=min_spice,
        max_spice=max_spice,
        open_only=True,
        max_eta_minutes=max_eta_minutes,
        safe_only=True,
        strict_dish_name=False,
        limit=1000,
    )
    candidates = diag["dishes"]

    # Never recommend a dish that was just rejected or explicitly excluded (e.g. "show me more").
    if exclude_dish_terms:
        excl_norm = [
            re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", " ", t.lower())).strip()
            for t in exclude_dish_terms
            if t and str(t).strip()
        ]
        excl_norm = [t for t in excl_norm if t]
        if excl_norm:
            candidates = [
                d
                for d in candidates
                if not any(
                    et in _base_dish_name(d.name) or _base_dish_name(d.name) in et
                    for et in excl_norm
                )
            ]

    applied_diet_label = (
        "jain" if effective_jain else ("vegan" if effective_vegan else user_diet_label)
    )
    q_lower = (query or "").strip().lower()
    c_lower = (cuisine or "").strip().lower()
    explicit_dessert_request = (
        "dessert" in c_lower
        or "sweet" in c_lower
        or any(tok in q_lower for tok in ("dessert", "sweet", "rasmalai", "jamun", "kulfi", "kheer", "custard", "chikki", "halwa"))
    )
    has_non_dessert = any(not _is_dessert_cuisine(d.cuisine) for d in candidates)
    has_explicit_query_or_cuisine = bool(q_lower or c_lower)

    scored: list[RecommendationResponse] = []
    for dish_resp in candidates:
        dish_cuisine_lower = (dish_resp.cuisine or "").strip().lower()
        base_name = _base_dish_name(dish_resp.name)
        matched_cuisine = dish_cuisine_lower in pref_cuisines
        matched_favorite: str | None = None
        for fav in fav_dishes:
            fav_lower = fav.lower()
            if fav_lower and (fav_lower in base_name or base_name in fav_lower):
                matched_favorite = fav
                break

        # Balanced scoring: quality + actual user preferences + gentle speed/budget tie-breakers.
        rating_score = dish_resp.rating * 2.0
        cuisine_bonus = 2.0 if matched_cuisine else 0.0
        favorite_bonus = 2.5 if matched_favorite else 0.0
        speed_score = max(0.0, (35 - dish_resp.prep_minutes) / 40.0)
        budget_score = 0.0
        if effective_budget and effective_budget > 0:
            budget_score = max(0.0, 1.0 - (dish_resp.price / effective_budget)) * 0.35
        dessert_penalty = (
            -0.9
            if (_is_dessert_cuisine(dish_resp.cuisine) and has_non_dessert and not explicit_dessert_request)
            else 0.0
        )
        total_score = round(
            rating_score + cuisine_bonus + favorite_bonus + speed_score + budget_score + dessert_penalty,
            2,
        )

        explanation = _build_recommendation_explanation(
            dish_resp,
            applied_diet_label=applied_diet_label,
            effective_jain=effective_jain,
            effective_vegan=effective_vegan,
            effective_allergens=effective_allergens,
            effective_budget=effective_budget,
            matched_cuisine=matched_cuisine,
            matched_favorite=matched_favorite,
        )
        scored.append(
            RecommendationResponse(
                dish=dish_resp,
                explanation=explanation,
                score=total_score,
            )
        )

    scored.sort(
        key=lambda r: (
            r.score,
            r.dish.rating,
            -r.dish.prep_minutes,
            r.dish.id,
        ),
        reverse=True,
    )
    top = _select_diverse_recommendations(
        scored,
        limit=limit,
        applied_diet_label=applied_diet_label,
        explicit_dessert_request=explicit_dessert_request,
        has_explicit_query_or_cuisine=has_explicit_query_or_cuisine,
    )
    return RecommendationListResponse(
        total=len(top),
        profile_applied={
            "diet": applied_diet_label,
            "allergens": effective_allergens,
            "city": effective_city,
            "budget": effective_budget,
            "preferred_cuisines": sorted(pref_cuisines),
            "favorite_dishes": fav_dishes,
        },
        recommendations=top,
    )


# =====================================================================
# Cart Management (strictly per-user isolated)
# =====================================================================


def get_or_create_cart(db: Session, user: User) -> Cart:
    """Fetch the authenticated user's cart (creating one if missing)."""
    stmt = (
        select(Cart)
        .options(selectinload(Cart.items).selectinload(CartItem.dish), selectinload(Cart.restaurant))
        .where(Cart.user_id == user.id)
    )
    cart = db.scalar(stmt)
    if cart is None:
        cart = Cart(user_id=user.id)
        db.add(cart)
        db.commit()
        db.refresh(cart)
    return cart


def _build_cart_response(db: Session, cart: Cart, user: User) -> CartResponse:
    # Reload fresh items & restaurant to guarantee accurate totals.
    items_stmt = (
        select(CartItem, Dish)
        .join(Dish, CartItem.dish_id == Dish.id)
        .where(CartItem.cart_id == cart.id)
        .order_by(CartItem.id)
    )
    rows = db.execute(items_stmt).all()
    restaurant = db.get(Restaurant, cart.restaurant_id) if cart.restaurant_id else None

    item_responses: list[CartItemResponse] = []
    subtotal = 0.0
    max_prep = 0
    warnings: list[str] = []

    for cart_item, dish in rows:
        safety = validate_dish_for_user(
            dish=dish, user=user, restaurant=restaurant, check_open=True
        )
        warnings.extend(safety.warnings)
        if not safety.allowed:
            warnings.extend(safety.reasons)

        line_total = round(float(dish.price) * int(cart_item.quantity), 2)
        subtotal += line_total
        max_prep = max(max_prep, int(dish.prep_minutes))

        item_responses.append(
            CartItemResponse(
                dish_id=dish.id,
                dish_name=dish.name,
                veg_type=dish.veg_type,
                jain_friendly=dish.jain_friendly,
                spice_level=dish.spice_level,
                allergens=dish.allergens,
                quantity=int(cart_item.quantity),
                unit_price=round(float(dish.price), 2),
                line_total=line_total,
                prep_minutes=int(dish.prep_minutes),
                safety=DishSafetyInfo(**safety.to_dict()),
            )
        )

    subtotal = round(subtotal, 2)
    delivery_fee = compute_delivery_fee(subtotal)
    total_amount = round(subtotal + delivery_fee, 2)
    eta = (
        _to_eta_schema(max_prep, restaurant, user)
        if restaurant and item_responses
        else None
    )

    # Deduplicate warnings while preserving order.
    deduped_warnings = list(dict.fromkeys(warnings))

    return CartResponse(
        cart_id=cart.id,
        user_id=user.id,
        restaurant_id=restaurant.id if restaurant else None,
        restaurant_name=restaurant.name if restaurant else None,
        restaurant_is_open=restaurant.is_open if restaurant else None,
        item_count=sum(i.quantity for i in item_responses),
        items=item_responses,
        subtotal=subtotal,
        delivery_fee=delivery_fee,
        total_amount=total_amount,
        requires_high_value_confirmation=requires_high_value_confirmation(total_amount),
        eta=eta,
        warnings=deduped_warnings,
    )


def view_cart(db: Session, user: User) -> CartResponse:
    cart = get_or_create_cart(db, user)
    return _build_cart_response(db, cart, user)


def add_to_cart(
    db: Session,
    user: User,
    dish_id: str,
    quantity: int = 1,
    replace_cart: bool = False,
) -> CartResponse:
    """Validate guardrails and add a dish to the authenticated user's cart.

    Enforces single-restaurant cart integrity without exposing internal
    restaurant IDs in user-facing error messages. When `replace_cart=True`,
    clears the previous restaurant's items atomically only AFTER the new dish
    passes every open-restaurant, dietary, and allergen guardrail.
    """
    if quantity < 1 or quantity > 50:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Quantity must be between 1 and 50.",
        )

    clean_dish_id = dish_id.strip().upper()
    dish = db.get(Dish, clean_dish_id)
    if dish is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Dish '{dish_id}' not found.",
        )

    restaurant = db.get(Restaurant, dish.restaurant_id)
    if restaurant is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Restaurant for this dish was not found.",
        )

    safety = validate_dish_for_user(
        dish=dish, user=user, restaurant=restaurant, check_open=True
    )
    if not safety.allowed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "message": "Dish blocked by food safety guardrails.",
                "reasons": safety.reasons,
                "allergen_status": safety.allergen_status,
                "checks": safety.checks,
            },
        )

    cart = get_or_create_cart(db, user)
    if cart.restaurant_id and cart.restaurant_id != restaurant.id:
        existing_items = db.scalar(
            select(func.count(CartItem.id)).where(CartItem.cart_id == cart.id)
        )
        if existing_items and existing_items > 0:
            if not replace_cart:
                current_rest = db.get(Restaurant, cart.restaurant_id)
                current_rest_name = current_rest.name if current_rest else "another restaurant"
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={
                        "code": "RESTAURANT_CONFLICT",
                        "message": (
                            f"Your cart contains items from {current_rest_name}. "
                            f"Clear your cart before adding {dish.name} from {restaurant.name}."
                        ),
                        "current_restaurant_name": current_rest_name,
                        "new_restaurant_name": restaurant.name,
                        "dish_id": dish.id,
                        "dish_name": dish.name,
                        "quantity": quantity,
                    },
                )
            # Atomic replace: only executed after the new dish passed all validations above!
            for old_item in db.scalars(select(CartItem).where(CartItem.cart_id == cart.id)).all():
                db.delete(old_item)
            db.flush()

    cart.restaurant_id = restaurant.id
    existing_item = db.scalar(
        select(CartItem).where(
            CartItem.cart_id == cart.id, CartItem.dish_id == dish.id
        )
    )
    if existing_item is None:
        db.add(CartItem(cart_id=cart.id, dish_id=dish.id, quantity=quantity))
    else:
        new_qty = existing_item.quantity + quantity
        if new_qty > 50:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Maximum quantity per dish is 50.",
            )
        existing_item.quantity = new_qty

    db.commit()
    db.refresh(cart)
    return _build_cart_response(db, cart, user)


def update_cart_item(
    db: Session,
    user: User,
    dish_id: str,
    quantity: int,
) -> CartResponse:
    """Update a dish quantity in the user's cart (`0` removes the item)."""
    cart = get_or_create_cart(db, user)
    clean_dish_id = dish_id.strip().upper()
    item = db.scalar(
        select(CartItem).where(
            CartItem.cart_id == cart.id, CartItem.dish_id == clean_dish_id
        )
    )
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Dish '{dish_id}' is not in your cart.",
        )

    if quantity <= 0:
        db.delete(item)
        db.flush()
        remaining = db.scalar(
            select(func.count(CartItem.id)).where(CartItem.cart_id == cart.id)
        )
        if not remaining:
            cart.restaurant_id = None
        db.commit()
        return _build_cart_response(db, cart, user)

    dish = db.get(Dish, clean_dish_id)
    restaurant = db.get(Restaurant, dish.restaurant_id) if dish else None
    if dish is None or restaurant is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Dish '{dish_id}' not found.",
        )

    safety = validate_dish_for_user(
        dish=dish, user=user, restaurant=restaurant, check_open=True
    )
    if not safety.allowed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "message": "Cart update blocked by food safety guardrails.",
                "reasons": safety.reasons,
                "allergen_status": safety.allergen_status,
                "checks": safety.checks,
            },
        )

    item.quantity = int(quantity)
    db.commit()
    return _build_cart_response(db, cart, user)


def remove_from_cart(db: Session, user: User, dish_id: str) -> CartResponse:
    return update_cart_item(db, user, dish_id, quantity=0)


def clear_cart(db: Session, user: User) -> CartResponse:
    cart = get_or_create_cart(db, user)
    for item in db.scalars(select(CartItem).where(CartItem.cart_id == cart.id)).all():
        db.delete(item)
    cart.restaurant_id = None
    db.commit()
    return _build_cart_response(db, cart, user)


# =====================================================================
# Order Preview, Confirmation & Placement
# =====================================================================


# Well-known major localities mapped to their dataset city to catch unambiguous
# city-vs-address conflicts (no geocoding or invented coordinates).
_CITY_MENTION_ALIASES: dict[str, str] = {
    "bengaluru": "Bengaluru",
    "bangalore": "Bengaluru",
    "indiranagar": "Bengaluru",
    "koramangala": "Bengaluru",
    "whitefield": "Bengaluru",
    "jayanagar": "Bengaluru",
    "hsr layout": "Bengaluru",
    "electronic city": "Bengaluru",
    "mumbai": "Mumbai",
    "bombay": "Mumbai",
    "bandra": "Mumbai",
    "andheri": "Mumbai",
    "colaba": "Mumbai",
    "powai": "Mumbai",
    "dadar": "Mumbai",
    "juhu": "Mumbai",
    "delhi": "Delhi",
    "new delhi": "Delhi",
    "connaught place": "Delhi",
    "saket": "Delhi",
    "dwarka": "Delhi",
    "karol bagh": "Delhi",
    "rohini": "Delhi",
    "hyderabad": "Hyderabad",
    "banjara hills": "Hyderabad",
    "jubilee hills": "Hyderabad",
    "gachibowli": "Hyderabad",
    "hitech city": "Hyderabad",
    "secunderabad": "Hyderabad",
    "pune": "Pune",
    "koregaon park": "Pune",
    "hinjewadi": "Pune",
    "kothrud": "Pune",
    "viman nagar": "Pune",
    "baner": "Pune",
    "chennai": "Chennai",
    "madras": "Chennai",
    "t nagar": "Chennai",
    "adyar": "Chennai",
    "anna nagar": "Chennai",
    "velachery": "Chennai",
    "mylapore": "Chennai",
}


def validate_delivery_destination(
    restaurant: Restaurant,
    user: User,
    delivery_address: str | None = None,
    delivery_city: str | None = None,
) -> tuple[str, str]:
    """
    Single authoritative destination validator shared by REST API, chatbot,
    voice, and MCP `preview_order` / `place_order` flows.

    Enforces:
    1. Valid supported delivery city.
    2. Delivery address is present, non-whitespace, and at least 5 characters
       with meaningful alphanumeric content (explicit `""` or `"   "` is
       rejected instead of silently falling back to the user profile).
    3. Restaurant serviceability: intercity delivery is rejected
       (`restaurant.city` must match `delivery_city`).
    4. Explicit conflict detection between `delivery_city` and city/locality
       names present inside `delivery_address`.
    """
    city = _clean_city_or_422(delivery_city) if delivery_city is not None else user.city
    if not city:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please select a valid delivery city before previewing your order.",
        )

    # Distinguish omitted (None -> profile fallback) from explicitly supplied empty/blank string!
    raw_address = user.delivery_address if delivery_address is None else delivery_address
    clean_address = (raw_address or "").strip()

    if not clean_address:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Delivery address is required. Please enter a complete street address, area, or landmark.",
        )

    # Reject placeholder / clearly incomplete addresses (e.g. "...", "a", "12").
    alnum_count = sum(1 for ch in clean_address if ch.isalnum())
    if len(clean_address) < 5 or alnum_count < 4:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Delivery address is too short or incomplete. Please provide at least a street/area name and city.",
        )

    # Serviceability: block unsupported intercity delivery.
    if restaurant.city.strip().lower() != city.strip().lower():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Intercity delivery is not supported. '{restaurant.name}' is located in "
                f"{restaurant.city}, but your delivery city is set to {city}. "
                f"Switch delivery city to {restaurant.city} or choose a restaurant in {city}."
            ),
        )

    # Detect unambiguous conflict between selected delivery city and address text.
    addr_lower = clean_address.lower()
    conflicting_hits: list[tuple[str, str]] = []
    for term, mapped_city in sorted(_CITY_MENTION_ALIASES.items(), key=lambda x: -len(x[0])):
        if mapped_city.lower() == city.strip().lower():
            continue
        if re.search(rf"\b{re.escape(term)}\b", addr_lower):
            conflicting_hits.append((term, mapped_city))
    if conflicting_hits:
        matched_term, matched_city = conflicting_hits[0]
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Delivery address conflicts with the selected city: your address mentions "
                f"'{matched_term.title()}' ({matched_city}), but your delivery city is set to {city}. "
                f"Please update the address or change delivery city to {matched_city}."
            ),
        )

    return clean_address, city


def _resolve_delivery_destination(
    user: User,
    delivery_address: str | None = None,
    delivery_city: str | None = None,
) -> tuple[str, str]:
    city = _clean_city_or_422(delivery_city) if delivery_city else user.city
    address = (
        delivery_address.strip()
        if delivery_address and delivery_address.strip()
        else (user.delivery_address or f"{city} (city-level estimate)")
    )
    return address, city


def _validate_cart_for_checkout(
    db: Session,
    user: User,
) -> tuple[Cart, Restaurant, CartResponse]:
    cart = get_or_create_cart(db, user)
    cart_resp = _build_cart_response(db, cart, user)
    if not cart_resp.items or not cart_resp.restaurant_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Your cart is empty. Add items before previewing or placing an order.",
        )

    restaurant = db.get(Restaurant, cart_resp.restaurant_id)
    if restaurant is None or not restaurant.is_open:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This restaurant is currently closed and is not accepting orders.",
        )

    # Revalidate every single cart item against the user's current profile.
    violations: list[str] = []
    for item in cart_resp.items:
        dish = db.get(Dish, item.dish_id)
        if dish is None:
            violations.append(f"Dish '{item.dish_id}' is no longer available.")
            continue
        check = validate_dish_for_user(
            dish=dish, user=user, restaurant=restaurant, check_open=True
        )
        if not check.allowed:
            violations.extend(check.reasons)

    if violations:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "message": "Cart failed food-safety revalidation.",
                "reasons": list(dict.fromkeys(violations)),
            },
        )

    return cart, restaurant, cart_resp


def preview_order(
    db: Session,
    user: User,
    delivery_address: str | None = None,
    delivery_city: str | None = None,
    max_total_budget: float | None = None,
) -> OrderPreviewResponse:
    """
    Revalidate the cart and delivery destination, then generate a user-bound,
    expiring confirmation token containing a SHA-256 hash of the cart and
    validated delivery destination. Enforces explicit `max_total_budget`
    (inclusive of dynamic delivery fee) when supplied.
    """
    cart, restaurant, cart_resp = _validate_cart_for_checkout(db, user)
    address, city = validate_delivery_destination(
        restaurant=restaurant,
        user=user,
        delivery_address=delivery_address,
        delivery_city=delivery_city,
    )

    clean_budget = round(float(max_total_budget), 2) if max_total_budget is not None else None
    if clean_budget is not None and cart_resp.total_amount > clean_budget:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Order total exceeds your ₹{clean_budget:.0f} budget: "
                f"items subtotal ₹{cart_resp.subtotal:.2f} + delivery ₹{cart_resp.delivery_fee:.2f} "
                f"= ₹{cart_resp.total_amount:.2f} payable."
            ),
        )

    item_snapshot = [
        {
            "dish_id": i.dish_id,
            "dish_name": i.dish_name,
            "quantity": i.quantity,
            "unit_price": i.unit_price,
            "line_total": i.line_total,
            "prep_minutes": i.prep_minutes,
        }
        for i in cart_resp.items
    ]
    cart_hash = compute_cart_hash(
        restaurant_id=restaurant.id,
        items=item_snapshot,
        delivery_address=address,
        delivery_city=city,
    )

    expires_at = utc_now() + timedelta(minutes=settings.confirmation_expire_minutes)
    high_value = requires_high_value_confirmation(cart_resp.total_amount)
    extra_msg = (
        f"Order total (INR {cart_resp.total_amount:.2f}) is INR "
        f"{int(settings.high_value_order_threshold_inr)} or more. "
        "Please provide explicit extra confirmation to place this order."
        if high_value
        else None
    )

    conf = Confirmation(
        user_id=user.id,
        cart_id=cart.id,
        restaurant_id=restaurant.id,
        cart_snapshot={
            "restaurant_id": restaurant.id,
            "restaurant_name": restaurant.name,
            "delivery_address": address,
            "delivery_city": city,
            "max_total_budget": clean_budget,
            "items": item_snapshot,
        },
        cart_hash=cart_hash,
        subtotal=cart_resp.subtotal,
        delivery_fee=cart_resp.delivery_fee,
        total_amount=cart_resp.total_amount,
        requires_extra_confirmation=high_value,
        extra_confirmed=False,
        status="PENDING",
        expires_at=expires_at,
    )
    db.add(conf)
    db.commit()
    db.refresh(conf)

    assert cart_resp.eta is not None
    return OrderPreviewResponse(
        confirmation_id=conf.id,
        status=conf.status,
        expires_at=ensure_utc(conf.expires_at),
        restaurant_id=restaurant.id,
        restaurant_name=restaurant.name,
        delivery_address=address,
        delivery_city=city,
        items=cart_resp.items,
        subtotal=cart_resp.subtotal,
        delivery_fee=cart_resp.delivery_fee,
        total_amount=cart_resp.total_amount,
        max_total_budget=clean_budget,
        requires_extra_confirmation=high_value,
        extra_confirmation_message=extra_msg,
        cart_hash=cart_hash,
        eta=cart_resp.eta,
        warnings=cart_resp.warnings,
    )


def _to_order_response(order: Order) -> OrderResponse:
    return OrderResponse(
        id=order.id,
        user_id=order.user_id,
        restaurant_id=order.restaurant_id,
        restaurant_name=order.restaurant_name_snapshot,
        confirmation_id=order.confirmation_id,
        status=order.status,
        subtotal=round(float(order.subtotal), 2),
        delivery_fee=round(float(order.delivery_fee), 2),
        total_amount=round(float(order.total_amount), 2),
        delivery_address=order.delivery_address,
        delivery_city=order.delivery_city,
        eta_minutes=order.eta_minutes,
        eta_is_estimate=order.eta_is_estimate,
        cancellation_reason=order.cancellation_reason,
        items=[OrderItemResponse.model_validate(item) for item in order.items],
        placed_at=ensure_utc(order.placed_at),
        accepted_at=ensure_utc(order.accepted_at) if order.accepted_at else None,
        preparing_at=ensure_utc(order.preparing_at) if order.preparing_at else None,
        out_for_delivery_at=(
            ensure_utc(order.out_for_delivery_at) if order.out_for_delivery_at else None
        ),
        delivered_at=ensure_utc(order.delivered_at) if order.delivered_at else None,
        cancelled_at=ensure_utc(order.cancelled_at) if order.cancelled_at else None,
        updated_at=ensure_utc(order.updated_at),
    )


def place_order(
    db: Session,
    user: User,
    confirmation_id: str,
    extra_confirmation: bool = False,
) -> OrderResponse:
    """
    Safely place an order from a valid, unused, unexpired confirmation ID.

    Enforces:
    1. Confirmation exists and belongs to `user.id`.
    2. Not already used, cancelled, or expired.
    3. Cart hash still matches the previewed snapshot.
    4. Restaurant is still open and all dishes pass food-safety guardrails.
    5. Extra explicit confirmation for orders exceeding INR 2,000.
    6. Atomic DB write preventing duplicate orders.
    """
    conf = db.get(Confirmation, confirmation_id.strip())
    if conf is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Invalid confirmation ID. Call preview_order first.",
        )

    if conf.user_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not authorized to use this confirmation ID.",
        )

    if conf.status == "USED":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This confirmation ID has already been used to place an order.",
        )

    if conf.status in {"EXPIRED", "CANCELLED"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"This confirmation ID is no longer valid (status: {conf.status}).",
        )

    now = utc_now()
    if now > ensure_utc(conf.expires_at):
        conf.status = "EXPIRED"
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Confirmation ID has expired. Please preview your order again.",
        )

    # Revalidate current cart + restaurant + food safety.
    cart, restaurant, cart_resp = _validate_cart_for_checkout(db, user)

    snap_address = str(conf.cart_snapshot.get("delivery_address") or "")
    snap_city = str(conf.cart_snapshot.get("delivery_city") or user.city)

    # Revalidate the destination strictly at final order placement (never trust stale snapshots).
    snap_address, snap_city = validate_delivery_destination(
        restaurant=restaurant,
        user=user,
        delivery_address=snap_address,
        delivery_city=snap_city,
    )

    current_items = [
        {
            "dish_id": i.dish_id,
            "quantity": i.quantity,
            "unit_price": i.unit_price,
        }
        for i in cart_resp.items
    ]
    current_hash = compute_cart_hash(
        restaurant_id=restaurant.id,
        items=current_items,
        delivery_address=snap_address,
        delivery_city=snap_city,
    )
    if current_hash != conf.cart_hash:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Your cart has changed since the preview. Please call preview_order again.",
        )

    snap_budget = conf.cart_snapshot.get("max_total_budget")
    if snap_budget is not None and cart_resp.total_amount > float(snap_budget):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Order total exceeds your confirmed ₹{float(snap_budget):.0f} budget: "
                f"subtotal ₹{cart_resp.subtotal:.2f} + delivery ₹{cart_resp.delivery_fee:.2f} "
                f"= ₹{cart_resp.total_amount:.2f} payable."
            ),
        )

    if conf.requires_extra_confirmation and not extra_confirmation:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Order total (INR {conf.total_amount:.2f}) is INR "
                f"{int(settings.high_value_order_threshold_inr)} or more. "
                "Explicit extra confirmation (extra_confirmation=true) is required."
            ),
        )

    order = Order(
        user_id=user.id,
        restaurant_id=restaurant.id,
        confirmation_id=conf.id,
        restaurant_name_snapshot=restaurant.name,
        status="PLACED",
        subtotal=cart_resp.subtotal,
        delivery_fee=cart_resp.delivery_fee,
        total_amount=cart_resp.total_amount,
        delivery_address=snap_address,
        delivery_city=snap_city,
        eta_minutes=cart_resp.eta.eta_minutes if cart_resp.eta else None,
        eta_is_estimate=cart_resp.eta.eta_is_estimate if cart_resp.eta else True,
        placed_at=now,
    )
    db.add(order)
    db.flush()

    for item in cart_resp.items:
        db.add(
            OrderItem(
                order_id=order.id,
                dish_id=item.dish_id,
                dish_name=item.dish_name,
                unit_price=item.unit_price,
                quantity=item.quantity,
                line_total=item.line_total,
            )
        )

    conf.status = "USED"
    conf.used_at = now
    conf.extra_confirmed = bool(extra_confirmation)

    # Clear user's cart atomically.
    for cart_item in db.scalars(select(CartItem).where(CartItem.cart_id == cart.id)).all():
        db.delete(cart_item)
    cart.restaurant_id = None

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Duplicate order placement blocked.",
        ) from exc

    reloaded = db.scalar(
        select(Order).options(selectinload(Order.items)).where(Order.id == order.id)
    )
    assert reloaded is not None
    return _to_order_response(reloaded)


# =====================================================================
# Order History, Tracking, Lifecycle Transitions & Cancellation
# =====================================================================


def _get_owned_order(db: Session, user: User, order_id: str) -> Order:
    order = db.scalar(
        select(Order)
        .options(selectinload(Order.items))
        .where(Order.id == order_id.strip().upper())
    )
    if order is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Order '{order_id}' not found.",
        )
    if order.user_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not authorized to access another user's order.",
        )
    return order


def list_orders(db: Session, user: User) -> OrderListResponse:
    orders = db.scalars(
        select(Order)
        .options(selectinload(Order.items))
        .where(Order.user_id == user.id)
        .order_by(Order.placed_at.desc())
    ).all()
    return OrderListResponse(
        total=len(orders),
        orders=[_to_order_response(o) for o in orders],
    )


def find_recent_orders(
    db: Session,
    user: User,
    *,
    restaurant_query: str | None = None,
    limit: int = 5,
) -> OrderListResponse:
    """
    Retrieve the authenticated user's most recent orders, optionally filtered
    by restaurant name (case-insensitive substring match). Strictly isolated
    to `user.id`.
    """
    safe_limit = max(1, min(int(limit), 20))
    stmt = (
        select(Order)
        .options(selectinload(Order.items))
        .where(Order.user_id == user.id)
    )
    if restaurant_query and restaurant_query.strip():
        pattern = f"%{restaurant_query.strip()}%"
        stmt = stmt.where(Order.restaurant_name_snapshot.ilike(pattern))
    stmt = stmt.order_by(Order.placed_at.desc()).limit(safe_limit)
    orders = db.scalars(stmt).all()
    return OrderListResponse(
        total=len(orders),
        orders=[_to_order_response(o) for o in orders],
    )


def track_order(db: Session, user: User, order_id: str) -> OrderResponse:
    order = _get_owned_order(db, user, order_id)
    return _to_order_response(order)


def transition_order_status(
    db: Session,
    user: User,
    order_id: str,
    target_status: str,
) -> OrderResponse:
    """Strictly validate forward order lifecycle transitions."""
    order = _get_owned_order(db, user, order_id)
    clean_target = target_status.strip().upper()

    if clean_target == "CANCELLED":
        return cancel_order(db, user, order_id)

    if clean_target not in ORDER_LIFECYCLE:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Invalid order status '{target_status}'. "
                f"Allowed values: {', '.join(ORDER_LIFECYCLE)}, CANCELLED."
            ),
        )

    expected_next = ALLOWED_NEXT_STATUS.get(order.status)
    if expected_next != clean_target:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Invalid transition from '{order.status}' to '{clean_target}'. "
                + (
                    f"Next valid status is '{expected_next}'."
                    if expected_next
                    else f"Order in status '{order.status}' cannot transition further."
                )
            ),
        )

    order.status = clean_target
    ts_field = STATUS_TIMESTAMP_FIELD.get(clean_target)
    if ts_field:
        setattr(order, ts_field, utc_now())

    db.commit()
    db.refresh(order)
    return _to_order_response(order)


def advance_order_status(db: Session, user: User, order_id: str) -> OrderResponse:
    """Advance an order by exactly one valid lifecycle step (status simulator)."""
    order = _get_owned_order(db, user, order_id)
    next_status = ALLOWED_NEXT_STATUS.get(order.status)
    if next_status is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Order in status '{order.status}' cannot advance further.",
        )
    return transition_order_status(db, user, order_id, next_status)


def cancel_order(
    db: Session,
    user: User,
    order_id: str,
    reason: str | None = None,
) -> OrderResponse:
    """Cancel an owned order only while it is PLACED, ACCEPTED, or PREPARING."""
    order = _get_owned_order(db, user, order_id)
    if order.status not in CANCELLABLE_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Order '{order.id}' cannot be cancelled once status is '{order.status}'."
            ),
        )

    order.status = "CANCELLED"
    order.cancelled_at = utc_now()
    if reason and reason.strip():
        order.cancellation_reason = reason.strip()

    db.commit()
    db.refresh(order)
    return _to_order_response(order)
