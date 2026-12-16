# Pak Nexus AI Server API Contract — Accounts, OTP, Emails, Admin Users

**For:** the v1.16.30 app builder (account + OTP login screen) and the
admin-panel builder (Users view).
**Server:** `https://pakgpt-server-production.up.railway.app`
**Source of truth:** this document + `app/accounts.py`, `app/mailer.py`,
`app/admin_users.py`, `app/user_media.py`. If the code and this doc ever
disagree, the code wins and this doc must be fixed.

---

## 1. Auth — two different tokens, do not mix them

| Token | Shape | Used for |
|---|---|---|
| Install token | UUID (optionally `anon-` prefixed) | `Authorization: Bearer <install_id>` on `/v1/answer`, `/v1/vision`, `/v1/auth/*` (OTP, Google, password) |
| Session token | Opaque urlsafe string from `/v1/auth/otp/verify` | `Authorization: Bearer <session_token>` on `/v1/account/*`, `/v1/auth/logout` |

A session token is **not** a UUID — the server validates it by lookup,
never by shape. Sending a session token to an install-token endpoint
(or vice versa) returns **401**.

## 2. Auth — three ways in, one account

Login and signup each support **THREE** ways (owner order 16 Dec
~12:49 PKT, login spec update #2): **(a)** Sign up / log in with
Google, **(b)** Gmail + OTP, **(c)** Gmail + password. One Gmail =
one account **ACROSS all methods**: a Gmail that signed up with a
password cannot sign up again with Google/OTP (and vice versa) — it
goes to the login path. The session payload is the same shape for
every method: `{"ok": true, "session_token": "<opaque>",
"account_id": "<uuid>", "gmail": "...", "full_name": "..."|null,
"is_new_account": true|false, "expires_at": "<ISO>"}` plus
`auth_method` (`"otp"` / `"google"` / `"password"`).

### GET /v1/auth/account-exists?gmail=...
Auth: install token. Rate-limited like `/v1/answer`.
Success (200): `{"ok": true, "exists": true|false}`.
Errors: `422` for a non-Gmail address.
Purpose: the v1.16.30 login screen calls this with the typed Gmail
**before** sending any OTP — `exists: true` → show the **LOGIN**
screen (OTP code), `exists: false` → show the **SIGNUP** screen
(first time only). The Gmail is canonicalised, so every typed form
of the same mailbox gives the same answer.

### POST /v1/auth/otp/send
Auth: install token. Rate-limited like `/v1/answer`.
Request: `{"gmail": "user@gmail.com", "install_id": "<uuid>"}` (install_id optional).
Success (200): `{"ok": true, "resend_after_s": 60, "account_exists": true|false}`.
`account_exists` is the same signal as the endpoint above, returned
with the send so the app can route correctly even if it skipped the
check: `true` = this Gmail already has an account → LOGIN flow,
never a new account; `false` = first signup.
Errors:
- `422` — `gmail must be a Gmail address` (only `@gmail.com` / `@googlemail.com`, lowercase).
- `429` `rate_limited` + `Retry-After` header — 5 sends per Gmail per hour, or 60s resend cooldown.
- `503` `email_not_configured: OTP email needs a sender — set MAIL_MODE=smtp with SMTP_USER/SMTP_PASS (Gmail app password) or MAIL_MODE=resend with RESEND_API_KEY in Railway Variables` — the mail sender is **not configured yet** (see §6). No code is stored, no fake success.
- `502` `send_failed` — the mail sender failed.

Rules: the 6-digit code is **never** in any response — it travels only
inside the email. Code expiry 10 minutes, one use, max 5 attempts.

### POST /v1/auth/otp/verify
Auth: install token. Rate-limited like `/v1/answer`.
Request: `{"gmail": "...", "code": "123456", "install_id": "<uuid>", "full_name": "Muzamil Hussain Gupchani"}` (`full_name` optional — the real full name collected at signup, like on passport/ID).
Success (200): `{"ok": true, "session_token": "<opaque>", "account_id": "<uuid>", "gmail": "...", "full_name": "..."|null, "is_new_account": true|false, "expires_at": "<ISO>"}`.
Failures (HTTP 200 with `ok: false`, except bad Gmail):
- `{"ok": false, "error": "invalid_gmail"}` → **422** instead.
- `no_code` — no code was sent (or it was already used).
- `expired` — the 10 minutes passed; send a new code.
- `invalid_code` + `attempts_left` (4 → 0).
- `too_many_attempts` → **429** — 5 wrong tries locks this code; send a new one.

**OTP at signup is MANDATORY (owner order 16 Dec ~12:35 PKT):**
the account is created ONLY by a successful verify — `otp/send`
never creates an account, so an unverified signup leaves nothing
behind. The signup screen MUST collect the user's **full name**
(real full name, like on passport/ID) and send it as `full_name`
with the verify call; it is stored on the new account and shown
in `GET /v1/account/me`. A later login with a different
`full_name` does NOT overwrite the signup-time name (fill-only-
if-empty); a deliberate correction goes through Settings
(`settings.full_name` in the data blob, §3).

**One Gmail = one account, forever.** The Gmail is **canonicalised**
before it becomes the account key: lowercase, dots removed from the
local part, everything after `+` removed, `googlemail.com` →
`gmail.com`. Gmail itself treats `m.u.z+tag@googlemail.com` and
`muz@gmail.com` as the same mailbox, and so does the server — every
typed form returns the **same** `account_id` (`is_new_account:
false`) and links the new install_id. There is no way to create a
second account for a Gmail. Accounts created before this fix under
a dotted / +tagged / googlemail key are found by canonical scan and
re-keyed under the canonical Gmail (data preserved, old key
deleted). The stored `gmail` is the canonical form; `gmail_display`
keeps the form the user first typed. Session lifetime: **30 days**.

### POST /v1/auth/google — Sign up / log in with Google
Auth: install token. Rate-limited like `/v1/answer`.
Request: `{"id_token": "<Google ID token>", "install_id": "<uuid>", "full_name": "..."}` (`full_name` optional override — the Google profile `name` claim is the real full name by default).
Success (200): `{"ok": true, "session_token": "<opaque>", "account_id": "<uuid>", "gmail": "...", "full_name": "..."|null, "is_new_account": true|false, "auth_method": "google", "account_exists": true|false, "expires_at": "<ISO>"}`.
Flow: the app gets the ID token from Google Sign-In on the device
and sends it here; the server verifies it against Google
(audience = `GOOGLE_CLIENT_ID`) and trusts ONLY the verified
claims — the Gmail (must be verified by Google) and the real full
name from the Google profile. Same one-Gmail-one-account rule as
OTP: a Google Gmail that already has an account returns that ONE
account (login, `is_new_account: false`, data safe); a new Gmail
creates exactly one account. A raw client claim is never trusted.
Errors:
- `503` `google_not_configured` — no `GOOGLE_CLIENT_ID` set yet
  (Railway Variables; see §6). The app must hide/disable the
  Google button until this endpoint stops returning 503.
- `401` `invalid_token` — bad / expired / wrong-audience token.
- `422` `email_not_verified` — Google has not verified the Gmail.
Setup (owner/parent step): create a Google OAuth client ID for the
app (Google Cloud Console → APIs & Services → Credentials → OAuth
client ID, Android) and set `GOOGLE_CLIENT_ID` in Railway
Variables. No other Google setup is needed server-side.

### POST /v1/auth/signup — Sign up with Gmail + full name + password
Auth: install token. Rate-limited like `/v1/answer`.
Request: `{"gmail": "...", "full_name": "Muzamil Hussain Gupchani", "password": "********", "install_id": "<uuid>"}`.
`full_name` is REQUIRED (real full name, like on passport/ID);
password minimum **8** characters, maximum 72 bytes.
Success (200): the session payload (`is_new_account: true`,
`auth_method: "password"`, `account_exists: false`).
**Password storage:** the password is stored ONLY as a **bcrypt
hash** server-side — never plaintext, never in logs. There is no
endpoint that returns a password, and no log line contains one.
Existing Gmail (HTTP 200, `ok: false`): `{"ok": false, "error":
"account_exists", "account_exists": true}` — never a second account,
never an overwrite of the existing password. The app shows its
"Already have an account? Log in" path and the user logs in with
`POST /v1/auth/login` instead — the server accepts a login right
after a signup attempt on an existing Gmail.
Errors: `422` bad Gmail / `invalid_full_name` / `password_too_short`
/ `password_too_long`; `503` `password_unavailable` if bcrypt is
missing on the server (never a plaintext fallback).

### POST /v1/auth/login — Log in with Gmail + password
Auth: install token. Rate-limited like `/v1/answer`.
Request: `{"gmail": "...", "password": "********", "install_id": "<uuid>"}`.
Success (200): the session payload (`is_new_account: false`,
`auth_method: "password"`, `account_exists: true`).
Failures (HTTP 200 with `ok: false`): `invalid_credentials` +
`attempts_left` — the SAME error for a wrong password, an unknown
Gmail, and an account with no password set, so the endpoint never
reveals whether a Gmail exists or has a password.
**Lockout:** 5 failed password attempts lock the Gmail for **15
minutes** — `429` `account_locked` + `Retry-After` header (the right
password is refused while locked). A successful login clears the
counter; a password reset also clears it.
Errors: `422` bad Gmail; `503` `password_unavailable`.

### POST /v1/auth/password/reset — Forgot password via Gmail OTP
Auth: install token. Rate-limited like `/v1/answer`.
Flow: (1) the app sends a code with the existing `POST
/v1/auth/otp/send`; (2) the app calls this endpoint with
`{"gmail": "...", "code": "123456", "new_password": "********",
"install_id": "<uuid>"}`. The code is verified with the SAME
expiry / attempts / one-use rules as login (10 minutes, max 5
attempts, one use).
Success (200): the session payload — the user is logged straight
in after the reset, and any password lockout is cleared. A
Google-only or OTP-only account GAINS a password this way; the
reset never creates an account.
Errors: `404` `account_not_found` (the Gmail has no account yet —
show signup instead); `422` bad Gmail / `password_too_short` /
`password_too_long`; `429` `too_many_attempts` (code exhausted —
send a new one); `503` `password_unavailable`; `no_code` /
`expired` / `invalid_code` as HTTP 200 `ok: false` (same as OTP
verify).

### v1.16.30 login flow — app spec (owner order 16 Dec ~10:41 PKT)

Signup happens **ONCE** per Gmail; every time after that it is
**LOGIN only** — signup must never appear again for that Gmail.

1. App launch: if a stored session token is valid (`GET
   /v1/account/me` → 200), go straight in — no login screen at all.
2. No session: ask for the Gmail, then call `GET
   /v1/auth/account-exists?gmail=...`.
   - `exists: true` → show the **LOGIN** screen: three ways —
     "Log in with Google", Gmail + OTP code ("Welcome back — we
     sent a code to your Gmail" → `POST /v1/auth/otp/send` →
     `POST /v1/auth/otp/verify`), or Gmail + password (`POST
     /v1/auth/login`) — then restore with `GET /v1/account/data`.
     "Forgot password?" → send an OTP code (`POST
     /v1/auth/otp/send`) → `POST /v1/auth/password/reset` with
     the code + new password.
   - `exists: false` → show the **SIGNUP** screen (first time
     only): three ways — "Sign up with Google", Gmail + full name
     + OTP (same OTP flow; verify returns `is_new_account:
     true`), or Gmail + full name + password (`POST
     /v1/auth/signup`, returns `is_new_account: true`). The
     signup screen shows a login option underneath ("Already have
     an account? Log in") — if the Gmail already has an account,
     `POST /v1/auth/signup` answers `account_exists` and the app
     switches to the login screen; `POST /v1/auth/login` then
     works on the same Gmail.
3. The app must remember locally that this device has an account
   (stored Gmail / "has_account" flag) so that on a fresh install
   the flow still starts at step 2 (existence check), never at a
   signup form for a Gmail that already exists.
4. A signup attempt with an existing Gmail is **not** an error and
   **not** a new account: the server treats it as login (same OTP
   flow, same account, `is_new_account: false`, all data intact).
5. Data safety: after login, `GET /v1/account/data` restores chats,
   memory, settings (incl. `address_as` — Boss/Sir/Brother) and
   voice choice. Nothing is lost on reinstall.
6. **Google Sign-Up button** (owner order 16 Dec ~12:35 PKT): the
   login screen also offers "Sign up with Google" — the app does
   Google Sign-In on the device, sends the ID token to `POST
   /v1/auth/google`, and the server verifies it (same
   one-Gmail-one-account rule: a Google Gmail that already has an
   account logs in, never a duplicate). The signup screen collects
   the user's **full name** (real full name, like on passport/ID)
   and sends it as `full_name` with OTP verify; Google sign-ups
   take the name from the Google profile automatically. Hide the
   Google button while `POST /v1/auth/google` returns `503
   google_not_configured`.

## 3. Account data — restore after reinstall

### GET /v1/account/me
Auth: session token.
Returns: `{"account_id", "gmail", "gmail_display", "full_name", "created_at", "last_login_at", "install_ids": [...], "store": "firestore"|"disk"}`.

### GET /v1/account/data
Auth: session token.
Returns: `{"data": {"chats": [], "memory": {}, "settings": {}, "voice": null}, "updated_at": "<ISO>"|null}` — the **full restore blob**. App deleted + reinstalled + same Gmail login = this returns everything, nothing lost. Empty defaults when nothing was saved yet.

### POST /v1/account/data
Auth: session token.
Request: `{"data": {...}}` — replaces the whole blob. **2 MB cap** (`413 data_too_large`), non-dict → `422 invalid_data`.
The app calls this whenever local data changes (and on login, to merge).
Errors: `401` bad/expired session.

### POST /v1/auth/logout
Auth: session token. Returns `{"ok": true}`. The token stops working;
the account and its data stay — logging in again restores everything.

### The data blob — fields the server understands

| Field | Meaning |
|---|---|
| `chats` | List of chats as the app stores them (`{title, turns, ...}` — the app's shape, passed through opaquely). Shown in the admin Users view (support/moderation). |
| `memory` | Server-side memory facts (`{name, city, ..., prefs: {...}}`). Mirrored from the pipeline on every answer, so a name learned in one chat survives a new chat AND a reinstall. |
| `settings.address_as` | What Pak Nexus AI calls the user: `Boss` / `Sir` / `Brother` / `Bhai Jan` / `Bhai` / custom name (max 30 chars). User-changeable in Settings, or by saying "Mujhe Boss bulao" in chat. Greetings use it ("Hi Pak Nexus AI" → "Hi Boss!"). |
| `settings.display_name` | The name the user chose for themselves (max 50 chars). Shown in the admin Users view. Falls back to `full_name`, then `memory.name`, when unset; the Gmail local-part is never used as a name. |
| `settings.full_name` | The user's REAL full name (max 100 chars, like on passport/ID). Collected at signup (`full_name` on OTP verify, or the Google profile name on Google sign-up); an explicit edit here corrects the stored name. Also shown in the admin Users view via the display-name fallback. |
| `settings.country` | Coarse country, ISO 3166-1 alpha-2 (`PK`, `US`, ...), from the device SIM/locale. **Only the country — never city, GPS, or IP.** The server never geo-locates an IP and never stores anything finer. Invalid/missing → shown as unknown, never guessed. |
| `voice` | Voice choice (e.g. `"fasih"`). |

## 4. Occasional Pak Nexus AI emails (admin-only)

### POST /v1/admin/announce
Body: `{"subject": "...", "body": "...", "gmail": "user@gmail.com"|null, "broadcast": false, "admin_token": "<PAKGPT_ADMIN_TOKEN>"}`.
- Single Gmail: sends to that account (`404 account_not_found` when unknown).
- `broadcast: true`: sends to **every** account. Server-enforced **minimum 72 hours between broadcasts** — a few times a week at most (`429 too_soon` + `Retry-After`).
- `422 empty_content` when subject/body is empty; `401` when the admin token is wrong/missing; `502 send_failed` when the mail sender fails.
- Response: `{"ok": true, "sent": N, "failed": M, "recipients": N}`.
- Unset `PAKGPT_ADMIN_TOKEN` on the server = endpoint disabled (401 always).

## 5. Admin Users view (admin-only)

The panel's server action calls these — the panel never reads the
`accounts` Firestore collection directly (rules deny public-key reads
of it, by design). Same `PAKGPT_ADMIN_TOKEN` as §4, sent as the
`X-Admin-Token` header or `?admin_token=` query parameter.

### GET /v1/admin/users
Returns: `{"ok": true, "store": "firestore"|"disk", "total": N, "users": [...]}`.
One row per connected account, newest login first:
`{"account_id", "gmail", "display_name", "address_as", "country", "created_at", "last_login_at", "last_active", "chat_count", "chat_titles": ["...", ...] (max 10), "media_count"}`.

### GET /v1/admin/users/{account_id}
Returns: `{"ok": true, "user": {...row..., "chats": [...as stored...], "media": [...]}}`.
`404 account_not_found` when unknown.
One media item: `{"media_id", "created_at", "caption", "thumbnail_b64" (JPEG, max 320 px), "width", "height"}`.

**Boundary (owner's order, non-negotiable):** these endpoints return
ONLY the fields above. Never exact location, GPS, IP address,
contacts, phone numbers, date of birth, passwords, payment info, or
device info. Media is ONLY photos the user voluntarily sent in chat
(via `/v1/vision`, stored as thumbnails) — there is **no remote
camera viewing and no activating a user's camera, ever**; this service
has no such capability anywhere.

## 6. Mail sender — the owner step (not configured yet)

OTP + announcement emails share one sender (`app/mailer.py`), free
routes only. Until one is configured, OTP send returns `503
email_not_configured` and announcements fail — nothing is faked.
- **Gmail SMTP (recommended):** Railway Variables `MAIL_MODE=smtp`,
  `SMTP_USER=<gmail>`, `SMTP_PASS=<Gmail app password>`. The app
  password is entered by the owner through the secure card only —
  never in chat, never the account password.
- **Resend free tier:** `MAIL_MODE=resend`, `RESEND_API_KEY=<key>`.
- Default `MAIL_FROM`: `Pak Nexus AI <noreply@pakgpt.app>`.

## 7. Durability — the Railway Variables that must be set

Without these, accounts, OTP records, sessions, account data,
learned KB entries and sent-media records live on the container's
disk and **do not survive a redeploy**:
- `FIRESTORE_ENABLED=1`
- `FIREBASE_SERVICE_ACCOUNT_JSON=<the service-account JSON>` (Railway Variables; the key file lives at `~/workspace/apk-build/firebase/pakgpt-service-account.json` — never shared or printed)
- `PAKGPT_ADMIN_TOKEN=<admin token>` (enables §4 + §5)
- Mail sender variables from §6 (enables OTP delivery + announcements)
- `GOOGLE_CLIENT_ID=<Google OAuth client ID>` (enables Google Sign-Up, §2; without it `POST /v1/auth/google` answers `503 google_not_configured`)

## 8. Error summary

| Status | Meaning |
|---|---|
| 401 | Missing/wrong bearer token, or invalid/expired session, or wrong admin token |
| 404 | Account not found (admin detail, password reset) |
| 413 | Account data blob over 2 MB |
| 422 | Bad Gmail, bad data, empty announcement content, `invalid_full_name`, `password_too_short` / `password_too_long` |
| 429 | Rate limited (OTP sends/attempts, password lockout `account_locked`, broadcasts too soon) — honour `Retry-After` |
| 502 | Mail sender failed |
| 503 | Mail sender not configured (`email_not_configured`), Google not configured (`google_not_configured`), bcrypt missing (`password_unavailable`) |
