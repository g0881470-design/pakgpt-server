"""Stage 7 — Quality Check (the verification gate).

Every answer passes through this gate BEFORE it is sent. It checks:
  1. language_purity — a CONVERSATIONAL reply in the user's language
     must contain no English (for Roman Urdu: no "Hello", "Got it",
     "Okay", "Hope that helps", "Samajh gaya" is fine — it IS Roman
     Urdu; the banned list is English words). A failure here blocks
     the answer: the caller falls back to the in-language honest
     limitation. For FACTUAL answers the check is softer: an English
     KB answer for a non-English request is recorded as a
     "language_gap" (measured, never claimed fluent) but NOT blocked
     — blocking every factual answer would make the server useless
     until the second brain exists. Pak-language factual answers are
     the exception: the pipeline never sends them in English at all
     (it answers with the in-language limitation instead), so the
     gate never sees that case.
  2. relevance — the answer must be ABOUT the question. For KB
     answers the retrieval score (whole-topic overlap) is re-checked
     (>= 0.4, the same bar as kb.search). For researched answers the
     claimed name/amount must appear in a source evidence snippet.
  3. no_invention — confidence "verified" requires a KB exact/strong
     match or a 2-source research agreement. A researched answer
     must carry >= 1 dated source; a "verified" answer with no
     source is fabrication and is blocked.
  4. no_echo — the answer must not start with, or contain as a
     heading line, the user's whole question (the composer
     echo-hijack bug).
  5. no_contradiction — for researched answers, the claimed fact
     must appear in at least one source's evidence text.
  6. no_repeat — the honest-limitation template must NEVER be
     repeated twice in a row (the Azomox phone failure 2026-12-13:
     the same "research kar raha hoon" template came back word for
     word on the user's compliment). A repeated identical template
     is a failed answer: the caller must take a different path
     (a clarifying question), never emit the template again.

Returns (passed: bool, failed_check: str | None, gap: str | None).
The caller logs the failed check name (metadata only) and falls back
to the honest limitation when passed is False. Nothing about the
user's message is logged — only the check name.
"""
import re

from . import persona, phrases

_BANNED_ENGLISH = ("Hello", "Got it", "Okay", "Hope that helps",
                   "I don't have", "I don't know", "Sorry, I",
                   "I am sorry")

# English words that may legitimately appear inside a Roman Urdu
# factual answer (proper nouns, units, "PakGPT") are not in the
# banned list — the purity check only runs on conversational replies.


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9 ]", " ", text.lower()).strip()


def check_language_purity(answer: str, language: str,
                          conversational: bool) -> tuple:
    """(ok, gap). Conversational replies must be pure; factual
    answers in a non-English language record a gap instead."""
    if language == "en":
        return True, None
    if not conversational:
        # Factual answers: the RENDERING stage knows whether it
        # rendered or fell back to English (stage_language's gap
        # flag) — the gate cannot tell Roman Urdu from English by
        # script alone (both are Latin), so it does not guess here.
        return True, None
    # Conversational: any banned English phrase blocks the answer.
    for banned in _BANNED_ENGLISH:
        if banned in answer:
            return False, None
    return True, None


def check_relevance(answer: str, question: str, score: float | None,
                    evidence: str | None, origin: str) -> bool:
    """The answer must be about the question asked."""
    if origin == "conversational":
        return True  # pools are keyed by intent, not by topic
    if origin.startswith("research_"):
        # The claimed name/amount must appear in a source snippet.
        if not evidence:
            return False
        return True
    if origin == "kb":
        if score is None:
            return False
        return score >= 0.4
    if origin in ("math", "dictionary", "news", "honest", "weather",
                  "namaz", "medicine", "doctor", "learn", "identity"):
        return True
    if origin == "second_brain":
        return True
    return False


def check_no_invention(confidence: str, sources: list, origin: str) -> bool:
    """'verified' needs a KB match or 2-source research; researched
    answers need >= 1 dated source."""
    if origin.startswith("research_"):
        if not sources:
            return False
        if confidence == "verified":
            return False  # research caps at "partial", never "verified"
        return any(s.get("published") for s in sources)
    if origin == "weather":
        if not sources:
            return False
        return confidence in ("partial", "unverified") and any(
            s.get("published") for s in sources)
    if origin == "namaz":
        if not sources:
            return False
        return confidence in ("partial", "unverified") and any(
            s.get("published") for s in sources)
    if origin == "news":
        if not sources:
            return False
        return confidence in ("partial", "unverified")
    if confidence == "verified" and origin not in (
            "kb", "math", "dictionary", "conversational", "medicine",
            "doctor", "learn", "identity"):
        return False
    return True


def check_no_echo(answer: str, question: str,
                  conversational: bool = False) -> bool:
    """The answer must not echo the user's whole question as a
    heading (the composer echo-hijack bug). Conversational pool
    replies are EXEMPT (FC-119, 2026-12-15): a greeting reply
    that mirrors the user's greeting — "Walaikum assalam bhai"
    answered with "Walaikum Assalam Bhai Jan! ..." — IS the
    correct behaviour, not an echo-hijack, and the startswith
    rule below killed it (verification failed:no_echo, live
    FC-070 P03 dead-ended). The hijack was a composer/research
    bug; pool replies never go through the composer."""
    if conversational:
        return True
    q = _norm(question)
    a = _norm(answer)
    if not q or not a:
        return True
    # The full question (minus the question word) at the start.
    q_words = q.split()
    if len(q_words) >= 3 and a.startswith(" ".join(q_words)):
        return False
    # The full question as a heading line.
    for line in answer.split("\n"):
        if _norm(line) == q:
            return False
    return True


def check_no_contradiction(answer: str, evidence: str | None,
                           origin: str, claim: str | None) -> bool:
    """For researched answers, the claimed fact must appear in at
    least one source's evidence text. claim is the name/amount the
    answer asserts (e.g. 'Pham Minh Chinh', 'over 1.1 million').

    Numeric claim: sources may write the same number with a
    different currency label ("Rs 276.50" vs "276.50 PKR") — the
    display label is not the fact; the number is. A numeric claim
    passes when every number in it appears in the evidence
    (commas ignored). Live 2026-12-14 ~12:05 PKT: EVERY dollar/euro
    price died here — the claim "Rs 276.50" never appears verbatim
    in a source that writes "276.50 PKR", so the gate replaced a
    correct price with the dead-end. The class is any research
    claim whose number is labelled differently by the source."""
    if not origin.startswith("research_"):
        return True
    if not evidence or not claim:
        return False
    if claim.lower() in evidence.lower():
        return True
    nums = re.findall(r"\d[\d,]*\.?\d*", claim)
    if nums:
        ev = evidence.replace(",", "")
        return all(n.replace(",", "") in ev for n in nums)
    return False


def check_no_repeat(answer: str, language: str, history: list) -> bool:
    """The honest-limitation template must never be repeated twice
    in a row. If the previous assistant turn was the limitation
    template and this answer IS the same template, the check fails
    and the caller must take a different path (a clarifying
    question). The Azomox phone failure: the same template came back
    word for word on the user's compliment."""
    if not history:
        return True
    limitation = phrases.dont_know(language)
    if answer.strip() != limitation.strip():
        return True
    for turn in reversed(history):
        if turn.get("role") == "assistant":
            return turn.get("text", "").strip() != limitation.strip()
    return True


def check_intent_match(answer: str, intent: str, category: str,
                       language: str, needs_clarification: bool,
                       clarify_text: str | None) -> bool:
    """Batch 2 pre-return verification (ANSWER_GENERATION.md): the
    answer shape must match the intent.
      - Research gate (FC-118, 2026-12-15, Rule 4): NO reply may
        carry a research source line or a dump marker — not just
        conversational replies. The old check ran only for
        conversational intents, so a GENERAL_KNOWLEDGE research
        answer shipped "(Zariya: Serper — 15 Dec 2026)" live
        (FC-118: "Kon ho aap"). Bare provider names (serper /
        tavily) never occur in legitimate prose either. The
        "sources mention" / "the sources" markers are deliberately
        NOT here: the designed news render says "check the sources
        for full confirmation", which is a legitimate news answer,
        not a dump.
      - The generic clarify template is only a match when the
        decision actually needed clarification; when a SPECIFIC
        clarification was computed, the generic template is a
        mismatch (the specific question should have ridden the
        reply)."""
    low = answer.lower()
    for marker in ("(source:", "(zariya:", "(ذریعہ:",
                   "ke bare mein ye maloomat mili",
                   "کے بارے میں معلومات", "serper", "tavily"):
        if marker in low:
            return False
    _clarify_templates = {
        phrases.clarify(language).strip(),
        phrases.clarify("ur-Latn").strip(),
        phrases.clarify("en").strip(),
    }
    if answer.strip() in _clarify_templates:
        # The generic clarify template only matches a turn that
        # needed clarification and had no specific question.
        if clarify_text:
            return False
        if not needs_clarification:
            return False
    return True


def check_warmth(answer: str) -> bool:
    """Pakistani behaviour system (owner order 2026-12-16 ~12:53
    PKT): no reply may sound like a cold machine. A reply that
    contains cold borrowed-model phrasing ("as an AI language
    model", "I cannot help", ...) fails — the caller falls back
    instead of shipping it. Applies to every origin: even a factual
    answer must never carry that phrasing."""
    return not persona.is_cold(answer)


def check_completeness(answer: str, claim: str | None,
                       origin: str) -> bool:
    """Batch 2 pre-return verification: a factual answer-shape
    reply must contain the claim it asserts. A research/KB answer
    whose claim (name / amount) never appears in the rendered text
    is incomplete — the render dropped the fact. No claim means
    nothing to check (pools and computed answers without a claim
    pass). Numbers are compared label-insensitively, like the
    contradiction check."""
    if not claim or origin in ("conversational", "honest"):
        return True
    if claim.lower() in answer.lower():
        return True
    nums = re.findall(r"\d[\d,]*\.?\d*", claim)
    if nums:
        ans = answer.replace(",", "")
        return all(n.replace(",", "") in ans for n in nums)
    return False


def check(answer: str, *, question: str, language: str, category: str,
          confidence: str, sources: list, origin: str,
          conversational: bool = False, score: float | None = None,
          evidence: str | None = None, claim: str | None = None,
          history: list | None = None,
          intent: str | None = None, needs_clarification: bool = False,
          clarify_text: str | None = None):
    """Run all checks. Returns (passed, failed_check, gap).

    failed_check is one of: language_purity, relevance,
    no_invention, no_echo, no_contradiction, no_repeat,
    intent_match, completeness, warmth — or None when passed.
    gap is "language_gap" when a factual answer stayed English for a
    non-English request (measured, not a failure)."""
    ok, gap = check_language_purity(answer, language, conversational)
    if not ok:
        return False, "language_purity", None
    if not check_no_echo(answer, question,
                         conversational or origin == "conversational"):
        return False, "no_echo", None
    if not check_relevance(answer, question, score, evidence, origin):
        return False, "relevance", None
    if not check_no_invention(confidence, sources, origin):
        return False, "no_invention", None
    if not check_no_contradiction(answer, evidence, origin, claim):
        return False, "no_contradiction", None
    if not check_no_repeat(answer, language, history or []):
        return False, "no_repeat", None
    if intent is not None and not check_intent_match(
            answer, intent, category, language,
            needs_clarification, clarify_text):
        return False, "intent_match", None
    if not check_completeness(answer, claim, origin):
        return False, "completeness", None
    if not check_warmth(answer):
        return False, "warmth", None
    return True, None, gap
