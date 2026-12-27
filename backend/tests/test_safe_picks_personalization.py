"""
Regression tests for Safe Picks personalization, recommendation diversity,
cache headers, preference refresh, and factual explanations.
"""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.database import Base, get_db
from app.main import app
from app.services.auth import clear_revoked_tokens
from app.services.commerce import _base_dish_name
from app.services.seed import seed_database


@pytest.fixture(scope="module")
def seeded_db(tmp_path_factory: pytest.TempPathFactory) -> Generator[sessionmaker[Session], None, None]:
    """Seed the real dataset once per test module into an isolated SQLite DB."""
    db_file: Path = tmp_path_factory.mktemp("safe_picks") / "test_safe_picks.db"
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


def _eval_headers(
    client: TestClient,
    *,
    diet: str = "veg",
    allergens: list[str] | None = None,
    city: str = "Bengaluru",
    budget: float | None = 500,
) -> dict[str, str]:
    res = client.post(
        "/api/eval/token",
        json={
            "diet": diet,
            "allergens": allergens or [],
            "city": city,
            "budget": budget,
        },
    )
    assert res.status_code == 201, res.text
    return {"Authorization": f"Bearer {res.json()['token']}"}


def test_nonveg_receives_diverse_mix_of_veg_and_nonveg_without_dessert_skew(
    client: TestClient,
) -> None:
    headers = _eval_headers(client, diet="nonveg", city="Bengaluru", budget=500)
    res = client.get("/api/recommendations", headers=headers, params={"limit": 4})
    assert res.status_code == 200, res.text
    assert "no-store" in res.headers.get("cache-control", "").lower()

    body = res.json()
    recs = body["recommendations"]
    assert len(recs) == 4
    veg_types = {r["dish"]["veg_type"] for r in recs}
    assert "nonveg" in veg_types
    assert "veg" in veg_types

    # Unique restaurants, unique base dishes, unique cuisines, and no desserts skew
    assert len({r["dish"]["restaurant_id"] for r in recs}) == 4
    assert len({_base_dish_name(r["dish"]["name"]) for r in recs}) == 4
    assert all((r["dish"]["cuisine"] or "").lower() != "desserts" for r in recs)
    assert all(r["dish"]["city"] == "Bengaluru" and r["dish"]["price"] <= 500 for r in recs)


def test_veg_jain_vegan_enforce_safety_and_diversity(client: TestClient) -> None:
    # VEG
    veg_res = client.get(
        "/api/recommendations",
        headers=_eval_headers(client, diet="veg", city="Bengaluru", budget=500),
        params={"limit": 4},
    )
    assert veg_res.status_code == 200
    veg_recs = veg_res.json()["recommendations"]
    assert len(veg_recs) == 4
    assert all(r["dish"]["veg_type"] == "veg" for r in veg_recs)
    assert all((r["dish"]["cuisine"] or "").lower() != "desserts" for r in veg_recs)
    assert len({r["dish"]["restaurant_id"] for r in veg_recs}) == 4
    assert len({_base_dish_name(r["dish"]["name"]) for r in veg_recs}) == 4
    assert all("vegetarian" in r["explanation"].lower() for r in veg_recs)

    # JAIN — previously returned 4/4 desserts with duplicate Rasmalai!
    jain_res = client.get(
        "/api/recommendations",
        headers=_eval_headers(client, diet="jain", city="Bengaluru", budget=500),
        params={"limit": 4},
    )
    assert jain_res.status_code == 200
    jain_recs = jain_res.json()["recommendations"]
    assert len(jain_recs) == 4
    assert all(r["dish"]["veg_type"] == "veg" and r["dish"]["jain_friendly"] is True for r in jain_recs)
    assert all((r["dish"]["cuisine"] or "").lower() != "desserts" for r in jain_recs)
    assert len({r["dish"]["restaurant_id"] for r in jain_recs}) == 4
    assert len({_base_dish_name(r["dish"]["name"]) for r in jain_recs}) == 4
    assert all("jain" in r["explanation"].lower() for r in jain_recs)

    # VEGAN — strictly excludes dairy/egg/honey & does not duplicate allergen text
    vegan_res = client.get(
        "/api/recommendations",
        headers=_eval_headers(client, diet="vegan", city="Bengaluru", budget=500),
        params={"limit": 4},
    )
    assert vegan_res.status_code == 200
    vegan_body = vegan_res.json()
    assert vegan_body["profile_applied"]["diet"] == "vegan"
    vegan_recs = vegan_body["recommendations"]
    assert len(vegan_recs) == 4
    for r in vegan_recs:
        algs = set(r["dish"]["allergens"] or [])
        assert not (algs & {"dairy", "egg"})
        assert r["dish"]["allergen_status"] == "verified"
        assert "vegan" in r["explanation"].lower()
        assert (r["dish"]["cuisine"] or "").lower() != "desserts"
    assert len({r["dish"]["restaurant_id"] for r in vegan_recs}) == 4
    assert len({_base_dish_name(r["dish"]["name"]) for r in vegan_recs}) == 4


def test_allergen_explanation_is_honest_and_city_specific(client: TestClient) -> None:
    headers = _eval_headers(client, diet="jain", allergens=["peanut"], city="Mumbai", budget=450)
    res = client.get("/api/recommendations", headers=headers, params={"limit": 4})
    assert res.status_code == 200
    body = res.json()
    assert body["profile_applied"]["city"] == "Mumbai"
    assert body["profile_applied"]["allergens"] == ["peanut"]
    for r in body["recommendations"]:
        assert r["dish"]["city"] == "Mumbai"
        assert r["dish"]["price"] <= 450
        assert r["dish"]["allergen_status"] == "verified"
        assert "peanut" not in (r["dish"]["allergens"] or [])
        assert "no listed peanut allergen in available dish data" in r["explanation"].lower()
        assert "cross-contamination not tracked" in r["explanation"].lower()


def test_profile_updates_refresh_recommendations_immediately(client: TestClient) -> None:
    # Start as a Veg user in Bengaluru
    headers = _eval_headers(client, diet="veg", city="Bengaluru", budget=500)
    first = client.get("/api/recommendations", headers=headers, params={"limit": 4}).json()
    assert first["profile_applied"]["city"] == "Bengaluru"
    assert all(r["dish"]["city"] == "Bengaluru" and r["dish"]["veg_type"] == "veg" for r in first["recommendations"])

    # Switch to Mumbai + Non-Veg + preferred cuisine Biryani + budget 350
    upd = client.put(
        "/api/profile",
        headers=headers,
        json={
            "city": "Mumbai",
            "diet": "nonveg",
            "default_budget": 350,
            "allergens": ["peanut"],
            "food_preferences": {"preferred_cuisines": ["Biryani"]},
        },
    )
    assert upd.status_code == 200, upd.text

    second = client.get("/api/recommendations", headers=headers, params={"limit": 4}).json()
    assert second["profile_applied"]["city"] == "Mumbai"
    assert second["profile_applied"]["diet"] == "nonveg"
    assert second["profile_applied"]["budget"] == 350
    assert second["profile_applied"]["preferred_cuisines"] == ["biryani"]
    assert all(r["dish"]["city"] == "Mumbai" and r["dish"]["price"] <= 350 for r in second["recommendations"])
    assert any((r["dish"]["cuisine"] or "").lower() == "biryani" for r in second["recommendations"])
    assert any("biryani cuisine preference" in r["explanation"].lower() for r in second["recommendations"])
    assert {r["dish"]["id"] for r in first["recommendations"]} != {
        r["dish"]["id"] for r in second["recommendations"]
    }

    # Switch to Jain + Chennai -> refreshes immediately
    upd2 = client.put(
        "/api/profile",
        headers=headers,
        json={"city": "Chennai", "diet": "jain", "allergens": [], "default_budget": 500},
    )
    assert upd2.status_code == 200, upd2.text
    third = client.get("/api/recommendations", headers=headers, params={"limit": 4}).json()
    assert third["profile_applied"]["city"] == "Chennai"
    assert third["profile_applied"]["diet"] == "jain"
    assert all(
        r["dish"]["city"] == "Chennai" and r["dish"]["jain_friendly"] is True
        for r in third["recommendations"]
    )


def test_explicit_dessert_request_still_returns_safe_desserts(client: TestClient) -> None:
    headers = _eval_headers(client, diet="jain", city="Bengaluru", budget=500)
    res = client.get(
        "/api/recommendations",
        headers=headers,
        params={"cuisine": "Desserts", "limit": 4},
    )
    assert res.status_code == 200
    recs = res.json()["recommendations"]
    assert len(recs) >= 1
    assert all(
        (r["dish"]["cuisine"] or "").lower() == "desserts"
        and r["dish"]["jain_friendly"] is True
        for r in recs
    )


def test_explanation_never_claims_allergen_safe_when_status_unverified() -> None:
    from app.schemas.commerce import DishResponse
    from app.services.commerce import _build_recommendation_explanation

    fake_unknown = DishResponse(
        id="D-UNKNOWN",
        restaurant_id="R001",
        restaurant_name="Test Kitchen",
        restaurant_is_open=True,
        city="Bengaluru",
        cuisine="North Indian",
        name="Test Curry",
        veg_type="veg",
        jain_friendly=False,
        spice_level=2,
        allergens=None,
        allergen_status="unknown",
        price=220,
        prep_minutes=18,
        rating=4.5,
        eta=None,
        safety=None,
    )
    explanation = _build_recommendation_explanation(
        fake_unknown,
        applied_diet_label="veg",
        effective_jain=False,
        effective_vegan=False,
        effective_allergens=["peanut"],
        effective_budget=500,
        matched_cuisine=False,
        matched_favorite=None,
    )
    assert "peanut" not in explanation.lower()
    assert "allergen" not in explanation.lower()
    assert "free from" not in explanation.lower()
