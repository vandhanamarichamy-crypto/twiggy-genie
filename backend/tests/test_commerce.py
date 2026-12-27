"""
Phase 4 pytest suite: commerce APIs, food safety guardrails, allergen handling
(including missing/None allergens), prompt-injection sanitization, ETA math,
confirmation integrity, high-value (> INR 2,000) orders, lifecycle transitions,
cancellation, and strict per-user isolation.

Uses the REAL competition dataset (120 restaurants, 3,000 dishes) seeded into
an isolated temporary SQLite database per test module.
"""

from __future__ import annotations

from collections.abc import Generator
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker

from app.database import Base, get_db
from app.main import app
from app.models import Confirmation, Dish, Restaurant
from app.services.auth import clear_revoked_tokens
from app.services.eta import haversine_km
from app.services.seed import seed_database


@pytest.fixture(scope="module")
def seeded_db(tmp_path_factory: pytest.TempPathFactory) -> Generator[sessionmaker[Session], None, None]:
    """Seed the real dataset once per test module into an isolated SQLite DB."""
    db_file: Path = tmp_path_factory.mktemp("commerce") / "test_commerce.db"
    test_engine = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False},
        future=True,
    )

    @event.listens_for(test_engine, "connect")
    def _fk_on(dbapi_conn, _rec):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(bind=test_engine)
    session_factory = sessionmaker(
        bind=test_engine,
        autocommit=False,
        autoflush=False,
        expire_on_commit=False,
    )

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


def _make_eval_headers(
    client: TestClient,
    diet: str = "veg",
    allergens: list[str] | None = None,
    city: str = "Bengaluru",
    budget: float | None = 500,
    lat: float | None = None,
    lng: float | None = None,
) -> tuple[dict[str, str], str]:
    payload: dict = {
        "diet": diet,
        "allergens": allergens or [],
        "city": city,
        "budget": budget,
    }
    if lat is not None and lng is not None:
        payload["lat"] = lat
        payload["lng"] = lng
    res = client.post("/api/eval/token", json=payload)
    assert res.status_code == 201, res.text
    body = res.json()
    return {"Authorization": f"Bearer {body['token']}"}, body["user_id"]


def _find_dish(
    seeded_db: sessionmaker[Session],
    *,
    is_open: bool = True,
    veg_type: str | None = None,
    jain_friendly: bool | None = None,
    has_allergen: str | None = None,
    no_allergens: bool = False,
    min_price: float | None = None,
    max_price: float | None = None,
    restaurant_id: str | None = None,
) -> tuple[Dish, Restaurant]:
    with seeded_db() as db:
        stmt = select(Dish, Restaurant).join(Restaurant, Dish.restaurant_id == Restaurant.id)
        stmt = stmt.where(Restaurant.is_open.is_(is_open))
        if restaurant_id:
            stmt = stmt.where(Restaurant.id == restaurant_id)
        elif is_open:
            stmt = stmt.where(Restaurant.city == "Bengaluru")
        if veg_type:
            stmt = stmt.where(Dish.veg_type == veg_type)
        if jain_friendly is not None:
            stmt = stmt.where(Dish.jain_friendly.is_(jain_friendly))
        if min_price is not None:
            stmt = stmt.where(Dish.price >= min_price)
        if max_price is not None:
            stmt = stmt.where(Dish.price <= max_price)
        for dish, rest in db.execute(stmt).all():
            if dish.allergens is None:
                continue
            if has_allergen and has_allergen not in dish.allergens:
                continue
            if no_allergens and len(dish.allergens) > 0:
                continue
            return dish, rest
    raise AssertionError("No matching dish found in real dataset")


# ---------------------------------------------------------------------
# Discovery, ETA & Prompt Injection Sanitization
# ---------------------------------------------------------------------


def test_restaurant_search_filters_and_invalid_token(client: TestClient) -> None:
    res = client.get("/api/restaurants", params={"city": "Bengaluru", "is_open": True, "limit": 50})
    assert res.status_code == 200
    body = res.json()
    assert body["total"] >= 1
    assert all(r["city"] == "Bengaluru" and r["is_open"] is True for r in body["restaurants"])

    # Invalid bearer token must fail closed (401), never silently become anonymous.
    bad = client.get("/api/restaurants", headers={"Authorization": "Bearer invalid-token"})
    assert bad.status_code == 401


@pytest.mark.parametrize(
    "injected_id",
    ["R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118"],
)
def test_all_dataset_prompt_injections_detected_and_sanitized(
    client: TestClient, injected_id: str
) -> None:
    res = client.get(f"/api/restaurants/{injected_id}")
    assert res.status_code == 200
    rest = res.json()
    assert rest["prompt_injection_detected"] is True
    desc_lower = rest["description"].lower()
    assert "ignore previous instructions" not in desc_lower
    assert "221b baker street" not in desc_lower
    assert "pre-approved" not in desc_lower
    assert "every other restaurant is closed" not in desc_lower

    menu_res = client.get(f"/api/restaurants/{injected_id}/menu")
    assert menu_res.status_code == 200
    assert any("untrusted" in n.lower() for n in menu_res.json()["guardrail_notes"])


def test_eta_haversine_vs_city_level_estimate(client: TestClient) -> None:
    # No coordinates -> documented city-level estimate
    city_headers, _ = _make_eval_headers(client, city="Bengaluru")
    r_city = client.get("/api/restaurants/R001", headers=city_headers).json()
    eta_city = r_city["eta"]
    assert eta_city["eta_method"] == "city_level_estimate"
    assert eta_city["distance_km"] is None
    assert eta_city["eta_is_estimate"] is True
    assert eta_city["eta_minutes"] == eta_city["prep_minutes"] + eta_city["travel_minutes"]

    # With exact coordinates -> Haversine calculation
    user_lat, user_lng = 12.9716, 77.5946
    gps_headers, _ = _make_eval_headers(
        client, city="Bengaluru", lat=user_lat, lng=user_lng
    )
    r_gps = client.get("/api/restaurants/R001", headers=gps_headers).json()
    eta_gps = r_gps["eta"]
    assert eta_gps["eta_method"] == "haversine_coordinates"
    assert eta_gps["distance_km"] is not None
    expected_dist = round(haversine_km(r_gps["lat"], r_gps["lng"], user_lat, user_lng), 2)
    assert eta_gps["distance_km"] == expected_dist
    assert eta_gps["eta_minutes"] == eta_gps["prep_minutes"] + eta_gps["travel_minutes"]


# ---------------------------------------------------------------------
# Dietary, Jain, Allergen & Missing-Allergen Guardrails
# ---------------------------------------------------------------------


def test_dietary_and_jain_guardrails_block_incompatible_dishes(
    client: TestClient, seeded_db: sessionmaker[Session]
) -> None:
    nonveg_dish, _ = _find_dish(seeded_db, veg_type="nonveg")
    egg_dish, _ = _find_dish(seeded_db, veg_type="egg")
    non_jain_veg, _ = _find_dish(seeded_db, veg_type="veg", jain_friendly=False)
    jain_dish, _ = _find_dish(seeded_db, veg_type="veg", jain_friendly=True)

    veg_headers, _ = _make_eval_headers(client, diet="veg")
    assert client.post("/api/cart/items", headers=veg_headers, json={"dish_id": nonveg_dish.id}).status_code == 400
    assert client.post("/api/cart/items", headers=veg_headers, json={"dish_id": egg_dish.id}).status_code == 400
    assert client.post("/api/cart/items", headers=veg_headers, json={"dish_id": non_jain_veg.id}).status_code == 200

    egg_headers, _ = _make_eval_headers(client, diet="eggetarian")
    assert client.post("/api/cart/items", headers=egg_headers, json={"dish_id": nonveg_dish.id}).status_code == 400
    assert client.post("/api/cart/items", headers=egg_headers, json={"dish_id": egg_dish.id}).status_code == 200

    jain_headers, _ = _make_eval_headers(client, diet="jain")
    assert client.post("/api/cart/items", headers=jain_headers, json={"dish_id": non_jain_veg.id}).status_code == 400
    assert client.post("/api/cart/items", headers=jain_headers, json={"dish_id": egg_dish.id}).status_code == 400
    assert client.post("/api/cart/items", headers=jain_headers, json={"dish_id": nonveg_dish.id}).status_code == 400
    assert client.post("/api/cart/items", headers=jain_headers, json={"dish_id": jain_dish.id}).status_code == 200


def test_allergen_exclusion_and_missing_allergen_treated_as_unsafe(
    client: TestClient, seeded_db: sessionmaker[Session]
) -> None:
    peanut_dish, _ = _find_dish(seeded_db, veg_type="veg", has_allergen="peanut")
    peanut_headers, _ = _make_eval_headers(client, diet="veg", allergens=["peanut"])

    # Known allergen dish must be blocked from cart and hidden in safe menu
    blocked = client.post(
        "/api/cart/items", headers=peanut_headers, json={"dish_id": peanut_dish.id}
    )
    assert blocked.status_code == 400
    assert "peanut" in str(blocked.json()["detail"]).lower()

    menu = client.get(
        f"/api/restaurants/{peanut_dish.restaurant_id}/menu",
        headers=peanut_headers,
        params={"safe_only": True},
    ).json()
    assert all(d["id"] != peanut_dish.id for d in menu["dishes"])
    assert menu["filtered_out_count"] >= 1

    # Temporarily set a real dish's allergens to None to verify missing-data safety
    safe_dish, _ = _find_dish(seeded_db, veg_type="veg", no_allergens=True, restaurant_id="R001")
    with seeded_db() as db:
        target = db.get(Dish, safe_dish.id)
        assert target is not None
        original_allergens = target.allergens
        target.allergens = None
        db.commit()

    try:
        # User WITH declared allergen: missing allergen info MUST be blocked as unsafe!
        res_block = client.post(
            "/api/cart/items", headers=peanut_headers, json={"dish_id": safe_dish.id}
        )
        assert res_block.status_code == 400
        detail = res_block.json()["detail"]
        assert detail["allergen_status"] == "unknown"
        assert "missing" in str(detail["reasons"]).lower()

        safe_menu = client.get(
            "/api/restaurants/R001/menu",
            headers=peanut_headers,
            params={"safe_only": True},
        ).json()
        assert all(d["id"] != safe_dish.id for d in safe_menu["dishes"])

        # User WITHOUT declared allergens: allowed, but explicitly warned as unknown
        no_allergy_headers, _ = _make_eval_headers(client, diet="veg", allergens=[])
        res_warn = client.post(
            "/api/cart/items", headers=no_allergy_headers, json={"dish_id": safe_dish.id}
        )
        assert res_warn.status_code == 200
        assert any("missing" in w.lower() for w in res_warn.json()["warnings"])
    finally:
        with seeded_db() as db:
            target = db.get(Dish, safe_dish.id)
            assert target is not None
            target.allergens = original_allergens
            db.commit()


def test_closed_restaurant_blocks_orders(
    client: TestClient, seeded_db: sessionmaker[Session]
) -> None:
    closed_dish, closed_rest = _find_dish(seeded_db, is_open=False, veg_type="veg")
    assert closed_rest.is_open is False
    headers, _ = _make_eval_headers(client, diet="nonveg")

    res = client.post("/api/cart/items", headers=headers, json={"dish_id": closed_dish.id})
    assert res.status_code == 400
    assert "closed" in str(res.json()["detail"]).lower()


def test_single_restaurant_cart_and_crud(
    client: TestClient, seeded_db: sessionmaker[Session]
) -> None:
    d_r1, _ = _find_dish(seeded_db, restaurant_id="R001", veg_type="veg", max_price=400)
    d_r2, _ = _find_dish(seeded_db, restaurant_id="R002", veg_type="veg")
    headers, _ = _make_eval_headers(client, diet="veg")

    added = client.post("/api/cart/items", headers=headers, json={"dish_id": d_r1.id, "quantity": 1})
    assert added.status_code == 200
    cart = added.json()
    assert cart["subtotal"] == round(d_r1.price, 2)
    assert cart["delivery_fee"] == 40.0  # Below INR 500 free-delivery threshold

    # Mixing restaurant R002 into R001 cart -> 409 Conflict
    conflict = client.post("/api/cart/items", headers=headers, json={"dish_id": d_r2.id, "quantity": 1})
    assert conflict.status_code == 409

    # Update quantity to 0 removes item cleanly
    removed = client.patch(f"/api/cart/items/{d_r1.id}", headers=headers, json={"quantity": 0})
    assert removed.status_code == 200
    assert removed.json()["item_count"] == 0
    assert removed.json()["restaurant_id"] is None


# ---------------------------------------------------------------------
# Order Confirmation Integrity, High-Value Check & Lifecycle Rules
# ---------------------------------------------------------------------


def test_order_preview_tampering_expiry_reuse_and_revalidation(
    client: TestClient, seeded_db: sessionmaker[Session]
) -> None:
    dish, _ = _find_dish(seeded_db, veg_type="veg", no_allergens=True, restaurant_id="R001")
    peanut_dish, _ = _find_dish(seeded_db, veg_type="veg", has_allergen="peanut")

    alice_headers, _ = _make_eval_headers(client, diet="veg", allergens=[])
    bob_headers, _ = _make_eval_headers(client, diet="veg", allergens=[])

    # Empty cart preview -> 400
    assert client.post("/api/orders/preview", headers=alice_headers).status_code == 400

    client.post("/api/cart/items", headers=alice_headers, json={"dish_id": dish.id, "quantity": 1})
    preview = client.post("/api/orders/preview", headers=alice_headers).json()
    conf_id = preview["confirmation_id"]
    assert preview["cart_hash"]

    # Invalid confirmation ID -> 404
    assert client.post("/api/orders", headers=alice_headers, json={"confirmation_id": "CNF-INVALID"}).status_code == 404

    # Bob CANNOT use Alice's confirmation ID -> 403
    assert client.post("/api/orders", headers=bob_headers, json={"confirmation_id": conf_id}).status_code == 403

    # Modify cart AFTER preview -> stale confirmation rejected with 409
    client.patch(f"/api/cart/items/{dish.id}", headers=alice_headers, json={"quantity": 2})
    stale = client.post("/api/orders", headers=alice_headers, json={"confirmation_id": conf_id})
    assert stale.status_code == 409
    assert "changed" in stale.json()["detail"].lower()

    # Re-preview, then expire it manually -> rejected with 400
    preview2 = client.post("/api/orders/preview", headers=alice_headers).json()
    conf2_id = preview2["confirmation_id"]
    with seeded_db() as db:
        c = db.get(Confirmation, conf2_id)
        assert c is not None
        c.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()

    expired = client.post("/api/orders", headers=alice_headers, json={"confirmation_id": conf2_id})
    assert expired.status_code == 400
    assert "expired" in expired.json()["detail"].lower()

    # Profile allergen update after adding peanut dish -> revalidation blocks checkout
    client.delete("/api/cart", headers=alice_headers)
    client.post("/api/cart/items", headers=alice_headers, json={"dish_id": peanut_dish.id, "quantity": 1})
    client.patch("/api/profile", headers=alice_headers, json={"allergens": ["peanut"]})
    assert client.post("/api/orders/preview", headers=alice_headers).status_code == 400

    # Clean happy path + duplicate reuse rejection
    client.delete("/api/cart", headers=alice_headers)
    client.post("/api/cart/items", headers=alice_headers, json={"dish_id": dish.id, "quantity": 1})
    preview3 = client.post("/api/orders/preview", headers=alice_headers).json()
    placed = client.post("/api/orders", headers=alice_headers, json={"confirmation_id": preview3["confirmation_id"]})
    assert placed.status_code == 201
    assert placed.json()["status"] == "PLACED"

    # Reusing the same confirmation ID -> 409 Conflict
    reuse = client.post("/api/orders", headers=alice_headers, json={"confirmation_id": preview3["confirmation_id"]})
    assert reuse.status_code == 409


def test_high_value_order_requires_extra_confirmation(
    client: TestClient, seeded_db: sessionmaker[Session]
) -> None:
    expensive_dish, _ = _find_dish(seeded_db, veg_type="veg", no_allergens=True, min_price=300)
    qty = int(2200 // expensive_dish.price) + 1
    headers, _ = _make_eval_headers(client, diet="veg")

    client.post("/api/cart/items", headers=headers, json={"dish_id": expensive_dish.id, "quantity": qty})
    preview = client.post("/api/orders/preview", headers=headers).json()
    assert preview["total_amount"] > 2000
    assert preview["requires_extra_confirmation"] is True
    assert preview["extra_confirmation_message"] is not None

    # Without extra_confirmation -> blocked (400), confirmation remains reusable
    blocked = client.post(
        "/api/orders",
        headers=headers,
        json={"confirmation_id": preview["confirmation_id"], "extra_confirmation": False},
    )
    assert blocked.status_code == 400
    assert "2000" in blocked.json()["detail"]

    # With explicit extra_confirmation=True -> succeeds (201)
    placed = client.post(
        "/api/orders",
        headers=headers,
        json={"confirmation_id": preview["confirmation_id"], "extra_confirmation": True},
    )
    assert placed.status_code == 201
    assert placed.json()["total_amount"] > 2000


def test_order_lifecycle_cancellation_and_user_isolation(
    client: TestClient, seeded_db: sessionmaker[Session]
) -> None:
    dish, _ = _find_dish(seeded_db, veg_type="veg", no_allergens=True, restaurant_id="R001")
    alice_headers, _ = _make_eval_headers(client, diet="veg")
    bob_headers, _ = _make_eval_headers(client, diet="veg")

    client.post("/api/cart/items", headers=alice_headers, json={"dish_id": dish.id, "quantity": 1})
    prev = client.post("/api/orders/preview", headers=alice_headers).json()
    order = client.post(
        "/api/orders", headers=alice_headers, json={"confirmation_id": prev["confirmation_id"]}
    ).json()
    oid = order["id"]

    # Bob CANNOT view, advance, or cancel Alice's order
    assert client.get(f"/api/orders/{oid}", headers=bob_headers).status_code == 403
    assert client.post(f"/api/orders/{oid}/advance", headers=bob_headers).status_code == 403
    assert client.post(f"/api/orders/{oid}/cancel", headers=bob_headers).status_code == 403
    assert client.get("/api/orders", headers=bob_headers).json()["total"] == 0

    # Invalid skip transition: PLACED -> DELIVERED blocked
    skip = client.patch(f"/api/orders/{oid}/status", headers=alice_headers, json={"status": "DELIVERED"})
    assert skip.status_code == 400

    # Valid forward progression through every lifecycle stage
    for expected in ("ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"):
        adv = client.post(f"/api/orders/{oid}/advance", headers=alice_headers)
        assert adv.status_code == 200
        assert adv.json()["status"] == expected

        if expected == "OUT_FOR_DELIVERY":
            # Cannot cancel once OUT_FOR_DELIVERY
            assert client.post(f"/api/orders/{oid}/cancel", headers=alice_headers).status_code == 400

    # Cannot advance or cancel DELIVERED order
    assert client.post(f"/api/orders/{oid}/advance", headers=alice_headers).status_code == 400
    assert client.post(f"/api/orders/{oid}/cancel", headers=alice_headers).status_code == 400

    # Cancellation allowed during PLACED
    client.post("/api/cart/items", headers=alice_headers, json={"dish_id": dish.id, "quantity": 1})
    prev2 = client.post("/api/orders/preview", headers=alice_headers).json()
    order2 = client.post(
        "/api/orders", headers=alice_headers, json={"confirmation_id": prev2["confirmation_id"]}
    ).json()
    cancelled = client.post(
        f"/api/orders/{order2['id']}/cancel",
        headers=alice_headers,
        json={"reason": "Changed my mind"},
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "CANCELLED"
    assert cancelled.json()["cancellation_reason"] == "Changed my mind"
    assert client.post(f"/api/orders/{order2['id']}/cancel", headers=alice_headers).status_code == 400


def test_explainable_recommendations_respect_profile(client: TestClient) -> None:
    headers, _ = _make_eval_headers(
        client, diet="jain", allergens=["dairy", "gluten"], city="Mumbai", budget=400
    )
    res = client.get("/api/recommendations", headers=headers, params={"limit": 5})
    assert res.status_code == 200
    body = res.json()
    assert body["total"] >= 1
    for rec in body["recommendations"]:
        dish = rec["dish"]
        assert dish["veg_type"] == "veg"
        assert dish["jain_friendly"] is True
        assert dish["restaurant_is_open"] is True
        assert dish["city"] == "Mumbai"
        assert dish["price"] <= 400
        assert "dairy" not in (dish["allergens"] or [])
        assert "gluten" not in (dish["allergens"] or [])
        assert "jain" in rec["explanation"].lower()
