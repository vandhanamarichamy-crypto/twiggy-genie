r"""Safe Gmail/SMTP connectivity & delivery test script.

NEVER prints SMTP passwords, API keys, or OTP codes.
Usage (from `backend/`):
    .\venv\Scripts\python.exe scripts/test_smtp.py recipient@example.com
"""

from __future__ import annotations

import secrets
import sys
from pathlib import Path

# Allow running directly as `python scripts/test_smtp.py` from `backend/`.
BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.services.email import (  # noqa: E402
    EmailDeliveryError,
    EmailNotConfiguredError,
    get_email_provider_status,
    send_otp_email,
)


def main() -> int:
    status = get_email_provider_status()
    print(f"Email provider configured: {status['configured']} (provider={status['provider']})")
    if not status["configured"]:
        print(
            "Configure SMTP_HOST, SMTP_PORT, SMTP_USERNAME, SMTP_PASSWORD, and EMAIL_FROM "
            "in backend/.env (or the root .env) first."
        )
        return 1

    if len(sys.argv) < 2 or "@" not in sys.argv[1]:
        print("Pass a recipient email address to send a test verification email:")
        print(r"  .\venv\Scripts\python.exe scripts/test_smtp.py your-email@gmail.com")
        return 1

    recipient = sys.argv[1].strip()
    test_code = f"{secrets.randbelow(1_000_000):06d}"
    try:
        send_otp_email(to_email=recipient, otp_code=test_code, purpose="email_verify")
    except (EmailNotConfiguredError, EmailDeliveryError) as exc:
        print(f"Delivery failed: {exc}")
        return 2

    print("SUCCESS: Test verification email handed off to SMTP server (OTP not printed).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
