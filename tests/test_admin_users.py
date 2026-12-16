"""Admin panel Users view (owner order 2026-12-16 ~10:22 PKT).

The panel lists each connected account with ONLY: Gmail, display
name, address_as, COUNTRY (coarse ISO code — never exact
location), chat count + titles, sent-media count; the detail view
adds the chats (support/moderation) + sent-media thumbnails.
NEVER: exact location, GPS, IP, contacts, phone, DOB, password,
payment, device info. NO remote camera, ever — only photos the
user voluntarily sent in chat.

Run: .venv/bin/python -m pytest tests/test_admin_users.py -q
"""
import base64
import io
import json
import os
import sys

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import accounts as accounts_mod  # noqa: E402
from app import admin_users as admin_users_mod  # noqa: E402
from app import config as config_mod  # noqa: E402
from app import mailer as mailer_mod  # noqa: E402
from app import main as main_mod  # noqa: E402
from app import user_media as user_media_mod  # noqa: E402

ADMIN_TOKEN = "test-admin-token"
INSTALL_A = "11111111-2222-3333-4444-555555555555"
INSTALL_B = "99999999-8888-7777-6666-555555555555"
AUTH_A = {"Authorization": f"Bearer {INSTALL_A}"}
GMAIL_A = "muzamil.test@gmail.com"
GMAIL_B = "second.test@gmail.com"
# The server stores the CANONICAL Gmail (dots/+ stripped by the
# canonical-Gmail rule) — admin rows carry the canonical form;
# the typed form is kept as gmail_display on the account.
CANON_A = accounts_mod.normalize_gmail(GMAIL_A)
CANON_B = accounts_mod.normalize_gmail(GMAIL_B)

_FORBIDDEN_KEYS = {"location", "gps", "ip", "ip_address", "contacts",
                   "phone", "dob", "date_of_birth", "password",
                   "payment", "device"}


@pytest.fixture
def tmp_accounts(monkeypatch, tmp_path):
    monkeypatch.setenv("ACCOUNT_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(accounts_mod.firestore_client, "available",
                        lambda: False)
    monkeypatch.setattr(user_media_mod.firestore_client, "available",
                        lambda: False)
    monkeypatch.setattr(config_mod, "ADMIN_TOKEN", ADMIN_TOKEN)
    return tmp_path


@pytest.fixture
def mail_capture(monkeypatch):
    captured = {"otp": {}}

    def _send_otp(to, code):
        captured["otp"][to] = code
        return True, None

    monkeypatch.setattr(mailer_mod, "send_otp_email", _send_otp)
    return captured


@pytest.fixture(scope="module")
def client():
    return TestClient(main_mod.app)


def _login(gmail, install_id, captured):
    assert accounts_mod.send_otp(gmail, install_id)["ok"]
    # The code is captured under the CANONICAL Gmail (dots/+
    # stripped by the canonical-Gmail rule) — look it up that
    # way, or a dotted Gmail ("muzamil.test@...") KeyErrors here.
    out = accounts_mod.verify_otp(
        gmail, captured["otp"][accounts_mod.normalize_gmail(gmail)],
        install_id)
    assert out.get("ok"), out
    return out


def _make_photo_b64(width=800, height=600):
    from PIL import Image
    img = Image.new("RGB", (width, height), color=(200, 30, 30))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _admin_headers():
    return {"X-Admin-Token": ADMIN_TOKEN}


def _by_gmail(users, gmail):
    return next(u for u in users if u["gmail"] == gmail)


# ---------------------------------------------------------------------------
# Auth: the admin token gates everything
# ---------------------------------------------------------------------------

def test_admin_users_requires_token(client, tmp_accounts):
    assert client.get("/v1/admin/users").status_code == 401
    assert client.get("/v1/admin/users",
                      headers={"X-Admin-Token": "wrong"}).status_code == 401
    assert client.get("/v1/admin/users",
                      params={"admin_token": "wrong"}).status_code == 401
    r = client.get("/v1/admin/users", headers=_admin_headers())
    assert r.status_code == 200 and r.json()["total"] == 0
    r = client.get("/v1/admin/users",
                   params={"admin_token": ADMIN_TOKEN})
    assert r.status_code == 200
    assert client.get("/v1/admin/users/nope",
                      headers=_admin_headers()).status_code == 404


def test_admin_users_disabled_when_token_unset(client, tmp_accounts,
                                               monkeypatch):
    monkeypatch.setattr(config_mod, "ADMIN_TOKEN", "")
    assert client.get("/v1/admin/users",
                      headers=_admin_headers()).status_code == 401


# ---------------------------------------------------------------------------
# List shape + the boundary (only the limited fields)
# ---------------------------------------------------------------------------

def test_users_list_shape_and_boundaries(client, tmp_accounts,
                                         mail_capture):
    sess_a = _login(GMAIL_A, INSTALL_A, mail_capture)
    accounts_mod.save_data(sess_a["account_id"], {
        "chats": [{"title": "Physics", "turns": 12},
                  {"title": "Cricket", "turns": 4}],
        "memory": {"name": "Muzamil"},
        "settings": {"address_as": "Boss", "country": "pk",
                     "display_name": "Muzamil Hussain"},
        "voice": "fasih"})
    sess_b = _login(GMAIL_B, INSTALL_B, mail_capture)
    accounts_mod.save_data(sess_b["account_id"], {
        "chats": [],
        "memory": {},
        "settings": {"country": "USA"},
        "voice": None})
    r = client.get("/v1/admin/users", headers=_admin_headers())
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True and body["total"] == 2
    row_a = _by_gmail(body["users"], CANON_A)
    assert row_a["display_name"] == "Muzamil Hussain"
    assert row_a["address_as"] == "Boss"
    assert row_a["country"] == "PK"
    assert row_a["chat_count"] == 2
    assert row_a["chat_titles"] == ["Physics", "Cricket"]
    assert row_a["media_count"] == 0
    assert row_a["account_id"] == sess_a["account_id"]
    row_b = _by_gmail(body["users"], CANON_B)
    assert row_b["display_name"] is None
    assert row_b["country"] is None  # "USA" is not an ISO alpha-2 code
    assert row_b["chat_count"] == 0
    # Boundary: no forbidden key anywhere in the payload.
    for row in body["users"]:
        assert not (_FORBIDDEN_KEYS & set(row.keys())), row
    assert "location" not in json.dumps(body)
    assert "contacts" not in json.dumps(body)


def test_display_name_falls_back_to_memory_name(tmp_accounts,
                                                mail_capture):
    sess = _login(GMAIL_A, INSTALL_A, mail_capture)
    accounts_mod.save_data(sess["account_id"], {
        "chats": [], "memory": {"name": "Muzamil"},
        "settings": {}, "voice": None})
    rows = admin_users_mod.list_users()
    assert len(rows) == 1
    assert rows[0]["display_name"] == "Muzamil"
    # The Gmail local-part is NEVER substituted as a name.
    accounts_mod.save_data(sess["account_id"], {
        "chats": [], "memory": {}, "settings": {}, "voice": None})
    rows = admin_users_mod.list_users()
    assert rows[0]["display_name"] is None


def test_country_normalization():
    assert accounts_mod.normalize_country("pk") == "PK"
    assert accounts_mod.normalize_country(" PK ") == "PK"
    assert accounts_mod.normalize_country("USA") is None
    assert accounts_mod.normalize_country("P1") is None
    assert accounts_mod.normalize_country("") is None
    assert accounts_mod.normalize_country(None) is None


# ---------------------------------------------------------------------------
# Detail view: chats + sent media
# ---------------------------------------------------------------------------

def test_user_detail_chats_and_media(client, tmp_accounts, mail_capture):
    sess = _login(GMAIL_A, INSTALL_A, mail_capture)
    accounts_mod.save_data(sess["account_id"], {
        "chats": [{"title": "Physics",
                   "turns": [{"role": "user", "text": "What is gravity?"},
                             {"role": "assistant", "text": "Gravity is..."}]}],
        "memory": {"name": "Muzamil"},
        "settings": {"country": "PK"},
        "voice": None})
    photo = _make_photo_b64()
    rec = user_media_mod.record_photo(INSTALL_A, photo,
                                      caption="yeh photo dekho")
    assert rec is not None
    r = client.get(f"/v1/admin/users/{sess['account_id']}",
                   headers=_admin_headers())
    assert r.status_code == 200
    user = r.json()["user"]
    assert user["gmail"] == CANON_A
    assert user["country"] == "PK"
    assert len(user["chats"]) == 1
    assert user["chats"][0]["title"] == "Physics"
    assert user["media_count"] == 1
    assert len(user["media"]) == 1
    media = user["media"][0]
    assert media["caption"] == "yeh photo dekho"
    assert media["thumbnail_b64"].startswith("/9j/")  # JPEG
    assert media["width"] <= 320 and media["height"] <= 320
    for row in [user]:
        assert not (_FORBIDDEN_KEYS & set(row.keys()))


def test_user_media_thumbnail_downscales():
    photo = _make_photo_b64(800, 600)
    thumb, width, height = user_media_mod.make_thumbnail(photo)
    assert thumb is not None
    assert width <= 320 and height <= 320
    assert len(thumb) < len(photo)  # thumbnail, never the original
    assert user_media_mod.make_thumbnail("not-base64!!") == (None, 0, 0)
    assert user_media_mod.make_thumbnail("") == (None, 0, 0)


def test_pre_login_photo_not_attributed_to_any_user(tmp_accounts):
    photo = _make_photo_b64()
    rec = user_media_mod.record_photo(
        "00000000-0000-0000-0000-000000000000", photo)
    assert rec is not None and rec["account_id"] is None
    assert admin_users_mod.list_users() == []


def test_vision_endpoint_records_sent_photo(client, tmp_accounts,
                                            mail_capture):
    sess = _login(GMAIL_A, INSTALL_A, mail_capture)
    photo = _make_photo_b64(400, 300)
    r = client.post("/v1/vision",
                    json={"install_id": INSTALL_A, "image_base64": photo,
                          "message": "is photo mein kya hai?"},
                    headers=AUTH_A)
    assert r.status_code == 200, r.text
    assert user_media_mod.count_for_account(sess["account_id"]) == 1
    rows = admin_users_mod.list_users()
    assert rows[0]["media_count"] == 1
