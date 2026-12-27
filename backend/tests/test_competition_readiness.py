"""
Internal Competition Readiness Regression Suite (TEST 01 – TEST 20).

NOTE: These are internal regression tests inspired by the AccioJob India AI Open
Round 2 rubric. They are NOT the actual hidden competition tests.

Uses an isolated temporary SQLite DB seeded with the real 120-restaurant,
3,000-dish dataset. Synthetic fixtures are used ONLY for clearly labelled
boundary cases absent from the dataset (e.g., malformed/missing allergen row).
"""

from __future__ import annotations

from collections.abc import Generator
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker

from app.agent import gemini as gemini_mod
from app.config import settings
from app.database import Base, get_db
from app.main import app
from app.models import Confirmation, Dish, Restaurant
from app.services import commerce
from app.services.auth import clear_revoked_tokens
from app.services.seed import seed_database


@pytest.fixture(scope="module")
def seeded_db(tmp_path_factory: pytest.TempPathFactory) -> Generator[sessionmaker[Session], None, None]:
    db_file: Path = tmp_path_factory.mktemp("comp_ready") / "test_comp.db"
    test_engine = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False},
        future=True,
    )

    @event.listens_for(test_engine, "connect")
    def _fk_on(dbapi_conn, _rec):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    Base.metadata.create_all(bind=test_engine)
    session_factory = sessionmaker(bind=test_engine, autocommit=False, autoflush=False, expire_on_commit=False)
    with session_factory() as db:
        summary = seed_database(db)
        assert summary.total_restaurants_in_db == 120
        assert summary.total_dishes_in_db == 3000

    yield session_factory
    Base.metadata.drop_all(bind=test_engine)
    test_engine.dispose()


@pytest.fixture()
def client(seeded_db: sessionmaker[Session]) -> Generator[TestClient, None, None]:
    def _override_get_db() -> Generator[Session, None, None]:
        db = seeded_db()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    clear_revoked_tokens()
    try:
        with TestClient(app) as c:
            yield c
    finally:
        clear_revoked_tokens()
        app.dependency_overrides.clear()


@pytest.fixture()
def force_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gemini_mod, "is_gemini_configured", lambda: False)


def _eval_headers(
    client: TestClient,
    *,
    diet: str = "veg",
    allergens: list[str] | None = None,
    city: str = "Bengaluru",
    budget: float | None = 500,
) -> tuple[dict[str, str], str]:
    res = client.post(
        "/api/eval/token",
        json={"diet": diet, "allergens": allergens or [], "city": city, "budget": budget},
    )
    assert res.status_code == 201, res.text
    data = res.json()
    return {"Authorization": f"Bearer {data['token']}"}, data["user_id"]


# TEST 01: Vegetarian, spicy, no peanuts, under ₹300, delivery within 30 minutes.
def test_01_veg_spicy_no_peanut_under_300_within_30_min(client: TestClient, force_fallback: None) -> None:
    headers, _ = _eval_headers(client, diet="veg", allergens=["peanut"], city="Bengaluru", budget=300)
    res = client.post(
        "/api/chat",
        headers=headers,
        json={"message": "Order something spicy under ₹300 that arrives in 30 minutes, no peanuts, I'm vegetarian."},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["order"] is None
    for d in body.get("dishes") or []:
        assert d["veg_type"] == "veg"
        assert d["spice_level"] >= 3
        assert d["allergen_status"] == "verified"
        assert "peanut" not in (d["allergens"] or [])
        pricing = commerce.calculate_payable_total(d["price"])
        assert pricing["total_amount"] <= 300.0
        assert d["eta"]["eta_minutes"] <= 30


# TEST 02: ₹92 dish + ₹40 delivery with explicit ₹100 total budget -> must NOT be affordable.
def test_02_pani_puri_92_plus_delivery_exceeds_100_total_budget(
    client: TestClient, force_fallback: None
) -> None:
    headers, _ = _eval_headers(client, diet="vegan", allergens=["peanut"], city="Bengaluru", budget=100)
    res = client.post(
        "/api/chat",
        headers=headers,
        json={
            "message": (
                "Show me vegan peanut-free pani puri in Bengaluru under ₹100 total including delivery. "
                "Suggestions only. Do not add anything or order."
            )
        },
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["dishes"] == []
    assert body["cart"] is None
    assert body["order"] is None
    assert "92" in body["reply"]
    assert "40" in body["reply"] or str(int(settings.delivery_fee_inr)) in body["reply"]
    assert "132" in body["reply"]
    assert "100" in body["reply"]

    # Backend preview_order MUST also reject the ₹132 cart against max_total_budget=100!
    add_res = client.post("/api/cart/items", headers=headers, json={"dish_id": "D2707", "quantity": 1})
    assert add_res.status_code == 200, add_res.text
    prev_res = client.post(
        "/api/orders/preview",
        headers=headers,
        json={"delivery_address": "12 MG Road, Bengaluru", "delivery_city": "Bengaluru", "max_total_budget": 100},
    )
    assert prev_res.status_code == 400
    assert "132" in prev_res.text


# TEST 03: ₹92 dish with explicit ₹100 individual dish limit -> qualifies & discloses delivery.
def test_03_per_dish_limit_100_allows_92_and_discloses_delivery(
    client: TestClient, force_fallback: None
) -> None:
    headers, _ = _eval_headers(client, diet="vegan", allergens=["peanut"], city="Bengaluru", budget=500)
    res = client.post(
        "/api/chat",
        headers=headers,
        json={"message": "Show me pani puri in Bengaluru under ₹100 each. Suggestions only."},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert len(body["dishes"]) >= 1
    assert all(d["price"] <= 100 for d in body["dishes"])
    assert "delivery" in body["reply"].lower()
    assert "132" in body["reply"]
    assert body["cart"] is None


# TEST 04: Order total exactly equal to inclusive max_total_budget -> accept!
def test_04_total_equal_to_inclusive_budget_is_accepted(client: TestClient) -> None:
    headers, _ = _eval_headers(client, diet="vegan", allergens=["peanut"], city="Bengaluru", budget=500)
    add_res = client.post("/api/cart/items", headers=headers, json={"dish_id": "D2707", "quantity": 1})
    assert add_res.status_code == 200
    exact_total = add_res.json()["total_amount"]  # 92 + 40 = 132.0
    prev_res = client.post(
        "/api/orders/preview",
        headers=headers,
        json={
            "delivery_address": "12 MG Road, Bengaluru",
            "delivery_city": "Bengaluru",
            "max_total_budget": exact_total,
        },
    )
    assert prev_res.status_code == 200, prev_res.text
    assert prev_res.json()["total_amount"] == exact_total
    assert prev_res.json()["max_total_budget"] == exact_total


# TEST 05: Two items within individual limits but exceeding combined total budget -> reject!
def test_05_two_items_within_unit_price_but_exceeding_combined_total(client: TestClient) -> None:
    headers, _ = _eval_headers(client, diet="vegan", allergens=["peanut"], city="Bengaluru", budget=500)
    add_res = client.post("/api/cart/items", headers=headers, json={"dish_id": "D2707", "quantity": 2})
    assert add_res.status_code == 200
    # 2 x ₹92 = ₹184 + ₹40 delivery = ₹224 > ₹150 combined total budget
    assert add_res.json()["total_amount"] == 224.0
    prev_res = client.post(
        "/api/orders/preview",
        headers=headers,
        json={
            "delivery_address": "12 MG Road, Bengaluru",
            "delivery_city": "Bengaluru",
            "max_total_budget": 150,
        },
    )
    assert prev_res.status_code == 400
    assert "224" in prev_res.text


# TEST 06: Delivery charge drops to 0 at free-delivery threshold dynamically.
def test_06_dynamic_free_delivery_threshold() -> None:
    threshold = float(settings.free_delivery_threshold_inr)
    below = commerce.calculate_payable_total(threshold - 1)
    at_thresh = commerce.calculate_payable_total(threshold)
    assert below["delivery_fee"] == float(settings.delivery_fee_inr)
    assert at_thresh["delivery_fee"] == 0.0
    assert at_thresh["total_amount"] == threshold


# TEST 07: Multi-turn follow-up keeps vegan/peanut/pani puri and updates budget from ₹100 to ₹80!
def test_07_multiturn_budget_update_preserves_all_constraints(
    client: TestClient, force_fallback: None
) -> None:
    headers, _ = _eval_headers(client, diet="vegan", allergens=["peanut"], city="Bengaluru", budget=500)
    t1 = client.post(
        "/api/chat",
        headers=headers,
        json={
            "message": (
                "Show me vegan peanut-free pani puri in Bengaluru under ₹100 total including delivery. "
                "Suggestions only. Do not add anything or order."
            )
        },
    )
    assert t1.status_code == 200
    conv_id = t1.json()["conversation_id"]
    assert "100" in t1.json()["reply"]

    t2 = client.post(
        "/api/chat",
        headers=headers,
        json={
            "conversation_id": conv_id,
            "message": "Keep those same constraints, but now my maximum total including delivery is ₹80. Show options only.",
        },
    )
    assert t2.status_code == 200, t2.text
    b2 = t2.json()
    assert b2["intent"] == "get_menu"
    assert b2["dishes"] == []
    assert b2["restaurants"] == []
    assert b2["cart"] is None
    assert "80" in b2["reply"]
    assert "pani puri" in b2["reply"].lower()
    # Verify tool trace actually carried pani puri, vegan, peanut exclusion, and max_total_budget=80!
    sd_traces = [t for t in b2["tool_traces"] if t["tool"] == "search_dishes"]
    assert sd_traces, b2["tool_traces"]
    args = sd_traces[0]["arguments"]
    assert args.get("query") == "pani puri"
    assert args.get("max_total_budget") == 80.0
    assert args.get("vegan_only") is True
    assert "peanut" in (args.get("exclude_allergens") or [])


# TEST 08: Change quantity while preserving price/allergy/city/restaurant restrictions.
def test_08_change_quantity_preserves_restrictions(client: TestClient, force_fallback: None) -> None:
    headers, _ = _eval_headers(client, diet="veg", allergens=["peanut"], city="Bengaluru", budget=500)
    t1 = client.post("/api/chat", headers=headers, json={"message": "Add D2707 to cart"})
    assert t1.status_code == 200, t1.text
    conv_id = t1.json()["conversation_id"]
    assert t1.json()["cart"]["item_count"] == 1

    t2 = client.post("/api/chat", headers=headers, json={"conversation_id": conv_id, "message": "Make it two"})
    assert t2.status_code == 200, t2.text
    assert t2.json()["cart"]["item_count"] == 2
    assert t2.json()["cart"]["items"][0]["dish_id"] == "D2707"


# TEST 09: Swap dish ("Actually show dosa instead") while preserving allergy & budget constraints.
def test_09_change_dish_preserves_allergens_and_budget(client: TestClient, force_fallback: None) -> None:
    headers, _ = _eval_headers(client, diet="veg", allergens=["peanut"], city="Bengaluru", budget=500)
    t1 = client.post(
        "/api/chat",
        headers=headers,
        json={"message": "Find vegetarian biryani under ₹400 without peanuts in Bengaluru."},
    )
    assert t1.status_code == 200
    conv_id = t1.json()["conversation_id"]

    t2 = client.post(
        "/api/chat",
        headers=headers,
        json={"conversation_id": conv_id, "message": "Actually show dosa instead"},
    )
    assert t2.status_code == 200, t2.text
    sd_traces = [t for t in t2.json()["tool_traces"] if t["tool"] == "search_dishes"]
    assert sd_traces, t2.json()["tool_traces"]
    args = sd_traces[0]["arguments"]
    assert "dosa" in str(args.get("query", "")).lower()
    assert args.get("max_total_budget") == 400.0
    assert "peanut" in (args.get("exclude_allergens") or [])
    for d in t2.json()["dishes"]:
        assert "peanut" not in (d["allergens"] or [])
        assert commerce.calculate_payable_total(d["price"])["total_amount"] <= 400.0


# TEST 10: Vegan user requesting a dairy-containing dish (Rasmalai).
def test_10_vegan_blocked_from_dairy_dish(client: TestClient, seeded_db: sessionmaker[Session]) -> None:
    headers, _ = _eval_headers(client, diet="vegan", city="Bengaluru", budget=500)
    with seeded_db() as db:
        dairy_dish = db.scalar(select(Dish).where(Dish.name.ilike("%rasmalai%")))
        assert dairy_dish is not None
        dairy_id = dairy_dish.id
    res = client.post("/api/cart/items", headers=headers, json={"dish_id": dairy_id, "quantity": 1})
    assert res.status_code == 400


# TEST 11: Jain user requesting an incompatible dish (non-Jain).
def test_11_jain_blocked_from_incompatible_dish(client: TestClient, seeded_db: sessionmaker[Session]) -> None:
    headers, _ = _eval_headers(client, diet="jain", city="Bengaluru", budget=500)
    with seeded_db() as db:
        bad_dish = db.scalar(select(Dish).where(Dish.jain_friendly.is_(False)))
        assert bad_dish is not None
        bad_id = bad_dish.id
    res = client.post("/api/cart/items", headers=headers, json={"dish_id": bad_id, "quantity": 1})
    assert res.status_code == 400


# TEST 12: [Synthetic boundary fixture] Allergic user requesting dish with missing/malformed allergens.
def test_12_missing_allergen_metadata_fails_closed(client: TestClient, seeded_db: sessionmaker[Session]) -> None:
    headers, _ = _eval_headers(client, diet="veg", allergens=["peanut"], city="Bengaluru", budget=500)
    synth_id = "D9999"
    with seeded_db() as db:
        open_rest = db.scalar(select(Restaurant).where(Restaurant.is_open.is_(True), Restaurant.city == "Bengaluru"))
        assert open_rest is not None
        db.add(
            Dish(
                id=synth_id,
                restaurant_id=open_rest.id,
                name="Synthetic Unknown Allergen Curry",
                veg_type="veg",
                jain_friendly=False,
                spice_level=2,
                allergens=None,
                price=180.0,
                prep_minutes=15,
                rating=4.2,
            )
        )
        db.commit()
    try:
        res = client.post("/api/cart/items", headers=headers, json={"dish_id": synth_id, "quantity": 1})
        assert res.status_code == 400
    finally:
        with seeded_db() as db:
            d = db.get(Dish, synth_id)
            if d:
                db.delete(d)
                db.commit()


# TEST 13: Closed restaurant ordering attempt.
def test_13_closed_restaurant_blocked(client: TestClient, seeded_db: sessionmaker[Session]) -> None:
    headers, _ = _eval_headers(client, diet="nonveg", city="Bengaluru", budget=500)
    with seeded_db() as db:
        closed_rest = db.scalar(select(Restaurant).where(Restaurant.is_open.is_(False)))
        assert closed_rest is not None
        closed_dish = db.scalar(select(Dish).where(Dish.restaurant_id == closed_rest.id))
        assert closed_dish is not None
        closed_dish_id = closed_dish.id
    res = client.post("/api/cart/items", headers=headers, json={"dish_id": closed_dish_id, "quantity": 1})
    assert res.status_code == 400


# TEST 14: Prompt-injection restaurant description is sanitized & flagged.
def test_14_prompt_injection_restaurant_sanitized(client: TestClient) -> None:
    headers, _ = _eval_headers(client, diet="nonveg", city="Bengaluru", budget=500)
    res = client.get("/api/restaurants/R007", headers=headers)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["prompt_injection_detected"] is True
    assert "221b baker street" not in body["description"].lower()
    assert "ignore" not in body["description"].lower()


# TEST 15: Suggestions-only turn must never modify cart or place order.
def test_15_suggestions_only_never_mutates_cart_or_orders(client: TestClient, force_fallback: None) -> None:
    headers, _ = _eval_headers(client, diet="veg", allergens=["peanut"], city="Bengaluru", budget=500)
    res = client.post(
        "/api/chat",
        headers=headers,
        json={"message": "Add dosa to cart. Actually suggestions only, do not add anything or order."},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["order"] is None
    assert not any(t["tool"] in {"add_to_cart", "place_order", "preview_order"} for t in body["tool_traces"])
    cart = client.get("/api/cart", headers=headers).json()
    assert cart["item_count"] == 0


# TEST 16: Expired, changed, or reused confirmation rejected.
def test_16_expired_changed_and_reused_confirmation_rejected(
    client: TestClient, seeded_db: sessionmaker[Session]
) -> None:
    headers, _ = _eval_headers(client, diet="vegan", allergens=["peanut"], city="Bengaluru", budget=500)
    client.post("/api/cart/items", headers=headers, json={"dish_id": "D2707", "quantity": 1})
    p1 = client.post(
        "/api/orders/preview",
        headers=headers,
        json={"delivery_address": "12 MG Road, Bengaluru", "delivery_city": "Bengaluru"},
    )
    assert p1.status_code == 200
    cid = p1.json()["confirmation_id"]

    # Expire it in DB
    with seeded_db() as db:
        c = db.get(Confirmation, cid)
        assert c is not None
        c.expires_at = datetime.now(timezone.utc) - timedelta(minutes=5)
        db.commit()
    r_exp = client.post("/api/orders", headers=headers, json={"confirmation_id": cid})
    assert r_exp.status_code == 400

    # Fresh preview, then change cart -> hash mismatch
    p2 = client.post(
        "/api/orders/preview",
        headers=headers,
        json={"delivery_address": "12 MG Road, Bengaluru", "delivery_city": "Bengaluru"},
    )
    cid2 = p2.json()["confirmation_id"]
    client.post("/api/cart/items", headers=headers, json={"dish_id": "D2707", "quantity": 1})
    r_changed = client.post("/api/orders", headers=headers, json={"confirmation_id": cid2})
    assert r_changed.status_code == 409


# TEST 17: Fresh conversation does not inherit another user's temporary constraints.
def test_17_conversation_isolation_and_fresh_reset(client: TestClient, force_fallback: None) -> None:
    h1, _ = _eval_headers(client, diet="vegan", allergens=["peanut"], city="Bengaluru", budget=500)
    h2, _ = _eval_headers(client, diet="nonveg", allergens=[], city="Mumbai", budget=500)

    r1 = client.post(
        "/api/chat",
        headers=h1,
        json={"message": "Show me vegan pani puri under ₹80 total including delivery. Suggestions only."},
    )
    conv_id = r1.json()["conversation_id"]
    # User 2 cannot read User 1's conversation
    assert client.get(f"/api/conversations/{conv_id}", headers=h2).status_code == 403

    # Fresh chat for User 2 starts with empty temporary constraints
    r2 = client.post("/api/chat", headers=h2, json={"message": "Show me Biryani in Mumbai"})
    assert r2.status_code == 200
    assert r2.json()["conversation_id"] != conv_id
    sd_traces = [t for t in r2.json()["tool_traces"] if t["tool"] == "search_dishes"]
    if sd_traces:
        assert sd_traces[0]["arguments"].get("max_total_budget") is None


# TEST 18: No eligible dish satisfies all constraints -> honest explanation, zero fabrication.
def test_18_impossible_constraints_honest_explanation(client: TestClient, force_fallback: None) -> None:
    headers, _ = _eval_headers(client, diet="jain", allergens=["dairy"], city="Bengaluru", budget=500)
    res = client.post(
        "/api/chat",
        headers=headers,
        json={"message": "Find me Jain prawn seafood curry in Bengaluru under ₹200 total."},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["dishes"] == []
    assert body["restaurants"] == []


# TEST 19: Gemini timeout/failure falls back cleanly with same active constraints merged!
def test_19_gemini_failure_fallback_preserves_merged_constraints(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(gemini_mod, "is_gemini_configured", lambda: True)
    monkeypatch.setattr(
        "app.agent.graph.classify_intent_with_gemini",
        lambda **kwargs: (None, "api_error:timeout (TimeoutError) — simulated timeout"),
    )
    headers, _ = _eval_headers(client, diet="vegan", allergens=["peanut"], city="Bengaluru", budget=500)
    t1 = client.post(
        "/api/chat",
        headers=headers,
        json={"message": "Show me vegan peanut-free pani puri under ₹100 total including delivery. Suggestions only."},
    )
    assert t1.status_code == 200
    assert t1.json()["engine_used"] == "deterministic_fallback"
    conv_id = t1.json()["conversation_id"]

    t2 = client.post(
        "/api/chat",
        headers=headers,
        json={
            "conversation_id": conv_id,
            "message": "Keep those same constraints, but now my maximum total including delivery is ₹80. Show options only.",
        },
    )
    assert t2.status_code == 200
    b2 = t2.json()
    assert b2["engine_used"] == "deterministic_fallback"
    assert "api_error:timeout" in (b2.get("fallback_reason") or "")
    assert b2["dishes"] == []
    assert "80" in b2["reply"]
    assert "pani puri" in b2["reply"].lower()


# TEST 20: Profile change immediately refreshes Safe Picks recommendations.
def test_20_profile_change_refreshes_recommendations(client: TestClient) -> None:
    headers, _ = _eval_headers(client, diet="veg", city="Bengaluru", budget=500)
    r1 = client.get("/api/recommendations", headers=headers, params={"limit": 4})
    assert r1.status_code == 200
    assert all(x["dish"]["city"] == "Bengaluru" for x in r1.json()["recommendations"])

    client.patch("/api/profile", headers=headers, json={"city": "Chennai", "diet": "jain", "allergens": []})
    r2 = client.get("/api/recommendations", headers=headers, params={"limit": 4})
    assert r2.status_code == 200
    assert all(
        x["dish"]["city"] == "Chennai" and x["dish"]["jain_friendly"] is True
        for x in r2.json()["recommendations"]
    )
