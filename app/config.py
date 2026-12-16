"""PakGPT server — configuration from environment variables ONLY.

No secrets are stored in code or in this repo. Keys live in the host's
environment (Render/Cloud Run secret management) and are read here.
Variable NAMES are documented in .env.example; values are never printed
or logged anywhere in this service.
"""
import os

VERSION = "1.0.0-deploy-b4"

# Firestore project (state lives here; no new database).
FIREBASE_PROJECT_ID = os.environ.get("FIREBASE_PROJECT_ID", "pakgpt-63669")
# Set to "1" only when credentials are available on the HOST: a
# service-account FILE via GOOGLE_APPLICATION_CREDENTIALS, or the
# service-account JSON itself in FIREBASE_SERVICE_ACCOUNT_JSON
# (Railway/Render variable). Local S1 runs leave this unset and use
# the bundled KB.
FIRESTORE_ENABLED = os.environ.get("FIRESTORE_ENABLED", "0") == "1"

# Second-brain keys (owner's keys, server-side only). Absent = disabled.
# Never log these, never return them in a response, never put them in code.
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "")
OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")

# Free search layer (owner order 2026-12-13 ~18:23 PKT). Keys ONLY from
# the host env (Railway Variables) — never hardcoded, never in chat,
# never logged. Absent = that source is skipped silently; the server
# still works on the remaining free sources.
#   TAVILY_API_KEY — Tavily, 1,000 free credits/month, no card.
#   SERPER_API_KEY — Serper, 2,500 free Google queries, one-time.
TAVILY_API_KEY = os.environ.get("TAVILY_API_KEY", "")
SERPER_API_KEY = os.environ.get("SERPER_API_KEY", "")

# Upstream model choices (free tiers, Dec 2026).
GROQ_MODEL_PRIMARY = os.environ.get("GROQ_MODEL_PRIMARY", "openai/gpt-oss-120b")
GROQ_MODEL_FALLBACK = os.environ.get("GROQ_MODEL_FALLBACK", "openai/gpt-oss-20b")
# Groq vision model for /v1/vision (free tier, Dec 2026).
GROQ_VISION_MODEL = os.environ.get(
    "GROQ_VISION_MODEL", "meta-llama/llama-4-scout-17b-16e-instruct")

# Owner order 2026-12-16 ~08:14 PKT (Whisper-verified) REVERSING the
# 2026-12-15 ~22:14 removal: LIVE RESEARCH IS BACK in the answer
# path — ON by default. "Jo nakhre na kare, woh na bolo ke 'abhi
# mujhe nahi aa raha' — bas ye live research dikhaye, 'PakGPT
# researching' aur 'PakGPT working', phir 17-18 second ya ek minute
# ki thinking ke baad woh poora us ka jawab nikaal kar de." Deep
# Research flow (08:16): research -> analyze -> compose, like
# ChatGPT/DeepSeek, inside our own pipeline — no raw research
# shown, no links, no dumps. The answer arrives automatically in
# the same turn; the user never re-asks. Set RESEARCH_ENABLED=0 in
# the host env (Railway Variables) to turn the live path off again
# (kill-switch); the health endpoint reports this flag truthfully
# either way. Prices still come from the pinned KB table
# (app/prices.py), never invented. The background auto-learner
# (app/learn.py) still uses the research module OUTSIDE the answer
# path to verify queued questions — that is learning, not answering.
RESEARCH_ENABLED = os.environ.get("RESEARCH_ENABLED", "1") == "1"

# Auto-learning (owner order 2026-12-15 ~22:14 PKT, same voice note):
# the background worker in main.py verifies pending learn-queue
# records (research + >= 2 sources, admin still promotes to the KB).
# AUTO_LEARN_ENABLED=0 disables it; interval/batch bound its pace so
# it never burns the free search quotas in a burst.
AUTO_LEARN_ENABLED = os.environ.get("AUTO_LEARN_ENABLED", "1") == "1"
AUTO_LEARN_INTERVAL_S = float(os.environ.get("AUTO_LEARN_INTERVAL_S",
                                            "1800"))
AUTO_LEARN_BATCH = int(os.environ.get("AUTO_LEARN_BATCH", "3"))

# Timeouts (seconds) — contract: server answers <10s p95 cached.
SECOND_BRAIN_TIMEOUT = float(os.environ.get("SECOND_BRAIN_TIMEOUT", "10"))
NEWS_TIMEOUT = float(os.environ.get("NEWS_TIMEOUT", "8"))
RESEARCH_TIMEOUT = float(os.environ.get("RESEARCH_TIMEOUT", "10"))

# Rate limits (per hour) — 429 with Retry-After when exceeded.
RATE_LIMIT_PER_TOKEN = int(os.environ.get("RATE_LIMIT_PER_TOKEN", "60"))
RATE_LIMIT_PER_IP = int(os.environ.get("RATE_LIMIT_PER_IP", "120"))

# Request caps (contract §7.4).
MAX_MESSAGE_CHARS = 2000
MAX_HISTORY_TURNS = 6

# Paths.
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KB_PATH = os.path.join(BASE_DIR, "data", "kb.json")
LEARN_QUEUE_PATH = os.path.join(BASE_DIR, "data", "learn_queue.jsonl")
# Deploy E follow-up (2026-12-15): per-install session facts — the
# facts the user STATED, so the next turn remembers them even when
# the app sends no history. SESSION_FACTS_PATH env-overrides the
# default for tests; session_store.store_path() also re-checks the
# env on every call.
SESSION_FACTS_PATH = os.environ.get(
    "SESSION_FACTS_PATH",
    os.path.join(BASE_DIR, "data", "session_facts.json"))
# Round 2: LEARN_QUEUE_DIR (env) points the learn queue at a
# PERSISTENT directory (Railway Volume mounted at /data) so verified
# learning survives redeploys. Without it the repo default above is
# used. See app/learn.py queue_path().

# Server TTS (owner order 2026-12-16 ~06:57 PKT): POST /v1/tts
# speaks with OUR OWN Piper Fasih voice. TTS_MODEL_DIR env
# overrides the bundled model dir (tests point it at a temp dir);
# app/tts.py re-checks the env on every call.
TTS_MAX_CHARS = int(os.environ.get("TTS_MAX_CHARS", "600"))
TTS_RATE_PER_MINUTE = int(os.environ.get("TTS_RATE_PER_MINUTE", "30"))

# News RSS (Google News — same source the Android app uses).
NEWS_RSS_BASE = "https://news.google.com/rss"

# S2 live research (Wikipedia REST + Wikidata) — design §7 Phase 4.
# RESEARCH_TIMEOUT above is the app->second-brain budget; these are the
# per-fetch and total budgets for the research pipeline itself.
WIKI_REST_BASE = "https://en.wikipedia.org/api/rest_v1"
WIKI_SEARCH_API = "https://en.wikipedia.org/w/api.php"
WIKIDATA_API_BASE = "https://www.wikidata.org/w/api.php"
RESEARCH_TIMEOUT_S = 4
RESEARCH_DEADLINE_S = 10
RESEARCH_USER_AGENT = ("PakGPT-Server/1.0 "
                       "(https://github.com/g0881470-design/pakgpt-server)")
