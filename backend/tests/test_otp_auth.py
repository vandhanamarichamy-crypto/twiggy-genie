"""
Comprehensive tests for simplified signup, real email OTP verification
(with mocked email provider ONLY in tests), password reset, refresh tokens,
existing-user compatibility, non-destructive migration, Vegan guardrails,
and onboarding skip/save behavior.
"""

from __future__ import annotations

from collections.abc import Generator
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select, text
from sqlalchemy.orm import Session, sessionmaker

from app.database import Base, _ensure_user_auth_columns, get_db
from app.main import app
from app.models import Cart, Dish, EmailOTP, Restaurant, User
from app.services import auth as auth_service
from app.services.auth import (
    clear_rate_limits,
    clear_revoked_tokens,
    hash_password,
)
from app.guardrails.food_safety import validate_dish_for_user


@pytest.fixture()
def test_db(tmp_path: Path) -> Generator[sessionmaker[Session], None, None]:
    db_file = tmp_path / "test_otp_auth.db"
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
        bind=test_engine, autocommit=False, autoflush=False, expire_on_commit=False
    )

    def _override_get_db() -> Generator[Session, None, None]:
        db = session_factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    clear_revoked_tokens()
    clear_rate_limits()
    try:
        yield session_factory
    finally:
        clear_revoked_tokens()
        clear_rate_limits()
        app.dependency_overrides.clear()
        Base.metadata.drop_all(bind=test_engine)
        test_engine.dispose()


@pytest.fixture()
def sent_emails(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, str]]:
    """Capture outbound OTP emails strictly inside tests (never used in production)."""
    captured: list[dict[str, str]] = []

    def _mock_send(*, to_email: str, otp_code: str, purpose: str = "email_verify") -> None:
        captured.append({"to_email": to_email, "otp_code": otp_code, "purpose": purpose})

    monkeypatch.setattr(auth_service, "send_otp_email", _mock_send)
    return captured


@pytest.fixture()
def client(test_db: sessionmaker[Session]) -> Generator[TestClient, None, None]:
    with TestClient(app) as c:
        yield c


def test_unconfigured_email_provider_fails_honestly_with_503(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import email as email_mod
    from dataclasses import replace

    monkeypatch.setattr(
        email_mod,
        "settings",
        replace(email_mod.settings, resend_api_key="", email_from="", smtp_host=""),
    )
    status_res = client.get("/api/auth/email-status")
    assert status_res.status_code == 200
    assert status_res.json()["configured"] is False

    r = client.post(
        "/api/auth/signup",
        json={
            "email": "noemail@example.com",
            "password": "StrongPassword123!",
            "confirm_password": "StrongPassword123!",
        },
    )
    assert r.status_code == 503
    assert "not configured" in r.json()["detail"].lower()


def test_minimal_signup_validation_rejects_mismatch_and_short_password(
    client: TestClient, sent_emails: list[dict[str, str]]
) -> None:
    r_mismatch = client.post(
        "/api/auth/signup",
        json={
            "email": "u@example.com",
            "password": "StrongPassword123!",
            "confirm_password": "DifferentPassword123!",
        },
    )
    assert r_mismatch.status_code == 422

    r_short = client.post(
        "/api/auth/signup",
        json={"email": "u@example.com", "password": "short", "confirm_password": "short"},
    )
    assert r_short.status_code == 422
    assert len(sent_emails) == 0


def test_full_otp_signup_verify_refresh_and_reuse_prevention(
    client: TestClient, test_db: sessionmaker[Session], sent_emails: list[dict[str, str]]
) -> None:
    # 1. Minimal signup sends 6-digit OTP and returns NO JWT token!
    r_su = client.post(
        "/api/auth/signup",
        json={
            "email": "NewUser@Example.com",
            "password": "StrongPassword123!",
            "confirm_password": "StrongPassword123!",
        },
    )
    assert r_su.status_code == 202, r_su.text
    su_body = r_su.json()
    assert "token" not in su_body
    assert su_body["requires_verification"] is True
    assert len(sent_emails) == 1
    otp_code = sent_emails[0]["otp_code"]
    assert len(otp_code) == 6 and otp_code.isdigit()
    # OTP must NOT appear in API response
    assert otp_code not in r_su.text

    # 2. OTP stored hashed in DB — NEVER plaintext!
    with test_db() as db:
        otp_row = db.scalar(select(EmailOTP).where(EmailOTP.email == "newuser@example.com"))
        assert otp_row is not None
        assert otp_row.otp_hash != otp_code
        assert len(otp_row.otp_hash) == 64

    # 3. Unverified user CANNOT log in (returns 403 EMAIL_NOT_VERIFIED after password check)
    r_login_blocked = client.post(
        "/api/auth/login",
        json={"email": "newuser@example.com", "password": "StrongPassword123!"},
    )
    assert r_login_blocked.status_code == 403
    assert r_login_blocked.json()["detail"]["code"] == "EMAIL_NOT_VERIFIED"

    # Wrong password on unverified account still returns generic 401 (no leak!)
    r_wrong_pw = client.post(
        "/api/auth/login",
        json={"email": "newuser@example.com", "password": "WrongPassword999!"},
    )
    assert r_wrong_pw.status_code == 401

    # 4. Resend cooldown enforced (60s)
    r_cd = client.post("/api/auth/resend-otp", json={"email": "newuser@example.com"})
    assert r_cd.status_code == 429

    # 5. Verify with valid OTP activates account & issues access + refresh JWTs
    r_ver = client.post(
        "/api/auth/verify-email",
        json={"email": "newuser@example.com", "otp": otp_code},
    )
    assert r_ver.status_code == 200, r_ver.text
    ver_body = r_ver.json()
    assert ver_body["token"]
    assert ver_body["refresh_token"]
    assert ver_body["user"]["email_verified"] is True
    assert ver_body["user"]["onboarding_completed"] is False

    # 6. OTP reuse MUST fail!
    r_reuse = client.post(
        "/api/auth/verify-email",
        json={"email": "newuser@example.com", "otp": otp_code},
    )
    assert r_reuse.status_code == 400

    # 7. Duplicate registration on already-verified email returns same generic 202 (no enumeration!)
    r_dup = client.post(
        "/api/auth/signup",
        json={
            "email": "newuser@example.com",
            "password": "AnotherStrongPassword!",
            "confirm_password": "AnotherStrongPassword!",
        },
    )
    assert r_dup.status_code == 202
    assert r_dup.json()["message"] == su_body["message"]
    assert len(sent_emails) == 1  # No extra email sent for already-verified account

    # 8. Refresh token issues a fresh working access token
    r_ref = client.post(
        "/api/auth/refresh", json={"refresh_token": ver_body["refresh_token"]}
    )
    assert r_ref.status_code == 200
    assert r_ref.json()["token"]
    me_res = client.get(
        "/api/auth/me", headers={"Authorization": f"Bearer {r_ref.json()['token']}"}
    )
    assert me_res.status_code == 200


def test_otp_expiry_attempt_limit_and_superseding(
    client: TestClient, test_db: sessionmaker[Session], sent_emails: list[dict[str, str]]
) -> None:
    client.post(
        "/api/auth/signup",
        json={
            "email": "sec@example.com",
            "password": "StrongPassword123!",
            "confirm_password": "StrongPassword123!",
        },
    )
    first_otp = sent_emails[-1]["otp_code"]

    # Backdate created_at beyond 60s cooldown so resend succeeds and supersedes first_otp
    with test_db() as db:
        row = db.scalar(select(EmailOTP).where(EmailOTP.email == "sec@example.com"))
        row.created_at = datetime.now(timezone.utc) - timedelta(seconds=120)
        db.commit()

    r_resend = client.post("/api/auth/resend-otp", json={"email": "sec@example.com"})
    assert r_resend.status_code == 200
    second_otp = sent_emails[-1]["otp_code"]

    # First OTP must now be invalidated (also counts as attempt #1 against active OTP!)
    attempts_used = 0
    if first_otp != second_otp:
        assert (
            client.post(
                "/api/auth/verify-email", json={"email": "sec@example.com", "otp": first_otp}
            ).status_code
            == 400
        )
        attempts_used = 1

    # Remaining wrong attempts until the 5th attempt locks the OTP!
    bad_otp = "999999" if second_otp != "999999" else "000000"
    for _ in range(4 - attempts_used):
        r_bad = client.post(
            "/api/auth/verify-email", json={"email": "sec@example.com", "otp": bad_otp}
        )
        assert r_bad.status_code == 400
    r_lock = client.post(
        "/api/auth/verify-email", json={"email": "sec@example.com", "otp": bad_otp}
    )
    assert r_lock.status_code == 429

    # Even the correct OTP must fail after lock!
    assert (
        client.post(
            "/api/auth/verify-email", json={"email": "sec@example.com", "otp": second_otp}
        ).status_code
        == 400
    )

    # Backdate cooldown & issue fresh OTP, then expire it manually
    with test_db() as db:
        latest = db.scalar(
            select(EmailOTP)
            .where(EmailOTP.email == "sec@example.com")
            .order_by(EmailOTP.id.desc())
        )
        latest.created_at = datetime.now(timezone.utc) - timedelta(seconds=120)
        db.commit()

    assert client.post("/api/auth/resend-otp", json={"email": "sec@example.com"}).status_code == 200
    third_otp = sent_emails[-1]["otp_code"]
    with test_db() as db:
        latest = db.scalar(
            select(EmailOTP)
            .where(EmailOTP.email == "sec@example.com", EmailOTP.consumed_at.is_(None))
            .order_by(EmailOTP.id.desc())
        )
        latest.expires_at = datetime.now(timezone.utc) - timedelta(seconds=10)
        db.commit()

    r_exp = client.post(
        "/api/auth/verify-email", json={"email": "sec@example.com", "otp": third_otp}
    )
    assert r_exp.status_code == 400
    assert "expired" in r_exp.json()["detail"].lower()


def test_forgot_and_reset_password_flow(
    client: TestClient, sent_emails: list[dict[str, str]]
) -> None:
    client.post(
        "/api/auth/signup",
        json={
            "email": "reset@example.com",
            "password": "OldPassword123!",
            "confirm_password": "OldPassword123!",
        },
    )
    client.post(
        "/api/auth/verify-email",
        json={"email": "reset@example.com", "otp": sent_emails[-1]["otp_code"]},
    )

    r_fp = client.post("/api/auth/forgot-password", json={"email": "reset@example.com"})
    assert r_fp.status_code == 200
    assert sent_emails[-1]["purpose"] == "password_reset"
    reset_otp = sent_emails[-1]["otp_code"]

    r_rp = client.post(
        "/api/auth/reset-password",
        json={
            "email": "reset@example.com",
            "otp": reset_otp,
            "new_password": "BrandNewPassword456!",
            "confirm_password": "BrandNewPassword456!",
        },
    )
    assert r_rp.status_code == 200

    # Old password fails, new password succeeds
    assert (
        client.post(
            "/api/auth/login", json={"email": "reset@example.com", "password": "OldPassword123!"}
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/api/auth/login",
            json={"email": "reset@example.com", "password": "BrandNewPassword456!"},
        ).status_code
        == 200
    )


def test_onboarding_vegan_guardrail_skip_and_legacy_user_compat(
    client: TestClient, test_db: sessionmaker[Session], sent_emails: list[dict[str, str]]
) -> None:
    # Existing verified user logs in seamlessly without re-verification!
    with test_db() as db:
        legacy = User(
            id="USR-LEGACY01",
            name="Legacy User",
            email="legacy@example.com",
            password_hash=hash_password("LegacyPass123!"),
            city="Mumbai",
            diet="veg",
            allergens=[],
            food_preferences={},
            is_eval_user=False,
            is_active=True,
            email_verified=True,
            onboarding_completed=True,
        )
        db.add(legacy)
        db.add(Cart(user_id=legacy.id))
        db.commit()

    r_leg = client.post(
        "/api/auth/login", json={"email": "legacy@example.com", "password": "LegacyPass123!"}
    )
    assert r_leg.status_code == 200
    assert r_leg.json()["user"]["onboarding_completed"] is True

    # New user signs up -> verifies -> completes onboarding with Vegan + cuisines + budget
    client.post(
        "/api/auth/signup",
        json={
            "email": "vegan@example.com",
            "password": "VeganPassword123!",
            "confirm_password": "VeganPassword123!",
        },
    )
    ver = client.post(
        "/api/auth/verify-email",
        json={"email": "vegan@example.com", "otp": sent_emails[-1]["otp_code"]},
    ).json()
    headers = {"Authorization": f"Bearer {ver['token']}"}

    r_onb = client.patch(
        "/api/profile",
        json={
            "city": "Chennai",
            "diet": "vegan",
            "is_vegan": True,
            "allergens": ["peanut"],
            "default_budget": 450,
            "food_preferences": {
                "preferred_cuisines": ["South Indian"],
                "favorite_dishes": ["Idli Sambar"],
            },
            "onboarding_completed": True,
        },
        headers=headers,
    )
    assert r_onb.status_code == 200, r_onb.text
    prof = r_onb.json()
    assert prof["is_vegan"] is True
    assert prof["diet"] == "veg"
    assert prof["onboarding_completed"] is True
    assert prof["allergens"] == ["peanut"]
    assert prof["food_preferences"]["preferred_cuisines"] == ["South Indian"]

    # Vegan guardrail MUST block a dairy-containing veg dish!
    with test_db() as db:
        u = db.get(User, prof["id"])
        dairy_dish = Dish(
            id="D-TEST-DAIRY",
            restaurant_id="R001",
            name="Paneer Butter Masala",
            veg_type="veg",
            jain_friendly=False,
            spice_level=2,
            allergens=["dairy"],
            price=250.0,
            prep_minutes=20,
            rating=4.5,
        )
        rest = Restaurant(
            id="R001",
            name="Test Rest",
            city="Chennai",
            cuisine="North Indian",
            description="",
            lat=13.0,
            lng=80.0,
            rating=4.5,
            open_hours="09:00-23:00",
            is_open=True,
            price_band=2,
        )
        res = validate_dish_for_user(dairy_dish, u, rest, check_open=False)
        assert res.allowed is False
        assert "dairy" in " ".join(res.reasons).lower()

    # Onboarding skip test
    client.post(
        "/api/auth/signup",
        json={
            "email": "skipper@example.com",
            "password": "SkipPassword123!",
            "confirm_password": "SkipPassword123!",
        },
    )
    s_ver = client.post(
        "/api/auth/verify-email",
        json={"email": "skipper@example.com", "otp": sent_emails[-1]["otp_code"]},
    ).json()
    r_skip = client.patch(
        "/api/profile",
        json={"onboarding_completed": True},
        headers={"Authorization": f"Bearer {s_ver['token']}"},
    )
    assert r_skip.status_code == 200
    assert r_skip.json()["onboarding_completed"] is True


def test_non_destructive_migration_adds_auth_columns(tmp_path: Path) -> None:
    db_file = tmp_path / "legacy_schema.db"
    eng = create_engine(f"sqlite:///{db_file.as_posix()}", future=True)
    with eng.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE users (
                    id VARCHAR(64) PRIMARY KEY,
                    name VARCHAR(120) NOT NULL,
                    email VARCHAR(255) NOT NULL UNIQUE,
                    password_hash VARCHAR(255) NOT NULL,
                    city VARCHAR(80) NOT NULL,
                    diet VARCHAR(20) NOT NULL DEFAULT 'veg',
                    allergens JSON NOT NULL DEFAULT '[]',
                    food_preferences JSON NOT NULL DEFAULT '{}',
                    is_eval_user BOOLEAN NOT NULL DEFAULT 0,
                    is_active BOOLEAN NOT NULL DEFAULT 1,
                    created_at DATETIME NOT NULL,
                    updated_at DATETIME NOT NULL
                )
                """
            )
        )
        conn.execute(
            text(
                """
                INSERT INTO users (id, name, email, password_hash, city, diet, created_at, updated_at)
                VALUES ('USR-OLD', 'Old', 'old@example.com', 'hash', 'Bengaluru', 'veg',
                        '2025-01-01T00:00:00Z', '2025-01-01T00:00:00Z')
                """
            )
        )
    _ensure_user_auth_columns(eng)
    with eng.connect() as conn:
        row = conn.execute(
            text("SELECT email_verified, onboarding_completed FROM users WHERE id = 'USR-OLD'")
        ).fetchone()
    assert row is not None
    assert bool(row[0]) is True
    assert bool(row[1]) is True
    eng.dispose()


def test_gmail_smtp_starttls_configuration_and_space_stripping(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from dataclasses import replace
    from app.services import email as email_mod

    # Placeholder values MUST be rejected (fail closed)
    monkeypatch.setattr(
        email_mod,
        "settings",
        replace(
            email_mod.settings,
            smtp_host="smtp.gmail.com",
            smtp_port=587,
            smtp_use_tls=True,
            smtp_username="your-gmail-address@gmail.com",
            smtp_password="your-app-password-here",
            email_from="Twiggy Genie <your-gmail-address@gmail.com>",
            resend_api_key="",
        ),
    )
    assert email_mod.get_email_provider_status() == {"configured": False, "provider": None}

    # Valid Gmail SMTP config uses STARTTLS with verified TLS context and strips App Password spaces
    calls: list[tuple] = []

    class _FakeSMTP:
        def __init__(self, host: str, port: int, timeout: float = 20.0):
            calls.append(("init", host, port))

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def ehlo(self):
            calls.append(("ehlo",))

        def starttls(self, context=None):
            calls.append(("starttls", context is not None))

        def login(self, user: str, password: str):
            calls.append(("login", user, password))

        def send_message(self, msg):
            calls.append(("send", msg["To"], msg["From"]))

    monkeypatch.setattr(email_mod.smtplib, "SMTP", _FakeSMTP)
    monkeypatch.setattr(
        email_mod,
        "settings",
        replace(
            email_mod.settings,
            smtp_host="smtp.gmail.com",
            smtp_port=587,
            smtp_use_tls=True,
            smtp_username="sender@gmail.com",
            smtp_password="abcd efgh ijkl mnop",
            email_from="Twiggy Genie <sender@gmail.com>",
            resend_api_key="",
        ),
    )
    assert email_mod.get_email_provider_status() == {"configured": True, "provider": "smtp"}

    email_mod.send_otp_email(to_email="judge@example.org", otp_code="654321", purpose="email_verify")
    assert ("init", "smtp.gmail.com", 587) in calls
    assert ("starttls", True) in calls
    assert ("login", "sender@gmail.com", "abcdefghijklmnop") in calls
    assert ("send", "judge@example.org", "Twiggy Genie <sender@gmail.com>") in calls


def test_structured_delivery_address_validation_and_persistence(
    client: TestClient, sent_emails: list[dict[str, str]]
) -> None:
    client.post(
        "/api/auth/signup",
        json={
            "email": "addr@example.com",
            "password": "AddrPassword123!",
            "confirm_password": "AddrPassword123!",
        },
    )
    ver = client.post(
        "/api/auth/verify-email",
        json={"email": "addr@example.com", "otp": sent_emails[-1]["otp_code"]},
    ).json()
    headers = {"Authorization": f"Bearer {ver['token']}"}

    # Invalid PIN codes rejected (5 digits, leading zero, non-numeric)
    for bad_pin in ("56003", "012345", "56A038"):
        r_bad = client.patch(
            "/api/profile",
            json={
                "food_preferences": {
                    "delivery_address_details": {
                        "door_no": "Flat 203",
                        "address_line_1": "Palm Meadows",
                        "city": "Bengaluru",
                        "state": "Karnataka",
                        "pin_code": bad_pin,
                    }
                }
            },
            headers=headers,
        )
        assert r_bad.status_code == 422

    # Missing required Door / Flat Number rejected
    r_missing = client.patch(
        "/api/profile",
        json={
            "food_preferences": {
                "delivery_address_details": {
                    "door_no": "",
                    "address_line_1": "Palm Meadows",
                    "city": "Bengaluru",
                    "state": "Karnataka",
                    "pin_code": "560038",
                }
            }
        },
        headers=headers,
    )
    assert r_missing.status_code == 422

    # Valid structured address saves cleanly alongside formatted delivery_address
    r_ok = client.patch(
        "/api/profile",
        json={
            "city": "Bengaluru",
            "delivery_address": "Flat 203, Palm Meadows, Indiranagar, Landmark: Near Metro, Bengaluru, Karnataka - 560038",
            "food_preferences": {
                "delivery_address_details": {
                    "door_no": "Flat 203",
                    "address_line_1": "Palm Meadows",
                    "address_line_2": "Indiranagar",
                    "landmark": "Near Metro",
                    "city": "Bengaluru",
                    "state": "Karnataka",
                    "pin_code": "560038",
                }
            },
            "onboarding_completed": True,
        },
        headers=headers,
    )
    assert r_ok.status_code == 200, r_ok.text
    prof = r_ok.json()
    assert prof["food_preferences"]["delivery_address_details"]["pin_code"] == "560038"
    assert "Flat 203" in prof["delivery_address"]

    # Legacy plain string delivery_address remains fully supported
    r_legacy = client.patch(
        "/api/profile",
        json={"delivery_address": "12 MG Road, Indiranagar", "food_preferences": {}},
        headers=headers,
    )
    assert r_legacy.status_code == 200
    assert r_legacy.json()["delivery_address"] == "12 MG Road, Indiranagar"


