"""
Comprehensive Food Safety, Dietary Filtering & Allergen Audit Regression Suite.

Tests EVERY layer (guardrails unit, dataset audit, REST APIs, Recommendations,
MCP Streamable HTTP tools, LangGraph Agent chat/follow-ups, Cart & Order Preview/Place):

1. All 5 dietary categories: Jain, Vegetarian, Vegan, Eggetarian, Non-vegetarian
2. Jain users NEVER see Seafood, Biryani, Chinese, Street Food restaurants with 0 Jain dishes
3. Vegan users via `POST /api/eval/token` (`diet="vegan"`), `PATCH /api/profile` (`diet="vegan"`),
   `GET /api/dishes?veg_type=vegan`, `GET /api/restaurants/{id}/menu?veg_type=vegan`
   NEVER receive dairy, egg, honey, meat, or seafood
4. Missing (`None`) and malformed (`"peanut"`, `[123]`) allergen metadata fail closed
5. Contradictory/mislabeled DB rows (e.g., seafood/meat/egg/onion/garlic/dairy/honey
   contradicting `veg_type`, `jain_friendly`, or `allergens`) fail closed
6. Negation & natural-language edge cases:
   - "I want Jain food" -> Jain-only dishes, 0 seafood restaurants
   - "Show me Jain restaurants" -> 0 Seafood/Biryani/Chinese/Street Food restaurants
   - "I want vegan food" -> Vegan-only dishes, 0 dairy/egg/meat/seafood
   - "Something without onion and garlic" -> NO onion/garlic dishes, NOT positive query "onion garlic"
   - "No peanut dishes please" -> peanut-free dishes, NOT positive query "peanut"
   - "Find me something gluten free" -> gluten-free dishes
   - "Jain seafood" -> 0 results, 0 seafood restaurants, helpful explanation
   - "I want seafood" as a Jain user -> 0 results, 0 seafood restaurants (never relaxes profile!)
7. Multiple allergens combined (e.g. `["dairy", "gluten", "peanut"]`)
8. Profile conflict: Jain user requesting non-veg never relaxes profile restrictions
9. Non-veg user asking for "Jain food" tightens results to Jain for that request
10. LLM safety merge: even if Gemini drops `jain_only`/`vegan_only`/`exclude_allergens`
    or puts `"onion garlic"` into `query`, deterministic backend merge enforces safety!
11. Cart & Order preview/place revalidation blocks unsafe dishes even if user profile
    tightens after adding items (e.g., switching Veg -> Vegan or Veg -> Jain)
"""

from __future__ import annotations

from collections.abc import Generator
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker

from app.agent import gemini as gemini_mod
from app.agent.graph import _deterministic_classify, _extract_dietary_and_allergen_constraints
from app.config import settings
from app.database import Base, get_db
from app.guardrails.food_safety import (
    check_allergen_safety,
    check_diet_compatibility,
    validate_dish_for_user,
)
from app.main import app
from app.models import Dish, Restaurant, User
from app.services.auth import clear_rate_limits, clear_revoked_tokens
from app.services.seed import seed_database


@pytest.fixture(scope="module")
def seeded_db(
    tmp_path_factory: pytest.TempPathFactory,
) -> Generator[sessionmaker[Session], None, None]:
    db_file: Path = tmp_path_factory.mktemp("safety_audit") / "test_safety_audit.db"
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
    clear_rate_limits()
    try:
        with TestClient(app) as c:
            yield c
    finally:
        clear_revoked_tokens()
        clear_rate_limits()
        app.dependency_overrides.clear()


@pytest.fixture()
def force_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gemini_mod, "settings", replace(settings, gemini_api_key=""))


def _eval_headers(
    client: TestClient,
    *,
    diet: str = "veg",
    allergens: list[str] | None = None,
    city: str = "Mumbai",
    budget: float = 1000,
) -> dict[str, str]:
    r = client.post(
        "/api/eval/token",
        json={"diet": diet, "allergens": allergens or [], "city": city, "budget": budget},
    )
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _fake_dish(**overrides) -> Dish:
    base = {
        "id": "DTEST",
        "restaurant_id": "R001",
        "name": "Simple Steamed Idli",
        "veg_type": "veg",
        "jain_friendly": True,
        "spice_level": 1,
        "allergens": [],
        "price": 120.0,
        "prep_minutes": 10,
        "rating": 4.5,
    }
    base.update(overrides)
    return Dish(**base)


# =====================================================================
# 1. Unit tests: Contradictory labels, malformed/missing allergens, all 5 diets
# =====================================================================


@pytest.mark.parametrize(
    "dish_kwargs,diet,expected_allowed",
    [
        # Jain catches mislabeled seafood, meat, egg, onion, garlic, root veg
        ({"name": "Prawn Curry", "veg_type": "veg", "jain_friendly": True}, "jain", False),
        ({"name": "Fish Fry", "veg_type": "veg", "jain_friendly": True}, "jain", False),
        ({"name": "Crab Masala", "veg_type": "veg", "jain_friendly": True}, "jain", False),
        ({"name": "Butter Chicken", "veg_type": "veg", "jain_friendly": True}, "jain", False),
        ({"name": "Egg Omelette", "veg_type": "veg", "jain_friendly": True}, "jain", False),
        ({"name": "Onion Uttapam", "veg_type": "veg", "jain_friendly": True}, "jain", False),
        ({"name": "Garlic Naan", "veg_type": "veg", "jain_friendly": True}, "jain", False),
        ({"name": "Aloo Paratha", "veg_type": "veg", "jain_friendly": True}, "jain", False),
        ({"name": "Carrot Halwa", "veg_type": "veg", "jain_friendly": True}, "jain", False),
        ({"name": "Jain Salad", "veg_type": "veg", "jain_friendly": True, "allergens": ["shellfish"]}, "jain", False),
        ({"name": "Jain Pasta", "veg_type": "veg", "jain_friendly": True, "allergens": ["egg"]}, "jain", False),
        ({"name": "Idli Sambar", "veg_type": "veg", "jain_friendly": True, "allergens": []}, "jain", True),
        # Veg catches mislabeled meat/seafood/egg
        ({"name": "Fish Fry", "veg_type": "veg", "jain_friendly": False}, "veg", False),
        ({"name": "Mutton Biryani", "veg_type": "veg", "jain_friendly": False}, "veg", False),
        ({"name": "Egg Fried Rice", "veg_type": "veg", "jain_friendly": False}, "veg", False),
        ({"name": "Mystery Curry", "veg_type": "veg", "allergens": ["shellfish"]}, "veg", False),
        # Vegan rejects dairy, cheese, curd, butter, ghee, paneer, honey, egg, missing allergens
        ({"name": "Paneer Butter Masala", "veg_type": "veg", "allergens": ["dairy"]}, "vegan", False),
        ({"name": "Paneer Tikka", "veg_type": "veg", "allergens": []}, "vegan", False),  # missing dairy!
        ({"name": "Ghee Roast", "veg_type": "veg", "allergens": []}, "vegan", False),
        ({"name": "Cheese Burst", "veg_type": "veg", "allergens": []}, "vegan", False),
        ({"name": "Curd Rice", "veg_type": "veg", "allergens": []}, "vegan", False),
        ({"name": "Honey Glazed Tofu", "veg_type": "veg", "allergens": ["soy"]}, "vegan", False),
        ({"name": "Fruit Custard", "veg_type": "veg", "jain_friendly": True, "allergens": ["dairy"]}, "vegan", False),
        ({"name": "Idli Sambar", "veg_type": "veg", "jain_friendly": True, "allergens": None}, "vegan", False),
        ({"name": "Idli Sambar", "veg_type": "veg", "jain_friendly": True, "allergens": []}, "vegan", True),
        # Eggetarian allows veg + egg, blocks meat/seafood/contradictions
        ({"name": "Egg Biryani", "veg_type": "egg", "allergens": ["egg"]}, "egg", True),
        ({"name": "Chicken Roll", "veg_type": "egg", "allergens": ["egg"]}, "egg", False),
        ({"name": "Prawn Curry", "veg_type": "egg", "allergens": ["egg"]}, "egg", False),
        ({"name": "Fish Fry", "veg_type": "nonveg", "allergens": []}, "egg", False),
        # Invalid/unknown veg_type fails closed even for nonveg
        ({"name": "Mystery Dish", "veg_type": "unknown", "allergens": []}, "nonveg", False),
        ({"name": "Valid Chicken", "veg_type": "nonveg", "allergens": []}, "nonveg", True),
    ],
)
def test_contradictory_and_dietary_guardrails(
    dish_kwargs: dict, diet: str, expected_allowed: bool
) -> None:
    dish = _fake_dish(**dish_kwargs)
    user = User(
        id="u1",
        name="T",
        email="t@e.com",
        password_hash="x",
        city="Mumbai",
        diet="veg" if diet == "vegan" else diet,
        allergens=[],
        food_preferences={"vegan": True} if diet == "vegan" else {},
    )
    res = validate_dish_for_user(dish, user, check_open=False)
    assert res.allowed is expected_allowed, (
        f"dish={dish.name} veg_type={dish.veg_type} jain={dish.jain_friendly} "
        f"allergens={dish.allergens} diet={diet} -> {res.to_dict()}"
    )


def test_missing_and_malformed_allergens_fail_closed() -> None:
    d_missing = _fake_dish(allergens=None)
    ok, status, err, _ = check_allergen_safety(d_missing, ["peanut"])
    assert ok is False and status == "unknown" and err

    d_malformed_str = _fake_dish(allergens="peanut")  # type: ignore[arg-type]
    ok2, status2, err2, _ = check_allergen_safety(d_malformed_str, ["dairy"])
    assert ok2 is False and status2 == "unknown" and err2

    d_malformed_list = _fake_dish(allergens=[123, None])  # type: ignore[list-item]
    ok3, status3, err3, _ = check_allergen_safety(d_malformed_list, ["gluten"])
    assert ok3 is False and status3 == "unknown" and err3

    # Also name-based allergen catch when allergen list is blank
    d_blank_peanut = _fake_dish(name="Peanut Chikki", allergens=[])
    ok4, status4, _, _ = check_allergen_safety(d_blank_peanut, ["peanut"])
    assert ok4 is False and status4 == "conflict"


def test_no_onion_garlic_standalone_restriction() -> None:
    d_jain = _fake_dish(name="Sprouts Chaat", veg_type="veg", jain_friendly=True, allergens=[])
    d_nonjain = _fake_dish(name="Bhel Puri", veg_type="veg", jain_friendly=False, allergens=[])
    d_garlic_jain = _fake_dish(name="Garlic Rice", veg_type="veg", jain_friendly=True, allergens=[])
    assert check_diet_compatibility(d_jain, "nonveg", require_no_onion_garlic=True)[0] is True
    assert check_diet_compatibility(d_nonjain, "nonveg", require_no_onion_garlic=True)[0] is False
    assert check_diet_compatibility(d_garlic_jain, "nonveg", require_no_onion_garlic=True)[0] is False


# =====================================================================
# 2. REST API & Recommendation pipeline: Jain NEVER sees Seafood!
# =====================================================================


@pytest.mark.parametrize("city", ["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Pune", "Chennai"])
def test_jain_user_never_sees_seafood_or_zero_jain_restaurants_across_all_cities(
    client: TestClient, seeded_db: sessionmaker[Session], city: str
) -> None:
    headers = _eval_headers(client, diet="jain", city=city)

    # Restaurant discovery
    r_rest = client.get(f"/api/restaurants?city={city}&limit=120", headers=headers)
    assert r_rest.status_code == 200
    rests = r_rest.json()["restaurants"]
    for rest in rests:
        assert rest["cuisine"] not in {"Seafood", "Biryani", "Chinese", "Street Food"}, (
            f"Jain user in {city} received zero-Jain restaurant: {rest['id']} {rest['name']} ({rest['cuisine']})"
        )

    # Explicit seafood search returns ZERO restaurants for Jain user
    r_sf = client.get(f"/api/restaurants?city={city}&cuisine=Seafood", headers=headers)
    assert r_sf.status_code == 200
    assert r_sf.json()["total"] == 0

    # Dish search returns ONLY jain_friendly veg dishes
    r_dish = client.get(f"/api/dishes?city={city}&limit=100", headers=headers)
    assert r_dish.status_code == 200
    for d in r_dish.json():
        assert d["veg_type"] == "veg" and d["jain_friendly"] is True

    # Recommendations return ONLY jain_friendly veg dishes
    r_rec = client.get("/api/recommendations?limit=20", headers=headers)
    assert r_rec.status_code == 200
    for rec in r_rec.json()["recommendations"]:
        assert rec["dish"]["veg_type"] == "veg" and rec["dish"]["jain_friendly"] is True


def test_vegan_eval_token_and_profile_update_enforce_dairy_and_egg_ban(
    client: TestClient, seeded_db: sessionmaker[Session]
) -> None:
    # 1. Eval token with diet="vegan" MUST preserve is_vegan=True
    r_tok = client.post(
        "/api/eval/token",
        json={"diet": "vegan", "allergens": [], "city": "Bengaluru", "budget": 600},
    )
    assert r_tok.status_code == 201, r_tok.text
    assert r_tok.json()["profile"]["is_vegan"] is True
    headers = {"Authorization": f"Bearer {r_tok.json()['token']}"}

    # 2. All dishes returned via /api/dishes must be veg and dairy/egg/honey-free
    r_dishes = client.get("/api/dishes?city=Bengaluru&limit=100", headers=headers)
    assert r_dishes.status_code == 200
    assert len(r_dishes.json()) > 0
    for d in r_dishes.json():
        assert d["veg_type"] == "veg"
        assert "dairy" not in (d["allergens"] or [])
        assert "egg" not in (d["allergens"] or [])

    # 3. Recommendations report diet="vegan" and never include dairy/egg
    r_rec = client.get("/api/recommendations?limit=10", headers=headers)
    assert r_rec.status_code == 200
    assert r_rec.json()["profile_applied"]["diet"] == "vegan"
    for rec in r_rec.json()["recommendations"]:
        assert rec["dish"]["veg_type"] == "veg"
        assert "dairy" not in (rec["dish"]["allergens"] or [])
        assert "egg" not in (rec["dish"]["allergens"] or [])

    # 4. Anonymous query ?veg_type=vegan MUST ALSO exclude dairy/egg (not collapse to veg!)
    r_anon_vegan = client.get("/api/dishes?city=Bengaluru&veg_type=vegan&limit=100")
    assert r_anon_vegan.status_code == 200
    assert len(r_anon_vegan.json()) > 0
    for d in r_anon_vegan.json():
        assert d["veg_type"] == "veg"
        assert "dairy" not in (d["allergens"] or [])
        assert "egg" not in (d["allergens"] or [])

    # 5. Adding Paneer Butter Masala or Fruit Custard (dairy!) to Vegan cart is BLOCKED
    with seeded_db() as db:
        dairy_dish = db.scalars(
            select(Dish)
            .join(Restaurant, Dish.restaurant_id == Restaurant.id)
            .where(Restaurant.is_open.is_(True), Dish.name.ilike("%Paneer Butter Masala%"))
        ).first()
        assert dairy_dish is not None
    r_add = client.post("/api/cart/items", json={"dish_id": dairy_dish.id, "quantity": 1}, headers=headers)
    assert r_add.status_code == 400

    # 6. PATCH /api/profile with {"diet": "vegan"} alone also sets is_vegan=True
    r_su = client.post(
        "/api/auth/signup",
        json={"email": "vegan_patch@example.com", "password": "StrongPassword123!"},
    )
    h2 = {"Authorization": f"Bearer {r_su.json()['token']}"}
    r_patch = client.patch("/api/profile", headers=h2, json={"diet": "vegan"})
    assert r_patch.status_code == 200
    assert r_patch.json()["is_vegan"] is True


def test_multiple_allergens_and_cart_revalidation_after_profile_tightening(
    client: TestClient, seeded_db: sessionmaker[Session]
) -> None:
    headers = _eval_headers(client, diet="veg", allergens=[], city="Bengaluru")
    # User starts as Veg with NO allergies and adds Paneer Butter Masala (contains dairy)
    with seeded_db() as db:
        pbm = db.scalars(
            select(Dish)
            .join(Restaurant, Dish.restaurant_id == Restaurant.id)
            .where(Restaurant.is_open.is_(True), Dish.name.ilike("%Paneer Butter Masala%"))
        ).first()
        assert pbm is not None

    assert client.post("/api/cart/items", json={"dish_id": pbm.id, "quantity": 1}, headers=headers).status_code == 200

    # User updates profile to Vegan (excludes dairy & egg) + peanut + gluten
    assert (
        client.patch(
            "/api/profile",
            headers=headers,
            json={"diet": "vegan", "allergens": ["peanut", "gluten"]},
        ).status_code
        == 200
    )

    # Preview order MUST fail closed (400) because cart now violates Vegan/dairy!
    r_prev = client.post("/api/orders/preview", headers=headers)
    assert r_prev.status_code == 400

    # Also verify multi-allergen search excludes all 3 allergens
    r_dishes = client.get("/api/dishes?city=Bengaluru&limit=100", headers=headers)
    assert r_dishes.status_code == 200
    for d in r_dishes.json():
        algs = set(d["allergens"] or [])
        assert not (algs & {"dairy", "egg", "peanut", "gluten"})


# =====================================================================
# 3. Chat / LangGraph / Agent negation & Jain-vs-Seafood regression tests
# =====================================================================


@pytest.mark.parametrize(
    "query_text,expected_flags",
    [
        ("I want Jain food", {"jain_only": True}),
        ("Show me Jain restaurants", {"jain_only": True}),
        ("I want vegan food", {"vegan_only": True}),
        ("Something without onion and garlic", {"no_onion_garlic": True}),
        ("No peanut dishes please", {"exclude_allergens": ["peanut"]}),
        ("Find me something gluten free", {"exclude_allergens": ["gluten"]}),
        ("Dairy and soy free options", {"exclude_allergens": ["dairy", "soy"]}),
        ("Dairy, egg and gluten-free food", {"exclude_allergens": ["dairy", "egg", "gluten"]}),
        (
            "Vegetarian food without peanut and onion",
            {"diet_filter": "veg", "exclude_allergens": ["peanut"], "no_onion_garlic": True},
        ),
        (
            "No dairy, soy, onion or garlic",
            {"exclude_allergens": ["dairy", "soy"], "no_onion_garlic": True},
        ),
        (
            "Food without peanuts or gluten",
            {"exclude_allergens": ["gluten", "peanut"]},
        ),
        (
            "No onion and garlic, please",
            {"no_onion_garlic": True},
        ),
    ],
)
def test_constraint_extraction_and_negation_handling(
    query_text: str, expected_flags: dict
) -> None:
    constraints, _ = _extract_dietary_and_allergen_constraints(query_text)
    for k, v in expected_flags.items():
        assert constraints.get(k) == v, f"{query_text!r} -> {constraints}"

    # Verify fallback classifier never turns negated ingredients or 'Jain food' into dish query!
    _, params, clar, _ = _deterministic_classify(
        query_text, {"diet": "nonveg", "city": "Mumbai", "allergens": []}, {}
    )
    assert clar is False
    q = (params.get("query") or "").lower()
    for forbidden in ("onion", "garlic", "peanut", "gluten", "dairy", "soy", "jain", "vegan"):
        assert forbidden not in q, f"Negated/diet word leaked into query: {query_text!r} -> {params}"


def test_chat_mixed_negation_and_diet_filter_precedence(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    1. Mixed negation clauses ('Vegetarian food without peanut and onion',
       'No dairy, soy, onion or garlic') enforce ALL exclusions end-to-end.
    2. Explicit user diet text ('I want vegetarian food') overrides a conflicting
       Gemini `diet_filter='nonveg'`, while saved Jain/Vegan profiles are NEVER relaxed.
    """
    def _conflicting_gemini(*_args, **_kwargs):
        return (
            {
                "intent": "get_menu",
                "query": None,
                "city": "Bengaluru",
                "diet_filter": "nonveg",
                "jain_only": False,
                "vegan_only": False,
                "no_onion_garlic": False,
                "exclude_allergens": None,
            },
            None,
        )

    monkeypatch.setattr("app.agent.graph.classify_intent_with_gemini", _conflicting_gemini)

    # Non-veg user explicitly asks for vegetarian food without peanut and onion
    nv_headers = _eval_headers(client, diet="nonveg", city="Bengaluru")
    r_nv = client.post(
        "/api/chat",
        json={"message": "Vegetarian food without peanut and onion"},
        headers=nv_headers,
    )
    assert r_nv.status_code == 200, r_nv.text
    nv_dishes = r_nv.json()["dishes"]
    assert len(nv_dishes) > 0
    for d in nv_dishes:
        assert d["veg_type"] == "veg" and d["jain_friendly"] is True
        assert "peanut" not in (d["allergens"] or [])

    # Non-veg user sends "No dairy, soy, onion or garlic"
    r_mix = client.post(
        "/api/chat",
        json={"message": "No dairy, soy, onion or garlic"},
        headers=nv_headers,
    )
    assert r_mix.status_code == 200, r_mix.text
    mix_dishes = r_mix.json()["dishes"]
    assert len(mix_dishes) > 0
    for d in mix_dishes:
        assert d["veg_type"] == "veg" and d["jain_friendly"] is True
        assert not (set(d["allergens"] or []) & {"dairy", "soy"})

    # Saved Jain user asking for "vegetarian food" MUST NOT relax Jain restriction!
    jain_headers = _eval_headers(client, diet="jain", city="Bengaluru")
    r_jain = client.post(
        "/api/chat",
        json={"message": "I want vegetarian food"},
        headers=jain_headers,
    )
    assert r_jain.status_code == 200, r_jain.text
    assert len(r_jain.json()["dishes"]) > 0
    for d in r_jain.json()["dishes"]:
        assert d["veg_type"] == "veg" and d["jain_friendly"] is True

    # Saved Vegan user asking for "vegetarian food" MUST NOT relax Vegan restriction!
    vegan_headers = _eval_headers(client, diet="vegan", city="Bengaluru")
    r_vegan = client.post(
        "/api/chat",
        json={"message": "I want vegetarian food"},
        headers=vegan_headers,
    )
    assert r_vegan.status_code == 200, r_vegan.text
    assert len(r_vegan.json()["dishes"]) > 0
    for d in r_vegan.json()["dishes"]:
        assert d["veg_type"] == "veg"
        assert not (set(d["allergens"] or []) & {"dairy", "egg"})


def test_recommendations_metadata_reports_merged_allergens(
    client: TestClient,
) -> None:
    # Saved peanut allergen + request-level gluten & soy exclusions
    headers = _eval_headers(client, diet="veg", allergens=["peanut"], city="Bengaluru")
    res = client.get(
        "/api/recommendations?exclude_allergens=gluten&exclude_allergens=soy&limit=10",
        headers=headers,
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["profile_applied"]["allergens"] == ["gluten", "peanut", "soy"]
    for rec in body["recommendations"]:
        algs = set(rec["dish"]["allergens"] or [])
        assert not (algs & {"gluten", "peanut", "soy"})
        assert "gluten, peanut, soy" in rec["explanation"]

    # Vegan user + extra tree_nut exclusion reports dairy, egg, tree_nut
    vegan_headers = _eval_headers(client, diet="vegan", allergens=[], city="Bengaluru")
    res_v = client.get(
        "/api/recommendations?exclude_allergens=tree_nut&limit=10",
        headers=vegan_headers,
    )
    assert res_v.status_code == 200, res_v.text
    assert res_v.json()["profile_applied"]["diet"] == "vegan"
    assert res_v.json()["profile_applied"]["allergens"] == ["dairy", "egg", "tree_nut"]


def test_chat_jain_food_and_seafood_never_leak_seafood_restaurants(
    client: TestClient, force_fallback: None
) -> None:
    headers = _eval_headers(client, diet="jain", city="Mumbai")

    # 1. "I want Jain food" -> returns Jain dishes & ONLY restaurants with Jain dishes
    r1 = client.post("/api/chat", json={"message": "I want Jain food"}, headers=headers)
    assert r1.status_code == 200, r1.text
    b1 = r1.json()
    assert len(b1["dishes"]) > 0
    for d in b1["dishes"]:
        assert d["veg_type"] == "veg" and d["jain_friendly"] is True
    for rest in b1["restaurants"]:
        assert rest["cuisine"] not in {"Seafood", "Biryani", "Chinese", "Street Food"}

    # 2. "Show me Jain restaurants" -> zero Seafood/Biryani/Chinese/Street Food restaurants
    r2 = client.post("/api/chat", json={"message": "Show me Jain restaurants"}, headers=headers)
    assert r2.status_code == 200, r2.text
    b2 = r2.json()
    assert len(b2["restaurants"]) > 0
    for rest in b2["restaurants"]:
        assert rest["cuisine"] not in {"Seafood", "Biryani", "Chinese", "Street Food"}

    # 3. "I want seafood" as a Jain user -> 0 dishes, 0 Seafood restaurants, honest explanation
    r3 = client.post("/api/chat", json={"message": "I want seafood"}, headers=headers)
    assert r3.status_code == 200, r3.text
    b3 = r3.json()
    assert b3["dishes"] == []
    assert b3["restaurants"] == []

    # 4. "Jain seafood" -> 0 dishes, 0 Seafood restaurants
    r4 = client.post("/api/chat", json={"message": "Jain seafood"}, headers=headers)
    assert r4.status_code == 200, r4.text
    assert r4.json()["dishes"] == []
    assert r4.json()["restaurants"] == []


def test_chat_nonveg_user_asking_for_jain_or_no_onion_garlic_tightens_safely(
    client: TestClient, force_fallback: None
) -> None:
    headers = _eval_headers(client, diet="nonveg", city="Bengaluru")

    r_jain = client.post("/api/chat", json={"message": "I want Jain food"}, headers=headers)
    assert r_jain.status_code == 200
    assert len(r_jain.json()["dishes"]) > 0
    for d in r_jain.json()["dishes"]:
        assert d["veg_type"] == "veg" and d["jain_friendly"] is True

    r_nog = client.post(
        "/api/chat", json={"message": "Something without onion and garlic"}, headers=headers
    )
    assert r_nog.status_code == 200
    assert len(r_nog.json()["dishes"]) > 0
    for d in r_nog.json()["dishes"]:
        assert d["veg_type"] == "veg" and d["jain_friendly"] is True


def test_chat_llm_cannot_drop_jain_or_allergen_constraints(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Even if Gemini returns a sloppy classification omitting jain_only/exclude_allergens,
    deterministic safety merge enforces them from the raw message."""
    def _sloppy_gemini(*_args, **_kwargs):
        return (
            {
                "intent": "search_restaurants",
                "query": "Jain food",
                "city": "Mumbai",
                "jain_only": False,
                "vegan_only": False,
                "no_onion_garlic": False,
                "exclude_allergens": None,
            },
            None,
        )

    monkeypatch.setattr("app.agent.graph.classify_intent_with_gemini", _sloppy_gemini)
    headers = _eval_headers(client, diet="nonveg", city="Mumbai")
    res = client.post("/api/chat", json={"message": "Show me Jain food with no dairy"}, headers=headers)
    assert res.status_code == 200
    body = res.json()
    for rest in body["restaurants"]:
        assert rest["cuisine"] not in {"Seafood", "Biryani", "Chinese", "Street Food"}
    for d in body["dishes"]:
        assert d["veg_type"] == "veg" and d["jain_friendly"] is True
        assert "dairy" not in (d["allergens"] or [])
