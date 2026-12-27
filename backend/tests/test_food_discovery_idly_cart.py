"""
Regression tests for Indian dish-name normalization (idly/idli, dosai/dosa, etc.),
cross-restaurant city fallback when unavailable at the active restaurant,
and safe cart disambiguation workflow.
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
from app.agent.graph import (
    _deterministic_classify,
    _extract_dish_phrase_for_add,
    _find_matching_dishes_in_list,
)
from app.config import settings
from app.database import Base, get_db
from app.main import app
from app.models import Dish, Restaurant
from app.services.auth import clear_rate_limits, clear_revoked_tokens
from app.services.commerce import expand_food_query_terms
from app.services.seed import seed_database


@pytest.fixture(scope="module")
def seeded_db(
    tmp_path_factory: pytest.TempPathFactory,
) -> Generator[sessionmaker[Session], None, None]:
    db_file: Path = tmp_path_factory.mktemp("idly_cart") / "test_idly_cart.db"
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
    city: str = "Bengaluru",
) -> dict[str, str]:
    r = client.post(
        "/api/eval/token",
        json={"diet": diet, "allergens": allergens or [], "city": city, "budget": 500},
    )
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_alias_normalization_and_no_unrestricted_fuzzy_matching() -> None:
    assert "idli" in expand_food_query_terms("idly")
    assert "dosa" in expand_food_query_terms("dosai")
    assert "biryani" in expand_food_query_terms("biriyani")
    assert "idli sambar" in expand_food_query_terms("idly sambhar")

    sample_menu = [
        {"id": "D1", "name": "Idli Sambar", "price": 120, "rating": 4.5},
        {"id": "D2", "name": "Masala Dosa", "price": 150, "rating": 4.4},
        {"id": "D3", "name": "Dal Makhani", "price": 220, "rating": 4.3},
    ]
    assert [d["id"] for d in _find_matching_dishes_in_list("idly", sample_menu)] == ["D1"]
    assert [d["id"] for d in _find_matching_dishes_in_list("dosai", sample_menu)] == ["D2"]
    assert _find_matching_dishes_in_list("pizza", sample_menu) == []
    assert _find_matching_dishes_in_list("dly", sample_menu) == []  # no loose fuzziness!


@pytest.mark.parametrize(
    "text,expected_intent,expected_dish",
    [
        ("I need to add idly to cart.", "add_to_cart", "idly"),
        ("Add idly to cart", "add_to_cart", "idly"),
        ("Add dosa to cart", "add_to_cart", "dosa"),
        ("I want idli", "get_menu", "idli"),
        ("Find idly without peanut", "get_menu", "idly"),
    ],
)
def test_intent_and_phrase_extraction_for_idly_and_dosa(
    text: str, expected_intent: str, expected_dish: str
) -> None:
    intent, params, clar, _ = _deterministic_classify(
        text, {"diet": "veg", "city": "Bengaluru", "allergens": ["peanut"]}, {}
    )
    assert intent == expected_intent
    assert clar is False
    actual = (params.get("dish_name") or params.get("query") or "").lower()
    assert actual == expected_dish, f"{text!r} -> {params}"
    if "without peanut" in text.lower():
        assert params.get("exclude_allergens") == ["peanut"]
    assert _extract_dish_phrase_for_add("I need to add idly to cart.").lower() == "idly"


def test_chat_add_idly_dosa_and_find_idly_without_peanut(
    client: TestClient, force_fallback: None
) -> None:
    headers = _eval_headers(client, diet="veg", allergens=["peanut"], city="Bengaluru")

    # 1. "I need to add idly to cart." -> finds real safe Idli Sambar options, never auto-adds ambiguous match
    r1 = client.post("/api/chat", json={"message": "I need to add idly to cart."}, headers=headers)
    assert r1.status_code == 200, r1.text
    b1 = r1.json()
    assert len(b1["dishes"]) > 0
    assert all("idli" in d["name"].lower() for d in b1["dishes"])
    assert all("peanut" not in (d["allergens"] or []) for d in b1["dishes"])
    assert client.get("/api/cart", headers=headers).json()["item_count"] == 0

    # 2. "Add idly to cart"
    r2 = client.post("/api/chat", json={"message": "Add idly to cart"}, headers=headers)
    assert r2.status_code == 200, r2.text
    assert len(r2.json()["dishes"]) > 0
    assert all("idli" in d["name"].lower() for d in r2.json()["dishes"])

    # 3. "I want idli"
    r3 = client.post("/api/chat", json={"message": "I want idli"}, headers=headers)
    assert r3.status_code == 200, r3.text
    assert len(r3.json()["dishes"]) > 0
    assert all("idli" in d["name"].lower() for d in r3.json()["dishes"])

    # 4. "Add dosa to cart"
    r4 = client.post("/api/chat", json={"message": "Add dosa to cart"}, headers=headers)
    assert r4.status_code == 200, r4.text
    assert len(r4.json()["dishes"]) > 0
    assert all("dosa" in d["name"].lower() for d in r4.json()["dishes"])

    # 5. "Find idly without peanut"
    r5 = client.post("/api/chat", json={"message": "Find idly without peanut"}, headers=headers)
    assert r5.status_code == 200, r5.text
    assert len(r5.json()["dishes"]) > 0
    for d in r5.json()["dishes"]:
        assert "idli" in d["name"].lower()
        assert "peanut" not in (d["allergens"] or [])


def test_add_idly_falls_back_to_other_city_restaurants_when_absent_from_active_restaurant(
    client: TestClient, seeded_db: sessionmaker[Session], force_fallback: None
) -> None:
    # R031 is a Desserts restaurant in Bengaluru (zero idli dishes!)
    with seeded_db() as db:
        non_idli_rest = db.get(Restaurant, "R031")
        assert non_idli_rest is not None
        assert non_idli_rest.city == "Bengaluru"
        assert db.scalars(select(Dish).where(Dish.restaurant_id == "R031", Dish.name.ilike("%idli%"))).first() is None

    headers = _eval_headers(client, diet="veg", allergens=["peanut"], city="Bengaluru")

    # Turn 1: User browses R031 (sets active_restaurant_id = R031)
    t1 = client.post("/api/chat", json={"message": "Show menu for R031"}, headers=headers)
    assert t1.status_code == 200
    conv_id = t1.json()["conversation_id"]

    # Turn 2: User asks "I need to add idly to cart." -> falls back to other Bengaluru restaurants!
    t2 = client.post(
        "/api/chat",
        json={"conversation_id": conv_id, "message": "I need to add idly to cart."},
        headers=headers,
    )
    assert t2.status_code == 200, t2.text
    body = t2.json()
    assert len(body["dishes"]) > 0
    assert all("idli" in d["name"].lower() for d in body["dishes"])
    assert all(d["restaurant_id"] != "R031" for d in body["dishes"])
    assert "current restaurant" in body["reply"].lower()
    assert client.get("/api/cart", headers=headers).json()["item_count"] == 0


def test_add_dish_conflicting_with_saved_allergen_is_blocked_and_explained(
    client: TestClient, force_fallback: None
) -> None:
    # Peanut Chikki contains peanut — MUST be blocked for a peanut-allergic user!
    headers = _eval_headers(client, diet="veg", allergens=["peanut"], city="Bengaluru")
    res = client.post(
        "/api/chat",
        json={"message": "Add peanut chikki to cart"},
        headers=headers,
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["dishes"] == []
    assert body["restaurants"] == []
    assert "excluded" in body["reply"].lower() or "allergen" in body["reply"].lower()
    assert client.get("/api/cart", headers=headers).json()["item_count"] == 0
