"""Admin panel Users view — server side (owner order 2026-12-16
~10:22 PKT): "Admin panel par user ki Gmail show ho, user ka
naam show jo us ne naam rakha ho... User ka country show...
User ki chats... User ka data thoda sa show ho — us ka POORA
personal data hamare saath show NA ho, bas Gmail/email address
waghera show hona chahiye... thoda sa, SAFE tareeqe se."

The list/detail shapes here are the WHOLE contract: the panel
renders exactly these fields and nothing else. ALLOWED per user:
Gmail, display name (the name the user set), address_as (the
title PakGPT calls them — Boss/Sir/Brother), country (coarse
ISO code, NEVER exact location), chat list (titles + counts;
full turns in the detail view, for support/moderation), and
media the user VOLUNTARILY sent in chat (thumbnails only).

NEVER in these shapes: exact location, GPS, IP address,
contacts, phone numbers, date of birth, passwords, payment
info, device info. The server never geo-locates an IP, never
stores an IP here, and has no remote-camera capability at all —
the only media is what the user sent in chat (app/user_media.py).

Chat content: the turns are the chats the user had WITH PakGPT
in the app, synced in the account data blob. They are shown in
the admin detail view for support/moderation only (the owner's
explicit ask — "User ki chats... ke user kya kar raha hai"),
behind the PIN + the admin token, never exported, never used
for anything else.
"""
from . import accounts as accounts_mod
from . import user_media as user_media_mod

_CHAT_TITLES_SHOWN = 10


def _chat_titles(chats: list) -> list:
    titles = []
    for i, chat in enumerate(chats or []):
        if not isinstance(chat, dict):
            continue
        title = (chat.get("title") or "").strip()
        titles.append(title or f"Chat {i + 1}")
    return titles[:_CHAT_TITLES_SHOWN]


def _chats_of(account: dict) -> list:
    data = (account or {}).get("data") or {}
    chats = data.get("chats")
    if not isinstance(chats, list):
        return []
    return [c for c in chats if isinstance(c, dict)]


def user_row(account: dict) -> dict:
    """One row of the Users list — the limited fields only."""
    chats = _chats_of(account)
    settings = (account.get("data") or {}).get("settings") or {}
    if not isinstance(settings, dict):
        settings = {}
    return {
        "account_id": account.get("account_id"),
        "gmail": account.get("gmail"),
        "display_name": accounts_mod.display_name_for_account(account),
        "address_as": accounts_mod.normalize_address(
            settings.get("address_as")),
        "country": accounts_mod.country_for_account(account),
        "created_at": account.get("created_at"),
        "last_login_at": account.get("last_login_at"),
        "last_active": account.get("data_updated_at")
        or account.get("last_login_at"),
        "chat_count": len(chats),
        "chat_titles": _chat_titles(chats),
        "media_count": user_media_mod.count_for_account(
            account.get("account_id") or ""),
    }


def list_users() -> list:
    """Every connected account, newest login first. Never raises."""
    try:
        rows = [user_row(a) for a in accounts_mod.list_accounts()]
    except Exception:
        return []
    rows.sort(key=lambda r: (r.get("last_login_at") or ""), reverse=True)
    return rows


def user_detail(account_id: str) -> dict | None:
    """The full detail view for one account: the row + their chats
    (as the app stored them) + their sent media (thumbnails).
    None when the account does not exist."""
    if not account_id:
        return None
    account = None
    for acc in accounts_mod.list_accounts():
        if acc.get("account_id") == account_id:
            account = acc
            break
    if account is None:
        return None
    row = user_row(account)
    row["chats"] = _chats_of(account)
    row["media"] = [{
        "media_id": m.get("media_id"),
        "created_at": m.get("created_at"),
        "caption": m.get("caption") or "",
        "thumbnail_b64": m.get("thumbnail_b64"),
        "width": m.get("width"),
        "height": m.get("height"),
    } for m in user_media_mod.list_for_account(account_id)]
    return row
