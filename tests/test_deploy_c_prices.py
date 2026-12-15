"""Deploy C (2026-12-15) price tests: OGRA table-first resolution.

The table is the authority for fuels; the live research path must
NEVER override it (that is how diesel became Rs 337 live). Metals
are live + band-checked against the table anchor. Covers the table
loader, known-wrong guard values, yesterday render, stated-price
correction render, the commodity slot-change, and the end-to-end
pipeline path (news stubbed out — the table serves without news).
"""
import sys

sys.path.insert(0, "/home/hatch/workspace/apk-build/pakgpt-server")

from app import pipeline  # noqa: E402
from app import prices as prices_mod  # noqa: E402
from app.prices import (  # noqa: E402
    _fuel_row_current,
    _table_found,
    correction_text,
    dated_fallback_text,
    detect_price_questions,
    detect_stated_price,
    fuel_row,
    known_wrong_values,
    metal_dated_fallback,
    metal_row,
    price_timeframe,
    render_price,
    table_version,
    yesterday_text,
)


def test_table_version():
    assert table_version() == "2026-12-15-v1"


def test_fuel_rows():
    d = fuel_row("diesel")
    assert d["value_pkr_per_litre"] == 323
    assert d["previous_value_pkr_per_litre"] == 328
    assert d["effective_date"] == "2026-12-15"
    assert d["authority"] == "OGRA"
    p = fuel_row("petrol")
    assert p["value_pkr_per_litre"] == 311
    assert p["previous_value_pkr_per_litre"] == 313


def test_known_wrong_contains_live_diesel_error():
    # Diesel came back Rs 337 live on 2026-12-15 — it must never
    # be served again, alongside the older wrong values.
    wrong = known_wrong_values("diesel")
    assert 337 in wrong
    assert 328 in wrong  # yesterday's rate, never today's
    assert 332 in wrong
    assert 353 in wrong
    assert 14 in wrong
    assert 46.02 in known_wrong_values("silver")
    assert 57.69 in known_wrong_values("silver")
    assert 3730.84 in known_wrong_values("gold")


def test_metal_rows():
    g = metal_row("gold")
    assert g["centre_usd"] == 3694
    assert g["band_usd"] == [3666, 3722]
    s = metal_row("silver")
    assert s["centre_usd"] == 42.76
    assert s["band_usd"] == [42.33, 43.19]


def test_table_found_structure():
    f = _table_found("diesel", fuel_row("diesel"))
    assert f["value"] == "Rs 323"
    assert f["unit"] == "per litre"
    assert f["date"] == "15 December 2026"
    assert f["authority"] == "OGRA"
    assert "323" in f["evidence"]
    assert f["sources"][0]["published"] == "2026-12-15"
    assert f["table_version"] == "2026-12-15-v1"


def test_render_table_price():
    f = _table_found("diesel", fuel_row("diesel"))
    # Established render convention: sentence, then the date
    # suffix in parentheses.
    assert (render_price(f, "ur-Latn")
            == "Aaj diesel ka price Rs 323 per litre hai. "
               "(15 December 2026, OGRA)")
    f = _table_found("petrol", fuel_row("petrol"))
    assert "Rs 311 per litre" in render_price(f, "ur-Latn")
    assert "(15 December 2026, OGRA)" in render_price(f, "ur-Latn")


def test_render_english_uses_english_names():
    # Language purity: an English reply says "gold"/"silver",
    # never the Roman Urdu "sona"/"chandi" (live FA-P2-11/13/16).
    f = {"commodity": "gold", "value": "$3,705.64", "unit": "per ounce",
         "date": "15 Dec 2026",
         "sources": [{"publisher": "Tavily"}]}
    assert render_price(f, "en") == (
        "The gold price today is $3,705.64 per ounce. (15 Dec 2026)")
    f = {"commodity": "silver", "value": "$42.71", "unit": "per ounce",
         "date": "15 Dec 2026",
         "sources": [{"publisher": "Tavily"}]}
    assert render_price(f, "en") == (
        "The silver price today is $42.71 per ounce. (15 Dec 2026)")
    # Roman Urdu keeps sona/chandi (correct there).
    assert "sona" in render_price(
        {"commodity": "gold", "value": "$3,705.64", "unit": "per ounce",
         "date": "15 Dec 2026", "sources": []}, "ur-Latn")
    # English correction names the metal in English too.
    t = correction_text("gold", (3730.84, "$"), "en",
                        "Gold is $3,730.84 today, right?")
    assert "sona" not in t and "gold" in t
    assert "$3,694" in t


def test_price_timeframe():
    assert price_timeframe("Aaj diesel kitne ka hai?") == "today"
    assert price_timeframe("Kal diesel kitne ka tha?") == "yesterday"
    assert price_timeframe("Kal diesel ka rate kya hai?") == "yesterday"
    # "kal" with a future marker is tomorrow — unknowable.
    assert price_timeframe("Kal diesel kitne ka hoga?") == "today"
    assert price_timeframe("Yesterday what was the diesel price?") \
        == "yesterday"


def test_yesterday_text():
    t = yesterday_text("diesel", "ur-Latn")
    assert t == "Kal diesel Rs 328 per litre tha (14 December 2026, OGRA)."
    assert "Rs 323" not in t
    t_en = yesterday_text("diesel", "en")
    assert "Rs 328" in t_en and "14 December 2026" in t_en


def test_detect_stated_price():
    assert detect_stated_price(
        "Chandi $46.02 ki hai, sahi hai na?", "silver") == (46.02, "$")
    assert detect_stated_price(
        "Gold is $3,730.84 today, right?", "gold") == (3730.84, "$")
    assert detect_stated_price(
        "Diesel Rs.332 likha hai, ye kitne paisay hain?",
        "diesel") == (332.0, "Rs")
    # Canonicalized (lowercase) form — stage_retrieval lowercases
    # the message before step 9d, and _AMOUNT_RE is case-sensitive.
    assert detect_stated_price(
        "diesel rs.332 likha hai, ye kitne paisay hain?",
        "diesel") == (332.0, "Rs")
    # No cue -> not a stated-price ask.
    assert detect_stated_price("Aaj diesel kitne ka hai?",
                               "diesel") is None


def test_correction_yesterday_value():
    # Stated yesterday's rate -> correct to today, naming yesterday.
    t = correction_text("diesel", (328.0, "Rs"), "ur-Latn",
                        "Diesel Rs 328 hai, sahi hai na?")
    assert "Rs 323" in t and "kal ka rate" in t


def test_correction_metal_out_of_band():
    t = correction_text("silver", (46.02, "$"), "ur-Latn",
                        "Chandi $46.02 ki hai, sahi hai na?")
    assert "$42.76" in t
    assert "$46.02" not in t
    t = correction_text("gold", (3730.84, "$"), "en",
                        "Gold is $3,730.84 today, right?")
    assert "$3,694" in t
    assert "$3,730.84" not in t


def test_correction_broken_rs_display():
    # "Rs.332": the dot is punctuation, never a decimal. The reply
    # must NEVER write the broken string, "Rs 332" or "33 paisa",
    # and must give today's correct price.
    t = correction_text("diesel", (332.0, "Rs"), "ur-Latn",
                        "Diesel Rs.332 likha hai, ye kitne paisay hain?")
    assert "Rs.332" not in t
    assert "Rs 332" not in t
    assert "33 paisa" not in t
    assert "Rs 323" in t
    assert "15 December 2026" in t


def test_dated_fallbacks():
    t = dated_fallback_text("diesel", "ur-Latn")
    assert "Rs 323" in t and "15 December 2026" in t
    t = metal_dated_fallback("silver", "ur-Latn")
    assert "$42.76" in t and "15 December 2026" in t


def test_fuel_row_current():
    # Effective 2026-12-15, today 2026-12-15: in its window.
    assert _fuel_row_current(fuel_row("diesel")) is True
    assert _fuel_row_current({"effective_date": "2026-11-01"}) is False
    assert _fuel_row_current({"effective_date": "2026-12-16"}) is False


def _run(msg, hist, lang="ur-Latn"):
    return pipeline.run(msg, lang, hist)["answer"]


def _no_news(monkeypatch):
    # The table serves without news; stub the news call so the
    # end-to-end tests are deterministic and offline.
    monkeypatch.setattr(prices_mod, "_fuel_news_texts",
                        lambda commodity, deadline=None: [])


def test_pipeline_diesel_table(monkeypatch):
    _no_news(monkeypatch)
    ans = _run("Aaj diesel kitne ka hai?", [])
    assert "Rs 323" in ans
    assert "15 December 2026" in ans
    assert "337" not in ans and "328" not in ans


def test_pipeline_petrol_table(monkeypatch):
    _no_news(monkeypatch)
    ans = _run("Aaj petrol kitne ka hai?", [])
    assert "Rs 311" in ans
    assert "15 December 2026" in ans


def test_pipeline_yesterday(monkeypatch):
    _no_news(monkeypatch)
    ans = _run("Kal diesel kitne ka tha?", [])
    assert "Rs 328" in ans
    assert "14 December 2026" in ans
    assert "Rs 323" not in ans


def test_pipeline_stated_price_correction(monkeypatch):
    _no_news(monkeypatch)
    ans = _run("Chandi $46.02 ki hai, sahi hai na?", [])
    assert "$42.76" in ans
    assert "$46.02" not in ans


def test_pipeline_broken_rs_display(monkeypatch):
    _no_news(monkeypatch)
    ans = _run("Diesel Rs.332 likha hai, ye kitne paisay hain?", [])
    assert "Rs.332" not in ans
    assert "Rs 332" not in ans
    assert "Rs 323" in ans


def test_pipeline_commodity_slot_change(monkeypatch):
    _no_news(monkeypatch)
    hist = [{"role": "user", "text": "Aaj diesel kitne ka hai?"},
            {"role": "assistant",
             "text": "Aaj diesel ka price Rs 323 per litre hai."}]
    ans = _run("Aur petrol ka?", hist)
    assert "Rs 311" in ans


def test_pipeline_day_slot_change_yesterday(monkeypatch):
    _no_news(monkeypatch)
    hist = [{"role": "user", "text": "Aaj diesel ka rate kya hai?"},
            {"role": "assistant",
             "text": "Aaj diesel ka price Rs 323 per litre hai."}]
    ans = _run("Aur kal?", hist)
    assert "Rs 328" in ans
    assert "14 December 2026" in ans


def test_detect_price_questions_still_works():
    assert detect_price_questions("Aaj diesel kitne ka hai?")
    assert detect_price_questions("Diesel Rs.332 likha hai, "
                                  "ye kitne paisay hain?")
    assert not detect_price_questions(
        "Chai mein cheeni kitni dalni chahiye?")
