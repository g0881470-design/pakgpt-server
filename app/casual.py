"""Casual/social input classifier — ONE definition of "this is chat,
not a fact", shared by every layer that must not treat a chat turn
as a factual question.

Owner phone failure 2026-12-20 ~07:47-07:48 PKT (app v1.16.30):
  "Pagal hai na tu"            -> film facts "Dil To Pagal Hai 1997 ..."
  "Acha kitni baat"            -> song facts "Gaana: Kitni Azid Baat Hai ..."
  "Mainy Gaana NAHI hy poocha" -> MORE song lyrics
Root cause: no intent classification for casual/social input. The
router's scored fallback labelled all three GENERAL_KNOWLEDGE /
"question" (conf 0.5); learn._is_casual_chat missed all three too,
so the research guard allowed a live search on the song/film title
words and the composer stitched the Wikipedia lead into broken
Roman Urdu ("likha gaya hai, directed, aur produced Yash Chopra se").

Three classes, all shape-based (never a per-question list):
  1. META-CORRECTION — the user corrects what the app just said or
     did ("gaana nahi poocha", "ye ghalat hai"). A correction is
     acknowledged, never treated as a new query on its own keywords.
  2. TEASE — playful teasing / insult addressed at the app
     ("pagal hai na tu", "tu bewakoof hai", "ullu ka pattha").
  3. CASUAL FRAGMENT — a short message (<= 5 words) with no request
     verb, no "?", and nothing left after stripping address tails,
     acknowledgement words, question words and vague words
     ("acha kitni baat", "dil to pagal hai", "mera dil nahi kar
     raha", "film dekhne ka mood nahi", "wah kya jawab hai",
     "ok fine", "bas ab ye chhoro", "bakwas band kar").

Guards (a real question must never be swallowed):
  - A definition shape ("ka matlab", "kya hai", "what is") is a
    fact: "Pagal ka matlab kya hai?" stays factual.
  - A reference word ("kis", "kaun", "kahan", "kab", "kyun",
    "kaise") is a follow-up: "Kis ka?" stays a follow-up.
  - A request verb ("batao", "sunao", "banao", "chahiye") is a
    request: "Mujhe aik gaana sunao" stays a music request.
  - A "?" marks a real question: the fragment rule never fires on
    one (the tease rule may — "Pagal ho gaya hai kya tu?" is
    teasing even with a "?").

Callers pass the CANONICALIZED norm (router._norm + fuzzy.
canonicalize, or learn's canonicalized text) — spelling variants
("nhi"/"nahin" -> "nahi", "poochha" kept as-is) are already folded
there, so the patterns below match canonical forms only. All
functions are pure and never raise.
"""
from __future__ import annotations

import re

# --- teasing / insult words (addressed at the app, or bare) -------
_TEASE_WORDS = (
    "pagal", "pagalpan", "chutiya", "chutiye", "bewakoof", "bewaqoof",
    "bewaquf", "ullu", "gadha", "nalaiq", "nalayak", "buddhu",
    "jahil", "stupid", "idiot", "dumb",
)

# --- meta-correction: "I didn't ask / say / want X", "this is wrong" -
_CORRECTION_VERBS = (
    "poocha", "poochha", "pooch", "bola", "kaha", "chahiye",
    "batao", "btao", "sunao", "suna", "manga", "mangi",
)
_GHALAT_RES = (
    r"ghalat\s+(hai|hy|jawab|bola|bataya|bata)",
    r"(ye|yeh)\s+ghalat\b",
    r"\bjawab\s+ghalat\b",
    r"\bghalat\s+jawab\b",
)

# --- definition shape: a question ABOUT a word, never casual -------
_DEFINITION_RES = (
    r"\bka\s+matlab\b", r"\bmatlab\s+kya\b", r"\bkya\s+hai\b",
    r"\bkya\s+hota\s+hai\b", r"\bkya\s+hoti\s+hai\b",
    r"\bwhat\s+is\b", r"\bwhat\s+does\b", r"\bmeans\b",
    r"\bmean\s+karta\b",
)

# --- reference words: a follow-up pointing at something else -------
_REFERENCE_WORDS = (
    "kis", "kaun", "kon", "konsa", "kaunsa", "kaunsi", "kaunse",
    "kahan", "kab", "kyun", "kyon", "kaise", "kese", "kaisa",
    "kaisi", "kin",
)

# --- request verbs: the message asks for something -----------------
_REQUEST_VERBS = (
    # Content requests ("batao", "sunao", "banao", ...) — a message
    # carrying one is a request, never a casual fragment. "kar" /
    # "do" / "suno" are deliberately ABSENT: "band kar" (stop it),
    # "acha suno" (okay, listen) and "mera dil nahi kar raha" are
    # chat, not requests — "kar" alone is a statement verb, and
    # "suno" is an attention word, not a content request.
    "batao", "btao", "bata", "sunao", "suna", "banao",
    "bnao", "likho", "likh", "dikhao", "dikha", "chahiye",
    "karo", "bhejo", "bhej",
)

# --- fragment rule: words that carry no factual content ------------
_ACK_WORDS = (
    "acha", "achha", "accha", "theek", "sahi", "bilkul", "haan",
    "han", "ji", "yes", "yeah", "yep", "hmm", "hmmm", "ok", "okay",
    "okey", "fine", "good", "great", "chalo", "na", "bas", "no",
    "problem", "koi", "nahi", "nahin", "nhi",
)
_QUESTION_WORDS = (
    "kya", "kia", "kitni", "kitna", "kitne",
)
_STRIP_WORDS = (
    "ka", "ki", "ke", "ko", "mein", "main", "me", "par", "per",
    "tak", "bhi", "toh", "to", "hi", "ya", "aur", "ne", "na",
    "tha", "thi", "the", "hai", "hain", "ho", "hu", "hun", "hoon",
    "hon", "hoga", "hogi", "hota", "hoti", "hote", "hua", "hui",
    "mera", "meri", "mere", "tum", "aap", "tu", "tera", "teri",
    "yeh", "ye", "wo", "woh", "is", "us", "iska", "iski", "uska",
    "uski", "ab", "mujhe", "dost", "bhai", "jan", "brother", "bro",
    "raha", "rahi", "rahe", "kar", "band", "suno", "dekho",
)
_VAGUE_WORDS = (
    # Vague nouns / mood words: "baat", "dil", "mood", "jawab" name
    # no fact. Media words ("film", "gaana") are vague ONLY as a
    # bare mention — "gaana sunao" / "film kab aayi" are requests /
    # questions and are excluded by the request-verb / "?" guards.
    "baat", "cheez", "jawab", "dil", "mood", "pagal", "film",
    "gaana", "gana", "geet", "wah", "bakwas", "dekhne", "dekhna",
    "chhoro", "chhodo", "chhor", "chhod",
)


def _pad(text: str) -> str:
    return " " + " ".join((text or "").split()) + " "


def _has_word(padded: str, word: str) -> bool:
    return (" " + word + " ") in padded


def _has_any_word(padded: str, words) -> bool:
    return any(_has_word(padded, w) for w in words)


def _has_pattern(padded: str, pattern: str) -> bool:
    return re.search(pattern, padded) is not None


def _is_definition(padded: str) -> bool:
    return any(_has_pattern(padded, p) for p in _DEFINITION_RES)


def is_meta_correction(norm: str) -> bool:
    """True when the user corrects the app ("gaana nahi poocha",
    "ye ghalat hai") — acknowledge it, never re-query its keywords.

    "nahi pata" is NOT a correction (it is "I don't know", owned
    by the dont-know rule): "pata" is deliberately absent from the
    correction verbs.
    """
    try:
        t = _pad(norm)
        if _is_definition(t):
            return False
        if any(_has_pattern(t, p) for p in _GHALAT_RES):
            return True
        if _has_word(t, "nahi") and _has_any_word(t, _CORRECTION_VERBS):
            return True
        # Leading "nahi, ye/wo ..." — "No, this (isn't it)".
        if re.match(r"\s*nahi\s+(ye|yeh|wo|woh|is|us)\b", t):
            return True
        return False
    except Exception:
        return False


def is_tease(norm: str) -> bool:
    """True for playful teasing / insult at the app ("pagal hai na
    tu", "tu bewakoof hai", "ullu ka pattha"). A definition about
    the tease word ("Pagal ka matlab kya hai?") is a fact, never
    a tease."""
    try:
        t = _pad(norm)
        if _is_definition(t):
            return False
        if not _has_any_word(t, _TEASE_WORDS):
            return False
        words = t.split()
        # Shape A: addressed at the app ("tu"/"tum" + tease word).
        if _has_any_word(t, ("tu", "tum")):
            return True
        # Shape B: a bare tease phrase, <= 3 words ("ullu ka pattha").
        if len(words) <= 3:
            return True
        return False
    except Exception:
        return False


def is_casual_fragment(norm: str) -> bool:
    """True for a short message (<= 5 words) with no request verb,
    no "?", no reference word, and nothing left after stripping
    address tails, acknowledgement words, question words and vague
    words ("acha kitni baat", "dil to pagal hai", "mera dil nahi
    kar raha", "film dekhne ka mood nahi", "wah kya jawab hai",
    "ok fine", "bas ab ye chhoro", "bakwas band kar")."""
    try:
        raw = (norm or "").strip()
        if not raw or "?" in raw or "؟" in raw:
            return False
        t = _pad(raw)
        if _has_any_word(t, _REFERENCE_WORDS):
            return False
        if _has_any_word(t, _REQUEST_VERBS):
            return False
        if _is_definition(t):
            return False
        words = t.split()
        if len(words) > 5:
            return False
        drop = (set(_ACK_WORDS) | set(_QUESTION_WORDS)
                | set(_STRIP_WORDS) | set(_VAGUE_WORDS))
        return all(w in drop for w in words)
    except Exception:
        return False


def is_casual_social(norm: str) -> bool:
    """True when the input is casual/social chat, not a factual
    question — any of the three classes above."""
    try:
        return (is_meta_correction(norm) or is_tease(norm)
                or is_casual_fragment(norm))
    except Exception:
        return False
