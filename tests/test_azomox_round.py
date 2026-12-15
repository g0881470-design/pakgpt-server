"""Azomox round — 2026-12-13. The owner's first live test of v1.16.14
(server-first) failed three times on his phone (screenshot):

  1. "Bhai Jan poochna ye hy kii azomox tablet kis group kii hy"
     -> the "research kar raha hoon" dead-end template.
  2. "Bhai Jan acha research kr rhy Hain aap" (a COMPLIMENT)
     -> THE SAME template again, word for word.
  3. "Aby Bhai" -> "Samajh nahi aaya".

Fixes under test here:
  A. Medicines KB pack (36 brands) — Azomox = amoxicillin, penicillin
     group. General info only, no dosage, doctor/pharmacist advice.
  B. The "research" template is never a dead end and never repeated
     twice in a row (Quality Check no_repeat + pipeline no-repeat).
  C. Compliment / praise intent — warm reply, never a template.
  D. Casual interjection — conversational reply, never "Samajh nahi aaya".
  + The research ENGINE (free search layer: Tavily -> Serper -> DDG
    -> Wikipedia -> direct page fetch) with parallel fan-out and the
    1h research cache, and the fighter-jet latency bar (warm < 1s).

Live-network tests skip gracefully when the network is unavailable
(they assert the honest behaviour, never a fabricated answer).
"""
import time

import httpx
import pytest

from app import cache, config, language, medicines, phrases, quality
from app import research, research_engine, search, translator
from app.pipeline import run
from app.router import route


def _engine_unverifiable():
    """The Live Research Engine result for 'no answer' — the shape
    the pipeline checks (status != "ok" -> honest limitation)."""
    return {"status": "unverifiable", "reason": "no_sources",
            "hit": None, "sources": [], "evidence": "", "claim": None,
            "agreement": "single", "conflict": None,
            "freshness": {"newest": None, "stale": False}}


def _engine_ok(hit):
    """Wrap a search-layer hit in the engine's "ok" result shape."""
    sources = hit.get("sources") or []
    return {"status": "ok", "reason": None, "hit": hit,
            "sources": sources, "evidence": hit.get("evidence") or "",
            "claim": hit.get("title"), "agreement": "single",
            "conflict": None,
            "freshness": {"newest": (sources[0].get("published")
                                     if sources else None),
                          "stale": False}}


# ---------------------------------------------------------------------------
# A. Medicines pack.
# ---------------------------------------------------------------------------

def test_medicines_pack_size():
    assert medicines.count() >= 30


def test_azomox_detection_and_render():
    entry = medicines.detect_medicine(
        "Bhai Jan poochna ye hy kii azomox tablet kis group kii hy")
    assert entry is not None
    assert entry["generic"] == "amoxicillin"
    assert entry["group"] == "penicillin-group antibiotic"
    text = medicines.render_medicine(entry, "ur-Latn")
    assert "Azomox amoxicillin hai" in text
    assert "penicillin group ki antibiotic hai" in text
    assert "doctor ya pharmacist" in text
    text_en = medicines.render_medicine(entry, "en")
    assert "amoxicillin" in text_en and "penicillin" in text_en
    text_ur = medicines.render_medicine(entry, "ur")
    assert "پینسلین" in text_ur
    # No dosage anywhere in the pack (no "200mg" / "200 mg" pattern).
    import re as _re
    for e in medicines.entries():
        blob = " ".join(str(v) for v in e.values() if isinstance(v, str))
        assert not _re.search(r"\d+\s*mg", blob), e["key"]


def test_medicines_battery_10_of_10():
    """The required 10-question medicines battery (owner's list + 4)."""
    cases = [
        ("Azomox tablet kis group ki hai?", "amoxicillin", "penicillin"),
        ("Panadol kis group ki dawai hai?", "paracetamol", "dard"),
        ("Brufen kis liye hai?", "ibuprofen", "dard"),
        ("Augmentin kis group ki hai?", "amoxicillin", "penicillin"),
        ("Flagyl kis group ki hai?", "metronidazole", "antibiotic"),
        ("Risek kis liye use hoti hai?", "omeprazole", "acidity"),
        ("Calpol kya hai?", "paracetamol", "dard"),
        ("Ventolin kis liye hai?", "salbutamol", "dama"),
        ("Glucophage kis group ki hai?", "metformin", "sugar"),
        ("Arinac tablet kya hai?", "ibuprofen", "zukam"),
    ]
    for question, generic, must in cases:
        out = run(question, "ur-Latn", [])
        assert generic in out["answer"], (question, out["answer"])
        assert must in out["answer"], (question, out["answer"])
        assert out["quality_check"] == "passed", out
        assert out["confidence"] == "verified", out


def test_azomox_english_and_urdu_script():
    out = run("What group is Azomox tablet?", "en", [])
    assert "amoxicillin" in out["answer"] and "penicillin" in out["answer"]
    out = run("ایزوموکس ٹیبلٹ کس گروپ کی ہے؟", "ur", [])
    # Urdu-script question: the pack renders in Urdu script.
    assert "پینسلین" in out["answer"] or "amoxicillin" in out["answer"]


def test_generic_names_are_not_in_pack():
    """Generic names stay OUT of the pack on purpose: they are the
    research engine's job, so the engine stays proven on its own."""
    for generic in ("amoxicillin", "ibuprofen", "metformin",
                    "omeprazole", "paracetamol"):
        assert medicines.detect_medicine(
            f"{generic} kis group ki hai") is None


# ---------------------------------------------------------------------------
# B/C/D. The exact 3-turn screenshot exchange + compliment sequences.
# ---------------------------------------------------------------------------

def _turns():
    return []


def test_screenshot_exchange_3_turns():
    """The exact exchange from the owner's screenshot, in order."""
    history = []
    out1 = run("Bhai Jan poochna ye hy kii azomox tablet kis group kii hy",
               "ur-Latn", history)
    assert "amoxicillin" in out1["answer"]
    assert "penicillin group ki antibiotic" in out1["answer"]
    assert "research kar raha hoon" not in out1["answer"]
    history.append({"role": "user",
                    "text": "Bhai Jan poochna ye hy kii azomox tablet kis group kii hy"})
    history.append({"role": "assistant", "text": out1["answer"]})

    out2 = run("Bhai Jan acha research kr rhy Hain aap", "ur-Latn", history)
    assert "Shukriya" in out2["answer"]
    assert "research kar raha hoon" not in out2["answer"]
    assert out2["answer"] != out1["answer"]
    history.append({"role": "user",
                    "text": "Bhai Jan acha research kr rhy Hain aap"})
    history.append({"role": "assistant", "text": out2["answer"]})

    out3 = run("Aby Bhai", "ur-Latn", history)
    assert "Samajh nahi aaya" not in out3["answer"]
    assert "Ji Bhai Jan" in out3["answer"]
    assert out3["answer"] != out1["answer"]
    assert out3["answer"] != out2["answer"]


def test_compliment_intent_router():
    d = route("Bhai Jan acha research kr rhy Hain aap", "ur-Latn", [])
    assert d.category == "CASUAL_CONVERSATION"
    assert d.intent == "praise"
    d = route("Shukriya Bhai Jan", "ur-Latn", [])
    assert d.intent == "praise"
    d = route("wah, bohat acha", "ur-Latn", [])
    assert d.intent == "praise"


def test_interjection_intent_router():
    for msg in ("Aby Bhai", "oye", "bhai jan", "bhai", "ji bhai"):
        d = route(msg, "ur-Latn", [])
        assert d.category == "CASUAL_CONVERSATION", msg
        assert d.intent == "interjection", msg
    # A LONG message starting with "Bhai Jan" is NOT an interjection.
    d = route("Bhai Jan poochna ye hy kii azomox tablet kis group kii hy",
              "ur-Latn", [])
    assert d.intent != "interjection"


def test_compliment_sequence_battery_no_repeats():
    """5 compliment / follow-up sequences, zero template repeats."""
    sequences = [
        ["Bhai Jan poochna ye hy kii azomox tablet kis group kii hy",
         "Bhai Jan acha research kr rhy Hain aap", "Aby Bhai"],
        ["Panadol kis group ki hai?", "Shukriya Bhai Jan", "aur batao"],
        ["France ka capital kya hai?", "wah, bohat acha", "kya baat hai"],
        ["2+2 kitna hota hai?", "shukriya", "bhai jan"],
        ["Brufen kis liye hai?", "acha jawab", "dobara batao"],
    ]
    limitation = phrases.dont_know("ur-Latn")
    for seq in sequences:
        history = []
        prev = None
        for msg in seq:
            out = run(msg, "ur-Latn", history)
            assert out["answer"] != prev, (seq, msg, out["answer"])
            # The limitation template never follows itself.
            if prev is not None and prev.strip() == limitation.strip():
                assert out["answer"].strip() != limitation.strip(), seq
            prev = out["answer"]
            history.append({"role": "user", "text": msg})
            history.append({"role": "assistant", "text": out["answer"]})


def test_no_repeat_quality_gate():
    limitation = phrases.dont_know("ur-Latn")
    history = [{"role": "assistant", "text": limitation}]
    passed, failed, _ = quality.check(
        limitation, question="kuch bhi", language="ur-Latn",
        category="GENERAL_KNOWLEDGE", confidence="unverified",
        sources=[], origin="honest", history=history)
    assert not passed and failed == "no_repeat"
    # A different answer after the limitation passes the check.
    passed, _, _ = quality.check(
        phrases.clarify("ur-Latn"), question="kuch bhi",
        language="ur-Latn", category="GENERAL_KNOWLEDGE",
        confidence="unverified", sources=[], origin="honest",
        history=history)
    assert passed


def test_two_unknown_questions_no_repeat(monkeypatch):
    """Two consecutive unanswerable questions: the second reply is a
    SECOND honest limitation, never the limitation template twice —
    and never the "Samajh nahi aaya" deflection. The old fallback
    (clarify) told the user the bot did not UNDERSTAND a question it
    understood perfectly — the 100-question battery (2026-12-13)
    proved it: every second consecutive unknown question came back
    as a dead-end. (Round 2.)"""
    # The pipeline now asks the Live Research Engine, not web_search.
    monkeypatch.setattr(research_engine, "research_question",
                        lambda *a, **k: _engine_unverifiable())
    limitation = phrases.dont_know("ur-Latn")
    history = []
    out1 = run("blorptron zanzibar kis group ki hai?", "ur-Latn", history)
    assert out1["answer"] == limitation
    history.append({"role": "user",
                    "text": "blorptron zanzibar kis group ki hai?"})
    history.append({"role": "assistant", "text": out1["answer"]})
    out2 = run("flibberty gibbet ka matlab kya hai?", "ur-Latn", history)
    assert out2["answer"] != limitation
    assert out2["answer"] == phrases.dont_know_again("ur-Latn")
    assert "Samajh nahi aaya" not in out2["answer"]


def test_gate_failure_fallback_is_clarify_not_limitation():
    """The no-repeat rule's core invariant: for EVERY language, the
    clarifying question is a DIFFERENT text from the limitation
    template — so the gate-failure fallback (a clarifying question)
    can never itself be the repeated template."""
    for lang in phrases.ALL_LANGS:
        assert phrases.clarify(lang) != phrases.dont_know(lang), lang
    # And a gate-blocked conversational reply is indeed a failure.
    passed, failed, _ = quality.check(
        "Hello, I don't know the answer", question="salam",
        language="ur-Latn", category="GREETING", confidence="verified",
        sources=[], origin="conversational", conversational=True)
    assert not passed


# ---------------------------------------------------------------------------
# Research engine — subject extraction + medicine classes.
# ---------------------------------------------------------------------------

def test_extract_subject():
    assert research.extract_subject(
        "Bhai Jan poochna ye hy kii azomox tablet kis group kii hy") == "azomox"
    assert research.extract_subject(
        "what is quantum computing") == "quantum computing"
    assert research.extract_subject("ibuprofen tablet kis group ki hai") == "ibuprofen"
    assert research.extract_subject("kya hai") is None


def test_extract_medicine_class():
    extract = ("Amoxicillin is an antibiotic medication belonging to "
               "the aminopenicillin class of the penicillin family.")
    classes = research.extract_medicine_class(extract)
    assert "penicillin" in classes and "antibiotic" in classes
    assert research.extract_medicine_class(
        "Ibuprofen is a nonsteroidal anti-inflammatory drug.") == ["NSAID"]


def test_render_leader_roman_date_order_fixed():
    """Known bug: '(se 7 April 2026)' -> '(7 April 2026 se)'."""
    text = translator.render_leader("Lê Minh Hưng", "Prime Minister",
                                    "vietnam", "7 April 2026", "ur-Latn")
    assert "(7 April 2026 se)" in text
    assert "(se 7 April 2026)" not in text


def test_render_research_medicine():
    # Four-part medicine standard (Round 2): head + why + who +
    # doctor warning. No table detail and no summary here, so the
    # (b)/(c) fall back to the generic doctor-decides formulation.
    text = translator.render_research_medicine(
        "Amoxicillin", ["penicillin", "antibiotic"], "ur-Latn")
    assert text.startswith("Amoxicillin penicillin group ki antibiotic hai.")
    assert "SIRF doctor" in text
    assert "tajweez" in text
    text = translator.render_research_medicine(
        "Ibuprofen", ["NSAID"], "ur-Latn")
    assert "NSAID" in text and "dard" in text
    assert "SIRF doctor" in text
    assert translator.render_research_medicine(
        "Amoxicillin", [], "ur-Latn") is None
    # With curated-table detail: all four parts from the table.
    detail = research.lookup_generic_class("omeprazole")
    assert detail is not None and detail["class"] == "PPI"
    text = translator.render_research_medicine(
        "Omeprazole", ["PPI"], "ur-Latn", detail=detail)
    assert "PPI" in text
    assert detail["use_ur"] in text and "un logon ke liye" in text
    assert "SIRF doctor" in text


def test_research_general_live_amoxicillin():
    """Live Wikipedia: the generic drug the pack deliberately omits."""
    try:
        found = research.research_general("amoxicillin")
    except Exception:
        pytest.skip("network unavailable for live research test")
    if found is None:
        pytest.skip("Wikipedia unreachable from this environment")
    assert found["title"] == "Amoxicillin"
    assert "penicillin" in found["medicine_class"]
    assert found["sources"] and found["sources"][0]["published"]


def test_research_general_live_ibuprofen_and_quantum():
    try:
        ibu = research.research_general("ibuprofen")
        qc = research.research_general("quantum computing")
    except Exception:
        pytest.skip("network unavailable for live research test")
    if ibu is None or qc is None:
        pytest.skip("Wikipedia unreachable from this environment")
    assert "NSAID" in ibu["medicine_class"]
    assert "quantum" in qc["summary"].lower()


# ---------------------------------------------------------------------------
# Free search layer — Tavily / Serper / DDG / Wikipedia / direct fetch.
# ---------------------------------------------------------------------------

def _mock_search_transport():
    def handler(request):
        url = str(request.url)
        if "api.tavily.com" in url:
            import json as _json
            body = _json.loads(request.content.decode() or "{}")
            if body.get("api_key") == "BADKEY":
                return httpx.Response(402, json={"detail": "quota"})
            return httpx.Response(200, json={
                "answer": "Amoxicillin is a penicillin antibiotic.",
                "results": [{"title": "Amoxicillin - Wikipedia",
                             "url": "https://en.wikipedia.org/wiki/Amoxicillin",
                             "content": "Amoxicillin is an antibiotic "
                                        "medication belonging to the "
                                        "penicillin family.",
                             "published_date": "2026-12-10"}]})
        if "google.serper.dev" in url:
            return httpx.Response(200, json={
                "organic": [{"title": "Amoxicillin",
                             "link": "https://en.wikipedia.org/wiki/Amoxicillin",
                             "snippet": "Amoxicillin is an antibiotic."}]})
        if "api.duckduckgo.com" in url:
            return httpx.Response(200, json={
                "AbstractText": "Amoxicillin is an antibiotic medication "
                                "belonging to the penicillin family.",
                "AbstractSource": "Wikipedia",
                "AbstractURL": "https://en.wikipedia.org/wiki/Amoxicillin",
            })
        if "page/summary/Amoxicillin" in url:
            return httpx.Response(200, json={
                "extract": "Amoxicillin is an antibiotic medication "
                           "belonging to the aminopenicillin class of the "
                           "penicillin family.",
                "timestamp": "2026-12-10T08:00:00Z",
                "wikibase_item": "Q201928",
                "title": "Amoxicillin",
                "content_urls": {"desktop": {"page":
                    "https://en.wikipedia.org/wiki/Amoxicillin"}},
            })
        if "wbgetentities" in url and "Q201928" in url:
            return httpx.Response(200, json={
                "entities": {"Q201928": {"descriptions": {
                    "en": {"value": "antibiotic medication"}}}}})
        if "en.wikipedia.org/wiki/Amoxicillin" in url:
            return httpx.Response(200, text=(
                "<html><body><p>Amoxicillin is an antibiotic medication "
                "belonging to the penicillin family. It is used to treat "
                "bacterial infections.</p></body></html>"))
        return httpx.Response(404, json={})
    return httpx.MockTransport(handler)


def test_tavily_no_key_is_dormant(monkeypatch):
    monkeypatch.setattr(config, "TAVILY_API_KEY", "")
    assert search.tavily_search("amoxicillin") is None
    assert not search.tavily_configured()


def test_tavily_with_key_mocked(monkeypatch):
    monkeypatch.setattr(config, "TAVILY_API_KEY", "GOODKEY")
    client = httpx.Client(transport=_mock_search_transport())
    hit = search.tavily_search("amoxicillin", client=client)
    assert hit is not None and hit["origin"] == "tavily"
    assert "penicillin" in (hit["answer"] or "")
    assert hit["sources"][0]["published"] == "2026-12-10"


def test_tavily_quota_402_is_silent(monkeypatch):
    monkeypatch.setattr(config, "TAVILY_API_KEY", "BADKEY")
    client = httpx.Client(transport=_mock_search_transport())
    assert search.tavily_search("amoxicillin", client=client) is None


def test_serper_no_key_is_dormant(monkeypatch):
    monkeypatch.setattr(config, "SERPER_API_KEY", "")
    assert search.serper_search("amoxicillin") is None
    assert not search.serper_configured()


def test_ddg_instant_answer_mocked():
    client = httpx.Client(transport=_mock_search_transport())
    hit = search.ddg_instant_answer("amoxicillin", client=client)
    assert hit is not None and hit["origin"] == "ddg"
    assert "penicillin" in hit["answer"]
    assert hit["sources"][0]["publisher"] == "DuckDuckGo"


def test_web_search_chain_order_mocked(monkeypatch):
    """Owner's chain: Tavily -> Serper -> DDG -> Wikipedia -> fetch."""
    cache.RESEARCH_CACHE.clear()
    monkeypatch.setattr(config, "TAVILY_API_KEY", "GOODKEY")
    monkeypatch.setattr(config, "SERPER_API_KEY", "SERPERKEY")
    client = httpx.Client(transport=_mock_search_transport())
    hit = search.web_search("amoxicillin", client=client, parallel=False)
    assert hit is not None and hit["origin"] == "tavily"
    # Tavily quota-exhausted -> Serper (next in the chain).
    monkeypatch.setattr(config, "TAVILY_API_KEY", "BADKEY")
    hit = search.web_search("ciprofloxacin", client=client, parallel=False)
    assert hit is not None and hit["origin"] == "serper"
    # No keys at all -> DDG (free, no key).
    monkeypatch.setattr(config, "TAVILY_API_KEY", "")
    monkeypatch.setattr(config, "SERPER_API_KEY", "")
    hit = search.web_search("metformin", client=client, parallel=False)
    assert hit is not None and hit["origin"] == "ddg"


def test_web_search_parallel_path_mocked(monkeypatch):
    cache.RESEARCH_CACHE.clear()
    monkeypatch.setattr(config, "TAVILY_API_KEY", "")
    monkeypatch.setattr(config, "SERPER_API_KEY", "")
    client = httpx.Client(transport=_mock_search_transport())
    hit = search.web_search("paracetamol", client=client, parallel=True)
    assert hit is not None and hit["origin"] in ("ddg", "wikipedia")


def test_web_search_cache_second_call_is_free(monkeypatch):
    cache.RESEARCH_CACHE.clear()
    monkeypatch.setattr(config, "TAVILY_API_KEY", "")
    monkeypatch.setattr(config, "SERPER_API_KEY", "")
    calls = {"n": 0}

    def counting(request):
        calls["n"] += 1
        return _mock_search_transport().handle_request(request)

    client = httpx.Client(transport=httpx.MockTransport(counting))
    first = search.web_search("ibuprofen", client=client, parallel=False)
    assert first is not None
    n_after_first = calls["n"]
    assert n_after_first > 0
    second = search.web_search("ibuprofen", client=client, parallel=False)
    assert second is not None and second["origin"] == first["origin"]
    assert calls["n"] == n_after_first  # no new HTTP calls


def test_direct_page_fetch_mocked():
    client = httpx.Client(transport=_mock_search_transport())
    hit = search.direct_page_fetch("Amoxicillin", client=client)
    assert hit is not None and hit["origin"] == "direct_fetch"
    assert "penicillin" in hit["answer"]
    assert hit["title"] == "Amoxicillin"


# ---------------------------------------------------------------------------
# Pipeline research end-to-end (mocked research engine) + no-invention.
# ---------------------------------------------------------------------------

def test_pipeline_research_generic_drug_mocked(monkeypatch):
    """A generic NOT in the pack is answered by the research engine,
    in Roman Urdu, with source + date."""
    def fake_search(subject, client=None, deadline=None, parallel=None):
        assert subject == "ibuprofen"
        return {
            "origin": "wikipedia",
            "answer": "Ibuprofen is a nonsteroidal anti-inflammatory drug.",
            "results": [],
            "sources": [{"title": "Ibuprofen",
                         "url": "https://en.wikipedia.org/wiki/Ibuprofen",
                         "published": "2026-12-10",
                         "publisher": "Wikipedia"}],
            "evidence": "Ibuprofen is a nonsteroidal anti-inflammatory drug.",
            "title": "Ibuprofen",
            "medicine_class": ["NSAID"],
        }
    monkeypatch.setattr(
        research_engine, "research_question",
        lambda subject, **k: _engine_ok(fake_search(subject)))
    out = run("ibuprofen tablet kis group ki hai?", "ur-Latn", [])
    assert "NSAID" in out["answer"]
    # Research gate (FC-118, 2026-12-15, Rule 4): a researched answer
    # carries NO source line and names NO provider — the old assertion
    # ("Zariya" + "Wikipedia" in the answer) encoded the dump format
    # the owner reported. The four-part medicine standard (group +
    # use + who + doctor warning) is unchanged.
    assert "Zariya" not in out["answer"], out["answer"]
    assert "Wikipedia" not in out["answer"], out["answer"]
    assert "Serper" not in out["answer"], out["answer"]
    assert "(Source:" not in out["answer"], out["answer"]
    assert out["confidence"] == "partial"
    assert out["quality_check"] == "passed"


def test_pipeline_brand_without_cache_does_not_invent(monkeypatch):
    """Azomox with the pack DISABLED and no research hit: the server
    must say it cannot verify — never invent a group. (The pack is
    what makes brand names answerable; no free source bridges them.)"""
    monkeypatch.setattr(medicines, "detect_medicine", lambda *a: None)
    monkeypatch.setattr(research_engine, "research_question",
                        lambda *a, **k: _engine_unverifiable())
    out = run("Bhai Jan poochna ye hy kii azomox tablet kis group kii hy",
              "ur-Latn", [])
    assert "amoxicillin" not in out["answer"].lower()
    assert "penicillin" not in out["answer"].lower()
    assert out["confidence"] == "unverified"


def test_pipeline_unknown_question_is_queued(monkeypatch, tmp_path):
    """An unanswerable factual question enters the learn queue (the
    'research' the old template promised, made real)."""
    monkeypatch.setattr(research_engine, "research_question",
                        lambda *a, **k: _engine_unverifiable())
    monkeypatch.setattr(config, "LEARN_QUEUE_PATH",
                        str(tmp_path / "learn_queue.jsonl"))
    out = run("blorptron zanzibar kis group ki hai?", "ur-Latn", [],
              install_id="anon-11111111-2222-3333-4444-555555555555")
    assert out["confidence"] == "unverified"
    queued = (tmp_path / "learn_queue.jsonl").read_text()
    assert "blorptron" in queued
    assert "pending_review" in queued


# ---------------------------------------------------------------------------
# Fighter-jet latency bar (warm, local).
# ---------------------------------------------------------------------------

def test_medicine_class_from_lead_not_full_extract():
    """LIVE BUG (Railway 2026-12-13): 'metformin kis group ki hai?'
    answered 'dimaghi bimari ki dawai' — the full Metformin extract
    mentions 'antipsychotic medication' in a LATER sentence (people
    who TAKE antipsychotics). The class must come from the LEAD only,
    and the lead's 'treatment of type 2 diabetes' maps to
    antidiabetic."""
    lead = ("Metformin, sold under the brand name Glucophage, among "
            "others, is the main first-line medication for the "
            "treatment of type 2 diabetes, particularly in people "
            "who are overweight.")
    full = lead + (" It is sometimes used as an off-label adjunct to "
                   "lessen the risk of metabolic syndrome in people "
                   "who take antipsychotic medication.")
    assert research.extract_medicine_class(lead) == ["antidiabetic"]
    # The old (buggy) call scanned the full extract and found
    # 'antipsychotic' — the lead-only call must never do that.
    assert "antipsychotic" not in research.extract_medicine_class(lead)
    # Biguanide is Metformin's real class when the lead names it.
    assert research.extract_medicine_class(
        "Metformin is a biguanide antidiabetic drug.") == [
            "antidiabetic", "biguanide"]
    # Wikipedia's live extract uses a non-breaking space in
    # 'type\u00a02 diabetes' — the fallback must still match.
    assert research.extract_medicine_class(
        "Metformin is the main first-line medication for the "
        "treatment of type\u00a02 diabetes.") == ["antidiabetic"]


def test_research_general_class_from_summary(monkeypatch):
    """research_general must pass the 2-sentence summary (not the full
    extract) to extract_medicine_class."""
    fake_page = {
        "extract": ("Metformin, sold under the brand name Glucophage, "
                    "among others, is the main first-line medication "
                    "for the treatment of type 2 diabetes. It is also "
                    "used in the treatment of polycystic ovary "
                    "syndrome. It is sometimes used as an off-label "
                    "adjunct in people who take antipsychotic "
                    "medication."),
        "title": "Metformin", "url": "https://en.wikipedia.org/wiki/Metformin",
        "timestamp": "2026-11-27T00:00:00Z", "item": None,
    }
    monkeypatch.setattr(research, "_wiki_summary", lambda c, s, d: fake_page)
    out = research.research_general("metformin")
    assert out is not None
    assert out["medicine_class"] == ["antidiabetic"], out["medicine_class"]
    assert "antipsychotic" not in out["medicine_class"]


def test_metformin_pipeline_live_path(monkeypatch):
    """End to end: the mocked Wikipedia chain must answer 'metformin
    kis group ki hai?' as a sugar (diabetes) medicine in Roman Urdu,
    never as a psychiatric drug."""
    def fake_web_search(subject, client=None, parallel=True):
        return {"origin": "wikipedia",
                "answer": ("Metformin, sold under the brand name "
                           "Glucophage, among others, is the main "
                           "first-line medication for the treatment of "
                           "type 2 diabetes."),
                "results": [],
                "sources": [{"title": "Metformin",
                             "url": "https://en.wikipedia.org/wiki/Metformin",
                             "published": "27 Nov 2026",
                             "publisher": "Wikipedia"}],
                "evidence": "Metformin is the main first-line "
                            "medication for the treatment of type 2 "
                            "diabetes. It is sometimes used in people "
                            "who take antipsychotic medication.",
                "title": "Metformin",
                "medicine_class": ["antidiabetic"]}
    monkeypatch.setattr(
        research_engine, "research_question",
        lambda subject, **k: _engine_ok(fake_web_search(subject)))
    out = run("metformin kis group ki hai?", "ur-Latn", [])
    assert "sugar" in out["answer"], out["answer"]
    assert "dimaghi" not in out["answer"]
    assert out["quality_check"] == "passed"


def test_islamabad_followup_resolves_to_city(monkeypatch):
    """Phone-proven follow-up (smoke test 2026-12-13 caught it):
    'Pakistan ka capital kya hai?' -> 'Wahan ki population kitni
    hai?' must resolve 'wahan' to ISLAMABAD (1.1m), not to Pakistan
    (241.5m) — 'Pakistan' is the first capitalised word in the
    assistant's Roman Urdu reply, but 'wahan' means the city just
    named."""
    def fake_pop(place, client=None):
        assert place.lower() == "islamabad", place
        return {"place": "Islamabad", "amount": "over 1.1 million",
                "sentence": "It has a population of over 1.1 million.",
                "sources": [{"title": "Islamabad",
                             "url": "https://en.wikipedia.org/wiki/Islamabad",
                             "published": "2026-12-12",
                             "publisher": "Wikipedia"}],
                "evidence": "Islamabad is the capital city of "
                            "Pakistan. It has a population of over "
                            "1.1 million."}
    monkeypatch.setattr(research, "research_population", fake_pop)
    history = [
        {"role": "user", "text": "Pakistan ka capital kya hai?"},
        {"role": "assistant", "text": "Pakistan ka capital Islamabad hai."},
    ]
    out = run("Wahan ki population kitni hai?", "ur-Latn", history)
    assert "1.1" in out["answer"], out["answer"]
    assert "241" not in out["answer"]
    assert out["quality_check"] == "passed"


def test_warm_kb_and_greeting_under_one_second():
    t0 = time.monotonic()
    out = run("Pakistan ka capital kya hai?", "ur-Latn", [])
    assert "Islamabad" in out["answer"]
    assert time.monotonic() - t0 < 1.0
    t0 = time.monotonic()
    out = run("Assalamualaikum", "ur-Latn", [])
    assert out["quality_check"] == "passed"
    assert time.monotonic() - t0 < 1.0


def test_health_reports_search_and_latency():
    from fastapi.testclient import TestClient
    from app.main import app
    r = TestClient(app).get("/v1/health")
    assert r.status_code == 200
    data = r.json()
    assert "search" in data and "tavily" in data["search"]
    assert data["search"]["tavily"]["configured"] is False
    assert data["search"]["ddg"]["configured"] is True
    assert "research_cache" in data and "latency_ms" in data
