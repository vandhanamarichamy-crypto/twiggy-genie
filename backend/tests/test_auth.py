"""
Phase 3 pytest suite: authentication, JWT expiry/revocation, profile updates,
strict cross-user isolation, and mandatory `POST /api/eval/token`.
"""

from __future__ import annotations

from collections.abc import Generator
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings
from app.database import Base, get_db
from app.main import app
from app.models import Cart, User
from app.services import auth as auth_service
from app.services.auth import (
    clear_rate_limits,
    clear_revoked_tokens,
    create_access_token,
    get_user_from_bearer_token,
    verify_password,
)


@pytest.fixture()
def test_db(tmp_path: Path) -> Generator[sessionmaker[Session], None, None]:
    """Provide an isolated temporary SQLite DB with foreign keys enabled."""
    db_file = tmp_path / "test_twiggy_auth.db"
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
    testing_session = sessionmaker(
        bind=test_engine,
        autocommit=False,
        autoflush=False,
        expire_on_commit=False,
    )

    def _override_get_db() -> Generator[Session, None, None]:
        db = testing_session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    clear_revoked_tokens()
    clear_rate_limits()
    try:
        yield testing_session
    finally:
        clear_revoked_tokens()
        clear_rate_limits()
        app.dependency_overrides.clear()
        Base.metadata.drop_all(bind=test_engine)
        test_engine.dispose()


_LAST_SENT_OTPS: dict[str, str] = {}


@pytest.fixture(autouse=True)
def _mock_email_sender(monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    _LAST_SENT_OTPS.clear()

    def _capture(*, to_email: str, otp_code: str, purpose: str = "email_verify") -> None:
        _LAST_SENT_OTPS[to_email.strip().lower()] = otp_code

    monkeypatch.setattr(auth_service, "send_otp_email", _capture)
    return _LAST_SENT_OTPS


@pytest.fixture()
def client(test_db: sessionmaker[Session]) -> Generator[TestClient, None, None]:
    with TestClient(app) as test_client:
        yield test_client


def _signup_user(
    client: TestClient,
    email: str = "aarav@example.com",
    password: str = "StrongPass123!",
    name: str = "Aarav",
    city: str = "Bengaluru",
    diet: str = "veg",
    allergens: list[str] | None = None,
    default_budget: float | None = 500,
):
    """Run the real signup -> OTP verification flow (returns verified 200 TokenResponse)."""
    r_su = client.post(
        "/api/auth/signup",
        json={
            "name": name,
            "email": email,
            "password": password,
            "city": city,
            "diet": diet,
            "allergens": allergens or ["peanut"],
            "default_budget": default_budget,
        },
    )
    if r_su.status_code != 202:
        return r_su
    otp_code = _LAST_SENT_OTPS[email.strip().lower()]
    return client.post(
        "/api/auth/verify-email",
        json={"email": email, "otp": otp_code},
    )


def test_health_endpoints_preserved(client: TestClient) -> None:
    r_home = client.get("/")
    r_health = client.get("/health")
    assert r_home.status_code == 200
    assert r_home.json()["status"] == "Backend is running"
    assert r_health.status_code == 200
    assert r_health.json()["status"] == "healthy"


def test_signup_hashes_password_and_creates_cart(
    client: TestClient, test_db: sessionmaker[Session]
) -> None:
    res = _signup_user(
        client,
        email="Priya@Example.com",
        password="MySecretPassword9!",
        diet="Vegetarian",
        allergens=["Peanuts", "tree nuts"],
        city="Bangalore",
    )
    assert res.status_code == 200
    body = res.json()
    assert body["token"]
    assert body["token_type"] == "bearer"
    assert body["expires_in"] > 0

    user_json = body["user"]
    assert user_json["email"] == "priya@example.com"
    assert user_json["diet"] == "veg"
    assert user_json["allergens"] == ["peanut", "tree_nut"]
    assert user_json["city"] == "Bengaluru"
    assert user_json["is_eval_user"] is False
    assert "password_hash" not in user_json

    with test_db() as db:
        db_user = db.get(User, user_json["id"])
        assert db_user is not None
        assert db_user.password_hash != "MySecretPassword9!"
        assert verify_password("MySecretPassword9!", db_user.password_hash)
        assert db.query(Cart).filter_by(user_id=db_user.id).count() == 1


def test_signup_duplicate_email_is_non_enumerating(client: TestClient) -> None:
    assert _signup_user(client, email="dup@example.com").status_code == 200
    dup = client.post(
        "/api/auth/signup",
        json={"email": "DUP@example.com", "password": "StrongPassword123!"},
    )
    # Generic 202 prevents leaking whether an email is already registered.
    assert dup.status_code == 202
    assert "token" not in dup.json()


@pytest.mark.parametrize(
    "payload_override",
    [
        {"password": "short"},
        {"diet": "keto"},
        {"allergens": ["strawberry"]},
        {"city": "Atlantis"},
        {"default_budget": -50},
    ],
)
def test_signup_validation_rejects_bad_inputs(
    client: TestClient, payload_override: dict
) -> None:
    payload = {
        "name": "Tester",
        "email": "val@example.com",
        "password": "StrongPassword1!",
        "city": "Bengaluru",
        "diet": "veg",
        "allergens": [],
        "default_budget": 300,
    }
    payload.update(payload_override)
    res = client.post("/api/auth/signup", json=payload)
    assert res.status_code == 422


def test_login_success_and_invalid_credentials(client: TestClient) -> None:
    assert _signup_user(client, email="meera@example.com", password="CorrectPassword!1").status_code == 200

    ok = client.post(
        "/api/auth/login",
        json={"email": "MEERA@example.com", "password": "CorrectPassword!1"},
    )
    assert ok.status_code == 200
    assert ok.json()["token"]

    wrong_pw = client.post(
        "/api/auth/login",
        json={"email": "meera@example.com", "password": "WrongPassword!1"},
    )
    assert wrong_pw.status_code == 401

    unknown = client.post(
        "/api/auth/login",
        json={"email": "nobody@example.com", "password": "CorrectPassword!1"},
    )
    assert unknown.status_code == 401


def test_logout_revokes_token(client: TestClient) -> None:
    signup = _signup_user(client, email="logout@example.com")
    token = signup.json()["token"]
    headers = {"Authorization": f"Bearer {token}"}

    assert client.get("/api/profile", headers=headers).status_code == 200

    out = client.post("/api/auth/logout", headers=headers)
    assert out.status_code == 200

    after = client.get("/api/profile", headers=headers)
    assert after.status_code == 401
    assert "revoked" in after.json()["detail"].lower()


def test_missing_invalid_tampered_and_expired_tokens(
    client: TestClient, test_db: sessionmaker[Session]
) -> None:
    # Missing token
    assert client.get("/api/profile").status_code == 401

    # Garbage token
    assert (
        client.get("/api/profile", headers={"Authorization": "Bearer not-a-jwt"}).status_code
        == 401
    )

    signup = _signup_user(client, email="jwtcheck@example.com")
    valid_token = signup.json()["token"]
    user_id = signup.json()["user"]["id"]

    # Tampered signature
    tampered = valid_token[:-4] + ("AAAA" if not valid_token.endswith("AAAA") else "BBBB")
    assert (
        client.get("/api/profile", headers={"Authorization": f"Bearer {tampered}"}).status_code
        == 401
    )

    # Signed with wrong secret
    wrong_secret_tok = jwt.encode(
        {
            "sub": user_id,
            "jti": "fake-jti",
            "type": "access",
            "iat": int(datetime.now(timezone.utc).timestamp()),
            "exp": int((datetime.now(timezone.utc) + timedelta(minutes=30)).timestamp()),
        },
        "completely-different-secret-value-1234567890",
        algorithm=settings.jwt_algorithm,
    )
    assert (
        client.get(
            "/api/profile", headers={"Authorization": f"Bearer {wrong_secret_tok}"}
        ).status_code
        == 401
    )

    # Expired token
    with test_db() as db:
        user = db.get(User, user_id)
        assert user is not None
        expired_token, _ = create_access_token(user, expires_minutes=-5)

    exp_res = client.get(
        "/api/profile", headers={"Authorization": f"Bearer {expired_token}"}
    )
    assert exp_res.status_code == 401
    assert "expired" in exp_res.json()["detail"].lower()


def test_profile_update_and_forbidden_fields(client: TestClient) -> None:
    signup = _signup_user(client, email="update@example.com", diet="veg", city="Bengaluru")
    token = signup.json()["token"]
    headers = {"Authorization": f"Bearer {token}"}

    patch_res = client.patch(
        "/api/profile",
        headers=headers,
        json={
            "name": "Aarav Sharma",
            "delivery_address": "12 MG Road",
            "city": "Mumbai",
            "diet": "eggetarian",
            "allergens": ["dairy", "soy"],
            "default_budget": 750,
            "food_preferences": {"spice": "high", "cuisine": "South Indian"},
        },
    )
    assert patch_res.status_code == 200
    prof = patch_res.json()
    assert prof["name"] == "Aarav Sharma"
    assert prof["delivery_address"] == "12 MG Road"
    assert prof["city"] == "Mumbai"
    assert prof["diet"] == "egg"
    assert prof["allergens"] == ["dairy", "soy"]
    assert prof["default_budget"] == 750
    assert prof["food_preferences"] == {"spice": "high", "cuisine": "South Indian"}

    # Extra protected field (e.g., email or is_eval_user) must be rejected
    bad_patch = client.patch(
        "/api/profile",
        headers=headers,
        json={"is_eval_user": True},
    )
    assert bad_patch.status_code == 422

    # Half-coordinate update must fail cleanly
    bad_coords = client.patch(
        "/api/profile",
        headers=headers,
        json={"lat": 19.07},
    )
    assert bad_coords.status_code == 422


def test_cross_user_isolation(client: TestClient) -> None:
    user_a = _signup_user(
        client, email="alice@example.com", name="Alice", diet="jain", city="Delhi"
    ).json()
    user_b = _signup_user(
        client, email="bob@example.com", name="Bob", diet="nonveg", city="Pune"
    ).json()

    headers_a = {"Authorization": f"Bearer {user_a['token']}"}
    headers_b = {"Authorization": f"Bearer {user_b['token']}"}

    # Alice can access her own profile by ID
    own = client.get(f"/api/profile/{user_a['user']['id']}", headers=headers_a)
    assert own.status_code == 200
    assert own.json()["email"] == "alice@example.com"

    # Alice CANNOT access Bob's profile by ID
    forbidden = client.get(f"/api/profile/{user_b['user']['id']}", headers=headers_a)
    assert forbidden.status_code == 403

    # Alice updating her profile never affects Bob
    client.put(
        "/api/profile",
        headers=headers_a,
        json={"city": "Chennai", "diet": "veg", "default_budget": 200},
    )
    bob_prof = client.get("/api/profile", headers=headers_b).json()
    assert bob_prof["city"] == "Pune"
    assert bob_prof["diet"] == "nonveg"
    assert bob_prof["default_budget"] == 500


@pytest.mark.parametrize(
    "diet_input,expected_diet,allergens,expected_allergens,city,budget",
    [
        ("veg", "veg", ["peanut"], ["peanut"], "Bengaluru", 500),
        ("jain", "jain", ["gluten"], ["gluten"], "Mumbai", 350),
        ("eggetarian", "egg", ["dairy"], ["dairy"], "Delhi", 400),
        ("egg", "egg", [], [], "Hyderabad", 300),
        ("nonveg", "nonveg", ["shellfish", "tree nuts"], ["shellfish", "tree_nut"], "Chennai", 600),
    ],
)
def test_eval_token_creates_isolated_mcp_compatible_user(
    client: TestClient,
    test_db: sessionmaker[Session],
    diet_input: str,
    expected_diet: str,
    allergens: list[str],
    expected_allergens: list[str],
    city: str,
    budget: float,
) -> None:
    res = client.post(
        "/api/eval/token",
        json={
            "diet": diet_input,
            "allergens": allergens,
            "city": city,
            "budget": budget,
        },
    )
    assert res.status_code == 201
    body = res.json()
    assert isinstance(body["token"], str) and len(body["token"]) > 20
    assert body["profile"]["diet"] == expected_diet
    assert body["profile"]["allergens"] == expected_allergens
    assert body["profile"]["city"] == city
    assert body["profile"]["default_budget"] == budget
    assert body["profile"]["is_eval_user"] is True

    # Token works on authenticated REST endpoints
    prof_res = client.get(
        "/api/profile", headers={"Authorization": f"Bearer {body['token']}"}
    )
    assert prof_res.status_code == 200
    assert prof_res.json()["id"] == body["user_id"]

    # Token works through the shared helper that Phase 5 MCP `/mcp` will call
    with test_db() as db:
        mcp_user = get_user_from_bearer_token(body["token"], db)
        assert mcp_user.id == body["user_id"]
        assert mcp_user.diet == expected_diet
        assert mcp_user.is_eval_user is True


def test_eval_token_creates_fresh_user_every_call(client: TestClient) -> None:
    payload = {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}
    first = client.post("/api/eval/token", json=payload).json()
    second = client.post("/api/eval/token", json=payload).json()

    assert first["user_id"] != second["user_id"]
    assert first["token"] != second["token"]
    assert first["profile"]["email"] != second["profile"]["email"]


def test_eval_token_rejects_invalid_profile(client: TestClient) -> None:
    bad = client.post(
        "/api/eval/token",
        json={"diet": "vegan_ultra", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500},
    )
    assert bad.status_code == 422

    bad_budget = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": -1},
    )
    assert bad_budget.status_code == 422


def test_missing_jwt_secret_fails_closed(
    test_db: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    from dataclasses import replace
    from app.services import auth as auth_service

    monkeypatch.setattr(auth_service, "settings", replace(settings, jwt_secret_key=""))
    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY"):
        auth_service._get_jwt_secret()
