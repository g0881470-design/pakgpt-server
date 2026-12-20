"""Selflearn6 (owner order 2026-12-20 ~18:33 PKT): the 10-second
auto-learn loop + social media as a research source + our own
/v1/research API.

- Social posts (Mastodon hashtag timelines — the only
  unauthenticated social search that works from a server; verified
  live 2026-12-20) are a supplementary source. They NEVER verify
  a fact: the engine excludes origin "social" from the agreement
  count, and the learner's 2-domain gate counts non-social
  domains only.
- A "what are people saying" question may learn from >= 2
  DISTINCT social posts — attributed only, never as a fact.
- The fast lane budget is a hard 10s end to end (config).
- POST /v1/research is our own research API (same auth + rate
  limit as /v1/answer, respects RESEARCH_ENABLED).

Run: .venv/bin/python -m pytest tests/test_selflearn6.py -q
"""
import os
import sys
import time

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import cache as cache_mod  # noqa: E402
from app import config as config_mod  # noqa: E402
from app import learn as learn_mod  # noqa: E402
from app import main as main_mod  # noqa: E402
from app import research_engine as engine_mod  # noqa: E402
from app import search as search_mod  # noqa: E402
from app import social_research as social_mod  # noqa: E402

INSTALL = "11111111-2222-3333-4444-555555555555"


# ------------------------------------------------------------------
# Fake HTTP client for the Mastodon tag timeline
# ------------------------------------------------------------------
class _FakeResp:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self._payload = payload

    def json(self):
        return self._payload


class _FakeHttp:
    def __init__(self, posts_by_tag=None, status=200, boom=False):
        self.posts_by_tag = posts_by_tag or {}
        self.status = status
        self.boom = boom
        self.calls = []

    def get(self, url, headers=None):
        self.calls.append(url)
        if self.boom:
            raise ConnectionError("network down")
        tag = url.split("/tag/")[-1].split("?")[0]
        return _FakeResp(self.status, self.posts_by_tag.get(tag, []))


def _mastodon_posts():
    return [
        {"id": "1", "created_at": "2026-12-20T10:00:00.000Z",
         "url": "https://mastodon.social/@cricketfan/1",
         "account": {"acct": "cricketfan"},
         "content": "<p>Pakistan cricket fans are excited about the "
                    "match today, the team looks strong.</p>"},
        {"id": "2", "created_at": "2026-12-20T11:00:00.000Z",
         "url": "https://mastodon.social/@sportslens/2",
         "account": {"acct": "sportslens"},
         "content": "<p>Pakistan cricket is on fire, fans say the "
                    "team will win the series.</p>"},
    ]


def _social_hit(subject="Pakistan cricket"):
    ev = ("Pakistan cricket fans are excited about the match today, "
          "the team looks strong. | Pakistan cricket is on fire, "
          "fans say the team will win the series.")
    return {"origin": "social", "answer": ev[:400], "results": [],
            "sources": [
                {"title": "@cricketfan: Pakistan cricket fans are "
                          "excited about the match today, the team "
                          "looks strong.",
                 "url": "https://mastodon.social/@cricketfan/1",
                 "published": "20 Dec 2026", "publisher": "Mastodon"},
                {"title": "@sportslens: Pakistan cricket is on fire, "
                          "fans say the team will win the series.",
                 "url": "https://mastodon.social/@sportslens/2",
                 "published": "20 Dec 2026", "publisher": "Mastodon"}],
            "evidence": ev, "title": subject, "medicine_class": None}


def _wiki_hit(evidence, claim="Pakistan cricket"):
    return {"origin": "wikipedia", "answer": evidence, "results": [],
            "sources": [{"url": "https://en.wikipedia.org/wiki/"
                                "Pakistan_cricket",
                         "title": "Pakistan cricket",
                         "published": "15 Dec 2026",
                         "publisher": "Wikipedia"}],
            "evidence": evidence, "title": "Pakistan cricket",
            "medicine_class": None}


def _ddg_hit(evidence):
    return {"origin": "ddg", "answer": evidence, "results": [],
            "sources": [{"url": "https://duckduckgo.com/?q=cricket",
                         "title": "Pakistan cricket",
                         "published": "15 Dec 2026",
                         "publisher": "DuckDuckGo"}],
            "evidence": evidence, "title": "Pakistan cricket",
            "medicine_class": None}


WIKI_EV = ("Pakistan cricket is the national sport of Pakistan. "
           "The Pakistan national cricket team has won the Cricket "
           "World Cup in 1992 and the T20 World Cup in 2009.")


# ------------------------------------------------------------------
# A. social_research module
# ------------------------------------------------------------------
def test_social_search_parses_mastodon_posts():
    http = _FakeHttp({"pakistancricket": _mastodon_posts()})
    hit = social_mod.social_search("Pakistan cricket", client=http)
    assert hit is not None
    assert hit["origin"] == "social"
    assert len(hit["sources"]) == 2
    assert all(s["publisher"] == "Mastodon" for s in hit["sources"])
    assert "Pakistan cricket" in hit["evidence"]
    assert "mastodon.social" in http.calls[0]


def test_social_search_no_match_returns_none():
    http = _FakeHttp({"pakistancricket": [
        {"id": "9", "created_at": "2026-12-20T10:00:00.000Z",
         "url": "https://mastodon.social/@cook/9",
         "account": {"acct": "cook"},
         "content": "<p>I baked a lovely chocolate cake today.</p>"}]})
    assert social_mod.social_search("Pakistan cricket",
                                    client=http) is None


def test_social_search_http_error_returns_none():
    http = _FakeHttp(status=403)
    assert social_mod.social_search("Pakistan cricket",
                                    client=http) is None


def test_social_search_network_error_never_raises():
    http = _FakeHttp(boom=True)
    assert social_mod.social_search("Pakistan cricket",
                                    client=http) is None


def test_social_search_past_deadline_returns_none():
    http = _FakeHttp({"pakistancricket": _mastodon_posts()})
    assert social_mod.social_search(
        "Pakistan cricket", client=http,
        deadline=time.monotonic() - 1) is None
    assert http.calls == []


def test_social_hashtag_candidates():
    cands = social_mod._hashtag_candidates("Pakistan cricket team")
    assert cands[0] == "pakistancricketteam"
    assert "pakistancricket" in cands


def test_social_hashtag_candidates_roman_urdu():
    """A Roman Urdu social question yields the TOPIC tag, never a
    garbage join or the generic 'social' tag (live failure
    2026-12-20: tag 'social'/'pakistan' returned junk posts)."""
    cands = social_mod._hashtag_candidates(
        "social media par log Pakistan cricket ke baare mein kya "
        "keh rahe hain")
    assert "pakistancricket" in cands
    assert not any("social" in c or "log" in c for c in cands)
    assert not any(len(c) > 20 for c in cands)


# ------------------------------------------------------------------
# B. engine: social never verifies a fact
# ------------------------------------------------------------------
@pytest.fixture(autouse=True)
def _clear_research_cache():
    cache_mod.RESEARCH_CACHE.clear()
    yield
    cache_mod.RESEARCH_CACHE.clear()


def test_engine_social_excluded_from_agreement(monkeypatch):
    """Wikipedia + social carrying the same claim is still
    'single' — a social post never counts as a verifying origin."""
    def _collect(subject, client=None, deadline=None, free_only=False):
        return [(3, "wikipedia", _wiki_hit(WIKI_EV)),
                (5, "social", _social_hit())]
    monkeypatch.setattr(search_mod, "collect_sources", _collect)
    res = engine_mod.research_question("Pakistan cricket unique-a")
    assert res["status"] == "ok"
    assert res["agreement"] == "single"
    assert res["social"]["agrees"] is True
    assert len(res["social"]["sources"]) == 2


def test_engine_multi_agreement_needs_two_non_social(monkeypatch):
    def _collect(subject, client=None, deadline=None, free_only=False):
        return [(3, "wikipedia", _wiki_hit(WIKI_EV)),
                (2, "ddg", _ddg_hit(WIKI_EV)),
                (5, "social", _social_hit())]
    monkeypatch.setattr(search_mod, "collect_sources", _collect)
    res = engine_mod.research_question("Pakistan cricket unique-b")
    assert res["status"] == "ok"
    assert res["agreement"] == "multi"


def test_engine_social_agrees_needs_two_distinct_posts(monkeypatch):
    """One social post carrying the claim is not agreement."""
    hit = _social_hit()
    hit["evidence"] = ("Pakistan cricket fans are excited about the "
                       "match today. | I baked a lovely cake.")
    hit["sources"] = hit["sources"][:1]

    def _collect(subject, client=None, deadline=None, free_only=False):
        return [(3, "wikipedia", _wiki_hit(WIKI_EV)),
                (5, "social", hit)]
    monkeypatch.setattr(search_mod, "collect_sources", _collect)
    res = engine_mod.research_question("Pakistan cricket unique-c")
    assert res["social"]["agrees"] is False


# ------------------------------------------------------------------
# C. learner gates: social only learns attributed "people saying"
# ------------------------------------------------------------------
class _FakeEngine:
    def __init__(self, result):
        self.result = result

    def research_question(self, subject, *args, **kwargs):
        return dict(self.result)


def _social_only_result():
    ev = ("Pakistan cricket fans are excited about the match today, "
          "the team looks strong. Pakistan cricket is on fire, fans "
          "say the team will win the series.")
    return {"status": "ok", "reason": None, "claim": "Pakistan cricket",
            "agreement": "single",
            "sources": [
                {"url": "https://mastodon.social/@cricketfan/1",
                 "title": "@cricketfan", "published": "20 Dec 2026"},
                {"url": "https://mastodon.social/@sportslens/2",
                 "title": "@sportslens", "published": "20 Dec 2026"}],
            "evidence": ev,
            "hit": {"title": "Pakistan cricket", "evidence": ev,
                    "origin": "social",
                    "sources": []},
            "social": {"sources": [
                {"url": "https://mastodon.social/@cricketfan/1"},
                {"url": "https://mastodon.social/@sportslens/2"}],
                "agrees": True}}


def test_learner_social_only_fact_not_learned():
    """A factual question with ONLY social evidence is refused —
    the 2-domain gate counts non-social domains only."""
    eng = _FakeEngine(_social_only_result())
    rec = {"question": "When did Pakistan win the cricket world cup?",
           "language": "en", "install_id": "user-1"}
    out = learn_mod._research_and_compose(rec, eng)
    assert out["outcome"] == "agreement_single"


def test_learner_social_question_learns_attributed():
    eng = _FakeEngine(_social_only_result())
    rec = {"question": "social media par log Pakistan cricket ke "
                       "baare mein kya keh rahe hain",
           "language": "en", "install_id": "user-1"}
    out = learn_mod._research_and_compose(rec, eng)
    assert out["outcome"] == "ok"
    ans = out["composed"]["answer"]
    assert ans.startswith("People on social media are saying: ")
    assert "Pakistan cricket" in ans


def test_is_social_question_detector():
    assert learn_mod._is_social_question(
        "social media par log kya keh rahe hain")
    assert learn_mod._is_social_question("what are people saying")
    assert learn_mod._is_social_question("yeh trending kyun hai")
    assert not learn_mod._is_social_question(
        "When did Pakistan win the world cup?")
    assert not learn_mod._is_social_question("mother ka Urdu matlab")


def test_non_social_domain_gate():
    srcs = [{"url": "https://mastodon.social/@a/1"},
            {"url": "https://mastodon.social/@b/2"},
            {"url": "https://en.wikipedia.org/wiki/X"}]
    assert learn_mod._distinct_non_social_domains(srcs) == {
        "en.wikipedia.org"}
    assert len(learn_mod._distinct_domains(srcs)) == 2


# ------------------------------------------------------------------
# D. 10-second budget (config + fast_learn enforcement)
# ------------------------------------------------------------------
def test_fast_lane_total_budget_is_10_seconds():
    assert config_mod.FAST_LANE_TOTAL_S == 10


def test_fast_learn_respects_budget(monkeypatch):
    """A slow research phase returns None inside the budget —
    never a faked answer, never a hang past budget."""
    monkeypatch.setattr(config_mod, "RESEARCH_ENABLED", True)

    def _slow(rec, engine, free_only=None, deadline=None):
        time.sleep(2.0)
        return {"outcome": "ok", "result": {}, "composed": {}}

    monkeypatch.setattr(learn_mod, "_research_and_compose", _slow)
    rec = {"question": "Who painted the Mona Lisa?",
           "status": "pending_review", "install_id": "user-1"}
    t0 = time.monotonic()
    out = learn_mod.fast_learn(rec, budget_s=0.5)
    dt = time.monotonic() - t0
    assert out is None
    assert dt < 1.5


def test_fast_learn_social_question_not_assistant_chat(monkeypatch):
    """'log kya keh rahe hain' is about OTHER people — the
    assistant-chat guard ('kya keh' pattern) must not block a
    social question from the fast lane (live failure 2026-12-20:
    the lane never attempted it). The mock research refuses, so
    the lane still returns None — but it must REACH research."""
    monkeypatch.setattr(config_mod, "RESEARCH_ENABLED", True)
    called = {}

    def _refuse(rec, engine, free_only=None, deadline=None):
        called["yes"] = True
        return {"outcome": "research_unverifiable"}

    monkeypatch.setattr(learn_mod, "_research_and_compose", _refuse)
    rec = {"question": "social media par log Pakistan cricket ke "
                       "baare mein kya keh rahe hain",
           "status": "pending_review", "install_id": "user-1"}
    assert learn_mod.fast_learn(rec, budget_s=5.0) is None
    assert called.get("yes") is True


def test_fast_learn_genuine_assistant_chat_still_blocked(monkeypatch):
    """The exemption is narrow: genuine assistant chat ('kia bak
    rahe ho') still never reaches research."""
    monkeypatch.setattr(config_mod, "RESEARCH_ENABLED", True)
    called = {}

    def _refuse(rec, engine, free_only=None, deadline=None):
        called["yes"] = True
        return {"outcome": "research_unverifiable"}

    monkeypatch.setattr(learn_mod, "_research_and_compose", _refuse)
    rec = {"question": "kia bak rahe ho",
           "status": "pending_review", "install_id": "user-1"}
    assert learn_mod.fast_learn(rec, budget_s=5.0) is None
    assert "yes" not in called


# ------------------------------------------------------------------
# E. /v1/research — our own API
# ------------------------------------------------------------------
@pytest.fixture(scope="module")
def client():
    return TestClient(main_mod.app)


def _headers():
    return {"Authorization": "Bearer " + INSTALL}


def test_research_endpoint_bad_token_401(client):
    r = client.post("/v1/research",
                    json={"install_id": INSTALL, "question": "test"},
                    headers={"Authorization": "Bearer bad-token"})
    assert r.status_code == 401


def test_research_endpoint_disabled_503(client):
    """conftest forces RESEARCH_ENABLED=0 — the kill-switch
    must hold for the new endpoint too."""
    r = client.post("/v1/research",
                    json={"install_id": INSTALL,
                          "question": "What is acid?"},
                    headers=_headers())
    assert r.status_code == 503
    assert r.json()["detail"] == "research_disabled"


def test_research_endpoint_ok(client, monkeypatch):
    monkeypatch.setattr(config_mod, "RESEARCH_ENABLED", True)
    monkeypatch.setattr(
        engine_mod, "research_question",
        lambda subject, **kw: {
            "status": "ok", "reason": None, "claim": "Acid",
            "evidence": "An acid is a chemical substance.",
            "sources": [{"url": "https://en.wikipedia.org/wiki/Acid",
                         "title": "Acid", "published": "15 Dec 2026"}],
            "agreement": "multi",
            "freshness": {"newest": "15 Dec 2026", "stale": False},
            "social": {"sources": [], "agrees": False}})
    r = client.post("/v1/research",
                    json={"install_id": INSTALL,
                          "question": "What is acid?"},
                    headers=_headers())
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["claim"] == "Acid"
    assert body["engine"] == "pak-nexus-research"
    assert body["social"] == {"sources": [], "agrees": False}
    assert body["version"] == config_mod.VERSION


def test_answer_response_carries_learned_flag(client, monkeypatch):
    """Pipeline fast-lane flag flows through /v1/answer as
    'learned' (False on a KB answer, True on a fast-lane learn)."""
    monkeypatch.setattr(config_mod, "RESEARCH_ENABLED", True)
    r = client.post("/v1/answer",
                    json={"install_id": INSTALL,
                          "message": "mother ka Urdu matlab",
                          "language": "ur-Latn"},
                    headers=_headers())
    assert r.status_code == 200
    assert "learned" in r.json()
