"""Research Decision Gate (Critical Intelligence Repair, Batch 1,
2026-12-15; owner-approved 2026-12-15 ~06:28 PKT).

Research is a DECISION now, not a silent default. decide_research()
runs the 5 pre-execution checks (audit RESEARCH_GUARDRAILS.md §3)
and is called from exactly one place: pipeline step 11b. No other
code path may call research_engine.research_question for a user
question. Never raises; a denial is a normal outcome, not an error.

The 5 checks:
  1. Explicit request? (RESEARCH_REQUEST intent, an explicit marker,
     or a CURRENT_AFFAIRS/BREAKING_NEWS category.) A bare factual
     question is only researchable after a KB miss (check 3) — it
     is *allowed*, not *explicit*; the trace records which.
  2. Intent allows research at all (hard-deny list).
  3. The KB must have missed (research is the fallback).
  4. The question must be factual and researchable (a distinctive
     subject exists).
  5. The query is validated against the intent: every content token
     comes from the current message (or the recorded follow-up
     resolution), and it shares a content token with the message.
"""
import re
from dataclasses import dataclass

from . import research as _research

# Intents that may NEVER reach research (hard deny — audit §3).
_DENY_INTENTS = {
    "capability_question", "diagram_request", "image_request",
    "coding_request", "creative_request", "greeting", "acknowledge",
    "interjection", "praise", "compliment", "feelings", "farewell",
    "doing", "whats_up", "joke_request", "dua_request", "music_request",
    "video_request", "playback", "link_request", "payment_request",
    "opinion", "complaint", "source_question", "repeat_request",
    "negated_learn_request", "clarification_request",
    # fix/casual-chat-router (2026-12-20): the router's new casual
    # intents — a correction, teasing, or casual chat turn — must
    # never reach research either (belt-and-braces: step 11b only
    # calls the gate for factual categories / "question" intent,
    # but a mis-routed casual turn must still be denied here).
    "correction", "tease", "chat",
    # FC-106 (2026-12-15): a question about PakGPT's OWN features
    # must never be researched — the web does not know what PakGPT
    # can do (the intent engine + step 0h answer it from the
    # curated list; this is the backstop if the intent is missed).
    "self_features",
    # FC-108 follow-up (2026-12-15): a question about the USER's own
    # life must never be researched either — the web does not know
    # the user's brother, mother or friend, and a Serper dump about
    # them is the exact LEARN, DON'T DUMP violation.
    "personal_advice",
}

_EXPLICIT_MARKERS = (
    "search", "latest", "current", "today", "aaj", "taaza", "taza",
    "news", "khabar", "khabrein", "google", "internet par", "dhoondo",
)

# A subject that is only a capability verb + a generic noun ("create
# diagram" with no topic) is not researchable — it is a request for
# an artifact, not a fact.
_CAPABILITY_VERBS = {"create", "creates", "created", "make", "makes",
                     "build", "generate", "draw", "design",
                     # 2026-12-16 (live "video edit" dump): "edit"
                     # is a capability verb too.
                     "edit", "edited", "editing"}
_GENERIC_NOUNS = {"diagram", "image", "picture", "photo", "code",
                  "song", "video", "poem", "story", "chart",
                  "flowchart", "app", "website"}


# ---------------------------------------------------------------------------
# Backstops (2026-12-16, live "video edit" + "BAK tonneau" dumps):
# the intent engine missed both messages, so the gate itself must
# recognise them. TRY-THEN-SORRY (owner order ~10:51 PKT) still
# holds: these deny research because there is NOTHING factual to
# try for — a capability gap is answered from capability knowledge
# and a chat-about-the-assistant from the conversational reply.
# A genuine factual question the KB missed is still researched.
# ---------------------------------------------------------------------------

# A capability ask: a second-person opener + an artifact word + an
# action word. "kia aap ... video edit krky do", "tum video edit
# kar sakte ho", "can you make a video for me". A bare definition
# ("video editing kya hai?") has no opener, so it still researches.
_CAPABILITY_ASK_RE = re.compile(
    r"\b(kia|kya)\s+(aap|tum)\b|\b(aap|tum)\b.{0,30}\b(kar|kr)\s+"
    r"(sakte|sakta|sakti|sakty)\b|\b(can|could|will|would)\s+you\b",
    re.IGNORECASE)
_CAPABILITY_ARTIFACTS = {
    "video", "image", "picture", "photo", "tasveer", "tasweer",
    "diagram", "flowchart", "code", "program", "song", "gaana",
    "gana", "geet", "music", "poem", "story", "shayari", "ghazal",
    "nazm", "sher", "kahani", "app", "website", "clip", "film",
    "movie",
}
_CAPABILITY_ACTIONS = {
    "edit", "edited", "editing", "banao", "bnao", "banana",
    "banayen", "banayein", "bana", "create", "make", "build",
    "generate", "draw", "design", "likh", "likho", "kar", "krky",
    "karky", "karke", "do",
}


def is_capability_ask(text: str) -> bool:
    """True when the message asks PakGPT to DO something (make /
    edit / build an artifact) — a capability question, never a
    research subject. Tolerant of the "kia" spelling."""
    if not text:
        return False
    low = (text or "").lower()
    if not _CAPABILITY_ASK_RE.search(low):
        return False
    words = set(re.findall(r"[a-z0-9]+", low))
    return bool(words & _CAPABILITY_ARTIFACTS) and bool(
        words & _CAPABILITY_ACTIONS)


# Chat ABOUT the assistant's own speech — "Kia bak rhy Hain aap"
# (what nonsense are you talking?), "kya bakwas kar rahe ho".
# There is no factual subject here: "bak" is the Roman Urdu verb
# for talking nonsense, not a search term. Researching it dumped
# BAK tonneau covers on the user (live 2026-12-16 ~10:46 PKT).
_ASSISTANT_CHAT_RE = re.compile(
    r"\b(kia|kya)\s+(bak|bakwas|bol|keh|keht|bolt|bolty)\b"
    r"|\b(bak|bakwas)\s+(rhy|rahe|raha|rehe|kar|kya)\b"
    r"|\b(bak|bakwas)\s+(rhy|rahe|raha)\s+(hain|hai|ho)\b",
    re.IGNORECASE)


def is_assistant_chat(text: str) -> bool:
    """True when the message is a challenge / complaint about what
    PakGPT itself is saying — conversational, never researchable."""
    if not text:
        return False
    return bool(_ASSISTANT_CHAT_RE.search(text or ""))


@dataclass
class ResearchDecision:
    allowed: bool
    reason: str            # e.g. "explicit_news", "kb_miss_factual"
    query: str = ""        # the exact query to execute ("" if denied)
    intent: str = ""       # the intent the query was validated against
    subject_source: str = ""  # "current_message" | "follow_up"


def extract_subject_checked(message: str) -> str | None:
    """research.extract_subject plus the capability-verb + generic-
    noun rejection. extract_subject already drops the capability
    verbs, so a creation question leaves only the generic noun
    ("Can you create a diagram?" -> "diagram"); that is rejected
    when the ORIGINAL message carries a capability verb. A plain
    definition ("What is a diagram?") has no capability verb, so
    its subject survives. Returns None when nothing researchable
    is left."""
    subject = _research.extract_subject(message)
    if not subject:
        return None
    tokens = subject.split()
    msg_tokens = set(re.findall(r"[a-z0-9]+", (message or "").lower()))
    if (tokens and all(t in _CAPABILITY_VERBS or t in _GENERIC_NOUNS
                       for t in tokens)
            and (msg_tokens & _CAPABILITY_VERBS
                 or any(t in _CAPABILITY_VERBS for t in tokens))):
        return None
    return subject


def _content_tokens(text: str) -> set:
    return {w for w in re.findall(r"[a-z0-9]+", (text or "").lower())
            if len(w) > 1}


# FC-105 backstop (2026-12-15): the words an acknowledgement-only
# message can be made of — acknowledgement words, address words and
# fillers, nothing else. "OK, no problem brother" is exactly such a
# message; the research engine turned it into a Serper meme dump.
# A real question always carries a content word outside this set
# ("no problem ka matlab kya hai?" keeps "matlab"/"kya"), so the
# backstop can never swallow one. Urdu-script messages have no
# Latin words and are never denied here (the router's script rule
# owns them).
_ACK_ONLY_WORDS = frozenset({
    "ok", "okay", "okey", "theek", "hai", "he", "sahi", "bilkul",
    "haan", "han", "ji", "yes", "yeah", "yep", "hmm", "hmmm",
    "acha", "achha", "accha", "chalo", "koi", "baat", "nahi",
    "nahin", "nhi", "nahii", "no", "problem", "worries", "probs",
    "issue", "welcome", "pleasure", "dont", "worry", "masla",
    "samajh", "gaya", "gya", "agaya", "bas", "good", "great",
    "fine", "alright", "sure", "all", "thanks", "shukriya",
    "shukran", "thank", "you", "brother", "bro", "bhai", "jan",
    "dost", "na", "thk", "tk", "oh", "haha", "hahaha", "hehe",
    "sab", "my", "at",
})


# FC-112 (2026-12-15, owner reinforcement ~13:03 PKT): a "capital
# of X" question must NEVER be researched. The KB holds the world
# capitals table (kb_server_additions.json, "capital of <country>"
# triggers); research is not the source for a simple fact the user
# never asked to research — and a similarly-named company (the live
# bug: "CapitaLand Malaysia Trust's net profit" for "What is the
# capital of Malaysia") must never be presented as the answer.
# A capital question the KB misses falls through to the honest
# limitation (step 12), which also queues it for verified learning.
# Shapes: English "capital (city) of X", Roman Urdu "X ka capital"
# / "capital kya", Urdu script "دارالحکومت", Hindi/Roman "rajdhani".
# "Capital punishment" / "capital letter" carry no "of"/"ka", so
# they are not capital questions and still research normally.
_CAPITAL_Q_RE = re.compile(
    r"(capital\s+(city\s+)?of\b|\bka\s+capital\b|\bcapital\s+kya\b"
    r"|دارالحکومت|dar[\s-]*ul[\s-]*h[au]kumat|rajdhani)",
    re.IGNORECASE)


def is_capital_question(text: str) -> bool:
    """True when the message asks for the capital of a place."""
    return bool(text) and bool(_CAPITAL_Q_RE.search(text or ""))


def is_identity_question(text: str) -> bool:
    """True when the message asks PakGPT who it is (FC-118).

    Canonical check shared with identity.detect() via
    identity.is_self_question — the two layers can never drift
    apart. A "who are you" question must never be researched: the
    identity table (app/identity.py, "self") is the only source —
    research found a SoundCloud artist named "Kon Ho" for
    "Kon ho aap" and pasted it with a source line.

    POISONED FIRST LEARN (owner order 2026-12-16 ~10:59 PKT):
    is_self_question alone is NOT enough — "Aapko bnaya kaisy
    gaya hy ... konsa tool use Kiya gya tha" (how were you made,
    which tool was used) is a maker/mission question, not a
    "who are you" question, so it was researched and the worker
    learned a YouTube dump. ANY identity topic detect() returns
    (self, maker, mission, company, from, online) is identity —
    the identity table answers it, never research, never the
    learner. detect() always requires a self-reference, so a
    question about anyone/anything else still reaches research.
    """
    if not text:
        return False
    from . import identity as _identity
    if _identity.is_self_question(text):
        return True
    return _identity.detect(text) is not None


def _is_acknowledgement_only(message: str) -> bool:
    """True when every word of the message is an acknowledgement /
    address / filler word — the message says nothing researchable."""
    low = (message or "").lower().replace("'", "")
    words = re.findall(r"[a-z]+", low)
    if not words:
        return False
    return all(w in _ACK_ONLY_WORDS for w in words)


def _is_casual_small_talk(text: str) -> bool:
    """True when the message is small talk with no fact to research
    — the learner's canonical detector (learn._is_casual_chat) is
    the single definition. Never raises (this module's docstring
    promises decide_research never raises); a failed import means
    "not casual", so a genuine question is never blocked."""
    try:
        from . import learn as _learn_mod
        return bool(_learn_mod._is_casual_chat(text))
    except Exception:
        return False


def decide_research(*, intent: str, category: str, message: str,
                    effective: str, kb_missed: bool,
                    history_resolved: bool = False) -> ResearchDecision:
    """The 5 pre-execution checks. Returns allowed=False unless ALL
    pass."""
    intent = intent or ""
    # Check 2 — intent allows research at all. (Checked before the
    # explicit-request flag: a denied intent is denied even when the
    # message carries a news word.)
    if intent in _DENY_INTENTS:
        return ResearchDecision(False, "denied_intent:" + intent,
                                intent=intent)
    # FC-105 backstop (2026-12-15): an acknowledgement-only message
    # ("OK, no problem brother") must never be researched, even if
    # it slipped past the router's acknowledge rule — the research
    # engine turned it into a Serper meme dump. The router rule is
    # the primary fix; this is the second layer.
    if _is_acknowledgement_only(message):
        return ResearchDecision(False, "denied_acknowledgement_only",
                                intent=intent)
    # FC-112 backstop (2026-12-15): a capital question must never
    # be researched — the KB is the only source (world capitals
    # table). Checked on BOTH the original and the resolved message
    # (a follow-up resolution can introduce the capital shape).
    if is_capital_question(message) or is_capital_question(effective):
        return ResearchDecision(False, "denied_capital_kb_only",
                                intent=intent)
    # FC-118 backstop (2026-12-15): a "who are you" question must
    # never be researched — the identity table (app/identity.py,
    # "self") is the only source. Checked on BOTH the original and
    # the resolved message. A missed identity question falls through
    # to the honest limitation (step 12), which also queues it for
    # verified learning.
    if is_identity_question(message) or is_identity_question(effective):
        return ResearchDecision(False, "denied_identity_kb_only",
                                intent=intent)
    # 2026-12-16 backstops (live "video edit" + "BAK tonneau"
    # dumps): a capability ask ("kia aap video edit krky do") and
    # chat about the assistant's own speech ("Kia bak rhy Hain
    # aap") must never be researched, even when the intent engine
    # missed them and the router scored "question". Checked on
    # BOTH the original and the resolved message.
    if (is_capability_ask(message) or is_capability_ask(effective)):
        return ResearchDecision(False, "denied_capability_ask",
                                intent=intent)
    if (is_assistant_chat(message) or is_assistant_chat(effective)):
        return ResearchDecision(False, "denied_assistant_chat",
                                intent=intent)
    # CASUAL SMALL TALK — NEVER RESEARCH (owner order 2026-12-16
    # ~14:42 PKT): "Acha q nahii hy" and "Main bhii theek hoon"
    # were researched into TikTok/song dumps and LEARNED as
    # verified facts. The web does not know how the user is doing,
    # and a same-sounding song/creator is not an answer. Checked on
    # BOTH the original and the resolved message. The learner's
    # canonical detector (learn._is_casual_chat) is the single
    # definition; imported lazily so this module stays import-safe.
    if (_is_casual_small_talk(message)
            or _is_casual_small_talk(effective)):
        return ResearchDecision(False, "denied_casual_small_talk",
                                intent=intent)
    # Check 1 — explicit request for research / current information.
    low = (message or "").lower()
    explicit = (intent == "research_request"
                or any(m in low for m in _EXPLICIT_MARKERS)
                or category in ("CURRENT_AFFAIRS", "BREAKING_NEWS"))
    # Check 3 — the KB must have missed.
    if not kb_missed:
        return ResearchDecision(False, "denied_kb_hit", intent=intent)
    # Check 4 — a distinctive, researchable subject. The subject
    # comes from the CURRENT message (S1); for a recorded follow-up
    # resolution it comes from the resolved (effective) message, and
    # the trace records that source. A resolution is recorded
    # whenever stage_context rewrote the message (effective !=
    # message: switch-back, same-message topic, repeat-topic,
    # follow-up) — NOT only when the caller sets history_resolved.
    # Falling back to the original message here built "wapas train
    # baat us" for TSB-03 (Batch 1b, 2026-12-15): "us" read as
    # United States by the search engine, and the answer came back
    # as American rail content.
    resolved = history_resolved or (effective or "") != (message or "")
    source_text = effective if resolved else message
    subject = extract_subject_checked(source_text)
    if not subject:
        return ResearchDecision(False, "denied_no_subject",
                                intent=intent)
    # Check 5 — the query is validated against the intent: every
    # content token comes from the current (or resolved) message,
    # and it shares at least one content token with that message.
    q_tokens = _content_tokens(subject)
    m_tokens = _content_tokens(source_text)
    if not q_tokens or not (q_tokens & m_tokens):
        return ResearchDecision(False, "denied_intent_mismatch",
                                intent=intent)
    if not q_tokens <= (m_tokens | _content_tokens(message)):
        return ResearchDecision(False, "denied_intent_mismatch",
                                intent=intent)
    return ResearchDecision(
        True,
        "allowed_explicit" if explicit else "allowed_kb_miss_factual",
        query=subject, intent=intent,
        subject_source=("follow_up" if history_resolved
                        else "resolved_message" if resolved
                        else "current_message"))
