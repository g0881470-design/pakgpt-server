"""Music jobs — store + FIFO worker for POST /v1/music.

Design (MUSIC-ENGINE-DESIGN.md §6.4): mirrors video_jobs.py —
one renderer at a time, FIFO by created_at; the HTTP handlers
never render inline — submit returns 202 immediately and the
worker does the work. The store is disk JSON (one file per job),
so jobs survive a server restart. A job left in
"rendering"/"verifying" by a dead worker is marked "failed" at
startup — never stuck forever. A job older than the render
timeout (15 min from submit) fails, never hangs.

Pipeline per job (worker): compose plan -> render WAV (own synth
engine, music_renderer/render_synth.py) -> encode MP3 192 kbps
(ffmpeg libmp3lame) -> verify gates G1–G8 on the CLEAN master +
delivery-format check on the MP3 (music_renderer/verify_music.py)
-> ready. A failed gate is never served, never patched into a
pass. No watermark step: audio has no visual watermark;
provenance is the job record (engine + genre + seed).

Stage 1 engine is synth-v1 (instrumental only, vocal=False).
The job record carries `engine` so the neural engine (Stage 2)
only has to fill in the render step later — same job record,
same verify gates, same download.

No vendor call anywhere in this path. No prompt text or lyrics
in shared logs (job_id + status only). No user lyrics are
written into the KB automatically — same standing rule as
answers (admin panel only).
"""
import json
import math
import os
import secrets
import shutil
import subprocess
import threading
import time
from datetime import datetime, timedelta, timezone

# --- recorded choices (design §6, same shape as video) -------------------
# Expiry: a status read after expires_at returns the job record
# with status "ready", result None, error.code "music_expired";
# download after expiry returns 410 music_expired.
# Queue cap N=5 (503 music_queue_full); one active job per install
# (429 on a second submit); retention 24 h for ready files, 7 days
# for failed-job metadata; estimated_wait_s is null until measured
# render times exist (a guessed number is worse than null).
QUEUE_CAP = int(os.environ.get("MUSIC_QUEUE_CAP", "5"))
RETENTION_HOURS = int(os.environ.get("MUSIC_RETENTION_HOURS", "24"))
FAILED_KEEP_DAYS = 7
RENDER_TIMEOUT_S = int(os.environ.get("MUSIC_RENDER_TIMEOUT_S", "900"))

JOB_STATUSES = ("queued", "rendering", "verifying", "ready", "failed")
ENGINE = "synth-v1"

_RENDER_DURATIONS: list = []  # seconds, last 20 completed renders


def jobs_dir() -> str:
    d = os.environ.get("MUSIC_JOBS_DIR")
    if d:
        return d
    return os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "data", "music_jobs")


def files_dir(job_id: str) -> str:
    return os.path.join(jobs_dir(), "files", job_id)


def _job_path(job_id: str) -> str:
    return os.path.join(jobs_dir(), job_id + ".json")


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_iso(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(
        tzinfo=timezone.utc)


def new_job_id() -> str:
    return "mus_" + secrets.token_hex(8)


def create_job(install_id: str, prompt: str, genre: str,
               genre_source: str, language: str, duration_s: int,
               lyrics, seed: int, client_version=None) -> dict:
    os.makedirs(jobs_dir(), exist_ok=True)
    now = _now_iso()
    job = {
        "job_id": new_job_id(),
        "install_id": install_id,
        "prompt": prompt,
        "genre": genre,
        "genre_source": genre_source,
        "language": language,
        "duration_s": duration_s,
        "lyrics": lyrics,
        "seed": seed,
        "engine": ENGINE,
        # The synth has no voice: an instrumental for the lyrics'
        # genre/tempo, honestly labelled (design §2). Never a sung
        # song, never a singer's name.
        "vocal": False,
        "lyrics_used": False,
        "status": "queued",
        "progress": {"stage": "queued", "stage_label": "In the queue",
                     "percent": None},
        "result": None,
        "error": None,
        "created_at": now,
        "updated_at": now,
        "client_version": client_version,
    }
    save_job(job)
    return job


def save_job(job: dict) -> None:
    os.makedirs(jobs_dir(), exist_ok=True)
    job["updated_at"] = _now_iso()
    tmp = _job_path(job["job_id"]) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(job, fh, ensure_ascii=False)
    os.replace(tmp, _job_path(job["job_id"]))


def load_job(job_id: str) -> dict | None:
    try:
        with open(_job_path(job_id), encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def list_jobs() -> list:
    out = []
    d = jobs_dir()
    if not os.path.isdir(d):
        return out
    for name in os.listdir(d):
        if name.endswith(".json"):
            job = load_job(name[:-5])
            if job:
                out.append(job)
    out.sort(key=lambda j: j.get("created_at", ""))
    return out


def queue_depth() -> int:
    return sum(1 for j in list_jobs()
               if j.get("status") in ("queued", "rendering", "verifying"))


def queue_position(job_id: str) -> int:
    """1-based position among queued jobs (0 if not queued)."""
    queued = [j for j in list_jobs() if j.get("status") == "queued"]
    for i, j in enumerate(queued):
        if j["job_id"] == job_id:
            return i + 1
    return 0


def active_job_for_install(install_id: str) -> dict | None:
    for j in list_jobs():
        if (j.get("install_id") == install_id
                and j.get("status") in ("queued", "rendering", "verifying")):
            return j
    return None


def estimate_wait_s(job: dict) -> int | None:
    """Honest estimate from queue position + measured render times.
    null until at least one render has been measured (a guessed
    number presented as an estimate is worse than null)."""
    if not _RENDER_DURATIONS:
        return None
    avg = sum(_RENDER_DURATIONS) / len(_RENDER_DURATIONS)
    pos = queue_position(job["job_id"])
    return int(math.ceil(max(pos, 1) * avg))


def is_expired(job: dict) -> bool:
    res = job.get("result") or {}
    exp = res.get("expires_at")
    if not exp:
        return False
    try:
        return datetime.now(timezone.utc) > _parse_iso(exp)
    except ValueError:
        return False


def recover_stuck_jobs() -> int:
    """Startup recovery: a job in rendering/verifying when the
    process died is failed, never left stuck. Queued jobs stay
    queued — the worker picks them up."""
    n = 0
    for job in list_jobs():
        if job.get("status") in ("rendering", "verifying"):
            job["status"] = "failed"
            job["error"] = {"code": "music_failed",
                            "message": "The song could not be made — please try again in a bit."}
            job["progress"] = {"stage": "failed",
                               "stage_label": "Failed", "percent": None}
            save_job(job)
            n += 1
    return n


def sweep_expired() -> int:
    """Delete expired ready files (result -> None + music_expired)
    and failed-job records older than FAILED_KEEP_DAYS. Returns
    the number of jobs swept."""
    n = 0
    now = datetime.now(timezone.utc)
    for job in list_jobs():
        if job.get("status") == "ready" and is_expired(job):
            shutil.rmtree(files_dir(job["job_id"]), ignore_errors=True)
            job["result"] = None
            job["error"] = {"code": "music_expired",
                            "message": "That song has expired — please make a new one."}
            save_job(job)
            n += 1
        elif job.get("status") == "failed":
            try:
                created = _parse_iso(job.get("created_at", ""))
            except ValueError:
                continue
            if now - created > timedelta(days=FAILED_KEEP_DAYS):
                try:
                    os.remove(_job_path(job["job_id"]))
                except OSError:
                    pass
                shutil.rmtree(files_dir(job["job_id"]), ignore_errors=True)
                n += 1
    return n


# --- render pipeline -------------------------------------------------------

def _mark_failed(job: dict, why: str = "") -> dict:
    job["status"] = "failed"
    job["error"] = {"code": "music_failed",
                    "message": "The song could not be made — please try again in a bit."}
    job["progress"] = {"stage": "failed", "stage_label": "Failed",
                       "percent": None}
    if why:
        job["error"]["detail"] = why  # logs only, never user-facing
    save_job(job)
    return job


def render_job(job_id: str) -> dict:
    """Run one job end to end (worker thread, or called directly
    in tests). Returns the final job record.

    Stage 1 (synth-v1): compose plan -> render WAV (own synth
    engine) -> encode MP3 192 kbps -> verify gates G1–G8 on the
    CLEAN master + delivery-format check on the MP3 -> ready.
    A failed gate is never served, never patched into a pass."""
    from .music_renderer import render_synth
    from .music_renderer.verify_music import verify_mp3, verify_wav

    job = load_job(job_id)
    if job is None or job.get("status") != "queued":
        return job or {}
    t0 = time.time()
    fdir = files_dir(job_id)
    wav_path = os.path.join(fdir, "master.wav")
    out_path = os.path.join(fdir, "music.mp3")
    os.makedirs(fdir, exist_ok=True)
    duration_s = int(job.get("duration_s") or 60)
    genre = job.get("genre") or "ghazal"
    seed = int(job.get("seed") or 7)

    def _timed_out() -> bool:
        try:
            return (datetime.now(timezone.utc)
                    - _parse_iso(job["created_at"])).total_seconds() > RENDER_TIMEOUT_S
        except ValueError:
            return False

    try:
        if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
            return _mark_failed(job, "ffmpeg not available on this host")
        # --- 1. compose + render WAV (own engine) ---------------------
        job["status"] = "rendering"
        job["progress"] = {"stage": "rendering",
                           "stage_label": "Making the music",
                           "percent": 10}
        save_job(job)
        spec = render_synth.GENRES[genre]
        plan = render_synth.compose_plan(genre, spec["bpm"],
                                         float(duration_s), seed)
        job["plan"] = plan  # reproducible: same prompt + seed = same audio
        audio = render_synth.render(plan, float(duration_s))
        render_synth.write_wav(wav_path, audio)
        if _timed_out():
            return _mark_failed(job, "render timeout")
        job["progress"]["percent"] = 70
        save_job(job)
        # --- 2. encode clean master (MP3 192 kbps) --------------------
        subprocess.run(
            ["ffmpeg", "-y", "-i", wav_path,
             "-codec:a", "libmp3lame", "-b:a", "192k", out_path],
            check=True, capture_output=True, timeout=300)
        # --- 3. verify gates on the CLEAN master ----------------------
        job["status"] = "verifying"
        job["progress"] = {"stage": "verifying",
                           "stage_label": "Checking the song",
                           "percent": None}
        save_job(job)
        wav_checks = verify_wav(wav_path, float(duration_s))
        if wav_checks["verdict"] != "pass":
            return _mark_failed(job, "verify wav: "
                                + "; ".join(wav_checks["failed"]))
        mp3_checks = verify_mp3(out_path, float(duration_s))
        if mp3_checks["verdict"] != "pass":
            return _mark_failed(job, "verify mp3: %r" % (mp3_checks,))
        # --- 4. ready --------------------------------------------------
        size_b = os.path.getsize(out_path)
        ready_at = datetime.now(timezone.utc)
        expires = ready_at + timedelta(hours=RETENTION_HOURS)
        job["status"] = "ready"
        job["progress"] = {"stage": "ready", "stage_label": "Ready",
                           "percent": 100}
        job["result"] = {
            "audio_url": "/v1/music/%s/download" % job_id,
            "duration_s": duration_s,
            "sample_rate": 44100,
            "channels": 1,
            "codec": "mp3",
            "format": "mp3",
            "file_size_bytes": size_b,
            "vocal": False,
            "lyrics_used": False,
            "expires_at": expires.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "checks": {"verdict": "pass",
                       "peak_dbfs": wav_checks["peak_dbfs"],
                       "rms_dbfs": wav_checks["rms_dbfs"],
                       "clipped_samples": wav_checks["clipped_samples"],
                       "silent_pct": wav_checks["silent_pct"]},
        }
        save_job(job)
        _RENDER_DURATIONS.append(time.time() - t0)
        del _RENDER_DURATIONS[:-20]
        return job
    except Exception as exc:  # noqa: BLE001 - a failed job, not a crash
        return _mark_failed(job, "%s: %s" % (type(exc).__name__, exc))


# --- worker thread ---------------------------------------------------------

_worker_thread: threading.Thread | None = None
_worker_stop = threading.Event()


def _worker_loop() -> None:
    while not _worker_stop.is_set():
        try:
            queued = [j for j in list_jobs() if j.get("status") == "queued"]
            if queued:
                render_job(queued[0]["job_id"])
                sweep_expired()
            else:
                _worker_stop.wait(2)
        except Exception:
            _worker_stop.wait(2)


def start_worker() -> bool:
    """Start the FIFO worker thread (once). Returns False if the
    worker is disabled (MUSIC_WORKER_ENABLED=0) or already running."""
    global _worker_thread
    if os.environ.get("MUSIC_WORKER_ENABLED", "1") == "0":
        return False
    if _worker_thread is not None and _worker_thread.is_alive():
        return False
    _worker_stop.clear()
    _worker_thread = threading.Thread(target=_worker_loop, daemon=True,
                                      name="music-worker")
    _worker_thread.start()
    return True


def stop_worker() -> None:
    _worker_stop.set()
