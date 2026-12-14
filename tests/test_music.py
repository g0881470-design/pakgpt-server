"""POST /v1/music + status + download — route tests (no real render).

Stage 1 (synth-v1, instrumental only): five genres live
(ghazal / pop / folk / lofi / cinematic), no voices yet. The
worker never runs in these tests (TestClient without `with`
never enters the lifespan), so jobs stay queued unless a test
drives render_job directly (see test_music_render.py).
"""
import uuid

import pytest
from fastapi.testclient import TestClient

from app import music_api as api_mod
from app import music_jobs as jobs_mod
from app.main import app

CLIENT = TestClient(app)


@pytest.fixture(autouse=True)
def _jobs_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("MUSIC_JOBS_DIR", str(tmp_path / "jobs"))
    monkeypatch.setenv("MUSIC_WORKER_ENABLED", "0")
    # The submit limiter is process-global (5/hour per token);
    # reset it per test so music tests stay independent in one run.
    api_mod._submit_limiter._token_hits.clear()
    api_mod._submit_limiter._ip_hits.clear()
    yield


def _tok():
    return "anon-" + str(uuid.uuid4())


def _submit(body, token=None):
    tok = token or body.get("install_id", "")
    return CLIENT.post("/v1/music", json=body,
                       headers={"Authorization": "Bearer " + tok})


def _base_body(**kw):
    body = {"install_id": _tok(),
            "prompt": "Slow Urdu ghazal, soft tabla, 60 BPM"}
    body.update(kw)
    return body


def test_health_music_object():
    r = CLIENT.get("/v1/health")
    assert r.status_code == 200, r.text
    m = r.json()["music"]
    assert m["enabled"] is True, m
    assert m["engine"] == "synth-v1", m
    assert m["vocal"] is False, m
    assert m["genres_live"] == ["ghazal", "pop", "folk", "lofi",
                                "cinematic"], m
    assert m["voices_live"] == [], m
    assert m["queue_depth"] == 0, m
    # Never-show rule: no prompt, lyrics, job id, install id, URL or key.
    assert "prompt" not in m and "lyrics" not in m


def test_submit_unknown_genre_422():
    r = _submit(_base_body(genre="qawwali"))
    assert r.status_code == 422, r.text
    assert r.json()["detail"] == "genre_not_available", r.text


def test_submit_prompt_only_maps_to_genre_202():
    # Prompt-only submit maps to ghazal by keyword.
    r = _submit(_base_body())
    assert r.status_code == 202, r.text
    assert r.json()["genre"] == "ghazal", r.text
    assert r.json()["status"] == "queued", r.text


def test_submit_prompt_no_genre_defaults_to_ghazal():
    # No genre keyword anywhere in this prompt -> default ghazal.
    r = _submit(_base_body(prompt="Make me a soft song for the evening"))
    assert r.status_code == 202, r.text
    assert r.json()["genre"] == "ghazal", r.text


def test_submit_explicit_genre_wins():
    r = _submit(_base_body(prompt="Slow Urdu ghazal",
                           genre="lofi", duration_s=30))
    assert r.status_code == 202, r.text
    assert r.json()["genre"] == "lofi", r.text
    assert r.json()["duration_s"] == 30, r.text


def test_submit_bad_body_422():
    # Prompt too long.
    r = _submit(_base_body(prompt="x" * 501))
    assert r.status_code == 422, r.text
    # Duration outside 15-180.
    r = _submit(_base_body(duration_s=10))
    assert r.status_code == 422, r.text
    r = _submit(_base_body(duration_s=200))
    assert r.status_code == 422, r.text
    # Unknown language.
    r = _submit(_base_body(language="xx"))
    assert r.status_code == 422, r.text
    # Lyrics too long.
    r = _submit(_base_body(lyrics="x" * 2001))
    assert r.status_code == 422, r.text


def test_submit_bad_install_id_422_not_401():
    r = _submit(_base_body(install_id="not-a-uuid"))
    assert r.status_code == 422, r.text


def test_error_order_bad_body_plus_bad_token_is_422():
    # Body validation (422) runs BEFORE auth (401).
    # Unknown genre + missing Bearer token be 422, not 401.
    body = _base_body(genre="qawwali")
    r = CLIENT.post("/v1/music", json=body)
    assert r.status_code == 422, r.text
    assert r.json()["detail"] == "genre_not_available", r.text


def test_submit_missing_bearer_401():
    body = _base_body()
    r = CLIENT.post("/v1/music", json=body)
    assert r.status_code == 401, r.text
    assert r.json()["detail"] == "missing bearer token", r.text


def test_submit_token_mismatch_401():
    body = _base_body()
    r = CLIENT.post("/v1/music", json=body,
                    headers={"Authorization": "Bearer " + _tok()})
    assert r.status_code == 401, r.text
    assert r.json()["detail"] == "token does not match install_id", r.text


def test_submit_202_and_status_flow():
    body = _base_body(duration_s=30)
    r = _submit(body)
    assert r.status_code == 202, r.text
    d = r.json()
    assert d["status"] == "queued", d
    assert d["job_id"].startswith("mus_"), d
    assert d["genre"] == "ghazal", d
    assert d["duration_s"] == 30, d
    assert d["engine"] == "synth-v1", d
    assert d["vocal"] is False, d
    assert d["seed"] is not None, d
    assert d["estimated_wait_s"] is None, d  # no measured renders yet
    assert d["poll_after_s"] == 5, d
    assert d["status_url"] == "/v1/music/" + d["job_id"], d
    assert r.headers.get("X-RateLimit-Limit") == "5", r.headers
    assert r.headers.get("X-RateLimit-Remaining") is not None, r.headers
    # Status: queued, visible to its own install only.
    tok = body["install_id"]
    r = CLIENT.get("/v1/music/" + d["job_id"],
                   headers={"Authorization": "Bearer " + tok})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "queued", r.text
    assert r.json()["genre"] == "ghazal", r.text
    assert r.json()["vocal"] is False, r.text
    # Another install gets 404, not 403.
    r = CLIENT.get("/v1/music/" + d["job_id"],
                   headers={"Authorization": "Bearer " + _tok()})
    assert r.status_code == 404, r.text
    # Unknown job is 404.
    r = CLIENT.get("/v1/music/mus_" + "0" * 16,
                   headers={"Authorization": "Bearer " + tok})
    assert r.status_code == 404, r.text
    # Download before ready is 409.
    r = CLIENT.get("/v1/music/" + d["job_id"] + "/download",
                   headers={"Authorization": "Bearer " + tok})
    assert r.status_code == 409, r.text
    assert r.json()["detail"] == "music_not_ready", r.text
    # Second submit from the same install: one active job -> 429.
    r = _submit(_base_body(install_id=tok))
    assert r.status_code == 429, r.text


def test_voice_id_always_422_no_registry():
    # No voice registry exists yet (Stage 2): any voice_id is
    # rejected, never substituted.
    r = _submit(_base_body(voice_id="sahir-v1"))
    assert r.status_code == 422, r.text
    assert r.json()["detail"] == "voice_not_available", r.text


def test_prompt_naming_real_singer_422():
    r = _submit(_base_body(prompt="Make a song like Atif Aslam sings"))
    assert r.status_code == 422, r.text
    assert r.json()["detail"] == "prompt_not_allowed", r.text
    r = _submit(_base_body(prompt="Tum Hi Ho jaisa gaana banao"))
    assert r.status_code == 422, r.text
    assert r.json()["detail"] == "prompt_not_allowed", r.text


def test_prompt_ordinary_words_not_blocked():
    # "mohabbat" / "tere bin" are ordinary words, not blocked.
    r = _submit(_base_body(prompt="Mohabbat bhari ghazal banao"))
    assert r.status_code == 202, r.text
    r = _submit(_base_body(prompt="Tere bin jeena mushkil hai, slow song"))
    assert r.status_code == 202, r.text


def test_queue_full_503():
    for _ in range(jobs_mod.QUEUE_CAP):
        r = _submit(_base_body())
        assert r.status_code == 202, r.text
    r = _submit(_base_body())
    assert r.status_code == 503, r.text
    assert r.json()["detail"] == "music_queue_full", r.text


def test_recover_stuck_jobs():
    job = jobs_mod.create_job("anon-" + str(uuid.uuid4()), "p",
                              "ghazal", "prompt", "ur", 30, None, 7)
    assert job["status"] == "queued"
    job["status"] = "rendering"
    jobs_mod.save_job(job)
    assert jobs_mod.recover_stuck_jobs() == 1
    assert jobs_mod.load_job(job["job_id"])["status"] == "failed"
    # Queued jobs are NOT touched by recovery.
    job2 = jobs_mod.create_job("anon-" + str(uuid.uuid4()), "p",
                               "ghazal", "prompt", "ur", 30, None, 7)
    assert jobs_mod.recover_stuck_jobs() == 0
    assert jobs_mod.load_job(job2["job_id"])["status"] == "queued"
