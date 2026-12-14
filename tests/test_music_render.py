"""Music render tests — render_job driven directly (no HTTP).

Every Stage 1 genre renders end to end (plan -> WAV -> MP3 192k
-> gates G1–G8 on the clean master -> ready) with measured
numbers, and the genre tables in app/music_genres.py and
app/music_renderer/render_synth.py agree exactly. Determinism
(gate G8): same prompt + seed = byte-identical WAV.
"""
import hashlib
import os
import uuid

import pytest

from app import music_genres as genres_mod
from app import music_jobs as jobs_mod
from app.music_renderer import render_synth
from app.music_renderer.verify_music import verify_mp3, verify_wav


@pytest.fixture(autouse=True)
def _jobs_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("MUSIC_JOBS_DIR", str(tmp_path / "jobs"))
    monkeypatch.setenv("MUSIC_WORKER_ENABLED", "0")
    yield


def _render(genre, duration_s=30, seed=7):
    job = jobs_mod.create_job("anon-" + str(uuid.uuid4()), "p",
                              genre, "prompt", "ur", duration_s, None,
                              seed)
    out = jobs_mod.render_job(job["job_id"])
    return out


def test_genre_tables_agree():
    """The route's table and the renderer's table must be the same
    table — a genre live in one and missing in the other would
    500 at render time."""
    for gid, spec in genres_mod.GENRES.items():
        rs = render_synth.GENRES[gid]
        assert rs["bpm"] == spec["bpm"], gid
        assert rs["root"] == spec["root"], gid
        assert rs["scale"] == spec["scale"], gid
        assert rs["chords"] == spec["chords"], gid
        assert rs["lead"] == spec["lead"], gid
        assert rs["perc"] == spec["perc"], gid
        assert rs["swing"] == spec["swing"], gid
    assert set(render_synth.GENRES) == set(genres_mod.GENRES)


@pytest.mark.parametrize("genre", ["ghazal", "pop", "folk", "lofi",
                                   "cinematic"])
def test_render_job_ready_all_genres(genre):
    out = _render(genre, duration_s=30, seed=7)
    assert out["status"] == "ready", out.get("error")
    res = out["result"]
    assert res["duration_s"] == 30, res
    assert res["sample_rate"] == 44100, res
    assert res["channels"] == 1, res
    assert res["codec"] == "mp3", res
    assert res["format"] == "mp3", res
    assert res["file_size_bytes"] > 100_000, res
    assert res["vocal"] is False, res
    assert res["lyrics_used"] is False, res
    assert res["checks"]["verdict"] == "pass", res
    assert res["checks"]["peak_dbfs"] <= -1.0, res
    assert -30 <= res["checks"]["rms_dbfs"] <= -8, res
    assert res["checks"]["clipped_samples"] == 0, res
    assert res["checks"]["silent_pct"] < 10.0, res
    # The delivered MP3 exists on disk and passes its own check.
    path = os.path.join(jobs_mod.files_dir(out["job_id"]), "music.mp3")
    assert os.path.exists(path), path
    mp3 = verify_mp3(path, 30)
    assert mp3["verdict"] == "pass", mp3
    assert abs(mp3["duration_s"] - 30) < 0.1, mp3


def test_render_60s_ghazal():
    # The owner's first track: 30 s + 1-min same track.
    out = _render("ghazal", duration_s=60, seed=7)
    assert out["status"] == "ready", out.get("error")
    assert out["result"]["duration_s"] == 60, out["result"]
    path = os.path.join(jobs_mod.files_dir(out["job_id"]), "music.mp3")
    mp3 = verify_mp3(path, 60)
    assert mp3["verdict"] == "pass", mp3


def test_render_with_lyrics_stays_instrumental():
    job = jobs_mod.create_job("anon-" + str(uuid.uuid4()), "p",
                              "ghazal", "prompt", "ur", 30,
                              "[Verse]\nQamar ki roshni", 7)
    out = jobs_mod.render_job(job["job_id"])
    assert out["status"] == "ready", out.get("error")
    assert out["result"]["vocal"] is False, out["result"]
    assert out["result"]["lyrics_used"] is False, out["result"]


def test_determinism_same_prompt_seed_same_wav():
    # Gate G8: same genre + seed renders byte-identical WAV.
    plan = render_synth.compose_plan("ghazal", 60, 30, 7)
    a1 = render_synth.render(plan, 30)
    a2 = render_synth.render(plan, 30)
    render_synth.write_wav("/tmp/mus-det-a.wav", a1)
    render_synth.write_wav("/tmp/mus-det-b.wav", a2)
    h1 = hashlib.md5(open("/tmp/mus-det-a.wav", "rb").read()).hexdigest()
    h2 = hashlib.md5(open("/tmp/mus-det-b.wav", "rb").read()).hexdigest()
    assert h1 == h2, (h1, h2)


def test_verify_wav_gates_reject_silence():
    # The gates must actually fail on a bad file, not pass anything.
    import numpy as np
    import wave
    path = "/tmp/mus-silent.wav"
    with wave.open(path, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(44100)
        wf.writeframes((np.zeros(44100 * 5, dtype=np.int16)).tobytes())
    checks = verify_wav(path, 5)
    assert checks["verdict"] == "fail", checks
    assert any("silence" in f for f in checks["failed"]), checks
