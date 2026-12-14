"""Public API skeleton tests (owner order 2026-12-14 ~08:32 PKT):
/api/v1/* with per-developer API keys, per-key rate limits and
X-RateLimit-* headers. Keys are stored as SHA-256 hashes only.
"""
import hashlib
import json

import pytest
from fastapi.testclient import TestClient

from app import public_api
from app.main import app
from app.security import RateLimiter

TEST_KEY = "pk_test_" + "a" * 32
UUID = "11111111-2222-3333-4444-555555555555"


@pytest.fixture()
def keyfile(tmp_path, monkeypatch):
    path = tmp_path / "api_keys.json"
    path.write_text(json.dumps({"keys": [{
        "hash": hashlib.sha256(TEST_KEY.encode()).hexdigest(),
        "name": "test key", "tier": "testing",
        "created": "2026-12-14", "last4": TEST_KEY[-4:],
        "disabled": False,
    }]}), encoding="utf-8")
    monkeypatch.setenv("API_KEYS_PATH", str(path))
    monkeypatch.setattr(public_api, "_KEYS_CACHE",
                        {"mtime": None, "keys": {}})
    return path


@pytest.fixture()
def client(keyfile):
    return TestClient(app)


def _answer_body(msg="Kia baat hy"):
    return {"install_id": UUID, "message": msg, "history": []}


def test_public_health_no_auth(client):
    r = client.get("/api/v1/health")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["api"] == "pakgpt-public"
    assert body["api_version"] == "1.0"
    assert "/api/v1/answer" in body["endpoints"]


def test_public_answer_missing_key(client):
    r = client.post("/api/v1/answer", json=_answer_body())
    assert r.status_code == 401, r.text
    assert r.json()["detail"] == "missing api key"


def test_public_answer_invalid_key(client):
    r = client.post("/api/v1/answer", json=_answer_body(),
                    headers={"Authorization": "Bearer pk_live_" + "z" * 32})
    assert r.status_code == 401, r.text
    assert r.json()["detail"] == "invalid api key"


def test_public_answer_valid_key_bearer(client):
    r = client.post("/api/v1/answer", json=_answer_body(),
                    headers={"Authorization": f"Bearer {TEST_KEY}"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["answer"], body
    assert body["category"] == "CASUAL_CONVERSATION", body
    assert r.headers["X-RateLimit-Limit"] == "60", r.headers
    assert "X-RateLimit-Remaining" in r.headers
    assert "X-RateLimit-Reset" in r.headers


def test_public_answer_valid_key_x_api_key_header(client):
    r = client.post("/api/v1/answer", json=_answer_body(),
                    headers={"X-API-Key": TEST_KEY})
    assert r.status_code == 200, r.text
    assert r.json()["answer"], r.text


def test_public_learn_with_key(client, monkeypatch):
    from app import learn as learn_mod

    monkeypatch.setattr(learn_mod, "queue_question",
                        lambda *a, **k: {"queued": True})
    r = client.post("/api/v1/learn",
                    json={"install_id": UUID, "question": "Test sawal?"},
                    headers={"Authorization": f"Bearer {TEST_KEY}"})
    assert r.status_code == 200, r.text
    assert r.json() == {"queued": True}


def test_public_news_with_key(client, monkeypatch):
    from app import news as news_mod

    monkeypatch.setattr(news_mod, "fetch_news",
                        lambda **k: ([{"title": "t"}], None))
    r = client.get("/api/v1/news",
                   headers={"Authorization": f"Bearer {TEST_KEY}"})
    assert r.status_code == 200, r.text
    assert r.json()["items"] == [{"title": "t"}]


def test_public_rate_limit_429(client, monkeypatch):
    monkeypatch.setattr(public_api, "_api_limiter", RateLimiter(2, 120))
    for _ in range(2):
        r = client.post("/api/v1/answer", json=_answer_body(),
                        headers={"Authorization": f"Bearer {TEST_KEY}"})
        assert r.status_code == 200, r.text
    r = client.post("/api/v1/answer", json=_answer_body(),
                    headers={"Authorization": f"Bearer {TEST_KEY}"})
    assert r.status_code == 429, r.text
    assert r.json()["detail"] == "rate limit exceeded"
    assert "Retry-After" in r.headers
    assert r.headers["X-RateLimit-Remaining"] == "0"


def test_public_vision_cap_hook(client, monkeypatch):
    # 1/hr vision cap: the 1st call reaches image validation (422 —
    # invalid image), the 2nd is stopped by the cap (429) BEFORE
    # validation. This proves the per-endpoint cap hook runs.
    monkeypatch.setattr(public_api, "_vision_limiter", RateLimiter(1, 120))
    body = {"install_id": UUID, "image_base64": "not-base64",
            "message": "Is tasveer mein kya hai?"}
    r = client.post("/api/v1/vision", json=body,
                    headers={"Authorization": f"Bearer {TEST_KEY}"})
    assert r.status_code == 422, r.text
    r = client.post("/api/v1/vision", json=body,
                    headers={"Authorization": f"Bearer {TEST_KEY}"})
    assert r.status_code == 429, r.text


def test_public_image_cap_hook(client, monkeypatch):
    monkeypatch.setattr(public_api, "_image_limiter", RateLimiter(1, 120))
    monkeypatch.setattr(public_api.imagegen, "generate",
                        lambda prompt, lang: {
                            "image_base64": "", "image_url": "https://x",
                            "prompt": prompt, "confidence": "verified",
                            "fresh_as_of": "2026-12-14T00:00:00Z",
                            "fallback": False, "message": ""})
    body = {"install_id": UUID, "prompt": "Aik pahar ka manzar"}
    r = client.post("/api/v1/image", json=body,
                    headers={"Authorization": f"Bearer {TEST_KEY}"})
    assert r.status_code == 200, r.text
    r = client.post("/api/v1/image", json=body,
                    headers={"Authorization": f"Bearer {TEST_KEY}"})
    assert r.status_code == 429, r.text


def test_public_endpoint_cap_defaults():
    # D1 in code: vision 30/hr, image 20/hr per key (staged contract
    # vision_image_contracts_v2.md §1.6, now live for /api/v1/*).
    assert public_api._vision_limiter.limit_per_token == 30
    assert public_api._image_limiter.limit_per_token == 20
    assert public_api._api_limiter.limit_per_token == 60
    assert public_api._api_limiter.limit_per_ip == 120


def test_rate_limiter_remaining():
    lim = RateLimiter(2, 120)
    left, reset = lim.remaining("k")
    assert left == 2 and reset == 3600
    lim.check("k", "1.2.3.4")
    left, reset = lim.remaining("k")
    assert left == 1 and 0 < reset <= 3600
    lim.check("k", "1.2.3.4")
    left, _reset = lim.remaining("k")
    assert left == 0
    allowed, _retry = lim.check("k", "1.2.3.4")
    assert allowed is False
