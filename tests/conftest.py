"""Test-session fixtures for the PakGPT server suite.

The /v1/answer rate limiter is per-install-token (60/hour) AND per-IP
(120/hour). The whole suite runs from one TestClient IP, so the IP
limit trips mid-suite even though no single test abuses the API. The
per-token limit stays at 60 (test_rate_limit_endpoint_429 depends on
it); only the shared IP budget is raised for the test session.

Live research is OFF for the test session (RESEARCH_ENABLED=0):
the production default is ON (owner order 2026-12-16 ~08:14), but
the suite must stay deterministic and offline — no test may depend
on live web results or on the fallback shape changing. Tests for
the live-research path opt in explicitly (monkeypatch
config.RESEARCH_ENABLED=True + a mocked research engine).
"""
import os

os.environ.setdefault("RESEARCH_ENABLED", "0")
# The production default is ON; the suite must force it OFF even
# when the shell already exports RESEARCH_ENABLED=1.
os.environ["RESEARCH_ENABLED"] = "0"

import pytest

from app.main import _limiter


@pytest.fixture(scope="session", autouse=True)
def _raise_ip_rate_limit():
    _limiter.limit_per_ip = 100000
    yield
    _limiter.limit_per_ip = 120


@pytest.fixture(autouse=True)
def _reset_rate_limiter():
    """Clear the limiter's recorded hits between tests: the suite
    shares a few install tokens (e.g. test_accounts INSTALL_A is
    the same token test_rename uses) across hundreds of HTTP calls,
    so the per-token budget (60/hour) trips mid-suite even though
    no single test abuses the API. The rate-limit test makes all
    61 calls inside ONE test, so it still trips as designed."""
    yield
    _limiter.reset()


@pytest.fixture(autouse=True)
def _reset_learn_caches():
    """Fresh-process semantics for the learn caches: the learn-queue
    cache (app/learn.py) and the self-learn topic/stats caches
    (app/self_learn.py) are in-process write-through caches, so a
    test must never see another test's cached records. Reset before
    and after each test."""
    from app import learn as _learn_mod
    from app import self_learn as _self_mod
    _learn_mod.reset_queue_cache()
    _self_mod.reset_state()
    yield
    _learn_mod.reset_queue_cache()
    _self_mod.reset_state()
