"""Tests for the security guard v1 (owner order 2026-12-22).

Runs against the guard module only + a stub FastAPI app carrying the
same middleware — the real PakGPT app is NOT imported here (it needs
the full live tree + Firestore env). A static check at the end proves
the patched live main.py carries every wiring anchor.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.guard import (  # noqa: E402
    GUARD,
    Guard,
    guard_middleware,
    hash_key,
)

PATCHED_MAIN = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "app", "main.py")

IP = "203.0.113.7"          # TEST-NET-3, never a real user
IP2 = "198.51.100.23"       # TEST-NET-2, never a real user
GMAIL = "attacker@gmail.com"


def setup_function():
    GUARD.reset()


# ---------------------------------------------------------------------------
# 1. Signatures: attacks match, normal PakGPT URLs never match.
# ---------------------------------------------------------------------------
def test_attack_signatures_match():
    assert GUARD.check_request("/v1/answer", "q=' OR '1'='1")[0] == "attack"
    assert GUARD.check_request("/x", "id=1%20UNION%20SELECT%20password")[0] == "attack"
    assert GUARD.check_request("/x", "a=1;--")[0] == "attack"
    assert GUARD.check_request("/x", "u=<script>alert(1)</script>")[0] == "attack"
    assert GUARD.check_request("/x", "u=javascript:alert(1)")[0] == "attack"
    assert GUARD.check_request("/x", "u=<img src=x onerror=alert(1)>")[0] == "attack"
    assert GUARD.check_request("/../../etc/passwd")[0] == "attack"
    assert GUARD.check_request("/x", "f=..%2f..%2fetc%2fpasswd")[0] == "attack"
    assert GUARD.check_request("/x", "q=1 SLEEP(10)")[0] == "attack"


def test_normal_urls_never_match():
    for path, query in [
        ("/v1/health", ""),
        ("/v1/answer", ""),
        ("/v1/learn", ""),
        ("/v1/news", "topic=Pakistan&lang=en"),
        ("/v1/news", "topic=SQL kya hai"),
        ("/v1/tts/voices", ""),
        ("/v1/auth/otp/send", ""),
        ("/docs", ""),
        ("/openapi.json", ""),
        ("/v1/dict", "word=union"),
        ("/v1/music", ""),
    ]:
        verdict, _ = GUARD.check_request(path, query)
        assert verdict == "ok", (path, query, verdict)


def test_scanner_probes_match():
    for path in ["/.env", "/.git/config", "/wp-admin/", "/wp-login.php",
                 "/phpmyadmin/", "/.aws/credentials", "/.svn/entries",
                 "/config.php", "/admin.php"]:
        verdict, name = GUARD.check_request(path)
        assert verdict == "probe", (path, verdict)
        assert name.startswith("probe")


# ---------------------------------------------------------------------------
# 2. Auth-fail blocking: 5 fails -> blocked; success clears; expiry.
# ---------------------------------------------------------------------------
def test_five_auth_fails_block_ip():
    g = Guard(auth_fails_to_block=5, auth_window_s=600, block_s=1800)
    for _ in range(4):
        assert g.record_auth_fail(IP, "otp", hash_key(GMAIL)) is False
        assert g.is_blocked(IP) is False
    assert g.record_auth_fail(IP, "otp", hash_key(GMAIL)) is True
    assert g.is_blocked(IP) is True
    assert g.is_blocked(IP2) is False


def test_auth_success_clears_streak():
    g = Guard(auth_fails_to_block=5, auth_window_s=600, block_s=1800)
    for _ in range(4):
        g.record_auth_fail(IP, "password", hash_key(GMAIL))
    g.record_auth_success(IP)
    for _ in range(4):
        assert g.record_auth_fail(IP, "password", hash_key(GMAIL)) is False
    assert g.is_blocked(IP) is False


def test_block_expires():
    g = Guard(auth_fails_to_block=2, auth_window_s=600, block_s=1)
    g.record_auth_fail(IP, "otp")
    g.record_auth_fail(IP, "otp")
    assert g.is_blocked(IP) is True
    import time
    time.sleep(1.2)
    assert g.is_blocked(IP) is False


# ---------------------------------------------------------------------------
# 3. Attacks + probes block after their thresholds.
# ---------------------------------------------------------------------------
def test_two_attacks_block_ip():
    g = Guard(attack_hits_to_block=2, attack_window_s=600, block_s=1800)
    assert g.record_attack(IP, "sqli-or") is False
    assert g.record_attack(IP, "xss-script") is True
    assert g.is_blocked(IP) is True


def test_three_probes_block_ip():
    g = Guard(probes_to_block=3, probe_window_s=600, block_s=1800)
    assert g.record_probe(IP, "probe-env") is False
    assert g.record_probe(IP, "probe-git") is False
    assert g.record_probe(IP, "probe-wp") is True
    assert g.is_blocked(IP) is True


# ---------------------------------------------------------------------------
# 4. Events carry hashes only — never a raw IP or Gmail.
# ---------------------------------------------------------------------------
def test_events_never_carry_raw_values():
    GUARD.record_auth_fail(IP, "otp", hash_key(GMAIL))
    GUARD.record_attack(IP2, "sqli-or")
    for event in GUARD.events():
        assert IP not in str(event), event
        assert IP2 not in str(event), event
        assert GMAIL not in str(event), event
        assert event["ip"] == hash_key(IP) or event["ip"] == hash_key(IP2)
    stats = GUARD.stats()
    assert stats["guard"] == "v1"
    assert stats["otp_fails_24h"] == 1
    assert stats["attacks_blocked_24h"] == 1
    assert stats["blocked_ips"] == 0
    assert stats["last_event"] is not None


def test_blocked_hit_event_throttled():
    g = Guard(auth_fails_to_block=1, auth_window_s=600, block_s=1800)
    g.record_auth_fail(IP, "otp")
    assert g.is_blocked(IP) is True
    g.blocked_hit(IP)
    g.blocked_hit(IP)
    g.blocked_hit(IP)
    hits = [e for e in g.events() if e["type"] == "blocked_hit"]
    assert len(hits) == 1


# ---------------------------------------------------------------------------
# 5. Middleware on a stub app: attack -> 403, blocked IP -> 429,
#    SQL text in a POST body passes (bodies are never scanned).
# ---------------------------------------------------------------------------
def test_middleware_stub_app():
    from fastapi import FastAPI, Request
    from fastapi.responses import JSONResponse
    from fastapi.testclient import TestClient

    GUARD.reset()
    app = FastAPI()

    @app.middleware("http")
    async def _mw(request: Request, call_next):
        return await guard_middleware(request, call_next)

    @app.get("/v1/health")
    def _health():
        return {"status": "ok"}

    @app.post("/v1/answer")
    async def _answer(request: Request):
        body = await request.json()
        return {"echo": body.get("q", "")}

    client = TestClient(app, raise_server_exceptions=False)

    assert client.get("/v1/health").status_code == 200
    # Attack in the URL -> 403, and the IP is NOT blocked yet (needs 2).
    r = client.get("/v1/answer", params={"q": "' OR '1'='1"})
    assert r.status_code == 403
    assert client.get("/v1/health").status_code == 200
    # Second attack from the same (test) IP -> blocked -> 429 everywhere.
    r = client.get("/x", params={"u": "<script>alert(1)</script>"})
    assert r.status_code == 403
    assert client.get("/v1/health").status_code == 429
    # Bodies are never scanned: SQL text inside a POST body passes.
    GUARD.reset()
    r = client.post("/v1/answer", json={"q": "SQL mein ' OR 1=1 kya hai?"})
    assert r.status_code == 200
    assert "OR 1=1" in r.json()["echo"]


# ---------------------------------------------------------------------------
# 6. Static check: the patched live main.py carries every anchor.
# ---------------------------------------------------------------------------
def test_patched_main_carries_guard_wiring():
    with open(PATCHED_MAIN, encoding="utf-8") as f:
        src = f.read()
    for anchor in [
        "from . import guard as guard_mod",
        "@app.middleware(\"http\")",
        "_security_guard_middleware",
        "_guard_auth(",
        '"security": (guard_mod.GUARD.stats()',
        '@app.get("/v1/security/events"',
        "record_auth_success",
        "record_auth_fail",
    ]:
        assert anchor in src, anchor
    # The OTP + password hooks both call the helper.
    assert src.count("_guard_auth(") >= 3  # def + otp hook + password hook
