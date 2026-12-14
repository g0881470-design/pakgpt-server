"""Public API (owner order 2026-12-14 ~08:32 PKT): the same engine
behind /v1/*, behind versioned routes /api/v1/* with per-developer
API keys. Skeleton scope: key auth + per-key rate limits + the
X-RateLimit-* headers + the six endpoints. NO signup yet (owner
decision D5) — keys are issued by the owner with
tools/issue_api_key.py. No billing, no tiers beyond the testing cap
(D5/D8 open). Keys are stored ONLY as SHA-256 hashes in
data/api_keys.json; the raw key is printed once at issuance.

Rate limits (code, not design): 60/hr per key, 120/hr per IP —
the same numbers as the app's per-token limits (config.py).
Per-endpoint caps (staged contract vision_image_contracts_v2.md
§1.6, now live in code for the PUBLIC routes only): vision 30/hr,
image 20/hr per key. D1 settled by implementation; D2 (shared pool)
and D4 (401/422 not counted) settled by code-read of
security.RateLimiter + main._rate_limit; D3 (X-RateLimit-* headers)
settled by implementation here.
"""

import hashlib
import json
import os
import time

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator

from . import answer as answer_mod
from . import cache as cache_mod
from . import config, imagegen, kb, learn, news as news_mod
from . import vision as vision_mod
from .language import detect_language, reply_language
from .security import RateLimiter, is_valid_install_token, meta_log

API_VERSION = "1.0"
# The install_id is still required in the body (the pipeline uses it
# for per-install context) and must be a UUID — but the API key, not
# the install_id, is the auth here. Unlike /v1/answer, the Bearer is
# NOT compared with install_id: the key is the credential.

_LIMIT_PER_KEY = int(os.environ.get("PUBLIC_API_RATE_LIMIT_PER_KEY", "60"))
_LIMIT_PER_IP = int(os.environ.get("PUBLIC_API_RATE_LIMIT_PER_IP", "120"))
_VISION_PER_KEY = int(os.environ.get("PUBLIC_API_VISION_PER_KEY", "30"))
_IMAGE_PER_KEY = int(os.environ.get("PUBLIC_API_IMAGE_PER_KEY", "20"))

_api_limiter = RateLimiter(_LIMIT_PER_KEY, _LIMIT_PER_IP)
_vision_limiter = RateLimiter(_VISION_PER_KEY, _LIMIT_PER_IP)
_image_limiter = RateLimiter(_IMAGE_PER_KEY, _LIMIT_PER_IP)

router = APIRouter(prefix="/api/v1", tags=["public-api"])


def _keys_path() -> str:
    return os.environ.get("API_KEYS_PATH") or os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "data", "api_keys.json")


def _key_hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


_KEYS_CACHE: dict = {"mtime": None, "keys": {}}


def load_keys() -> dict:
    """{hash: row} from data/api_keys.json; reloaded when the file
    changes, so a newly issued key works without a restart."""
    path = _keys_path()
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        _KEYS_CACHE.update(mtime=None, keys={})
        return {}
    if _KEYS_CACHE["mtime"] == mtime and _KEYS_CACHE["keys"] is not None:
        return _KEYS_CACHE["keys"]
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    keys = {}
    for row in data.get("keys", []) or []:
        if isinstance(row, dict) and row.get("hash"):
            keys[row["hash"]] = row
    _KEYS_CACHE.update(mtime=mtime, keys=keys)
    return keys


def _api_key(authorization: str | None = None,
             x_api_key: str | None = None) -> dict:
    """The authenticated key row, or 401. Accepts Bearer or
    X-API-Key. Never logs the key itself (metadata only)."""
    key = None
    if authorization and authorization.startswith("Bearer "):
        key = authorization[7:].strip()
    elif x_api_key:
        key = x_api_key.strip()
    if not key:
        raise HTTPException(status_code=401, detail="missing api key")
    row = load_keys().get(_key_hash(key))
    if row is None or row.get("disabled"):
        raise HTTPException(status_code=401, detail="invalid api key")
    return row


def _raw_key(authorization: str | None, x_api_key: str | None) -> str:
    """The raw key string the caller sent (Bearer wins over
    X-API-Key), for hashing — never logged."""
    if authorization and authorization.startswith("Bearer "):
        return authorization[7:].strip()
    return (x_api_key or "").strip()


def _rate_headers(limiter: RateLimiter, key_hash: str) -> dict:
    remaining, reset = limiter.remaining(key_hash)
    return {
        "X-RateLimit-Limit": str(limiter.limit_per_token),
        "X-RateLimit-Remaining": str(remaining),
        "X-RateLimit-Reset": str(reset),
    }


def _check_limits(key_hash: str, ip: str, endpoint: str | None = None):
    """Per-key + per-IP limit, then the per-endpoint cap (vision /
    image). Raises 429 with Retry-After. Auth runs before this, so
    401s are never counted (D4)."""
    allowed, retry = _api_limiter.check(key_hash, ip)
    if not allowed:
        raise HTTPException(status_code=429, detail="rate limit exceeded",
                            headers={"Retry-After": str(retry),
                                     **_rate_headers(_api_limiter, key_hash)})
    if endpoint == "vision":
        allowed, retry = _vision_limiter.check(key_hash, ip)
        if not allowed:
            raise HTTPException(status_code=429,
                                detail="rate limit exceeded",
                                headers={"Retry-After": str(retry),
                                         **_rate_headers(_vision_limiter,
                                                        key_hash)})
    if endpoint == "image":
        allowed, retry = _image_limiter.check(key_hash, ip)
        if not allowed:
            raise HTTPException(status_code=429,
                                detail="rate limit exceeded",
                                headers={"Retry-After": str(retry),
                                         **_rate_headers(_image_limiter,
                                                        key_hash)})


def _limiter_for(endpoint: str | None) -> RateLimiter:
    if endpoint == "vision":
        return _vision_limiter
    if endpoint == "image":
        return _image_limiter
    return _api_limiter


def _respond(payload: dict, key_hash: str,
             endpoint: str | None = None) -> JSONResponse:
    return JSONResponse(content=payload,
                        headers=_rate_headers(_limiter_for(endpoint),
                                              key_hash))


# --- Request models (same fields as the /v1/* models in main.py;
# duplicated here so main.py and public_api.py do not import each
# other — the contract is the same, the auth is different). ---

class _Turn(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    text: str = Field(max_length=config.MAX_MESSAGE_CHARS)


class _AnswerRequest(BaseModel):
    install_id: str
    message: str = Field(min_length=1, max_length=config.MAX_MESSAGE_CHARS)
    history: list[_Turn] = Field(default_factory=list,
                                 max_length=config.MAX_HISTORY_TURNS)
    language: str | None = None

    @field_validator("install_id")
    @classmethod
    def _install_id(cls, v):
        if not is_valid_install_token(v):
            raise ValueError("install_id must be a UUID (optionally anon- prefixed)")
        return v


class _LearnRequest(BaseModel):
    install_id: str
    question: str = Field(min_length=1, max_length=config.MAX_MESSAGE_CHARS)
    language: str | None = None

    @field_validator("install_id")
    @classmethod
    def _install_id(cls, v):
        if not is_valid_install_token(v):
            raise ValueError("install_id must be a UUID (optionally anon- prefixed)")
        return v


class _VisionRequest(BaseModel):
    install_id: str
    image_base64: str = Field(min_length=1, max_length=1_400_000)
    message: str = Field(default="", max_length=config.MAX_MESSAGE_CHARS)
    language: str | None = None

    @field_validator("install_id")
    @classmethod
    def _install_id(cls, v):
        if not is_valid_install_token(v):
            raise ValueError("install_id must be a UUID (optionally anon- prefixed)")
        return v


class _ImageRequest(BaseModel):
    install_id: str
    prompt: str = Field(min_length=1, max_length=imagegen.MAX_PROMPT_CHARS)
    language: str | None = None

    @field_validator("install_id")
    @classmethod
    def _install_id(cls, v):
        if not is_valid_install_token(v):
            raise ValueError("install_id must be a UUID (optionally anon- prefixed)")
        return v


_ENDPOINTS = ["/api/v1/health", "/api/v1/answer", "/api/v1/learn",
              "/api/v1/news", "/api/v1/vision", "/api/v1/image"]


@router.get("/health")
def public_health():
    """Public status — no auth, not rate-limited (like /v1/health)."""
    return {
        "status": "ok",
        "api": "pakgpt-public",
        "api_version": API_VERSION,
        "server_version": config.VERSION,
        "kb_docs": len(kb.load_kb()),
        "endpoints": _ENDPOINTS,
    }


@router.post("/answer")
def public_answer(req: _AnswerRequest, request: Request,
                  authorization: str | None = Header(default=None),
                  x_api_key: str | None = Header(default=None)):
    row = _api_key(authorization, x_api_key)
    key_hash = _key_hash(_raw_key(authorization, x_api_key))
    ip = request.client.host if request.client else "unknown"
    _check_limits(key_hash, ip)
    started = time.time()
    detected = detect_language(req.message)
    lang = reply_language(detected, req.language)
    history = [{"role": t.role, "text": t.text} for t in req.history]
    try:
        out = answer_mod.answer(req.message, lang, history,
                                install_id=req.install_id)
    except Exception as exc:  # noqa: BLE001 - fail fast, never hang.
        meta_log("public_answer", "error=" + type(exc).__name__,
                 "key=" + row.get("name", "?"))
        raise HTTPException(status_code=500, detail="answer_failed")
    meta_log("public_answer", f"category={out['category']}",
             f"confidence={out['confidence']}",
             "key=" + row.get("name", "?"))
    return _respond({
        "answer": out["answer"],
        "sources": out["sources"],
        "category": out["category"],
        "confidence": out["confidence"],
        "fresh_as_of": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "fallback": out["fallback"],
        "quality_check": out.get("quality_check", "passed"),
        "language_gap": out.get("language_gap", False),
    }, key_hash)


@router.post("/learn")
def public_learn(req: _LearnRequest, request: Request,
                 authorization: str | None = Header(default=None),
                 x_api_key: str | None = Header(default=None)):
    row = _api_key(authorization, x_api_key)
    key_hash = _key_hash(_raw_key(authorization, x_api_key))
    ip = request.client.host if request.client else "unknown"
    _check_limits(key_hash, ip)
    detected = detect_language(req.question)
    lang = reply_language(detected, req.language)
    learn.queue_question(req.install_id, req.question, lang)
    meta_log("public_learn", "queued=1", "key=" + row.get("name", "?"))
    return _respond({"queued": True}, key_hash)


@router.post("/vision")
def public_vision(req: _VisionRequest, request: Request,
                  authorization: str | None = Header(default=None),
                  x_api_key: str | None = Header(default=None)):
    row = _api_key(authorization, x_api_key)
    key_hash = _key_hash(_raw_key(authorization, x_api_key))
    ip = request.client.host if request.client else "unknown"
    _check_limits(key_hash, ip, endpoint="vision")
    detected = detect_language(req.message or "")
    lang = reply_language(detected, req.language)
    try:
        out = vision_mod.answer_vision(req.image_base64, req.message, lang)
    except Exception as exc:  # noqa: BLE001 - fail fast, never hang.
        meta_log("public_vision", "error=" + type(exc).__name__,
                 "key=" + row.get("name", "?"))
        raise HTTPException(status_code=500, detail="vision_failed")
    if out.get("error") in ("not_base64", "bad_image"):
        raise HTTPException(status_code=422, detail="invalid image")
    if out.get("error") == "too_large":
        raise HTTPException(status_code=422, detail="image too large")
    meta_log("public_vision", f"confidence={out['confidence']}",
             "key=" + row.get("name", "?"))
    return _respond({
        "answer": out["answer"],
        "sources": [],
        "category": "VISION",
        "confidence": out["confidence"],
        "fresh_as_of": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "fallback": out["fallback"],
        "quality_check": "passed",
    }, key_hash, endpoint="vision")


@router.post("/image")
def public_image(req: _ImageRequest, request: Request,
                 authorization: str | None = Header(default=None),
                 x_api_key: str | None = Header(default=None)):
    row = _api_key(authorization, x_api_key)
    key_hash = _key_hash(_raw_key(authorization, x_api_key))
    ip = request.client.host if request.client else "unknown"
    _check_limits(key_hash, ip, endpoint="image")
    detected = detect_language(req.prompt)
    lang = reply_language(detected, req.language)
    try:
        out = imagegen.generate(req.prompt, lang)
    except Exception as exc:  # noqa: BLE001 - fail fast, never hang.
        meta_log("public_image", "error=" + type(exc).__name__,
                 "key=" + row.get("name", "?"))
        raise HTTPException(status_code=500, detail="image_failed")
    meta_log("public_image", f"confidence={out['confidence']}",
             f"fallback={out['fallback']}",
             f"refused={out.get('refused', False)}",
             (f"category={out.get('refusal_category')}"
              if out.get("refused") else ""),
             "key=" + row.get("name", "?"))
    return _respond({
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
    }, key_hash, endpoint="image")


@router.get("/news")
def public_news(request: Request, topic: str = "", lang: str = "en",
                authorization: str | None = Header(default=None),
                x_api_key: str | None = Header(default=None)):
    row = _api_key(authorization, x_api_key)
    key_hash = _key_hash(_raw_key(authorization, x_api_key))
    ip = request.client.host if request.client else "unknown"
    _check_limits(key_hash, ip)
    if len(topic) > 200:
        raise HTTPException(status_code=400, detail="topic too long")
    items, err = news_mod.fetch_news(topic=topic, lang=lang, limit=10)
    if err:
        raise HTTPException(status_code=502, detail=err)
    meta_log("public_news", "key=" + row.get("name", "?"))
    return _respond({"items": items, "as_of": news_mod.as_of_now()},
                    key_hash)
