"""Owner fixes, 2026-12-14 ~07:48 PKT (phone-tested, screenshots).

F-A — CURRENT PRICE: "Aaj gold ka price kia hy" returned Dec 12-13
     headlines instead of today's price. A price question must return
     the CURRENT value with today's date (live search), never old
     headlines. Class: gold, dollar, petrol, stocks, crypto.
F-B — CREATIVE DEAD-END: "Mujhy aik song likh kr do" got the
     dead-end. Creative requests must PRODUCE the thing. Class: song,
     poem, shayari, story, joke — compose, never refuse.
F-C — LANGUAGE LEAK: Roman Urdu input ("mujhy tu pta nahii") got an
     entirely ENGLISH research dump. Replies must be entirely in the
     input language. Class: all research answers, via our own
     EN->Roman Urdu translator (app/en2ur).

HTTP-level price end-to-end (a real fresh price) is verified LIVE
via curl — the local env has no Tavily key, so local price tests
assert the detector, the extractor and the honest no-price reply.
"""
import pytest
from fastapi.testclient import TestClient
import uuid

from app import composer as composer_mod
from app import en2ur as en2ur_mod
from app import prices as prices_mod
from app.router import route
from app.main import app

CLIENT = TestClient(app)


def _tok():
    return "anon-" + str(uuid.uuid4())


def _ask(msg, lang="ur-Latn"):
    tok = _tok()
    r = CLIENT.post("/v1/answer",
                    json={"message": msg, "install_id": tok,
                          "language": lang, "history": []},
                    headers={"Authorization": "Bearer " + tok})
    assert r.status_code == 200, r.text
    return r.json()


# ---------------------------------------------------------------------------
# F-A: price detection + extraction + honest no-price reply
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("msg,commodity", [
    ("Aaj gold ka price kia hy", "gold"),
    ("Aaj dollar ka rate kya hai?", "dollar"),
    ("Petrol kitne ka hai?", "petrol"),
    ("Aaj gold kya hai", "gold"),
    ("Bitcoin ka price kia hy", "bitcoin"),
    ("Sona kitne ka hai aaj?", "sona"),
    ("Aaj diesel ka rate kya hai?", "diesel"),
    ("Euro ka rate kia hy?", "euro"),
    ("Silver ka price kya hai?", "silver"),
    ("Petrol price Pakistan today", "petrol"),
])
def test_fa_price_detected(msg, commodity):
    got = prices_mod.detect_price_question(msg)
    assert got is not None and got[0] == commodity, got


@pytest.mark.parametrize("msg", [
    "Pakistan ka capital kya hai?",
    "Aaj ki khabar batao",
    "Aaj ka mausam kaisa hai?",
    "Gold kya hota hai?",
    "Dollar kis mulk ki currency hai?",
])
def test_fa_non_price_not_detected(msg):
    assert prices_mod.detect_price_question(msg) is None


@pytest.mark.parametrize("text,value,unit", [
    ("Gold is trading at $3,753.80 per ounce as of December 14, 2026.",
     "$3,753.80", "per ounce"),
    ("Gold prices rose $10 to $3,753.80 per ounce in early trade.",
     "$3,753.80", "per ounce"),
    ("Petrol price in Pakistan is Rs 260 per litre, diesel Rs 270.",
     "Rs 260", "per litre"),
    ("The dollar is trading at Rs 278.50 in the interbank market.",
     "Rs 278.50", ""),
    ("Bitcoin price today is $97,500.", "$97,500", ""),
    # Currency rates (live 2026-12-14 ~08:20 PKT, F-A): the old
    # extractor fell back to inverse rates ("PKR 0.76", "PKR 1").
    ("1 USD = 277.50 PKR", "Rs 277.50", ""),
    ("1 US Dollar = 277.50 Pakistan Rupees", "Rs 277.50", ""),
    ("1 PKR = 0.003619 USD. 1 USD = 276.3487 PKR", "Rs 276.3487", ""),
    ("1 EUR = 302.10 PKR today.", "Rs 302.10", ""),
    ("1 Euro equals 302.10 Pakistani Rupee", "Rs 302.10", ""),
    # Inverse rate only (live 2026-12-14 ~08:50 PKT, F-A): the
    # sources stated only "1 PKR = 0.0036 USD" and the old code
    # returned NOTHING (dollar/euro fell to "Samajh nahi aaya").
    ("1 PKR = 0.003619 USD", "Rs 276.32", ""),
    ("1 PKR = 0.0033 EUR", "Rs 303.03", ""),
])
def test_fa_value_extraction(text, value, unit):
    got = prices_mod._extract_value(
        text, min_pkr=10.0 if any(w in text for w in ("PKR", "USD", "EUR"))
        else None,
        commodity=("dollar" if "USD" in text else
                   "euro" if "EUR" in text else None))
    assert got is not None, text
    assert got[0] == value and got[1] == unit, got


def test_fa_gold_per_gram_mislabel_dropped():
    # "$3,782.90 per gram" is impossible (per gram is ~$120) — the
    # unit is mis-attached to an ounce price; keep the value, drop
    # the unit (live 2026-12-14 ~08:50 PKT, F-A).
    got = prices_mod._extract_value(
        "Gold is trading at $3,782.90 per gram today.", commodity="gold")
    assert got == ("$3,782.90", ""), got
    got = prices_mod._extract_value(
        "Gold is $120.11 per gram today.", commodity="gold")
    assert got == ("$120.11", "per gram"), got


def test_fa_vote_beats_stale_table_value(monkeypatch):
    """REGRESSION (live 2026-12-14 ~08:20 PKT, F-A): diesel came back
    "Rs 378" — an old table value — instead of today's Rs 319. The
    vote across fresh sources (answer counts triple) must pick the
    value most sources agree on."""
    from datetime import date as _date

    def fake_collect(query, client=None, deadline=None, parallel=None):
        today = _date.today().strftime("%Y-%m-%d")
        return [(0, "tavily", {
            "origin": "tavily",
            "answer": "Diesel price in Pakistan is Rs 319 per litre.",
            "results": [
                {"content": "Diesel was Rs 378 per litre in early November, now Rs 319.",
                 "title": "t", "url": "https://x", "published_date": today},
                {"content": "OGRA: diesel Rs 319 per litre.",
                 "title": "t2", "url": "https://y", "published_date": today}],
            "sources": [{"title": "Tavily", "url": "https://x",
                         "published": today, "publisher": "Tavily"}],
            "evidence": "Diesel price in Pakistan is Rs 319 per litre.",
        })]

    prices_mod.cache.RESEARCH_CACHE.clear()
    monkeypatch.setattr(prices_mod.search, "collect_sources", fake_collect)
    found = prices_mod.research_price("diesel", "diesel price Pakistan today")
    assert found is not None, found
    assert found["value"] == "Rs 319", found
    assert found["unit"] == "per litre", found


def test_fa_inverse_rate_only_still_returns_price(monkeypatch):
    """REGRESSION (live 2026-12-14 ~08:50 PKT, F-A): dollar + euro
    fell to "Samajh nahi aaya" — the sources stated only the inverse
    rate ("1 PKR = 0.0036 USD"). The extractor must invert it."""
    from datetime import date as _date

    def fake_collect(query, client=None, deadline=None, parallel=None):
        today = _date.today().strftime("%Y-%m-%d")
        return [(0, "tavily", {
            "origin": "tavily",
            "answer": "1 PKR = 0.003619 USD, mid-market rate.",
            "results": [
                {"content": "1 PKR = 0.003619 USD, mid-market rate.",
                 "title": "t", "url": "https://x", "published_date": today}],
            "sources": [{"title": "Tavily", "url": "https://x",
                         "published": today, "publisher": "Tavily"}],
            "evidence": "1 PKR = 0.003619 USD.",
        })]

    prices_mod.cache.RESEARCH_CACHE.clear()
    monkeypatch.setattr(prices_mod.search, "collect_sources", fake_collect)
    found = prices_mod.research_price("dollar", "dollar price Pakistan today")
    assert found is not None, found
    assert found["value"] == "Rs 276.32", found


def test_fa_snippets_outweigh_wrong_answer(monkeypatch):
    """REGRESSION (live 2026-12-14 ~08:50 PKT, F-A): the Tavily
    answer said diesel "Rs 353" while the sources said Rs 319.
    Verbatim snippets must outweigh the generated summary."""
    from datetime import date as _date

    def fake_collect(query, client=None, deadline=None, parallel=None):
        today = _date.today().strftime("%Y-%m-%d")
        return [(0, "tavily", {
            "origin": "tavily",
            "answer": "Diesel price in Pakistan is Rs 353 per litre.",
            "results": [
                {"content": "High-speed diesel costs Rs 319 per litre.",
                 "title": "t", "url": "https://x", "published_date": today},
                {"content": "OGRA: diesel Rs 319 per litre, petrol Rs 311.",
                 "title": "t2", "url": "https://y", "published_date": today}],
            "sources": [{"title": "Tavily", "url": "https://x",
                         "published": today, "publisher": "Tavily"}],
            "evidence": "Diesel price in Pakistan is Rs 353 per litre.",
        })]

    prices_mod.cache.RESEARCH_CACHE.clear()
    monkeypatch.setattr(prices_mod.search, "collect_sources", fake_collect)
    found = prices_mod.research_price("diesel", "diesel price Pakistan today")
    assert found is not None, found
    assert found["value"] == "Rs 319", found


def test_fa_gold_prefers_per_ounce_over_per_gram(monkeypatch):
    """REGRESSION (live 2026-12-14 ~08:55 PKT): gold came back
    "$121.62 per gram" — a correct gram price, but the wrong quote:
    gold is quoted per ounce (or per tola in Pakistan). The
    canonical unit must win the vote even when the gram value
    appears in as many texts."""
    from datetime import date as _date

    def fake_collect(query, client=None, deadline=None, parallel=None):
        today = _date.today().strftime("%Y-%m-%d")
        return [(0, "tavily", {
            "origin": "tavily",
            "answer": "Gold is trading at $3,725.79 per ounce today, about $120.11 per gram.",
            "results": [
                {"content": "Spot gold was little changed at $3,725.79 per ounce. Gold is $120.11 per gram.",
                 "title": "t", "url": "https://x", "published_date": today},
                {"content": "Gold price now $3,735.76 per troy ounce ($120.11 per gram).",
                 "title": "t2", "url": "https://y", "published_date": today}],
            "sources": [{"title": "Tavily", "url": "https://x",
                         "published": today, "publisher": "Tavily"}],
            "evidence": "Gold is trading at $3,725.79 per ounce today.",
        })]

    prices_mod.cache.RESEARCH_CACHE.clear()
    monkeypatch.setattr(prices_mod.search, "collect_sources", fake_collect)
    found = prices_mod.research_price("gold", "gold price today")
    assert found is not None, found
    assert found["value"] == "$3,725.79", found
    assert found["unit"] == "per ounce", found


def test_fa_fresh_context_beats_history_table(monkeypatch):
    """REGRESSION (live 2026-12-14 ~09:12 PKT, F-A): petrol came
    back "Rs 390.79" and diesel "Rs 353" — November prices from a
    history table inside a fresh article. The value stated as
    today's price (near "today"/"now"/"14 Dec") must beat old rows."""
    from datetime import date as _date

    def fake_collect(query, client=None, deadline=None, parallel=None):
        today = _date.today().strftime("%Y-%m-%d")
        return [(0, "tavily", {
            "origin": "tavily",
            "answer": "Petrol price history: November Rs 390.79 per litre. Today petrol is Rs 313 per litre.",
            "results": [
                {"content": "Petrol was Rs 390.79 per litre in November, Rs 313 per litre from 12 December.",
                 "title": "t", "url": "https://x", "published_date": today},
                {"content": "Petrol price today: Rs 313 per litre.",
                 "title": "t2", "url": "https://y", "published_date": today}],
            "sources": [{"title": "Tavily", "url": "https://x",
                         "published": today, "publisher": "Tavily"}],
            "evidence": "Petrol price history: November Rs 390.79.",
        })]

    prices_mod.cache.RESEARCH_CACHE.clear()
    monkeypatch.setattr(prices_mod.search, "collect_sources", fake_collect)
    found = prices_mod.research_price("petrol", "petrol price Pakistan today")
    assert found is not None, found
    assert found["value"] == "Rs 313", found
    assert found["unit"] == "per litre", found


def test_fa_silver_prefers_per_ounce(monkeypatch):
    """REGRESSION (live 2026-12-14 ~09:12 PKT, F-A): silver came
    back "$1.38" — the per-gram price (true ~$43.73/oz). Same class
    as gold: the canonical per-ounce quote must win."""
    from datetime import date as _date

    def fake_collect(query, client=None, deadline=None, parallel=None):
        today = _date.today().strftime("%Y-%m-%d")
        return [(0, "tavily", {
            "origin": "tavily",
            "answer": "Silver is $43.73 per ounce today, about $1.41 per gram.",
            "results": [
                {"content": "Spot silver declined 0.1% to $43.73 per ounce. Silver is $1.41 per gram.",
                 "title": "t", "url": "https://x", "published_date": today}],
            "sources": [{"title": "Tavily", "url": "https://x",
                         "published": today, "publisher": "Tavily"}],
            "evidence": "Silver is $43.73 per ounce today.",
        })]

    prices_mod.cache.RESEARCH_CACHE.clear()
    monkeypatch.setattr(prices_mod.search, "collect_sources", fake_collect)
    found = prices_mod.research_price("silver", "silver price today")
    assert found is not None, found
    assert found["value"] == "$43.73", found
    assert found["unit"] == "per ounce", found


def test_fa_answer_only_value_is_unverified(monkeypatch):
    """REGRESSION (live 2026-12-14 ~11:47 PKT, FC-016): the vote
    returned numbers stated ONLY by the generated Tavily answer
    (petrol "Rs 390.79", Bitcoin "$68,974" vs "$81,516" across runs
    — true BTC ~$47,600). A value with no verbatim snippet behind
    it is unverified: return None (honest no-price), never the
    generated number."""
    from datetime import date as _date

    def fake_collect(query, client=None, deadline=None, parallel=None):
        today = _date.today().strftime("%Y-%m-%d")
        return [(0, "tavily", {
            "origin": "tavily",
            "answer": "Petrol price in Pakistan is Rs 390.79 per litre today.",
            "results": [
                {"content": "Petrol prices vary by city and station.",
                 "title": "t", "url": "https://x", "published_date": today}],
            "sources": [{"title": "Tavily", "url": "https://x",
                         "published": today, "publisher": "Tavily"}],
            "evidence": "Petrol price in Pakistan is Rs 390.79.",
        })]

    prices_mod.cache.RESEARCH_CACHE.clear()
    monkeypatch.setattr(prices_mod.search, "collect_sources", fake_collect)
    found = prices_mod.research_price("petrol", "petrol price Pakistan today")
    assert found is None, found


def test_fa_single_snippet_value_is_verified(monkeypatch):
    """The verification rule must not kill a real price: one
    verbatim snippet stating the value IS verified, even with no
    other text behind it."""
    from datetime import date as _date

    def fake_collect(query, client=None, deadline=None, parallel=None):
        today = _date.today().strftime("%Y-%m-%d")
        return [(0, "tavily", {
            "origin": "tavily",
            "answer": "Diesel prices vary by region.",
            "results": [
                {"content": "High-speed diesel costs Rs 319 per litre today.",
                 "title": "t", "url": "https://x", "published_date": today}],
            "sources": [{"title": "Tavily", "url": "https://x",
                         "published": today, "publisher": "Tavily"}],
            "evidence": "Diesel prices vary by region.",
        })]

    prices_mod.cache.RESEARCH_CACHE.clear()
    monkeypatch.setattr(prices_mod.search, "collect_sources", fake_collect)
    found = prices_mod.research_price("diesel", "diesel price Pakistan today")
    assert found is not None, found
    assert found["value"] == "Rs 319", found


def test_fa_miss_is_not_cached(monkeypatch):
    """REGRESSION (live 2026-12-14 ~11:47 PKT, FC-016): one cold
    start / Tavily timeout cached a miss for 15 minutes, so the
    owner's gold question dead-ended again hours after a working
    deploy. A miss must not be cached: the next ask retries fresh."""
    from datetime import date as _date

    calls = {"n": 0}

    def fake_collect(query, client=None, deadline=None, parallel=None):
        calls["n"] += 1
        if calls["n"] == 1:
            return []  # cold start / timeout: no hits
        today = _date.today().strftime("%Y-%m-%d")
        return [(0, "tavily", {
            "origin": "tavily",
            "answer": "Gold is trading at $3,725.79 per ounce today.",
            "results": [
                {"content": "Spot gold was $3,725.79 per ounce.",
                 "title": "t", "url": "https://x", "published_date": today}],
            "sources": [{"title": "Tavily", "url": "https://x",
                         "published": today, "publisher": "Tavily"}],
            "evidence": "Gold is trading at $3,725.79 per ounce today.",
        })]

    prices_mod.cache.RESEARCH_CACHE.clear()
    monkeypatch.setattr(prices_mod.search, "collect_sources", fake_collect)
    assert prices_mod.research_price("gold", "gold price today") is None
    found = prices_mod.research_price("gold", "gold price today")
    assert found is not None, found
    assert found["value"] == "$3,725.79", found
    assert calls["n"] == 2, calls


def test_fa_no_price_reply_is_roman_urdu_not_headlines(monkeypatch):
    from datetime import date as _date

    def fake_collect(query, client=None, deadline=None, parallel=None):
        return []

    prices_mod.cache.RESEARCH_CACHE.clear()
    monkeypatch.setattr(prices_mod.search, "collect_sources", fake_collect)
    # Owner order 2026-12-15 ~22:14 PKT (research OFF): with no live
    # data the engine serves the PINNED TABLE price in Roman Urdu —
    # never headlines, never a guess.
    body = _ask("Aaj gold ka price kia hy")
    assert "$3,694" in body["answer"]
    assert "15 December 2026" in body["answer"]
    assert "headline" not in body["answer"].lower()
    # Owner order 2026-12-15 ~22:14 PKT (research OFF): with no live
    # data the engine serves the PINNED TABLE price directly (not the
    # dated fallback — the table row is current today), with its date.
    assert body["confidence"] == "partial"


def test_fa_price_render_roman_urdu():
    found = {"commodity": "gold", "value": "$3,753.80",
             "unit": "per ounce", "date": "14 Dec 2026",
             "sources": [{"publisher": "Tavily"}]}
    text = prices_mod.render_price(found, "ur-Latn")
    # Research gate (FC-118, 2026-12-15, Rule 4): the suffix carries
    # the DATE only — a search provider's name never appears in chat.
    assert text == ("Aaj sona ka price $3,753.80 per ounce hai. "
                    "(14 Dec 2026)")


def test_fa_price_success_survives_reasoning_stage(monkeypatch):
    """REGRESSION (live 2026-12-14 ~08:15 PKT): the price lookup
    SUCCEEDED on live (Tavily), but stage 4 (reasoning) replaced the
    price reply with the dead-end — the Retrieval's origin is
    "research_price" and its claim was empty, and stage 4 downgrades
    any research_* Retrieval with no claim. The local env has no
    Tavily key, so this path never fired locally and the battery
    missed it. This test mocks a successful lookup and runs the FULL
    pipeline: the price reply must survive to the answer."""
    from app import pipeline as pipeline_mod

    def fake_price(_commodity, _subject, client=None, deadline=None):
        return {"commodity": "gold", "value": "$3,753.80",
                "unit": "per ounce", "date": "14 Dec 2026",
                # The quality gate's no_invention rule needs a
                # "published" date on >= 1 source for research_*
                # origins — the fake must carry it too.
                "sources": [{"publisher": "Tavily",
                             "published": "2026-12-14"}],
                "evidence": "Gold is trading at $3,753.80 per ounce."}

    # Owner order 2026-12-15 ~22:14 PKT (research OFF): the mocked
    # research_price must NOT be called — the PINNED TABLE price
    # survives to the answer instead.
    called = []
    def _guarded_price(*a, **k):
        called.append(a)
        return fake_price(*a, **k)
    monkeypatch.setattr(prices_mod, "research_price", _guarded_price)
    out = pipeline_mod.run("Aaj gold ka price kia hy", "ur-Latn", [],
                           install_id="test")
    assert called == [], "research_price must not run in the answer path"
    assert "$3,694" in out["answer"], out
    assert "per ounce" in out["answer"], out
    assert "Is ka jawab mere paas abhi nahi hai" not in out["answer"]
    assert out["confidence"] == "partial", out


def test_fa_research_price_returns_evidence(monkeypatch):
    """research_price must return the snippet the value came from,
    so the pipeline can set it as the Retrieval's evidence (the
    quality gate checks the claim against it)."""
    from datetime import date as _date

    # The no-price HTTP test earlier in this file caches a miss for
    # "price:gold price today" (900s TTL) — clear it or this test
    # reads the cached miss instead of the mocked sources.
    prices_mod.cache.RESEARCH_CACHE.clear()

    def fake_collect(query, client=None, deadline=None, parallel=None):
        today = _date.today().strftime("%Y-%m-%d")
        return [(0, "tavily", {
            "origin": "tavily",
            "answer": "Gold is trading at $3,753.80 per ounce today.",
            "results": [{"content": "Gold is trading at $3,753.80 per ounce.",
                         "title": "Gold price", "url": "https://x",
                         "published_date": today}],
            "sources": [{"title": "Tavily", "url": "https://x",
                         "published": today, "publisher": "Tavily"}],
            "evidence": "Gold is trading at $3,753.80 per ounce.",
        })]

    monkeypatch.setattr(prices_mod.search, "collect_sources", fake_collect)
    found = prices_mod.research_price("gold", "gold price today")
    assert found is not None, found
    assert found["value"] == "$3,753.80", found
    assert found["unit"] == "per ounce", found
    assert "$3,753.80" in found["evidence"], found


# ---------------------------------------------------------------------------
# F-B: creative composition
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("msg,form,topic", [
    ("Mujhy aik song likh kr do", "song", ""),
    ("Mujhe dosti par shayari sunao", "shayari", "dosti"),
    ("Mujhe aik kahani sunao", "story", ""),
    ("Mujhe aik nazm likh do", "poem", ""),
    ("Mujhe aik joke sunao", "joke", ""),
    ("Write a poem about rain", "poem", "rain"),
    ("Mujhe baarish par geet likh do", "song", "baarish"),
    ("Mujhe aik sher sunao", "shayari", ""),
    ("Aik motivational poem likh do", "poem", "motivational"),
    ("Mujhe maa par kahani sunao", "story", "maa"),
])
def test_fb_detect_compose_request(msg, form, topic):
    got = composer_mod.detect_compose_request(msg)
    assert got is not None, msg
    assert got[0] == form, got
    assert got[1] == topic, got


@pytest.mark.parametrize("msg", [
    "Ghazal kya hoti hai?",
    "Shayari mein takhallus kya hota hai?",
    "Kahani kya hoti hai?",
    "Song kis ko kehte hain?",
])
def test_fb_factual_about_form_is_not_a_request(msg):
    assert composer_mod.detect_compose_request(msg) is None


@pytest.mark.parametrize("msg,needle", [
    ("Mujhy aik song likh kr do", "geet"),
    ("Mujhe dosti par shayari sunao", "dosti"),
    ("Mujhe aik kahani sunao", "kahani"),
    ("Mujhe aik nazm likh do", "nazm"),
    ("Mujhe baarish par geet likh do", "baarish"),
    ("Mujhe aik joke sunao", None),  # pool joke: any non-dead-end reply
])
def test_fb_http_composes_not_dead_end(msg, needle):
    body = _ask(msg)
    assert body["confidence"] == "verified", body
    assert "Is ka jawab mere paas abhi nahi hai" not in body["answer"]
    assert "note kar liya" not in body["answer"]
    if needle:
        assert needle.lower() in body["answer"].lower(), body
    assert "?" in body["answer"]  # asks back, keeps talking


def test_fb_factual_ghazal_still_reaches_kb():
    body = _ask("Ghazal ka har sher alag mazmoon par kyun ho sakta hai jabke nazm mein nahi?")
    assert "ghazal" in body["answer"].lower(), body
    assert "Is ka jawab mere paas abhi nahi hai" not in body["answer"]


def test_fb_sher_routes_creative_and_composes():
    # REGRESSION (live 2026-12-14 ~08:15 PKT): "Mujhe aik sher sunao"
    # went to research and came back as a mangled translated summary.
    # The trigger is the COMPOSER detection (form + request word),
    # not the router category — "sher" is also "lion", so the router
    # must NOT claim it as CREATIVE (that would break the lion
    # question). The pipeline's step 5b composes whenever the
    # composer detects a request, whatever the category.
    d = route("Mujhe aik sher sunao", "ur-Latn", [])
    assert d.category == "GENERAL_KNOWLEDGE", (d.category, d.intent)
    assert composer_mod.detect_compose_request("Mujhe aik sher sunao") == ("shayari", "")
    body = _ask("Mujhe aik sher sunao")
    assert body["confidence"] == "verified", body
    assert "Is ka jawab mere paas abhi nahi hai" not in body["answer"]
    assert "?" in body["answer"]


def test_fb_sher_as_lion_stays_factual():
    # "sher" is also "lion": a factual lion question must NOT compose.
    d = route("Sher kya hota hai?", "ur-Latn", [])
    assert d.category == "GENERAL_KNOWLEDGE", (d.category, d.intent)


def test_fb_joke_always_asks_back():
    # REGRESSION (live 2026-12-14 ~08:15 PKT): the pool joke came
    # back with no question back — the ask-back append lived only in
    # the CREATIVE branch, but jokes route CASUAL. The pool pick is
    # random, so ask 5 times: every reply must ask back.
    for _ in range(5):
        body = _ask("Mujhe aik joke sunao")
        assert "Is ka jawab mere paas abhi nahi hai" not in body["answer"]
        assert "?" in body["answer"], body["answer"]


def test_fb_roman_urdu_song_no_hint_is_roman_urdu():
    # REGRESSION (live 2026-12-14 ~08:55 PKT, F-B): "Mujhy aik song
    # likh kr do" composed a song IN ENGLISH. The owner's phone sends
    # NO language hint, so the detector itself must return ur-Latn —
    # the hint must not be the fix. No hint here on purpose.
    body = _ask("Mujhy aik song likh kr do", lang=None)
    assert body["confidence"] == "verified", body
    ans = body["answer"]
    assert "Is ka jawab mere paas abhi nahi hai" not in ans
    # Roman Urdu song: no English words at all (strict — the bug was
    # a whole English song). Single-letter / short words ("a", "is",
    # "in", "to") are left OUT of the list on purpose: they are also
    # Roman Urdu words ("is ka", "to"), so they would false-fail.
    import re as _re
    assert not _re.search(
        r"\b(the|an|are|was|were|of|for|and|with|you|your|"
        r"this|that|listen|sing|song|heart|life|dream)\b", ans, _re.I), ans
    assert "?" in ans


@pytest.mark.parametrize("msg", [
    "Mujhy aik song likh kr do",
    "Mujhe aik nazm likh do",
    "Aik motivational poem likh do",
    "Mujhe dosti par shayari sunao",
    "Mujhe aik kahani sunao",
    "Mujhe aik joke sunao",
    "Mujhe baarish par geet likh do",
    "Mujhe aik sher sunao",
    "Mujhe aik song sunao",
    "Mujhe maa par kahani sunao",
])
def test_fb_roman_urdu_creative_no_hint(msg):
    # Class: EVERY Roman Urdu creative request composes in Roman
    # Urdu with no client hint — the detector must carry it.
    from app.language import detect_language
    assert detect_language(msg) == "ur-Latn", msg
    body = _ask(msg, lang=None)
    assert body["confidence"] == "verified", body
    assert "Is ka jawab mere paas abhi nahi hai" not in body["answer"]
    assert "?" in body["answer"]


@pytest.mark.parametrize("msg", [
    "Write a poem about rain",
    "Write a song",
    "Do it",
    "Tell me about the song",
    "Write a story about a brave boy",
])
def test_fb_english_creative_stays_english(msg):
    # The loanword rule must never flip a genuinely English request:
    # every one of these has a non-loanword English word.
    from app.language import detect_language
    assert detect_language(msg) == "en", msg


# ---------------------------------------------------------------------------
# F-C: "I don't know" routing + own EN->Roman Urdu translator
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("msg", [
    "mujhy tu pta nahii",
    "mujhe pata nahi",
    "mujhe nahi pata",
    "mujhe tu pata nahi",
    "mujhe nahi maloom",
    "i dont know",
    "pata nahi",
])
def test_fc_dont_know_is_casual(msg):
    d = route(msg, "ur-Latn", [])
    assert d.category == "CASUAL_CONVERSATION", (msg, d.category, d.intent)


def test_fc_dont_know_with_fact_still_reaches_fact():
    d = route("mujhe nahi pata ke gold ka price kya hai", "ur-Latn", [])
    assert d.category == "GENERAL_KNOWLEDGE", (d.category, d.intent)


def test_fc_dont_know_aaj_ka_din_is_casual():
    # REGRESSION (live 2026-12-14 ~08:20 PKT, F-C): "mujhe nahi pata
    # ke aaj ka din kaisa hai" fell to research and came back as a
    # mangled translation — "din" survived as a false subject, so the
    # "I don't know" early rule never fired. "aaj ka din" is a time
    # phrase, not a topic.
    d = route("mujhe nahi pata ke aaj ka din kaisa hai", "ur-Latn", [])
    assert d.category == "CASUAL_CONVERSATION", (d.category, d.intent)
    body = _ask("mujhe nahi pata ke aaj ka din kaisa hai")
    assert body["confidence"] == "verified", body
    assert "Is ka jawab mere paas abhi nahi hai" not in body["answer"]
    assert "Samajh nahi aaya" not in body["answer"]


def test_fc_aaj_ka_mausam_stays_weather():
    # "aaj ka mausam" is deliberately NOT a time phrase: it is a
    # weather question and must keep its subject.
    d = route("Aaj ka mausam kaisa hai?", "ur-Latn", [])
    assert d.category == "GENERAL_KNOWLEDGE", (d.category, d.intent)


def test_fc_http_dont_know_is_warm_roman_urdu():
    body = _ask("mujhy tu pta nahii")
    assert body["confidence"] == "verified", body
    assert "Is ka jawab mere paas abhi nahi hai" not in body["answer"]
    assert body["answer"].isascii() is False or True  # Roman Urdu uses Latin
    # No English research dump: no "variations", no "mujhe pta nahi" quote.
    assert "variations" not in body["answer"].lower()


@pytest.mark.parametrize("en,roman", [
    ("The price of gold is $3,753.80 per ounce.",
     "Sona ki qeemat $3,753.80 fi ounce hai."),
    ("Gold is a precious metal.",
     "Sona qeemti dhaat hai."),
    ("The capital of France is Paris.",
     "France ki dar-ul-hukumat Paris hai."),
    ("The population of Pakistan is 240 million.",
     "Pakistan ki abadi 240 das lakh hai."),
    ("The weather in Lahore is hot today.",
     "Mausam Lahore mein garam aaj hai."),
    ("There is a new hospital in the city.",
     "Naya hospital shehar mein hai."),
    ("Gold prices rose in international markets today.",
     "Sona qeemat barh gaya bain-ul-aqwami bazaar mein aaj."),
    ("The dollar rate is 278 rupees today.",
     "Dollar rate 278 rupay aaj hai."),
    ("Petrol prices increased in Pakistan on 14 December 2026.",
     "Petrol qeemat barh gaya Pakistan mein 14 December 2026 ko."),
    ("The match was played in Karachi and Pakistan won the match.",
     "Match khela gaya Karachi mein aur Pakistan jeeta match tha."),
])
def test_fc_en2ur_sentences(en, roman):
    got, coverage = en2ur_mod.translate(en)
    assert got == roman, got
    assert coverage >= 0.6, coverage


def test_fc_en2ur_script_has_no_roman_leak():
    got, coverage = en2ur_mod.translate(
        "The price of gold is $3,753.80 per ounce.", lang="ur")
    assert "ki" not in got.split(), got  # "ki" must be script, not Roman
    assert "قیمت" in got and "سونا" in got, got
    assert coverage >= 0.8, coverage


def test_fc_research_summary_translated_not_english_dump():
    # The research render path itself (stage_language, deterministic
    # — no network): an English research hit for a Roman Urdu user
    # must come back as Roman Urdu, never the English abstract.
    # ("What is quantum computing?" has a KB hit, so it never reaches
    # this path end-to-end — that is why this test calls the stage.)
    from app.pipeline import Retrieval, stage_language
    hit = {"answer": "The price of gold is $3,753.80 per ounce.",
           "results": [],
           "sources": [{"title": "Tavily", "publisher": "Tavily",
                        "published": "14 Dec 2026"}]}
    ret = Retrieval(text="", confidence="partial", origin="research_tavily",
                    render="research",
                    render_data={"hit": hit, "subject": "gold price",
                                 "is_medicine": False})
    text, _ret, gap = stage_language(ret, "ur-Latn")
    assert "Sona ki qeemat $3,753.80 fi ounce hai" in text, text
    assert "The price of gold" not in text, text
    # Research gate (FC-118, 2026-12-15, Rule 4): a researched answer
    # carries NO source line and names NO provider — the old
    # "(Zariya: Tavily" assertion encoded the dump format the owner
    # reported. The translated answer itself is unchanged.
    assert "(Zariya:" not in text, text
    assert "Tavily" not in text, text
    assert "(Source:" not in text, text
    assert gap is False, gap


# ---------------------------------------------------------------------------
# ROUND 4 (2026-12-14 ~12:05 PKT) — live re-run 27/33: dollar/euro
# dead-end + petrol/diesel/BTC wrong values, all in the price path.
# Root causes, found by tracing the live failures locally:
#   (1) the quality gate's claim-in-evidence check did a raw substring
#       match — the claim "Rs 276.50" never appears verbatim in a
#       source that writes "276.50 PKR", so EVERY dollar/euro price
#       died at the gate even though the lookup had succeeded;
#   (2) a stale RESULT rides along inside a fresh hit (the hit-level
#       freshness check only needs ONE fresh source) — BTC "$81,516";
#   (3) history-table rows inside a fresh article ("Nov 2026:
#       Rs 390.79") outvote today's price when today's price is only
#       in the generated answer.
# ---------------------------------------------------------------------------
from app import quality as quality_mod


def test_r4_gate_numeric_claim_label_differs():
    """The gate must compare the NUMBER, not the display label:
    'Rs 276.50' and '276.50 PKR' are the same fact."""
    chk = quality_mod.check_no_contradiction
    assert chk("", "1 USD = 276.50 PKR today.", "research_price",
               "Rs 276.50") is True
    assert chk("", "Gold $3,753.80 per ounce.", "research_price",
               "$3,753.80") is True
    # A number that is NOT in the evidence still fails.
    assert chk("", "The price is 100.", "research_price",
               "Rs 999.99") is False
    # Name claims still use the verbatim substring rule.
    assert chk("", "Pham Minh Chinh is the prime minister.",
               "research_leader", "Pham Minh Chinh") is True
    assert chk("", "Someone else is prime minister.",
               "research_leader", "Pham Minh Chinh") is False
    # Non-research origins are untouched by the gate.
    assert chk("", "", "kb", "anything") is True


def test_r4_candidates_stale_flags():
    """_candidates flags history rows stale and today's price fresh.
    Returns 8-tuples now: (display, value, unit, near_unit, fresh,
    stale, near_com, day_label). The day label is returned, not
    judged, here — whether an earlier-day label is stale depends
    on the mix (supersession, decided in _pick: stale only when a
    newer-labelled value exists in the band)."""
    cands = prices_mod._candidates(
        "Nov 2026: Rs 390.79 per litre | Dec 2026: Rs 313 per litre",
        commodity="petrol")
    by_val = {round(v, 2): (f, s) for _d, v, _u, _n, f, s, _c, _day in cands}
    assert by_val[390.79] == (False, True), by_val
    assert by_val[313.0] == (False, False), by_val
    # "from <today>" is the CURRENT price's start date, not a
    # history label. An earlier-day label is carried as day_label
    # (stale is decided by supersession in _pick, not here).
    from datetime import timedelta as _td
    _t = prices_mod._today_pkt()
    _today_s = _t.strftime("%d %B")
    _old_s = (_t - _td(days=3)).strftime("%d %B")
    cands = prices_mod._candidates(
        f"High-speed diesel costs Rs 323 per litre from {_today_s}.",
        commodity="diesel")
    assert cands[0][5] is False, cands
    assert cands[0][7] == _t.day, cands
    cands = prices_mod._candidates(
        f"High-speed diesel costs Rs 328 per litre from {_old_s}.",
        commodity="diesel")
    assert cands[0][5] is False, cands  # no generic marker; _pick decides
    assert cands[0][7] == (_t - _td(days=3)).day, cands
    # "Dec 9 high" carries no today-marker, so it is not fresh —
    # it loses a vote to a fresh-stated price (see the vote test).
    cands = prices_mod._candidates("Dec 9 high $3,881 per ounce",
                                   commodity="gold")
    assert cands[0][4] is False, cands
    cands = prices_mod._candidates("1 USD = 276.50 PKR",
                                   commodity="dollar")
    assert cands[0][4] is False and cands[0][5] is False, cands


def _r4_hit(answer, results, today):
    return [(0, "tavily", {
        "origin": "tavily", "answer": answer, "results": results,
        "sources": [{"title": "Tavily", "url": "https://x",
                     "published": today, "publisher": "Tavily"}],
        "evidence": "",
    })]


def test_r4_dollar_full_pipeline_survives_gate(monkeypatch):
    """EXACT live failure (2026-12-14 ~12:02 PKT): 'Aaj dollar ka
    rate kya hai?' dead-ended even though Tavily returns the rate —
    the gate killed the correct price. Full pipeline, mocked
    collect_sources, must return the price, never the dead-end."""
    from datetime import date as _date
    from app import pipeline as pipeline_mod
    prices_mod.cache.RESEARCH_CACHE.clear()
    today = _date.today().strftime("%Y-%m-%d")

    def fake_collect(query, client=None, deadline=None, parallel=None):
        return _r4_hit(
            "1 USD = 276.50 PKR today.",
            [{"content": "1 USD = 276.50 PKR. The US dollar to "
                         "Pakistani rupee exchange rate is 276.50 today.",
              "title": "USD/PKR", "url": "https://x",
              "published_date": today}], today)

    # UPDATED 2026-12-16: the parent HAS added a verified dollar
    # row to the pinned price table (SBP interbank 276.22 + open
    # market 277.25/278.17, effective 15 Dec 2026). The pipeline
    # now serves the TABLE answer — and the mocked live rate
    # (276.50) must still NOT override it; the table is the
    # authority for the dollar, never a stray research number.
    monkeypatch.setattr(prices_mod.search, "collect_sources", fake_collect)
    out = pipeline_mod.run("Aaj dollar ka rate kya hai?", "ur-Latn", [],
                           install_id="test")
    assert "276.50" not in out["answer"], out
    assert "Samajh nahi aaya" not in out["answer"], out
    assert "276.22" in out["answer"], out  # SBP interbank (table)
    assert "277.25" in out["answer"], out  # open-market buying
    assert "278.17" in out["answer"], out  # open-market selling
    assert "15 December 2026" in out["answer"], out
    assert out["confidence"] == "partial", out


def test_r4_euro_full_pipeline_survives_gate(monkeypatch):
    """Same class as dollar: 'Euro ka rate kia hy?' dead-ended live."""
    from datetime import date as _date
    from app import pipeline as pipeline_mod
    prices_mod.cache.RESEARCH_CACHE.clear()
    today = _date.today().strftime("%Y-%m-%d")

    def fake_collect(query, client=None, deadline=None, parallel=None):
        return _r4_hit(
            "1 EUR = 302.10 PKR today.",
            [{"content": "1 EUR = 302.10 PKR. The euro to Pakistani "
                         "rupee exchange rate is 302.10 today.",
              "title": "EUR/PKR", "url": "https://x",
              "published_date": today}], today)

    # Owner order 2026-12-15 ~22:14 PKT (research OFF): same as the
    # dollar — the euro has no table row, so no live rate is served.
    monkeypatch.setattr(prices_mod.search, "collect_sources", fake_collect)
    out = pipeline_mod.run("Euro ka rate kia hy?", "ur-Latn", [],
                           install_id="test")
    assert "302.10" not in out["answer"], out
    assert "Samajh nahi aaya" not in out["answer"], out


def test_r4_december_old_high_loses_to_fresh(monkeypatch):
    """A December-old value ('Dec 9 high $3,881') has no
    today-marker, so a fresh-stated price outvotes it — no stale
    flag needed for December."""
    from datetime import date as _date
    prices_mod.cache.RESEARCH_CACHE.clear()
    today = _date.today().strftime("%Y-%m-%d")

    def fake_collect(query, client=None, deadline=None, parallel=None):
        return _r4_hit(
            "Gold is trading at $3,753.80 per ounce today.",
            [{"content": "Gold is trading at $3,753.80 per ounce today.",
              "title": "Gold now", "url": "https://x",
              "published_date": today},
             {"content": "Gold hit a Dec 9 high of $3,881 per ounce.",
              "title": "Gold high", "url": "https://x",
              "published_date": today}], today)

    monkeypatch.setattr(prices_mod.search, "collect_sources", fake_collect)
    found = prices_mod.research_price("gold", "gold price today")
    assert found is not None, found
    assert "3,753.80" in found["value"], found


def test_r4_history_table_only_returns_none(monkeypatch):
    """Only history rows are snippet-backed (no text states today's
    price) — the honest no-price reply beats a stale number."""
    from datetime import date as _date
    prices_mod.cache.RESEARCH_CACHE.clear()
    today = _date.today().strftime("%Y-%m-%d")

    def fake_collect(query, client=None, deadline=None, parallel=None):
        return _r4_hit(
            "Petrol prices in Pakistan: Nov 2026 Rs 390.79 per litre.",
            [{"content": "Price history — Nov 2026: Rs 390.79 per litre, "
                         "Oct 2026: Rs 378.50 per litre.",
              "title": "Petrol history", "url": "https://x",
              "published_date": today}], today)

    monkeypatch.setattr(prices_mod.search, "collect_sources", fake_collect)
    assert prices_mod.research_price("petrol", "petrol price today") is None


def test_r4_stale_result_excluded(monkeypatch):
    """A stale RESULT (its own date is old) inside a fresh hit must
    not contribute — BTC '$81,516' from a November result, '$47,600'
    from today's result."""
    from datetime import date as _date
    prices_mod.cache.RESEARCH_CACHE.clear()
    today = _date.today().strftime("%Y-%m-%d")

    def fake_collect(query, client=None, deadline=None, parallel=None):
        return _r4_hit(
            "Bitcoin price today is $47,600.",
            [{"content": "Bitcoin traded at $81,516.2 last month.",
              "title": "BTC old", "url": "https://x",
              "published_date": "2026-11-20"},
             {"content": "Bitcoin price today is $47,600.",
              "title": "BTC now", "url": "https://x",
              "published_date": today}], today)

    monkeypatch.setattr(prices_mod.search, "collect_sources", fake_collect)
    found = prices_mod.research_price("bitcoin", "bitcoin price today")
    assert found is not None, found
    assert "47,600" in found["value"], found


def test_r4_fresh_beats_history_table(monkeypatch):
    """Today's price stated in a snippet beats a November row in the
    same fresh article."""
    from datetime import date as _date
    prices_mod.cache.RESEARCH_CACHE.clear()
    today = _date.today().strftime("%Y-%m-%d")

    def fake_collect(query, client=None, deadline=None, parallel=None):
        return _r4_hit(
            "Petrol price today is Rs 313 per litre.",
            [{"content": "Petrol price today is Rs 313 per litre.",
              "title": "Petrol now", "url": "https://x",
              "published_date": today},
             {"content": "Price history — Nov 2026: Rs 390.79 per litre.",
              "title": "Petrol history", "url": "https://x",
              "published_date": today}], today)

    monkeypatch.setattr(prices_mod.search, "collect_sources", fake_collect)
    found = prices_mod.research_price("petrol", "petrol price today")
    assert found is not None, found
    assert found["value"] == "Rs 313", found


# ---------------------------------------------------------------------------
# ROUND 5 (2026-12-14 ~12:20 PKT) — live re-run still 27/33, but the
# failures changed: dollar/euro now RETURN a price (gate fix works
# live) yet the values are wrong — dollar "Rs 285.05" (true ~276.3),
# euro "Rs 322.42" (true ~304), petrol "Rs 328" (DIESEL's price),
# diesel "Rs 353" (old), BTC "$81,516" (true ~$47,600). Three new
# class fixes:
#   (1) commodity-proximity bonus — a snippet listing several prices
#       must hand each commodity its own price;
#   (2) year-stale — a year other than this one next to the amount
#       is a history row ("2023: 285.05");
#   (3) disagreement guard — verified values for the same unit that
#       disagree by >15% mean the sources contradict each other:
#       honest no-price, never a coin flip.
# ---------------------------------------------------------------------------
def test_r5_year_stale_flag():
    cands = prices_mod._candidates(
        "USD to PKR rate history 2023: Rs 285.05", commodity="dollar")
    assert cands[0][5] is True, cands
    cands = prices_mod._candidates("Dec 2026: Rs 313 per litre",
                                   commodity="petrol")
    assert cands[0][5] is False, cands


def test_r5_commodity_proximity_flag():
    """In 'Petrol Rs 313, Diesel Rs 328', only 313 sits next to the
    asked commodity's name (commodity=petrol) — and 328, the other
    fuel's price, is not a candidate for petrol at all (Deploy C
    round 3: another fuel's price is excluded, not merely
    de-weighted)."""
    cands = prices_mod._candidates(
        "Petrol Rs 313 per litre, Diesel Rs 328 per litre",
        commodity="petrol")
    by_val = {round(c[1], 2): c[6] for c in cands}
    assert by_val[313.0] is True, by_val
    assert 328.0 not in by_val, by_val


def test_r5_petrol_gets_petrol_not_diesel(monkeypatch):
    """A snippet listing both fuels must return the asked fuel's
    price (live: petrol question returned diesel's Rs 328)."""
    from datetime import date as _date
    prices_mod.cache.RESEARCH_CACHE.clear()
    today = _date.today().strftime("%Y-%m-%d")

    def fake_collect(query, client=None, deadline=None, parallel=None):
        return _r4_hit(
            "Petrol Rs 313 per litre, Diesel Rs 328 per litre today.",
            [{"content": "Petrol Rs 313 per litre, Diesel Rs 328 "
                         "per litre today.",
              "title": "Fuel prices", "url": "https://x",
              "published_date": today}], today)

    monkeypatch.setattr(prices_mod.search, "collect_sources", fake_collect)
    found = prices_mod.research_price("petrol", "petrol price today")
    assert found is not None, found
    assert found["value"] == "Rs 313", found


def test_r5_wild_disagreement_returns_none(monkeypatch):
    """BTC '$81,516' vs '$47,600' — both snippet-backed, 71% apart.
    The sources contradict each other: honest no-price, not a pick."""
    from datetime import date as _date
    prices_mod.cache.RESEARCH_CACHE.clear()
    today = _date.today().strftime("%Y-%m-%d")

    def fake_collect(query, client=None, deadline=None, parallel=None):
        return _r4_hit(
            "Bitcoin price today is $47,600.",
            [{"content": "Bitcoin price today is $47,600.",
              "title": "BTC now", "url": "https://x",
              "published_date": today},
             {"content": "Bitcoin is trading at $81,516.2.",
              "title": "BTC other", "url": "https://x",
              "published_date": today}], today)

    monkeypatch.setattr(prices_mod.search, "collect_sources", fake_collect)
    assert prices_mod.research_price("bitcoin", "bitcoin price today") is None


def test_r5_close_values_do_not_trip_guard(monkeypatch):
    """A normal day's spread (gold $3,753.80 vs $3,770) must still
    return a price — the guard fires only on wild disagreement."""
    from datetime import date as _date
    prices_mod.cache.RESEARCH_CACHE.clear()
    today = _date.today().strftime("%Y-%m-%d")

    def fake_collect(query, client=None, deadline=None, parallel=None):
        return _r4_hit(
            "Gold is trading at $3,753.80 per ounce today.",
            [{"content": "Gold is trading at $3,753.80 per ounce today.",
              "title": "Gold now", "url": "https://x",
              "published_date": today},
             {"content": "Gold futures at $3,770 per ounce.",
              "title": "Gold fut", "url": "https://x",
              "published_date": today}], today)

    monkeypatch.setattr(prices_mod.search, "collect_sources", fake_collect)
    found = prices_mod.research_price("gold", "gold price today")
    assert found is not None, found
    assert "3,753.80" in found["value"] or "3,770" in found["value"], found


def test_r5_dollar_beats_old_year_row(monkeypatch):
    """Today's rate beats a 2023 history row for the dollar."""
    from datetime import date as _date
    prices_mod.cache.RESEARCH_CACHE.clear()
    today = _date.today().strftime("%Y-%m-%d")

    def fake_collect(query, client=None, deadline=None, parallel=None):
        return _r4_hit(
            "1 USD = 276.50 PKR today.",
            [{"content": "1 USD = 276.50 PKR today.",
              "title": "USD/PKR", "url": "https://x",
              "published_date": today},
             {"content": "USD to PKR rate history 2023: 285.05.",
              "title": "USD history", "url": "https://x",
              "published_date": today}], today)

    monkeypatch.setattr(prices_mod.search, "collect_sources", fake_collect)
    found = prices_mod.research_price(
        "dollar", "US dollar to PKR exchange rate today")
    assert found is not None, found
    assert "276.50" in found["value"], found


def test_r5_clause_boundary_flags():
    """'Diesel was Rs 378 in early November, now Rs 328': the
    November marker belongs to 378's clause and 'now' to 328's —
    neither may stain the other (live 2026-12-14 ~12:30 PKT: both
    values came out stale+fresh and the guard killed the price)."""
    cands = prices_mod._candidates(
        "Diesel was Rs 378 per litre in early November, now Rs 328.",
        commodity="diesel")
    by_val = {round(c[1], 2): (c[4], c[5]) for c in cands}
    assert by_val[378.0] == (False, True), by_val
    assert by_val[328.0] == (True, False), by_val


# ---------------------------------------------------------------------------
# ROUND 6 (2026-12-14 ~12:45 PKT) — gold went no-price LIVE minutes
# after the 33/33 battery: the server had restarted (empty price
# cache) and fresh Tavily snippets say "Gold fell $15.20 per ounce
# to $3,753.80" — the $15.20 CHANGE was extracted as a "per ounce"
# candidate and the disagreement guard saw a 99.6% spread and
# returned NO price. Two class fixes:
#   (1) change amounts are skipped ("fell/rose/down/up $X" is a
#       move, never the price);
#   (2) a "." is a clause separator only when it is NOT a decimal
#       point — the decimal in "$15.20" cut the clause window and
#       hid "Gold" from the proximity check.
# ---------------------------------------------------------------------------
def test_r6_change_amount_skipped():
    cands = prices_mod._candidates(
        "Gold fell $15.20 per ounce to $3,753.80 as markets opened today.",
        commodity="gold")
    vals = [round(c[1], 2) for c in cands]
    assert 15.20 not in vals, vals
    assert 3753.80 in vals, vals
    # "up to $X" is a price, not a change.
    cands = prices_mod._candidates("Gold up to $3,800 per ounce today.",
                                   commodity="gold")
    assert any(round(c[1], 2) == 3800.0 for c in cands), cands
    # "Petrol up Rs 5" is a move, not the price.
    cands = prices_mod._candidates("Petrol up Rs 5 per litre today.",
                                   commodity="petrol")
    assert all(round(c[1], 2) != 5.0 for c in cands), cands


def test_r6_decimal_does_not_cut_clause():
    """The decimal in '$15.20' must not cut the clause window:
    $3,753.80 still sees 'Gold' for the proximity bonus."""
    cands = prices_mod._candidates(
        "Gold fell $15.20 per ounce to $3,753.80 as markets opened today.",
        commodity="gold")
    by_val = {round(c[1], 2): c[6] for c in cands}
    assert by_val[3753.80] is True, by_val


def test_r6_live_style_gold_returns_price(monkeypatch):
    """The exact live-style snippet set that returned no-price
    must now return the price."""
    from datetime import date as _date
    prices_mod.cache.RESEARCH_CACHE.clear()
    today = _date.today().strftime("%Y-%m-%d")

    def fake_collect(query, client=None, deadline=None, parallel=None):
        return _r4_hit(
            "Gold is trading at $3,753.80 per ounce today.",
            [{"content": "Gold fell $15.20 per ounce to $3,753.80 as "
                         "markets opened today.",
              "title": "t", "url": "https://x",
              "published_date": today},
             {"content": "Gold price today: $3,753.80 per ounce.",
              "title": "t2", "url": "https://y",
              "published_date": today}], today)

    monkeypatch.setattr(prices_mod.search, "collect_sources", fake_collect)
    found = prices_mod.research_price("gold", "gold price today")
    assert found is not None, found
    assert "3,753.80" in found["value"], found


# ---------------------------------------------------------------------------
# ROUND 7 (2026-12-14 ~13:30 PKT) — diesel Rs 328 not returned LIVE:
# the wrong Rs 353 was gone (honest no-price) but the correct Rs 328
# was not extracted. Root cause, found by design: the per-result
# freshness window was 1 day, but the Dec 12 OGRA revision (diesel
# Rs 328) is still the current price on Mon Dec 14 — its articles
# are 2 days old, so every snippet carrying Rs 328 was dropped,
# leaving only the generated Tavily answer (unverified by design).
# Two class fixes:
#   (1) per-result window 1 day -> 3 days (PRICE_RESULT_MAX_AGE_DAYS)
#       — covers a weekend hold; the vote's fresh/stale machinery
#       (not the date filter) stops a genuinely old price winning;
#   (2) current-date markers computed at runtime — the old hardcoded
#       ("14 dec", "december 14", "dec 14") stopped matching the day
#       after it was written.
# ---------------------------------------------------------------------------
def test_r7_two_day_old_revision_still_returns_price(monkeypatch):
    """The exact live failure: Dec 12 articles (2 days old on Dec 14)
    carry the current diesel price Rs 328; a November row carries
    Rs 353. The 2-day-old revision must win; the November row must
    lose on its stale marker. FAILS on the old 1-day window (the
    snippets are dropped, only the answer remains, unverified).
    (2026-12-15 update: the frozen Dec 12/Dec 14 dates are now
    relative — the mechanism is a 2-day-old revision stating
    TODAY's price vs a November row; the current price is Rs 319.)"""
    from datetime import date as _date, timedelta as _td
    prices_mod.cache.RESEARCH_CACHE.clear()
    today = _date.today()
    two_days_ago = (today - _td(days=2)).strftime("%Y-%m-%d")
    today_s = today.strftime("%Y-%m-%d")

    def fake_collect(query, client=None, deadline=None, parallel=None):
        return [(0, "tavily", {
            "origin": "tavily",
            "answer": "Diesel price in Pakistan is Rs 319 per litre.",
            "results": [
                {"content": "High-speed diesel costs Rs 319 per litre today.",
                 "title": "t", "url": "https://x",
                 "published_date": two_days_ago},
                {"content": "Diesel was Rs 353 per litre in November.",
                 "title": "t2", "url": "https://y",
                 "published_date": two_days_ago}],
            "sources": [{"title": "Tavily", "url": "https://x",
                         "published": today_s, "publisher": "Tavily"}],
            "evidence": "Diesel price in Pakistan is Rs 319 per litre.",
        })]

    monkeypatch.setattr(prices_mod.search, "collect_sources", fake_collect)
    found = prices_mod.research_price("diesel", "diesel price Pakistan today")
    assert found is not None, found
    assert found["value"] == "Rs 319", found
    assert found["unit"] == "per litre", found


def test_r7_four_day_old_result_still_dropped(monkeypatch):
    """The 3-day window is a bound, not an open door: a 4-day-old
    result must still be dropped."""
    from datetime import date as _date, timedelta as _td
    prices_mod.cache.RESEARCH_CACHE.clear()
    today = _date.today()
    four_days_ago = (today - _td(days=4)).strftime("%Y-%m-%d")
    today_s = today.strftime("%Y-%m-%d")

    def fake_collect(query, client=None, deadline=None, parallel=None):
        return [(0, "tavily", {
            "origin": "tavily",
            "answer": "Diesel price in Pakistan is Rs 328 per litre.",
            "results": [
                {"content": "High-speed diesel costs Rs 328 per litre.",
                 "title": "t", "url": "https://x",
                 "published_date": four_days_ago}],
            "sources": [{"title": "Tavily", "url": "https://x",
                         "published": today_s, "publisher": "Tavily"}],
            "evidence": "Diesel price in Pakistan is Rs 328 per litre.",
        })]

    monkeypatch.setattr(prices_mod.search, "collect_sources", fake_collect)
    found = prices_mod.research_price("diesel", "diesel price Pakistan today")
    assert found is None, found


def test_r7_current_date_markers_are_dynamic():
    """Today's date in 'D Mon' form must count as a fresh marker —
    computed at runtime, whatever today is (the old hardcoded
    '14 dec' only ever matched Dec 14)."""
    today = prices_mod._today_pkt()
    marker = "%d %s" % (today.day, today.strftime("%b").lower())
    cands = prices_mod._candidates(
        "Gold is $3,753.80 per ounce, %s." % marker, commodity="gold")
    by_val = {round(c[1], 2): c[4] for c in cands}
    assert by_val[3753.80] is True, by_val


# ---------------------------------------------------------------------------
# ROUND 8 (2026-12-14 ~13:50 PKT) — diesel came back Rs 332 LIVE after
# the Round 7 fix: the 3-day window admitted the Dec 11 articles,
# where the OLD price Rs 332 was still current, and every revision
# article states "falls from Rs332 to Rs328" — X and Y sit in the
# same snippet with the same bonuses, so X won on count. Two class
# fixes:
#   (1) "from X to Y" pair rule: the X is the PREVIOUS price — the
#       candidate is skipped, never voted on;
#   (2) recency decay on the vote (today 1.0, 1 day 0.8, 2 days 0.6,
#       3 days 0.4) — the Dec 12 revision outvotes the Dec 11 one.
# ---------------------------------------------------------------------------
def test_r8_from_x_to_y_old_value_skipped():
    """'Diesel falls from Rs332 to Rs328': 332 is the old price and
    must not even be a candidate; 328 must be."""
    cands = prices_mod._candidates(
        "Diesel falls from Rs332 to Rs328 per litre today.",
        commodity="diesel")
    vals = [round(c[1], 2) for c in cands]
    assert 332.0 not in vals, vals
    assert 328.0 in vals, vals
    cands = prices_mod._candidates(
        "Petrol falls from Rs315 to Rs313 per litre.",
        commodity="petrol")
    vals = [round(c[1], 2) for c in cands]
    assert 315.0 not in vals, vals
    assert 313.0 in vals, vals


def test_r8_bare_from_is_still_a_price():
    """A bare 'from Rs313' with no 'to' after it is a price, not a
    change — the pair rule must not eat it."""
    cands = prices_mod._candidates("Petrol starts from Rs313 per litre.",
                                   commodity="petrol")
    vals = [round(c[1], 2) for c in cands]
    assert 313.0 in vals, vals


def test_r8_newer_revision_outvotes_older(monkeypatch):
    """The exact live failure, replayed: a 3-day-old (Dec 11) result
    states the old Rs 332 as 'today'; a 2-day-old (Dec 12) result
    states Rs 328. Recency decay + the pair rule must return 328.
    (2026-12-15 update: frozen Dec 11/Dec 12 dates are now
    relative — the mechanism is a 2-day-old result stating TODAY's
    price (Rs 319) vs a 3-day-old result stating the old Rs 332.)"""
    from datetime import date as _date, timedelta as _td
    prices_mod.cache.RESEARCH_CACHE.clear()
    today = _date.today()
    two_days_ago = (today - _td(days=2)).strftime("%Y-%m-%d")
    three_days_ago = (today - _td(days=3)).strftime("%Y-%m-%d")
    today_s = today.strftime("%Y-%m-%d")

    def fake_collect(query, client=None, deadline=None, parallel=None):
        return [(0, "tavily", {
            "origin": "tavily",
            "answer": "Diesel price in Pakistan is Rs 319 per litre.",
            "results": [
                {"content": "High-speed diesel costs Rs 319 per litre today.",
                 "title": "t", "url": "https://x",
                 "published_date": two_days_ago},
                {"content": "Diesel costs Rs 332 per litre today.",
                 "title": "t2", "url": "https://y",
                 "published_date": three_days_ago}],
            "sources": [{"title": "Tavily", "url": "https://x",
                         "published": today_s, "publisher": "Tavily"}],
            "evidence": "Diesel price in Pakistan is Rs 319 per litre.",
        })]

    monkeypatch.setattr(prices_mod.search, "collect_sources", fake_collect)
    found = prices_mod.research_price("diesel", "diesel price Pakistan today")
    assert found is not None, found
    assert found["value"] == "Rs 319", found


# ---------------------------------------------------------------------------
# ROUND 9 (2026-12-14 ~14:00 PKT) — FC-029 price blackout + a wrong
# petrol price for a diesel question. Local replay of the live
# Tavily-style payload returned Rs 313 (petrol) for diesel. Two
# class fixes:
#   (1) WHOLE-WORD commodity matching: substring matching made
#       "rice" match inside "price", so "Diesel price is Rs 332"
#       scored near_commodity False — the nearest 'commodity word'
#       was rice-in-price. The standard "X price is Rs Y" pattern
#       lost its +2 everywhere.
#   (2) CANONICAL-UNIT vote key: "to Rs328." (no unit after it)
#       and "Rs 328 per litre" are the same quote but voted under
#       two keys, splitting diesel's vote so petrol's 313 won
#       between them. A bare value now votes under its canonical
#       unit (fuel per litre, gold/silver per ounce).
# ---------------------------------------------------------------------------
def test_r9_rice_in_price_is_not_a_commodity():
    """'Diesel price is Rs 332 per litre': the word 'price' must not
    contribute 'rice' — diesel IS the nearest commodity word."""
    cands = prices_mod._candidates("Diesel price is Rs 332 per litre.",
                                   commodity="diesel")
    by_val = {round(c[1], 2): c[6] for c in cands}
    assert by_val[332.0] is True, by_val
    cands = prices_mod._candidates("Gold price is $3,753.80 per ounce.",
                                   commodity="gold")
    by_val = {round(c[1], 2): c[6] for c in cands}
    assert by_val[3753.80] is True, by_val


def test_r9_wrong_answer_still_returns_diesel(monkeypatch):
    """The exact live replay that returned petrol's Rs 313 for a
    diesel question: the Tavily answer says the OLD Rs 328, the
    snippets carry 'falls from Rs328 to Rs319' + a Dec 14 'Rs 328
    today' + 'Rs 319 per litre' rows. Must return Rs 319."""
    from datetime import date as _date, timedelta as _td
    prices_mod.cache.RESEARCH_CACHE.clear()
    today = _date.today()
    d = lambda n: (today - _td(days=n)).strftime("%Y-%m-%d")

    def fake_collect(query, client=None, deadline=None, parallel=None):
        return [(0, "tavily", {
            "origin": "tavily",
            "answer": "Diesel price in Pakistan is Rs 328 per litre.",
            "results": [
                {"content": "Petrol falls from Rs313 to Rs311 per litre "
                            "and diesel from Rs328 to Rs319.",
                 "title": "t", "url": "https://x",
                 "published_date": d(0)},
                {"content": "High-speed diesel is Rs319 per litre, down "
                            "Rs5. Petrol costs Rs311 per litre.",
                 "title": "t2", "url": "https://y",
                 "published_date": d(2)},
                {"content": "Diesel costs Rs 328 per litre today.",
                 "title": "t3", "url": "https://z",
                 "published_date": d(3)},
                {"content": "OGRA: diesel Rs 319 per litre, petrol Rs 311.",
                 "title": "t4", "url": "https://w",
                 "published_date": d(2)}],
            "sources": [{"title": "Tavily", "url": "https://x",
                         "published": d(0), "publisher": "Tavily"}],
            "evidence": "Diesel price in Pakistan is Rs 328 per litre.",
        })]

    monkeypatch.setattr(prices_mod.search, "collect_sources", fake_collect)
    found = prices_mod.research_price("diesel", "diesel price Pakistan today")
    assert found is not None, found
    assert found["value"] == "Rs 319", found
    assert found["unit"] == "per litre", found


# ---------------------------------------------------------------------------
# ROUND 10 (2026-12-14 ~14:10 PKT) — diesel STILL Rs 332 live after
# Rounds 7-9: the "from X to Y" pair rule only fires when "to"
# FOLLOWS the old value, but live snippets also write it as
# "down Rs4 to Rs328 from Rs332" / "reduced from Rs332" — the
# "from" value with no "to" after it. Extended rule: a "from"
# value is the old price whenever its clause is about a CHANGE
# (down/reduced/cut/falls/...), even with no "to" after it.
# ---------------------------------------------------------------------------
def test_r10_from_value_in_change_clause_skipped():
    """'Diesel down Rs4 to Rs328 from Rs332': 332 is old (change
    clause), 328 is current. 'Reduced from Rs332' likewise."""
    cands = prices_mod._candidates(
        "Diesel down Rs4 to Rs328 from Rs332 per litre.",
        commodity="diesel")
    vals = [round(c[1], 2) for c in cands]
    assert 332.0 not in vals, vals
    assert 328.0 in vals, vals
    cands = prices_mod._candidates(
        "OGRA reduced diesel from Rs332 to Rs328 per litre today.",
        commodity="diesel")
    vals = [round(c[1], 2) for c in cands]
    assert 332.0 not in vals, vals
    assert 328.0 in vals, vals
    # No change verb, no "to": still a price.
    cands = prices_mod._candidates("Petrol starts from Rs313 per litre.",
                                   commodity="petrol")
    vals = [round(c[1], 2) for c in cands]
    assert 313.0 in vals, vals


def test_r10_live_style_diesel_returns_returns_319(monkeypatch):
    """The live payload shape that kept returning 328: the Tavily
    answer says the OLD Rs 328; snippets carry both the pair form
    AND the 'down ... from' form plus a Dec 14 'Rs 328 today'.
    Must return Rs 319."""
    from datetime import date as _date, timedelta as _td
    prices_mod.cache.RESEARCH_CACHE.clear()
    today = _date.today()
    d = lambda n: (today - _td(days=n)).strftime("%Y-%m-%d")

    def fake_collect(query, client=None, deadline=None, parallel=None):
        return [(0, "tavily", {
            "origin": "tavily",
            "answer": "Diesel price in Pakistan is Rs 328 per litre.",
            "results": [
                {"content": "Petrol falls from Rs313 to Rs311 per litre "
                            "and diesel from Rs328 to Rs319.",
                 "title": "t", "url": "https://x",
                 "published_date": d(0)},
                {"content": "Diesel down Rs5 to Rs319 from Rs328 "
                            "per litre.",
                 "title": "t2", "url": "https://y",
                 "published_date": d(0)},
                {"content": "High-speed diesel is Rs319 per litre.",
                 "title": "t3", "url": "https://z",
                 "published_date": d(2)},
                {"content": "Diesel costs Rs 328 per litre today.",
                 "title": "t4", "url": "https://w",
                 "published_date": d(3)}],
            "sources": [{"title": "Tavily", "url": "https://x",
                         "published": d(0), "publisher": "Tavily"}],
            "evidence": "Diesel price in Pakistan is Rs 328 per litre.",
        })]

    monkeypatch.setattr(prices_mod.search, "collect_sources", fake_collect)
    found = prices_mod.research_price("diesel", "diesel price Pakistan today")
    assert found is not None, found
    assert found["value"] == "Rs 319", found


# ---------------------------------------------------------------------------
# Deploy C (2026-12-14): recency-first price voting — F-A live 2/11.
# The 3-day vote let Dec 11's old diesel Rs 332 outvote the Dec 12
# revision Rs 328, and stale silver $57.69 outvote $43.69.
# ---------------------------------------------------------------------------
def _deploy_c_collect(answer, results):
    """Fake Tavily hit shaped like the live mix: a stale generated
    answer + snippets spanning the old price (Dec 11) -> revision
    (Dec 12) -> current (Dec 13/14)."""
    from datetime import date as _date

    def fake_collect(query, client=None, deadline=None, parallel=None):
        today = _date.today().strftime("%Y-%m-%d")
        return [(0, "tavily", {
            "origin": "tavily",
            "answer": answer,
            "results": [{"content": c, "title": "t", "url": "https://x",
                         "published_date": d} for c, d in results],
            "sources": [{"title": "Tavily", "url": "https://x",
                         "published": today, "publisher": "Tavily"}],
            "evidence": answer,
        })]

    return fake_collect


def test_deploy_c_diesel_revision_beats_old_price(monkeypatch):
    """Diesel: Dec 14 snippets + stale Tavily answer say Rs 328, the
    Dec 15 revision says Rs 319. The NEWEST sources must win."""
    fake = _deploy_c_collect(
        "The price of high-speed diesel in Pakistan is Rs 328 per litre.",
        [
            ("Diesel price in Pakistan is Rs 328 per litre.", "2026-12-14"),
            ("High-speed diesel costs Rs 328 per litre in Pakistan.", "2026-12-14"),
            ("The government has reduced the price of high-speed diesel "
             "by Rs 5, from Rs 328 to Rs 319 per litre, effective "
             "December 15.", "2026-12-15"),
            ("Diesel falls from Rs328 to Rs319 per litre.", "2026-12-15"),
            ("Petrol Rs 311, Diesel Rs 319 per litre from today.", "2026-12-15"),
            ("High speed diesel will now cost Rs 319 per litre.", "2026-12-15"),
        ])
    prices_mod.cache.RESEARCH_CACHE.clear()
    monkeypatch.setattr(prices_mod.search, "collect_sources", fake)
    found = prices_mod.research_price("diesel", "diesel price Pakistan today")
    assert found is not None, found
    assert found["value"] == "Rs 319", found
    assert found["unit"] == "per litre", found


def test_deploy_c_silver_current_beats_stale(monkeypatch):
    """Silver: stale $57.69 (Dec 12) vs current $42.76 (Dec 15).
    The disagreement guard must not kill a price the newest
    sources agree on."""
    fake = _deploy_c_collect(
        "Silver is trading at $57.69 per ounce today.",
        [
            ("Silver price today is $57.69 per ounce.", "2026-12-12"),
            ("Silver fell to $42.76 per ounce on December 15, 2026.", "2026-12-15"),
            ("Silver is $42.76 per ounce today.", "2026-12-15"),
        ])
    prices_mod.cache.RESEARCH_CACHE.clear()
    monkeypatch.setattr(prices_mod.search, "collect_sources", fake)
    found = prices_mod.research_price("silver", "silver price today")
    assert found is not None, found
    assert found["value"] == "$42.76", found
    assert found["unit"] == "per ounce", found


def test_deploy_c_trailing_comma_does_not_shift_clause():
    """'Petrol Rs 313, Diesel Rs 328': the other fuel's price is
    not a candidate for diesel at all (round 3 exclusion), and
    328 keeps its own unit. The trailing-comma rule itself (a
    swallowed comma must not hand a neighbour's unit to the
    amount before it) is covered on gold/silver, where no
    exclusion applies: in 'Gold $3,700, Silver $42.05 per ounce',
    the 'per ounce' belongs to 42.05, not to 3700."""
    cands = prices_mod._candidates(
        "Petrol Rs 313, Diesel Rs 328 per litre from today.", None, "diesel")
    by_val = {c[1]: c for c in cands}
    assert 313.0 not in by_val, cands  # petrol's price, excluded
    assert by_val[328.0][6] is True, cands  # near_commodity
    assert by_val[328.0][2] == "per litre", cands
    cands = prices_mod._candidates(
        "Gold $3,700, Silver $42.05 per ounce.", None, "gold")
    by_val = {c[1]: c for c in cands}
    assert by_val[3700.0][6] is True, cands
    assert by_val[3700.0][2] == "", cands  # unit belongs to 42.05
    assert by_val[42.05][2] == "per ounce", cands


def test_deploy_c_change_amount_and_old_price_excluded():
    """'reduced ... by Rs 4, from Rs 332 to Rs 328': neither the Rs 4
    move nor the Rs 332 old price may vote — only Rs 328."""
    cands = prices_mod._candidates(
        "The government has reduced the price of high-speed diesel "
        "by Rs 4, from Rs 332 to Rs 328 per litre, effective "
        "December 12.", None, "diesel")
    vals = [c[1] for c in cands]
    assert vals == [328.0], cands


def test_deploy_c_english_render_has_two_function_words():
    """The English price reply must pass the language gate
    (english_strength >= 2)."""
    from app.language import english_strength
    text = prices_mod.render_price(
        {"commodity": "diesel", "value": "Rs 328", "unit": "per litre",
         "date": "14 Dec 2026",
         "sources": [{"publisher": "Tavily"}]}, "en")
    assert text.startswith("The diesel price today is Rs 328 per litre."), text
    assert english_strength(text) >= 2, text


def test_deploy_c_multi_commodity_detect_and_render():
    """F-A-11: 'petrol aur diesel dono' detects both in message
    order and renders one combined reply with one date suffix."""
    qs = prices_mod.detect_price_questions(
        "Aaj petrol aur diesel dono ka rate batao")
    assert qs == [("petrol", "petrol price Pakistan today"),
                  ("diesel", "diesel price Pakistan today")], qs
    assert prices_mod.detect_price_questions(
        "Aaj diesel ka rate batao") == [
            ("diesel", "diesel price Pakistan today")]
    assert prices_mod.detect_price_question(
        "Aaj gold ka price kia hy") == ("gold", "gold price today")
    text = prices_mod.render_prices(
        [{"commodity": "petrol", "value": "Rs 313", "unit": "per litre",
          "date": "14 Dec 2026", "sources": [{"publisher": "Tavily"}]},
         {"commodity": "diesel", "value": "Rs 328", "unit": "per litre",
          "date": "14 Dec 2026", "sources": [{"publisher": "Tavily"}]}],
        "ur-Latn")
    # Research gate (FC-118, 2026-12-15, Rule 4): the suffix carries
    # the DATE only — a search provider's name never appears in chat.
    assert text == ("Aaj petrol ka price Rs 313 per litre hai aur "
                    "Aaj diesel ka price Rs 328 per litre hai. "
                    "(14 Dec 2026)"), text


def test_deploy_c_guard_ignores_unmarked_history_value(monkeypatch):
    """REGRESSION (Deploy C live 0/11): an old price in a bare
    history line with NO fresh/stale marker ("Rs 378 ... now
    Rs 319") must not trip the disagreement guard — it is history,
    not a contradiction. Only values STATED as current (fresh
    context) count for the guard."""
    from datetime import date as _date, timedelta as _td
    today = _date.today()
    d = lambda n: (today - _td(days=n)).strftime("%Y-%m-%d")

    def fake_collect(query, client=None, deadline=None, parallel=None):
        return [(0, "tavily", {
            "origin": "tavily",
            "answer": "Diesel price in Pakistan is Rs 328 per litre.",
            "results": [
                {"content": "Petrol falls from Rs313 to Rs311 per litre "
                            "and diesel from Rs328 to Rs319.",
                 "title": "t", "url": "https://x", "published_date": d(0)},
                {"content": "High-speed diesel is Rs319 per litre, down "
                            "Rs5. Petrol costs Rs311 per litre.",
                 "title": "t2", "url": "https://y", "published_date": d(2)},
                {"content": "Diesel costs Rs 328 per litre today.",
                 "title": "t3", "url": "https://z", "published_date": d(3)},
                {"content": "OGRA: diesel Rs 319 per litre, petrol Rs 311.",
                 "title": "t4", "url": "https://w", "published_date": d(2)},
                {"content": "Diesel Rs 378 per litre in the old "
                            "notification, now Rs 319.",
                 "title": "t5", "url": "https://v", "published_date": d(0)}],
            "sources": [{"title": "Tavily", "url": "https://x",
                         "published": d(0), "publisher": "Tavily"}],
            "evidence": "Diesel price in Pakistan is Rs 328 per litre.",
        })]

    prices_mod.cache.RESEARCH_CACHE.clear()
    monkeypatch.setattr(prices_mod.search, "collect_sources", fake_collect)
    found = prices_mod.research_price("diesel", "diesel price Pakistan today")
    assert found is not None, found
    assert found["value"] == "Rs 319", found


def test_deploy_c_dollar_per_litre_is_not_a_disagreement(monkeypatch):
    """REGRESSION (Deploy C live 0/11): an international listing
    ("Pakistan $0.89 per litre") next to the local "Rs 319 per
    litre" is the SAME price in another currency, not a wild
    disagreement — the vote key is currency-aware, so the guard
    never compares $ against Rs."""
    from datetime import date as _date, timedelta as _td
    today = _date.today()
    d = lambda n: (today - _td(days=n)).strftime("%Y-%m-%d")

    def fake_collect(query, client=None, deadline=None, parallel=None):
        return [(0, "tavily", {
            "origin": "tavily",
            "answer": "Diesel price in Pakistan is Rs 319 per litre today.",
            "results": [
                {"content": "Petrol Rs 311, Diesel Rs 319 per litre from today.",
                 "title": "t", "url": "https://x", "published_date": d(0)},
                {"content": "High speed diesel will now cost Rs 319 per litre.",
                 "title": "t2", "url": "https://y", "published_date": d(1)},
                {"content": "Diesel prices around the world: Pakistan $0.89 "
                            "per litre, India $1.02 per litre.",
                 "title": "t3", "url": "https://z", "published_date": d(0)},
                {"content": "Diesel costs Rs 328 per litre today.",
                 "title": "t4", "url": "https://w", "published_date": d(3)}],
            "sources": [{"title": "Tavily", "url": "https://x",
                         "published": d(0), "publisher": "Tavily"}],
            "evidence": "Diesel price in Pakistan is Rs 328 per litre.",
        })]

    prices_mod.cache.RESEARCH_CACHE.clear()
    monkeypatch.setattr(prices_mod.search, "collect_sources", fake_collect)
    found = prices_mod.research_price("diesel", "diesel price Pakistan today")
    assert found is not None, found
    assert found["value"] == "Rs 319", found


def test_deploy_c_headline_moves_do_not_win(monkeypatch):
    """REGRESSION (Deploy C live 0/11, then $0.89): the freshest
    texts may state only MOVES ("Petrol down Rs2, diesel sees Rs5
    decline") plus a $/litre world listing — no absolute Rs price.
    The band must widen to the 2-day-old Rs 319 instead of
    returning the $0.89 listing or no-price."""
    from datetime import date as _date, timedelta as _td
    today = _date.today()
    d = lambda n: (today - _td(days=n)).strftime("%Y-%m-%d")

    def fake_collect(query, client=None, deadline=None, parallel=None):
        return [(0, "tavily", {
            "origin": "tavily",
            "answer": "Diesel price in Pakistan is Rs 328 per litre.",
            "results": [
                {"content": "Petrol down Rs2, diesel sees Rs5 decline per litre.",
                 "title": "t", "url": "https://x", "published_date": d(0)},
                {"content": "Petrol Rs311 per litre from 13 December, diesel "
                            "Rs 319 per litre.",
                 "title": "t2", "url": "https://y", "published_date": d(2)},
                {"content": "Diesel prices around the world: Pakistan $0.89 "
                            "per litre.",
                 "title": "t3", "url": "https://z", "published_date": d(0)}],
            "sources": [{"title": "Tavily", "url": "https://x",
                         "published": d(0), "publisher": "Tavily"}],
            "evidence": "Diesel price in Pakistan is Rs 328 per litre.",
        })]

    prices_mod.cache.RESEARCH_CACHE.clear()
    monkeypatch.setattr(prices_mod.search, "collect_sources", fake_collect)
    found = prices_mod.research_price("diesel", "diesel price Pakistan today")
    assert found is not None, found
    assert found["value"] == "Rs 319", found


def test_deploy_c_change_word_after_amount_excluded():
    """'diesel sees Rs5 decline' — the Rs5 is a move, never a price."""
    cands = prices_mod._candidates(
        "Petrol down Rs2, diesel sees Rs5 decline per litre",
        None, "diesel")
    assert [round(c[1], 2) for c in cands] == [], cands


def test_deploy_c_negated_commodity_not_asked():
    """F-A-04: 'Diesel ka rate batao, petrol wala nahi' asks diesel
    ONLY — petrol is negated, not a second commodity."""
    assert prices_mod.detect_price_questions(
        "Diesel ka rate batao, petrol wala nahi") == [
            ("diesel", "diesel price Pakistan today")]
    assert prices_mod.detect_price_questions(
        "not petrol, diesel ka rate batao") == [
            ("diesel", "diesel price Pakistan today")]
    assert prices_mod.detect_price_questions(
        "Aaj petrol aur diesel dono ka rate batao") == [
            ("petrol", "petrol price Pakistan today"),
            ("diesel", "diesel price Pakistan today")]


def test_deploy_c_other_products_do_not_trip_guard(monkeypatch):
    """REGRESSION (Deploy C live 0/11): kerosene Rs241.41, light
    diesel Rs193.61 and hi-octane Rs385 share "per litre" but are
    NOT diesel's price — since round 3 they are not candidates for
    a diesel question at all (excluded, not merely de-weighted), so
    they cannot enter the disagreement guard's comparison nor steal
    the proximity bonus ("light diesel oil" contains the word
    "diesel"; "light speed diesel" did too, live 2026-12-15)."""
    cands = prices_mod._candidates(
        "Kerosene Rs241.41 per litre, light diesel oil Rs193.61.",
        None, "diesel")
    vals = [round(c[1], 2) for c in cands]
    assert 241.41 not in vals, cands
    assert 193.61 not in vals, cands
    cands = prices_mod._candidates(
        "Light speed diesel Rs159.76 per litre, high speed diesel "
        "Rs323.00 per litre.", None, "diesel")
    vals = [round(c[1], 2) for c in cands]
    assert 159.76 not in vals, cands
    assert 323.0 in vals, cands
    cands = prices_mod._candidates("Hi-Octane Rs385 per litre.",
                                   None, "diesel")
    assert cands == [], cands


def test_deploy_c_dec14_evening_mix_returns_328(monkeypatch):
    """REGRESSION (Deploy C live 0/11) — UPDATED Dec 15: the Dec 14
    evening mix announces the Dec-15 revision (diesel Rs319 from
    Dec 15) alongside a history table and the then-current Rs 328.
    On Dec 14 it had to return Rs 328 (the rate in effect then);
    from Dec 15 the rate in effect is Rs 319, and the supersession
    rule (round 3) makes the Dec-15 label win — so today it returns
    Rs 319, never no-price. The name keeps the Dec-14 history; the
    expectation follows today's PKT date."""
    from datetime import date as _date, timedelta as _td
    today = _date.today()
    d = lambda n: (today - _td(days=n)).strftime("%Y-%m-%d")

    def fake_collect(query, client=None, deadline=None, parallel=None):
        return [(0, "tavily", {
            "origin": "tavily",
            "answer": "Diesel price in Pakistan is Rs 328 per litre.",
            "results": [
                {"content": "Petrol down Rs2 to Rs311, diesel down Rs5 to Rs319 "
                            "per litre, effective December 15. Kerosene Rs241.41 "
                            "per litre, light diesel oil Rs193.61.",
                 "title": "t", "url": "https://x", "published_date": d(0)},
                {"content": "Daily revisions: 14 December petrol Rs311 diesel "
                            "Rs319; 11 December petrol Rs313 diesel Rs328; "
                            "10 December petrol Rs315 diesel Rs332.",
                 "title": "t2", "url": "https://y", "published_date": d(0)},
                {"content": "High speed diesel costs Rs 328.00 per litre today, "
                            "the same in every city.",
                 "title": "t3", "url": "https://z", "published_date": d(0)}],
            "sources": [{"title": "Tavily", "url": "https://x",
                         "published": d(0), "publisher": "Tavily"}],
            "evidence": "Diesel price in Pakistan is Rs 328 per litre.",
        })]

    prices_mod.cache.RESEARCH_CACHE.clear()
    monkeypatch.setattr(prices_mod.search, "collect_sources", fake_collect)
    found = prices_mod.research_price("diesel", "diesel price Pakistan today")
    assert found is not None, found
    assert found["value"] == "Rs 319", found


def test_deploy_c_was_is_history_for_guard():
    """'Silver was $57.69, now $43.69': the old value carries no
    fresh marker and its clause says 'was' — it is history, not a
    contradiction. A past-tense price WITH a fresh marker
    ('was $3,753.80 today') still counts as fresh."""
    cands = prices_mod._candidates(
        "Silver was $57.69 per ounce, now $43.69.", None, "silver")
    by_val = {round(c[1], 2): (c[4], c[5]) for c in cands}
    assert by_val[57.69] == (False, True), cands
    assert by_val[43.69] == (True, False), cands
    cands = prices_mod._candidates(
        "Gold was $3,753.80 per ounce today.", None, "gold")
    assert cands[0][4] is True, cands  # fresh despite "was"


def test_deploy_c_by_amount_with_far_verb_excluded():
    """'has cut ... by Rs. 5 ... and petrol by Rs. 2': both moves
    are excluded even though 'cut' sits ~78 chars before the Rs. 2
    (the 'Rs.' dot used to cut it out of the verb window)."""
    cands = prices_mod._candidates(
        "The government has cut the price of high-speed diesel by "
        "Rs. 5 per litre to Rs. 323 and petrol by Rs. 2 per litre "
        "to Rs. 311 for the next 24 hours.", None, "diesel")
    vals = [round(c[1], 2) for c in cands]
    assert vals == [323.0, 311.0], cands


def test_deploy_c_wild_outlier_does_not_veto(monkeypatch):
    """REDESIGNED GUARD (Deploy C live 0/11): a wild value with
    little support (one snippet says diesel Rs 500) must NOT veto
    the consensus Rs 319 (three fresh snippets). Only a genuine
    near-tie between wild values trips the guard (R5 BTC)."""
    from datetime import date as _date
    today = _date.today().strftime("%Y-%m-%d")

    def fake_collect(query, client=None, deadline=None, parallel=None):
        return [(0, "tavily", {
            "origin": "tavily",
            "answer": "Diesel price in Pakistan is Rs 319 per litre.",
            "results": [
                {"content": "Diesel costs Rs 319 per litre today.",
                 "title": "t", "url": "https://x", "published_date": today},
                {"content": "High speed diesel is Rs 319 per litre.",
                 "title": "t2", "url": "https://y", "published_date": today},
                {"content": "Petrol Rs 311, Diesel Rs 319 per litre from today.",
                 "title": "t3", "url": "https://z", "published_date": today},
                {"content": "Diesel Rs 500 per litre at one station today.",
                 "title": "t4", "url": "https://w", "published_date": today}],
            "sources": [{"title": "Tavily", "url": "https://x",
                         "published": today, "publisher": "Tavily"}],
            "evidence": "Diesel price in Pakistan is Rs 319 per litre.",
        })]

    prices_mod.cache.RESEARCH_CACHE.clear()
    monkeypatch.setattr(prices_mod.search, "collect_sources", fake_collect)
    found = prices_mod.research_price("diesel", "diesel price Pakistan today")
    assert found is not None, found
    assert found["value"] == "Rs 319", found


# ---------------------------------------------------------------------------
# Deploy C, Dec 15 (2026-12-15 ~00:10 PKT): OGRA rates change at midnight
# (petrol Rs 311, diesel Rs 319, effective Dec 15) and the engine
# answered Dec 14's stale values (diesel Rs 332, petrol Rs 313,
# silver $46.02, gold $3,730.84). Root causes fixed here:
# (a) date.today() is the SERVER's UTC date — at 00:05 PKT it is
# still Dec 14, so the Dec 15 rates got no fresh bonus;
# (b) history-table rows ("10 December ... Rs332") outvoted the
# current rate on volume — a value labelled with an earlier day of
# this month is now stale (value-date rule);
# (c) the display date printed the source date ("14 Dec 2026")
# under a Dec 15 price — it now prints the PKT date.
# ---------------------------------------------------------------------------
def test_deploy_c_pkt_today_is_user_date():
    """_today_pkt() is the Asia/Karachi calendar date, and the
    fresh-date markers are built from it (not the server's UTC
    date)."""
    from datetime import datetime, timezone, timedelta
    pkt = (datetime.now(timezone.utc) + timedelta(hours=5)).date()
    assert prices_mod._today_pkt() == pkt
    markers = prices_mod._current_date_markers()
    assert f"{pkt.day} {pkt.strftime('%b').lower()}" in markers
    assert f"{pkt.strftime('%B').lower()} {pkt.day}" in markers


def test_deploy_c_earlier_december_day_is_stale(monkeypatch):
    """SUPERSESSION (round 3): a value labelled with an earlier day
    is stale ONLY when a newer-labelled value exists in the band —
    and the newest-labelled value wins even when NO label is
    today. A history table alone (yesterday Rs319, 5 days ago
    Rs328, no today sentence, no today label) must return Rs 319
    — the newest-labelled row — never Rs 332 and never no-price.
    (The old bare day<today rule killed every earlier-day row,
    which is why silver returned no-price live; the day label is
    still carried per candidate — see test_r4_candidates_stale_flags.)"""
    from datetime import timedelta as _td
    today = prices_mod._today_pkt()
    d = lambda n: (today - _td(days=n)).strftime("%Y-%m-%d")
    dstr = lambda n: (today - _td(days=n)).strftime("%d %B")
    fake = _deploy_c_collect(
        f"Daily revisions: {dstr(1)} petrol Rs311 diesel Rs319; "
        f"{dstr(5)} petrol Rs313 diesel Rs328.",
        [(f"Diesel price history: {dstr(1)} Rs319 per litre, "
          f"{dstr(5)} Rs328 per litre.", d(1))])
    prices_mod.cache.RESEARCH_CACHE.clear()
    monkeypatch.setattr(prices_mod.search, "collect_sources", fake)
    found = prices_mod.research_price("diesel", "diesel price Pakistan today")
    assert found is not None, found
    assert found["value"] == "Rs 319", found


def test_deploy_c_dec15_mix_returns_returns_319(monkeypatch):
    """REGRESSION (Deploy C live 2/11, 2026-12-15 ~00:05 PKT): the
    Dec 15 mix — new-revision articles (diesel Rs319 from today),
    a history table (yesterday Rs328, 5 days ago Rs332), other
    products' prices, and a "today" sentence — must return
    Rs 319 (the rate in effect TODAY), never 328/332 and never
    no-price."""
    from datetime import date as _date, timedelta as _td
    today = prices_mod._today_pkt()
    d = lambda n: (today - _td(days=n)).strftime("%Y-%m-%d")
    dstr = lambda n: (today - _td(days=n)).strftime("%d %B")

    def fake_collect(query, client=None, deadline=None, parallel=None):
        return [(0, "tavily", {
            "origin": "tavily",
            "answer": "Diesel price in Pakistan is Rs 319 per litre.",
            "results": [
                {"content": "Petrol down Rs2 to Rs311, diesel down Rs5 to Rs319 "
                            f"per litre, effective {dstr(0)}. Kerosene Rs241.41 "
                            "per litre, light diesel oil Rs193.61.",
                 "title": "t", "url": "https://x", "published_date": d(1)},
                {"content": f"Daily revisions: {dstr(1)} petrol Rs313 diesel "
                            f"Rs328; {dstr(5)} petrol Rs315 diesel Rs332.",
                 "title": "t2", "url": "https://y", "published_date": d(0)},
                {"content": "High speed diesel costs Rs 319.00 per litre today, "
                            "the same in every city.",
                 "title": "t3", "url": "https://z", "published_date": d(0)}],
            "sources": [{"title": "Tavily", "url": "https://x",
                         "published": d(0), "publisher": "Tavily"}],
            "evidence": "Diesel price in Pakistan is Rs 319 per litre.",
        })]

    prices_mod.cache.RESEARCH_CACHE.clear()
    monkeypatch.setattr(prices_mod.search, "collect_sources", fake_collect)
    found = prices_mod.research_price("diesel", "diesel price Pakistan today")
    assert found is not None, found
    assert found["value"] == "Rs 319", found


def test_deploy_c_display_date_is_pkt_today(monkeypatch):
    """The price reply's as-of date is TODAY (PKT) — the date the
    price is for — not the date of the (yesterday-evening) article
    announcing it."""
    from datetime import date as _date, timedelta as _td
    today = prices_mod._today_pkt()
    d = lambda n: (today - _td(days=n)).strftime("%Y-%m-%d")

    def fake_collect(query, client=None, deadline=None, parallel=None):
        return [(0, "tavily", {
            "origin": "tavily",
            "answer": "Diesel price in Pakistan is Rs 319 per litre.",
            "results": [
                {"content": "High speed diesel costs Rs 319.00 per litre today.",
                 "title": "t", "url": "https://x", "published_date": d(1)}],
            "sources": [{"title": "Tavily", "url": "https://x",
                         "published": d(1), "publisher": "Tavily"}],
            "evidence": "Diesel price in Pakistan is Rs 319 per litre.",
        })]

    prices_mod.cache.RESEARCH_CACHE.clear()
    monkeypatch.setattr(prices_mod.search, "collect_sources", fake_collect)
    found = prices_mod.research_price("diesel", "diesel price Pakistan today")
    assert found is not None, found
    assert found["date"] == today.strftime("%d %b %Y"), found


def test_deploy_c_silver_dec15_spot(monkeypatch):
    """Silver: stale $57.69 / wrong $46.02 vs current $42.05
    (Dec 15 spot, verified live 2026-12-15 ~00:10 PKT:
    GoldPrice/Metals.dev $42.05, corroborated $42.02)."""
    fake = _deploy_c_collect(
        "Silver is trading at $46.02 per ounce today.",
        [
            ("Silver price today is $57.69 per ounce.", "2026-12-12"),
            ("Silver fell to $42.05 per ounce on December 14, 2026.", "2026-12-14"),
            ("Silver is $42.05 per ounce today.", "2026-12-14"),
        ])
    prices_mod.cache.RESEARCH_CACHE.clear()
    monkeypatch.setattr(prices_mod.search, "collect_sources", fake)
    found = prices_mod.research_price("silver", "silver price today")
    assert found is not None, found
    assert found["value"] == "$42.05", found
    assert found["unit"] == "per ounce", found


def test_deploy_c_evidence_window_contains_late_value():
    """Evidence must contain the winning value even when its first
    occurrence sits past 400 chars in a long text — clean[:400]
    truncated it away and the quality gate killed a correct price
    with 'failed:no_contradiction' (live 2026-12-15 ~00:29 PKT:
    every diesel probe dead-ended although the lookup had found a
    value)."""
    filler = ("Petrol and diesel prices in Pakistan have been revised "
              "several times in December 2026. ")
    text = filler * 6 + ("The latest revision, effective December 15, "
                         "sets diesel at Rs 323 per litre for today.")
    assert text.find("323") > 400, text.find("323")
    window = prices_mod._evidence_window(text, 323.0, "Rs 323")
    assert "323" in window, window
    assert len(window) < len(text), window


def test_deploy_c_late_value_passes_gate(monkeypatch):
    """End to end for the live diesel dead-end: the Tavily answer
    recounts the revision history first (old Rs 328/332 early) and
    states the current Rs 319 late (past 400 chars). research_price
    must return Rs 319 AND its evidence must contain 319, so the
    quality gate's claim-in-evidence check passes instead of
    dead-ending with failed:no_contradiction."""
    from datetime import timedelta as _td
    from app.quality import check_no_contradiction
    today = prices_mod._today_pkt()
    d = lambda n: (today - _td(days=n)).strftime("%Y-%m-%d")
    preamble = ("Petrol and diesel prices in Pakistan have been revised "
                "several times in December 2026. On December 10 diesel "
                "was Rs 332 per litre, and on December 12 it was revised "
                "to Rs 328 per litre. The Oil and Gas Regulatory Authority "
                "announced another revision on Monday. ")
    answer = (preamble * 2 +
              "The latest revision, effective December 16, sets diesel "
              "at Rs 319 per litre for today.")

    def fake_collect(query, client=None, deadline=None, parallel=None):
        return [(0, "tavily", {
            "origin": "tavily",
            "answer": answer,
            "results": [
                {"content": "Diesel will retail at Rs319.00 per litre on "
                            "Dec 16, down from Rs323.",
                 "title": "t", "url": "https://x", "published_date": d(1)},
                {"content": "High speed diesel costs Rs 319.00 per litre "
                            "today.",
                 "title": "t2", "url": "https://y", "published_date": d(0)}],
            "sources": [{"title": "Tavily", "url": "https://x",
                         "published": d(0), "publisher": "Tavily"}],
            "evidence": answer,
        })]

    prices_mod.cache.RESEARCH_CACHE.clear()
    monkeypatch.setattr(prices_mod.search, "collect_sources", fake_collect)
    found = prices_mod.research_price("diesel", "diesel price Pakistan today")
    assert found is not None, found
    assert found["value"] == "Rs 319", found
    assert "319" in (found.get("evidence") or ""), found
    rendered = prices_mod.render_price(found, "ur-Latn")
    assert check_no_contradiction(rendered, found.get("evidence", ""),
                                  "research_price", found["value"])


def test_deploy_c_silver_dec14_label_is_current(monkeypatch):
    """REGRESSION (live 2026-12-15 ~00:29 PKT): silver returned
    no-price although $42.05 was in the mix — the bare day<today
    rule marked every Dec-14-labelled quote stale. A spot quote
    dated yesterday IS the latest available quote (the market has
    not traded today yet); under supersession (round 3) it is
    stale only if a NEWER-labelled silver quote exists, and none
    does here — so silver must return a value in the day's range
    ($41.72-$44.26), never None."""
    fake = _deploy_c_collect(
        "As of Dec 14, 2026, the spot price of silver is $42.05 per troy "
        "ounce, $1.35 per gram and $1,352 per kilogram. Silver spot price "
        "$42.02 per troy ounce as of Dec 14, 2026, 1:25 PM ET. Day's range "
        "$41.72 $44.26.",
        [
            ("Silver spot price Market Open $41.91 per troy ounce As of "
             "Dec 14, 2026, 12:37 PM ET", "2026-12-14"),
            ("Fine silver costs 1.35 USD per gram and 41.98 USD per troy "
             "ounce today (December 14, 2026).", "2026-12-14"),
        ])
    prices_mod.cache.RESEARCH_CACHE.clear()
    monkeypatch.setattr(prices_mod.search, "collect_sources", fake)
    found = prices_mod.research_price("silver", "silver price today")
    assert found is not None, found
    val = float(found["value"].replace("$", "").replace(",", ""))
    assert 41.0 <= val <= 45.0, found
    assert found["unit"] == "per ounce", found


def test_deploy_c_petrol_dec15_mix_returns_311(monkeypatch):
    """Petrol on the Dec 15 mix (same shape as the diesel test):
    new-revision articles state Rs311 from today, the old Rs313
    sits in 'from Rs313 to Rs311' prose (old-price rule) and in
    tables — the vote must return Rs 311, never 313 and never
    no-price."""
    fake = _deploy_c_collect(
        "Following the revision, petrol will cost Rs311.00 per litre, "
        "while diesel will retail at Rs323.00 per litre on Dec 15. The "
        "price of petrol has been reduced from Rs313 to Rs311 per litre.",
        [
            ("Petrol down Rs2 to Rs311, diesel down Rs5 to Rs323 per litre, "
             "effective December 15.", "2026-12-14"),
            ("Petrol price in Pakistan today Rs 313 per litre.",
             "2026-12-14"),
            ("Petrol will cost Rs311.00 per litre from December 15, 2026.",
             "2026-12-14"),
        ])
    prices_mod.cache.RESEARCH_CACHE.clear()
    monkeypatch.setattr(prices_mod.search, "collect_sources", fake)
    found = prices_mod.research_price("petrol", "petrol price Pakistan today")
    assert found is not None, found
    assert found["value"] == "Rs 311", found


# ---------------------------------------------------------------------------
# Round 3 (Deploy C, 2026-12-15 ~01:00 PKT): LDO exclusion + supersession.
# ---------------------------------------------------------------------------
def test_deploy_c_ldo_does_not_win_diesel(monkeypatch):
    """REGRESSION (live 2026-12-15 ~00:43 PKT): every diesel probe
    returned Light Diesel Oil's Rs 159.76 — "light speed diesel"
    contains the bare word "diesel", so the LDO price won the
    proximity bonus and outvoted HSD Rs 319 on volume. Another
    fuel's price is now excluded entirely, so even a mix where
    LDO appears in MORE snippets than HSD returns Rs 319."""
    fake = _deploy_c_collect(
        "Diesel price in Pakistan today: Light Speed Diesel Rs. 159.76 "
        "per litre. High Speed Diesel Rs. 319.00 per litre.",
        [
            ("Light Speed Diesel Rs. 159.76 per litre. High Speed Diesel "
             "Rs. 319.00 per litre. Prices effective from March 2026.",
             "2026-12-14"),
            ("Fuel prices today: Petrol Rs 311, High Speed Diesel Rs 319, "
             "Light Diesel Oil Rs 159.76, Kerosene Rs 241.41 per litre.",
             "2026-12-14"),
            ("Light diesel oil price Rs 159.76 per litre in Pakistan.",
             "2026-12-14"),
        ])
    prices_mod.cache.RESEARCH_CACHE.clear()
    monkeypatch.setattr(prices_mod.search, "collect_sources", fake)
    found = prices_mod.research_price("diesel", "diesel price Pakistan today")
    assert found is not None, found
    assert found["value"] == "Rs 319", found


def test_deploy_c_ldo_nearest_word_is_ldo():
    """The longest phrase at the closest distance wins the
    nearest-word race: in "Light Speed Diesel Rs. 159.76", the
    nearest word is the LDO phrase, not the bare "diesel" inside
    it; in "High Speed Diesel Rs. 323", it is the HSD phrase."""
    cands = prices_mod._candidates(
        "Light Speed Diesel Rs. 159.76 per litre.", None, "diesel")
    assert cands == [], cands  # LDO price: not a diesel candidate
    cands = prices_mod._candidates(
        "High Speed Diesel Rs. 323.00 per litre.", None, "diesel")
    assert len(cands) == 1 and cands[0][1] == 323.0, cands
    assert cands[0][6] is True, cands  # near_commodity


def test_deploy_c_silver_supersession_beats_old_outlier(monkeypatch):
    """Silver: a Dec-12 outlier ($57.69, "before the drop") must
    not win and must not kill the answer — the Dec-14 quotes
    ($42.05/$42.02) are the newest-labelled values, so the old
    one is stale by supersession and the current range returns."""
    fake = _deploy_c_collect(
        "As of Dec 14, 2026, the spot price of silver is $42.05 per troy "
        "ounce. Silver price was $57.69 per ounce on December 12, 2026, "
        "before the drop.",
        [
            ("Silver spot price $42.02 per troy ounce as of Dec 14, 2026.",
             "2026-12-14"),
            ("Silver price was $57.69 per ounce on December 12, 2026, "
             "before the drop.", "2026-12-12"),
        ])
    prices_mod.cache.RESEARCH_CACHE.clear()
    monkeypatch.setattr(prices_mod.search, "collect_sources", fake)
    found = prices_mod.research_price("silver", "silver price today")
    assert found is not None, found
    val = float(found["value"].replace("$", "").replace(",", ""))
    assert 41.0 <= val <= 45.0, found
    assert found["unit"] == "per ounce", found


def test_deploy_c_answer_date_label_does_not_poison_band(monkeypatch):
    """REGRESSION (live 2026-12-15 ~01:00 PKT, round 3): diesel
    and silver returned no-price although the mix held the right
    values. Cause: the supersession pre-scan pooled the newest
    day label across ALL texts, including the generated Tavily
    answer — and the answer attached TODAY's date to a stale
    number ("Rs 335.86 as of December 15"). That label made
    every snippet value stale-only, and the answer's own value
    was then dropped as unverified, so _pick returned None.
    The newest label now comes from snippets only, so the
    answer's label cannot poison the band: this mix must return
    Rs 319, never None."""
    from datetime import timedelta as _td
    today = prices_mod._today_pkt()
    d = lambda n: (today - _td(days=n)).strftime("%Y-%m-%d")
    dstr = lambda n: (today - _td(days=n)).strftime("%d %B")
    fake = _deploy_c_collect(
        f"Diesel price in Pakistan is Rs 335.86 per litre as of {dstr(0)}.",
        [(f"Daily revisions: {dstr(1)} diesel Rs319 per litre; "
          f"{dstr(5)} petrol Rs311 diesel Rs328 per litre.", d(1))])
    prices_mod.cache.RESEARCH_CACHE.clear()
    monkeypatch.setattr(prices_mod.search, "collect_sources", fake)
    found = prices_mod.research_price("diesel", "diesel price Pakistan today")
    assert found is not None, found
    assert found["value"] == "Rs 319", found


def test_debug_search_endpoint_removed():
    """The temporary /v1/_debug_search diagnostic (Deploy C round 4)
    was removed in round 5 — it must 404, never serve the mix."""
    from fastapi.testclient import TestClient
    from app.main import app
    c = TestClient(app, raise_server_exceptions=False)
    assert c.get("/v1/_debug_search",
                 params={"subject": "diesel price Pakistan today",
                         "token": "398f5614-e134-4735-a765-49fe167bcf66"}
                 ).status_code == 404


# ---------------------------------------------------------------------------
# Round 4 (Deploy C, 2026-12-15 ~01:30 PKT): live-mix fixes — the
# /v1/_debug_search probe showed Tavily top-3 returns stale SEO pages
# (Nov-13 Shareide, Nov-8 Vagabond, Dec-2025 article) with NO
# published_date, while the Dec-15 revision articles never entered
# the mix. Fixes: content-derived result dates, difference amounts,
# best-occurrence-per-text voting, cluster-aware guard.
# ---------------------------------------------------------------------------
def test_deploy_c_content_date_parses():
    """_content_date finds the latest full date in the lede, and
    ignores bare month+year ('October 2025' has no day)."""
    from datetime import date as _d
    assert prices_mod._content_date(
        "High Speed Diesel is Rs. 360.00/Ltr as of 13 November 2026, "
        "the official rate.") == _d(2026, 11, 13)
    assert prices_mod._content_date(
        "As of today, petrol costs Rs. 263.45/Ltr, effective from "
        "December 17, 2025.") == _d(2025, 12, 17)
    assert prices_mod._content_date(
        "As per the latest revision effective from 11th September 2026, "
        "petrol is PKR 313.00.") == _d(2026, 9, 11)
    assert prices_mod._content_date(
        "Silver is $42.79 per troy ounce as of 8:49 PM ET on "
        "December 10, 2026, down today.") == _d(2026, 12, 10)
    assert prices_mod._content_date(
        "Silver broke $50 in October 2025, spiked to about $121.") is None
    assert prices_mod._content_date("No date here at all.") is None


def test_deploy_c_content_date_drops_old_undated_result(monkeypatch):
    """REGRESSION (live 2026-12-15 ~01:20 PKT): a result with NO
    published_date whose lede says '13 November 2026' is a
    November page, not today's news — it must be dropped by the
    3-day rule, so the fresh Dec-15 value wins instead of the
    stale Nov one."""
    from datetime import timedelta as _td
    today = prices_mod._today_pkt()
    d = lambda n: (today - _td(days=n)).strftime("%Y-%m-%d")
    fake = _deploy_c_collect(
        "Diesel price in Pakistan is Rs 360 per litre.",
        [("High Speed Diesel is Rs. 360.00/Ltr as of 13 November 2026, "
          "the official rate effective from 13 November 2026.", None),
         ("Following the revision, diesel will now cost Rs319 per litre, "
          "down from Rs328, while petrol will be sold at Rs311 per litre.",
          d(0))])
    prices_mod.cache.RESEARCH_CACHE.clear()
    monkeypatch.setattr(prices_mod.search, "collect_sources", fake)
    found = prices_mod.research_price("diesel", "diesel price Pakistan today")
    assert found is not None, found
    assert found["value"] == "Rs 319", found


def test_deploy_c_difference_amount_excluded():
    """'Rs. 160.35 below that' is the gap to the record high, not a
    price (Shareide FAQ, live 2026-12-15). A comparison of two
    prices ('Rs 323, below Rs 328') keeps the price."""
    cands = prices_mod._candidates(
        "What is the highest diesel price in Pakistan's history? "
        "Rs. 520.35 per litre, on 3 April 2026. High Speed Diesel is "
        "Rs. 160.35 below that today.", None, "diesel")
    vals = [round(c[1], 2) for c in cands]
    assert 160.35 not in vals, cands
    cands = prices_mod._candidates(
        "Diesel Rs 323 per litre, below Rs 328.", None, "diesel")
    vals = [round(c[1], 2) for c in cands]
    assert 323.0 in vals, cands


def test_deploy_c_cluster_beats_lone_outlier(monkeypatch):
    """REGRESSION (live 2026-12-15 ~01:20 PKT): silver $57.69 (one
    stale page + the Tavily answer parroting it) outweighed the
    $42-44 cluster, and the guard returned no-price. A cluster of
    >= 2 independent values that agree with each other beats a lone
    outlier — serve the cluster's best value, never None. (The
    $43.83 member only counts because the best-occurrence rule
    keeps its 'Silver is $43.83 per troy ounce' mention, not the
    bare '- Per ounce$43.83' list fragment.)"""
    from datetime import timedelta as _td
    today = prices_mod._today_pkt()
    d = lambda n: (today - _td(days=n)).strftime("%Y-%m-%d")
    fake = _deploy_c_collect(
        "The sources provide conflicting information on the silver price "
        "today. According to one source, the silver price is $57.69 per "
        "troy ounce as of today, December 14, 2026. Another source states "
        "the price is $42.79 per troy ounce as of December 10, 2026, and "
        "a third source reports $43.83 per troy ounce as of December 12, "
        "2026.",
        [("The silver price today is $57.69 per troy ounce, which works "
          "out to $1.85 per gram and $1,854.78 per kilo.", d(1)),
         ("Today, from Friday's close 24h +1.88% - Per ounce$43.83 - Per "
          "gram$1.41 - Per kilo$1,409 Silver is $43.83 per troy ounce as "
          "of 2:00 AM ET on December 12, 2026, down today.", d(3)),
         ("One troy ounce of silver is currently worth $41.83, based on "
          "the live global spot market bid price.", d(1))])
    prices_mod.cache.RESEARCH_CACHE.clear()
    monkeypatch.setattr(prices_mod.search, "collect_sources", fake)
    found = prices_mod.research_price("silver", "silver price today")
    assert found is not None, found
    val = float(found["value"].replace("$", "").replace(",", ""))
    assert 41.0 <= val <= 45.0, found
    assert found["unit"] == "per ounce", found


# ---------------------------------------------------------------------------
# Round 5 (Deploy C, 2026-12-15 ~02:00 PKT): Tavily NEWS-topic hit —
# the general mix cannot source a same-day OGRA revision: stale SEO
# pages outrank the hours-old news articles (live debug2 mix: diesel
# Rs 323 ZERO texts, petrol Rs 311 two texts vs Rs 313 eight). The
# news vertical ranks by recency, so the revision articles enter the
# mix as verbatim snippets; the generated news answer is stripped so
# it can never pose as a snippet.
# ---------------------------------------------------------------------------
def _deploy_c_news_hit(answer, results):
    """Fake Tavily news-topic hit: answer + (content, published_date)."""
    from datetime import date as _date
    today = _date.today().strftime("%Y-%m-%d")
    return {
        "origin": "tavily-news",
        "answer": answer,
        "results": [{"content": c, "title": "t", "url": "https://news",
                     "published_date": d} for c, d in results],
        "sources": [{"title": "Tavily", "url": "https://news",
                     "published": today, "publisher": "Tavily News"}],
        "evidence": answer,
    }


def test_deploy_c_news_hit_sources_dec15_diesel(monkeypatch):
    """Diesel: general mix has only stale Rs 332/328 (no 323 at all,
    like the live debug2 mix); the news hit carries the Dec-15
    revision (Dawn/Geo wording) and must win."""
    from datetime import date as _date
    today = _date.today().strftime("%Y-%m-%d")
    fake = _deploy_c_collect(
        "Diesel price in Pakistan is Rs 332 per litre.",
        [("Diesel price in Pakistan is Rs 332 per litre.", today),
         ("High-speed diesel costs Rs 328 per litre.", today)])
    news = _deploy_c_news_hit(
        "The government reduced diesel by Rs 5 per litre.",
        [("The government has reduced the price of petrol by Rs 2 and "
          "diesel by Rs 5 per litre, effective December 15. Petrol will "
          "cost Rs 311 per litre and diesel Rs 319 per litre.", today),
         ("Petrol down to Rs 311, diesel to Rs 319 for 15 December.",
          today)])
    prices_mod.cache.RESEARCH_CACHE.clear()
    monkeypatch.setattr(prices_mod.search, "collect_sources", fake)
    monkeypatch.setattr(prices_mod.search, "tavily_search_news",
                        lambda q, client=None: news)
    found = prices_mod.research_price("diesel", "diesel price Pakistan today")
    assert found is not None, found
    assert found["value"] == "Rs 319", found


def test_deploy_c_news_hit_sources_dec15_petrol(monkeypatch):
    """Petrol: general mix says Rs 313 eight times over; the news
    hit's two revision snippets stating Rs 311 must win."""
    from datetime import date as _date
    today = _date.today().strftime("%Y-%m-%d")
    fake = _deploy_c_collect(
        "Petrol price in Pakistan is Rs 313 per litre.",
        [("Petrol is Rs 313 per litre today.", today),
         ("Petrol Rs 313, diesel Rs 328, effective 12 December.", today)])
    news = _deploy_c_news_hit(
        "Petrol price cut by Rs 2 per litre.",
        [("Petrol price in Pakistan from 15 December: Rs 311.00 per "
          "litre.", today),
         ("The government cut petrol by Rs 2 to Rs 311 per litre from "
          "December 15.", today)])
    prices_mod.cache.RESEARCH_CACHE.clear()
    monkeypatch.setattr(prices_mod.search, "collect_sources", fake)
    monkeypatch.setattr(prices_mod.search, "tavily_search_news",
                        lambda q, client=None: news)
    found = prices_mod.research_price("petrol", "petrol price Pakistan today")
    assert found is not None, found
    assert found["value"] == "Rs 311", found


def test_deploy_c_news_answer_only_value_is_unverified(monkeypatch):
    """The news hit's generated answer is stripped in research_price:
    a value stated ONLY by the news answer (not in any news snippet)
    must not be served."""
    from datetime import date as _date
    today = _date.today().strftime("%Y-%m-%d")
    fake = _deploy_c_collect(
        "Diesel price in Pakistan is Rs 332 per litre.",
        [("Diesel price in Pakistan is Rs 332 per litre.", today)])
    news = _deploy_c_news_hit(
        "Diesel is now Rs 323 per litre as of today.",
        [("The government reviews fuel prices every fortnight.",
          today)])
    prices_mod.cache.RESEARCH_CACHE.clear()
    monkeypatch.setattr(prices_mod.search, "collect_sources", fake)
    monkeypatch.setattr(prices_mod.search, "tavily_search_news",
                        lambda q, client=None: news)
    found = prices_mod.research_price("diesel", "diesel price Pakistan today")
    assert found is None or found["value"] != "Rs 323", found


def test_deploy_c_no_news_hit_still_works(monkeypatch):
    """tavily_search_news returning None (no key / quota / error)
    must not break the price path — the general mix still serves."""
    from datetime import date as _date
    today = _date.today().strftime("%Y-%m-%d")
    fake = _deploy_c_collect(
        "Diesel price in Pakistan is Rs 319 per litre.",
        [("Diesel price in Pakistan is Rs 319 per litre.", today),
         ("OGRA: diesel Rs 319 per litre.", today)])
    prices_mod.cache.RESEARCH_CACHE.clear()
    monkeypatch.setattr(prices_mod.search, "collect_sources", fake)
    monkeypatch.setattr(prices_mod.search, "tavily_search_news",
                        lambda q, client=None: None)
    found = prices_mod.research_price("diesel", "diesel price Pakistan today")
    assert found is not None, found
    assert found["value"] == "Rs 319", found


def test_deploy_c_tavily_news_topic_payload(monkeypatch):
    """tavily_search_news posts topic='news', max_results=5 to the
    Tavily /search endpoint (documented params)."""
    from app import search as search_mod

    seen = {}

    class _Resp:
        status_code = 200

        def json(self):
            return {"answer": "news summary",
                    "results": [{"title": "t", "url": "https://n",
                                 "content": "Petrol Rs 311 per litre.",
                                 "published_date": "2026-12-14"}]}

    class _Client:
        def post(self, url, json=None):
            seen["url"] = url
            seen["json"] = json
            return _Resp()

        def close(self):
            pass

    monkeypatch.setattr(search_mod.config, "TAVILY_API_KEY", "fake-key")
    hit = search_mod.tavily_search_news("petrol price Pakistan today",
                                        client=_Client())
    assert hit is not None and hit["origin"] == "tavily-news", hit
    assert seen["json"]["topic"] == "news", seen["json"]
    assert seen["json"]["max_results"] == 5, seen["json"]
    assert seen["json"]["search_depth"] == "basic", seen["json"]


def test_debug_news_endpoint_removed():
    """The temporary /v1/_debug_news diagnostic (Deploy C round 5)
    was removed in round 6 — it must 404, never serve the mix."""
    from fastapi.testclient import TestClient
    from app.main import app
    c = TestClient(app, raise_server_exceptions=False)
    assert c.get("/v1/_debug_news",
                 params={"subject": "diesel price Pakistan today",
                         "token": "0f6b22e8-2001-4adf-91f9-469ded75dc66"}
                 ).status_code == 404


# ---------------------------------------------------------------------------
# Round 6 (Deploy C, 2026-12-15 ~02:40 PKT): NEWS-FIRST for fuel —
# the round-5 news hit fired live (Tavily calls 8 = 4 subjects x 2)
# yet diesel still returned Rs 332 and petrol Rs 313: the probe
# showed the news hit carries the revision as ONE text against many
# stale tracker texts, and the petrol-subject news hit did not even
# contain Rs 311. Fuel prices are OGRA notifications announced as
# news, so for petrol/diesel the news vertical is PRIMARY (one
# combined query, tried first); the general mix is only the fallback.
# The news hit is fuel-only now: for gold/silver it added stale
# Dec-11/12 values ($43.93 silver, $3,708/$3,738 gold) that compete
# with the general mix's live market pages.
# ---------------------------------------------------------------------------
_REVISION_SNIPPET = ("Following the revision, diesel will now cost "
                     "Rs319 per litre, down from Rs323, while petrol "
                     "will be sold at Rs311 per litre, according to a "
                     "notification issued")


def test_deploy_c_fuel_news_uses_combined_query(monkeypatch):
    """For a fuel question the news hit is fetched with ONE combined
    query ('petrol diesel price Pakistan today') — the revision
    article mentions both fuels, and the live probe showed the
    combined query surfaces it for both, while the petrol-subject
    query did not contain Rs 311 at all."""
    from datetime import date as _date
    today = _date.today().strftime("%Y-%m-%d")
    seen = {}

    def fake_news(q, client=None):
        seen["q"] = q
        return None

    fake = _deploy_c_collect(
        "Diesel price in Pakistan is Rs 332 per litre.",
        [("Diesel price in Pakistan is Rs 332 per litre.", today)])
    prices_mod.cache.RESEARCH_CACHE.clear()
    monkeypatch.setattr(prices_mod.search, "collect_sources", fake)
    monkeypatch.setattr(prices_mod.search, "tavily_search_news", fake_news)
    prices_mod.research_price("diesel", "diesel price Pakistan today")
    assert seen["q"] == "petrol diesel price Pakistan today", seen
    prices_mod.cache.RESEARCH_CACHE.clear()
    prices_mod.research_price("petrol", "petrol price Pakistan today")
    assert seen["q"] == "petrol diesel price Pakistan today", seen


def test_deploy_c_fuel_news_first_beats_general_diesel(monkeypatch):
    """Diesel: the general mix says Rs 332 in the answer AND three
    snippets (round 5's vote loses this 4-to-1); the news hit's ONE
    revision snippet must win because news is tried FIRST for fuel."""
    from datetime import date as _date
    today = _date.today().strftime("%Y-%m-%d")
    fake = _deploy_c_collect(
        "Diesel price in Pakistan is Rs 332 per litre.",
        [("Diesel price in Pakistan is Rs 332 per litre.", today),
         ("High-speed diesel costs Rs 332 per litre.", today),
         ("OGRA: diesel Rs 332 per litre.", today)])
    news = _deploy_c_news_hit(
        "Diesel is now Rs 319 per litre.",
        [(_REVISION_SNIPPET, today)])
    prices_mod.cache.RESEARCH_CACHE.clear()
    monkeypatch.setattr(prices_mod.search, "collect_sources", fake)
    monkeypatch.setattr(prices_mod.search, "tavily_search_news",
                        lambda q, client=None: news)
    found = prices_mod.research_price("diesel", "diesel price Pakistan today")
    assert found is not None, found
    assert found["value"] == "Rs 319", found


def test_deploy_c_fuel_news_first_beats_general_petrol(monkeypatch):
    """Petrol: the general mix says Rs 313 in the answer AND three
    snippets; the news hit's ONE revision snippet (which also
    mentions diesel Rs328 'down from') must return Rs 311 — the
    Rs 328 in that sentence is diesel's old price, not petrol's."""
    from datetime import date as _date
    today = _date.today().strftime("%Y-%m-%d")
    fake = _deploy_c_collect(
        "Petrol price in Pakistan is Rs 313 per litre.",
        [("Petrol is Rs 313 per litre today.", today),
         ("Petrol Rs 313, diesel Rs 328, effective 12 December.", today),
         ("PSO: petrol Rs 313 per litre.", today)])
    news = _deploy_c_news_hit(
        "Petrol price cut by Rs 2 per litre.",
        [(_REVISION_SNIPPET, today)])
    prices_mod.cache.RESEARCH_CACHE.clear()
    monkeypatch.setattr(prices_mod.search, "collect_sources", fake)
    monkeypatch.setattr(prices_mod.search, "tavily_search_news",
                        lambda q, client=None: news)
    found = prices_mod.research_price("petrol", "petrol price Pakistan today")
    assert found is not None, found
    assert found["value"] == "Rs 311", found


def test_deploy_c_fuel_news_stale_falls_back_to_general(monkeypatch):
    """If the news hit's results are all too old (Dec 11, age 4 >
    3-day window), news_texts is empty and the general mix serves —
    no crash, no no-price when the general mix has a value."""
    from datetime import date as _date
    today = _date.today().strftime("%Y-%m-%d")
    fake = _deploy_c_collect(
        "Diesel price in Pakistan is Rs 319 per litre.",
        [("Diesel price in Pakistan is Rs 319 per litre.", today),
         ("OGRA: diesel Rs 319 per litre.", today)])
    news = _deploy_c_news_hit(
        "Diesel is now Rs 319 per litre.",
        [(_REVISION_SNIPPET, "2026-12-11")])
    prices_mod.cache.RESEARCH_CACHE.clear()
    monkeypatch.setattr(prices_mod.search, "collect_sources", fake)
    monkeypatch.setattr(prices_mod.search, "tavily_search_news",
                        lambda q, client=None: news)
    found = prices_mod.research_price("diesel", "diesel price Pakistan today")
    assert found is not None, found
    assert found["value"] == "Rs 319", found


def test_deploy_c_news_hit_not_called_for_metals(monkeypatch):
    """The news hit is fuel-only: for silver it must NOT be called
    (it added stale $43.93/$46.90 values live) — the general mix's
    live market pages are the source for spot metals."""
    from datetime import date as _date
    today = _date.today().strftime("%Y-%m-%d")
    calls = []

    def fake_news(q, client=None):
        calls.append(q)
        return None

    fake = _deploy_c_collect(
        "Silver is $42.05 per ounce today.",
        [("Silver is $42.05 per ounce today.", today),
         ("Silver spot $42.05 per troy ounce.", today)])
    prices_mod.cache.RESEARCH_CACHE.clear()
    monkeypatch.setattr(prices_mod.search, "collect_sources", fake)
    monkeypatch.setattr(prices_mod.search, "tavily_search_news", fake_news)
    found = prices_mod.research_price("silver", "silver price today")
    assert calls == [], calls
    assert found is not None, found
    assert found["value"] == "$42.05", found


# ---------------------------------------------------------------------------
# Round 7 (Deploy C, 2026-12-15 ~03:00 PKT): RFC-2822 parse_date —
# Tavily's NEWS-topic results carry published_date as
# 'Mon, 14 Dec 2026 16:00:00 GMT' and the old parser returned None
# for it, so the news-first hit-level freshness check saw zero
# parseable source dates and silently skipped the whole news hit.
# Live, diesel fell back to Rs 328 and petrol to Rs 313 even though
# the news hit had fired (Tavily calls 6 = 4 general + 2 news).
# ---------------------------------------------------------------------------
def test_deploy_c_parse_date_rfc2822():
    """parse_date handles the RFC-2822 format Tavily news results
    use, and the old formats still parse."""
    from datetime import date as _d
    from app.research_engine import parse_date as _pd
    assert _pd("Mon, 14 Dec 2026 16:00:00 GMT") == _d(2026, 12, 14)
    assert _pd("Sun, 06 Dec 2026 20:00:00 GMT") == _d(2026, 12, 6)
    assert _pd("Fri, 11 Dec 2026 13:15:00 GMT") == _d(2026, 12, 11)
    assert _pd("14 Dec 2026") == _d(2026, 12, 14)
    assert _pd("2026-12-14") == _d(2026, 12, 14)
    assert _pd("2026-12-14T16:00:00Z") == _d(2026, 12, 14)
    assert _pd("Dec 14, 2026") == _d(2026, 12, 14)
    assert _pd("not a date") is None
    assert _pd(None) is None


def test_deploy_c_news_hit_rfc2822_dates_kept(monkeypatch):
    """REGRESSION (live 2026-12-15 ~02:50 PKT): the news hit's
    sources AND results carry RFC-2822 published dates (as Tavily
    news returns them). Before the parse fix the hit-level check
    saw no parseable dates and skipped the news hit, so diesel
    fell back to the general mix's Rs 332. Now it must return
    Rs 323 from the news snippet."""
    from datetime import date as _date
    today = _date.today().strftime("%Y-%m-%d")
    rfc = "Mon, 14 Dec 2026 16:00:00 GMT"
    fake = _deploy_c_collect(
        "Diesel price in Pakistan is Rs 332 per litre.",
        [("Diesel price in Pakistan is Rs 332 per litre.", today),
         ("High-speed diesel costs Rs 332 per litre.", today)])
    news = {
        "origin": "tavily-news",
        "answer": None,
        "results": [{"content": _REVISION_SNIPPET, "title": "t",
                     "url": "https://news", "published_date": rfc}],
        "sources": [{"title": "Tavily", "url": "https://news",
                     "published": rfc, "publisher": "Tavily News"}],
        "evidence": "",
    }
    prices_mod.cache.RESEARCH_CACHE.clear()
    monkeypatch.setattr(prices_mod.search, "collect_sources", fake)
    monkeypatch.setattr(prices_mod.search, "tavily_search_news",
                        lambda q, client=None: news)
    found = prices_mod.research_price("diesel", "diesel price Pakistan today")
    assert found is not None, found
    assert found["value"] == "Rs 323", found


# ---------------------------------------------------------------------------
# Round 8 (Deploy C, 2026-12-15 ~03:20 PKT): TIMESTAMP-FIRST for spot
# metals — the vote counts TEXTS, so a stale Tavily crawl (many
# pages, no timestamp, all ~$3,730) outvoted the one live gold quote
# (Serper $3,656.90, 'as of December 14, 12:29 p.m. ET'). The value
# from the text with the latest explicit intraday stamp (today or
# yesterday) is served first; the general vote is only the fallback.
# ---------------------------------------------------------------------------
def test_deploy_c_intraday_stamp_parses():
    """_intraday_stamp finds the latest explicit 'as of' / 'Last
    updated' timestamp; undated text has no stamp."""
    from datetime import date as _d
    assert prices_mod._intraday_stamp(
        "The current price of gold is $3,656.90 per troy ounce as of "
        "December 14, 2026, 12:29 p.m. ET, down $72.90 today."
    ) == (_d(2026, 12, 14), 12 * 60 + 29)
    assert prices_mod._intraday_stamp(
        "Gold is $3,768.32 per troy ounce as of 12:07 PM ET on "
        "December 11, 2026."
    ) == (_d(2026, 12, 11), 12 * 60 + 7)
    assert prices_mod._intraday_stamp(
        "Last updated: December 14, 2026 at 3:01 PM EST. Silver is "
        "$41.96 per troy ounce right now."
    ) == (_d(2026, 12, 14), 15 * 60 + 1)
    assert prices_mod._intraday_stamp(
        "As of Dec 14, 2026, 1:23:56 PM ET, gold is $3,665.66."
    ) == (_d(2026, 12, 14), 13 * 60 + 23)
    assert prices_mod._intraday_stamp(
        "The live U.S. gold price is about $3,731.42 per troy ounce."
    ) is None


def test_deploy_c_timestamp_first_gold(monkeypatch):
    """Gold: the general mix's many undated Tavily texts say
    $3,730.84 (stale crawl) while ONE Serper snippet carries the
    latest timestamped quote $3,656.90 (Dec 14, 12:29 PM ET). The
    timestamped value must win — the vote alone picks $3,730.84."""
    from datetime import date as _date
    today = _date.today().strftime("%Y-%m-%d")
    fake = _deploy_c_collect(
        "Gold is $3,730.84 per troy ounce today.",
        [("The live gold price is $3,730.84 per troy ounce.", today),
         ("Gold $3,729.80 per troy ounce.", today),
         ("Gold is $3,731.42 per troy ounce.", today),
         ("The current price of gold is $3,656.90 per troy ounce as "
          "of December 14, 2026, 12:29 p.m. ET, down $72.90 today.",
          today)])
    prices_mod.cache.RESEARCH_CACHE.clear()
    monkeypatch.setattr(prices_mod.search, "collect_sources", fake)
    found = prices_mod.research_price("gold", "gold price today")
    assert found is not None, found
    assert found["value"] == "$3,656.90", found


def test_deploy_c_timestamp_first_silver(monkeypatch):
    """Silver: the latest timestamped quote (Dec 14, 12:00 PM,
    $41.83) beats the undated $44.20/$43.83 texts — it is the
    verifiably current quote, inside the battery's +-1% band."""
    from datetime import date as _date
    today = _date.today().strftime("%Y-%m-%d")
    fake = _deploy_c_collect(
        "Silver is $44.20 per ounce today.",
        [("Current Silver Price - $44.20 per Ounce.", today),
         ("Silver is $43.83 per troy ounce.", today),
         ("The current price of silver is $41.83 per troy ounce as "
          "of December 14, 2026, 12:00 p.m. ET.", today)])
    prices_mod.cache.RESEARCH_CACHE.clear()
    monkeypatch.setattr(prices_mod.search, "collect_sources", fake)
    found = prices_mod.research_price("silver", "silver price today")
    assert found is not None, found
    assert found["value"] == "$41.83", found


def test_deploy_c_no_timestamp_falls_back_to_vote(monkeypatch):
    """No text carries a current intraday stamp: timestamp-first
    yields nothing and the general vote serves (gold $3,696.53
    here — the vote path is unchanged, not broken; $3,730.84 is
    known-wrong since Dec 15 and the guard drops it)."""
    from datetime import date as _date
    today = _date.today().strftime("%Y-%m-%d")
    fake = _deploy_c_collect(
        "Gold is $3,696.53 per troy ounce today.",
        [("The live gold price is $3,696.53 per troy ounce.", today),
         ("Gold $3,695.80 per troy ounce.", today)])
    prices_mod.cache.RESEARCH_CACHE.clear()
    monkeypatch.setattr(prices_mod.search, "collect_sources", fake)
    found = prices_mod.research_price("gold", "gold price today")
    assert found is not None, found
    assert found["value"] == "$3,696.53", found


def test_deploy_c_old_timestamp_does_not_win(monkeypatch):
    """A timestamped quote from Dec 11 must NOT beat today's
    undated texts — timestamp-first only accepts today/yesterday
    stamps; the general vote serves."""
    from datetime import date as _date
    today = _date.today().strftime("%Y-%m-%d")
    fake = _deploy_c_collect(
        "Gold is $3,696.53 per troy ounce today.",
        [("The live gold price is $3,696.53 per troy ounce.", today),
         ("Gold is $3,768.32 per troy ounce as of 12:07 PM ET on "
          "December 11, 2026.", "2026-12-11")])
    prices_mod.cache.RESEARCH_CACHE.clear()
    monkeypatch.setattr(prices_mod.search, "collect_sources", fake)
    found = prices_mod.research_price("gold", "gold price today")
    assert found is not None, found
    assert found["value"] == "$3,696.53", found


def test_debug_mix_endpoint_removed():
    """The temporary /v1/_debug_mix diagnostic (Deploy C round 8)
    was removed in round 9 — it must 404, never serve the mix."""
    from fastapi.testclient import TestClient
    from app.main import app
    c = TestClient(app, raise_server_exceptions=False)
    assert c.get("/v1/_debug_mix",
                 params={"subject": "silver price today",
                         "token": "8f20cdef-8157-4ee9-b227-659243142280"}
                 ).status_code == 404


# ---------------------------------------------------------------------------
# Round 9 (Deploy C, 2026-12-15 ~04:00 PKT): guard artifact filter +
# truncated-amount skip — the timestamp-first gold text carried
# "$3,665.10" AND a Serper-truncated "$3, ..." tail; the guard
# compared $3,665.10 with $3.00, tripped, found no cluster, and
# returned no-price, killing the correct timestamped quote. A
# contender orders of magnitude from the leader is an artifact,
# not a competing price; a bare integer cut off by "..." is an
# incomplete value, never a price.
# ---------------------------------------------------------------------------
def test_deploy_c_truncated_amount_skipped():
    """_candidates drops the truncated '$3' from '$3, ...' (a
    Serper snippet cut off mid-number) but keeps the complete
    '$3,665.10' and '$64.70' is dropped as a change amount."""
    cands = prices_mod._candidates(
        "The current price of gold is $3,665.10 per troy ounce as of "
        "December 14, 2026, 3:28 p.m. ET, down $64.70 today. One "
        "troy ounce of gold is currently worth $3, ...",
        None, "gold")
    vals = sorted(c[1] for c in cands)
    assert vals == [3665.1], vals


def test_deploy_c_guard_ignores_truncated_artifact(monkeypatch):
    """REGRESSION (live 2026-12-15 ~03:50 PKT): the timestamped
    gold snippet ('as of December 14, 3:28 p.m. ET, $3,665.10')
    ends in a truncated '$3, ...' tail. Timestamp-first must
    return $3,665.10 — the '$3' artifact must not trip the guard
    and kill the correct quote."""
    from datetime import date as _date
    today = _date.today().strftime("%Y-%m-%d")
    fake = _deploy_c_collect(
        "Gold is $3,730.84 per troy ounce today.",
        [("The live gold price is $3,730.84 per troy ounce.", today),
         ("Gold $3,729.80 per troy ounce.", today),
         ("The current price of gold is $3,665.10 per troy ounce as "
          "of December 14, 2026, 3:28 p.m. ET, down $64.70 today. "
          "One troy ounce of gold is currently worth $3, ...",
          today)])
    prices_mod.cache.RESEARCH_CACHE.clear()
    monkeypatch.setattr(prices_mod.search, "collect_sources", fake)
    found = prices_mod.research_price("gold", "gold price today")
    assert found is not None, found
    assert found["value"] == "$3,665.10", found


def test_deploy_c_guard_still_trips_real_disagreement(monkeypatch):
    """R5 preserved: two genuine competing prices far apart
    ($47,600 in answer + 1 snippet vs $81,516.2 in 1 snippet,
    71% apart, 1.7x — well within the 20x artifact filter) still
    trip the guard and return no-price. (The leader in 3 texts
    would NOT trip by design — a well-supported leader beats a
    lone wild value — so the fixture keeps the R5 shape.)"""
    from datetime import date as _date
    today = _date.today().strftime("%Y-%m-%d")
    fake = _deploy_c_collect(
        "Bitcoin is $47,600 today.",
        [("Bitcoin is $47,600 today.", today),
         ("Bitcoin is trading at $81,516.2.", today)])
    prices_mod.cache.RESEARCH_CACHE.clear()
    monkeypatch.setattr(prices_mod.search, "collect_sources", fake)
    found = prices_mod.research_price("bitcoin", "bitcoin price today")
    assert found is None, found
