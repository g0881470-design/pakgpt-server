"""POST /v1/video + GET /v1/video/{job_id} + download.

Design: VIDEO-SERVER-API-DESIGN-2026-12-14.md. Async only — submit
returns 202 immediately; the worker (video_jobs) renders. Same
auth as /v1/answer (Bearer == install_id), same {"detail": ...}
error shape, same /v1/ prefix.

Check order (error catalog §1.2, applied here): body validation
(422 array, or 422 scene_not_available / voice_not_available)
FIRST, then auth (401), then rate limit (429) / queue full (503).
A client that gets a 422 fixes the body; a 401 fixes the token.

Recorded choices (design §5.4/§6 — proposals adopted, the owner
gave blanket approval for everything pending 2026-12-14 12:32 PKT):
  rate caps: 5 submits/hour per token, 10/hour per IP; polls under
  the existing 60/hour per-token limit. One active job per install
  (a second submit -> 429). Queue cap 5 -> 503 video_queue_full.
  Retention 24 h; after expiry the status record stays with
  result null + error.code video_expired, download -> 410.
  estimated_wait_s is null until render times are measured.
  Scene-vs-prompt conflict: the scene wins, recorded on the job.
  Prompt-only submits are accepted and mapped to an approved scene
  when the prompt matches one exactly; ANY other prompt renders a
  NEW dynamic scene (Stage 2, owner order 2026-12-14 ~13:12 PKT) —
  a prompt NEVER gets 422 scene_not_available and NEVER replays
  the sample clip. Registered scenes render at their fixed
  duration (the request's duration_s is ignored for them);
  dynamic scenes honour the requested duration (5-10 s).
  INVISIBLE (owner order 2026-12-14 ~13:13 PKT): there is NO
  video button/picker anywhere in the app — the user asks in
  plain chat and the video is made; the feature lives INSIDE the
  engine. The v1.16.16 app client's scene picker must be REMOVED
  in v1.16.17 (flagged in docs/VIDEO-CONTRACT.md).
"""
import os
import shutil

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

from . import config
from . import video_jobs as jobs
from . import video_prompt as vprompt
from . import video_scenes as scenes
from .security import RateLimiter, is_valid_install_token, meta_log

router = APIRouter(prefix="/v1/video", tags=["video"])

_SUBMITS_PER_TOKEN = int(os.environ.get("VIDEO_SUBMITS_PER_TOKEN", "5"))
_SUBMITS_PER_IP = int(os.environ.get("VIDEO_SUBMITS_PER_IP", "10"))
_submit_limiter = RateLimiter(_SUBMITS_PER_TOKEN, _SUBMITS_PER_IP)
_poll_limiter = RateLimiter(config.RATE_LIMIT_PER_TOKEN,
                            config.RATE_LIMIT_PER_IP)

_LANGUAGES = ("ur", "en", "pa", "sd", "ps", "bal", "skr")
_MUSIC = ("off", "on", "music-only", "voiceover", "silent")


class _VideoRequest(BaseModel):
    install_id: str
    prompt: str = Field(min_length=1, max_length=500)
    scene_id: str | None = None
    duration_s: int | None = Field(default=None, ge=5, le=10)
    language: str | None = None
    voice_id: str | None = None
    music: str = "off"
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


def _resolve_scene(req: _VideoRequest) -> tuple:
    """(scene_id, conflict_or_None, scene_params_or_None). Raises
    422 for an unservable scene or voice. Runs BEFORE auth
    (error-order rule).

    Stage 2 (prompt-driven): an explicit scene_id must be
    registered (unknown -> 422 scene_not_available). A prompt-only
    submit maps to a registered scene ONLY when the prompt parses
    to exactly that scene (U2 cache hit); ANY other prompt renders
    a NEW dynamic scene (scene_id "dyn_...") — never 422, never a
    replay of the sample clip."""
    if req.language is not None and req.language not in _LANGUAGES:
        raise HTTPException(status_code=422, detail="unknown language")
    if req.music not in _MUSIC:
        raise HTTPException(status_code=422, detail="unknown music value")
    if req.scene_id is not None:
        spec = scenes.get_scene(req.scene_id)
        if spec is None:
            raise HTTPException(status_code=422,
                                detail="scene_not_available")
        scene_id = req.scene_id
        scene_params = None
        conflict = None
        mapped = scenes.map_prompt_to_scene(req.prompt)
        if mapped is not None and mapped != scene_id:
            # Scene wins; the conflict is recorded on the job.
            conflict = {"prompt_mapped_to": mapped,
                        "scene_used": scene_id}
    else:
        conflict = None  # prompt-only submits have no scene conflict
        params = vprompt.parse_prompt(req.prompt, req.duration_s)
        # Cache hit ONLY when the prompt both parses to a registered
        # scene AND names it by keyword — defaults alone (e.g. a
        # gibberish prompt parsing to walk/sunrise/village) must NOT
        # replay the sample clip; they render a fresh dynamic scene.
        mapped = scenes.map_prompt_to_scene(req.prompt)
        if mapped == "U2" and vprompt.is_u2(params):
            scene_id, scene_params = "U2", None
        else:
            scene_id, scene_params = (vprompt.dynamic_scene_id(params),
                                      params)
    # Voice rules: a speaking scene needs its assigned voice id; a
    # non-speaking scene takes none. No voice registry exists yet,
    # so any voice_id on a non-speaking scene is rejected, never
    # substituted (design §1.1). Dynamic scenes are non-speaking
    # (silent) — spoken dialogue waits for the own voice engine.
    if scene_params is None:
        spec = scenes.get_scene(scene_id)
        if spec.get("audio") == "voiceover":
            allowed = spec.get("voices") or []
            if not req.voice_id or req.voice_id not in allowed:
                raise HTTPException(status_code=422,
                                    detail="voice_not_available")
        elif req.voice_id is not None:
            raise HTTPException(status_code=422,
                                detail="voice_not_available")
    elif req.voice_id is not None:
        raise HTTPException(status_code=422, detail="voice_not_available")
    return scene_id, conflict, scene_params


def _public_job(job: dict) -> dict:
    """The status response shape (design §1.2) — never a prompt,
    never an install id, never a raw detail string."""
    out = {
        "job_id": job["job_id"],
        "status": job["status"],
        "scene_id": job["scene_id"],
        "language": job["language"],
        "duration_s": job["duration_s"],
        "progress": job.get("progress") or {
            "stage": job["status"], "stage_label": job["status"],
            "frames_done": 0, "frames_total": 0, "percent": None},
        "created_at": job["created_at"],
        "updated_at": job["updated_at"],
    }
    if job.get("status") == "ready" and job.get("result"):
        out["result"] = job["result"]
    if job.get("status") == "failed" and job.get("error"):
        err = job["error"]
        out["error"] = {"code": err.get("code", "video_failed"),
                        "message": err.get("message", "")}
    if job.get("status") == "ready" and not job.get("result"):
        # Expired (swept): the record stays, the file is gone.
        err = job.get("error") or {}
        out["error"] = {"code": err.get("code", "video_expired"),
                        "message": err.get("message", "")}
    if job.get("estimated_wait_s") is not None:
        out["estimated_wait_s"] = job["estimated_wait_s"]
    return out


@router.post("", summary="Submit a video render job")
def submit_video(req: _VideoRequest, request: Request,
                 authorization: str | None = Header(default=None)):
    # 1. Body validation (422) — scene/voice/language/music, BEFORE auth.
    if not is_valid_install_token(req.install_id):
        raise HTTPException(
            status_code=422,
            detail="install_id must be a UUID (optionally anon- prefixed)")
    scene_id, conflict, scene_params = _resolve_scene(req)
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
        raise HTTPException(status_code=503, detail="video_queue_full",
                            headers=_rate_headers(_submit_limiter, token))
    if scene_params is not None:
        # Dynamic scene: honour the requested duration (5-10 s).
        duration = req.duration_s or 6
    else:
        # Registered scene: fixed duration (request ignored).
        duration = scenes.get_scene(scene_id)["duration_s"]
    job = jobs.create_job(
        install_id=req.install_id, scene_id=scene_id, prompt=req.prompt,
        language=req.language or "ur", duration_s=duration,
        voice_id=req.voice_id, music=req.music,
        client_version=req.client_version, scene_params=scene_params)
    if conflict:
        job["conflict"] = conflict
        jobs.save_job(job)
    wait = jobs.estimate_wait_s(job)
    meta_log("video_submit", "job=" + job["job_id"],
             "scene=" + scene_id)
    content = {
        "job_id": job["job_id"],
        "status": "queued",
        "scene_id": scene_id,
        "language": job["language"],
        "duration_s": duration,
        "created_at": job["created_at"],
        "estimated_wait_s": wait,
        "poll_after_s": 10,
        "status_url": "/v1/video/" + job["job_id"],
    }
    if scene_params is not None:
        content["scene_summary"] = vprompt.scene_summary(scene_params)
    return JSONResponse(status_code=202, content=content,
                        headers=_rate_headers(_submit_limiter, token))


@router.get("/{job_id}", summary="Poll a video job")
def video_status(job_id: str, request: Request,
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
        job["error"] = {"code": "video_expired",
                        "message": "That video has expired — please make a new one."}
        jobs.save_job(job)
    return JSONResponse(content=_public_job(job),
                        headers=_rate_headers(_poll_limiter, token))


@router.get("/{job_id}/download", summary="Download a ready video")
def video_download(job_id: str,
                   authorization: str | None = Header(default=None)):
    token = _bearer(authorization)
    job = jobs.load_job(job_id)
    if job is None or not _same_token(token, job["install_id"]):
        raise HTTPException(status_code=404, detail="Not Found")
    if job.get("status") != "ready" or not job.get("result"):
        if job.get("status") == "ready" and job.get("error", {}).get("code") == "video_expired":
            raise HTTPException(status_code=410, detail="video_expired")
        raise HTTPException(status_code=409, detail="video_not_ready")
    if jobs.is_expired(job):
        raise HTTPException(status_code=410, detail="video_expired")
    path = os.path.join(jobs.files_dir(job_id), "video.mp4")
    if not os.path.exists(path):
        raise HTTPException(status_code=410, detail="video_expired")
    return FileResponse(path, media_type="video/mp4",
                        filename="pakgpt-video-%s.mp4" % job_id)
