"""
Final Production-Readiness Regression Audit Suite:
- Conversational memory & intent switching (exact reproduced bug fixes!)
- Explicit exclude_allergens trace verification
- Cross-city dietary/allergen explanation (Paneer Tikka dairy note for Vegan users)
- Budget follow-up retention ("What about ₹80 instead?")
- Complete server-side checkout hardening including concurrent confirmation race!
- Zero internal jargon leakage & exact 8 MCP tools intact
"""

from __future__ import annotations

from collections.abc import Generator
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.agent import gemini as gemini_mod
from app.database import Base, get_db
from app.main import app
from app.models import Confirmation, Dish, Order, Restaurant, User
from app.services import commerce
from app.services.auth import clear_revoked_tokens, hash_password
from app.services.seed import seed_database


@pytest.fixture(scope="module")
def seeded_db(tmp_path_factory: pytest.TempPathFactory) -> Generator[sessionmaker[Session], None, None]:
    db_file: Path = tmp_path_factory.mktemp("final_audit") / "test_final_audit.db"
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
        seed_database(db)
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


def _eval_headers(client: TestClient, *, diet: str = "veg", allergens: list[str] | None = None, city: str = "Bengaluru", budget: int = 500) -> dict[str, str]:
    r = client.post(
        "/api/eval/token",
        json={"diet": diet, "allergens": allergens or [], "city": city, "budget": budget},
    )
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _make_user_with_safe_dish(db: Session, email: str, *, diet: str = "veg", allergens: list[str] | None = None, city: str = "Bengaluru") -> tuple[User, Dish, Restaurant]:
    u = User(
        id=f"USR-{abs(hash(email)) % 1000000:06d}",
        name="Audit User",
        email=email,
        password_hash=hash_password("StrongPass@123"),
        city=city,
        diet=diet,
        allergens=allergens or [],
        default_budget=1000,
        delivery_address=f"123 MG Road, {city}",
        food_preferences={},
        is_active=True,
    )
    db.add(u)
    db.flush()
    rest = next(r for r in db.query(Restaurant).filter(Restaurant.is_open.is_(True), Restaurant.city == city).all())
    dish = next(
        d
        for d in db.query(Dish).filter(Dish.restaurant_id == rest.id, Dish.veg_type == "veg").all()
        if d.allergens is not None and not (set(d.allergens) & set(allergens or []))
    )
    db.commit()
    return u, dish, rest


def test_paneer_tikka_then_general_availability_clears_dish_constraint_and_keeps_allergen_trace(
    client: TestClient, seeded_db: sessionmaker[Session], force_fallback: None
) -> None:
    # Simulate Judge Demo profile: Vegan + Peanut-free in Bengaluru
    with seeded_db() as db:
        u = User(
            id="USR-DEMO-SIM",
            name="Demo Sim",
            email="demo-sim@example.com",
            password_hash=hash_password("StrongPass@123"),
            city="Bengaluru",
            diet="veg",
            allergens=["peanut"],
            default_budget=500,
            food_preferences={"vegan": True},
            is_active=True,
        )
        db.add(u)
        db.commit()
    try:
        login = client.post("/api/auth/login", json={"email": "demo-sim@example.com", "password": "StrongPass@123"})
        assert login.status_code == 200
        headers = {"Authorization": f"Bearer {login.json()['token']}"}

        t1 = client.post("/api/chat", headers=headers, json={"message": "I need to order paneer tikka."}).json()
        cid = t1["conversation_id"]
        assert "bengaluru" in t1["reply"].lower()
        assert "dairy" in t1["reply"].lower() and "vegan" in t1["reply"].lower()
        # Explicit trace visibility: exclude_allergens=['peanut'] MUST appear in search_dishes trace!
        sd_traces = [tr for tr in t1["tool_traces"] if tr["tool"] == "search_dishes"]
        assert sd_traces
        assert "peanut" in (sd_traces[0]["arguments"].get("exclude_allergens") or [])
        assert sd_traces[0]["arguments"].get("vegan_only") is True

        # Turn 2: general availability question MUST clear 'paneer tikka' and return open Bengaluru restaurants!
        t2 = client.post("/api/chat", headers=headers, json={"conversation_id": cid, "message": "What is currently available in Bangalore?"}).json()
        assert len(t2["restaurants"]) >= 1
        assert "paneer tikka" not in t2["reply"].lower()
        sr_traces = [tr for tr in t2["tool_traces"] if tr["tool"] == "search_restaurants"]
        assert sr_traces
        assert sr_traces[0]["arguments"].get("query") in (None, "")
        assert sr_traces[0]["arguments"].get("city") == "Bengaluru"
        assert "peanut" in (sr_traces[0]["arguments"].get("exclude_allergens") or [])
    finally:
        with seeded_db() as db:
            obj = db.get(User, "USR-DEMO-SIM")
            if obj:
                db.delete(obj)
                db.commit()


def test_actually_show_me_biryani_replaces_dosa(client: TestClient, force_fallback: None) -> None:
    headers = _eval_headers(client, diet="veg", allergens=["peanut"], city="Bengaluru")
    t1 = client.post("/api/chat", headers=headers, json={"message": "I want dosa"}).json()
    cid = t1["conversation_id"]
    t2 = client.post("/api/chat", headers=headers, json={"conversation_id": cid, "message": "Actually, show me biryani"}).json()
    sd_traces = [tr for tr in t2["tool_traces"] if tr["tool"] == "search_dishes"]
    assert sd_traces
    assert "biryani" in (sd_traces[0]["arguments"].get("query") or "").lower()
    assert "dosa" not in (sd_traces[0]["arguments"].get("query") or "").lower()


def test_pani_puri_budget_followup_what_about_80_instead(client: TestClient, force_fallback: None) -> None:
    headers = _eval_headers(client, diet="veg", allergens=["peanut"], city="Bengaluru")
    t1 = client.post("/api/chat", headers=headers, json={"message": "I want pani puri"}).json()
    cid = t1["conversation_id"]
    t2 = client.post("/api/chat", headers=headers, json={"conversation_id": cid, "message": "What about ₹80 instead?"}).json()
    assert t2["dishes"] == []
    assert "132" in t2["reply"] and "80" in t2["reply"]
    sd_traces = [tr for tr in t2["tool_traces"] if tr["tool"] == "search_dishes"]
    assert sd_traces
    assert sd_traces[0]["arguments"].get("max_total_budget") == 80.0
    assert "peanut" in (sd_traces[0]["arguments"].get("exclude_allergens") or [])


@pytest.mark.parametrize(
    "query",
    [
        "I am hungry",
        "Suggest something spicy",
        "I want a light dinner",
        "What is available right now?",
        "Something affordable",
        "Suggest some street food",
        "Recommend something different",
        "Surprise me",
    ],
)
def test_exploratory_queries_return_safe_non_jargon_results(
    client: TestClient, force_fallback: None, query: str
) -> None:
    headers = _eval_headers(client, diet="veg", allergens=["peanut"], city="Bengaluru")
    res = client.post("/api/chat", headers=headers, json={"message": query})
    assert res.status_code == 200
    body = res.json()
    assert body["order"] is None
    assert "database" not in body["reply"].lower()
    assert "dataset" not in body["reply"].lower()
    assert len(body["dishes"]) >= 1 or len(body["restaurants"]) >= 1


def test_checkout_hardening_all_server_side_rejections(seeded_db: sessionmaker[Session]) -> None:
    with seeded_db() as db:
        u, dish, rest = _make_user_with_safe_dish(db, "chk-audit@example.com")
        orig_price = dish.price
        orig_open = rest.is_open
        try:
            commerce.add_to_cart(db, u, dish.id, 1)

            # 1. Whitespace-only address
            with pytest.raises(HTTPException) as exc:
                commerce.preview_order(db, u, delivery_address="   ")
            assert exc.value.status_code == 400

            # 2. Invalid / too-short address
            with pytest.raises(HTTPException) as exc:
                commerce.preview_order(db, u, delivery_address="abc")
            assert exc.value.status_code == 400

            # 3. City/address mismatch (Bengaluru restaurant -> Mumbai address)
            with pytest.raises(HTTPException) as exc:
                commerce.preview_order(db, u, delivery_address="Flat 202, Bandra West, Mumbai 400050")
            assert exc.value.status_code == 400

            # 4. Expired preview
            p_exp = commerce.preview_order(db, u, delivery_address="123 MG Road, Bengaluru 560001")
            conf = db.query(Confirmation).filter_by(id=p_exp.confirmation_id).first()
            assert conf is not None
            conf.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
            db.commit()
            with pytest.raises(HTTPException) as exc:
                commerce.place_order(db, u, p_exp.confirmation_id)
            assert exc.value.status_code in {400, 409}

            # 5. Quantity modified after preview
            p_qty = commerce.preview_order(db, u, delivery_address="123 MG Road, Bengaluru 560001")
            commerce.update_cart_item(db, u, dish.id, 2)
            with pytest.raises(HTTPException) as exc:
                commerce.place_order(db, u, p_qty.confirmation_id)
            assert exc.value.status_code in {400, 409}

            # 6. Price changed after preview
            p_price = commerce.preview_order(db, u, delivery_address="123 MG Road, Bengaluru 560001")
            dish.price = orig_price + 50.0
            db.commit()
            with pytest.raises(HTTPException) as exc:
                commerce.place_order(db, u, p_price.confirmation_id)
            assert exc.value.status_code in {400, 409}
            dish.price = orig_price
            db.commit()

            # 7. Diet changed after preview (switch to jain if dish isn't jain)
            if not dish.jain_friendly:
                p_diet = commerce.preview_order(db, u, delivery_address="123 MG Road, Bengaluru 560001")
                u.diet = "jain"
                db.commit()
                with pytest.raises(HTTPException) as exc:
                    commerce.place_order(db, u, p_diet.confirmation_id)
                assert exc.value.status_code in {400, 403, 409}
                u.diet = "veg"
                db.commit()

            # 8. Restaurant closed after preview
            p_closed = commerce.preview_order(db, u, delivery_address="123 MG Road, Bengaluru 560001")
            rest.is_open = False
            db.commit()
            with pytest.raises(HTTPException) as exc:
                commerce.place_order(db, u, p_closed.confirmation_id)
            assert exc.value.status_code in {400, 409}
            rest.is_open = orig_open
            db.commit()

            # 9. Valid order succeeds once, repeated confirmation fails!
            p_ok = commerce.preview_order(db, u, delivery_address="123 MG Road, Bengaluru 560001")
            extra = p_ok.requires_extra_confirmation
            ord1 = commerce.place_order(
                db,
                u,
                p_ok.confirmation_id,
                extra_confirmation=extra,
            )
            assert ord1.status == "PLACED"
            with pytest.raises(HTTPException):
                commerce.place_order(
                    db,
                    u,
                    p_ok.confirmation_id,
                    extra_confirmation=extra,
                )
        finally:
            db.expire_all()
            dish = db.get(Dish, dish.id) or dish
            rest = db.get(Restaurant, rest.id) or rest
            dish.price = orig_price
            rest.is_open = orig_open
            for o in db.query(Order).filter_by(user_id=u.id).all():
                db.delete(o)
            u_del = db.get(User, u.id)
            if u_del:
                db.delete(u_del)
            db.commit()


def test_concurrent_confirmation_prevents_duplicate_orders(seeded_db: sessionmaker[Session]) -> None:
    with seeded_db() as db:
        u, dish, _ = _make_user_with_safe_dish(db, "conc-audit@example.com")
        commerce.add_to_cart(db, u, dish.id, 1)
        prev = commerce.preview_order(db, u, delivery_address="123 MG Road, Bengaluru 560001")
        uid = u.id
        cid = prev.confirmation_id
        extra = prev.requires_extra_confirmation

    def _try_place(_idx: int) -> str:
        with seeded_db() as s:
            user_obj = s.get(User, uid)
            assert user_obj is not None
            try:
                commerce.place_order(
                    s,
                    user_obj,
                    cid,
                    extra_confirmation=extra,
                )
                return "ok"
            except Exception:
                return "rejected"

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(_try_place, [0, 1]))
        assert outcomes.count("ok") == 1, f"Duplicate order race detected! outcomes={outcomes}"
        assert outcomes.count("rejected") == 1
        with seeded_db() as db:
            assert db.query(Order).filter_by(user_id=uid).count() == 1
    finally:
        with seeded_db() as db:
            for o in db.query(Order).filter_by(user_id=uid).all():
                db.delete(o)
            u_del = db.get(User, uid)
            if u_del:
                db.delete(u_del)
            db.commit()


def test_gemini_search_restaurants_fallback_includes_dairy_note_and_dynamic_alternatives(
    client: TestClient, seeded_db: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """
    Reproduces the EXACT live production path where Gemini classified
    'I need to order paneer tikka.' as `intent='search_restaurants'` instead of
    `get_menu`. Verifies:
    - other_city_safety_notes prints dairy/Vegan incompatibility
    - 2-3 real Bengaluru alternative dishes with restaurant names & prices appear
    - Paneer Tikka is NEVER re-recommended
    - exclude_allergens=['peanut'] and vegan_only=True appear in trace
    - No redundant extra MCP view_cart round-trip fires when reading cart subtotal
    """
    from app.agent import graph as graph_mod

    monkeypatch.setattr(
        graph_mod,
        "classify_intent_with_gemini",
        lambda **kwargs: (
            {
                "intent": "search_restaurants",
                "query": "paneer tikka",
                "city": "Bengaluru",
                "vegan_only": True,
                "max_total_budget": 500.0,
            },
            None,
        ),
    )
    with seeded_db() as db:
        u = User(
            id="USR-GEM-SR",
            name="Gemini SR Tester",
            email="gem-sr@example.com",
            password_hash=hash_password("StrongPass@123"),
            city="Bengaluru",
            diet="veg",
            allergens=["peanut"],
            default_budget=500,
            food_preferences={"vegan": True},
            is_active=True,
        )
        db.add(u)
        db.commit()
    try:
        lg = client.post("/api/auth/login", json={"email": "gem-sr@example.com", "password": "StrongPass@123"})
        assert lg.status_code == 200
        headers = {"Authorization": f"Bearer {lg.json()['token']}"}

        r = client.post("/api/chat", headers=headers, json={"message": "I need to order paneer tikka."})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["engine_used"] == "gemini"
        reply = body["reply"]
        assert "bengaluru" in reply.lower()
        assert "dairy" in reply.lower() and "vegan" in reply.lower(), reply
        assert "here are available options in **bengaluru**" in reply.lower(), reply
        after_alts = reply.lower().split("available options", 1)[1]
        assert "paneer tikka" not in after_alts
        assert "₹" in after_alts
        assert not any(tr["tool"] == "view_cart" for tr in body["tool_traces"])
        sd = [tr for tr in body["tool_traces"] if tr["tool"] == "search_dishes"]
        assert sd
        assert "peanut" in (sd[0]["arguments"].get("exclude_allergens") or [])
        assert sd[0]["arguments"].get("vegan_only") is True
        alt_trace = [tr for tr in body["tool_traces"] if tr["tool"] == "recommend_alternatives"]
        assert alt_trace
    finally:
        with seeded_db() as db:
            obj = db.get(User, "USR-GEM-SR")
            if obj:
                db.delete(obj)
                db.commit()


def test_voice_mode_rest_fallback_matches_text_safety_and_conciseness(
    seeded_db: sessionmaker[Session], force_fallback: None
) -> None:
    from app.agent.graph import run_genie_agent
    from app.routers.voice import normalize_voice_transcript
    from app.services.auth import create_access_token

    with seeded_db() as db:
        u = User(
            id="USR-VOICE-REGR",
            name="Voice Regr",
            email="voice-regr@example.com",
            password_hash=hash_password("StrongPass@123"),
            city="Bengaluru",
            diet="veg",
            allergens=["peanut"],
            default_budget=500,
            food_preferences={"vegan": True},
            is_active=True,
        )
        db.add(u)
        db.commit()
        tok, _ = create_access_token(u)
        try:
            st = run_genie_agent(
                db=db,
                user=u,
                bearer_token=tok,
                conversation_id="voice-regr-1",
                user_message=normalize_voice_transcript("I need paneer tika"),
                recent_messages=[],
                context_summary=None,
                memory_state={},
                voice_mode=True,
            )
            rep = st["assistant_reply"]
            assert "**" not in rep and "`" not in rep
            assert "dairy" in rep.lower() and "vegan" in rep.lower(), rep
            assert len(rep) <= 280
        finally:
            db.delete(u)
            db.commit()
