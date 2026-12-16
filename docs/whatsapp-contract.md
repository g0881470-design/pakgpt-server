# Pak Nexus AI WhatsApp Contract — Cloud API Integration

**For:** the parent agent and the owner (server side is built; the
number + Meta setup are owner/parent steps, nothing is bought or
subscribed yet).
**Server:** `https://pakgpt-server-production.up.railway.app`
**Source of truth:** this document + `app/whatsapp.py` + `app/main.py`
(webhook + status endpoints). If the code and this doc disagree, the
code wins and this doc must be fixed.

**Status right now (16 Dec 2026): NOT connected.** No Meta account,
no number, no tokens exist yet. Nothing here shows "Connected" until
the webhook handshake is verified AND an outbound message succeeds —
the Beta fake-badge failure is forbidden.

---

## 1. What the server does (built, tested locally)

- `GET /v1/whatsapp/webhook` — Meta's verification handshake
  (`hub.mode=subscribe`, `hub.verify_token`, `hub.challenge`).
  Returns the challenge only when the verify token matches exactly,
  otherwise **403**. The handshake result is recorded in the durable
  status file.
- `POST /v1/whatsapp/webhook` — inbound messages. Verifies the
  `X-Hub-Signature-256` HMAC-SHA256 signature when
  `WHATSAPP_APP_SECRET` is set (401 on a bad signature), parses the
  payload, and handles it in a background task so Meta always gets
  `{ok: true}` immediately.
- `GET /v1/whatsapp/status` — public booleans/timestamps only (never
  secrets or user data). This is the ONLY source for any "Connected"
  badge: `connected` is true only when the module is configured AND
  the webhook handshake was verified AND the last outbound message
  did not fail. `GET /v1/health` includes the same status object.

### Message flows (all through the same `/v1/answer` brain)

| Inbound | Handling |
|---|---|
| Text | Routed to the engine with a per-number session (deterministic UUIDv5 install_id from the WhatsApp number — the number itself is never the session key), same pipeline/router/memory as the app. Reply is plain text, split into ≤4000-char chunks. |
| Voice note | Media downloaded → Groq Whisper (`whisper-large-v3`, existing `GROQ_API_KEY`) transcribes → engine answers → Fasih TTS (server-side, `app/tts.py`) → ffmpeg converts WAV → OGG/Opus → uploaded and sent as a WhatsApp voice message. Any step failing falls back to a text reply — never silence. |
| Photo | Media downloaded → `vision.answer_vision` → text reply. The photo thumbnail is recorded for the admin Users view ONLY when the sender is a logged-in account (see §5). |
| Anything else (sticker, document, location, …) | A polite reply in the user's language ("I can read text, voice notes and photos") — never silence. |

- Inbound dedup: the newest 2000 message IDs are remembered
  in-memory so a Meta retry never double-answers.
- History: the last 6 turns per number are kept (Firestore
  `whatsapp_links` when connected, else disk `whatsapp_links.json`)
  so a WhatsApp chat feels continuous; linking a Gmail is a
  placeholder for now — full account linking rides on the OTP
  account system when the app builder wires it.

## 2. Environment variables (Railway Variables)

| Variable | What it is |
|---|---|
| `WHATSAPP_ACCESS_TOKEN` | Meta Cloud API permanent access token for the number |
| `WHATSAPP_PHONE_NUMBER_ID` | The WhatsApp Business phone-number ID from Meta |
| `WHATSAPP_VERIFY_TOKEN` | A secret string the owner invents; Meta sends it back on the handshake |
| `WHATSAPP_APP_SECRET` | Meta app secret — enables HMAC signature verification (strongly recommended) |
| `WHATSAPP_GRAPH_VERSION` | Optional, default `v26.0` |
| `GROQ_API_KEY` | Already used by the server for Whisper STT (voice notes) |

Unconfigured (`WHATSAPP_ACCESS_TOKEN` or
`WHATSAPP_PHONE_NUMBER_ID` missing) → every send returns
`whatsapp_not_configured`, the webhook refuses the handshake, and
`connected` stays **false**. Nothing is faked.

## 3. The number — virtual, NOT Pakistan, NOT the owner's

Owner constraint (16 Dec ~10:33 PKT): his personal number/SIM is
**permanently off the table**. Pak Nexus AI's WhatsApp number must be a
**virtual number from another country (not Pakistan)**, e.g. US.

- **Route that actually works:** a Twilio US local number
  (**$1.15/month**; toll-free $2.15/month — secondary pricing pages,
  Nov/Dec 2026; confirm on Twilio's own pricing page before paying).
  WhatsApp verification needs an SMS **or voice-call** OTP to the
  number. Short-code SMS OTPs to VoIP numbers are often filtered
  out, so request the **voice-call code** and answer it (Twilio Dev
  Phone / browser softphone, or voicemail/forwarding) — that is the
  documented workaround. Free VoIP numbers are generally blocked
  for WhatsApp verification; a paid Twilio number is the honest
  route. **No account created, nothing spent** — parent go-ahead
  required first.
- **Meta Cloud API cost:** no subscription or setup fee. Inbound
  user messages are free; the first **1,000 service messages per
  business phone number per month are free**; after that, service
  replies are charged at the recipient-country utility rate
  (Pakistan utility/authentication **$0.0150/message**, marketing
  $0.0473 — rates effective 2026-10-01, checked Dec 2026).
  Small-scale use can stay free, but the number rental ($1.15/mo)
  and any beyond-free messages cost real money — the owner has no
  money, so this is reported plainly, not promised free.

### Owner steps (in order — parent asks at the right time)

1. Meta Business account + business portfolio ("The Unknown
   Interactive") + WhatsApp Business Account (WABA).
2. Twilio account + US virtual number ($1.15/mo) — payment method
   required by Twilio.
3. Register the number on WhatsApp via Meta, verify with the
   **voice-call** OTP.
4. Set display name **Pak Nexus AI** and profile photo **Logo 2** (green
   circle, white P, crescent moon and star) in WhatsApp Manager —
   free, no subscription.
5. Webhook URL
   `https://pakgpt-server-production.up.railway.app/v1/whatsapp/webhook`
   + verify token in Meta; set the four Railway Variables above.
6. Send a test message to the number; check `GET
   /v1/whatsapp/status` — only when `connected: true` may any UI
   show "Connected".

## 4. The verified tick — honest findings (16 Dec 2026)

The badge is now a **blue checkmark** (Meta replaced the old green
tick). There are **two routes**, and which one applies depends on
the setup:

### Route A — FREE: Official Business Account (OBA) — our route

Pak Nexus AI's number will live on the **WhatsApp Business Platform
(Cloud API)**, and for Platform numbers Meta grants the badge as
**Official Business Account status — no fee stated**. Meta's
developer documentation lists exactly five requirements (checked
against Meta's own pages, Nov 2026):

1. The business complies with the WhatsApp Business Messaging
   Policy.
2. Registered on the WhatsApp Business Platform for **at least 30
   days**.
3. The business portfolio that owns the number has completed
   **Business Verification** (proving the company exists, with
   documents, inside Meta Business Suite).
4. **Two-step verification** enabled on the number.
5. The number's **display name approved**.

Request it in WhatsApp Manager (Profile section) once all five
hold. Meta says a decision can take **up to 14 business days**.

### Route B — PAID: Meta Verified subscription — NOT our route

Meta Verified for business is a **paid monthly subscription**:
**$14.99 / $49.99 / $149.99 / $499.99 per month per number**
(Business Standard $14.99/mo — 1 verified channel, up to 4 linked
devices; prices are US list prices as read Nov–Dec 2026 and vary by
country; since Sep 2026 Meta also sells the same badge inside Meta
One bundles from $14.99/mo). It is sold inside the **WhatsApp
Business app**; it is not the route for a Cloud API number, and it
requires the applicant to be **18 or older** with full admin control
of the business portfolio.

### Blockers to report honestly — do NOT promise the tick

- **The owner is 17.** Meta Verified requires 18+. OBA itself
  lists no age, but Business Verification needs legal business
  documents for "The Unknown Interactive" — a 17-year-old without a
  registered company may not be able to complete it. This is the
  real blocker; it is the parent's call, not something to work
  around.
- **Business Verification needs documents** (registration
  certificate / tax document / utility bill / bank statement) and a
  business email on the business's own domain — generic Gmail
  addresses are commonly rejected.
- **30 days on the Platform first** — the tick cannot come on day
  one even if everything else is ready.
- **Logo 2 photo is free and easy** (profile photo in WhatsApp
  Manager) — that part has no blocker.
- Never subscribe to Meta Verified, never pay anything, without the
  parent's explicit go-ahead. The tick is **not** promised free and
  **not** promised at all until the requirements above are met.

## 5. Privacy boundaries (owner's own limits)

- The admin panel shows **only** photos/videos the user voluntarily
  sent in chat. There is **no remote camera viewing**, no activating
  a user's camera, ever.
- WhatsApp numbers are needed to reply, but are **never** exposed
  in admin Users responses or any public endpoint.
- Voice notes are transcribed to answer and are not stored beyond
  the reply flow.

## 6. Tests

`tests/test_whatsapp.py` covers: unconfigured status, handshake
(good/bad token), signature (good/bad/no-secret), status persistence
across restart, inbound parsing, stable per-number install_id,
message splitting, text end-to-end (mocked Graph POST), dedup,
send-failure marking not-connected, voice-note flow, STT-failure
text fallback, unsupported kinds, and the webhook/status/health
HTTP endpoints.
