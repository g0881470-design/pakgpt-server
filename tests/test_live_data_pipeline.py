"""Deploy G live-data pipeline regressions (owner orders 16 Dec ~09:50
and ~09:52 PKT, Whisper-verified).

  1. VERBATIM-DUMP GUARD: "What is The Day Today TV show?" returned
     the VERBATIM Wikipedia lead live (parent's own curl, 6 sources)
     — the owner is frustrated ("abhi bhi bak raha hai"). The
     composer must REWRITE evidence into a natural friend-and-
     teacher answer, NEVER a source sentence verbatim.
  2. PRICE FRESHNESS: a fuel row whose effective date is NOT today
     serves as today's price ONLY when fresh news confirms it or a
     live value overrides it. No fresh news + a stale date -> the
     DATED fallback (last verified rate + its date), never the old
     number presented as today's.
  3. ANY-PRICE-LIVE: the live price of ANYTHING — PSX stocks (PRL),
     US stocks (Netflix/NFLX), Amazon products — from the live
     internet at answer time, with the as-of date. Private
     companies (SpaceX, Twitter/X) have NO public stock price:
     the answer is the latest reported valuation + its date.
  4. WORLD EVENTS: a today-news question returns TODAY's facts
     from the fresh news feed, never old KB text.
"""
import pytest

from app import config as config_mod
from app import kb as kb_mod
from app import learn as learn_mod
from app import news as news_mod
from app import pipeline as pipeline_mod
from app import prices as prices_mod
from app import research as research_mod
from app import research_engine as research_engine_mod
from app import search as search_mod
from app import cache as cache_mod

TODAY = "2026-12-16"

_DAY_TODAY_LEAD = (
    "The Day Today is a British comedy television show that "
    "parodies television news and current affairs programmes, "
    "broadcast from 19 January to 23 February 1994 on BBC2.")
_DAY_TODAY_EVIDENCE = (
    _DAY_TODAY_LEAD + " It was created by Armando Iannucci and "
    "first aired on BBC2 in 1994.")


# ------------------------------------------------------------------
# 1. Verbatim-dump guard
# ------------------------------------------------------------------

def test_dedump_sentence_cuts_broadcast_tail():
    out = learn_mod._dedump_sentence(_DAY_TODAY_LEAD)
    assert out == ("The Day Today is a British comedy television show "
                   "that parodies television news and current affairs "
                   "programmes.")
    assert "BBC2" not in out
    assert "19 January" not in out


def test_verbatim_overlap_prefix_is_not_a_copy():
    # A trimmed definition shares its words with the lead but is
    # not a copy of it (~0.7); a verbatim copy scores 1.0.
    trimmed = learn_mod._dedump_sentence(_DAY_TODAY_LEAD)
    assert learn_mod._verbatim_overlap(trimmed, _DAY_TODAY_LEAD) < 0.9
    assert learn_mod._verbatim_overlap(_DAY_TODAY_LEAD,
                                       _DAY_TODAY_LEAD) == 1.0


def test_compose_rewrites_day_today_lead():
    result = {"hit": {"evidence": _DAY_TODAY_EVIDENCE,
                      "answer": _DAY_TODAY_LEAD},
              "claim": "The Day Today",
              "evidence": _DAY_TODAY_EVIDENCE, "sources": []}
    composed = learn_mod.compose_teacher_answer(
        result, "What is The Day Today TV show?", "en")
    assert composed is not None, "a definitional question with evidence must compose"
    ans = composed["answer"]
    assert "British comedy television show" in ans
    assert "parodies television news" in ans
    assert "broadcast from 19 January" not in ans
    assert "BBC2" not in ans
    assert ans != _DAY_TODAY_LEAD


def test_compose_keeps_date_for_date_question():
    # A "when" question asks FOR the metadata — cutting it would
    # destroy the answer.
    result = {"hit": {"evidence": _DAY_TODAY_EVIDENCE,
                      "answer": _DAY_TODAY_LEAD},
              "claim": "The Day Today",
              "evidence": _DAY_TODAY_EVIDENCE, "sources": []}
    composed = learn_mod.compose_teacher_answer(
        result, "When was The Day Today broadcast?", "en")
    assert composed is not None
    assert "19 January" in composed["answer"]


def test_dedump_lead_fallback_never_serves_raw_lead():
    out = learn_mod.dedump_lead(_DAY_TODAY_LEAD,
                                "What is The Day Today TV show?",
                                "The Day Today")
    assert out != _DAY_TODAY_LEAD
    assert "BBC2" not in out
    assert "British comedy television show" in out


def _day_today_engine_ok():
    hit = {
        "origin": "wikipedia",
        "answer": _DAY_TODAY_LEAD,
        "evidence": _DAY_TODAY_EVIDENCE,
        "title": "The Day Today",
        "sources": [
            {"title": "The Day Today", "url": "https://en.wikipedia.org/wiki/The_Day_Today",
             "published": TODAY, "publisher": "Wikipedia"},
            {"title": "The Day Today", "url": "https://www.wikidata.org/wiki/Q123",
             "published": TODAY, "publisher": "Wikidata"},
        ],
    }
    return {"status": "ok", "hit": hit, "sources": hit["sources"],
            "evidence": _DAY_TODAY_EVIDENCE, "claim": "The Day Today",
            "agreement": "multi", "conflict": None,
            "freshness": {"newest": TODAY, "stale": False}}


def test_day_today_pipeline_answer_is_rewritten(monkeypatch):
    # The exact failing case from the owner's screenshot, live
    # 16 Dec ~09:50: verbatim Wikipedia lead, 6 sources.
    monkeypatch.setattr(config_mod, "RESEARCH_ENABLED", True)
    monkeypatch.setattr(research_engine_mod, "research_question",
                        lambda *a, **k: _day_today_engine_ok())
    out = pipeline_mod.run("What is The Day Today TV show?", "en", [])
    ans = out["answer"]
    assert "British comedy television show" in ans, ans
    assert "parodies television news" in ans, ans
    assert "broadcast from 19 January" not in ans, ans
    assert "BBC2" not in ans, ans
    assert _DAY_TODAY_LEAD not in ans, ans
    assert out.get("quality_check") == "passed", out


# ------------------------------------------------------------------
# 2. Price freshness — fuels
# ------------------------------------------------------------------

def test_fuel_stale_no_news_is_dated_not_current(monkeypatch):
    # Diesel row dated yesterday, no fresh news at all: the answer
    # is the DATED fallback (last verified rate + its date), never
    # yesterday's Rs 319 presented as today's price.
    monkeypatch.setattr(config_mod, "RESEARCH_ENABLED", True)
    real_fuel_row = prices_mod.fuel_row
    stale = dict(real_fuel_row("diesel"))
    stale["effective_date"] = "2026-12-15"
    monkeypatch.setattr(prices_mod, "fuel_row",
                        lambda c: dict(stale) if c == "diesel"
                        else real_fuel_row(c))
    monkeypatch.setattr(prices_mod, "_fuel_news_confirm",
                        lambda *a, **k: (False, None, 0))
    res = prices_mod.resolve_price(
        "diesel", "diesel price Pakistan today",
        "Diesel ki price kitni hai?", "ur-Latn")
    assert res["found"] is None, res
    assert res["text"] is not None
    assert "319" in res["text"], res["text"]
    assert "15 December 2026" in res["text"], res["text"]
    assert "aakhri tasdeeq-shuda" in res["text"], res["text"]


def test_fuel_stale_live_value_overrides(monkeypatch):
    # A stale row + a fresh live value with >= 2 sources: the live
    # value is today's price, and the table is flagged stale.
    monkeypatch.setattr(config_mod, "RESEARCH_ENABLED", True)
    real_fuel_row = prices_mod.fuel_row
    stale = dict(real_fuel_row("diesel"))
    stale["effective_date"] = "2026-12-15"
    monkeypatch.setattr(prices_mod, "fuel_row",
                        lambda c: dict(stale) if c == "diesel"
                        else real_fuel_row(c))
    monkeypatch.setattr(prices_mod, "_fuel_news_confirm",
                        lambda *a, **k: (False, 315.0, 2))
    res = prices_mod.resolve_price(
        "diesel", "diesel price Pakistan today",
        "Diesel ki price kitni hai?", "ur-Latn")
    assert res["found"] is not None, res
    assert res["found"]["value"] == "Rs 315", res["found"]
    assert res["source"] == "live", res
    assert res["table_stale"] is True, res


def test_fuel_today_no_news_serves_table(monkeypatch):
    # Effective date IS today: the table serves even with no fresh
    # news — the row is today's rate, not a stale one.
    monkeypatch.setattr(config_mod, "RESEARCH_ENABLED", True)
    monkeypatch.setattr(prices_mod, "_fuel_news_confirm",
                        lambda *a, **k: (False, None, 0))
    res = prices_mod.resolve_price(
        "diesel", "diesel price Pakistan today",
        "Diesel ki price kitni hai?", "ur-Latn")
    assert res["found"] is not None, res
    assert res["found"]["value"] == "Rs 319", res["found"]
    assert res["source"] == "table", res


# ------------------------------------------------------------------
# 3. ANY-PRICE-LIVE
# ------------------------------------------------------------------

def _fresh_hit(answer, snippets, publisher="PSX"):
    """A collect_sources hit: fresh sources dated today, the value
    in two verbatim snippets (verified) plus the generated answer."""
    sources = [{"title": "t", "url": "https://example.com/t",
                "published": TODAY, "publisher": publisher}]
    return (1, "serper", {
        "answer": answer,
        "sources": sources,
        "results": [
            {"content": s, "published_date": TODAY} for s in snippets
        ],
    })


def test_prl_live_price(monkeypatch):
    monkeypatch.setattr(config_mod, "RESEARCH_ENABLED", True)
    cache_mod.RESEARCH_CACHE.clear()
    monkeypatch.setattr(
        search_mod, "collect_sources",
        lambda *a, **k: [_fresh_hit(
            "PRL closed at Rs 79.15 per share today.",
            ["PRL closed at Rs 79.15 per share today on the Pakistan "
             "Stock Exchange.",
             "Pakistan Refinery (PRL) shares traded at Rs 79.15 per "
             "share today."],
            publisher="PSX")])
    out = pipeline_mod.run("PRL ka live price kya hai?", "ur-Latn", [])
    ans = out["answer"]
    assert "79.15" in ans, ans
    assert "16 Dec 2026" in ans, ans
    assert "311" not in ans and "319" not in ans, ans
    assert out.get("quality_check") == "passed", out


def test_psx_symbol_scopes_query_to_psx_pkr(monkeypatch):
    """Live 2026-12-16: "PRL ka live price kya hai?" returned
    "$17.24" — a same-letter US instrument — while PRL on the PSX
    was Rs ~80. A known PSX symbol must scope the search query to
    the PSX quote in PKR, so PSX sources win the vote."""
    det = prices_mod.detect_any_price_question(
        "PRL ka live price kya hai?")
    assert det is not None and det["kind"] == "stock", det
    assert "PSX" in det["query"] and "PKR" in det["query"], det
    assert "Pakistan Refinery" in det["query"], det
    assert det["display"] == "Pakistan Refinery (PRL)", det
    det2 = prices_mod.detect_any_price_question("OGDC ka share price?")
    assert det2 is not None and "PSX" in det2["query"], det2
    # A definition is never a price question, even for a PSX symbol.
    assert prices_mod.detect_any_price_question("PRL kya hai?") is None


def test_prl_query_reaches_search_with_psx_scope(monkeypatch):
    """The PSX-scoped query (not the bare ticker) is what the
    search engine sees — the regression is in the query, so the
    test captures it."""
    monkeypatch.setattr(config_mod, "RESEARCH_ENABLED", True)
    cache_mod.RESEARCH_CACHE.clear()
    seen = {}
    def _collect(subject, *a, **k):
        seen["subject"] = subject
        return [_fresh_hit(
            "Pakistan Refinery (PRL) last traded at Rs 80.03 on the "
            "Pakistan Stock Exchange.",
            ["PRL 80.03 on the Pakistan Stock Exchange today.",
             "Pakistan Refinery shares Rs 80.03."],
            publisher="PSX")]
    monkeypatch.setattr(search_mod, "collect_sources", _collect)
    out = pipeline_mod.run("PRL ka live price kya hai?", "ur-Latn", [])
    ans = out["answer"]
    assert "PSX" in seen.get("subject", "") or "Pakistan Refinery" in seen.get("subject", ""), seen
    assert "80.03" in ans, ans
    assert "$17" not in ans and "17.24" not in ans, ans
    assert out.get("quality_check") == "passed", out


def test_year_specific_question_rejects_other_year_kb_hit(monkeypatch):
    """Live 2026-12-16: "Who won the 2026 Nobel Prize in
    Literature?" matched a Roman Urdu KB entry about Marie
    Curie's 1903/1911 prizes — a year-specific question answered
    with another year's facts, in the wrong language. A KB hit
    whose answer does not mention the asked year is rejected, so
    the question falls through to live research."""
    assert kb_mod.lookup(
        "Who won the 2026 Nobel Prize in Literature?") is None
    # A year the answer DOES mention still matches.
    hit = kb_mod.lookup("Marie Curie ko how many Nobel Prize mile the")
    assert hit is not None, hit
    monkeypatch.setattr(config_mod, "RESEARCH_ENABLED", True)
    cache_mod.RESEARCH_CACHE.clear()
    _evidence = (
        "The 2026 Nobel Prize in Literature was awarded to Canadian "
        "author Anne Carson. Anne Carson won the 2026 Nobel Prize in "
        "Literature.")
    _hit = {
        "origin": "wikipedia",
        "answer": _evidence,
        "evidence": _evidence,
        "title": "Anne Carson",
        "sources": [
            {"title": "Nobel Prize 2026",
             "url": "https://www.nobelprize.org/prizes/literature/2026/",
             "published": TODAY, "publisher": "Nobel Prize"},
            {"title": "Anne Carson",
             "url": "https://en.wikipedia.org/wiki/Anne_Carson",
             "published": TODAY, "publisher": "Wikipedia"},
        ],
    }
    monkeypatch.setattr(
        research_engine_mod, "research_question",
        lambda *a, **k: {"status": "ok", "hit": _hit,
                         "sources": _hit["sources"],
                         "evidence": _evidence,
                         "claim": "Anne Carson",
                         "agreement": "multi", "conflict": None,
                         "freshness": {"newest": TODAY, "stale": False}})
    out = pipeline_mod.run(
        "Who won the 2026 Nobel Prize in Literature?", "en", [])
    ans = out["answer"]
    assert "Anne Carson" in ans, ans
    assert "Marie Curie" not in ans, ans
    assert out.get("quality_check") == "passed", out


def test_research_subject_keeps_category_word():
    """Live 2026-12-16: the research query for "Who won the 2026
    Nobel Prize in Literature?" was "won 2026 nobel prize" — the
    4-token cap cut the category word "literature" while the verb
    "won" occupied a slot, so the engine returned the 2026 PEACE
    Prize winner for a Literature question. Verbs carry no subject
    and are dropped, so the category word survives."""
    assert research_mod.extract_subject(
        "Who won the 2026 Nobel Prize in Literature?") == (
        "2026 nobel prize literature")
    assert research_mod.extract_subject(
        "Who won the 2026 Nobel Peace Prize?") == (
        "2026 nobel peace prize")


def test_learned_entry_cannot_hijack_other_category():
    """Live 2026-12-16: the just-learned 2026 Literature entry
    answered "Who won the 2026 Nobel Peace Prize?" with Anne
    Carson — same tokens except the category word. A KB hit must
    cover EVERY subject word of the question (trigger or answer);
    a missing category word rejects the hit so the question is
    researched instead."""
    kb_mod.add_learned_entry({
        "trigger": "who won the 2026 nobel prize in literature",
        "answer": ("The 2026 Nobel Prize in Literature has been "
                   "awarded to Canadian poet Anne Carson.")})
    try:
        assert kb_mod.lookup(
            "Who won the 2026 Nobel Prize in Literature?") is not None
        assert kb_mod.lookup(
            "Who won the 2026 Nobel Peace Prize?") is None
    finally:
        kb_mod.remove_learned_entry(
            "who won the 2026 nobel prize in literature")


def test_netflix_live_stock_price(monkeypatch):
    monkeypatch.setattr(config_mod, "RESEARCH_ENABLED", True)
    cache_mod.RESEARCH_CACHE.clear()
    monkeypatch.setattr(
        search_mod, "collect_sources",
        lambda *a, **k: [_fresh_hit(
            "Netflix (NFLX) stock price today is $187.50 per share.",
            ["Netflix Inc (NFLX) stock price today $187.50 per share.",
             "NFLX shares are trading at $187.50 per share today."],
            publisher="NASDAQ")])
    out = pipeline_mod.run("Netflix stock price?", "en", [])
    ans = out["answer"]
    assert "187.50" in ans, ans
    assert "16 Dec 2026" in ans, ans
    assert out.get("quality_check") == "passed", out


def test_gold_live_not_stale_table(monkeypatch):
    # The gold table row is as-of 15 Dec (stale today): the answer
    # must be the LIVE quote with today's date, never the stale
    # $3,694 centre.
    monkeypatch.setattr(config_mod, "RESEARCH_ENABLED", True)
    cache_mod.RESEARCH_CACHE.clear()
    monkeypatch.setattr(
        search_mod, "collect_sources",
        lambda *a, **k: [_fresh_hit(
            "Gold price today is $3,710.50 per ounce.",
            ["Gold spot price today $3,710.50 per ounce.",
             "Gold is trading at $3,710.50 per ounce today."],
            publisher="Kitco")])
    out = pipeline_mod.run("Gold price today?", "en", [])
    ans = out["answer"]
    assert "3,710" in ans, ans
    assert "16 Dec 2026" in ans, ans
    assert "3,694" not in ans, ans
    assert out.get("quality_check") == "passed", out


def test_spacex_private_valuation_not_stock_price(monkeypatch):
    monkeypatch.setattr(config_mod, "RESEARCH_ENABLED", True)
    cache_mod.RESEARCH_CACHE.clear()
    monkeypatch.setattr(
        search_mod, "collect_sources",
        lambda *a, **k: [_fresh_hit(
            "SpaceX was valued at $400 billion in its latest round.",
            ["SpaceX's latest valuation is $400 billion, sources said.",
             "Elon Musk's SpaceX is now valued at $400 billion."],
            publisher="Reuters")])
    out = pipeline_mod.run("SpaceX ka stock price kya hai?",
                           "ur-Latn", [])
    ans = out["answer"]
    assert "private" in ans.lower(), ans
    assert "$400 billion" in ans, ans
    assert "16 December 2026" in ans, ans
    assert "per share" not in ans, ans
    assert out.get("quality_check") == "passed", out


def test_twitter_private_no_public_stock(monkeypatch):
    monkeypatch.setattr(config_mod, "RESEARCH_ENABLED", True)
    cache_mod.RESEARCH_CACHE.clear()
    monkeypatch.setattr(
        search_mod, "collect_sources",
        lambda *a, **k: [_fresh_hit(
            "X (formerly Twitter) was last valued at $44 billion.",
            ["X, formerly Twitter, carries a $44 billion valuation.",
             "Twitter, now X, was valued at $44 billion."],
            publisher="Bloomberg")])
    out = pipeline_mod.run("Twitter ka stock price kya hai?", "en", [])
    ans = out["answer"]
    assert "private" in ans.lower(), ans
    assert "$44 billion" in ans, ans
    assert "per share" not in ans, ans
    assert out.get("quality_check") == "passed", out


def test_any_price_no_live_value_is_honest(monkeypatch):
    # No live value at all: the honest limitation, never a guess,
    # never a stale number.
    monkeypatch.setattr(config_mod, "RESEARCH_ENABLED", True)
    cache_mod.RESEARCH_CACHE.clear()
    monkeypatch.setattr(search_mod, "collect_sources",
                        lambda *a, **k: [])
    out = pipeline_mod.run("PRL ka live price kya hai?", "ur-Latn", [])
    ans = out["answer"]
    assert "79" not in ans, ans
    assert "nahi mil saka" in ans or "not" in ans.lower(), ans


# ------------------------------------------------------------------
# 4. World events — today's news, not old text
# ------------------------------------------------------------------

def test_today_news_returns_todays_facts(monkeypatch):
    monkeypatch.setattr(config_mod, "RESEARCH_ENABLED", True)
    monkeypatch.setattr(
        news_mod, "fetch_news",
        lambda *a, **k: ([{
            "title": "Pakistan wins the match today",
            "url": "https://dawn.com/news/1",
            "source": "Dawn",
            "published": TODAY,
        }], None))
    out = pipeline_mod.run("Aaj ki taaza khabar kya hai?",
                           "ur-Latn", [])
    ans = out["answer"]
    # The news renderer translates the headline into Roman Urdu;
    # the fact is today's, dated today — never old KB text.
    assert "Pakistan jeet gaya" in ans, ans
    assert "match today" in ans, ans
    assert "2026-12-16" in ans, ans
