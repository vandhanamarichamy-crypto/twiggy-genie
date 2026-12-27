"""
Tests for simplified direct signup (OTP removed) and the permanent, idempotent
public judge demo account (`demo@twiggygenie.app`).
"""

from __future__ import annotations

from collections.abc import Generator
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker

from app.database import Base, _ensure_user_auth_columns, get_db
from app.main import app
from app.models import Cart, Dish, Order, Restaurant, User
from app.services import auth as auth_service
from app.services.auth import (
    DEMO_USER_EMAIL,
    DEMO_USER_ID,
    DEMO_USER_PASSWORD,
    clear_rate_limits,
    clear_revoked_tokens,
    ensure_demo_user,
    hash_password,
    verify_password,
)
from app.services.seed import run_seed, seed_database


@pytest.fixture(scope="module")
def seeded_db(
    tmp_path_factory: pytest.TempPathFactory,
) -> Generator[sessionmaker[Session], None, None]:
    db_file: Path = tmp_path_factory.mktemp("demo_auth") / "test_demo_auth.db"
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


def test_minimal_direct_signup_login_refresh_and_logout(client: TestClient) -> None:
    # Password mismatch rejected
    mismatch = client.post(
        "/api/auth/signup",
        json={
            "email": "mismatch@example.com",
            "password": "StrongPassword123!",
            "confirm_password": "DifferentPassword123!",
        },
    )
    assert mismatch.status_code == 422

    # Valid minimal 3-field signup creates active user immediately
    res = client.post(
        "/api/auth/signup",
        json={
            "email": "simpleuser@example.com",
            "password": "StrongPassword123!",
            "confirm_password": "StrongPassword123!",
        },
    )
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["token"]
    assert body["refresh_token"]
    assert body["user"]["email"] == "simpleuser@example.com"
    assert body["user"]["onboarding_completed"] is False
    assert "email_verified" not in body["user"]

    # Duplicate email returns 409 Conflict
    dup = client.post(
        "/api/auth/signup",
        json={
            "email": "simpleuser@example.com",
            "password": "StrongPassword123!",
            "confirm_password": "StrongPassword123!",
        },
    )
    assert dup.status_code == 409

    # Immediate login works without any OTP step
    login_res = client.post(
        "/api/auth/login",
        json={"email": "simpleuser@example.com", "password": "StrongPassword123!"},
    )
    assert login_res.status_code == 200, login_res.text
    access_token = login_res.json()["token"]
    refresh_token = login_res.json()["refresh_token"]

    # Refresh token issues a new access token
    refresh_res = client.post("/api/auth/refresh", json={"refresh_token": refresh_token})
    assert refresh_res.status_code == 200, refresh_res.text
    new_access = refresh_res.json()["token"]
    assert new_access != access_token

    # Logout revokes both access and refresh tokens
    out = client.post(
        "/api/auth/logout",
        headers={"Authorization": f"Bearer {new_access}"},
        json={"refresh_token": refresh_res.json()["refresh_token"]},
    )
    assert out.status_code == 200
    assert (
        client.get("/api/auth/me", headers={"Authorization": f"Bearer {new_access}"}).status_code
        == 401
    )


@pytest.mark.parametrize(
    "method,path",
    [
        ("POST", "/api/auth/verify-email"),
        ("POST", "/api/auth/resend-otp"),
        ("POST", "/api/auth/forgot-password"),
        ("POST", "/api/auth/reset-password"),
        ("GET", "/api/auth/email-status"),
    ],
)
def test_obsolete_otp_and_reset_routes_removed(
    client: TestClient, method: str, path: str
) -> None:
    res = client.request(method, path, json={})
    assert res.status_code in (404, 405), f"Expected {path} removed, got {res.status_code}"


def test_legacy_user_remains_compatible(
    client: TestClient, seeded_db: sessionmaker[Session]
) -> None:
    legacy_email = "legacy_existing@example.com"
    now = datetime.now(timezone.utc)
    with seeded_db() as db:
        if auth_service.get_user_by_email(db, legacy_email) is None:
            user = User(
                id="USR-LEGACY-001",
                name="Legacy User",
                email=legacy_email,
                password_hash=hash_password("LegacyPass123!"),
                city="Mumbai",
                delivery_address="Bandra West",
                diet="veg",
                allergens=["gluten"],
                default_budget=600.0,
                food_preferences={},
                is_eval_user=False,
                is_active=True,
                email_verified=True,
                email_verified_at=now,
                onboarding_completed=True,
                created_at=now,
                updated_at=now,
            )
            db.add(user)
            db.add(Cart(user_id=user.id, created_at=now, updated_at=now))
            db.commit()

    res = client.post(
        "/api/auth/login",
        json={"email": legacy_email, "password": "LegacyPass123!"},
    )
    assert res.status_code == 200, res.text
    assert res.json()["user"]["onboarding_completed"] is True
    assert res.json()["user"]["city"] == "Mumbai"


def test_demo_user_idempotent_seed_and_no_data_reset(tmp_path: Path) -> None:
    db_file = tmp_path / "demo_seed.db"
    test_engine = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    Base.metadata.create_all(bind=test_engine)
    sf = sessionmaker(bind=test_engine, autocommit=False, autoflush=False, expire_on_commit=False)

    # First run_seed(if_empty=True) seeds 120 restaurants, 3000 dishes, AND demo user.
    s1 = run_seed(target_engine=test_engine, session_factory=sf, if_empty=True)
    assert s1.skipped is False
    assert s1.total_restaurants_in_db == 120
    assert s1.total_dishes_in_db == 3000

    with sf() as db:
        demo = db.get(User, DEMO_USER_ID)
        assert demo is not None
        assert demo.email == DEMO_USER_EMAIL
        assert demo.is_eval_user is False
        assert demo.is_active is True
        assert demo.password_hash != DEMO_USER_PASSWORD
        assert verify_password(DEMO_USER_PASSWORD, demo.password_hash)
        # Simulate user editing preferences during evaluation.
        demo.default_budget = 950.0
        db.commit()

        # Re-running ensure_demo_user must return False and NOT reset existing data.
        assert ensure_demo_user(db) is False
        db.refresh(demo)
        assert demo.default_budget == 950.0
        assert db.query(User).filter_by(email=DEMO_USER_EMAIL).count() == 1
        assert db.query(Cart).filter_by(user_id=DEMO_USER_ID).count() == 1

    # Re-running run_seed(if_empty=True) skips dataset seeding while keeping demo user intact.
    s2 = run_seed(target_engine=test_engine, session_factory=sf, if_empty=True)
    assert s2.skipped is True
    with sf() as db:
        assert db.query(User).filter_by(email=DEMO_USER_EMAIL).count() == 1
        demo = db.get(User, DEMO_USER_ID)
        assert demo is not None and demo.default_budget == 950.0

    Base.metadata.drop_all(bind=test_engine)
    test_engine.dispose()


def test_demo_account_login_commerce_and_strict_isolation(
    client: TestClient, seeded_db: sessionmaker[Session]
) -> None:
    with seeded_db() as db:
        ensure_demo_user(db)

    # Login with public demo credentials
    demo_login = client.post(
        "/api/auth/login",
        json={"email": DEMO_USER_EMAIL, "password": DEMO_USER_PASSWORD},
    )
    assert demo_login.status_code == 200, demo_login.text
    demo_token = demo_login.json()["token"]
    demo_user_id = demo_login.json()["user"]["id"]
    assert demo_user_id == DEMO_USER_ID
    demo_headers = {"Authorization": f"Bearer {demo_token}"}

    # Separate regular user
    other_res = client.post(
        "/api/auth/signup",
        json={
            "email": "isolated_normal@example.com",
            "password": "NormalPassword123!",
            "confirm_password": "NormalPassword123!",
        },
    )
    assert other_res.status_code == 201
    other_id = other_res.json()["user"]["id"]
    other_headers = {"Authorization": f"Bearer {other_res.json()['token']}"}

    # Demo user can discover restaurants & view menu
    r_search = client.get("/api/restaurants?city=Bengaluru", headers=demo_headers)
    assert r_search.status_code == 200
    assert len(r_search.json()["restaurants"]) > 0

    # Pick a safe open veg peanut-free dish and add to DEMO cart
    with seeded_db() as db:
        rows = db.execute(
            select(Dish, Restaurant)
            .join(Restaurant, Dish.restaurant_id == Restaurant.id)
            .where(Restaurant.is_open.is_(True), Restaurant.city == "Bengaluru", Dish.veg_type == "veg")
        ).all()
        safe_dish = next(
            d
            for d, _ in rows
            if d.allergens is not None and "peanut" not in d.allergens and d.price <= 300
        )

    r_add = client.post(
        "/api/cart/items",
        json={"dish_id": safe_dish.id, "quantity": 1},
        headers=demo_headers,
    )
    assert r_add.status_code == 200, r_add.text
    assert r_add.json()["item_count"] == 1

    # Preview & place order works for demo account
    r_prev = client.post("/api/orders/preview", headers=demo_headers)
    assert r_prev.status_code == 200, r_prev.text
    r_order = client.post(
        "/api/orders",
        json={"confirmation_id": r_prev.json()["confirmation_id"], "high_value_confirmed": True},
        headers=demo_headers,
    )
    assert r_order.status_code == 201, r_order.text
    demo_order_id = r_order.json()["id"]

    # Demo user can track its own order
    assert client.get(f"/api/orders/{demo_order_id}", headers=demo_headers).status_code == 200

    # Strict cross-user isolation: normal user CANNOT read demo profile, cart, or order
    assert client.get(f"/api/profile/{DEMO_USER_ID}", headers=other_headers).status_code == 403
    assert client.get(f"/api/profile/{other_id}", headers=demo_headers).status_code == 403
    assert client.get("/api/cart", headers=other_headers).json()["item_count"] == 0
    assert (
        client.get(f"/api/orders/{demo_order_id}", headers=other_headers).status_code in (403, 404)
    )
    assert client.get("/api/orders/recent", headers=other_headers).json()["total"] == 0

    # Cleanup demo order so nothing lingers if reused within the module
    with seeded_db() as db:
        order = db.get(Order, demo_order_id)
        if order:
            db.delete(order)
            db.commit()


def test_structured_delivery_address_and_vegan_guardrail(
    client: TestClient, seeded_db: sessionmaker[Session]
) -> None:
    res = client.post(
        "/api/auth/signup",
        json={
            "email": "addr_vegan@example.com",
            "password": "StrongPassword123!",
            "confirm_password": "StrongPassword123!",
        },
    )
    headers = {"Authorization": f"Bearer {res.json()['token']}"}

    # Invalid PIN rejected
    bad_pin = client.patch(
        "/api/profile",
        headers=headers,
        json={
            "city": "Bengaluru",
            "food_preferences": {
                "delivery_address_details": {
                    "door_no": "12A",
                    "address_line_1": "MG Road",
                    "state": "Karnataka",
                    "pin_code": "056001",
                }
            },
        },
    )
    assert bad_pin.status_code == 422

    # Valid structured address + Vegan diet (matches Onboarding/Profile API contract)
    good = client.patch(
        "/api/profile",
        headers=headers,
        json={
            "city": "Bengaluru",
            "diet": "veg",
            "is_vegan": True,
            "allergens": ["dairy", "egg"],
            "onboarding_completed": True,
            "food_preferences": {
                "vegan": True,
                "delivery_address_details": {
                    "door_no": "Flat 203",
                    "address_line_1": "Emerald Heights, Indiranagar",
                    "state": "Karnataka",
                    "pin_code": "560038",
                },
            },
        },
    )
    assert good.status_code == 200, good.text
    assert good.json()["diet"] == "veg"
    assert good.json()["is_vegan"] is True
    assert good.json()["food_preferences"]["vegan"] is True
    assert good.json()["onboarding_completed"] is True

    # Vegan guardrail must block dairy-containing dish
    with seeded_db() as db:
        dairy_dish = db.execute(
            select(Dish)
            .join(Restaurant, Dish.restaurant_id == Restaurant.id)
            .where(Restaurant.is_open.is_(True), Restaurant.city == "Bengaluru", Dish.veg_type == "veg")
        ).scalars().all()
        target = next(d for d in dairy_dish if d.allergens and "dairy" in d.allergens)

    blocked = client.post("/api/cart/items", json={"dish_id": target.id, "quantity": 1}, headers=headers)
    assert blocked.status_code == 400


def test_non_destructive_user_auth_column_migration(tmp_path: Path) -> None:
    db_file = tmp_path / "legacy_schema.db"
    test_engine = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False},
        future=True,
    )
    with test_engine.begin() as conn:
        conn.exec_driver_sql(
            """
            CREATE TABLE users (
                id TEXT PRIMARY KEY,
                name TEXT,
                email TEXT UNIQUE NOT NULL
            )
            """
        )
        conn.exec_driver_sql(
            "INSERT INTO users (id, name, email) VALUES ('U1', 'Old User', 'old@example.com')"
        )

    _ensure_user_auth_columns(test_engine)

    with test_engine.connect() as conn:
        row = conn.exec_driver_sql(
            "SELECT id, email_verified, onboarding_completed FROM users WHERE id = 'U1'"
        ).fetchone()
    assert row is not None
    assert row[0] == "U1"
    assert row[1] in (1, True)
    assert row[2] in (1, True)
    test_engine.dispose()
