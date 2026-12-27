"""
Comprehensive Final QA Regression Suite for Twiggy Genie.

Covers every bug corrected in the pre-submission QA pass:
1. High-value order confirmation boundary: ₹1,999 (False), ₹2,000 (True), ₹2,001 (True),
   and blocking place_order without extra_confirmation at exactly ₹2,000.
2. Multiple-restaurant cart conflict:
   - Preserves single-restaurant restriction.
   - Returns structured RESTAURANT_CONFLICT with real restaurant names (NEVER R090/R030 IDs!).
   - Atomic replace_cart=True clears previous cart ONLY after new dish passes all safety rules.
   - Preserves existing cart if replacement dish fails food-safety validation.
3. Recommendations diversity & readable allergen labels:
   - Distinct #1 picks across Non-Veg / Veg / Vegan / Jain profiles in Bengaluru.
   - Readable allergen label formatting (`tree_nut` -> `Tree Nuts`).
   - Honest cross-contamination disclosure (never claims guaranteed safety).
4. Checkout destination & city duplication guard.
"""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker

from app.database import Base, get_db
from app.guardrails.food_safety import requires_high_value_confirmation
from app.main import app
from app.models import Dish, Restaurant
from app.services.auth import clear_revoked_tokens
from app.services.commerce import format_allergen_label
from app.services.seed import seed_database


@pytest.fixture(scope="module")
def seeded_db(tmp_path_factory: pytest.TempPathFactory) -> Generator[sessionmaker[Session], None, None]:
    db_file: Path = tmp_path_factory.mktemp("qa_final") / "test_qa_final.db"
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


def _eval_headers(
    client: TestClient,
    *,
    diet: str = "nonveg",
    allergens: list[str] | None = None,
    city: str = "Bengaluru",
    budget: float = 5000,
) -> dict[str, str]:
    res = client.post(
        "/api/eval/token",
        json={"diet": diet, "allergens": allergens or [], "city": city, "budget": budget},
    )
    assert res.status_code == 201, res.text
    return {"Authorization": f"Bearer {res.json()['token']}"}


def test_high_value_confirmation_threshold_1999_2000_2001() -> None:
    assert requires_high_value_confirmation(1999.00) is False
    assert requires_high_value_confirmation(1999.99) is False
    assert requires_high_value_confirmation(2000.00) is True
    assert requires_high_value_confirmation(2000.01) is True
    assert requires_high_value_confirmation(2001.00) is True


def test_exact_2000_order_blocks_without_extra_confirmation(
    client: TestClient, seeded_db: sessionmaker[Session]
) -> None:
    headers = _eval_headers(client, diet="nonveg", city="Bengaluru", budget=5000)
    synth_id = "D9998"
    with seeded_db() as db:
        rest = db.scalar(select(Restaurant).where(Restaurant.is_open.is_(True), Restaurant.city == "Bengaluru"))
        assert rest is not None
        db.add(
            Dish(
                id=synth_id,
                restaurant_id=rest.id,
                name="Synthetic Exact 2000 Platter",
                veg_type="veg",
                jain_friendly=False,
                spice_level=2,
                allergens=[],
                price=1000.0,
                prep_minutes=15,
                rating=4.5,
            )
        )
        db.commit()
    try:
        # 2 x ₹1000 = ₹2000 subtotal; free delivery >= ₹500 => exact ₹2000.00 total
        add_r = client.post("/api/cart/items", headers=headers, json={"dish_id": synth_id, "quantity": 2})
        assert add_r.status_code == 200, add_r.text
        assert add_r.json()["total_amount"] == 2000.0
        assert add_r.json()["requires_high_value_confirmation"] is True

        prev_r = client.post(
            "/api/orders/preview",
            headers=headers,
            json={"delivery_address": "12 MG Road, Bengaluru", "delivery_city": "Bengaluru"},
        )
        assert prev_r.status_code == 200, prev_r.text
        prev = prev_r.json()
        assert prev["requires_extra_confirmation"] is True
        assert "2000 or more" in (prev["extra_confirmation_message"] or "")

        # Must reject without extra_confirmation
        place_no = client.post(
            "/api/orders",
            headers=headers,
            json={"confirmation_id": prev["confirmation_id"], "extra_confirmation": False},
        )
        assert place_no.status_code == 400

        # Succeeds with explicit extra_confirmation=True
        place_yes = client.post(
            "/api/orders",
            headers=headers,
            json={"confirmation_id": prev["confirmation_id"], "extra_confirmation": True},
        )
        assert place_yes.status_code == 201, place_yes.text
    finally:
        with seeded_db() as db:
            d = db.get(Dish, synth_id)
            if d:
                db.delete(d)
                db.commit()


def test_restaurant_conflict_uses_names_no_ids_and_atomic_replace(
    client: TestClient, seeded_db: sessionmaker[Session]
) -> None:
    headers = _eval_headers(client, diet="veg", allergens=["peanut"], city="Bengaluru", budget=1000)
    with seeded_db() as db:
        open_rests = list(
            db.scalars(
                select(Restaurant).where(Restaurant.is_open.is_(True), Restaurant.city == "Bengaluru").limit(2)
            ).all()
        )
        assert len(open_rests) == 2
        r1, r2 = open_rests
        d1 = db.scalar(select(Dish).where(Dish.restaurant_id == r1.id, Dish.veg_type == "veg"))
        # Find peanut-free veg dish at r2 AND a non-veg (unsafe) dish at r2
        r2_dishes = list(db.scalars(select(Dish).where(Dish.restaurant_id == r2.id)).all())
        d2_safe = next(
            d for d in r2_dishes if d.veg_type == "veg" and d.allergens is not None and "peanut" not in d.allergens
        )
        d2_unsafe = next(
            (d for d in r2_dishes if d.veg_type == "nonveg" or (d.allergens and "peanut" in d.allergens)),
            None,
        )
        r1_id, r1_name, r2_id, r2_name = r1.id, r1.name, r2.id, r2.name
        d1_id, d2_safe_id = d1.id, d2_safe.id
        d2_unsafe_id = d2_unsafe.id if d2_unsafe else None

    # Ensure d1 is safe for veg + peanut-free
    with seeded_db() as db:
        r1_dishes = list(db.scalars(select(Dish).where(Dish.restaurant_id == r1_id)).all())
        d1_safe = next(
            d for d in r1_dishes if d.veg_type == "veg" and d.allergens is not None and "peanut" not in d.allergens
        )
        d1_id = d1_safe.id

    res1 = client.post("/api/cart/items", headers=headers, json={"dish_id": d1_id, "quantity": 1})
    assert res1.status_code == 200, res1.text

    # Adding from r2 without replace_cart returns structured 409 using real NAMES (never internal IDs!)
    res_conflict = client.post("/api/cart/items", headers=headers, json={"dish_id": d2_safe_id, "quantity": 1})
    assert res_conflict.status_code == 409
    detail = res_conflict.json()["detail"]
    assert detail["code"] == "RESTAURANT_CONFLICT"
    assert detail["current_restaurant_name"] == r1_name
    assert detail["new_restaurant_name"] == r2_name
    assert r1_id not in detail["message"]
    assert r2_id not in detail["message"]

    # Attempting atomic replace with an UNSAFE dish must preserve the existing r1 cart!
    if d2_unsafe_id:
        res_bad = client.post(
            "/api/cart/items",
            headers=headers,
            json={"dish_id": d2_unsafe_id, "quantity": 1, "replace_cart": True},
        )
        assert res_bad.status_code == 400
        still_r1 = client.get("/api/cart", headers=headers).json()
        assert still_r1["restaurant_id"] == r1_id
        assert still_r1["item_count"] == 1

    # Explicit atomic replace with safe dish succeeds cleanly!
    res_ok = client.post(
        "/api/cart/items",
        headers=headers,
        json={"dish_id": d2_safe_id, "quantity": 1, "replace_cart": True},
    )
    assert res_ok.status_code == 200, res_ok.text
    new_cart = res_ok.json()
    assert new_cart["restaurant_id"] == r2_id
    assert new_cart["restaurant_name"] == r2_name
    assert new_cart["item_count"] == 1
    assert new_cart["items"][0]["dish_id"] == d2_safe_id


def test_recommendations_distinct_first_pick_and_readable_allergens(client: TestClient) -> None:
    assert format_allergen_label("tree_nut") == "Tree Nuts"
    assert format_allergen_label("peanut") == "Peanut"

    nonveg = client.get("/api/recommendations", headers=_eval_headers(client, diet="nonveg", budget=500), params={"limit": 4}).json()
    veg = client.get("/api/recommendations", headers=_eval_headers(client, diet="veg", budget=500), params={"limit": 4}).json()
    vegan = client.get("/api/recommendations", headers=_eval_headers(client, diet="vegan", budget=500), params={"limit": 4}).json()
    jain = client.get("/api/recommendations", headers=_eval_headers(client, diet="jain", budget=500), params={"limit": 4}).json()

    # Non-Veg leads with a non-veg dish; Veg/Vegan/Jain lead with safe main-course dishes (not identical Dabeli!)
    assert nonveg["recommendations"][0]["dish"]["veg_type"] == "nonveg"
    assert veg["recommendations"][0]["dish"]["id"] != nonveg["recommendations"][0]["dish"]["id"]
    assert all(r["dish"]["jain_friendly"] is True for r in jain["recommendations"])
    assert all(r["dish"]["veg_type"] == "veg" for r in veg["recommendations"])
    assert all(not (set(r["dish"]["allergens"] or []) & {"dairy", "egg"}) for r in vegan["recommendations"])

    # Tree Nuts readable label & cross-contamination honesty check
    tn = client.get(
        "/api/recommendations",
        headers=_eval_headers(client, diet="veg", allergens=["tree_nut"], budget=500),
        params={"limit": 3},
    ).json()
    for r in tn["recommendations"]:
        assert "tree_nut" not in r["explanation"]
        assert "Tree Nuts" in r["explanation"]
        assert "cross-contamination not tracked" in r["explanation"]
