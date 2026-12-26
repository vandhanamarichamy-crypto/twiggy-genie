"""
Application configuration loaded from environment variables.

Supports:
- Reading a `.env` file from either `backend/.env` or the project root `.env`.
- Automatic SQLite fallback for local development when `DATABASE_URL` is unset.
- Seamless Neon / Render PostgreSQL URL normalization (`postgresql+psycopg://`).
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import List

from dotenv import load_dotenv

# Directory paths resolved relative to this file so commands work from any cwd.
APP_DIR = Path(__file__).resolve().parent
BACKEND_DIR = APP_DIR.parent
PROJECT_ROOT = BACKEND_DIR.parent
DATASET_DIR = PROJECT_ROOT / "dataset"

# Load local .env files if present (existing OS env vars take precedence).
for env_candidate in (BACKEND_DIR / ".env", PROJECT_ROOT / ".env"):
    if env_candidate.exists():
        load_dotenv(dotenv_path=env_candidate, override=False)

DEFAULT_SQLITE_PATH = BACKEND_DIR / "twiggy_genie.db"
DEFAULT_SQLITE_URL = f"sqlite:///{DEFAULT_SQLITE_PATH.as_posix()}"


def normalize_database_url(raw_url: str | None) -> str:
    """
    Normalize a database connection URL for SQLAlchemy + psycopg3.

    - If empty/missing, fall back to a local SQLite database file.
    - Convert `postgres://...` and `postgresql://...` (common on Neon/Render)
      to `postgresql+psycopg://...` so SQLAlchemy uses the installed psycopg3 driver.
    """
    url = (raw_url or "").strip()
    if not url:
        return DEFAULT_SQLITE_URL

    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url[len("postgres://") :]

    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url[len("postgresql://") :]

    return url


def _parse_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _parse_origins(raw: str | None) -> List[str]:
    if not raw or not raw.strip():
        return ["http://localhost:5173", "http://127.0.0.1:5173"]
    return [origin.strip() for origin in raw.split(",") if origin.strip()]


@dataclass(frozen=True)
class Settings:
    """Immutable application settings snapshot."""

    app_name: str = os.getenv("APP_NAME", "Twiggy Genie API")
    app_env: str = os.getenv("APP_ENV", "development")
    debug: bool = _parse_bool(os.getenv("DEBUG"), default=True)
    log_level: str = os.getenv("LOG_LEVEL", "INFO")

    allowed_origins: List[str] = field(
        default_factory=lambda: _parse_origins(os.getenv("ALLOWED_ORIGINS"))
    )

    database_url: str = field(
        default_factory=lambda: normalize_database_url(os.getenv("DATABASE_URL"))
    )

    # Auth / security settings (actively enforced starting Phase 3)
    jwt_secret_key: str = os.getenv("JWT_SECRET_KEY", "")
    jwt_algorithm: str = os.getenv("JWT_ALGORITHM", "HS256")
    jwt_expire_minutes: int = int(os.getenv("JWT_EXPIRE_MINUTES", "60"))
    jwt_refresh_expire_minutes: int = int(
        os.getenv("JWT_REFRESH_EXPIRE_MINUTES", str(60 * 24 * 7))
    )
    eval_token_expire_minutes: int = int(os.getenv("EVAL_TOKEN_EXPIRE_MINUTES", "120"))

    # Email OTP verification settings (Resend primary, optional SMTP fallback)
    otp_expire_minutes: int = int(os.getenv("OTP_EXPIRE_MINUTES", "5"))
    otp_resend_cooldown_seconds: int = int(os.getenv("OTP_RESEND_COOLDOWN_SECONDS", "60"))
    otp_max_attempts: int = int(os.getenv("OTP_MAX_ATTEMPTS", "5"))
    resend_api_key: str = os.getenv("RESEND_API_KEY", "")
    email_from: str = os.getenv("EMAIL_FROM", "")
    smtp_host: str = os.getenv("SMTP_HOST", "")
    smtp_port: int = int(os.getenv("SMTP_PORT", "587"))
    smtp_username: str = os.getenv("SMTP_USERNAME", "")
    smtp_password: str = os.getenv("SMTP_PASSWORD", "")
    smtp_use_tls: bool = _parse_bool(os.getenv("SMTP_USE_TLS"), default=True)

    # Commerce rules
    delivery_fee_inr: float = float(os.getenv("DELIVERY_FEE_INR", "40"))
    free_delivery_threshold_inr: float = float(
        os.getenv("FREE_DELIVERY_THRESHOLD_INR", "500")
    )
    high_value_order_threshold_inr: float = float(
        os.getenv("HIGH_VALUE_ORDER_THRESHOLD_INR", "2000")
    )
    confirmation_expire_minutes: int = int(
        os.getenv("CONFIRMATION_EXPIRE_MINUTES", "10")
    )

    # AI / MCP settings (used in Phases 5 & 6)
    gemini_api_key: str = os.getenv("GEMINI_API_KEY", "")
    # Default: fast/high-quota flash-lite; easy rollback via GEMINI_MODEL=gemini-3.5-flash
    gemini_model: str = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    mcp_server_path: str = os.getenv("MCP_SERVER_PATH", "/mcp")

    @property
    def is_sqlite(self) -> bool:
        return self.database_url.startswith("sqlite")

    @property
    def is_postgres(self) -> bool:
        return self.database_url.startswith("postgresql")

    @property
    def database_backend_label(self) -> str:
        """Safe human-readable label (never exposes credentials)."""
        if self.is_sqlite:
            return f"SQLite (local fallback: {DEFAULT_SQLITE_PATH.name})"
        if self.is_postgres:
            return "PostgreSQL (psycopg3)"
        return "Custom SQLAlchemy backend"


settings = Settings()
