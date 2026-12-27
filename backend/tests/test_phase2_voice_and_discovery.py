"""
Phase 2 regression tests:
1. Food discovery relevance & spelling alias normalization ("idly" -> "idli"):
   - "I want to eat idly."
   - "Find dosa."
   - "I want pani puri."
   - "I want two plates of idly."
   - Requested dish with NO database match ("pizza") -> ZERO unrelated restaurant cards!
   - Requested dish whose matches are ALL excluded by safety filters ("prawn curry" for veg)
     -> ZERO unrelated restaurant cards + explicit guardrail blocked event & explanation!
2. Authenticated Live Voice WebSocket (/api/voice/ws):
   - Rejects unauthenticated / invalid token with close code 4401.
   - Authenticates via first auth frame, sends greeting & honest native_audio=False metadata.
   - Routes utterances through the real LangGraph + MCP agent with guardrails & DB persistence.
   - Supports ping/pong and graceful session end.
"""

from __future__ import annotations

from collections.abc import Generator
from dataclasses import replace
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from starlette.websockets import WebSocketDisconnect

from app.agent import gemini as gemini_mod
from app.config import settings
from app.database import Base, get_db
from app.main import app
from app.services.auth import clear_revoked_tokens
from app.services.commerce import expand_food_query_terms, search_dishes_with_diagnostics
from app.services.seed import seed_database


@pytest.fixture(scope="module")
def seeded_db(
    tmp_path_factory: pytest.TempPathFactory,
) -> Generator[sessionmaker[Session], None, None]:
    db_file: Path = tmp_path_factory.mktemp("p2") / "test_p2.db"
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
        json={"diet": diet, "allergens": allergens or [], "city": city, "budget": budget},
    )
    assert res.status_code == 201, res.text
    token = res.json()["token"]
    return {"Authorization": f"Bearer {token}"}, token


def test_food_alias_expansion_and_diagnostics(seeded_db: sessionmaker[Session]) -> None:
    assert "idli" in expand_food_query_terms("idly")
    assert "pani puri" in expand_food_query_terms("panipuri")
    assert "biryani" in expand_food_query_terms("biriyani")

    with seeded_db() as db:
        diag = search_dishes_with_diagnostics(db, query="idly", city="Bengaluru", strict_dish_name=True)
        assert diag["total_db_matches"] > 0
        assert len(diag["dishes"]) > 0
        assert all("idli" in d.name.lower() for d in diag["dishes"])


@pytest.mark.parametrize(
    ("query", "expected_substr", "expected_qty"),
    [
        ("I want to eat idly.", "idli", 1),
        ("Find dosa.", "dosa", 1),
        ("I want pani puri.", "pani puri", 1),
        ("I want two plates of idly.", "idli", 2),
    ],
)
def test_food_discovery_returns_only_relevant_dishes_and_restaurants(
    client: TestClient,
    force_fallback: None,
    query: str,
    expected_substr: str,
    expected_qty: int,
) -> None:
    headers, _ = _eval_user(client, diet="veg", allergens=[], city="Bengaluru")
    res = client.post("/api/chat", json={"message": query}, headers=headers)
    assert res.status_code == 200, res.text
    body = res.json()

    assert body["order"] is None  # Never auto-order!
    assert len(body["dishes"]) > 0, f"Expected dishes for {query!r}, got reply={body['reply']!r}"
    for d in body["dishes"]:
        assert expected_substr in d["name"].lower()
        assert d.get("suggested_quantity") == expected_qty

    # Every returned restaurant card MUST actually serve at least one returned matching dish!
    matching_rest_ids = {d["restaurant_id"] for d in body["dishes"]}
    for r in body["restaurants"]:
        assert r["id"] in matching_rest_ids, f"Unrelated restaurant {r['id']} leaked for {query!r}"

    # Cart remains untouched until user clicks Add to Cart or explicitly asks to add.
    cart = client.get("/api/cart", headers=headers).json()
    assert cart["item_count"] == 0


def test_unknown_dish_returns_no_unrelated_restaurants(
    client: TestClient, force_fallback: None
) -> None:
    headers, _ = _eval_user(client, diet="veg", allergens=[], city="Bengaluru")
    res = client.post("/api/chat", json={"message": "I want to eat pizza."}, headers=headers)
    assert res.status_code == 200, res.text
    body = res.json()

    assert body["dishes"] == []
    assert body["restaurants"] == [], f"Unrelated restaurants leaked: {body['restaurants']}"
    assert "database" not in body["reply"].lower()
    assert "dataset" not in body["reply"].lower()
    assert "couldn't find" in body["reply"].lower() and "pizza" in body["reply"].lower()


def test_safety_excluded_dish_returns_no_unrelated_restaurants_and_explains_reason(
    client: TestClient, force_fallback: None
) -> None:
    # Strict vegetarian + shellfish allergy in Chennai (which has 23 open prawn curry dishes!)
    headers, _ = _eval_user(client, diet="veg", allergens=["shellfish"], city="Chennai")
    res = client.post("/api/chat", json={"message": "I want prawn curry."}, headers=headers)
    assert res.status_code == 200, res.text
    body = res.json()

    assert body["dishes"] == []
    assert body["restaurants"] == [], f"Unrelated restaurants leaked: {body['restaurants']}"
    assert "shellfish" in body["reply"].lower()
    assert any(w in body["reply"].lower() for w in ("avoiding", "skipped", "allergen", "excluded"))
    assert any(g["status"] == "blocked" for g in body["guardrail_events"])


def test_voice_websocket_rejects_invalid_token(client: TestClient) -> None:
    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect("/api/voice/ws") as ws:
            ws.send_json({"type": "auth", "token": "invalid-jwt-token"})
            err = ws.receive_json()
            assert err["type"] == "error"
            ws.receive_json()
    assert exc_info.value.code == 4401


def test_voice_websocket_end_to_end_turn_and_guardrails(
    client: TestClient, force_fallback: None
) -> None:
    _, token = _eval_user(client, diet="veg", allergens=["shellfish"], city="Chennai")

    with client.websocket_connect("/api/voice/ws") as ws:
        ws.send_json({"type": "auth", "token": token})
        ready = ws.receive_json()
        assert ready["type"] == "ready"
        assert ready["transport"] == "websocket"
        assert ready["native_audio"] is False
        assert "twiggy genie" in ready["greeting"].lower()

        # Ping/pong health check
        ws.send_json({"type": "ping"})
        assert ws.receive_json()["type"] == "pong"

        # Real food discovery turn through LangGraph + MCP
        ws.send_json({"type": "utterance", "text": "I want to eat idly."})
        status_msg = ws.receive_json()
        assert status_msg == {"type": "status", "status": "processing"}

        resp = ws.receive_json()
        assert resp["type"] == "response"
        assert resp["conversation_id"]
        assert resp["order"] is None
        assert len(resp["dishes"]) > 0
        assert all("idli" in d["name"].lower() for d in resp["dishes"])

        # Safety guardrail enforced identically over voice WebSocket
        ws.send_json({"type": "utterance", "text": "I want prawn curry."})
        assert ws.receive_json() == {"type": "status", "status": "processing"}
        blocked = ws.receive_json()
        assert blocked["dishes"] == []
        assert blocked["restaurants"] == []
        assert any(g["status"] == "blocked" for g in blocked["guardrail_events"])

        ws.send_json({"type": "end"})
        assert ws.receive_json()["type"] == "ended"
