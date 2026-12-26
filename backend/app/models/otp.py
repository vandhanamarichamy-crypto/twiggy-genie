"""Email OTP verification record model (`email_otps` table).

Designed with a `purpose` column (`email_verify`, `password_reset`) so future
verification channels (such as phone OTP) can follow the same pattern cleanly.
Never stores plaintext OTP codes — only keyed HMAC-SHA256 digests.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class EmailOTP(Base):
    """Hashed single-use one-time passcode bound to a user, email, and purpose."""

    __tablename__ = "email_otps"
    __table_args__ = (
        Index("ix_email_otps_email_purpose_created", "email", "purpose", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    email: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    purpose: Mapped[str] = mapped_column(String(32), nullable=False, default="email_verify")
    otp_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utc_now
    )

    def __repr__(self) -> str:
        return (
            f"<EmailOTP id={self.id!r} purpose={self.purpose!r} "
            f"attempts={self.attempts}/{self.max_attempts}>"
        )
