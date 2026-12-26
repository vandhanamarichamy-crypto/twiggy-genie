"""
Database engine, session factory, and declarative Base setup.

Works identically with:
- Local SQLite fallback (development when `DATABASE_URL` is not set)
- PostgreSQL / Neon (production via `DATABASE_URL`)
"""

from __future__ import annotations

from collections.abc import Generator
from typing import Any

from sqlalchemy import Engine, create_engine, event, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import settings


class Base(DeclarativeBase):
    """Base class inherited by all SQLAlchemy ORM models."""


def _build_engine(database_url: str) -> Engine:
    """Create a SQLAlchemy Engine tuned for either SQLite or PostgreSQL/Neon."""
    is_sqlite = database_url.startswith("sqlite")
    connect_args: dict[str, Any] = {}
    engine_kwargs: dict[str, Any] = {
        "future": True,
        "pool_pre_ping": True,  # Helps recover cleanly from Neon idle disconnects
    }

    if is_sqlite:
        # FastAPI handles requests across threads; SQLite requires this flag.
        connect_args["check_same_thread"] = False
    else:
        # Reasonable pool settings for PostgreSQL / Neon.
        engine_kwargs["pool_size"] = 5
        engine_kwargs["max_overflow"] = 10
        engine_kwargs["pool_recycle"] = 300

    engine = create_engine(
        database_url,
        connect_args=connect_args,
        **engine_kwargs,
    )

    if is_sqlite:
        # SQLite ignores foreign-key constraints unless enabled per connection.
        @event.listens_for(engine, "connect")
        def _set_sqlite_pragma(dbapi_connection: Any, _connection_record: Any) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return engine


engine: Engine = _build_engine(settings.database_url)

SessionLocal = sessionmaker(
    bind=engine,
    autocommit=False,
    autoflush=False,
    expire_on_commit=False,
    class_=Session,
)


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency that provides one scoped DB session per request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _ensure_user_auth_columns(target_engine: Engine) -> None:
    """
    Non-destructive schema upgrade for existing SQLite / PostgreSQL databases.

    Adds `email_verified`, `email_verified_at`, and `onboarding_completed` if
    missing. Existing rows default to verified=TRUE and onboarding_completed=TRUE
    so current users are NEVER locked out or forced to re-register.
    """
    inspector = inspect(target_engine)
    if "users" not in inspector.get_table_names():
        return
    existing_cols = {col["name"] for col in inspector.get_columns("users")}
    is_sqlite = target_engine.dialect.name == "sqlite"

    statements: list[str] = []
    if "email_verified" not in existing_cols:
        default_true = "1" if is_sqlite else "TRUE"
        statements.append(
            f"ALTER TABLE users ADD COLUMN email_verified BOOLEAN NOT NULL DEFAULT {default_true}"
        )
    if "email_verified_at" not in existing_cols:
        col_type = "DATETIME" if is_sqlite else "TIMESTAMPTZ"
        statements.append(
            f"ALTER TABLE users ADD COLUMN email_verified_at {col_type} NULL"
        )
    if "onboarding_completed" not in existing_cols:
        default_true = "1" if is_sqlite else "TRUE"
        statements.append(
            f"ALTER TABLE users ADD COLUMN onboarding_completed BOOLEAN NOT NULL DEFAULT {default_true}"
        )

    if statements:
        with target_engine.begin() as conn:
            for sql in statements:
                conn.execute(text(sql))


def init_db(target_engine: Engine | None = None) -> None:
    """Create all registered database tables and apply non-destructive column additions."""
    # Import models package so all tables (including email_otps) register on Base.metadata.
    import app.models  # noqa: F401

    active_engine = target_engine or engine
    Base.metadata.create_all(bind=active_engine)
    _ensure_user_auth_columns(active_engine)


def check_db_connection(target_engine: Engine | None = None) -> bool:
    """Verify the database responds to a lightweight `SELECT 1` query."""
    with (target_engine or engine).connect() as connection:
        connection.execute(text("SELECT 1"))
    return True
