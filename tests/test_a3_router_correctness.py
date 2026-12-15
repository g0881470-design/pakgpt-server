"""A3 Tier 1B router correctness — §2.4 canonicalize guard + §1 R-01–R-10.

The headline bug (kaise -> kaisa canonicalize rewrite, 2026-12-13)
is already fixed in app/fuzzy.py; this file LOCKS it: canonicalize
must never rewrite a Tier A question phrase or a Tier B question /
negation / greeting word. R-06/R-07 were failing on ROUTING (not
canonicalize) before the _TECH_HOWTO fix — the tests below pin the
routes too.
"""
import sys

sys.path.insert(0, ".")

from app.fuzzy import canonicalize  # noqa: E402
from app.router import route  # noqa: E402

TIER_A_PHRASES = [
    "kaise kaam karta hai",
    "kaise kaam karti hai",
    "kaise kaam karte hain",
    "kaise karein",
    "kaise karen",
    "kaise karun",
    "kaise theek karein",
    "kaise theek karen",
    "kaise calculate karein",
    "kaise nikalte hain",
    "kaise banaya jata hai",
    "kaise banta hai",
    "kaise seekhein",
    "kaise seekhen",
    "kaise seekhun",
    "kaise bhejein",
    "kaise bhejun",
    "kaise kholein",
    "kaise kholun",
    "kaise istemal karein",
    "kaise use karein",
    "kaise shuru karein",
]

TIER_B_WORDS = [
    # Question words
    "kaise", "kaisa", "kaisi", "kab", "kahan", "kidhar", "kyun",
    "kaun", "kis", "kitna", "kitni", "kitne", "kya", "konsa",
    "konsi", "kaunsa",
    # Negation
    "nahi", "nahin", "na", "mat", "bilkul nahi",
    # Greetings
    "salam", "assalamualaikum", "alhamdulillah", "acha", "theek",
    "shukriya",
]

# (message, expected category) — proposal §1, Table 1.
R_CASES = [
    ("Laptop ka WiFi kaise kaam karta hai?", "TECHNICAL"),
    ("Internet kaise kaam karta hai?", "TECHNICAL"),
    ("Email kaise bhejein?", "TECHNICAL"),
    ("Printer kaise kaam karta hai?", "TECHNICAL"),
    ("Python seekhna hai", "EDUCATIONAL"),
    ("Online payment kaise karein?", "TECHNICAL"),
    ("Phone hang ho to kaise theek karein?", "TECHNICAL"),
    ("2 ka square root kaise nikalte hain?", "MATHEMATICAL"),
    ("Mobile se video kaise banaya jata hai?", "TECHNICAL"),
    ("English kaise seekhein?", "GENERAL_KNOWLEDGE"),
]


def test_canonicalize_preserves_tier_a_phrases():
    for phrase in TIER_A_PHRASES:
        out = canonicalize(phrase)
        assert phrase in out, (
            f"canonicalize({phrase!r}) destroyed the phrase: {out!r}")


def test_canonicalize_preserves_tier_b_words():
    # The proposal's §2.4 criterion is "returns Tier B words
    # unchanged" — read as NO CROSS-WORD rewrite (the kaise -> kaisa
    # bug). One same-word spelling fold is INTENTIONAL and
    # load-bearing: "nahin" -> "nahi" (all 31 KB triggers spell it
    # "nahi", and every negation check lists both). The guard is:
    # canonicalize(word) is the word itself or its documented
    # same-word variant — NEVER a different Tier B word.
    same_word_variant = {"nahin": "nahi"}
    tier_b = set(TIER_B_WORDS)
    for word in TIER_B_WORDS:
        out = canonicalize(word).strip()
        allowed = {word, same_word_variant.get(word, word)}
        assert out in allowed, (
            f"canonicalize({word!r}) rewrote the word: {out!r}")
        assert out not in (tier_b - allowed), (
            f"canonicalize({word!r}) became a different Tier B word: {out!r}")


def test_r_cases_route_correctly():
    for message, want in R_CASES:
        got = route(message, "ur-Latn", []).category
        assert got == want, f"{message!r}: got {got}, want {want}"


def test_advice_shape_still_reaches_chat():
    # The 1e19 guard must NOT swallow genuine personal advice:
    # "kaise behtar karein" has no contiguous Tier A phrase.
    got = route("Neend kaise behtar karein?", "ur-Latn", []).category
    assert got == "CASUAL_CONVERSATION", f"got {got}"
