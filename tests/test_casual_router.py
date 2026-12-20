"""Casual-chat router fix — regression tests (fix/casual-chat-router).

Owner phone failure 2026-12-20 ~07:47-07:48 PKT (app v1.16.30):
  "Pagal hai na tu"            -> film facts "Dil To Pagal Hai 1997 ..."
  "Acha kitni baat"            -> song facts "Gaana: Kitni Azid Baat Hai ..."
  "Mainy Gaana NAHI hy poocha" -> MORE song lyrics
The fix is class-level (app/casual.py — one shared definition of
"this is chat, not a fact"), wired into the router (first layer),
learn._is_casual_chat (research-guard backstop + learn queue) and
the research guard's deny list. The composer fix is en2ur past-
participle mappings for film/song credit verbs ("directed" /
"produced" used to pass through in English mid-sentence).

Run: python3 -m pytest tests/test_casual_router.py -q
"""
import sys

sys.path.insert(0, ".")

from app import casual, en2ur, learn, research_guard, router
from app import pipeline

# --- the 3 failing inputs (owner's screenshots) ----------------------
FAILING = [
    "Pagal hai na tu",
    "Acha kitni baat",
    "Mainy Gaana NAHI hy poocha",
]

# (message, expected router intent)
CASUAL_CASES = [
    ("Pagal hai na tu", "tease"),
    ("Acha kitni baat", "chat"),
    ("Mainy Gaana NAHI hy poocha", "correction"),
    ("Tu pagal hai", "tease"),
    ("Aby chutiye", "interjection"),  # pre-existing rule, must keep
    ("Ullu ka pattha", "tease"),
    ("Tu bewakoof hai", "tease"),
    ("Pagal ho gaya hai kya tu", "tease"),
    ("Bakwas band kar", "chat"),
    ("Nahi, ye ghalat hai", "correction"),
    ("Maine ye nahi poocha", "correction"),
    ("Gaana nahi chahiye", "correction"),
    ("Ye jawab ghalat hai", "correction"),
    ("Bas ab ye chhoro", "chat"),
    ("Dil to pagal hai", "chat"),
    ("Mera dil nahi kar raha", "chat"),
    ("Film dekhne ka mood nahi", "chat"),
    ("Wah kya jawab hai", "chat"),
    ("Ok fine", "chat"),
]

# Factual questions that must NEVER be swallowed by the casual rules.
FACTUAL_CONTROLS = [
    "Dil To Pagal Hai film kab aayi?",
    "Lahore ki abadi kitni hai?",
    "Kitni Azeem Baat Hai gaana kisne gaya?",
    "Pagal ka matlab kya hai?",
    "Pakistan ka capital kya hai?",
    "Mujhe nahi pata ke gold ka price kya hai",
    "Kis ka?",
    "Kya matlab?",
    "Chai mein cheeni kitni dalni chahiye?",
]

# Requests: they already route to their own (non-research) intents —
# the fix must keep those intents, never the new casual ones.
REQUEST_CONTROLS = [
    ("Gaana banao", "music_request"),
    ("Aik kahani sunao", None),  # intent varies; must not be a new one
]

# A music request is casual-routed already (music_request) — it must
# keep THAT routing, never the new correction/tease/chat intents.
MUSIC_REQUEST = "Mujhe aik gaana sunao"

DUMP_MARKERS = (
    "gaana:", "album:", "singer:", "music director:", "lyricist:",
    "yash chopra", "kavita paudwal", "jaswant singh", "kuldeep singh",
    "romantic musical film", "directed, aur produced",
    "likha gaya hai, directed", "album: tareef", "kitni azid baat",
    "dil to pagal hai 1997", "1997 indian hindi",
    "chand say poocha", "poocha chand", "ali ali", "taray bhi",
    "spotify par", "tapping se link", "link bio", "store near",
    "explore entire", "doomsday collection", "religious site",
    "pilgrimage ki jagah", "bodh gay", "wah hussain tera jawab",
    "wrong answer",
)


def test_router_casual_intents():
    for message, intent in CASUAL_CASES:
        d = router.route(message, "ur-Latn", [])
        assert d.category == "CASUAL_CONVERSATION", (message, d)
        assert d.intent == intent, (message, d)


def test_router_factual_controls_stay_factual():
    for message in FACTUAL_CONTROLS:
        d = router.route(message, "ur-Latn", [])
        assert d.category != "CASUAL_CONVERSATION", (message, d)
    d = router.route(MUSIC_REQUEST, "ur-Latn", [])
    assert d.intent == "music_request", d
    for message, intent in REQUEST_CONTROLS:
        d = router.route(message, "ur-Latn", [])
        assert d.intent not in ("correction", "tease", "chat"), (message, d)
        if intent is not None:
            assert d.intent == intent, (message, d)


def test_learn_casual_detector():
    for message in FAILING:
        assert learn._is_casual_chat(message), message
    for message in FACTUAL_CONTROLS:
        assert not learn._is_casual_chat(message), message
    # "Mujhe aik gaana sunao" / "Aik kahani sunao" are casual by the
    # PRE-EXISTING _CASUAL_RE ("sunao") — requests, never learnable
    # facts; unchanged by this fix.


def test_research_guard_denies_casual():
    for message, intent in CASUAL_CASES:
        dec = research_guard.decide_research(
            intent=intent, category="CASUAL_CONVERSATION",
            message=message, effective=message, kb_missed=True)
        assert not dec.allowed, (message, dec)


def test_en2ur_film_credits_no_english_verbs():
    lead = ("Dil To Pagal Hai is a 1997 Indian Hindi-language romantic "
            "musical film written, directed, and produced by Yash Chopra.")
    text, _coverage = en2ur.translate(lead, "ur-Latn")
    low = text.lower()
    assert "directed" not in low, text
    assert "produced" not in low, text
    assert "written" not in low, text
    assert "yash chopra" in low, text
    assert "1997" in text, text


def test_pipeline_casual_end_to_end():
    # Full local pipeline: conversational reply, zero dump markers.
    hist = [
        {"role": "user", "text": "Acha kitni baat"},
        {"role": "assistant", "text": "Gaana: Kitni Azid Baat Hai Album: "
         "Tareef Singer: Kavita Paudwal, Jaswant Singh Music Director: "
         "Kuldeep Singh Lyricist: Zameer. Aur kuch poochna hai?"},
    ]
    cases = [
        ("Pagal hai na tu", []),
        ("Acha kitni baat", []),
        ("Mainy Gaana NAHI hy poocha", hist),
        ("Tu pagal hai", []),
        ("Dil to pagal hai", []),
        ("Mera dil nahi kar raha", []),
        ("Ok fine", []),
    ]
    for message, history in cases:
        out = pipeline.run(message, "ur-Latn", history)
        ans = out.get("answer", "")
        low = ans.lower()
        assert out.get("category") == "CASUAL_CONVERSATION", (message, out)
        for mark in DUMP_MARKERS:
            assert mark not in low, (message, mark, ans)
        assert "Samajh nahi aaya" not in ans, (message, ans)
        assert ans.strip(), message
