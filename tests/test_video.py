"""POST /v1/video + status + download — route tests (no real render).

Scene U2 (clip 1, Ayaan walk, 6 s) is APPROVED and LIVE since
2026-12-14 ~13:15 PKT under the owner's blanket approval order
("samjho de diya hai", 12:32 PKT). Unknown scenes still 422
scene_not_available. Tests that need a servable scene use the live
U2 record; monkeypatched overrides are kept only where a test
needs a different scene shape.

The worker never runs in these tests (TestClient without `with`
never enters the lifespan), so jobs stay queued unless a test
drives render_job directly (see test_video_render.py).
"""
import uuid

import pytest
from fastapi.testclient import TestClient

from app import video_api as api_mod
from app import video_jobs as jobs_mod
from app import video_scenes as scenes_mod
from app.main import app

CLIENT = TestClient(app)

U2 = {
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


@pytest.fixture(autouse=True)
def _jobs_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("VIDEO_JOBS_DIR", str(tmp_path / "jobs"))
    monkeypatch.setenv("VIDEO_WORKER_ENABLED", "0")
    # The submit limiter is process-global (10/hour per IP); reset it
    # per test so video tests stay independent in one pytest run.
    api_mod._submit_limiter._token_hits.clear()
    api_mod._submit_limiter._ip_hits.clear()
    yield


def _tok():
    return "anon-" + str(uuid.uuid4())


def _submit(body, token=None):
    tok = token or body.get("install_id", "")
    return CLIENT.post("/v1/video", json=body,
                       headers={"Authorization": "Bearer " + tok})


def _base_body(**kw):
    body = {"install_id": _tok(),
            "prompt": "Ayaan walks along a village path at sunrise"}
    body.update(kw)
    return body


def test_health_video_object():
    r = CLIENT.get("/v1/health")
    assert r.status_code == 200, r.text
    v = r.json()["video"]
    assert v["enabled"] is True, v
    assert v["renderer"] == "code-rendered", v
    assert v["scenes_live"] == 1, v
    assert v["scenes_live_ids"] == ["U2"], v
    assert v["queue_depth"] == 0, v
    # Never-show rule: no prompt, job id, install id, URL or key.
    assert "prompt" not in v and "job" not in str(v).lower().replace(
        "queue_depth", "")


def test_submit_unknown_scene_422():
    # Unknown scene (never built) is still 422 scene_not_available.
    body = _base_body(scene_id="U9")
    r = _submit(body)
    assert r.status_code == 422, r.text
    assert r.json()["detail"] == "scene_not_available", r.text


def test_submit_prompt_only_maps_to_approved_scene_202():
    # Prompt-only submit maps to the approved U2 scene by keyword.
    r = _submit(_base_body())
    assert r.status_code == 202, r.text
    assert r.json()["scene_id"] == "U2", r.text
    assert r.json()["status"] == "queued", r.text


def test_submit_bad_body_422():
    # Prompt too long.
    r = _submit(_base_body(prompt="x" * 501, scene_id="U2"))
    assert r.status_code == 422, r.text
    # Duration outside 5–10.
    r = _submit(_base_body(scene_id="U2", duration_s=3))
    assert r.status_code == 422, r.text
    # Unknown language.
    r = _submit(_base_body(scene_id="U2", language="xx"))
    assert r.status_code == 422, r.text
    # Unknown music value.
    r = _submit(_base_body(scene_id="U2", music="loud"))
    assert r.status_code == 422, r.text


def test_submit_bad_install_id_422_not_401():
    r = _submit(_base_body(install_id="not-a-uuid", scene_id="U2"))
    assert r.status_code == 422, r.text


def test_error_order_bad_body_plus_bad_token_is_422(monkeypatch):
    # Catalog §1.2: body validation (422) runs BEFORE auth (401).
    # Unknown scene + missing Bearer must be 422, not 401.
    body = _base_body(scene_id="U9")
    r = CLIENT.post("/v1/video", json=body)
    assert r.status_code == 422, r.text
    assert r.json()["detail"] == "scene_not_available", r.text


def test_submit_missing_bearer_401(monkeypatch):
    # With a servable scene, a missing Bearer must be 401.
    monkeypatch.setitem(scenes_mod.APPROVED, "U2", U2)
    body = _base_body(scene_id="U2")
    r = CLIENT.post("/v1/video", json=body)
    assert r.status_code == 401, r.text
    assert r.json()["detail"] == "missing bearer token", r.text


def test_submit_token_mismatch_401(monkeypatch):
    monkeypatch.setitem(scenes_mod.APPROVED, "U2", U2)
    body = _base_body(scene_id="U2")
    r = CLIENT.post("/v1/video", json=body,
                    headers={"Authorization": "Bearer " + _tok()})
    assert r.status_code == 401, r.text
    assert r.json()["detail"] == "token does not match install_id", r.text


def test_submit_202_and_status_flow(monkeypatch):
    monkeypatch.setitem(scenes_mod.APPROVED, "U2", U2)
    body = _base_body(scene_id="U2")
    r = _submit(body)
    assert r.status_code == 202, r.text
    d = r.json()
    assert d["status"] == "queued", d
    assert d["job_id"].startswith("vid_"), d
    assert d["scene_id"] == "U2", d
    assert d["duration_s"] == 6, d  # scene default
    assert d["estimated_wait_s"] is None, d  # no measured renders yet
    assert d["poll_after_s"] == 10, d
    assert d["status_url"] == "/v1/video/" + d["job_id"], d
    assert r.headers.get("X-RateLimit-Limit") == "5", r.headers
    assert r.headers.get("X-RateLimit-Remaining") is not None, r.headers
    # Status: queued, visible to its own install only.
    tok = body["install_id"]
    r = CLIENT.get("/v1/video/" + d["job_id"],
                   headers={"Authorization": "Bearer " + tok})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "queued", r.text
    # Another install gets 404, not 403.
    r = CLIENT.get("/v1/video/" + d["job_id"],
                   headers={"Authorization": "Bearer " + _tok()})
    assert r.status_code == 404, r.text
    # Unknown job is 404.
    r = CLIENT.get("/v1/video/vid_" + "0" * 16,
                   headers={"Authorization": "Bearer " + tok})
    assert r.status_code == 404, r.text
    # Download before ready is 409.
    r = CLIENT.get("/v1/video/" + d["job_id"] + "/download",
                   headers={"Authorization": "Bearer " + tok})
    assert r.status_code == 409, r.text
    assert r.json()["detail"] == "video_not_ready", r.text
    # Second submit from the same install: one active job -> 429.
    r = _submit(_base_body(install_id=tok, scene_id="U2"))
    assert r.status_code == 429, r.text


def test_voice_on_non_speaking_scene_422(monkeypatch):
    monkeypatch.setitem(scenes_mod.APPROVED, "U2", U2)
    body = _base_body(scene_id="U2", voice_id="ayaan-v1")
    r = _submit(body)
    assert r.status_code == 422, r.text
    assert r.json()["detail"] == "voice_not_available", r.text


def test_queue_full_503(monkeypatch):
    monkeypatch.setitem(scenes_mod.APPROVED, "U2", U2)
    for _ in range(jobs_mod.QUEUE_CAP):
        r = _submit(_base_body(scene_id="U2"))
        assert r.status_code == 202, r.text
    r = _submit(_base_body(scene_id="U2"))
    assert r.status_code == 503, r.text
    assert r.json()["detail"] == "video_queue_full", r.text


def test_recover_stuck_jobs():
    job = jobs_mod.create_job("anon-" + str(uuid.uuid4()), "U2", "p",
                              "ur", 6, None, "off")
    assert job["status"] == "queued"
    job["status"] = "rendering"
    jobs_mod.save_job(job)
    assert jobs_mod.recover_stuck_jobs() == 1
    assert jobs_mod.load_job(job["job_id"])["status"] == "failed"
    # Queued jobs are NOT touched by recovery.
    job2 = jobs_mod.create_job("anon-" + str(uuid.uuid4()), "U2", "p",
                               "ur", 6, None, "off")
    assert jobs_mod.recover_stuck_jobs() == 0
    assert jobs_mod.load_job(job2["job_id"])["status"] == "queued"
