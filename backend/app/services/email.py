"""Transactional email delivery service for Twiggy Genie OTP verification.

Supports:
1. **Gmail / Generic SMTP with STARTTLS** (`SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`,
   `SMTP_PASSWORD`, `SMTP_USE_TLS`, `EMAIL_FROM`).
2. **Resend HTTPS API** (`RESEND_API_KEY`, `EMAIL_FROM`).

When SMTP credentials are configured, SMTP is used directly with verified TLS
(`ssl.create_default_context()`). If neither provider is configured, raises
`EmailNotConfiguredError` so the API returns HTTP 503 — NEVER fakes delivery
and NEVER logs passwords, API keys, or OTP codes.
"""

from __future__ import annotations

import logging
import smtplib
import ssl
from email.message import EmailMessage

import httpx

from app.config import settings

logger = logging.getLogger("twiggy_genie.email")


class EmailDeliveryError(RuntimeError):
    """Raised when sending a transactional email fails."""


class EmailNotConfiguredError(EmailDeliveryError):
    """Raised when no real email provider credentials are configured."""


def _is_placeholder(value: str) -> bool:
    low = (value or "").strip().lower()
    if not low:
        return True
    return any(
        tok in low
        for tok in ("replace-with", "your-gmail", "your-app-password", "your_email", "example.com")
    )


def _is_smtp_configured() -> bool:
    host = (settings.smtp_host or "").strip()
    sender = (settings.email_from or "").strip()
    user = (settings.smtp_username or "").strip()
    password = (settings.smtp_password or "").replace(" ", "").strip()
    if not host or _is_placeholder(host) or _is_placeholder(sender):
        return False
    # Gmail and standard authenticated relays require both username and password.
    if "gmail.com" in host.lower() or user or password:
        return not _is_placeholder(user) and not _is_placeholder(password)
    return True


def _is_resend_configured() -> bool:
    key = (settings.resend_api_key or "").strip()
    sender = (settings.email_from or "").strip()
    return not _is_placeholder(key) and not _is_placeholder(sender)


def get_email_provider_status() -> dict[str, object]:
    """Return safe non-secret configuration status for email OTP delivery."""
    if _is_smtp_configured():
        return {"configured": True, "provider": "smtp"}
    if _is_resend_configured():
        return {"configured": True, "provider": "resend"}
    return {"configured": False, "provider": None}


def _build_otp_bodies(otp_code: str, *, purpose: str, expires_minutes: int) -> tuple[str, str, str]:
    if purpose == "password_reset":
        subject = "Twiggy Genie — Reset your password"
        heading = "Reset your password"
        intro = "Use the verification code below to reset your Twiggy Genie password."
    else:
        subject = "Twiggy Genie — Verify your email address"
        heading = "Verify your email"
        intro = "Welcome to Twiggy Genie! Enter the 6-digit verification code below to activate your account."

    text_body = (
        f"{heading}\n\n"
        f"{intro}\n\n"
        f"Your code: {otp_code}\n\n"
        f"This code expires in {expires_minutes} minutes and can only be used once.\n"
        "If you did not request this email, you can safely ignore it.\n\n"
        "— Twiggy Genie"
    )

    html_body = f"""
    <div style="font-family:Inter,Arial,sans-serif;background:#FFF9F5;padding:32px 16px;color:#30252B;">
      <div style="max-width:480px;margin:0 auto;background:#FFFFFF;border:1px solid #E6D1D7;border-radius:20px;padding:32px;">
        <div style="font-size:18px;font-weight:800;color:#713B50;letter-spacing:-0.02em;">Twiggy Genie</div>
        <h1 style="font-size:22px;font-weight:800;margin:18px 0 8px;color:#30252B;">{heading}</h1>
        <p style="font-size:14px;line-height:1.5;color:#5E4B54;margin:0 0 24px;">{intro}</p>
        <div style="background:#FAF0F3;border:1px solid #E6D1D7;border-radius:14px;padding:18px;text-align:center;margin-bottom:24px;">
          <span style="font-family:'Courier New',monospace;font-size:32px;font-weight:800;letter-spacing:0.28em;color:#713B50;">{otp_code}</span>
        </div>
        <p style="font-size:12px;line-height:1.5;color:#846F78;margin:0;">
          This code expires in <strong>{expires_minutes} minutes</strong> and can be used once.
          Never share it with anyone. If you did not request this, you can safely ignore this email.
        </p>
      </div>
    </div>
    """.strip()

    return subject, text_body, html_body


def _send_via_smtp(*, to_email: str, subject: str, text_body: str, html_body: str) -> None:
    msg = EmailMessage()
    msg["From"] = settings.email_from.strip()
    msg["To"] = to_email.strip()
    msg["Subject"] = subject
    msg.set_content(text_body)
    msg.add_alternative(html_body, subtype="html")

    host = settings.smtp_host.strip()
    port = int(settings.smtp_port)
    username = (settings.smtp_username or "").strip()
    # Google displays 16-char App Passwords with spaces; strip spaces safely before auth.
    password = (settings.smtp_password or "").replace(" ", "").strip()

    try:
        with smtplib.SMTP(host, port, timeout=20.0) as server:
            server.ehlo()
            if settings.smtp_use_tls:
                tls_context = ssl.create_default_context()
                server.starttls(context=tls_context)
                server.ehlo()
            if username and password:
                server.login(username, password)
            server.send_message(msg)
    except smtplib.SMTPAuthenticationError as exc:
        logger.error("email.smtp auth_failed code=%s", getattr(exc, "smtp_code", "unknown"))
        raise EmailDeliveryError(
            "SMTP authentication failed. Check SMTP_USERNAME and your 16-character Gmail App Password."
        ) from exc
    except smtplib.SMTPException as exc:
        logger.error(
            "email.smtp error=%s code=%s",
            type(exc).__name__,
            getattr(exc, "smtp_code", "unknown"),
        )
        raise EmailDeliveryError("Failed to send email via SMTP server.") from exc
    except Exception as exc:
        logger.error("email.smtp connection_error=%s", type(exc).__name__)
        raise EmailDeliveryError("Could not connect to SMTP server.") from exc

    logger.info("email.smtp sent_ok host=%s port=%s starttls=%s", host, port, bool(settings.smtp_use_tls))


def _send_via_resend(*, to_email: str, subject: str, text_body: str, html_body: str) -> None:
    try:
        response = httpx.post(
            "https://api.resend.com/emails",
            headers={
                "Authorization": f"Bearer {settings.resend_api_key.strip()}",
                "Content-Type": "application/json",
            },
            json={
                "from": settings.email_from.strip(),
                "to": [to_email.strip()],
                "subject": subject,
                "text": text_body,
                "html": html_body,
            },
            timeout=15.0,
        )
    except Exception as exc:
        logger.error("email.resend network_error=%s", type(exc).__name__)
        raise EmailDeliveryError("Failed to connect to email delivery provider.") from exc

    if response.status_code >= 400:
        logger.error("email.resend failed status=%s", response.status_code)
        raise EmailDeliveryError(
            f"Email provider rejected the message (HTTP {response.status_code})."
        )
    logger.info("email.resend sent status=%s", response.status_code)


def send_otp_email(*, to_email: str, otp_code: str, purpose: str = "email_verify") -> None:
    """
    Send a 6-digit verification OTP using a real configured email provider.

    IMPORTANT: Never logs `otp_code`, SMTP passwords, or API keys.
    """
    subject, text_body, html_body = _build_otp_bodies(
        otp_code, purpose=purpose, expires_minutes=settings.otp_expire_minutes
    )

    if _is_smtp_configured():
        _send_via_smtp(
            to_email=to_email,
            subject=subject,
            text_body=text_body,
            html_body=html_body,
        )
        return

    if _is_resend_configured():
        _send_via_resend(
            to_email=to_email,
            subject=subject,
            text_body=text_body,
            html_body=html_body,
        )
        return

    raise EmailNotConfiguredError(
        "Email OTP delivery is not configured. Set SMTP_HOST, SMTP_PORT, SMTP_USERNAME, "
        "SMTP_PASSWORD, and EMAIL_FROM (or RESEND_API_KEY and EMAIL_FROM) on the backend server."
    )
