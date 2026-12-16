# Google Sign-In verification (owner order 2026-12-16 ~12:35 PKT:
# the app offers "Sign up with Google" — the server must accept a
# Google-authenticated signup under the same one-Gmail-one-account
# rule).
#
# The app gets a Google ID token on the device (Google Sign-In)
# and sends it here; the server verifies it against Google
# (google-auth, already installed) and trusts ONLY the verified
# claims: the Gmail (must be verified by Google) and the real full
# name from the Google profile. A raw client claim is never
# trusted — without a valid Google token there is no account.
#
# Setup (owner/parent step, Railway Variables): create a Google
# OAuth client ID for the app (Google Cloud Console > APIs &
# Services > Credentials > OAuth client ID, Android) and set
# GOOGLE_CLIENT_ID to it. Until it is set, the endpoint answers
# 503 "google_not_configured" — never a fake login.
# Never raises.

from . import config

GOOGLE_ISSUERS = ("accounts.google.com", "https://accounts.google.com")


def configured() -> bool:
    """True when a Google OAuth client ID is configured."""
    return bool((config.GOOGLE_CLIENT_ID or "").strip())


def verify_id_token(id_token: str) -> dict:
    """Verify a Google ID token. Returns {"gmail", "full_name",
    "google_sub"} on success. Raises ValueError with one of:
      "google_not_configured" — no GOOGLE_CLIENT_ID set;
      "invalid_token" — bad / expired / wrong-audience token;
      "email_not_verified" — Google has not verified the Gmail.
    The Gmail is lowercased here; canonicalisation (dots / +tag /
    googlemail) happens in accounts, like OTP."""
    if not configured():
        raise ValueError("google_not_configured")
    if not id_token or not isinstance(id_token, str):
        raise ValueError("invalid_token")
    try:
        from google.auth.transport import requests as _grequests
        from google.oauth2 import id_token as _id_token
        claims = _id_token.verify_oauth2_token(
            id_token.strip(), _grequests.Request(),
            config.GOOGLE_CLIENT_ID.strip())
    except Exception:
        raise ValueError("invalid_token")
    try:
        if claims.get("iss") not in GOOGLE_ISSUERS:
            raise ValueError("invalid_token")
        email = (claims.get("email") or "").strip().lower()
        if not email or not email.endswith("@gmail.com"):
            raise ValueError("invalid_token")
        if not claims.get("email_verified"):
            raise ValueError("email_not_verified")
        return {
            "gmail": email,
            "full_name": (claims.get("name") or "").strip() or None,
            "google_sub": claims.get("sub"),
        }
    except ValueError:
        raise
    except Exception:
        raise ValueError("invalid_token")
