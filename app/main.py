"""Pak Nexus AI server — FastAPI app (design §7.3 contract).

Endpoints (contract):
  GET  /v1/health   -> status, version, kb_docs, firestore, second_brain
  POST /v1/answer   -> router category + answer + sources + confidence
  POST /v1/learn    -> queue an unknown question (admin approval later)
  POST /v1/research -> OUR OWN research/learn API (owner order
                       2026-12-20 ~18:33 PKT): research a question
                       through our engine, same gates as the learner
  GET  /v1/news     -> fresh headlines (48h filter)

Auth: per-install anonymous token (Bearer). No passwords, no accounts.
Account login (owner order 2026-12-16 ~10:06 PKT): one Gmail = one
account, OTP code by email, session token — see /v1/auth/* and
/v1/account/* (app/accounts.py). Rate limiting: per token + per IP,
429 with Retry-After.
Logging: metadata only — never message text, never keys, never tokens.
Timeouts: the app gives up after 15s; this service answers KB questions
in milliseconds and fails fast on upstream errors (no hangs).

Public API (owner order 2026-12-14 ~08:32 PKT): the same endpoints
under /api/v1/* with per-developer API keys — see app/public_api.py.
No signup yet (owner decision D5); keys are issued by the owner.
"""
import json
import threading
import time
import uuid

from contextlib import asynccontextmanager

from fastapi import BackgroundTasks, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field, field_validator

from . import accounts as accounts_mod
from . import admin_users as admin_users_mod
from . import whatsapp as whatsapp_mod
from . import answer as answer_mod
from . import cache as cache_mod
from . import config, firestore_client, google_auth as google_auth_mod, image_engine, imagegen, kb, learn, news as news_mod, self_learn as self_learn_mod
from . import music_api
from . import music_genres as music_genres_mod
from . import music_jobs as music_jobs_mod
from . import public_api
from . import research_engine as research_engine_mod
from . import search as search_mod
from . import second_brain
from . import session_store as session_store_mod
from . import sft_bank as sft_bank_mod
from . import tts as tts_mod
from . import video_api
from . import video_jobs as video_jobs_mod
from . import video_scenes as video_scenes_mod
from . import vision as vision_mod
from . import dictionary as dictionary_mod
from . import study as study_mod
from .language import detect_language, reply_language
from .security import RateLimiter, is_valid_install_token, meta_log

# Security guard v1 (owner order 2026-12-22): optional by design — the
# app must boot even if guard.py is missing or broken.
try:
    from . import guard as guard_mod
except Exception:  # pragma: no cover - guard is optional by design
    guard_mod = None

app = FastAPI(title="Pak Nexus AI Server", version=config.VERSION)
# Public API (owner order 2026-12-14 ~08:32 PKT): /api/v1/* with
# per-developer API keys — the same engine, a second auth door.
app.include_router(public_api.router)
# Video (owner order 2026-12-14 ~12:41 PKT): /v1/video — async
# render jobs on the own code renderer. Registry starts empty
# (clip 1 awaits owner approval); the route answers honestly.
app.include_router(video_api.router)
# Music (owner order 2026-12-14 ~14:33 PKT, Stage 1 live
# 2026-12-14 ~15:00 PKT after the owner loved the PoC tracks):
# /v1/music — async jobs on the own synth engine (instrumental
# only, vocal=False). Five genres live, no voices yet.
app.include_router(music_api.router)
_limiter = RateLimiter(config.RATE_LIMIT_PER_TOKEN, config.RATE_LIMIT_PER_IP)
# Server TTS (owner order 2026-12-16 ~06:57 PKT): its own
# per-minute limiter — voice is a heavier resource by design.
_tts_limiter = tts_mod.PerMinuteLimiter(config.TTS_RATE_PER_MINUTE)


def _guard_auth(ip: str, kind: str, key: str, ok: bool) -> None:
    """Security guard v1: IP-level login-attempt tracking (OTP +
    password). A good login clears the IP's fail streak; 5 fails in
    10 minutes block the IP for 30 minutes + raise an alert. No-op
    when the guard is off. Never raises out of here."""
    if guard_mod is None:
        return
    try:
        if ok:
            guard_mod.GUARD.record_auth_success(ip)
        else:
            guard_mod.GUARD.record_auth_fail(
                ip, kind, guard_mod.hash_key(key or ""))
    except Exception:
        pass


# Security guard v1 (owner order 2026-12-22): probe/attack detection
# on URL path+query for every request. Bodies are never scanned, so
# chat/answer text can never trip it. Fail-open: a missing guard
# lets everything through, and the guard itself never raises.
@app.middleware("http")
async def _security_guard_middleware(request: Request, call_next):
    if guard_mod is None:
        return await call_next(request)
    return await guard_mod.guard_middleware(request, call_next)

# In-process latency tracker (metadata only — never message text).
# Last 200 /v1/answer latencies; p50/p95 are reported on /v1/health.
_LATENCIES: list[int] = []


def _record_latency(ms: int):
    _LATENCIES.append(ms)
    if len(_LATENCIES) > 200:
        _LATENCIES.pop(0)


def _latency_stats() -> dict:
    if not _LATENCIES:
        return {"n": 0, "p50_ms": None, "p95_ms": None}
    ordered = sorted(_LATENCIES)
    n = len(ordered)
    return {
        "n": n,
        "p50_ms": ordered[min(n - 1, int(0.5 * n))],
        "p95_ms": ordered[min(n - 1, int(0.95 * n))],
    }


# Auto-learner worker (owner order 2026-12-15 ~22:14 PKT): a daemon
# thread that verifies pending learn-queue records in the background
# (learn.process_pending) — research OUTSIDE the answer path. Stats
# are module-level so /v1/health can report them. The thread never
# blocks startup and never raises out of the loop.
_LEARN_STATS = {"enabled": False, "last_run": None, "processed": 0,
                "approved": 0, "failed": 0, "ticks": 0}
_LEARN_STOP = threading.Event()
_LEARN_THREAD = None


def _auto_learn_tick() -> dict:
    """One worker tick: process the pending learn queue, then
    record the heartbeat. last_run updates on EVERY tick — a
    running loop with an empty queue must not look dead (live
    16 Dec ~10:00 PKT: last_run=null with an idle-but-alive loop
    was indistinguishable from a dead one, and the owner was
    right to call it a feature in name only). ticks counts every
    loop pass so /v1/health proves the loop is alive even when
    the queue is empty. Never raises.

    SELF-LEARN (owner order 2026-12-20 ~07:43 PKT): the learner
    must learn UNLIMITED things per day, 24/7, never stop — and
    everything it learns must go LIVE via the server. With 0 users
    the queue was always empty, so the tick did nothing. Now the
    tick FIRST fills the batch with the learner's OWN topic
    questions (self_learn.queue_next_questions — only the room the
    user queue leaves, so user questions always get priority),
    then process_pending verifies + promotes them through the SAME
    guards as user questions, then advance() moves each topic past
    its question. A tick that learns nothing because the queue is
    empty is a tick wasted — the curriculum is the backlog now.
    """
    stats = {"processed": 0, "approved": 0, "learned": 0,
             "failed": 0, "skipped": 0}
    try:
        # (selflearn3.1) Recover Firestore KB entries a failed
        # startup load missed — no-op unless the load failed, at
        # most one retry a minute inside the refresh itself.
        try:
            stats["kb_refreshed"] = kb.maybe_refresh_firestore_entries()
        except Exception:
            pass
        try:
            queued = self_learn_mod.queue_next_questions(
                config.AUTO_LEARN_BATCH)
        except Exception:
            queued = []
        stats = learn.process_pending(config.AUTO_LEARN_BATCH)
        try:
            self_stats = self_learn_mod.advance(queued)
        except Exception:
            self_stats = {"advanced": 0, "learned": 0}
        stats["self_learned"] = self_stats.get("learned", 0)
        stats["self_advanced"] = self_stats.get("advanced", 0)
    except Exception:
        pass
    _LEARN_STATS["processed"] += stats.get("processed", 0)
    _LEARN_STATS["approved"] += stats.get("approved", 0)
    _LEARN_STATS["failed"] += stats.get("failed", 0)
    _LEARN_STATS["ticks"] = _LEARN_STATS.get("ticks", 0) + 1
    from datetime import datetime, timezone as _tz
    _LEARN_STATS["last_run"] = datetime.now(_tz.utc).isoformat()
    if stats.get("processed"):
        meta_log("auto_learn",
                 "processed=" + str(stats["processed"]),
                 "approved=" + str(stats["approved"]),
                 "failed=" + str(stats["failed"]))
    return stats


def _auto_learn_loop() -> None:
    while not _LEARN_STOP.is_set():
        try:
            _auto_learn_tick()
        except Exception:
            pass
        _LEARN_STOP.wait(config.AUTO_LEARN_INTERVAL_S)


def _start_auto_learn() -> bool:
    global _LEARN_THREAD
    if not config.AUTO_LEARN_ENABLED:
        return False
    if _LEARN_THREAD is not None and _LEARN_THREAD.is_alive():
        return False
    _LEARN_STOP.clear()
    _LEARN_STATS["enabled"] = True
    _LEARN_THREAD = threading.Thread(target=_auto_learn_loop,
                                    daemon=True, name="auto-learn")
    _LEARN_THREAD.start()
    return True


def _stop_auto_learn() -> None:
    _LEARN_STOP.set()
    _LEARN_STATS["enabled"] = False


@asynccontextmanager
async def lifespan(_app: FastAPI):
    fs = firestore_client.init()
    kb.load_kb()  # AFTER Firestore init, so live KB entries merge in.
    # POISON PURGE (owner order 2026-12-16 ~14:42 PKT): two
    # casual-chat learns were TikTok/song dumps served live as
    # verified facts. Purge them at every startup — before the
    # auto-learner worker starts (below) — so a redeploy
    # deterministically removes poison even if the disk store
    # survives it.
    _purged = learn.purge_poison_denylist()
    meta_log("poison_purge", "queue=" + str(_purged.get("queue", 0)),
             "kb=" + str(_purged.get("kb", False)),
             "sft=" + str(_purged.get("sft", 0)))
    # VIDEO-DEBRIS PURGE (selflearn4, 2026-12-20): a learned KB
    # entry whose answer carries a YouTube-title fragment (the
    # Rushdie learn, 20 Dec 08:59 PKT) is removed and its question
    # re-queued for a clean re-learn under the hardened strip.
    _debris = learn.purge_debris_entries()
    meta_log("debris_purge", "purged=" + str(_debris.get("purged", 0)),
             "requeued=" + str(_debris.get("requeued", 0)))
    meta_log("startup", "version=" + config.VERSION,
             "kb_docs=" + str(len(kb.load_kb())),
             "firestore=" + ("connected" if fs else "disabled"),
             "learn_queue=" + str(learn.queue_count())
             + " (" + learn.queue_mode() + ")")
    # Video worker: recover jobs a dead process left mid-render,
    # then start the FIFO worker (one renderer at a time).
    stuck = video_jobs_mod.recover_stuck_jobs()
    started = video_jobs_mod.start_worker()
    meta_log("video_startup", "stuck_recovered=" + str(stuck),
             "worker=" + ("started" if started else "off"),
             "scenes_live=" + str(len(video_scenes_mod.live_scene_ids())))
    # Music worker: same pattern — recover, then start the FIFO
    # worker (one synth render at a time).
    mstuck = music_jobs_mod.recover_stuck_jobs()
    mstarted = music_jobs_mod.start_worker()
    meta_log("music_startup", "stuck_recovered=" + str(mstuck),
             "worker=" + ("started" if mstarted else "off"),
             "genres_live=" + str(len(music_genres_mod.live_genre_ids())),
             "voices_live=" + str(len(music_genres_mod.live_voice_ids())))
    # Self-learner curriculum (owner order 2026-12-20 ~07:43 PKT):
    # seed the learner's OWN topics before the worker starts — it
    # must never idle for lack of user questions. Seeding only
    # adds NEW topics, never resets progress. Never blocks boot.
    try:
        _seeded = self_learn_mod.ensure_seeded()
        meta_log("self_learn_startup",
                 "topics=" + str(_seeded.get("total", 0)),
                 "added=" + str(_seeded.get("added", 0)))
    except Exception:
        pass
    # Auto-learner (owner order 2026-12-15 ~22:14 PKT): verify the
    # pending learn queue in the background, every AUTO_LEARN_INTERVAL_S.
    lstarted = _start_auto_learn()
    meta_log("auto_learn_startup",
             "worker=" + ("started" if lstarted else "off"),
             "research_enabled=" + str(config.RESEARCH_ENABLED),
             "learn_queued=" + str(learn.queue_count()))
    yield
    video_jobs_mod.stop_worker()
    music_jobs_mod.stop_worker()
    _stop_auto_learn()


app.router.lifespan_context = lifespan


# ---------------------------------------------------------------------------
# Request models (contract §7.3 + §7.4 validation).
# ---------------------------------------------------------------------------

class Turn(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    text: str = Field(max_length=config.MAX_MESSAGE_CHARS)


class AnswerRequest(BaseModel):
    install_id: str
    message: str = Field(min_length=1, max_length=config.MAX_MESSAGE_CHARS)
    history: list[Turn] = Field(default_factory=list, max_length=config.MAX_HISTORY_TURNS)
    language: str | None = None
    category: str | None = None  # router hint from the client; server re-routes
    client_version: str | None = None

    @field_validator("install_id")
    @classmethod
    def _install_id(cls, v):
        if not is_valid_install_token(v):
            raise ValueError("install_id must be a UUID (optionally anon- prefixed)")
        return v


# Account + OTP login (owner order 2026-12-16 ~10:06 PKT) and the
# occasional-email endpoint (~10:09 PKT). OTP endpoints authenticate
# with the install token (like /v1/answer); the account-data and
# logout endpoints authenticate with the opaque session token from
# /v1/auth/otp/verify — NOT an install token (see _session_bearer).
class OtpSendRequest(BaseModel):
    gmail: str = Field(min_length=1, max_length=254)
    install_id: str | None = None


class OtpVerifyRequest(BaseModel):
    gmail: str = Field(min_length=1, max_length=254)
    code: str = Field(min_length=6, max_length=6)
    install_id: str | None = None
    # Real full name collected at signup (owner order 2026-12-16
    # ~12:35 PKT, like on passport/ID) — stored with the new
    # account; ignored for an existing account that already has
    # one.
    full_name: str | None = None


class GoogleAuthRequest(BaseModel):
    id_token: str = Field(min_length=1)
    install_id: str | None = None
    # Optional override for the Google profile name (rare — the
    # Google "name" claim is the real full name by default).
    full_name: str | None = None


class PasswordSignupRequest(BaseModel):
    # Gmail + full name + password signup (owner order 2026-12-16
    # ~12:49 PKT, login spec update #2). full_name is REQUIRED here
    # (real full name, like on passport/ID); password min 8 chars.
    gmail: str = Field(min_length=1, max_length=254)
    full_name: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=72)
    install_id: str | None = None


class PasswordLoginRequest(BaseModel):
    gmail: str = Field(min_length=1, max_length=254)
    password: str = Field(min_length=1, max_length=72)
    install_id: str | None = None


class PasswordResetRequest(BaseModel):
    # Forgot-password via Gmail OTP reset: the app first sends a
    # code with POST /v1/auth/otp/send, then calls this endpoint
    # with the code + the new password.
    gmail: str = Field(min_length=1, max_length=254)
    code: str = Field(min_length=6, max_length=6)
    new_password: str = Field(min_length=1, max_length=72)
    install_id: str | None = None


class AccountDataRequest(BaseModel):
    data: dict = Field(default_factory=dict)


class AnnounceRequest(BaseModel):
    subject: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=20000)
    gmail: str | None = None
    broadcast: bool = False
    admin_token: str = ""


class LearnRequest(BaseModel):
    install_id: str
    question: str = Field(min_length=1, max_length=config.MAX_MESSAGE_CHARS)
    language: str | None = None

    @field_validator("install_id")
    @classmethod
    def _install_id(cls, v):
        if not is_valid_install_token(v):
            raise ValueError("install_id must be a UUID (optionally anon- prefixed)")
        return v


class VisionRequest(BaseModel):
    install_id: str
    # ~200KB photos from the app; 1.4M base64 chars ~= 1MB raw (the
    # hard cap is enforced again after decoding in app/vision.py).
    image_base64: str = Field(min_length=1, max_length=1_400_000)
    message: str = Field(default="", max_length=config.MAX_MESSAGE_CHARS)
    language: str | None = None

    @field_validator("install_id")
    @classmethod
    def _install_id(cls, v):
        if not is_valid_install_token(v):
            raise ValueError("install_id must be a UUID (optionally anon- prefixed)")
        return v


class DocumentRequest(BaseModel):
    """POST /v1/document — FILE PARHNA (owner order 2026-12-16
    ~22:55 PKT): the app sends a PDF / kitab (or .txt) as base64;
    the server reads it and keeps it per-install for Q&A."""
    install_id: str
    filename: str = Field(min_length=1, max_length=200)
    file_base64: str = Field(min_length=1, max_length=2_800_000)
    language: str | None = None

    @field_validator("install_id")
    @classmethod
    def _install_id(cls, v):
        if not is_valid_install_token(v):
            raise ValueError("install_id must be a UUID (optionally anon- prefixed)")
        return v


class TranslateRequest(BaseModel):
    """POST /v1/translate — a sentence between languages."""
    text: str = Field(min_length=1, max_length=2000)
    source: str = Field(default="auto", max_length=20)
    target: str = Field(default="ur-Latn", max_length=20)
    offline_only: bool = False
    install_id: str | None = None

    @field_validator("install_id")
    @classmethod
    def _install_id(cls, v):
        if not is_valid_install_token(v):
            raise ValueError("install_id must be a UUID (optionally anon- prefixed)")
        return v


class ImageRequest(BaseModel):
    install_id: str
    prompt: str = Field(min_length=1, max_length=500)
    language: str | None = None

    @field_validator("install_id")
    @classmethod
    def _install_id(cls, v):
        if not is_valid_install_token(v):
            raise ValueError("install_id must be a UUID (optionally anon- prefixed)")
        return v


class TtsRequest(BaseModel):
    install_id: str
    # Text to speak. Max ~600 chars by design — long replies are
    # split client-side by sentence later (app job, after this
    # endpoint is live and verified).
    message: str = Field(min_length=1, max_length=config.TTS_MAX_CHARS)
    voice: str = "fasih"
    language: str | None = None

    @field_validator("install_id")
    @classmethod
    def _install_id(cls, v):
        if not is_valid_install_token(v):
            raise ValueError("install_id must be a UUID (optionally anon- prefixed)")
        return v


# ---------------------------------------------------------------------------
# Helpers.
# ---------------------------------------------------------------------------

def _bearer(authorization: str | None) -> str:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="missing bearer token")
    token = authorization[7:].strip()
    if not is_valid_install_token(token):
        raise HTTPException(status_code=401, detail="invalid install token")
    return token


def _rate_limit(token: str, request: Request):
    ip = request.client.host if request.client else "unknown"
    allowed, retry_after = _limiter.check(token, ip)
    if not allowed:
        raise HTTPException(status_code=429, detail="rate limit exceeded",
                            headers={"Retry-After": str(retry_after)})


# ---------------------------------------------------------------------------
# Endpoints.
# ---------------------------------------------------------------------------

@app.get("/v1/health")
def health():
    return {
        "status": "ok",
        "version": config.VERSION,
        "kb_docs": len(kb.load_kb()),
        "dict_pairs": len(kb.load_dict()),
        # Deploy G new features (owner order 2026-12-16 ~22:55 /
        # ~23:03 / ~23:09 PKT): own dictionary size + study bank
        # size, so the app can show coverage honestly.
        "dictionary_words": len(dictionary_mod.WORDS),
        "study_topics": len(study_mod.BANK),
        "firestore": "connected" if firestore_client.available() else "disabled",
        # Admin Panel Users view (owner order 2026-12-16 ~16:15 PKT):
        # honest user count (a count only — never a Gmail or name
        # in a public response) + where the safe `users` records
        # live. The count reads the account store (disk until
        # Firestore is connected); users_firestore says whether
        # the panel's `users` collection is being written at all.
        "users": accounts_mod.user_count(),
        "users_store": accounts_mod.store_mode(),
        "users_firestore": firestore_client.available(),
        # Per-account chat archive (owner follow-up 2026-12-16
        # ~16:20 PKT): counts only — never a title, topic or
        # message. Proves live that old chats are being kept.
        "chat_archive": accounts_mod.chat_archive_stats(),
        "second_brain": second_brain.available(),
        # Learn queue + live KB, with the daily self-learn cap
        # meter (selflearn4): learns_today counts self-learn
        # promotions to the KB today (UTC); learns_cap is the
        # free-tier Firestore write guard (user questions exempt).
        "learn_queued": learn.queue_count(),
        "learn_approved": learn.approved_count(),
        "learns_today": learn.learns_today(),
        "learns_cap": learn.learns_cap(),
        # Self-learner (owner order 2026-12-20 ~07:43 PKT): the
        # learner's OWN curriculum — topics total/done/pending and
        # LIFETIME learns (durable in Firestore, so a restart no
        # longer resets the count to 0 and hides a wipe).
        "self_learn": self_learn_mod.stats(),
        # Durable-write failures (owner order 2026-12-20 ~07:43
        # PKT): verified learns whose Firestore `kb` write failed
        # after one retry — the 19->20 Dec wipe, made visible.
        "learn_kb_write_failures": learn.kb_write_failures(),
        # Queue-write failures (selflearn3): learn records whose
        # durable queue write failed after retry — the 08:14
        # Rushdie wipe, made visible (see learn.write_records).
        "learn_queue_write_failures": learn.queue_write_failures(),
        # Read outage (selflearn3.1): when Firestore reads 429
        # (free 50k/day quota spent), the durable state is
        # unreadable — not empty. These flags say so: the counts
        # above are then a partial in-process view, and the
        # container retries the load (at most once a minute) and
        # self-heals when the quota resets, with no restart.
        "learn_queue_load_failed": learn.queue_load_failed(),
        "firestore_read_error": firestore_client.read_error(),
        # (selflearn3.1) True while the live KB is bundled-only
        # because its Firestore load failed — the worker refreshes
        # it when reads recover (see kb.maybe_refresh_...).
        "kb_firestore_failed": kb.firestore_failed(),
        # Owner order 2026-12-16 ~08:02 PKT: a noted question must
        # be answered on re-ask. learn_learned counts records whose
        # verified answer is LIVE in the KB; learn_last_error says
        # why the most recent record failed (a code, never a
        # question's text).
        "learn_learned": learn.learned_count(),
        "learn_last_error": learn.last_error(),
        # FAST LANE (owner order 2026-12-20 ~16:25 PKT): a question
        # the model could not answer, learned + answered in the
        # SAME /v1/answer turn (~10s) — attempts / learned in this
        # turn / missed (fell back to the background queue) / last
        # attempt's wall time in ms. Counts + timings only.
        "fast_lane": learn.fast_lane_stats(),
        # Owner order 2026-12-16 ~11:49: NEVER learn wrong things
        # again — learn_rejected_dump counts queue records whose
        # verification failed on the verbatim-dump guard (visible
        # proof the guard is working, not a silent drop).
        "learn_rejected_dump": learn.rejected_dump_count(),
        # Self-training feed (owner order 2026-12-16 ~11:49): rows
        # the verified learner banked for the next fine-tune.
        "sft_bank_rows": sft_bank_mod.count(),
        # Owner order 2026-12-15 ~22:14 PKT: research OFF in the answer
        # path (RESEARCH_ENABLED=1 re-enables it); the auto-learner
        # verifies the pending queue in the background instead.
        "research_enabled": config.RESEARCH_ENABLED,
        "auto_learn": dict(_LEARN_STATS),
        # Round 2: the learn queue is durable on disk (LEARN_QUEUE_DIR
        # env var -> persistent volume; default repo data/ dir). It
        # becomes "firestore" once S3 lands (owner's Railway step).
        "learn_queue_mode": learn.queue_mode(),
        # Free search layer (owner order 2026-12-13 ~18:26 PKT):
        # configured flags + in-process call counters (metadata only).
        "search": search_mod.usage(),
        # Live Research Engine (owner order 2026-12-13 ~21:15 PKT):
        # outcome counts — ok / conflict / stale / unverifiable.
        "research_engine": research_engine_mod.counters(),
        # Speed layer: cache stats + answer latency p50/p95.
        "research_cache": cache_mod.RESEARCH_CACHE.stats(),
        "news_cache": cache_mod.NEWS_CACHE.stats(),
        "latency_ms": {"answer": _latency_stats()},
        # Memory (owner order 2026-12-16 ~16:03 PKT): the memory
        # system must be FAST like ChatGPT's — recall timing +
        # cache hit rates prove it live. Counts and timings only —
        # never a fact, a name, or an install_id.
        "memory": {
            "session_store": session_store_mod.stats(),
            "accounts_cache": accounts_mod.store_cache_stats(),
            "durable": "firestore" if firestore_client.available()
                       else "disk",
            # Personal memory (owner order 2026-12-16 ~16:28 PKT):
            # how many installs carry personal facts (habits, likes,
            # people, moods) — counts only, never a fact or a name.
            "personal": session_store_mod.personal_stats(),
        },
        # Video (owner order 2026-12-14 ~12:41 PKT): booleans and
        # counts only — never a prompt, job id, install id, URL or
        # key in a public response.
        "video": {
            "enabled": True,
            "renderer": "code-rendered",
            "queue_depth": video_jobs_mod.queue_depth(),
            "scenes_live": len(video_scenes_mod.live_scene_ids()),
            "scenes_live_ids": video_scenes_mod.live_scene_ids(),
        },
        # Music (owner order 2026-12-14 ~14:33 PKT, Stage 1 live
        # 2026-12-14 ~15:00 PKT): same discipline — booleans and
        # counts only. The app reads this before any music offer.
        "music": {
            "enabled": True,
            "engine": "synth-v1",
            "vocal": False,
            "queue_depth": music_jobs_mod.queue_depth(),
            "genres_live": music_genres_mod.live_genre_ids(),
            "voices_live": music_genres_mod.live_voice_ids(),
        },
        # Own image engine (owner order 2026-12-15 ~07:49 PKT):
        # DORMANT until a LoRA checkpoint is registered — enabled is
        # False, no checkpoint, no image. Booleans only; never a
        # path, prompt, job id or key in a public response.
        "image": image_engine.describe(),
        # WhatsApp (owner order 2026-12-16 ~10:29 PKT): the REAL
        # connection state — the only source for any "Connected"
        # badge. Booleans + timestamps only, no secrets, no user
        # data. connected is true only when configured AND Meta
        # completed the webhook handshake AND the last send did
        # not fail.
        "whatsapp": whatsapp_mod.status(),
        # Server TTS (owner order 2026-12-16 ~06:57 PKT): our own
        # Piper Fasih voice. ready = model files present + piper
        # importable; loaded = voice already in memory (lazy load
        # on first /v1/tts call). Booleans only — never a path.
        "tts": tts_mod.describe(),
        # Security guard v1 (owner order 2026-12-22): counts only —
        # never an IP or a Gmail in a public response. The monitor
        # watches these counts and alerts on any rise.
        "security": (guard_mod.GUARD.stats()
                     if guard_mod is not None else {"guard": "off"}),
    }


@app.post("/v1/answer")
def answer(req: AnswerRequest, request: Request,
           authorization: str | None = Header(default=None)):
    token = _bearer(authorization)
    if token != req.install_id and token.replace("anon-", "") != req.install_id.replace("anon-", ""):
        raise HTTPException(status_code=401, detail="token does not match install_id")
    _rate_limit(token, request)
    started = time.time()
    detected = detect_language(req.message)
    lang = reply_language(detected, req.language, req.message)
    history = [{"role": t.role, "text": t.text} for t in req.history]
    # Batch 2 (RC-6): one request_id per request — the trace
    # record's correlation key. Fresh UUID, uncorrelated with the
    # install_id (never logged).
    request_id = str(uuid.uuid4())
    try:
        out = answer_mod.answer(req.message, lang, history,
                                install_id=req.install_id,
                                request_id=request_id,
                                detected_language=detected)
    except Exception as exc:  # noqa: BLE001 - fail fast, never hang.
        meta_log("answer", "error=" + type(exc).__name__)
        raise HTTPException(status_code=500, detail="answer_failed")
    latency_ms = int((time.time() - started) * 1000)
    _record_latency(latency_ms)
    # Trace (Critical Intelligence Repair Batch 2, RC-6): the full
    # 14-field record. The message + response are REDACTED first
    # (K-1) and capped; the install_id is never logged.
    _tr = out.get("_trace") or {}
    _tr["latency_ms"] = latency_ms
    meta_log("answer", f"request_id={_tr.get('request_id', request_id)}",
             f"message={_tr.get('original_message', '')}",
             f"detected_language={_tr.get('detected_language', detected)}",
             f"intent={_tr.get('detected_intent', _tr.get('intent', '?'))}",
             f"history={_tr.get('history_selected', '')}",
             f"router={_tr.get('router_decision', '')}",
             f"research_decision={_tr.get('research_decision', 'n/a')}",
             f"research_query={_tr.get('research_query', '')}",
             f"research_sources={_tr.get('research_sources', '')}",
             f"model_input={_tr.get('model_input', '')}",
             f"response={_tr.get('generated_response', '')}",
             f"verification={_tr.get('verification_detail', '?')}",
             f"model_version={_tr.get('model_version', '?')}",
             f"category={out['category']}",
             f"confidence={out['confidence']}",
             f"quality={out.get('quality_check', '?')}",
             f"language_gap={out.get('language_gap', False)}",
             f"latency_ms={latency_ms}")
    return {
        "answer": out["answer"],
        "sources": out["sources"],
        "category": out["category"],
        "confidence": out["confidence"],
        "fresh_as_of": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "fallback": out["fallback"],
        "quality_check": out.get("quality_check", "passed"),
        "language_gap": out.get("language_gap", False),
        # M-26 (MEM-FIX, 2026-12-15): the memory action for the app
        # ("clear_session" | "delete_name" | "clear_all" |
        # "confirm_all_pending" | "cancel_all"); absent when none.
        "memory_action": out.get("memory_action"),
        # FAST LANE (owner order 2026-12-20 ~18:33 PKT): True when
        # this turn's answer was learned in-turn by the fast lane
        # inside the 10s budget — the app shows the processing
        # state until it arrives, then the learned answer.
        "learned": bool(out.get("learned", False)),
    }


@app.post("/v1/learn")
def learn_endpoint(req: LearnRequest, request: Request,
                   authorization: str | None = Header(default=None)):
    token = _bearer(authorization)
    _rate_limit(token, request)
    detected = detect_language(req.question)
    lang = reply_language(detected, req.language, req.question)
    rec = learn.queue_question(req.install_id, req.question, lang)
    meta_log("learn", "queued=1")
    # K-1: a question dropped after redaction (nothing answerable
    # left, or a scrub error) is NOT queued — say so honestly.
    return {"queued": rec.get("status") == "pending_review"}


class ResearchRequest(BaseModel):
    install_id: str
    question: str = Field(min_length=1, max_length=config.MAX_MESSAGE_CHARS)
    language: str | None = None

    @field_validator("install_id")
    @classmethod
    def _install_id(cls, v):
        if not is_valid_install_token(v):
            raise ValueError("install_id must be a UUID (optionally anon- prefixed)")
        return v


@app.post("/v1/research",
          summary="Research a question with our own engine",
          description="Owner order 2026-12-20 ~18:33 PKT: Pak Nexus "
          "AI's OWN research/learn API — the learning capability as "
          "our own server endpoint. Runs the question through OUR "
          "Live Research Engine (Wikipedia + Wikidata + direct "
          "fetch + DuckDuckGo + public social posts) under the SAME "
          "verification gates as the auto-learner (claim-in-"
          "evidence, dated source, 2 independent origins — social "
          "posts never count as a verifying origin). Third-party "
          "sources are raw inputs only, never the engine. Same "
          "auth (install token must match install_id) + rate limit "
          "as /v1/answer. Respects the RESEARCH_ENABLED "
          "kill-switch (503 when research is off). Does NOT learn "
          "anything — it only reads; learning stays in /v1/answer "
          "(fast lane) and the background worker.")
def research_endpoint(req: ResearchRequest, request: Request,
                      authorization: str | None = Header(default=None)):
    token = _bearer(authorization)
    if token != req.install_id and token.replace("anon-", "") != req.install_id.replace("anon-", ""):
        raise HTTPException(status_code=401, detail="token does not match install_id")
    _rate_limit(token, request)
    if not config.RESEARCH_ENABLED:
        raise HTTPException(status_code=503, detail="research_disabled")
    result = research_engine_mod.research_question(req.question.strip())
    return {
        "status": result.get("status"),
        "reason": result.get("reason"),
        "claim": result.get("claim"),
        "evidence": result.get("evidence"),
        "sources": result.get("sources") or [],
        "agreement": result.get("agreement"),
        "freshness": result.get("freshness") or {},
        "social": result.get("social") or {"sources": [], "agrees": False},
        "engine": "pak-nexus-research",
        "version": config.VERSION,
    }


class LearnProcessRequest(BaseModel):
    install_id: str

    @field_validator("install_id")
    @classmethod
    def _install_id(cls, v):
        if not is_valid_install_token(v):
            raise ValueError("install_id must be a UUID (optionally anon- prefixed)")
        return v


@app.post("/v1/learn/process",
          summary="Run one auto-learner batch now",
          description="Owner order 2026-12-16 ~08:02 PKT: research "
          "the pending learn queue OUTSIDE the answer path, verify "
          "each record (multi-source + evidence-grounded) and promote "
          "the verified ones into the live KB, so a re-asked question "
          "gets the real answer. Same auth + rate limit as /v1/learn. "
          "Runs at most AUTO_LEARN_BATCH records (default 5).")
def learn_process_endpoint(req: LearnProcessRequest, request: Request,
                           authorization: str | None = Header(default=None)):
    token = _bearer(authorization)
    _rate_limit(token, request)
    stats = learn.process_pending(config.AUTO_LEARN_BATCH)
    meta_log("learn_process",
             "processed=" + str(stats.get("processed", 0)),
             "learned=" + str(stats.get("learned", 0)),
             "failed=" + str(stats.get("failed", 0)))
    return {**stats,
            "learn_queued": learn.queue_count(),
            "learn_learned": learn.learned_count()}


class LearnTopicRequest(BaseModel):
    topic: str
    category: str | None = None
    questions: list[str] | None = None


@app.post("/v1/learn/topic",
          summary="Add a self-learner topic (manual training)",
          description="Owner order 2026-12-20 ~07:43 PKT: manual "
          "training by us + self-training both. Add one topic to "
          "the learner's OWN curriculum — its first question is "
          "queued at once for the next worker tick, where the SAME "
          "verification + promotion guards apply as for user "
          "questions. Same auth + rate limit as /v1/learn.")
def learn_topic_endpoint(req: LearnTopicRequest, request: Request,
                         authorization: str | None = Header(default=None)):
    token = _bearer(authorization)
    _rate_limit(token, request)
    res = self_learn_mod.add_topic(req.topic, req.category,
                                   req.questions)
    if not res.get("ok"):
        raise HTTPException(status_code=422,
                            detail=res.get("reason") or "invalid topic")
    meta_log("learn_topic", "topic=" + str(res.get("topic"))[:60],
             "queued=" + str(res.get("queued")))
    return res


@app.get("/v1/learn/topics",
         summary="List self-learner topics + progress",
         description="Owner order 2026-12-20 ~07:43 PKT: Muse keeps "
         "a DEEP watch on the learner — this lists every curriculum "
         "topic with its status (pending/active/done) and the "
         "lifetime learn counts, so progress is visible without "
         "guessing. Same auth + rate limit as /v1/learn.")
def learn_topics_endpoint(request: Request,
                          authorization: str | None = Header(default=None)):
    token = _bearer(authorization)
    _rate_limit(token, request)
    return {"topics": self_learn_mod.topics_state(),
            "stats": self_learn_mod.stats()}


@app.get("/v1/learn/export",
         summary="Export the learn queue for the harvester",
         description="Returns the pending questions (so the repo "
         "queue survives a redeploy) and the learned answers (so the "
         "repo KB additions survive a redeploy). The VM-side harvester "
         "commits them into the repo; the next deploy loads them. "
         "Stored questions are REDACTED (K-1). Same auth + rate limit "
         "as /v1/learn.")
def learn_export_endpoint(request: Request,
                          authorization: str | None = Header(default=None),
                          install_id: str = ""):
    token = _bearer(authorization)
    if install_id and token.replace("anon-", "") != install_id.replace("anon-", ""):
        raise HTTPException(status_code=401,
                            detail="token does not match install_id")
    _rate_limit(token, request)
    records = learn.export_records()
    # Self-training feed (owner order 2026-12-16 ~11:49): the
    # verified SFT bank rows, in training format, so the training
    # builder can merge them into the next SFT dataset.
    records["sft_bank"] = sft_bank_mod.read_rows()
    return records


class LearnRemoveRequest(BaseModel):
    question: str


@app.post("/v1/learn/remove",
          summary="Remove a poisoned learned entry from the KB + queue",
          description="POISONED FIRST LEARN (owner order 2026-12-16 "
          "~10:59 PKT): the auto-learner's first learn was a "
          "verbatim YouTube dump for an identity question. This "
          "removes that entry everywhere — the live in-memory KB, "
          "the learn queue (any status), and the Firestore `kb` + "
          "queue docs when connected — so kb_docs drops back and "
          "the re-ask returns the identity answer. Admin-gated "
          "(PAKGPT_ADMIN_TOKEN); the question is the trigger as "
          "learned. Returns removed counts + kb_docs after.")
def learn_remove_endpoint(req: LearnRemoveRequest,
                          admin_token: str | None = Query(default=None),
                          x_admin_token: str | None = Header(default=None)):
    _require_admin(admin_token or x_admin_token)
    if not (req.question or "").strip():
        raise HTTPException(status_code=422,
                            detail="question must not be empty")
    res = learn.remove_learned(req.question)
    meta_log("learn_remove",
             "removed_queue=" + str(res.get("removed_queue", 0)),
             "removed_kb=" + str(res.get("removed_kb", False)))
    return {"ok": True, **res, "kb_docs": len(kb.load_kb())}


@app.post("/v1/auth/otp/send",
          summary="Send a login code to a Gmail",
          description="Account + OTP login (owner order 2026-12-16 "
          "~10:06 PKT): a 6-digit code goes to the Gmail (10-minute "
          "expiry, max 5 sends per Gmail per hour, 60s resend "
          "cooldown). The code is NEVER in the response — only in "
          "the email. Returns email_not_configured (503) until a "
          "mail sender is configured (MAIL_MODE + SMTP or Resend "
          "credentials in Railway Variables). Same rate limit as "
          "/v1/learn.")
def otp_send_endpoint(req: "OtpSendRequest", request: Request,
                      authorization: str | None = Header(default=None)):
    token = _bearer(authorization)
    _rate_limit(token, request)
    if accounts_mod.normalize_gmail(req.gmail) is None:
        raise HTTPException(status_code=422,
                            detail="gmail must be a Gmail address")
    res = accounts_mod.send_otp(req.gmail, req.install_id or "")
    if res.get("ok"):
        return {"ok": True,
                "resend_after_s": res.get("resend_after_s", 60),
                "account_exists": bool(res.get("account_exists"))}
    err = res.get("error")
    if err == "rate_limited":
        raise HTTPException(
            status_code=429, detail="rate_limited",
            headers={"Retry-After": str(res.get("retry_after_s", 60))})
    if err == "email_not_configured":
        raise HTTPException(
            status_code=503,
            detail="email_not_configured: OTP email needs a sender — "
            "set MAIL_MODE=smtp with SMTP_USER/SMTP_PASS (Gmail app "
            "password) or MAIL_MODE=resend with RESEND_API_KEY in "
            "Railway Variables")
    raise HTTPException(status_code=502, detail="send_failed")


@app.get("/v1/auth/account-exists",
          summary="Does this Gmail already have an account?",
          description="v1.16.30 login flow (owner order 2026-12-16 "
          "~10:41 PKT): signup happens ONCE per Gmail — after that "
          "it is LOGIN only, signup must never appear again. The app "
          "calls this on a fresh install with the typed Gmail: "
          "exists=true -> show the LOGIN screen (OTP code), "
          "exists=false -> show the SIGNUP screen (first time only). "
          "Gmail is canonicalised (dots / +tag / googlemail ignored, "
          "same as the account key), so every typed form of the same "
          "mailbox gives the same answer. 422 for a non-Gmail.")
def account_exists_endpoint(gmail: str, request: Request,
                            authorization: str | None = Header(
                                default=None)):
    token = _bearer(authorization)
    _rate_limit(token, request)
    if accounts_mod.normalize_gmail(gmail) is None:
        raise HTTPException(status_code=422,
                            detail="gmail must be a Gmail address")
    return {"ok": True,
            "exists": accounts_mod.account_exists(gmail)}


@app.post("/v1/auth/otp/verify",
          summary="Verify a login code, get a session token",
          description="Account + OTP login: the 6-digit code from the "
          "Gmail is verified (max 5 attempts per code, one use). On "
          "success returns a session token (30 days) + account_id; "
          "the same Gmail always returns the SAME account (one Gmail "
          "= one account, never a duplicate). Verify failures are "
          "HTTP 200 with ok:false (except bad Gmail format: 422).")
def otp_verify_endpoint(req: "OtpVerifyRequest", request: Request,
                        authorization: str | None = Header(default=None)):
    token = _bearer(authorization)
    _rate_limit(token, request)
    if accounts_mod.normalize_gmail(req.gmail) is None:
        raise HTTPException(status_code=422,
                            detail="gmail must be a Gmail address")
    res = accounts_mod.verify_otp(req.gmail, req.code,
                                  req.install_id or "",
                                  full_name=req.full_name)
    _guard_auth(request.client.host if request.client else "unknown",
                "otp", req.gmail or "", bool(res.get("ok")))
    if res.get("ok"):
        meta_log("otp_verify", "ok=1")
        return res
    if res.get("error") == "too_many_attempts":
        raise HTTPException(status_code=429,
                            detail="too_many_attempts")
    return res


@app.post("/v1/auth/google",
          summary="Sign up / log in with Google",
          description="Google Sign-Up (owner order 2026-12-16 "
          "~12:35 PKT): the app sends the Google ID token it got "
          "from Google Sign-In on the device; the server verifies "
          "it against Google (audience = GOOGLE_CLIENT_ID) and "
          "trusts only the verified Gmail + real full name from the "
          "Google profile. Same one-Gmail-one-account rule as OTP: "
          "an existing Gmail returns its ONE account (login, "
          "is_new_account False, data safe); a new Gmail creates "
          "exactly one account. 503 google_not_configured until "
          "GOOGLE_CLIENT_ID is set in Railway Variables; 401 for a "
          "bad/expired token; 422 when Google has not verified the "
          "Gmail.")
def google_auth_endpoint(req: "GoogleAuthRequest", request: Request,
                         authorization: str | None = Header(
                             default=None)):
    token = _bearer(authorization)
    _rate_limit(token, request)
    try:
        verified = google_auth_mod.verify_id_token(req.id_token)
    except ValueError as exc:
        err = str(exc)
        if err == "google_not_configured":
            raise HTTPException(
                status_code=503,
                detail="google_not_configured: Google Sign-In needs "
                "a Google OAuth client ID — set GOOGLE_CLIENT_ID "
                "in Railway Variables")
        if err == "email_not_verified":
            raise HTTPException(
                status_code=422,
                detail="email_not_verified: Google has not verified "
                "this Gmail")
        raise HTTPException(status_code=401, detail="invalid_token")
    res = accounts_mod.google_login(
        verified["gmail"],
        req.full_name or verified.get("full_name"),
        req.install_id or "",
        google_sub=verified.get("google_sub"))
    if res.get("ok"):
        meta_log("google_auth", "ok=1")
        return res
    raise HTTPException(status_code=502, detail="google_login_failed")


@app.post("/v1/auth/signup",
          summary="Sign up with Gmail + full name + password",
          description="Password signup (owner order 2026-12-16 "
          "~12:49 PKT, login spec update #2): Gmail + real full name "
          "(like on passport/ID) + password (min 8 chars). The "
          "password is stored ONLY as a bcrypt hash — never "
          "plaintext, never in logs. On success returns a session "
          "token (30 days) + account_id. An EXISTING Gmail returns "
          "ok:false error=account_exists (HTTP 200, never a second "
          "account) — the app shows its 'Already have an account? "
          "Log in' path and the user logs in with POST "
          "/v1/auth/login instead. 422 for a bad Gmail / missing "
          "full name / too-short password; 503 password_unavailable "
          "if bcrypt is missing.")
def password_signup_endpoint(req: "PasswordSignupRequest",
                             request: Request,
                             authorization: str | None = Header(
                                 default=None)):
    token = _bearer(authorization)
    _rate_limit(token, request)
    if accounts_mod.normalize_gmail(req.gmail) is None:
        raise HTTPException(status_code=422,
                            detail="gmail must be a Gmail address")
    res = accounts_mod.password_signup(req.gmail, req.full_name,
                                       req.password,
                                       req.install_id or "")
    if res.get("ok"):
        meta_log("password_signup", "ok=1")
        return res
    err = res.get("error")
    if err == "password_unavailable":
        raise HTTPException(status_code=503,
                            detail="password_unavailable")
    if err in ("invalid_full_name", "password_too_short",
               "password_too_long", "invalid_password"):
        raise HTTPException(status_code=422, detail=err)
    return res  # account_exists: ok:false, HTTP 200


@app.post("/v1/auth/login",
          summary="Log in with Gmail + password",
          description="Password login (owner order 2026-12-16 "
          "~12:49 PKT): Gmail + password. Returns a session token "
          "(30 days) + account_id on success. A wrong password, an "
          "unknown Gmail and an account with no password all return "
          "the SAME ok:false error=invalid_credentials (HTTP 200) — "
          "the endpoint never reveals whether a Gmail exists or has "
          "a password. 5 failed attempts lock the Gmail for 15 "
          "minutes (429 account_locked + Retry-After). 422 for a "
          "bad Gmail; 503 password_unavailable if bcrypt is "
          "missing.")
def password_login_endpoint(req: "PasswordLoginRequest",
                            request: Request,
                            authorization: str | None = Header(
                                default=None)):
    token = _bearer(authorization)
    _rate_limit(token, request)
    if accounts_mod.normalize_gmail(req.gmail) is None:
        raise HTTPException(status_code=422,
                            detail="gmail must be a Gmail address")
    res = accounts_mod.password_login(req.gmail, req.password,
                                      req.install_id or "")
    _guard_auth(request.client.host if request.client else "unknown",
                "password", req.gmail or "", bool(res.get("ok")))
    if res.get("ok"):
        meta_log("password_login", "ok=1")
        return res
    err = res.get("error")
    if err == "password_unavailable":
        raise HTTPException(status_code=503,
                            detail="password_unavailable")
    if err == "account_locked":
        raise HTTPException(
            status_code=429, detail="account_locked",
            headers={"Retry-After": str(res.get("retry_after_s", 900))})
    return res  # invalid_credentials: ok:false, HTTP 200


@app.post("/v1/auth/password/reset",
          summary="Forgot password: reset it with a Gmail OTP code",
          description="Forgot-password via Gmail OTP (owner order "
          "2026-12-16 ~12:49 PKT): the app first sends a code with "
          "POST /v1/auth/otp/send, then calls this endpoint with "
          "the code + the new password (min 8 chars). The code is "
          "verified with the same expiry / attempts / one-use rules "
          "as login. The account must already exist (a reset never "
          "creates one); a Google-only or OTP-only account GAINS a "
          "password this way. On success the user is logged straight "
          "in (session token) and any password lockout is cleared. "
          "422 for a bad Gmail / too-short password; 404 when the "
          "Gmail has no account; 429 when the code ran out of "
          "attempts; 503 password_unavailable if bcrypt is missing.")
def password_reset_endpoint(req: "PasswordResetRequest",
                            request: Request,
                            authorization: str | None = Header(
                                default=None)):
    token = _bearer(authorization)
    _rate_limit(token, request)
    if accounts_mod.normalize_gmail(req.gmail) is None:
        raise HTTPException(status_code=422,
                            detail="gmail must be a Gmail address")
    res = accounts_mod.reset_password(req.gmail, req.code,
                                      req.new_password,
                                      req.install_id or "")
    if res.get("ok"):
        meta_log("password_reset", "ok=1")
        return res
    err = res.get("error")
    if err == "password_unavailable":
        raise HTTPException(status_code=503,
                            detail="password_unavailable")
    if err == "account_not_found":
        raise HTTPException(status_code=404,
                            detail="account_not_found")
    if err in ("password_too_short", "password_too_long",
               "invalid_password"):
        raise HTTPException(status_code=422, detail=err)
    if err == "too_many_attempts":
        raise HTTPException(status_code=429,
                            detail="too_many_attempts")
    return res  # no_code / expired / invalid_code: ok:false, HTTP 200


def _session_bearer(authorization: str | None) -> str:
    """Extract a session token from `Authorization: Bearer <token>`
    WITHOUT the install-token format check: session tokens from
    /v1/auth/otp/verify are opaque urlsafe strings, not UUIDs, so
    _bearer() (which enforces the install-token shape) 401s on
    every one of them. The token is validated by lookup in the
    session store (get_account_by_token), never by shape."""
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="missing bearer <redacted>")
    token = authorization[len("Bearer "):].strip()
    if not token:
        raise HTTPException(status_code=401, detail="missing bearer <redacted>")
    return token


def _require_admin(token: str | None) -> None:
    """The admin token (PAKGPT_ADMIN_TOKEN in Railway Variables).
    Unset on the server = every admin endpoint disabled (401).
    The token is never logged."""
    admin_token = (config.ADMIN_TOKEN or "").strip()
    if not admin_token or (token or "").strip() != admin_token:
        raise HTTPException(status_code=401, detail="admin_token invalid")


def _session_account(authorization: str | None) -> dict:
    """The account for a session token (Authorization: Bearer
    <session_token>), or 401. The token is never logged."""
    token = _session_bearer(authorization)
    account = accounts_mod.get_account_by_token(token)
    if account is None:
        raise HTTPException(status_code=401,
                            detail="invalid or expired session")
    return account


@app.get("/v1/account/me",
         summary="The logged-in account",
         description="Returns account_id, gmail, created_at, "
         "last_login_at and linked install_ids. Auth: the session "
         "token from /v1/auth/otp/verify.")
def account_me_endpoint(authorization: str | None = Header(default=None)):
    account = _session_account(authorization)
    return {"account_id": account["account_id"],
            "gmail": account["gmail"],
            "gmail_display": account.get("gmail_display"),
            "full_name": account.get("full_name"),
            "created_at": account.get("created_at"),
            "last_login_at": account.get("last_login_at"),
            "install_ids": account.get("install_ids") or [],
            "store": accounts_mod.store_mode()}


@app.get("/v1/account/data",
         summary="Restore the account's data (reinstall recovery)",
         description="The full server-side data blob for this "
         "account (chats, memory, settings, voice). App deleted + "
         "reinstalled + same Gmail login = this returns everything, "
         "nothing lost. Empty defaults when nothing was saved yet. "
         "Auth: session token.")
def account_data_get_endpoint(
        authorization: str | None = Header(default=None)):
    account = _session_account(authorization)
    return accounts_mod.load_data(account["account_id"])


@app.post("/v1/account/data",
          summary="Save the account's data",
          description="Replaces the account's data blob (chats, "
          "memory, settings, voice). The app calls this whenever "
          "local data changes (and on login, to merge). 2 MB cap. "
          "Auth: session token.")
def account_data_post_endpoint(
        req: "AccountDataRequest",
        authorization: str | None = Header(default=None)):
    account = _session_account(authorization)
    res = accounts_mod.save_data(account["account_id"], req.data)
    if not res.get("ok"):
        if res.get("error") == "data_too_large":
            raise HTTPException(status_code=413,
                                detail="data_too_large")
        raise HTTPException(status_code=422, detail="invalid_data")
    return res


@app.post("/v1/auth/logout",
          summary="Log out (invalidate the session token)",
          description="The session token stops working. The account "
          "and its data stay — logging in again with the same Gmail "
          "restores everything.")
def logout_endpoint(authorization: str | None = Header(default=None)):
    token = _session_bearer(authorization)
    if not accounts_mod.logout(token):
        raise HTTPException(status_code=401,
                            detail="invalid or expired session")
    return {"ok": True}


@app.post("/v1/admin/announce",
          summary="Send an occasional Pak Nexus AI email",
          description="Occasional Pak Nexus AI emails (owner order 2026-12-16 "
          "~10:09 PKT): updates / new features, sometimes — a few "
          "times a week at most, only when there is something real "
          "to share. Single-gmail sends go to that account; "
          "broadcast=true sends to EVERY account (server-enforced "
          "min 72h between broadcasts — a few times a week at most). "
          "Admin-gated: PAKGPT_ADMIN_"
          "TOKEN in Railway Variables (unset = endpoint disabled).")
def announce_endpoint(req: "AnnounceRequest"):
    admin_token = (config.ADMIN_TOKEN or "").strip()
    if not admin_token or (req.admin_token or "") != admin_token:
        raise HTTPException(status_code=401, detail="admin_token invalid")
    res = accounts_mod.send_announcement(
        req.subject, req.body, gmail=req.gmail,
        broadcast=bool(req.broadcast))
    if not res.get("ok"):
        if res.get("error") == "too_soon":
            raise HTTPException(
                status_code=429, detail="too_soon",
                headers={"Retry-After": str(res.get("retry_after_s", 0))})
        if res.get("error") == "account_not_found":
            raise HTTPException(status_code=404,
                                detail="account_not_found")
        if res.get("error") == "empty_content":
            raise HTTPException(status_code=422, detail="empty_content")
        raise HTTPException(status_code=502, detail="send_failed")
    return res


    return res


@app.get("/v1/admin/users",
         summary="Admin panel Users view — list of connected accounts",
         description="Admin panel Users view (owner order 2026-12-16 "
         "~10:22 PKT): every connected account with Gmail, display "
         "name, address_as (Boss/Sir/Brother), COUNTRY (coarse ISO "
         "code only — never exact location), chat count + titles, "
         "and sent-media count. NEVER location, contacts, phone, "
         "DOB, password, payment or device data. Admin-gated: "
         "X-Admin-Token header or ?admin_token= (PAKGPT_ADMIN_TOKEN "
         "in Railway Variables; unset = endpoint disabled). The "
         "panel's server action calls this — the panel never reads "
         "the accounts collection directly (Firestore rules deny "
         "public-key reads of it, by design).")
def admin_users_endpoint(
        admin_token: str | None = Query(default=None),
        x_admin_token: str | None = Header(default=None)):
    _require_admin(admin_token or x_admin_token)
    users = admin_users_mod.list_users()
    return {"ok": True, "store": accounts_mod.store_mode(),
            "total": len(users), "users": users}


@app.get("/v1/admin/users/{account_id}",
         summary="Admin panel Users view — one user's detail",
         description="One account's detail: the list row + their "
         "chats (as the app stored them, for support/moderation) + "
         "media they voluntarily sent in chat (thumbnails only — "
         "no remote camera, ever). Same admin gate and same "
         "boundaries as GET /v1/admin/users. 404 when unknown.")
def admin_user_detail_endpoint(
        account_id: str,
        admin_token: str | None = Query(default=None),
        x_admin_token: str | None = Header(default=None)):
    _require_admin(admin_token or x_admin_token)
    detail = admin_users_mod.user_detail(account_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="account_not_found")
    return {"ok": True, "user": detail}


@app.get("/v1/whatsapp/webhook",
          summary="WhatsApp webhook verification (Meta handshake)",
          description="Meta's verification handshake: GET with "
          "hub.mode=subscribe, hub.verify_token (must match "
          "WHATSAPP_VERIFY_TOKEN) and hub.challenge — returns the "
          "challenge as plain text. 403 otherwise. A successful "
          "handshake marks the integration webhook_verified (the "
          "'Connected' badge needs this + configured credentials).")
def whatsapp_verify_endpoint(
        hub_mode: str | None = Query(default=None, alias="hub.mode"),
        hub_verify_token: str | None = Query(
            default=None, alias="hub.verify_token"),
        hub_challenge: str | None = Query(
            default=None, alias="hub.challenge")):
    ok, challenge = whatsapp_mod.verify_handshake(
        hub_mode, hub_verify_token, hub_challenge)
    if not ok or challenge is None:
        raise HTTPException(status_code=403, detail="verification failed")
    return Response(content=challenge, media_type="text/plain")


@app.post("/v1/whatsapp/webhook",
          summary="WhatsApp webhook — receive messages",
          description="Meta posts inbound WhatsApp messages here. "
          "The signature (X-Hub-Signature-256) is verified when "
          "WHATSAPP_APP_SECRET is set. Returns 200 immediately; "
          "messages are processed in the background (engine answer "
          "-> reply on WhatsApp). Status updates and unknown shapes "
          "are ignored, never crash.")
async def whatsapp_webhook_endpoint(
        request: Request, background: BackgroundTasks):
    raw = await request.body()
    signature = request.headers.get("x-hub-signature-256")
    if not whatsapp_mod.verify_signature(raw, signature):
        raise HTTPException(status_code=401,
                            detail="bad signature")
    try:
        payload = json.loads(raw.decode("utf-8")) \
            if raw else {}
    except ValueError:
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    background.add_task(whatsapp_mod.handle_inbound, payload)
    return {"ok": True}


@app.get("/v1/whatsapp/status",
         summary="WhatsApp connection status (the 'Connected' badge)",
         description="The REAL connection state — the only source "
         "for any 'Connected' badge in the app or panel: connected "
         "is true only when the token + number are configured AND "
         "Meta completed the webhook handshake AND the last send "
         "did not fail. Public (booleans + timestamps only — no "
         "secrets, no user data).")
def whatsapp_status_endpoint():
    return whatsapp_mod.status()


@app.post("/v1/vision", summary="Understand a photo",
            description="OCR the photo with Tesseract (no key) and "
            "answer about its text; without readable text, describe "
            "it with the Groq vision model when GROQ_API_KEY is set, "
            "else an honest limitation. Never invents photo contents. "
            "Auth: Bearer == install_id. Same 401/422/429 as /v1/answer.")
def vision_endpoint(req: VisionRequest, request: Request,
                    authorization: str | None = Header(default=None)):
    token = _bearer(authorization)
    if token != req.install_id and token.replace("anon-", "") != req.install_id.replace("anon-", ""):
        raise HTTPException(status_code=401, detail="token does not match install_id")
    _rate_limit(token, request)
    detected = detect_language(req.message or "")
    lang = reply_language(detected, req.language, req.message or "")
    try:
        out = vision_mod.answer_vision(req.image_base64, req.message, lang)
    except Exception as exc:  # noqa: BLE001 - fail fast, never hang.
        meta_log("vision", "error=" + type(exc).__name__)
        raise HTTPException(status_code=500, detail="vision_failed")
    if out.get("error") in ("not_base64", "bad_image"):
        raise HTTPException(status_code=422, detail="invalid image")
    if out.get("error") == "too_large":
        raise HTTPException(status_code=422, detail="image too large")
    # Deploy G (2026-12-16 ~10:22 PKT): record the photo the user
    # VOLUNTARILY sent in chat (thumbnail only) for the admin Users
    # view — support/moderation context. Best-effort: never breaks
    # the vision answer, never raises, never logs image contents.
    try:
        from . import user_media as _user_media_mod
        _user_media_mod.record_photo(req.install_id, req.image_base64,
                                     caption=req.message or "")
    except Exception:
        pass
    # Metadata only — never image contents or base64.
    meta_log("vision",
             f"ocr_chars={out.get('ocr_chars', 0)}",
             f"groq_used={out.get('groq_used', False)}",
             f"confidence={out['confidence']}")
    return {
        "answer": out["answer"],
        "sources": [],
        "category": "VISION",
        "confidence": out["confidence"],
        "fresh_as_of": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "fallback": out["fallback"],
        "quality_check": "passed",
    }


@app.post("/v1/image", summary="Generate an image",
            description="Image generation is paused while our own "
            "image engine is being built — this endpoint currently "
            "returns an honest not-ready message and no image. "
            "Violence, explicit content and real-person face fakes "
            "are refused in the user's language. No image button "
            "exists in the app — intent is detected from plain chat "
            "text only. Auth: Bearer == install_id. Same 401/422/429 "
            "as /v1/answer.")
def image_endpoint(req: ImageRequest, request: Request,
                   authorization: str | None = Header(default=None)):
    token = _bearer(authorization)
    if token != req.install_id and token.replace("anon-", "") != req.install_id.replace("anon-", ""):
        raise HTTPException(status_code=401, detail="token does not match install_id")
    _rate_limit(token, request)
    detected = detect_language(req.prompt)
    lang = reply_language(detected, req.language, req.prompt)
    try:
        out = imagegen.generate(req.prompt, lang)
    except Exception as exc:  # noqa: BLE001 - fail fast, never hang.
        meta_log("image", "error=" + type(exc).__name__)
        raise HTTPException(status_code=500, detail="image_failed")
    # Log only the refusal category on refusals (contract §3.6) —
    # never the disallowed prompt's content in detail.
    meta_log("image", f"confidence={out['confidence']}",
             f"fallback={out['fallback']}",
             f"refused={out.get('refused', False)}",
             (f"category={out.get('refusal_category')}"
              if out.get("refused") else ""))
    return {
        "image_base64": out["image_base64"],
        "image_mime": out.get("image_mime"),
        "image_url": out["image_url"],
        "prompt": out["prompt"],
        "enriched_prompt": out.get("enriched_prompt"),
        "width": out.get("width"),
        "height": out.get("height"),
        "refused": out.get("refused", False),
        "refusal_category": out.get("refusal_category"),
        "refusal_reason": out.get("refusal_reason"),
        "safe_alternative_prompt": out.get("safe_alternative_prompt"),
        "answer": out.get("answer"),
        "confidence": out["confidence"],
        "fresh_as_of": out["fresh_as_of"],
        "fallback": out["fallback"],
        "language": out.get("language", lang),
        "message": out.get("message"),
    }


@app.get("/v1/tts/voices",
          summary="The voice registry (app voice picker)",
          description="Every built Pak Nexus AI voice (Fasih, Ayesha, "
          "Zainab, Ali, Marvi, Latif, Heer, Gul, Mahnoor) with its "
          "model availability. The app picker reads this: a voice "
          "with available=false must be greyed out, never offered "
          "as if it speaks. shares_speaker_with is honest — voices "
          "sharing a speaker are styles of the same person, not "
          "different people. Auth: Bearer <redacted> install_id, like /v1/answer.")
def tts_voices_endpoint(request: Request,
                        authorization: str | None = Header(default=None)):
    token = _bearer(authorization)
    _rate_limit(token, request)
    return {"voices": tts_mod.list_voices(),
            "default": tts_mod.VOICE_NAME}


@app.post("/v1/tts", summary="Speak text with one of our own voices",
            description="Synthesizes text with the requested voice "
            "from the registry (default Fasih, ur_PK-fasih-medium — "
            "the same voice inside the APK; Ayesha/Zainab/Marvi/ "
            "Heer/Gul/Mahnoor on the Priyamvada speaker, Ali on "
            "Rohan, Latif on Pratham — all self-hosted Piper models, "
            "speaking through Devanagari transliteration). No Google "
            "TTS, no vendor TTS, ever. Roman Urdu is transliterated "
            "to Urdu script first (our own transliterator), then to "
            "Devanagari for the Hindi voices; max 600 chars per "
            "request; 30 requests/minute per install_id. Returns WAV "
            "bytes (22050 Hz mono 16-bit) with X-PakGPT-Voice and "
            "X-PakGPT-Duration-Ms headers. Auth: Bearer == "
            "install_id. Same 401/422/429 as /v1/answer; unknown "
            "voice -> 400 with the available list; model not ready "
            "-> 503 JSON, never a silent empty file.")
def tts_endpoint(req: TtsRequest, request: Request,
                 authorization: str | None = Header(default=None)):
    token = _bearer(authorization)
    if token != req.install_id and token.replace("anon-", "") != req.install_id.replace("anon-", ""):
        raise HTTPException(status_code=401, detail="token does not match install_id")
    allowed, retry_after = _tts_limiter.check(token)
    if not allowed:
        raise HTTPException(status_code=429, detail="rate limit exceeded",
                            headers={"Retry-After": str(retry_after)})
    voice_id = (req.voice or tts_mod.VOICE_NAME).strip().lower()
    if voice_id not in tts_mod.VOICES:
        raise HTTPException(
            status_code=400,
            detail={"error": "unknown voice",
                    "available": [v["id"] for v in tts_mod.list_voices()
                                  if v["available"]]})
    lang = req.language or "ur-Latn"
    if lang not in tts_mod.SUPPORTED_LANGUAGES:
        raise HTTPException(status_code=400, detail="unsupported language")
    if not req.message.strip():
        raise HTTPException(status_code=400, detail="empty message")
    try:
        wav_bytes, duration_ms = tts_mod.synthesize(req.message, lang,
                                                    voice_id)
    except tts_mod.VoiceNotReady:
        meta_log("tts", "error=voice_not_ready")
        raise HTTPException(status_code=503, detail="voice engine not ready")
    except ValueError:
        raise HTTPException(status_code=400, detail="empty message")
    except Exception as exc:  # noqa: BLE001 - fail fast, never hang.
        meta_log("tts", "error=" + type(exc).__name__)
        raise HTTPException(status_code=500, detail="tts_failed")
    meta_log("tts", f"voice={voice_id}",
             f"language={lang}", f"duration_ms={duration_ms}")
    return Response(content=wav_bytes, media_type="audio/wav",
                    headers={"X-PakGPT-Voice": voice_id,
                             "X-PakGPT-Duration-Ms": str(duration_ms)})


@app.post("/v1/document", summary="Upload a PDF / kitab to read",
            description="FILE PARHNA (owner order 2026-12-16 ~22:55 PKT): "
            "the app sends a PDF or .txt as base64; the server extracts "
            "its text and keeps it per-install (max 3 docs, disk-only "
            "until Firestore is connected) so /v1/answer can answer "
            "questions about it. Auth: Bearer <install_id>.")
def document_upload_endpoint(req: DocumentRequest, request: Request,
                             authorization: str | None = Header(default=None)):
    token = _bearer(authorization)
    if token != req.install_id and token.replace("anon-", "") != req.install_id.replace("anon-", ""):
        raise HTTPException(status_code=401, detail="token does not match install_id")
    _rate_limit(token, request)
    from . import documents as documents_mod
    doc, err = documents_mod.save_document(req.install_id, req.filename,
                                           req.file_base64)
    if err is not None:
        detail = {"not_base64": "invalid file", "too_large": "file too large",
                  "unsupported_type": "only PDF and .txt files",
                  "empty": "no readable text in the file",
                  "unreadable": "could not read the file",
                  "bad_install": "invalid install"}.get(err, "could not save")
        raise HTTPException(status_code=422, detail=detail)
    lang = reply_language(detect_language(""), req.language, "") \
        if req.language else "ur-Latn"
    if lang == "en":
        msg = (f"Got it — '{doc['title']}' is saved. Ask me anything "
               f"about it.")
    elif lang == "ur":
        msg = (f"مل گئی — '{doc['title']}' محفوظ کر لی۔ اس کے بارے میں کچھ بھی پوچھیں۔")
    else:
        msg = (f"Mil gayi — '{doc['title']}' save kar li. Is ke baare "
               f"mein kuch bhi poochhein.")
    meta_log("document", f"saved title_chars={doc['chars']}")
    return {"ok": True, "doc": doc, "message": msg}


@app.get("/v1/document", summary="List my uploaded documents")
def document_list_endpoint(request: Request,
                           authorization: str | None = Header(default=None),
                           install_id: str = ""):
    token = _bearer(authorization)
    if not token or (install_id and token != install_id
                     and token.replace("anon-", "") != install_id.replace("anon-", "")):
        raise HTTPException(status_code=401, detail="token does not match install_id")
    _rate_limit(token, request)
    from . import documents as documents_mod
    return {"docs": documents_mod.list_documents(install_id or token)}


@app.delete("/v1/document/{doc_id}", summary="Delete one uploaded document")
def document_delete_endpoint(doc_id: str, request: Request,
                             authorization: str | None = Header(default=None),
                             install_id: str = ""):
    token = _bearer(authorization)
    if not token or (install_id and token != install_id
                     and token.replace("anon-", "") != install_id.replace("anon-", "")):
        raise HTTPException(status_code=401, detail="token does not match install_id")
    _rate_limit(token, request)
    from . import documents as documents_mod
    ok = documents_mod.delete_document(install_id or token, doc_id)
    if not ok:
        raise HTTPException(status_code=404, detail="document not found")
    return {"ok": True}


@app.post("/v1/translate", summary="Translate a sentence",
            description="TRANSLATE (owner order 2026-12-16 ~22:55 PKT): "
            "a whole sentence between languages — own phrase bank "
            "first, then the free public MyMemory service "
            "(opportunistic, never claimed as ours). Single words "
            "belong to the dictionary. No auth needed beyond the "
            "rate limit.")
def translate_endpoint(req: TranslateRequest, request: Request,
                       authorization: str | None = Header(default=None)):
    token = _bearer(authorization) if authorization else None
    _rate_limit(token or "anon-translate", request)
    from . import translate_api as translate_mod
    src = (req.source or "auto").strip()
    tgt = (req.target or "ur-Latn").strip()
    if tgt not in ("en", "ur", "ur-Latn", "sd", "pa", "ps", "bal",
                  "skr", "bn", "ar", "hi"):
        raise HTTPException(status_code=422, detail="unsupported target language")
    if src != "auto" and src not in ("en", "ur", "ur-Latn", "sd", "pa",
                                     "ps", "bal", "skr", "bn", "ar", "hi"):
        raise HTTPException(status_code=422, detail="unsupported source language")
    out, method = translate_mod.translate(req.text, src, tgt,
                                          offline_only=req.offline_only)
    if out is None:
        return {"found": False,
                "message": translate_mod.limitation_text(tgt)}
    return {"found": True, "translation": out, "source": src,
            "target": tgt, "method": method}


@app.get("/v1/dictionary", summary="Look up a word in our dictionary",
            description="APNI DICTIONARY (owner order 2026-12-16 ~23:03 "
            "PKT): the meaning of a word in every language we cover — "
            "own curated data, 250 core words. A word that is not in "
            "the bank returns found:false, never an invented meaning.")
def dictionary_endpoint(request: Request, word: str = "",
                        lang: str = "ur-Latn"):
    _rate_limit("anon-dictionary", request)
    from . import dictionary as dictionary_mod
    if not word or len(word) > 60:
        raise HTTPException(status_code=422, detail="word required")
    entry = dictionary_mod.lookup(word)
    if entry is None:
        return {"found": False, "word": word,
                "coverage": dictionary_mod.coverage()}
    return {"found": True, "word": entry[0],
            "meanings": {code: entry[dictionary_mod._IDX[code]]
                         for code in ("ur", "ur-Latn", "sd", "pa", "ps",
                                      "bal", "skr", "bn")
                         if entry[dictionary_mod._IDX[code]]},
            "gloss": entry[1],
            "rendered": dictionary_mod.render(entry, lang, word),
            "coverage": dictionary_mod.coverage()}


@app.get("/v1/news")
def news_endpoint(request: Request, topic: str = "", lang: str = "en",
                  authorization: str | None = Header(default=None)):
    token = _bearer(authorization)
    _rate_limit(token, request)
    if len(topic) > 200:
        raise HTTPException(status_code=400, detail="topic too long")
    items, err = news_mod.fetch_news(topic=topic, lang=lang, limit=10)
    if err:
        raise HTTPException(status_code=502, detail=err)
    return {"items": items, "as_of": news_mod.as_of_now()}


@app.get("/v1/security/events",
         summary="Recent security events (admin only)")
def security_events(authorization: str | None = Header(default=None)):
    """Security guard v1: newest events + counts. Admin-gated with
    the PAKGPT_ADMIN_TOKEN (unset on the server = disabled, 401).
    The public /v1/health "security" block carries counts only."""
    _require_admin(authorization)
    if guard_mod is None:
        return {"guard": "off", "events": []}
    return {"guard": "v1", "stats": guard_mod.GUARD.stats(),
            "events": guard_mod.GUARD.events(100)}


@app.exception_handler(HTTPException)
async def _http_handler(request: Request, exc: HTTPException):
    return JSONResponse(status_code=exc.status_code,
                        content={"detail": exc.detail},
                        headers=getattr(exc, "headers", None))
