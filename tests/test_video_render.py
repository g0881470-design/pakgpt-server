"""The REAL render path: one U2 job end to end on the own engine.

This is the test that proves /v1/video actually makes a video —
not a mock. It renders all 144 frames (PIL + numpy), encodes the
clean master (ffmpeg), runs the V1–V7 gates on the clean master,
watermarks (logo-only, AFTER verification), re-checks the delivered
file's format against the master, and returns ready. Slow by
design (~1–2 min); it is the proof, not a shortcut.

The scene registry is empty in production until the owner approves
clip 1 — this test monkeypatches APPROVED (staging-only) so the
pipeline can be proven before approval.
"""
import json
import subprocess
import uuid

import pytest

from app import video_jobs as jobs_mod
from app import video_scenes as scenes_mod


def _ffprobe(path):
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_format", "-show_streams",
         "-of", "json", path], timeout=60)
    return json.loads(out)


@pytest.mark.slow
def test_render_u2_end_to_end(tmp_path, monkeypatch):
    import os
    monkeypatch.setenv("VIDEO_JOBS_DIR", str(tmp_path / "jobs"))
    scenes_mod.APPROVED["U2"] = {
        "motion": "walk",
        "character": "Ayaan",
        "camera": "side view",
        "duration_s": 6,
        "audio": "silent",
        "voice_id": None,
        "renderer": "render_clip1",
        "verifier": "verify_clip1",
        "prompt_keywords": ("walk", "village", "ayaan"),
        "approval": "test-only",
    }
    job = jobs_mod.create_job("anon-" + str(uuid.uuid4()), "U2",
                              "Ayaan walks along a village path at sunrise",
                              "ur", 6, None, "off")
    final = jobs_mod.render_job(job["job_id"])
    assert final["status"] == "ready", final.get("error")
    res = final["result"]
    assert res["duration_s"] == 6, res
    assert res["resolution"] == "1280x720", res
    assert res["fps"] == 24, res
    assert res["codec"] == "h264", res
    assert res["format"] == "mp4", res
    assert res["file_size_bytes"] > 100_000, res
    assert res["checks"]["verdict"] == "pass", res
    assert res["checks"]["foot_slide_px"] == 0.0, res
    assert res["checks"]["flicker_max_jump_pct"] < 25, res
    assert res["expires_at"] is not None, res
    assert res["video_url"] == "/v1/video/%s/download" % job["job_id"], res
    assert final["audio"] == "silent", final
    fdir = jobs_mod.files_dir(job["job_id"])
    video = os.path.join(fdir, "video.mp4")
    master = os.path.join(fdir, "master.mp4")
    assert os.path.exists(video), os.listdir(fdir)
    assert os.path.getsize(video) == res["file_size_bytes"]
    assert os.path.exists(master), "clean master must be kept"
    # The delivered file differs from the master (watermark applied)
    # but matches it exactly on format.
    assert open(video, "rb").read() != open(master, "rb").read()
    pv, pm = _ffprobe(video), _ffprobe(master)
    sv, sm = pv["streams"][0], pm["streams"][0]
    assert abs(float(pv["format"]["duration"])
               - float(pm["format"]["duration"])) < 0.01
    assert sv["width"] == sm["width"] == 1280
    assert sv["height"] == sm["height"] == 720
    assert sv["r_frame_rate"] == sm["r_frame_rate"] == "24/1"
    assert sv["nb_frames"] == sm["nb_frames"] == "144"
    # Frames dir is cleaned up after success.
    assert not os.path.exists(os.path.join(fdir, "frames"))
