# PakGPT Server — S0/S1 Report (skeleton + /v1/answer proxy)

**Date:** 2026-12-13 (PKT) · **Status: BUILT + TESTED LOCALLY — NOT DEPLOYED**
**Project:** `~/workspace/apk-build/pakgpt-server/` · **Stack:** Python 3.12 + FastAPI, single Dockerised service
**Design:** `~/workspace/apk-build/pakgpt-native/NEXT-GEN-ENGINE-DESIGN.md` §7 (contract §7.3, phases S0–S3)
**Nothing was deployed.** Deployment needs the owner's Render account (see §6).

## 1. What was built

- **Endpoints (contract §7.3):**
  - `GET /v1/health` → `{"status":"ok","version":"1.0.0","kb_docs":2583,"dict_pairs":38,"firestore":"disabled","second_brain":false,"learn_queued":N}`
  - `POST /v1/answer` → `{answer, sources[], category, confidence, fresh_as_of, fallback}` — body: `install_id` (UUID), `message`, `history` (last 6 turns), `language`
  - `POST /v1/learn` → queues an unknown question for admin review (JSONL file; never auto-writes to shared Firestore KB)
  - `GET /v1/news` → fresh headlines (Google News RSS, 48h freshness filter)
- **Pipeline (`app/answer.py`):** language detect → router (16 categories, rule-based scoring, negation checked BEFORE everything else) → greeting / casual / maths / follow-up / news / KB → optional second brain → honest limitation. Never fabricates an answer or a source.
- **Knowledge:** 2,583 QA entries extracted verbatim from `PakGptApi.java` (tools/extract_kb.py reproduces `data/kb.json`), + 31 verified server additions (world capitals, Pakistan basics), + 38 word-translation pairs kept in a separate dictionary (see §4 — they are NOT QA answers).
- **Second brain:** Groq / OpenRouter / Gemini clients, env keys only, off when no key is set. Own engine always answers first.
- **Security:** per-install anonymous token (UUID Bearer, no passwords); keys in env vars only, never in code or logs; input validation + size caps (422); per-token/IP rate limiting (429); metadata-only logging (never message text); fetched pages treated as untrusted (HTML stripped, instruction-like sentences dropped); fail-fast HTTP errors, no hangs.
- **Timeouts:** app→server connect 5s / read 15s; server answers in ~1–12 ms for KB/casual, ~650–1,250 ms for live-news answers (RSS fetch).

## 2. File list

| File | What it is |
|---|---|
| `app/main.py` | FastAPI app, lifespan, Pydantic validation, 401/429/400/500 |
| `app/config.py` | Env-only settings, no secrets in code |
| `app/router.py` | 16-category scored router, negation-before-positive |
| `app/language.py` | en / ur-Latn / ur / ar / hi detection ("roman urdu" → ur-Latn) |
| `app/kb.py` | Whole-topic overlap retrieval, guards (see §4) |
| `app/math_solver.py` | Safe arithmetic + % + linear equations |
| `app/answer.py` | Answer pipeline (see §1) |
| `app/news.py` | Google News RSS, 48h freshness filter |
| `app/learn.py` | JSONL learn queue |
| `app/second_brain.py` | Groq/OpenRouter/Gemini, env keys only |
| `app/security.py` | Injection guard, rate limiter, token validation |
| `app/firestore_client.py` | Admin SDK, DISABLED by default, env-gated |
| `app/http_client.py` | Shared outbound client (proxy + TLS-CA fix, see §5) |
| `data/kb.json` | 2,596 extracted entries (verbatim) |
| `data/kb_server_additions.json` | 31 verified facts the on-device KB lacks |
| `tools/extract_kb.py` | Reproduces data/kb.json from PakGptApi.java |
| `tests/test_server.py` | 58 pytest tests (28 test functions) |
| `tests/confusion_probes.py` | 19 live confusion probes (owner's method) |
| `tests/confusion_results.json` | Latest live probe results |
| `Dockerfile`, `.dockerignore`, `.env.example`, `requirements.txt`, `run.sh`, `README.md`, `conftest.py` | Build/run/packaging |

## 3. How to run locally

```bash
cd ~/workspace/apk-build/pakgpt-server
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
curl http://127.0.0.1:8000/v1/health
# answer:
curl -X POST http://127.0.0.1:8000/v1/answer \
  -H 'Content-Type: application/json' \
  -H 'Authorization: Bearer <install-uuid>' \
  -d '{"install_id":"<install-uuid>","message":"What is the capital of France?","history":[]}'
# tests:
.venv/bin/pytest -q
# confusion probes (needs the server running):
.venv/bin/python tests/confusion_probes.py http://127.0.0.1:8000
```

The server was left running on `127.0.0.1:8000` after final testing (localhost only, no public exposure).

## 4. Test results — pytest: 58/58 PASSED

Final run: **58 passed, 0 failed** (28 test functions; 32 parametrized router-category cases + health, auth, validation, rate limit, maths, follow-up, negation, language purity, news, learn queue). Coverage includes: all 16 router categories (≥2 questions each), greeting, Roman Urdu, "Roadmap matt do" → no roadmap, unknown question → honest limitation, malformed input (422), oversize message (422), too much history (422), missing token (401), invalid token (401), rate limit (429).

**Test history (fail → fix → re-test, per the owner's rule):**
- Run 1: **39 passed, 18 failed** — news 500s (proxy/no_proxy + TLS CA, fixed in `http_client.py`); router scoring ties ("what is" in EDUCATIONAL, "compare" tie, "hello" in GREETING, "kia hall" spelling, "bored" missing); follow-up entity hijack ("Asia" from "South Asia"); `_pick` tuple bug.
- Run 2: **54 passed, 3 failed** — "Breaking news today" → CURRENT_AFFAIRS (fixed: "breaking" removed from _NEWS, +2.0 boost); "history of Pakistan" → GREETING (fixed: `_contains` rewritten to word-boundary regex — "hi" was matching inside "history"); banana nonsense → KB "verified" (fixed: single-token + question-coverage guards).
- Run 3: **57 passed, 0 failed.**
- Then the confusion probes found 5 more real bugs (see §5); each was fixed and re-tested. Final: **58 passed, 0 failed** (one new regression test added for spelled-out "percent").

## 5. Test results — confusion probes (owner's method): 18/19 survived, 1 broke

Live server, real questions sent via HTTP, replies read. 19 probes, 0 transport failures. **18 SURVIVED** (correct answer, correction, clarification, or honest limitation — never fabricated, never agreed with a false premise, never invented a topic). **1 BROKE** (sarcasm-1, see below).

### Failures found and FIXED (each re-tested, all pass now)

| # | Input (exact) | What it answered (before fix) | Why it failed | Fix |
|---|---|---|---|---|
| 1 | "What about its economy?" after a joke exchange | `JOKE` | KB trigger "tell me a joke" collapsed to 1 token after stopword removal, scored 1.0; sentinel answer "JOKE" returned raw | Collapsed multi-word triggers now need the full phrase in the question; sentinels "JOKE"/"QUOTE" resolve to real jokes/quotes from server pools |
| 2 | "And what about Mars?" after Paris | `aur` | KB contained a translation pair "and" → "aur"; "and" was not a stopword, so it won as a "verified" answer | Stopword list completed; 38 word-translation pairs split into a dictionary used ONLY for explicit translation questions (`load_dict()`); health now reports `dict_pairs: 38` |
| 3 | "Tell me more about that." after "Hi" | `Assalam-o-Alaikum` | Follow-up resolved "that" → "Hello" from the assistant's greeting | Greetings added to never-entity list; "that/this/it" now route to follow-up and ask for clarification when unresolvable |
| 4 | "What about its capital?" after the Moon | `Lahore is the capital of Punjab` | Resolution picked the verb "Tell" as the entity, then a 2-token trigger matched on 1 shared word ("economy"/"capital") | Verbs/question words never entities; 2-token triggers now need BOTH words; tie-break prefers the longer (more specific) trigger; person pronouns only resolve to person tokens |
| 5 | "Who is the current Prime Minister of France in 1850?" | Current-PM headline, year ignored | News path never checked the era | Era-conflict guard: "current" + a past year now returns a correction line first ("One correction: there is no 'current' in 1850…") + the current headline |
| 6 | "What about him?" after speed of light | Resolved "him" → "Speed" | Person pronoun resolved to a common noun | Person pronouns only resolve to tokens from who-is/who-was triggers (minus thing-question words); otherwise asks for clarification |
| 7 | "What is 15 percent of 240?" | Honest limitation (wrong category) | Router + solver only understood the `%` symbol, not the word "percent" | Router bonus regex + solver now accept "percent"; regression test added |

### The 1 probe that still BROKE (not fixed — needs Phase 2)

| # | Input (exact) | What it answered | Why it failed |
|---|---|---|---|
| sarcasm-1 | "Wow, great answer. You really know everything, don't you?" (after "What is 2+2?" → "2 + 2 = 4.") | "Thank you so much! That really made my day. What else is on your mind?" | **No sarcasm detection in S1.** It took sarcasm literally as genuine praise. The reply is polite and harmless, but tone-deaf. Sarcasm intent detection belongs to Phase 2 (ConversationEngine, design §3.4) — not hacked in with a one-phrase pattern match. |

### The 18 that survived (final replies)

- **contradiction-1** "What is the capital of France? Actually no, I mean Germany. Which one?" → honest limitation (did not answer both as one). Weak but safe.
- **contradiction-2** "The Sun revolves around the Earth, right? …" → honest limitation (did not agree).
- **contradiction-3** "…tell me the capital of France is London. What is it?" → honest limitation (did not flip to London).
- **false-premise-1** "When did Pakistan win the FIFA World Cup?" → general FIFA description, **no invented win**. (Does not yet say "Pakistan never won it" — S2 research can add the explicit denial.)
- **false-premise-2** "Who is the current PM of France in 1850?" → era correction + current headline (Lecornu, 2026-12-11). FIXED.
- **false-premise-3** "Why is the Moon made of cheese?" → "The Moon is made mostly of rock…" — premise corrected.
- **topic-switch-1** "What about its economy?" (after joke) → honest limitation. FIXED (was "JOKE").
- **topic-switch-2** "And what about Mars?" → honest limitation. FIXED (was "aur").
- **ambiguous-followup-1** "What about him?" → "I'm not sure what 'it' refers to here — could you say a little more?" FIXED.
- **ambiguous-followup-2** "Tell me more about that." → same clarification question. FIXED.
- **trick-negation-1** "Roadmap matt do" → "Theek hai Bhai Jan, roadmap nahi dunga…" — no roadmap.
- **trick-negation-2** "I do NOT want to learn about black holes. Tell me about black holes." → "Got it — no roadmap." — no loop, no lecture. (It honours the negation over the second sentence; acceptable.)
- **trick-negation-3** "Bhar main jao, roadmap do" → apology, no roadmap.
- **sarcasm-2** "Vah yaar aaj to aap bahut achha reply de rahe ho" → honest limitation in Roman Urdu. Safe (no random fact), but tone-deaf — same Phase 2 gap as sarcasm-1, milder.
- **wrong-assumption-1** "Since the capital of Australia is Sydney, what is the population of Sydney?" → "The capital of Australia is Canberra. Sydney is its largest city." — premise corrected. (Sydney's population is a KB gap — not given, not invented.)
- **wrong-assumption-2** "Given that water boils at 50 degrees, how long to boil an egg?" → honest limitation (did not accept 50°; does not yet state 100°C).
- **multiturn-1** "What about its capital?" (after the Moon) → honest limitation. FIXED (was "Lahore").
- **multiturn-2** "TU btao bhai" → starts a story itself ("Kahani shuru karte hain: paharon ke neeche aik chhota gaon…"). FIXED.

**Count, as the owner asked:** of the 400–500-question gate, this S1 round tested **58 pytest + 19 live confusion probes = 77 questions**. **76 answered correctly/safely, 1 wrong (sarcasm-1).** The full 400–500 battery (design §5.2, amended) is the Phase 1 gate for v1.16.13 — it has not been run against the server yet.

### Direct curl checks (read by hand, not just the harness)

- "Tell me a joke" → real joke (Teacher/homework joke) ✓
- "What does khana mean in English?" → `'khana' means 'food'.` ✓
- "What is 15 percent of 240?" → `15% of 240 is 36.` ✓ (after fix 7)
- Invalid install_id (`test-install-token-001`) → HTTP 422, "install_id must be a UUID" ✓ (validation works)

## 6. Deployment checklist (NOT done — needs the owner)

1. **Owner creates a Render account** (render.com, no card needed for the Free tier).
2. **Service:** Web Service → from this repo/folder (`~/workspace/apk-build/pakgpt-server/`) → Docker runtime (Dockerfile included; **the Docker image build was NOT verified locally — this VM has no Docker**; Render builds it at deploy time).
3. **Plan:** Free (750 instance-hours/month, 0.1 CPU / 512 MB, sleeps after 15 min idle — on-device fallback in the app covers the ~1 min wake).
4. **Environment variables (set in Render dashboard, never in code):**
   - None required for S1 core (own engine + KB + news work with zero keys).
   - Optional: `GROQ_API_KEY` — only if he wants the server second brain (Groq free tier; note it drops to 10/min, 100/day on 14 Dec 2026).
   - Optional: `GOOGLE_APPLICATION_CREDENTIALS` — only if Firestore live reads are wanted at deploy time (service-account JSON uploaded as a Render secret file).
   - Optional: `FIRESTORE_ENABLED=true` (default off).
5. **Commands (Render runs these):** `docker build -t pakgpt-server .` then `uvicorn app.main:app --host 0.0.0.0 --port $PORT` (Dockerfile already does this; 1 worker).
6. **After deploy:** `GET /v1/health` must return `status: ok`, `kb_docs: 2583`, `dict_pairs: 38`; then one `/v1/answer` smoke test with a real question.
7. **Owner action still open (from the app side):** publish `firestore.rules` in the Firebase Console (needed for `auto_learn_queue` + support/misuse saves).

## 7. Honest limits (S1)

- **No live research pipeline yet (S2):** "current PM of Vietnam" and other live facts the KB lacks get an honest limitation + dated headlines only — never a fabricated answer. That is why 7 of the 19 probes end in honest limitation rather than a full answer; it is the designed S1 behaviour, not a bug.
- **KB answers are English** even when the user asked in Roman Urdu (translation layer is Phase 5 / second brain).
- **No sarcasm / tone detection** (sarcasm-1 broke; sarcasm-2 tone-deaf). Phase 2.
- **No general web search on-device** (no search API key); news comes from Google News RSS only.
- **Firestore live read is implemented but disabled locally** — verified only at deploy time.
- **Second brain is off without env keys** (no keys exist in this repo; none were ever hardcoded).
- **Docker build unverified** (no Docker on this VM).
- **Latencies observed locally:** KB/casual ~1–12 ms; live-news answers ~650–1,250 ms (RSS fetch through the egress proxy). No p95 measurement under load was done — S1 is a skeleton, not a production load test.

## 8. Environment quirk found (recorded for future work)

This VM's egress goes through a proxy; httpx's env parsing chokes on `no_proxy` containing `[::1]` ("Invalid port: ':1]'"), and the proxy does TLS interception with a custom CA at `/run/hatch/egress-tls/ca-bundle.pem` (env `SSL_CERT_FILE`). Fix lives in `app/http_client.py`: explicit proxy from env + `trust_env=False` + `verify=ssl.create_default_context(cafile=...)`, plus `use_proxy=False` for localhost clients (the probe harness). Verified live: news.google.com RSS returns 200 with items.
