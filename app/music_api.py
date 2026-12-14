"""POST /v1/music + GET /v1/music/{job_id} + download.

Design: MUSIC-ENGINE-DESIGN.md §6. Async only — submit returns
202 immediately; the worker (music_jobs) renders. Same auth as
/v1/answer (Bearer == install_id), same {"detail": ...} error
shape, same /v1/ prefix. Same pattern as /v1/video.

Check order (error catalog §6.1, same as video): body validation
(422 array, or 422 genre_not_available / voice_not_available /
prompt_not_allowed) FIRST, then auth (401), then rate limit (429)
/ queue full (503).

Recorded choices (design §6 — proposals adopted, the owner gave
blanket approval for everything pending 2026-12-14 12:32 PKT, and
loved the PoC tracks 2026-12-14 ~14:53 PKT):
  rate caps: 5 submits/hour per token, 10/hour per IP; polls under
  the existing 60/hour per-token limit. One active job per install
  (a second submit -> 429). Queue cap 5 -> 503 music_queue_full.
  Retention 24 h; after expiry the status record stays with
  result null + error.code music_expired, download -> 410.
  estimated_wait_s is null until render times are measured.
  Duration 15-180 s, default 60. Language ur/en/pa/sd/ps/bal/skr,
  default ur. Seed defaults to the prompt hash (same prompt + seed
  = same audio, gate G8).
  Stage 1 engine is synth-v1 (instrumental only, vocal=False):
  a request carrying lyrics still renders — instrumental for the
  lyrics' genre/tempo, with vocal=False + lyrics_used=False in the
  result (honest, design §2). It never pretends the instrumental
  is the sung song. No voice registry exists yet, so any voice_id
  is 422 voice_not_available. A prompt naming a real singer or a
  copied song is 422 prompt_not_allowed.
  INVISIBLE (same rule as image and video): there is NO music
  button/picker anywhere in the app — the user asks in plain chat
  and the song is made; the feature lives INSIDE the engine.
"""
import os
import shutil

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from . import config
from . import music_genres as genres
from . import music_jobs as jobs
from . import music_prompt as mprompt
from .security import RateLimiter, is_valid_install_token, meta_log

router = APIRouter(prefix="/v1/music", tags=["music"])

_SUBMITS_PER_TOKEN = int(os.environ.get("MUSIC_SUBMITS_PER_TOKEN", "5"))
_SUBMITS_PER_IP = int(os.environ.get("MUSIC_SUBMITS_PER_IP", "10"))
_submit_limiter = RateLimiter(_SUBMITS_PER_TOKEN, _SUBMITS_PER_IP)
_poll_limiter = RateLimiter(config.RATE_LIMIT_PER_TOKEN,
                            config.RATE_LIMIT_PER_IP)

_LANGUAGES = ("ur", "en", "pa", "sd", "ps", "bal", "skr")
_MIN_DURATION_S = 15
_MAX_DURATION_S = 180


class _MusicRequest(BaseModel):
    install_id: str
    prompt: str = Field(min_length=1, max_length=500)
    lyrics: str | None = Field(default=None, max_length=2000)
    genre: str | None = None
    voice_id: str | None = None
    duration_s: int | None = Field(default=None, ge=_MIN_DURATION_S,
                                   le=_MAX_DURATION_S)
    language: str | None = None
    seed: int | None = None
    client_version: str | None = None


def _rate_headers(limiter: RateLimiter, key: str) -> dict:
    remaining, reset = limiter.remaining(key)
    return {"X-RateLimit-Limit": str(limiter.limit_per_token),
            "X-RateLimit-Remaining": str(remaining),
            "X-RateLimit-Reset": str(reset)}


def _bearer(authorization: str | None) -> str:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="missing bearer token")
    token = authorization[7:].strip()
    if not is_valid_install_token(token):
        raise HTTPException(status_code=401, detail="invalid install token")
    return token


def _same_token(a: str, b: str) -> bool:
    strip = lambda t: t[5:] if t.startswith("anon-") else t
    return strip(a) == strip(b)


def _resolve_music(req: _MusicRequest) -> dict:
    """Validated render params. Raises 422 for an unservable
    genre/voice/language or a refused prompt. Runs BEFORE auth
    (error-order rule)."""
    if req.language is not None and req.language not in _LANGUAGES:
        raise HTTPException(status_code=422, detail="unknown language")
    if req.genre is not None and genres.get_genre(req.genre) is None:
        raise HTTPException(status_code=422, detail="genre_not_available")
    # No voice registry exists yet (Stage 2 neural engine): any
    # voice_id is rejected, never substituted.
    if req.voice_id is not None:
        raise HTTPException(status_code=422, detail="voice_not_available")
    blocked = mprompt.prompt_not_allowed(req.prompt)
    if blocked is not None:
        raise HTTPException(status_code=422, detail="prompt_not_allowed")
    params = mprompt.parse_prompt(req.prompt, req.genre, req.duration_s)
    params["seed"] = (req.seed if req.seed is not None
                      else mprompt.derive_seed(req.prompt))
    return params


def _public_job(job: dict) -> dict:
    """The status response shape (design §6.2) — never a prompt,
    never lyrics, never an install id, never a raw detail string."""
    out = {
        "job_id": job["job_id"],
        "status": job["status"],
        "genre": job["genre"],
        "language": job["language"],
        "duration_s": job["duration_s"],
        "engine": job.get("engine", "synth-v1"),
        "vocal": job.get("vocal", False),
        "progress": job.get("progress") or {
            "stage": job["status"], "stage_label": job["status"],
            "percent": None},
        "created_at": job["created_at"],
        "updated_at": job["updated_at"],
    }
    if job.get("status") == "ready" and job.get("result"):
        out["result"] = job["result"]
    if job.get("status") == "failed" and job.get("error"):
        err = job["error"]
        out["error"] = {"code": err.get("code", "music_failed"),
                        "message": err.get("message", "")}
    if job.get("status") == "ready" and not job.get("result"):
        # Expired (swept): the record stays, the file is gone.
        err = job.get("error") or {}
        out["error"] = {"code": err.get("code", "music_expired"),
                        "message": err.get("message", "")}
    if job.get("estimated_wait_s") is not None:
        out["estimated_wait_s"] = job["estimated_wait_s"]
    return out


@router.post("", summary="Submit a music generation job")
def submit_music(req: _MusicRequest, request: Request,
                 authorization: str | None = Header(default=None)):
    # 1. Body validation (422) — genre/voice/language/prompt, BEFORE auth.
    if not is_valid_install_token(req.install_id):
        raise HTTPException(
            status_code=422,
            detail="install_id must be a UUID (optionally anon- prefixed)")
    params = _resolve_music(req)
    # 2. Auth (401).
    token = _bearer(authorization)
    if not _same_token(token, req.install_id):
        raise HTTPException(status_code=401,
                            detail="token does not match install_id")
    # 3. Rate limit (429) — submits only, not polls.
    ip = request.client.host if request.client else "unknown"
    allowed, retry = _submit_limiter.check(token, ip)
    if not allowed:
        raise HTTPException(status_code=429, detail="rate limit exceeded",
                            headers={"Retry-After": str(retry),
                                     **_rate_headers(_submit_limiter, token)})
    # One active job per install — a second submit waits its turn.
    if jobs.active_job_for_install(req.install_id) is not None:
        raise HTTPException(status_code=429, detail="rate limit exceeded",
                            headers=_rate_headers(_submit_limiter, token))
    # Queue full (503).
    if jobs.queue_depth() >= jobs.QUEUE_CAP:
        raise HTTPException(status_code=503, detail="music_queue_full",
                            headers=_rate_headers(_submit_limiter, token))
    job = jobs.create_job(
        install_id=req.install_id, prompt=req.prompt,
        genre=params["genre"], genre_source=params["genre_source"],
        language=req.language or "ur", duration_s=params["duration_s"],
        lyrics=req.lyrics, seed=params["seed"],
        client_version=req.client_version)
    wait = jobs.estimate_wait_s(job)
    meta_log("music_submit", "job=" + job["job_id"],
             "genre=" + params["genre"])
    content = {
        "job_id": job["job_id"],
        "status": "queued",
        "genre": params["genre"],
        "language": job["language"],
        "duration_s": params["duration_s"],
        "engine": "synth-v1",
        "vocal": False,
        "seed": params["seed"],
        "created_at": job["created_at"],
        "estimated_wait_s": wait,
        "poll_after_s": 5,
        "status_url": "/v1/music/" + job["job_id"],
    }
    return JSONResponse(status_code=202, content=content,
                        headers=_rate_headers(_submit_limiter, token))


@router.get("/{job_id}", summary="Poll a music job")
def music_status(job_id: str, request: Request,
                 authorization: str | None = Header(default=None)):
    token = _bearer(authorization)
    ip = request.client.host if request.client else "unknown"
    allowed, retry = _poll_limiter.check(token, ip)
    if not allowed:
        raise HTTPException(status_code=429, detail="rate limit exceeded",
                            headers={"Retry-After": str(retry),
                                     **_rate_headers(_poll_limiter, token)})
    job = jobs.load_job(job_id)
    if job is None or not _same_token(token, job["install_id"]):
        # A job belonging to another install is 404, not 403 — the
        # server must not confirm that another install's job exists.
        raise HTTPException(status_code=404, detail="Not Found")
    if job.get("status") == "ready" and jobs.is_expired(job):
        # Lazy expiry on read (the sweep deletes the files; the
        # record flips here so the client sees it immediately).
        shutil.rmtree(jobs.files_dir(job_id), ignore_errors=True)
        job["result"] = None
        job["error"] = {"code": "music_expired",
                        "message": "That song has expired — please make a new one."}
        jobs.save_job(job)
    return JSONResponse(content=_public_job(job),
                        headers=_rate_headers(_poll_limiter, token))


@router.get("/{job_id}/download", summary="Download a ready song")
def music_download(job_id: str,
                   authorization: str | None = Header(default=None)):
    token = _bearer(authorization)
    job = jobs.load_job(job_id)
    if job is None or not _same_token(token, job["install_id"]):
        raise HTTPException(status_code=404, detail="Not Found")
    if job.get("status") != "ready" or not job.get("result"):
        if job.get("status") == "ready" and job.get("error", {}).get("code") == "music_expired":
            raise HTTPException(status_code=410, detail="music_expired")
        raise HTTPException(status_code=409, detail="music_not_ready")
    if jobs.is_expired(job):
        raise HTTPException(status_code=410, detail="music_expired")
    path = os.path.join(jobs.files_dir(job_id), "music.mp3")
    if not os.path.exists(path):
        raise HTTPException(status_code=410, detail="music_expired")
    return FileResponse(path, media_type="audio/mpeg",
                        filename="pakgpt-music-%s.mp3" % job_id)
