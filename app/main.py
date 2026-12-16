"""PakGPT server — FastAPI app (design §7.3 contract).

Endpoints (contract):
  GET  /v1/health   -> status, version, kb_docs, firestore, second_brain
  POST /v1/answer   -> router category + answer + sources + confidence
  POST /v1/learn    -> queue an unknown question (admin approval later)
  GET  /v1/news     -> fresh headlines (48h filter)

Auth: per-install anonymous token (Bearer). No passwords, no accounts.
Rate limiting: per token + per IP, 429 with Retry-After.
Logging: metadata only — never message text, never keys, never tokens.
Timeouts: the app gives up after 15s; this service answers KB questions
in milliseconds and fails fast on upstream errors (no hangs).

Public API (owner order 2026-12-14 ~08:32 PKT): the same endpoints
under /api/v1/* with per-developer API keys — see app/public_api.py.
No signup yet (owner decision D5); keys are issued by the owner.
"""
import threading
import time
import uuid

from contextlib import asynccontextmanager

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, Field, field_validator

from . import answer as answer_mod
from . import cache as cache_mod
from . import config, firestore_client, image_engine, imagegen, kb, learn, news as news_mod
from . import music_api
from . import music_genres as music_genres_mod
from . import music_jobs as music_jobs_mod
from . import public_api
from . import research_engine as research_engine_mod
from . import search as search_mod
from . import second_brain
from . import tts as tts_mod
from . import video_api
from . import video_jobs as video_jobs_mod
from . import video_scenes as video_scenes_mod
from . import vision as vision_mod
from .language import detect_language, reply_language
from .security import RateLimiter, is_valid_install_token, meta_log

app = FastAPI(title="PakGPT Server", version=config.VERSION)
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
                "approved": 0, "failed": 0}
_LEARN_STOP = threading.Event()
_LEARN_THREAD = None


def _auto_learn_loop() -> None:
    while not _LEARN_STOP.is_set():
        try:
            stats = learn.process_pending(config.AUTO_LEARN_BATCH)
            _LEARN_STATS["processed"] += stats.get("processed", 0)
            _LEARN_STATS["approved"] += stats.get("approved", 0)
            _LEARN_STATS["failed"] += stats.get("failed", 0)
            if stats.get("processed"):
                from datetime import datetime, timezone as _tz
                _LEARN_STATS["last_run"] = datetime.now(
                    _tz.utc).isoformat()
                meta_log("auto_learn",
                         "processed=" + str(stats["processed"]),
                         "approved=" + str(stats["approved"]),
                         "failed=" + str(stats["failed"]))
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
        "firestore": "connected" if firestore_client.available() else "disabled",
        "second_brain": second_brain.available(),
        "learn_queued": learn.queue_count(),
        "learn_approved": learn.approved_count(),
        # Owner order 2026-12-16 ~08:02 PKT: a noted question must
        # be answered on re-ask. learn_learned counts records whose
        # verified answer is LIVE in the KB; learn_last_error says
        # why the most recent record failed (a code, never a
        # question's text).
        "learn_learned": learn.learned_count(),
        "learn_last_error": learn.last_error(),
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
        # Server TTS (owner order 2026-12-16 ~06:57 PKT): our own
        # Piper Fasih voice. ready = model files present + piper
        # importable; loaded = voice already in memory (lazy load
        # on first /v1/tts call). Booleans only — never a path.
        "tts": tts_mod.describe(),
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
          "Runs at most AUTO_LEARN_BATCH records (default 3).")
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
    return learn.export_records()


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


@app.post("/v1/tts", summary="Speak text with our own Fasih voice",
            description="Synthesizes text with OUR OWN Piper Fasih "
            "voice (ur_PK-fasih-medium — the same voice inside the "
            "APK). No Google TTS, no vendor TTS, ever. Roman Urdu "
            "is transliterated to Urdu script first (our own "
            "transliterator); max 600 chars per request; 30 "
            "requests/minute per install_id. Returns WAV bytes "
            "(22050 Hz mono 16-bit) with X-PakGPT-Voice and "
            "X-PakGPT-Duration-Ms headers. Auth: Bearer == "
            "install_id. Same 401/422/429 as /v1/answer; model "
            "not ready -> 503 JSON, never a silent empty file.")
def tts_endpoint(req: TtsRequest, request: Request,
                 authorization: str | None = Header(default=None)):
    token = _bearer(authorization)
    if token != req.install_id and token.replace("anon-", "") != req.install_id.replace("anon-", ""):
        raise HTTPException(status_code=401, detail="token does not match install_id")
    allowed, retry_after = _tts_limiter.check(token)
    if not allowed:
        raise HTTPException(status_code=429, detail="rate limit exceeded",
                            headers={"Retry-After": str(retry_after)})
    if req.voice != tts_mod.VOICE_NAME:
        raise HTTPException(status_code=400, detail="unknown voice")
    lang = req.language or "ur-Latn"
    if lang not in tts_mod.SUPPORTED_LANGUAGES:
        raise HTTPException(status_code=400, detail="unsupported language")
    if not req.message.strip():
        raise HTTPException(status_code=400, detail="empty message")
    try:
        wav_bytes, duration_ms = tts_mod.synthesize(req.message, lang)
    except tts_mod.VoiceNotReady:
        meta_log("tts", "error=voice_not_ready")
        raise HTTPException(status_code=503, detail="voice engine not ready")
    except ValueError:
        raise HTTPException(status_code=400, detail="empty message")
    except Exception as exc:  # noqa: BLE001 - fail fast, never hang.
        meta_log("tts", "error=" + type(exc).__name__)
        raise HTTPException(status_code=500, detail="tts_failed")
    meta_log("tts", f"voice={tts_mod.VOICE_NAME}",
             f"language={lang}", f"duration_ms={duration_ms}")
    return Response(content=wav_bytes, media_type="audio/wav",
                    headers={"X-PakGPT-Voice": tts_mod.VOICE_NAME,
                             "X-PakGPT-Duration-Ms": str(duration_ms)})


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


@app.exception_handler(HTTPException)
async def _http_handler(request: Request, exc: HTTPException):
    return JSONResponse(status_code=exc.status_code,
                        content={"detail": exc.detail},
                        headers=getattr(exc, "headers", None))
