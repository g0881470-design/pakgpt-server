"""Shared mail sender — Pak Nexus AI server (owner orders 2026-12-16
~10:06 and ~10:09 PKT).

One sender for BOTH uses: OTP login codes AND Pak Nexus AI's occasional
emails to users (updates, new features — sometimes, never spammy).
Free routes only, no payment, ever:

  MAIL_MODE=smtp   — Gmail SMTP (smtp.gmail.com:465, SSL). Needs
                     SMTP_USER (a Gmail address) + SMTP_PASS (a
                     Gmail APP PASSWORD — never the account
                     password; the owner creates it at
                     myaccount.google.com/apppasswords with
                     2-Step Verification on, and pastes it only
                     through the secure card).
  MAIL_MODE=resend — Resend free tier (100 emails/day, no card).
                     Needs RESEND_API_KEY (resend.com, free signup).
  (unset)          — NOT CONFIGURED: send_email returns
                     (False, "email_not_configured"). The OTP send
                     endpoint reports this plainly instead of
                     pretending a code was sent. Nothing is ever
                     faked as delivered.

No credential is ever in the repo, in a log, or in a response.
The OTP code travels only inside the email body addressed to the
user's own Gmail.
"""
import os
import smtplib
import ssl
import urllib.error
import urllib.request
from email.message import EmailMessage

from . import config

MAIL_MODE = os.environ.get("MAIL_MODE", "").strip().lower()
SMTP_HOST = os.environ.get("SMTP_HOST", "smtp.gmail.com").strip()
SMTP_PORT = int(os.environ.get("SMTP_PORT", "465") or 465)
SMTP_USER = os.environ.get("SMTP_USER", "").strip()
SMTP_PASS = os.environ.get("SMTP_PASS", "")
RESEND_API_KEY = os.environ.get("RESEND_API_KEY", "").strip()
MAIL_FROM = os.environ.get(
    "MAIL_FROM", "").strip() or "Pak Nexus AI <noreply@pakgpt.app>"

OTP_SUBJECT = "Your Pak Nexus AI verification code"
OTP_TTL_MINUTES = 10


def mode() -> str:
    """Configured sender mode: 'smtp', 'resend', or ''."""
    m = (os.environ.get("MAIL_MODE", "") or "").strip().lower()
    if m in ("smtp", "resend"):
        return m
    # A mode is only real when its credential is present.
    if SMTP_USER and SMTP_PASS:
        return "smtp"
    if RESEND_API_KEY:
        return "resend"
    return ""


def send_email(to: str, subject: str, body_text: str,
               body_html: str | None = None) -> tuple[bool, str | None]:
    """Send one email. Returns (True, None) on delivery, or
    (False, error_code) — 'email_not_configured' when no sender is
    configured, 'send_failed' otherwise. Never raises, never logs
    the body (it may contain an OTP code)."""
    m = mode()
    if not m:
        return False, "email_not_configured"
    if m == "smtp":
        return _send_smtp(to, subject, body_text, body_html)
    return _send_resend(to, subject, body_text, body_html)


def _send_smtp(to, subject, body_text, body_html):
    try:
        msg = EmailMessage()
        msg["From"] = MAIL_FROM
        msg["To"] = to
        msg["Subject"] = subject
        msg.set_content(body_text)
        if body_html:
            msg.add_alternative(body_html, subtype="html")
        ctx = ssl.create_default_context()
        with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, context=ctx,
                              timeout=20) as server:
            server.login(SMTP_USER, SMTP_PASS)
            server.send_message(msg)
        return True, None
    except Exception:
        return False, "send_failed"


def _send_resend(to, subject, body_text, body_html):
    try:
        import json as _json
        payload = {"from": MAIL_FROM, "to": [to], "subject": subject,
                   "text": body_text}
        if body_html:
            payload["html"] = body_html
        req = urllib.request.Request(
            "https://api.resend.com/emails",
            data=_json.dumps(payload).encode(),
            method="POST")
        req.add_header("Authorization", "Bearer " + RESEND_API_KEY)
        req.add_header("Content-Type", "application/json")
        with urllib.request.urlopen(req, timeout=20) as resp:
            if resp.status in (200, 201):
                return True, None
            return False, "send_failed"
    except Exception:
        return False, "send_failed"


def otp_body(code: str) -> str:
    return (
        f"Your Pak Nexus AI verification code is: {code}\n\n"
        f"This code is valid for {OTP_TTL_MINUTES} minutes. Enter it "
        "in the Pak Nexus AI app to log in.\n\n"
        "If you did not ask for this code, just ignore this email — "
        "nobody can log in without it.\n\n"
        "— Pak Nexus AI (The Unknown Interactive)"
    )


def send_otp_email(to: str, code: str) -> tuple[bool, str | None]:
    """Send the login code. Returns (True, None) or (False, error)."""
    return send_email(to, OTP_SUBJECT, otp_body(code))


def send_announcement_email(to: str, subject: str,
                             body: str) -> tuple[bool, str | None]:
    """One occasional Pak Nexus AI email (updates / new features)."""
    return send_email(to, subject, body)
