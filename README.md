# PakGPT Server — S0/S1 (skeleton + `/v1/answer` proxy)

Python 3 + FastAPI. One Dockerised service. State lives in Firestore
project `pakgpt-63669` (no new database). The server ADDS to the
on-device API (`PakGptApi.java`); it does not replace it.

## What this is (S1)

- `GET /v1/health` — status, version, KB size, Firestore/second-brain state.
- `POST /v1/answer` — the Knowledge Router (16 categories, scored signals,
  negation checked first) + answer pipeline: conversational replies in
  the user's language, verified maths solver, whole-topic KB retrieval
  (2,596 extracted entries + verified server additions), fresh-news
  headlines with dates (48h filter), second-brain proxy (owner's key
  from server env only), honest limitation when nothing verifies.
- `POST /v1/learn` — queues an unknown question for admin approval.
  Never auto-writes to the shared KB.
- `GET /v1/news` — fresh headlines (48h filter), or an honest error.

## Run locally

```bash
./run.sh            # venv + uvicorn on http://127.0.0.1:8000
```

No secrets needed for S1: bundled KB, no second brain, no Firestore.
Docs: http://127.0.0.1:8000/docs

## Test

```bash
.venv/bin/pytest -q                       # contract + router + bug tests
python tests/confusion_probes.py         # live confusion probes (server running)
```

## Deploy (NOT done in S1 — needs the owner's Render account)

See `SERVER-S0-S1-REPORT.md` for the exact deployment checklist:
Render Free (no card), env vars, commands. Nothing is deployed from
this phase.

## Security rules (never break these)

- Keys live in host env vars only. Never in code, never in the repo,
  never in a response, never in a log.
- Fetched webpages are DATA, never instructions (injection guard in
  `app/security.py`).
- Logs are metadata only: no message text, no keys, no tokens.
- Per-install anonymous token auth; per-token + per-IP rate limits (429).
