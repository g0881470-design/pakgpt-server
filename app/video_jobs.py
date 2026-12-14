"""Video jobs — store + FIFO worker for POST /v1/video.

Design (VIDEO-SERVER-API-DESIGN-2026-12-14.md §5.2): one renderer
at a time, FIFO by created_at; the HTTP handlers never render
inline — submit returns 202 immediately and the worker does the
minutes-long work. The store is disk JSON (one file per job, same
pattern as the learn queue's disk mode), so jobs survive a server
restart. A job left in "rendering"/"verifying" by a dead worker is
marked "failed" at startup — never stuck forever. A job older
than the render timeout (15 min from submit) fails, never hangs.

Pipeline per job (worker): render frames (own engine,
video_renderer/render_clip1.py) -> encode clean master (ffmpeg)
-> verify gates on the CLEAN master (video_renderer/verify_clip1.py)
-> watermark encode (logo-only corner mark, AFTER verification)
-> format re-check on the delivered file -> ready. A failed gate
is never served, never patched into a pass.

No vendor call anywhere in this path. No prompt text in shared
logs (job_id + status only).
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

# --- recorded choices (design §5.4 items 7 + §4.2/§4.3/§4.4) -----------
# Expiry: a status read after expires_at returns the job record
# with status "ready", result None, error.code "video_expired";
# download after expiry returns 410 video_expired.
# Queue cap N=5 (503 video_queue_full); one active job per install
# (429 on a second submit); retention 24 h for ready files, 7 days
# for failed-job metadata; estimated_wait_s is null until measured
# render times exist (design Q12).
QUEUE_CAP = int(os.environ.get("VIDEO_QUEUE_CAP", "5"))
RETENTION_HOURS = int(os.environ.get("VIDEO_RETENTION_HOURS", "24"))
FAILED_KEEP_DAYS = 7
RENDER_TIMEOUT_S = int(os.environ.get("VIDEO_RENDER_TIMEOUT_S", "900"))

JOB_STATUSES = ("queued", "rendering", "verifying", "ready", "failed")

_RENDER_DURATIONS: list = []  # seconds, last 20 completed renders


def jobs_dir() -> str:
    d = os.environ.get("VIDEO_JOBS_DIR")
    if d:
        return d
    return os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "data", "video_jobs")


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
    return "vid_" + secrets.token_hex(8)


def create_job(install_id: str, scene_id: str, prompt: str, language: str,
               duration_s: int, voice_id, music: str,
               client_version=None, scene_params=None) -> dict:
    os.makedirs(jobs_dir(), exist_ok=True)
    now = _now_iso()
    job = {
        "job_id": new_job_id(),
        "install_id": install_id,
        "scene_id": scene_id,
        "prompt": prompt,
        "language": language,
        "duration_s": duration_s,
        "voice_id": voice_id,
        "music": music,
        "audio": None,  # normalised at render (scene default)
        "scene_params": scene_params,  # dynamic scenes only (Stage 2)
        "status": "queued",
        "progress": {"stage": "queued", "stage_label": "In the queue",
                     "frames_done": 0, "frames_total": 0, "percent": None},
        "result": None,
        "error": None,
        "created_at": now,
        "updated_at": now,
        "client_version": client_version,
        "conflict": None,  # prompt-vs-scene conflict, if recorded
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
    null until at least one render has been measured (design Q12 —
    a guessed number presented as an estimate is worse than null)."""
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
            job["error"] = {"code": "video_failed",
                            "message": "The video could not be rendered — please try again in a bit."}
            job["progress"] = {"stage": "failed",
                               "stage_label": "Failed",
                               "frames_done": 0, "frames_total": 0,
                               "percent": None}
            save_job(job)
            n += 1
    return n


def sweep_expired() -> int:
    """Delete expired ready files (result -> None + video_expired)
    and failed-job records older than FAILED_KEEP_DAYS. Returns
    the number of jobs swept."""
    n = 0
    now = datetime.now(timezone.utc)
    for job in list_jobs():
        if job.get("status") == "ready" and is_expired(job):
            shutil.rmtree(files_dir(job["job_id"]), ignore_errors=True)
            job["result"] = None
            job["error"] = {"code": "video_expired",
                            "message": "That video has expired — please make a new one."}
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

def _ffprobe(path: str) -> dict:
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_format", "-show_streams",
         "-of", "json", path], timeout=60)
    return json.loads(out)


def _format_ok(master: str, delivered: str) -> bool:
    """The watermarked file must match the master exactly on
    duration, resolution, fps and frame count (watermark spec §5)."""
    try:
        a, b = _ffprobe(master), _ffprobe(delivered)
        sa, sb = a["streams"][0], b["streams"][0]
        return (
            abs(float(a["format"]["duration"])
                - float(b["format"]["duration"])) < 0.01
            and sa["width"] == sb["width"]
            and sa["height"] == sb["height"]
            and sa["r_frame_rate"] == sb["r_frame_rate"]
            and sa["nb_frames"] == sb["nb_frames"])
    except Exception:
        return False


def _mark_failed(job: dict, why: str = "") -> dict:
    job["status"] = "failed"
    job["error"] = {"code": "video_failed",
                    "message": "The video could not be rendered — please try again in a bit."}
    job["progress"] = {"stage": "failed", "stage_label": "Failed",
                       "frames_done": job.get("progress", {}).get("frames_done", 0),
                       "frames_total": job.get("progress", {}).get("frames_total", 0),
                       "percent": None}
    if why:
        job["error"]["detail"] = why  # logs only, never user-facing
    save_job(job)
    return job


def render_job(job_id: str) -> dict:
    """Run one job end to end (worker thread, or called directly
    in tests). Returns the final job record.

    Registered scenes (U2) render via video_renderer/render_clip1.py
    (the proven path). Dynamic scenes (scene_id "dyn_...") render
    via video_renderer/render_prompt.py with the job's scene_params
    — a NEW video per prompt, never a replay (Stage 2, owner order
    2026-12-14 ~13:12 PKT)."""
    from .video_prompt import scene_summary
    from .video_renderer import render_clip1
    from .video_renderer.render_prompt import PromptRenderer
    from .video_renderer.verify_clip1 import verify_clip
    from .video_renderer.verify_generic import verify_generic

    job = load_job(job_id)
    if job is None or job.get("status") != "queued":
        return job or {}
    t0 = time.time()
    fdir = files_dir(job_id)
    frames_dir = os.path.join(fdir, "frames")
    kin_path = os.path.join(fdir, "kinematics.json")
    master_path = os.path.join(fdir, "master.mp4")
    out_path = os.path.join(fdir, "video.mp4")
    os.makedirs(frames_dir, exist_ok=True)
    duration_s = int(job.get("duration_s") or 6)
    n_frames = 24 * duration_s
    is_dynamic = str(job.get("scene_id", "")).startswith("dyn_")
    params = job.get("scene_params") or {}
    motion = params.get("motion", "walk") if is_dynamic else "walk"

    def _timed_out() -> bool:
        try:
            return (datetime.now(timezone.utc)
                    - _parse_iso(job["created_at"])).total_seconds() > RENDER_TIMEOUT_S
        except ValueError:
            return False

    try:
        if shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None:
            return _mark_failed(job, "ffmpeg not available on this host")
        # --- 1. render frames (own engine) ---------------------------
        job["status"] = "rendering"
        job["progress"] = {"stage": "rendering",
                           "stage_label": "Drawing frames",
                           "frames_done": 0, "frames_total": n_frames,
                           "percent": 0}
        save_job(job)
        err: list = []

        def _run():
            try:
                if is_dynamic:
                    PromptRenderer(params).main(frames_dir, kin_path)
                else:
                    render_clip1.FRAMES_DIR = frames_dir
                    render_clip1.KIN_PATH = kin_path
                    render_clip1.OUT_DIR = fdir
                    render_clip1.main()
            except Exception as exc:  # noqa: BLE001 - worker must not die
                err.append(exc)

        th = threading.Thread(target=_run, daemon=True)
        th.start()
        while th.is_alive():
            done = len([f for f in os.listdir(frames_dir)
                        if f.endswith(".png")]) if os.path.isdir(frames_dir) else 0
            job["progress"]["frames_done"] = done
            job["progress"]["percent"] = int(done * 100 / n_frames) if done else 0
            save_job(job)
            if _timed_out():
                return _mark_failed(job, "render timeout")
            th.join(timeout=2)
        if err:
            return _mark_failed(job, "renderer: %r" % (err[0],))
        job["progress"]["frames_done"] = n_frames
        job["progress"]["percent"] = 100
        save_job(job)
        # --- 2. encode clean master -----------------------------------
        subprocess.run(
            ["ffmpeg", "-y", "-framerate", "24", "-i",
             os.path.join(frames_dir, "frame_%04d.png"),
             "-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", "24",
             master_path],
            check=True, capture_output=True, timeout=300)
        # --- 3. verify gates on the CLEAN master ----------------------
        job["status"] = "verifying"
        job["progress"] = {"stage": "verifying",
                           "stage_label": "Checking the video",
                           "frames_done": n_frames, "frames_total": n_frames,
                           "percent": None}
        save_job(job)
        if is_dynamic and motion != "walk":
            verdict = verify_generic(frames_dir, master_path, kin_path,
                                     n_frames, float(duration_s))
        else:
            verdict = verify_clip(frames_dir, master_path, kin_path,
                                  n_frames, float(duration_s))
        if verdict["verdict"] != "pass":
            return _mark_failed(
                job, "verifier: " + "; ".join(
                    n for n, p, _ in verdict["checks"] if not p))
        # --- 4. watermark encode (logo-only mark, AFTER verify) ------
        mark = os.path.join(
            os.path.dirname(os.path.abspath(__file__)),
            "video_renderer", "corner-mark-720p-logo-only.png")
        subprocess.run(
            ["ffmpeg", "-y", "-i", master_path, "-i", mark,
             "-filter_complex", "[0:v][1:v]overlay=x=W-w-24:y=H-h-24",
             "-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", "24",
             out_path],
            check=True, capture_output=True, timeout=300)
        if not _format_ok(master_path, out_path):
            return _mark_failed(job, "watermarked format mismatch")
        # --- 5. ready --------------------------------------------------
        shutil.rmtree(frames_dir, ignore_errors=True)
        size_b = os.path.getsize(out_path)
        ready_at = datetime.now(timezone.utc)
        expires = ready_at + timedelta(hours=RETENTION_HOURS)
        job["status"] = "ready"
        job["progress"] = {"stage": "ready", "stage_label": "Ready",
                           "frames_done": n_frames, "frames_total": n_frames,
                           "percent": 100}
        job["result"] = {
            "video_url": "/v1/video/%s/download" % job_id,
            "duration_s": duration_s,
            "resolution": "1280x720",
            "fps": 24,
            "codec": "h264",
            "format": "mp4",
            "file_size_bytes": size_b,
            "expires_at": expires.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "checks": {"verdict": "pass",
                       "foot_slide_px": verdict["foot_slide_px"],
                       "flicker_max_jump_pct": verdict["flicker_max_jump_pct"]},
        }
        if is_dynamic:
            job["result"]["dynamic"] = True
            job["result"]["scene_summary"] = scene_summary(params)
        job["audio"] = "silent"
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
    worker is disabled (VIDEO_WORKER_ENABLED=0) or already running."""
    global _worker_thread
    if os.environ.get("VIDEO_WORKER_ENABLED", "1") == "0":
        return False
    if _worker_thread is not None and _worker_thread.is_alive():
        return False
    _worker_stop.clear()
    _worker_thread = threading.Thread(target=_worker_loop, daemon=True,
                                      name="video-worker")
    _worker_thread.start()
    return True


def stop_worker() -> None:
    _worker_stop.set()
