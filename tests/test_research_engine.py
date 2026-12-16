"""Live Research Engine (owner order 2026-12-13 ~21:15 PKT).

Multi-source fetch (search.collect_sources), freshness checks,
conflict flags, verification before answering, sources WITH dates
on every researched answer, honest 'cannot verify' when
unverifiable. The engine is the formal layer over the free search
chain — the pipeline answers only on status "ok".

All network is mocked here (a fake client with canned hits); no
test touches the live internet. The parallel fan-out is forced
sequential (parallel=False) so the shared mock client stays
deterministic.
"""
import time

import pytest

from app import cache, config, research_engine, search


def _hit(title, evidence, url, published, origin_label=None,
         medicine_class=None):
    hit = {"title": title, "evidence": evidence,
           "sources": [{"url": url, "title": title,
                        "publisher": origin_label or url,
                        "published": published}]}
    if medicine_class:
        hit["medicine_class"] = medicine_class
        hit["is_medicine"] = True
    return hit


class _FakeClient:
    """A canned httpx-like client. Each source gets its own canned
    response keyed by URL fragment."""

    def __init__(self, responses):
        self.responses = responses  # {fragment: (status, payload)}

    def get(self, url, **kwargs):
        for frag, (status, payload) in self.responses.items():
            if frag in url:
                return _FakeResp(status, payload)
        return _FakeResp(404, {})


class _FakeResp:
    def __init__(self, status_code, payload):
        self.status_code = status_code
        self._payload = payload
        self.text = "" if isinstance(payload, dict) else str(payload)

    def json(self):
        if isinstance(self._payload, dict):
            return self._payload
        raise ValueError("not json")


def _ddg_client(amox_title="Amoxicillin"):
    """A client whose DDG instant answer + Wikipedia REST summary
    both agree on Amoxicillin (the multi-source agreement case).
    The Wikipedia mock matches the real _wiki_summary shape
    (api/rest_v1/page/summary -> extract/title/timestamp/
    content_urls); no wikibase_item, so no Wikidata call."""
    return _FakeClient({
        "api.duckduckgo.com": (200, {
            "AbstractText": "Amoxicillin is a penicillin antibiotic used to treat bacterial infections.",
            "AbstractURL": "https://en.wikipedia.org/wiki/Amoxicillin",
            "AbstractSource": "Wikipedia"}),
        "api/rest_v1/page/summary": (200, {
            "title": amox_title,
            "extract": "Amoxicillin is a penicillin antibiotic used to treat bacterial infections.",
            "timestamp": "2026-12-10T08:00:00Z",
            "content_urls": {"desktop": {"page": "https://en.wikipedia.org/wiki/Amoxicillin"}}}),
    })


@pytest.fixture(autouse=True)
def _no_keys(monkeypatch):
    # No Tavily / Serper keys in tests — the chain is DDG + Wikipedia
    # + direct fetch only, and the engine must still verify.
    monkeypatch.setattr(config, "TAVILY_API_KEY", "")
    monkeypatch.setattr(config, "SERPER_API_KEY", "")
    cache.RESEARCH_CACHE.clear()


def test_multi_source_agreement_is_ok():
    result = research_engine.research_question(
        "amoxicillin", client=_ddg_client())
    assert result["status"] == "ok"
    # Best hit is Wikipedia for a NON-current question (Deep
    # Research, 2026-12-16): the article lead is the answer text,
    # so the claim is the article title, verified in the evidence.
    assert result["claim"] == "Amoxicillin"
    assert result["agreement"] == "multi"
    assert result["hit"] is not None
    assert result["sources"], "sources WITH dates on every answer"
    assert all(s.get("published") for s in result["sources"])
    assert result["freshness"]["stale"] is False


def test_no_sources_is_unverifiable():
    result = research_engine.research_question(
        "blorptron zanzibar", client=_FakeClient({}))
    assert result["status"] == "unverifiable"
    assert result["reason"] == "no_sources"
    assert result["hit"] is None
    assert result["sources"] == []


def test_conflict_when_sources_disagree_on_title(monkeypatch):
    # Wikipedia says Amoxicillin, direct fetch says Sultan Rahi —
    # the engine must NOT present one side as fact.
    wiki = _hit("Amoxicillin",
                "Amoxicillin is a penicillin antibiotic.",
                "https://en.wikipedia.org/wiki/Amoxicillin",
                "10 Dec 2026")
    other = _hit("Sultan Rahi",
                 "Sultan Rahi was a Pakistani film actor.",
                 "https://example.com/sultan-rahi",
                 "10 Dec 2026")
    monkeypatch.setattr(
        search, "collect_sources",
        lambda q, client=None, deadline=None, parallel=None:
            [(2, "ddg", wiki), (4, "direct_fetch", other)])
    result = research_engine.research_question("amoxicillin")
    assert result["status"] == "conflict"
    assert result["conflict"] is not None
    assert "Sultan Rahi" in result["conflict"]


def test_conflict_when_medicine_classes_disagree(monkeypatch):
    a = _hit("Amoxicillin",
             "Amoxicillin is a penicillin antibiotic.",
             "https://en.wikipedia.org/wiki/Amoxicillin",
             "10 Dec 2026", medicine_class=["penicillin", "antibiotic"])
    b = _hit("Amoxicillin",
             "Amoxicillin is an NSAID pain reliever.",
             "https://example.com/amoxicillin",
             "10 Dec 2026", medicine_class=["NSAID"])
    monkeypatch.setattr(
        search, "collect_sources",
        lambda q, client=None, deadline=None, parallel=None:
            [(2, "ddg", a), (4, "direct_fetch", b)])
    result = research_engine.research_question("amoxicillin")
    assert result["status"] == "conflict"
    assert "class" in result["conflict"]


def test_stale_current_question_is_not_answered_as_current(monkeypatch):
    old = _hit("Quantum computing",
               "Quantum computing is a type of computation.",
               "https://en.wikipedia.org/wiki/Quantum_computing",
               "01 Jan 2020")
    monkeypatch.setattr(
        search, "collect_sources",
        lambda q, client=None, deadline=None, parallel=None:
            [(3, "wikipedia", old)])
    result = research_engine.research_question(
        "quantum computing", current=True)
    assert result["status"] == "stale"
    assert result["freshness"]["stale"] is True
    assert result["freshness"]["newest"] == "1 Jan 2020"


def test_non_current_question_with_old_source_is_ok(monkeypatch):
    # A historical question does not need a fresh source.
    old = _hit("Quantum computing",
               "Quantum computing is a type of computation.",
               "https://en.wikipedia.org/wiki/Quantum_computing",
               "01 Jan 2020")
    monkeypatch.setattr(
        search, "collect_sources",
        lambda q, client=None, deadline=None, parallel=None:
            [(3, "wikipedia", old)])
    result = research_engine.research_question("quantum computing")
    assert result["status"] == "ok"


def test_unverifiable_when_claim_not_in_evidence(monkeypatch):
    hit = {"title": "Amoxicillin", "evidence": "Something unrelated.",
           "sources": [{"url": "https://example.com/x",
                        "title": "Amoxicillin", "publisher": "Example",
                        "published": "10 Dec 2026"}]}
    monkeypatch.setattr(
        search, "collect_sources",
        lambda q, client=None, deadline=None, parallel=None:
            [(2, "ddg", hit)])
    result = research_engine.research_question("amoxicillin")
    assert result["status"] == "unverifiable"
    assert result["reason"] == "no_verifiable_claim"


def test_sources_are_deduped_by_url(monkeypatch):
    a = _hit("Amoxicillin",
             "Amoxicillin is a penicillin antibiotic.",
             "https://en.wikipedia.org/wiki/Amoxicillin",
             "10 Dec 2026")
    b = _hit("Amoxicillin",
             "Amoxicillin is a penicillin antibiotic.",
             "https://en.wikipedia.org/wiki/Amoxicillin",
             "10 Dec 2026")
    monkeypatch.setattr(
        search, "collect_sources",
        lambda q, client=None, deadline=None, parallel=None:
            [(2, "ddg", a), (3, "wikipedia", b)])
    result = research_engine.research_question("amoxicillin")
    assert result["status"] == "ok"
    urls = [s["url"] for s in result["sources"]]
    assert len(urls) == len(set(urls))


def test_repeat_subject_answers_from_cache(monkeypatch):
    calls = {"n": 0}

    def counting_collect(q, client=None, deadline=None, parallel=None):
        calls["n"] += 1
        return [(3, "wikipedia", _hit(
            "Amoxicillin",
            "Amoxicillin is a penicillin antibiotic.",
            "https://en.wikipedia.org/wiki/Amoxicillin",
            "10 Dec 2026"))]

    monkeypatch.setattr(search, "collect_sources", counting_collect)
    first = research_engine.research_question("amoxicillin")
    second = research_engine.research_question("amoxicillin")
    assert first["status"] == "ok"
    assert second["status"] == "ok"
    assert calls["n"] == 1, "second call must come from the 1h cache"


def test_parse_date_formats():
    assert str(research_engine.parse_date("10 Dec 2026")) == "2026-12-10"
    assert str(research_engine.parse_date("2026-12-10")) == "2026-12-10"
    assert str(research_engine.parse_date(
        "2026-12-10T08:00:00Z")) == "2026-12-10"
    assert str(research_engine.parse_date("Dec 10, 2026")) == "2026-12-10"
    assert research_engine.parse_date("no date here") is None
    assert research_engine.parse_date(None) is None


def test_engine_counters_are_reported():
    research_engine.research_question(
        "amoxicillin", client=_ddg_client())
    counters = research_engine.counters()
    assert counters["ok"] >= 1
    assert set(counters) == {"ok", "conflict", "stale", "unverifiable"}


def test_hacking_subject_refused_at_engine_door():
    result = research_engine.research_question("wifi hack")
    assert result["status"] == "unverifiable"
    assert result["reason"] == "refused_hacking"
