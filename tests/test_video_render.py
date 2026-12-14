"""The REAL render path: one U2 job end to end on the own engine.

This is the test that proves /v1/video actually makes a video —
not a mock. It renders all 144 frames (PIL + numpy), encodes the
clean master (ffmpeg), runs the V1–V7 gates on the clean master,
watermarks (logo-only, AFTER verification), re-checks the delivered
file's format against the master, and returns ready. Slow by
design (~1–2 min); it is the proof, not a shortcut.

U2 is approved and live in production since 2026-12-14 ~13:15 PKT
(blanket approval); the monkeypatch below only restates the live
record for test isolation. The dynamic test proves Stage 2: a
prompt that is NOT U2 renders a NEW video (different sky, motion,
duration) — never a replay of the sample clip.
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


def _frame_md5(video_path, frame_no, tmp_path, tag):
    """Decode one frame to PNG and return its md5 (content proof)."""
    out = str(tmp_path / ("frame-%s-%d.png" % (tag, frame_no)))
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", video_path,
         "-vf", "select='eq(n\\,%d)'" % frame_no, "-vsync", "vfr", out],
        check=True, timeout=60)
    import hashlib
    with open(out, "rb") as fh:
        return hashlib.md5(fh.read()).hexdigest()


def _frame_mean(video_path, frame_no, tmp_path, tag):
    """Mean brightness (0-255) of one decoded frame."""
    out = str(tmp_path / ("mean-%s-%d.png" % (tag, frame_no)))
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", video_path,
         "-vf", "select='eq(n\\,%d)'" % frame_no, "-vsync", "vfr", out],
        check=True, timeout=60)
    import numpy as np
    from PIL import Image
    return float(np.asarray(Image.open(out).convert("L"),
                            dtype=np.float32).mean())


@pytest.mark.slow
def test_render_dynamic_night_walk_is_a_new_video(tmp_path, monkeypatch):
    """Stage 2 proof: 'Ayaan walks in the village at night' renders
    a NEW video — night sky (dark), 6 s, 144 frames, gates pass —
    and its frames differ from the U2 sunrise clip (no replay)."""
    import os
    monkeypatch.setenv("VIDEO_JOBS_DIR", str(tmp_path / "jobs"))
    from app import video_prompt as vprompt

    # Baseline: the U2 sunrise clip, rendered fresh in this test.
    job_u2 = jobs_mod.create_job(
        "anon-" + str(uuid.uuid4()), "U2",
        "Ayaan walks along a village path at sunrise", "ur", 6, None,
        "off")
    fin_u2 = jobs_mod.render_job(job_u2["job_id"])
    assert fin_u2["status"] == "ready", fin_u2.get("error")
    video_u2 = os.path.join(jobs_mod.files_dir(job_u2["job_id"]),
                            "video.mp4")

    # Dynamic: night walk, same duration.
    params = vprompt.parse_prompt("Ayaan walks in the village at night")
    assert params["time"] == "night", params
    job = jobs_mod.create_job(
        "anon-" + str(uuid.uuid4()),
        vprompt.dynamic_scene_id(params),
        "Ayaan walks in the village at night", "ur", 6, None, "off",
        scene_params=params)
    final = jobs_mod.render_job(job["job_id"])
    assert final["status"] == "ready", final.get("error")
    res = final["result"]
    assert res["dynamic"] is True, res
    assert res["scene_summary"].startswith("Ayaan walking"), res
    assert "night" in res["scene_summary"], res
    assert res["duration_s"] == 6 and res["fps"] == 24, res
    assert res["checks"]["verdict"] == "pass", res
    assert res["checks"]["foot_slide_px"] == 0.0, res
    video = os.path.join(jobs_mod.files_dir(job["job_id"]), "video.mp4")
    pv = _ffprobe(video)
    assert pv["streams"][0]["nb_frames"] == "144", pv
    assert abs(float(pv["format"]["duration"]) - 6.0) < 0.01, pv
    # The night sky is dark; the sunrise sky is bright — the prompt
    # changed the picture, not just the file name.
    mean_night = _frame_mean(video, 72, tmp_path, "night")
    mean_sunrise = _frame_mean(video_u2, 72, tmp_path, "u2")
    assert mean_night < mean_sunrise - 20, (mean_night, mean_sunrise)
    # Frames differ — this is a NEW video, not the sample replayed.
    assert _frame_md5(video, 72, tmp_path, "night") != _frame_md5(
        video_u2, 72, tmp_path, "u2")


@pytest.mark.slow
def test_render_dynamic_stand_5s(tmp_path, monkeypatch):
    """Stage 2 proof: a standing scene renders 5 s / 120 frames,
    generic gates pass (no foot-plant gates for a standing pose)."""
    import os
    monkeypatch.setenv("VIDEO_JOBS_DIR", str(tmp_path / "jobs"))
    from app import video_prompt as vprompt

    params = vprompt.parse_prompt(
        "Ayaan stands in the field in the day", duration_s=5)
    assert params["motion"] == "stand" and params["time"] == "day", params
    job = jobs_mod.create_job(
        "anon-" + str(uuid.uuid4()),
        vprompt.dynamic_scene_id(params),
        "Ayaan stands in the field in the day", "ur", 5, None, "off",
        scene_params=params)
    final = jobs_mod.render_job(job["job_id"])
    assert final["status"] == "ready", final.get("error")
    res = final["result"]
    assert res["dynamic"] is True, res
    assert res["duration_s"] == 5, res
    assert res["checks"]["verdict"] == "pass", res
    video = os.path.join(jobs_mod.files_dir(job["job_id"]), "video.mp4")
    pv = _ffprobe(video)
    assert pv["streams"][0]["nb_frames"] == "120", pv
    assert abs(float(pv["format"]["duration"]) - 5.0) < 0.01, pv
