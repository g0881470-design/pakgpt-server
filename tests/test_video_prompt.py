"""Stage 2 — prompt-driven video (owner order 2026-12-14 ~13:12 PKT).

Every prompt generates a NEW video. The registry is only a cache:
a prompt parsing to exactly U2 reuses it; any other prompt renders
a fresh dynamic scene (dyn_...) via render_prompt.py. A prompt
NEVER gets 422 scene_not_available and NEVER replays clip 1.
"""
import hashlib
import uuid

import pytest
from fastapi.testclient import TestClient

from app import video_api as api_mod
from app import video_prompt as vprompt
from app.main import app

CLIENT = TestClient(app)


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
            "prompt": "Ayaan walks in the village at night"}
    body.update(kw)
    return body


# --- prompt parsing -------------------------------------------------------

def test_parse_night_walk():
    p = vprompt.parse_prompt("Ayaan walks in the village at night")
    assert p["motion"] == "walk", p
    assert p["time"] == "night", p
    assert p["setting"] == "village", p
    assert p["duration_s"] == 6, p
    assert vprompt.dynamic_scene_id(p) == "dyn_walk_night_village_grey"


def test_parse_roman_urdu():
    p = vprompt.parse_prompt("Ayaan raat ko gaon mein chal raha hai")
    assert p["motion"] == "walk", p
    assert p["time"] == "night", p
    assert p["setting"] == "village", p


def test_parse_stand_day_field():
    p = vprompt.parse_prompt("Ayaan stands in the field in the day",
                             duration_s=8)
    assert p["motion"] == "stand", p
    assert p["time"] == "day", p
    assert p["setting"] == "field", p
    assert p["duration_s"] == 8, p


def test_parse_defaults_unknown_prompt():
    # Gibberish still parses — defaults, never an error.
    p = vprompt.parse_prompt("zxqv blorp")
    assert p["motion"] == "walk" and p["time"] == "sunrise", p
    assert p["setting"] == "village" and p["character"] == "ayaan", p


def test_parse_sit_falls_back_to_stand_with_note():
    p = vprompt.parse_prompt("Ayaan sits in the village at sunset")
    assert p["motion"] == "stand", p
    assert p["time"] == "sunset", p
    assert p["notes"], p


def test_parse_u2_exact_is_cache_hit():
    p = vprompt.parse_prompt(
        "Ayaan walks along a village path at sunrise")
    assert vprompt.is_u2(p) is True, p
    p2 = vprompt.parse_prompt("Ayaan walks in the village at night")
    assert vprompt.is_u2(p2) is False, p2


def test_parse_dialogue_extracted():
    p = vprompt.parse_prompt('Ayaan walks at night and says "salam bhai"')
    assert p["dialogue"] == "salam bhai", p


def test_scene_summary_is_factual():
    p = vprompt.parse_prompt("Ayaan stands in the field at night, "
                             "green cloak")
    s = vprompt.scene_summary(p)
    assert "standing" in s and "field" in s and "night" in s, s
    assert "green cloak" in s, s


# --- routes: prompt-only never 422s, never replays ------------------------

def test_prompt_only_night_walk_202_dynamic():
    r = _submit(_base_body())
    assert r.status_code == 202, r.text
    d = r.json()
    assert d["scene_id"] == "dyn_walk_night_village_grey", d
    assert d["status"] == "queued", d
    assert d["duration_s"] == 6, d
    assert "scene_summary" in d and "night" in d["scene_summary"], d


def test_prompt_only_gibberish_202_dynamic():
    r = _submit(_base_body(prompt="zxqv blorp"))
    assert r.status_code == 202, r.text
    assert r.json()["scene_id"] == "dyn_walk_sunrise_village_grey", r.text


def test_prompt_only_u2_exact_reuses_registered_scene():
    r = _submit(_base_body(
        prompt="Ayaan walks along a village path at sunrise"))
    assert r.status_code == 202, r.text
    assert r.json()["scene_id"] == "U2", r.text
    assert "scene_summary" not in r.json(), r.text


def test_prompt_only_stand_8s_dynamic():
    r = _submit(_base_body(
        prompt="Ayaan stands in the field in the day",
        duration_s=8))
    assert r.status_code == 202, r.text
    d = r.json()
    assert d["scene_id"] == "dyn_stand_day_field_grey", d
    assert d["duration_s"] == 8, d


def test_explicit_unknown_scene_still_422():
    r = _submit(_base_body(scene_id="U9"))
    assert r.status_code == 422, r.text
    assert r.json()["detail"] == "scene_not_available", r.text


def test_voice_on_dynamic_scene_422():
    r = _submit(_base_body(voice_id="ayaan-v1"))
    assert r.status_code == 422, r.text
    assert r.json()["detail"] == "voice_not_available", r.text


def test_registered_scene_ignores_requested_duration():
    # U2 is a fixed 6 s clip; a request for 8 s still renders 6 s.
    r = _submit(_base_body(
        prompt="Ayaan walks along a village path at sunrise",
        scene_id="U2", duration_s=8))
    assert r.status_code == 202, r.text
    assert r.json()["duration_s"] == 6, r.text


def test_two_different_prompts_get_different_scene_ids():
    r1 = _submit(_base_body(prompt="Ayaan walks at night"))
    r2 = _submit(_base_body(prompt="Ayaan stands in the field"))
    assert r1.status_code == 202 and r2.status_code == 202, (r1.text,
                                                              r2.text)
    assert r1.json()["scene_id"] != r2.json()["scene_id"], (
        r1.json(), r2.json())
