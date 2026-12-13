"""Test-session fixtures for the PakGPT server suite.

The /v1/answer rate limiter is per-install-token (60/hour) AND per-IP
(120/hour). The whole suite runs from one TestClient IP, so the IP
limit trips mid-suite even though no single test abuses the API. The
per-token limit stays at 60 (test_rate_limit_endpoint_429 depends on
it); only the shared IP budget is raised for the test session.
"""
import pytest

from app.main import _limiter


@pytest.fixture(scope="session", autouse=True)
def _raise_ip_rate_limit():
    _limiter.limit_per_ip = 100000
    yield
    _limiter.limit_per_ip = 120
