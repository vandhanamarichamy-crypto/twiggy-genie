"""
Focused QA regression tests for Bugs 01, 02, 04, and 06:
- BUG 01: Empty, whitespace-only, and clearly incomplete delivery addresses rejected
          authoritatively in REST, MCP, and `place_order()` revalidation.
- BUG 02: Intercity delivery and city-vs-address locality conflicts rejected.
- BUG 04: Deterministic server-side pagination covers all 120 restaurants with no
          duplicates or omissions.
- BUG 06: Unambiguous deterministic intents ("Show my cart", "View my cart",
          "Track my latest order", "Show recent orders", "Show my preferences", "Help")
          bypass Gemini LLM calls while still invoking real MCP tools.
"""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker

from app.database import Base, get_db
from app.main import app
from app.models import Confirmation, Dish, Restaurant
from app.services.auth import clear_rate_limits, clear_revoked_tokens
from app.services.seed import seed_database


@pytest.fixture(scope="module")
def seeded_db(
    tmp_path_factory: pytest.TempPathFactory,
) -> Generator[sessionmaker[Session], None, None]:
    db_file: Path = tmp_path_factory.mktemp("qa_bugs") / "test_qa_bugs.db"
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


def _eval_headers(
    client: TestClient,
    *,
    diet: str = "veg",
    allergens: list[str] | None = None,
    city: str = "Bengaluru",
) -> dict[str, str]:
    r = client.post(
        "/api/eval/token",
        json={"diet": diet, "allergens": allergens or [], "city": city, "budget": 600},
    )
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _safe_dish_in_city(seeded_db: sessionmaker[Session], city: str) -> Dish:
    with seeded_db() as db:
        rows = db.execute(
            select(Dish, Restaurant)
            .join(Restaurant, Dish.restaurant_id == Restaurant.id)
            .where(Restaurant.is_open.is_(True), Restaurant.city == city, Dish.veg_type == "veg")
        ).all()
        for dish, _rest in rows:
            if dish.allergens is not None and len(dish.allergens) == 0:
                return dish
    raise AssertionError(f"No safe open veg dish found in {city}")


@pytest.mark.parametrize(
    "bad_payload",
    [
        {"delivery_address": "", "delivery_city": "Bengaluru"},
        {"delivery_address": "     ", "delivery_city": "Bengaluru"},
        {"delivery_address": "12", "delivery_city": "Bengaluru"},
        {"delivery_address": "!!!...", "delivery_city": "Bengaluru"},
    ],
)
def test_bug01_rejects_empty_whitespace_and_incomplete_addresses(
    client: TestClient, seeded_db: sessionmaker[Session], bad_payload: dict
) -> None:
    headers = _eval_headers(client, city="Bengaluru")
    dish = _safe_dish_in_city(seeded_db, "Bengaluru")
    assert client.post("/api/cart/items", json={"dish_id": dish.id, "quantity": 1}, headers=headers).status_code == 200

    res = client.post("/api/orders/preview", json=bad_payload, headers=headers)
    assert res.status_code == 400, f"Expected 400 for {bad_payload}, got {res.status_code}: {res.text}"
    assert "address" in res.json()["detail"].lower()


def test_bug02_rejects_intercity_and_conflicting_city_address_and_revalidates_at_place(
    client: TestClient, seeded_db: sessionmaker[Session]
) -> None:
    headers = _eval_headers(client, city="Bengaluru")
    dish = _safe_dish_in_city(seeded_db, "Bengaluru")
    assert client.post("/api/cart/items", json={"dish_id": dish.id, "quantity": 1}, headers=headers).status_code == 200

    # 1. Intercity: Bengaluru restaurant + Mumbai delivery city
    r_inter = client.post(
        "/api/orders/preview",
        json={"delivery_city": "Mumbai", "delivery_address": "Bandra West, Mumbai"},
        headers=headers,
    )
    assert r_inter.status_code == 400
    assert "intercity" in r_inter.json()["detail"].lower()

    # 2. City/address conflict: Bengaluru restaurant + Mumbai city + Indiranagar, Bengaluru address
    r_conf = client.post(
        "/api/orders/preview",
        json={"delivery_city": "Mumbai", "delivery_address": "Indiranagar, Bengaluru"},
        headers=headers,
    )
    assert r_conf.status_code == 400

    # 3. Same restaurant city (Bengaluru) + address mentioning Mumbai (Bandra) -> rejected!
    r_addr_conf = client.post(
        "/api/orders/preview",
        json={"delivery_city": "Bengaluru", "delivery_address": "Flat 4, Bandra West, Mumbai"},
        headers=headers,
    )
    assert r_addr_conf.status_code == 400
    assert "conflict" in r_addr_conf.json()["detail"].lower()

    # 4. Valid same-city address succeeds
    r_ok = client.post(
        "/api/orders/preview",
        json={"delivery_city": "Bengaluru", "delivery_address": "100 Feet Road, Indiranagar, Bengaluru"},
        headers=headers,
    )
    assert r_ok.status_code == 200, r_ok.text
    conf_id = r_ok.json()["confirmation_id"]

    # 5. Tampering snapshot to invalid destination MUST be blocked at place_order()
    with seeded_db() as db:
        conf = db.get(Confirmation, conf_id)
        assert conf is not None
        snap = dict(conf.cart_snapshot)
        snap["delivery_city"] = "Mumbai"
        conf.cart_snapshot = snap
        db.commit()

    r_place = client.post("/api/orders", json={"confirmation_id": conf_id}, headers=headers)
    assert r_place.status_code == 400
    assert "intercity" in r_place.json()["detail"].lower()


def test_bug04_pagination_reaches_all_120_restaurants_without_duplicates(
    client: TestClient,
) -> None:
    seen_ids: list[str] = []
    for page in range(3):
        res = client.get(f"/api/restaurants?limit=40&offset={page * 40}")
        assert res.status_code == 200
        body = res.json()
        assert body["total"] == 120
        assert len(body["restaurants"]) == 40
        seen_ids.extend(r["id"] for r in body["restaurants"])

    assert len(seen_ids) == 120
    assert len(set(seen_ids)) == 120  # zero duplicates!


def test_bug06_fast_deterministic_commands_skip_gemini_and_stay_safe(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _fail_if_called(*_args, **_kwargs):
        raise AssertionError("Gemini LLM must NOT be called for unambiguous deterministic commands!")

    monkeypatch.setattr("app.agent.graph.classify_intent_with_gemini", _fail_if_called)
    headers = _eval_headers(client, diet="jain", allergens=["peanut"], city="Bengaluru")

    # 1. Show my cart -> deterministic router + real MCP view_cart
    r_cart = client.post("/api/chat", json={"message": "Show my cart"}, headers=headers)
    assert r_cart.status_code == 200, r_cart.text
    b_cart = r_cart.json()
    assert b_cart["engine_used"] == "deterministic_router"
    assert b_cart["latency"]["gemini_calls"] == 0
    assert b_cart["latency"]["intent_llm_ms"] == 0.0
    assert any(t["tool"] == "view_cart" and t["via"] == "mcp" for t in b_cart["tool_traces"])

    # 2. Show my preferences -> reflects real profile without Gemini
    r_pref = client.post("/api/chat", json={"message": "Show my preferences"}, headers=headers)
    assert r_pref.status_code == 200, r_pref.text
    b_pref = r_pref.json()
    assert b_pref["engine_used"] == "deterministic_router"
    assert b_pref["latency"]["gemini_calls"] == 0
    assert "jain" in b_pref["reply"].lower()
    assert "peanut" in b_pref["reply"].lower()

    # 3. Track my latest order -> deterministic router + recent orders check
    r_tr = client.post("/api/chat", json={"message": "Track my latest order"}, headers=headers)
    assert r_tr.status_code == 200, r_tr.text
    assert r_tr.json()["engine_used"] == "deterministic_router"
    assert r_tr.json()["latency"]["gemini_calls"] == 0

    # 4. Show recent orders -> deterministic router
    r_ro = client.post("/api/chat", json={"message": "Show recent orders"}, headers=headers)
    assert r_ro.status_code == 200, r_ro.text
    assert r_ro.json()["engine_used"] == "deterministic_router"
    assert r_ro.json()["latency"]["gemini_calls"] == 0

    # 5. Help -> deterministic router
    r_help = client.post("/api/chat", json={"message": "Help"}, headers=headers)
    assert r_help.status_code == 200, r_help.text
    assert r_help.json()["engine_used"] == "deterministic_router"
    assert r_help.json()["latency"]["gemini_calls"] == 0

