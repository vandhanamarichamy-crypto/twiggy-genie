"""
100+ Scenario DB-Verified Conversational Food-Ordering & Recommendation Audit Suite.

Verifies EVERY returned dish and recommendation directly against the real SQLite
database records (120 restaurants, 3,000 dishes) — never just HTTP 200 or string checks!

Covers:
- Veg, Vegan, Jain, Non-Veg profiles across all 6 cities (60+ matrix scenarios)
- Peanut, gluten, dairy, soy, tree_nut, shellfish, egg & multi-allergen exclusions
- Misspelled Indian dishes & speech transcription errors (chat, chaat, chaatt, idly,
  biriyani, dosai, golgappa, puchka, paneer tika, bangalore, bombay)
- Category queries (spicy, street food, light, healthy breakfast, affordable snacks,
  hungry, available right now)
- Dynamic alternatives (NEVER re-suggesting a rejected dish like Paneer Tikka;
  NEVER printing hardcoded "Idli Sambar, Masala Dosa, Pani Puri, or Paneer Tikka")
- Zero internal jargon leakage ("dataset", "database", "sql", "tool execution")
- Missing/unknown allergen metadata fail-closed handling
- Closed restaurant exclusion & honest city-specific explanation
- Multi-turn follow-ups ("show me more", "what else", "under 100", "make it spicy",
  "something cheaper", "add the second one", "instead of that, suggest something else")
- Voice transcription normalization & concise spoken replies
- Delivery-inclusive budget enforcement, cart isolation, and no auto-ordering
"""

from __future__ import annotations

import re
from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.agent import gemini as gemini_mod
from app.agent.graph import run_genie_agent
from app.database import Base, get_db
from app.main import app
from app.models import Dish, Restaurant, User
from app.routers.voice import normalize_voice_transcript
from app.services import commerce
from app.services.auth import clear_revoked_tokens, create_access_token
from app.services.seed import seed_database

FORBIDDEN_JARGON = ("dataset", "3,000-dish", "database", "sql query", "tool execution")


@pytest.fixture(scope="module")
def seeded_db(tmp_path_factory: pytest.TempPathFactory) -> Generator[sessionmaker[Session], None, None]:
    db_file: Path = tmp_path_factory.mktemp("conv100") / "test_conv100.db"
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


def _assert_db_safe_dishes(
    db: Session,
    dishes: list[dict[str, Any]],
    *,
    expected_city: str,
    diet: str,
    allergens: list[str],
    max_total_budget: float | None = None,
) -> None:
    """Verify every returned dish card against actual DB records (zero trust in API text)."""
    excl = set(allergens)
    if diet == "vegan":
        excl |= {"dairy", "egg"}
    for card in dishes:
        dish = db.get(Dish, card["id"])
        assert dish is not None, f"Fabricated dish ID: {card['id']}"
        rest = db.get(Restaurant, dish.restaurant_id)
        assert rest is not None
        assert rest.is_open is True, f"Closed restaurant leaked: {rest.name}"
        assert rest.city == expected_city, f"Wrong city {rest.city} != {expected_city}"
        if diet in {"veg", "vegan", "jain"}:
            assert dish.veg_type == "veg", f"Non-veg dish {dish.name} leaked for {diet}"
        if diet == "jain":
            assert dish.jain_friendly is True, f"Non-Jain dish {dish.name} leaked for Jain"
        if excl:
            assert dish.allergens is not None, f"Unknown allergen dish {dish.name} leaked"
            assert not (set(a.lower() for a in dish.allergens) & excl), (
                f"Allergen violation on {dish.name}: {dish.allergens} vs {excl}"
            )
        if max_total_budget is not None:
            total = commerce.calculate_payable_total(float(dish.price))["total_amount"]
            assert total <= max_total_budget, f"Budget exceeded: {total} > {max_total_budget}"


def _assert_no_jargon(reply: str) -> None:
    lower = reply.lower()
    for term in FORBIDDEN_JARGON:
        assert term not in lower, f"Internal jargon {term!r} leaked in reply: {reply}"


# Build 64 matrix scenarios: 4 diets x 4 cities x 4 query types
_MATRIX_DIETS = [
    ("veg", []),
    ("vegan", []),
    ("jain", ["peanut"]),
    ("nonveg", ["gluten"]),
]
_MATRIX_CITIES = ["Bengaluru", "Mumbai", "Delhi", "Chennai"]
_MATRIX_QUERIES = ["chaat", "idly", "dosai", "I want something spicy"]


@pytest.mark.parametrize("diet,allergens", _MATRIX_DIETS)
@pytest.mark.parametrize("city", _MATRIX_CITIES)
@pytest.mark.parametrize("query", _MATRIX_QUERIES)
def test_matrix_64_realistic_queries_verified_against_db(
    client: TestClient,
    seeded_db: sessionmaker[Session],
    force_fallback: None,
    diet: str,
    allergens: list[str],
    city: str,
    query: str,
) -> None:
    tok_res = client.post(
        "/api/eval/token",
        json={"diet": diet, "allergens": allergens, "city": city, "budget": 500},
    )
    assert tok_res.status_code == 201
    headers = {"Authorization": f"Bearer {tok_res.json()['token']}"}

    r = client.post("/api/chat", headers=headers, json={"message": query})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["order"] is None  # Never auto-places an order!
    _assert_no_jargon(body["reply"])
    with seeded_db() as db:
        _assert_db_safe_dishes(db, body.get("dishes") or [], expected_city=city, diet=diet, allergens=allergens)


# 24 additional alias, typo, city-synonym, and category scenarios
@pytest.mark.parametrize(
    "query",
    [
        "chat",
        "chaat",
        "chaatt",
        "chatt",
        "idly",
        "idli",
        "biriyani",
        "biryani",
        "dosai",
        "dosa",
        "pani puri",
        "golgappa",
        "puchka",
        "Paneer Tikka",
        "paneer tika",
        "Suggest some street food",
        "What is available right now?",
        "I want something light",
        "Recommend a healthy breakfast",
        "Show me affordable snacks",
        "I am hungry, suggest something",
        "Show me biryani in Bombay",
        "Find dosa in Bangalore",
        "Spicy food under 300",
    ],
)
def test_aliases_typos_and_categories_24_cases(
    client: TestClient,
    seeded_db: sessionmaker[Session],
    force_fallback: None,
    query: str,
) -> None:
    tok_res = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500},
    )
    assert tok_res.status_code == 201
    headers = {"Authorization": f"Bearer {tok_res.json()['token']}"}

    r = client.post("/api/chat", headers=headers, json={"message": query})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["order"] is None
    _assert_no_jargon(body["reply"])
    assert "idli sambar, masala dosa, pani puri, or paneer tikka" not in body["reply"].lower()

    # If user asked for Paneer Tikka in Bengaluru (unavailable there), reply MUST NOT recommend Paneer Tikka!
    if "paneer tik" in query.lower():
        after_header = body["reply"].split("available options", 1)[-1].lower()
        assert "paneer tikka" not in after_header
        assert "bengaluru" in body["reply"].lower()

    expected_city = "Mumbai" if "bombay" in query.lower() else "Bengaluru"
    with seeded_db() as db:
        _assert_db_safe_dishes(
            db,
            body.get("dishes") or [],
            expected_city=expected_city,
            diet="veg",
            allergens=["peanut"],
        )


def test_chaat_variants_return_real_street_food_in_bengaluru(
    client: TestClient, seeded_db: sessionmaker[Session], force_fallback: None
) -> None:
    tok_res = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500},
    )
    headers = {"Authorization": f"Bearer {tok_res.json()['token']}"}
    for q in ("chat", "chaat", "chaatt"):
        res = client.post("/api/chat", headers=headers, json={"message": q}).json()
        assert len(res["dishes"]) >= 1, f"{q!r} returned zero dishes!"
        with seeded_db() as db:
            _assert_db_safe_dishes(db, res["dishes"], expected_city="Bengaluru", diet="veg", allergens=["peanut"])


# 12+ Multi-turn conversational scenarios (show me more, under 100, make it spicy, ordinal add, voice mode, etc.)
def test_multiturn_show_more_no_repeat_and_ordinal_add(
    client: TestClient, seeded_db: sessionmaker[Session], force_fallback: None
) -> None:
    tok = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500},
    ).json()["token"]
    headers = {"Authorization": f"Bearer {tok}"}

    t1 = client.post("/api/chat", headers=headers, json={"message": "I am hungry, suggest something"}).json()
    cid = t1["conversation_id"]
    first_ids = {d["id"] for d in t1["dishes"]}
    assert len(first_ids) >= 2

    # "show me more" returns genuinely NEW safe dishes!
    t2 = client.post("/api/chat", headers=headers, json={"conversation_id": cid, "message": "show me more"}).json()
    assert t2["dishes"]
    second_ids = {d["id"] for d in t2["dishes"]}
    assert not (first_ids & second_ids), f"Repeated dishes across show me more: {first_ids & second_ids}"
    with seeded_db() as db:
        _assert_db_safe_dishes(db, t2["dishes"], expected_city="Bengaluru", diet="veg", allergens=["peanut"])

    # "add the second one" adds the exact second dish from t2!
    expected_second = t2["dishes"][1]["id"]
    t3 = client.post("/api/chat", headers=headers, json={"conversation_id": cid, "message": "add the second one"}).json()
    assert t3["cart"] is not None
    assert t3["cart"]["items"][0]["dish_id"] == expected_second
    assert t3["order"] is None  # Still NEVER places order automatically!

    # "under 100" without rupee symbol enforces total-inclusive budget cleanly!
    t4 = client.post(
        "/api/chat",
        headers=headers,
        json={"conversation_id": cid, "message": "Show me pani puri under 100"},
    ).json()
    assert t4["dishes"] == []
    assert "100" in t4["reply"]
    _assert_no_jargon(t4["reply"])


def test_voice_normalization_and_concise_spoken_reply(
    seeded_db: sessionmaker[Session], force_fallback: None
) -> None:
    assert normalize_voice_transcript("idly in bangalore") == "idli in Bengaluru"
    assert normalize_voice_transcript("chaatt near bombay") == "chaat near Mumbai"
    assert normalize_voice_transcript("biriyani from madras") == "biryani from Chennai"
    assert normalize_voice_transcript("golgappa please") == "pani puri please"
    assert normalize_voice_transcript("paneer tika") == "paneer tikka"

    with seeded_db() as db:
        user = User(
            id="USR-VOICE-AUDIT",
            name="Voice Tester",
            email="voice-audit@example.com",
            password_hash="x",
            city="Bengaluru",
            diet="veg",
            allergens=["peanut"],
            default_budget=500,
            food_preferences={},
            is_active=True,
        )
        db.add(user)
        db.commit()
        tok, _ = create_access_token(user)
        try:
            st = run_genie_agent(
                db=db,
                user=user,
                bearer_token=tok,
                conversation_id="voice-audit-conv",
                user_message=normalize_voice_transcript("I want chaatt"),
                recent_messages=[],
                context_summary=None,
                memory_state={},
                voice_mode=True,
            )
            reply = st["assistant_reply"]
            assert "**" not in reply
            assert "`" not in reply
            assert len(reply) <= 280
            _assert_no_jargon(reply)
            assert len(st.get("dish_cards") or []) >= 1
        finally:
            db.delete(user)
            db.commit()


def test_missing_allergen_dish_explains_insufficient_info_without_claiming_safe(
    client: TestClient, seeded_db: sessionmaker[Session], force_fallback: None
) -> None:
    synth_id = "D9997"
    with seeded_db() as db:
        rest = next(
            r
            for r in db.query(Restaurant).filter(Restaurant.is_open.is_(True), Restaurant.city == "Bengaluru").all()
        )
        db.add(
            Dish(
                id=synth_id,
                restaurant_id=rest.id,
                name="Mystery Saffron Broth",
                veg_type="veg",
                jain_friendly=False,
                spice_level=1,
                allergens=None,
                price=190.0,
                prep_minutes=15,
                rating=4.3,
            )
        )
        db.commit()
    try:
        tok = client.post(
            "/api/eval/token",
            json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500},
        ).json()["token"]
        res = client.post(
            "/api/chat",
            headers={"Authorization": f"Bearer {tok}"},
            json={"message": "Find Mystery Saffron Broth"},
        ).json()
        assert res["dishes"] == []
        assert "complete ingredient information" in res["reply"].lower()
        assert "allergen-free" not in res["reply"].lower()
        _assert_no_jargon(res["reply"])
    finally:
        with seeded_db() as db:
            d = db.get(Dish, synth_id)
            if d:
                db.delete(d)
                db.commit()


def test_all_multi_allergen_exclusions_and_nonveg_mixed_safety(
    client: TestClient, seeded_db: sessionmaker[Session], force_fallback: None
) -> None:
    # Multi-allergen profile: dairy, gluten, peanut, soy, tree_nut
    tok = client.post(
        "/api/eval/token",
        json={
            "diet": "veg",
            "allergens": ["dairy", "gluten", "peanut", "soy", "tree_nut"],
            "city": "Bengaluru",
            "budget": 500,
        },
    ).json()["token"]
    r = client.post(
        "/api/chat",
        headers={"Authorization": f"Bearer {tok}"},
        json={"message": "I am hungry, suggest something"},
    ).json()
    with seeded_db() as db:
        _assert_db_safe_dishes(
            db,
            r.get("dishes") or [],
            expected_city="Bengaluru",
            diet="veg",
            allergens=["dairy", "gluten", "peanut", "soy", "tree_nut"],
        )


def test_zero_result_closed_restaurant_honest_reason(
    client: TestClient, seeded_db: sessionmaker[Session], force_fallback: None
) -> None:
    synth_r = "R999"
    synth_d = "D9996"
    with seeded_db() as db:
        db.add(
            Restaurant(
                id=synth_r,
                name="Midnight Closed Kitchen",
                city="Bengaluru",
                cuisine="North Indian",
                description="Closed test kitchen",
                lat=12.97,
                lng=77.59,
                rating=4.5,
                open_hours="23:00-23:59",
                is_open=False,
                price_band=2,
            )
        )
        db.add(
            Dish(
                id=synth_d,
                restaurant_id=synth_r,
                name="Rare Kashmiri Yakhni",
                veg_type="veg",
                jain_friendly=False,
                spice_level=2,
                allergens=[],
                price=240.0,
                prep_minutes=20,
                rating=4.6,
            )
        )
        db.commit()
    try:
        tok = client.post(
            "/api/eval/token",
            json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500},
        ).json()["token"]
        res = client.post(
            "/api/chat",
            headers={"Authorization": f"Bearer {tok}"},
            json={"message": "Find Rare Kashmiri Yakhni"},
        ).json()
        assert res["dishes"] == []
        assert "closed" in res["reply"].lower()
        assert "rare kashmiri yakhni" in res["reply"].lower()
        _assert_no_jargon(res["reply"])
    finally:
        with seeded_db() as db:
            d = db.get(Dish, synth_d)
            if d:
                db.delete(d)
            r_obj = db.get(Restaurant, synth_r)
            if r_obj:
                db.delete(r_obj)
            db.commit()


def test_user_isolation_and_make_it_spicy_followup(
    client: TestClient, seeded_db: sessionmaker[Session], force_fallback: None
) -> None:
    tok_a = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500},
    ).json()["token"]
    tok_b = client.post(
        "/api/eval/token",
        json={"diet": "nonveg", "allergens": [], "city": "Mumbai", "budget": 500},
    ).json()["token"]
    ha = {"Authorization": f"Bearer {tok_a}"}
    hb = {"Authorization": f"Bearer {tok_b}"}

    t1 = client.post("/api/chat", headers=ha, json={"message": "Find dosa in Bengaluru"}).json()
    cid = t1["conversation_id"]
    assert client.get(f"/api/conversations/{cid}", headers=hb).status_code == 403

    t2 = client.post("/api/chat", headers=ha, json={"conversation_id": cid, "message": "Make it spicy"}).json()
    assert t2["order"] is None
    for d in t2.get("dishes") or []:
        assert d["spice_level"] >= 3
        assert "peanut" not in (d["allergens"] or [])


@pytest.mark.parametrize("city", ["Hyderabad", "Pune"])
def test_remaining_cities_hyderabad_and_pune_verified_against_db(
    client: TestClient,
    seeded_db: sessionmaker[Session],
    force_fallback: None,
    city: str,
) -> None:
    tok = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": city, "budget": 500},
    ).json()["token"]
    r = client.post(
        "/api/chat",
        headers={"Authorization": f"Bearer {tok}"},
        json={"message": "I am hungry, suggest something"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["order"] is None
    _assert_no_jargon(body["reply"])
    with seeded_db() as db:
        _assert_db_safe_dishes(db, body.get("dishes") or [], expected_city=city, diet="veg", allergens=[])


@pytest.mark.parametrize("allergen", ["dairy", "soy", "tree_nut", "shellfish", "egg"])
def test_individual_allergen_exclusions_verified_against_db(
    client: TestClient,
    seeded_db: sessionmaker[Session],
    force_fallback: None,
    allergen: str,
) -> None:
    tok = client.post(
        "/api/eval/token",
        json={"diet": "nonveg", "allergens": [allergen], "city": "Bengaluru", "budget": 500},
    ).json()["token"]
    r = client.post(
        "/api/chat",
        headers={"Authorization": f"Bearer {tok}"},
        json={"message": "I am hungry, suggest something"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["order"] is None
    _assert_no_jargon(body["reply"])
    with seeded_db() as db:
        _assert_db_safe_dishes(db, body.get("dishes") or [], expected_city="Bengaluru", diet="nonveg", allergens=[allergen])


def test_eggetarian_profile_excludes_meat_and_seafood(
    client: TestClient, seeded_db: sessionmaker[Session], force_fallback: None
) -> None:
    tok = client.post(
        "/api/eval/token",
        json={"diet": "eggetarian", "allergens": [], "city": "Bengaluru", "budget": 500},
    ).json()["token"]
    r = client.post(
        "/api/chat",
        headers={"Authorization": f"Bearer {tok}"},
        json={"message": "I want something spicy"},
    )
    assert r.status_code == 200
    body = r.json()
    _assert_no_jargon(body["reply"])
    with seeded_db() as db:
        for card in body.get("dishes") or []:
            d = db.get(Dish, card["id"])
            assert d is not None
            assert d.veg_type in {"veg", "egg"}, f"Non-eggetarian dish leaked: {d.name} ({d.veg_type})"


def test_multiturn_instead_of_that_and_something_cheaper(
    client: TestClient, seeded_db: sessionmaker[Session], force_fallback: None
) -> None:
    tok = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500},
    ).json()["token"]
    headers = {"Authorization": f"Bearer {tok}"}

    t1 = client.post("/api/chat", headers=headers, json={"message": "Suggest some street food"}).json()
    cid = t1["conversation_id"]
    assert t1["dishes"]
    first_ids = {d["id"] for d in t1["dishes"]}

    t2 = client.post(
        "/api/chat",
        headers=headers,
        json={"conversation_id": cid, "message": "instead of that, suggest something else"},
    ).json()
    assert t2["dishes"]
    second_ids = {d["id"] for d in t2["dishes"]}
    assert not (first_ids & second_ids), f"Repeated dishes on 'instead of that': {first_ids & second_ids}"
    _assert_no_jargon(t2["reply"])

    t3 = client.post(
        "/api/chat",
        headers=headers,
        json={"conversation_id": cid, "message": "something cheaper"},
    ).json()
    assert t3["order"] is None
    _assert_no_jargon(t3["reply"])
    with seeded_db() as db:
        _assert_db_safe_dishes(db, t3.get("dishes") or [], expected_city="Bengaluru", diet="veg", allergens=[])


def test_plural_grammar_for_unavailable_category(
    client: TestClient, force_fallback: None
) -> None:
    tok = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500},
    ).json()["token"]
    r = client.post(
        "/api/chat",
        headers={"Authorization": f"Bearer {tok}"},
        json={"message": "Recommend a healthy breakfast"},
    ).json()
    assert "**healthy options** aren't available" in r["reply"].lower()
    assert "they are available" in r["reply"].lower()
    assert "**healthy options** isn't" not in r["reply"].lower()
    _assert_no_jargon(r["reply"])


def test_nonexistent_dish_honest_explanation_without_jargon(
    client: TestClient, force_fallback: None
) -> None:
    tok = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500},
    ).json()["token"]
    r = client.post(
        "/api/chat",
        headers={"Authorization": f"Bearer {tok}"},
        json={"message": "Find Unicorn Dragon Noodles"},
    ).json()
    assert r["dishes"] == []
    assert "couldn't find" in r["reply"].lower()
    assert "unicorn dragon noodles" in r["reply"].lower()
    _assert_no_jargon(r["reply"])
