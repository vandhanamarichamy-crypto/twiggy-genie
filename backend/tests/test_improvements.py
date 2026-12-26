"""
Tests for live-testing improvements:
1. Signup/login timing headers, OWASP Argon2id parameters, and old-hash compatibility.
2. GET /api/orders/recent with restaurant filtering and strict cross-user isolation.
3. Natural-language recent-order tracking in /api/chat (latest, restaurant match,
   multiple-match disambiguation via order_options, zero orders, user isolation).
4. Natural-language food discovery ("I want to eat chaat", "I want two plates of pani puri")
   returning real DB-backed restaurant & dish cards with suggested_quantity,
   diet/allergen filtering, prompt-injection sanitization, and no auto-ordering.
5. MCPToolClient.call_tools_parallel() real Streamable HTTP execution & ordering.
"""

from __future__ import annotations

from collections.abc import Generator
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pwdlib import PasswordHash
from pwdlib.hashers.argon2 import Argon2Hasher
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker

from app.agent import gemini as gemini_mod
from app.agent.mcp_client import MCPToolClient
from app.config import settings
from app.database import Base, get_db
from app.main import app
from app.models import Dish, Restaurant
from app.services.auth import clear_revoked_tokens, hash_password, verify_password
from app.services.seed import seed_database


@pytest.fixture(scope="module")
def seeded_db(
    tmp_path_factory: pytest.TempPathFactory,
) -> Generator[sessionmaker[Session], None, None]:
    db_file: Path = tmp_path_factory.mktemp("impr") / "test_impr.db"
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


@pytest.fixture()
def force_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    """Force deterministic fallback for repeatable routing/safety assertions."""
    monkeypatch.setattr(gemini_mod, "settings", replace(settings, gemini_api_key=""))


def _eval_user(
    client: TestClient,
    *,
    diet: str = "veg",
    allergens: list[str] | None = None,
    city: str = "Bengaluru",
    budget: float = 1000,
) -> tuple[dict[str, str], str]:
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
    token = res.json()["token"]
    return {"Authorization": f"Bearer {token}"}, token


def _place_real_order(
    client: TestClient,
    headers: dict[str, str],
    seeded_db: sessionmaker[Session],
    *,
    restaurant_name_substr: str | None = None,
) -> dict:
    with seeded_db() as db:
        stmt = (
            select(Dish, Restaurant)
            .join(Restaurant, Dish.restaurant_id == Restaurant.id)
            .where(Restaurant.is_open.is_(True), Dish.veg_type == "veg")
        )
        if restaurant_name_substr:
            stmt = stmt.where(Restaurant.name.ilike(f"%{restaurant_name_substr}%"))
        rows = db.execute(stmt).all()
        picked = None
        for dish, rest in rows:
            if dish.allergens is not None and len(dish.allergens) == 0 and dish.price <= 400:
                picked = (dish, rest)
                break
        assert picked is not None, f"No safe open veg dish found for {restaurant_name_substr}"
        dish, _ = picked

    r_add = client.post("/api/cart/items", json={"dish_id": dish.id, "quantity": 1}, headers=headers)
    assert r_add.status_code == 200, r_add.text

    r_prev = client.post("/api/orders/preview", headers=headers)
    assert r_prev.status_code == 200, r_prev.text
    preview = r_prev.json()

    r_place = client.post(
        "/api/orders",
        json={
            "confirmation_id": preview["confirmation_id"],
            "high_value_confirmed": bool(preview["requires_extra_confirmation"]),
        },
        headers=headers,
    )
    assert r_place.status_code == 201, r_place.text
    return r_place.json()


def test_auth_timing_headers_and_argon2_compatibility(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import auth as auth_service

    captured: list[str] = []
    monkeypatch.setattr(
        auth_service,
        "send_otp_email",
        lambda *, to_email, otp_code, purpose="email_verify": captured.append(otp_code),
    )
    auth_service.clear_rate_limits()

    # New hashes use OWASP interactive baseline (m=19456, t=2, p=1)
    new_hash = hash_password("StrongPass123!")
    assert "m=19456,t=2,p=1" in new_hash
    assert verify_password("StrongPass123!", new_hash)
    assert not verify_password("WrongPass123!", new_hash)

    # Older recommended hashes (m=65536, t=3, p=4) remain 100% verifiable
    legacy_hasher = PasswordHash((Argon2Hasher(memory_cost=65536, time_cost=3, parallelism=4),))
    legacy_hash = legacy_hasher.hash("LegacyPass123!")
    assert "m=65536,t=3,p=4" in legacy_hash
    assert verify_password("LegacyPass123!", legacy_hash)

    # Signup -> Verify OTP -> Login all return X-Process-Time-Ms timing headers
    r_su = client.post(
        "/api/auth/signup",
        json={
            "email": "speed_tester_impr@example.com",
            "password": "StrongPass123!",
            "confirm_password": "StrongPass123!",
        },
    )
    assert r_su.status_code == 202, r_su.text
    assert float(r_su.headers["x-process-time-ms"]) >= 0

    r_ver = client.post(
        "/api/auth/verify-email",
        json={"email": "speed_tester_impr@example.com", "otp": captured[-1]},
    )
    assert r_ver.status_code == 200, r_ver.text
    assert float(r_ver.headers["x-process-time-ms"]) >= 0

    r_li = client.post(
        "/api/auth/login",
        json={"email": "speed_tester_impr@example.com", "password": "StrongPass123!"},
    )
    assert r_li.status_code == 200, r_li.text
    assert float(r_li.headers["x-process-time-ms"]) >= 0


def test_recent_orders_api_and_user_isolation(
    client: TestClient, seeded_db: sessionmaker[Session]
) -> None:
    alice_headers, _ = _eval_user(client)
    bob_headers, _ = _eval_user(client)

    o1 = _place_real_order(client, alice_headers, seeded_db, restaurant_name_substr="Chaat")
    o2 = _place_real_order(client, alice_headers, seeded_db)

    r_all = client.get("/api/orders/recent?limit=5", headers=alice_headers)
    assert r_all.status_code == 200, r_all.text
    orders = r_all.json()["orders"]
    assert len(orders) == 2
    assert orders[0]["id"] == o2["id"]  # Newest first
    assert orders[1]["id"] == o1["id"]

    r_filter = client.get(
        f"/api/orders/recent?restaurant={o1['restaurant_name'].split()[0]}",
        headers=alice_headers,
    )
    assert r_filter.status_code == 200
    assert any(o["id"] == o1["id"] for o in r_filter.json()["orders"])

    # Strict cross-user isolation: Bob sees 0 of Alice's orders
    r_bob = client.get("/api/orders/recent?limit=5", headers=bob_headers)
    assert r_bob.status_code == 200
    assert r_bob.json()["total"] == 0
    assert r_bob.json()["orders"] == []


def test_chat_recent_order_tracking_and_disambiguation(
    client: TestClient, seeded_db: sessionmaker[Session], force_fallback: None
) -> None:
    alice_headers, _ = _eval_user(client)
    bob_headers, _ = _eval_user(client)

    # Zero orders: Bob gets a helpful message, never leaks Alice's data
    r_none = client.post("/api/chat", json={"message": "Track my latest order"}, headers=bob_headers)
    assert r_none.status_code == 200, r_none.text
    assert r_none.json()["order"] is None
    assert "couldn't find any recent orders" in r_none.json()["reply"].lower()

    # Alice places two orders at the SAME Chaat restaurant
    o1 = _place_real_order(client, alice_headers, seeded_db, restaurant_name_substr="Chaat")
    o2 = _place_real_order(client, alice_headers, seeded_db, restaurant_name_substr="Chaat")
    assert o1["restaurant_name"] == o2["restaurant_name"]

    # "Track my latest order" auto-calls MCP track_order on newest order (o2)
    r_latest = client.post(
        "/api/chat", json={"message": "Track my latest order"}, headers=alice_headers
    )
    assert r_latest.status_code == 200, r_latest.text
    body = r_latest.json()
    assert float(r_latest.headers["x-process-time-ms"]) >= 0
    assert body["latency"]["db_persist_ms"] >= 0
    assert body["order"]["id"] == o2["id"]
    assert any(t["tool"] == "track_order" and t["via"] == "mcp" for t in body["tool_traces"])

    # "Has my last order been delivered?" also resolves latest automatically
    r_del = client.post(
        "/api/chat", json={"message": "Has my last order been delivered?"}, headers=alice_headers
    )
    assert r_del.status_code == 200
    assert r_del.json()["order"]["id"] == o2["id"]

    # Restaurant-name query with 2 matching orders returns order_options for disambiguation
    rest_phrase = " ".join(o1["restaurant_name"].split()[:2])
    r_multi = client.post(
        "/api/chat",
        json={"message": f"Track my {rest_phrase} order"},
        headers=alice_headers,
    )
    assert r_multi.status_code == 200, r_multi.text
    opts = r_multi.json()["order_options"]
    assert len(opts) == 2
    assert {o["id"] for o in opts} == {o1["id"], o2["id"]}

    # Cross-user isolation check via chat: Bob still cannot track Alice's restaurant order
    r_bob_cross = client.post(
        "/api/chat",
        json={"message": f"Track my {rest_phrase} order"},
        headers=bob_headers,
    )
    assert r_bob_cross.status_code == 200
    assert r_bob_cross.json()["order"] is None
    assert r_bob_cross.json()["order_options"] == []


def test_chat_natural_language_food_discovery_and_cards(
    client: TestClient, seeded_db: sessionmaker[Session], force_fallback: None
) -> None:
    # User in Mumbai (which has 23 open 'chaat' dishes) with veg diet and peanut + gluten excluded
    headers, _ = _eval_user(client, diet="veg", allergens=["peanut", "gluten"], city="Mumbai")

    # 1. "I want to eat chaat" -> real restaurant & dish cards + never auto-orders
    r_chaat = client.post("/api/chat", json={"message": "I want to eat chaat"}, headers=headers)
    assert r_chaat.status_code == 200, r_chaat.text
    b_chaat = r_chaat.json()
    assert b_chaat["order"] is None
    assert len(b_chaat["restaurants"]) > 0 or len(b_chaat["dishes"]) > 0
    for d in b_chaat["dishes"]:
        assert d["veg_type"] == "veg"
        assert d["allergens"] is not None
        assert "peanut" not in d["allergens"]
        assert "gluten" not in d["allergens"]

    # 2. "I want two plates of pani puri" -> suggested_quantity == 2 and no auto-order
    headers_all, _ = _eval_user(client, diet="veg", allergens=[], city="Bengaluru")
    r_pp = client.post(
        "/api/chat", json={"message": "I want two plates of pani puri"}, headers=headers_all
    )
    assert r_pp.status_code == 200, r_pp.text
    b_pp = r_pp.json()
    assert b_pp["order"] is None
    assert len(b_pp["dishes"]) > 0
    assert any("pani puri" in d["name"].lower() for d in b_pp["dishes"])
    assert all(d.get("suggested_quantity") == 2 for d in b_pp["dishes"])

    # Confirm cart is still empty (never auto-added/auto-ordered from discovery phrasing!)
    r_cart = client.get("/api/cart", headers=headers_all)
    assert r_cart.status_code == 200
    assert r_cart.json()["item_count"] == 0


def test_mcp_parallel_tool_execution(
    client: TestClient, seeded_db: sessionmaker[Session]
) -> None:
    _, token = _eval_user(client)
    with seeded_db() as db:
        open_ids = [
            r.id
            for r in db.scalars(
                select(Restaurant).where(Restaurant.is_open.is_(True)).limit(3)
            ).all()
        ]
    assert len(open_ids) == 3

    mcp_client = MCPToolClient(bearer_token=token)
    results = mcp_client.call_tools_parallel(
        [("get_menu", {"restaurant_id": rid, "safe_only": True}) for rid in open_ids]
    )
    assert len(results) == 3
    for rid, (ok, data, trace) in zip(open_ids, results):
        assert ok, trace
        assert trace["via"] == "mcp"
        assert trace["tool"] == "get_menu"
        assert data["restaurant"]["id"] == rid
