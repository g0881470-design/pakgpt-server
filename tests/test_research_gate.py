"""Research gate (FC-118 systemic fix, 2026-12-15) — staging doc
staging/brain-training/RESEARCH-GATE-RULES-2026-12-15.md, 12 rules.

Owner directive 15 Dec ~13:32 PKT: "Capital wala to fix ho gaya hai
Bhai Jan, but jo masla hai na, woh research wala hai — woh nahi fix
ho raha." Every fix so far patched ONE trigger (capital guard FC-112,
identity guard FC-118) while the research-dump disease kept
reappearing in new question types. This file tests the SYSTEMIC gate:

  Rule 8 — classify before researching: CASUAL / GREETING / IDENTITY /
    MISSION / SIMPLE_FACT never touch research (the deny-classes in
    research_guard.decide_research: ack-only FC-105, capitals FC-112,
    identity FC-118, self-features FC-106, personal-advice FC-108,
    capability/creative/casual intents).
  Rule 3/4/5 — a researched answer is the verified fact stated
    directly in the model's own voice: no "{subject} ke baare mein:
    <web text>" dump framing, no "(Source: ...)" / "(Zariya: ...)"
    line, no search-provider name anywhere in chat.
  Rule 9 — research that returns nothing useful falls through to the
    honest limitation, never a paste (the engine's status=="ok"
    requirement in pipeline step 11b).
  Rule 12 — the gate decision is logged (trace research_decision);
    the final scrub in pipeline.run() guarantees no source line
    leaves the server whatever path produced it.

The old behaviour this replaces (answer_gen.compose research branch):
  "{subject} ke baare mein: {translated web summary up to 600 chars}
   (Zariya: Serper — 15 Dec 2026)" — the exact format the owner
reported for FC-112 ("What is the capital of Malaysia") and FC-118
("Kon ho aap" -> SoundCloud artist "Kon Ho").
"""
import pytest

from app import answer_gen as answer_gen_mod
from app import config as config_mod
from app import pipeline as pipeline_mod
from app import prices as prices_mod
from app import quality as quality_mod
from app import research_engine as research_engine_mod
from app import search as search_mod


def _fake_hit():
    return {
        "origin": "serper",
        "answer": ("William Shakespeare wrote the play Hamlet in the "
                   "early 1600s."),
        "results": [],
        "sources": [{"title": "Hamlet",
                     "url": "https://en.wikipedia.org/wiki/Hamlet",
                     "published": "2026-12-10",
                     "publisher": "Serper"}],
        "evidence": "William Shakespeare wrote the play Hamlet.",
        "title": "Hamlet",
    }


def _research_material(lang="ur-Latn"):
    hit = _fake_hit()
    return answer_gen_mod.Material(
        kind="research", text="", claim="William Shakespeare",
        evidence=hit["evidence"], sources=hit["sources"],
        confidence="partial", provenance="research:serper",
        render="research",
        render_data={"hit": hit, "subject": "hamlet",
                     "is_medicine": False},
        origin="research_serper")


# --- Rule 4: the composed research answer has no source line. ---

@pytest.mark.parametrize("lang", ["en", "ur-Latn", "ur"])
def test_research_render_has_no_source_line(lang):
    text, _gap, _rep = answer_gen_mod.compose(_research_material(), lang)
    assert "(Source:" not in text, text
    assert "(Zariya:" not in text, text
    assert "Serper" not in text, text
    assert "Tavily" not in text, text
    assert "Wikipedia" not in text, text
    assert "ke baare mein:" not in text, text
    assert "کے بارے میں:" not in text, text


def test_research_render_states_the_fact():
    text, _gap, _rep = answer_gen_mod.compose(_research_material(), "en")
    assert "Shakespeare" in text, text
    assert "Hamlet" in text, text


# --- Rule 4: the quality gate fails ANY answer with a source line. ---

@pytest.mark.parametrize("answer", [
    "Theek hai, koi baat nahi. (Source: Serper — 15 Dec 2026)",
    "Kon ho ke baare mein: Khelna Con Ho SoundCloud par. "
    "(Zariya: Serper — 15 Dec 2026)",
    "The capital is Paris. (Source: Wikipedia — 10 Dec 2026)",
    "Serper ke mutabiq, aaj ka rate Rs 311 hai.",
])
def test_quality_gate_fails_source_line_any_intent(answer):
    # The old gate only checked conversational intents — a
    # GENERAL_KNOWLEDGE research answer shipped its source line
    # live (FC-118). Now every intent fails it. (check_intent_match
    # directly: the full check() also runs relevance, which needs a
    # matching question + evidence and is not what is tested here.)
    for intent, category in (("direct_question", "GENERAL_KNOWLEDGE"),
                            ("chat", "CASUAL_CONVERSATION"),
                            ("identity_self", "IDENTITY")):
        assert quality_mod.check_intent_match(
            answer, intent, category, "ur-Latn", False, None) is False, \
            (intent, category, answer)


def test_quality_gate_passes_clean_research_answer():
    assert quality_mod.check_intent_match(
        "William Shakespeare ne Hamlet likha tha.",
        "direct_question", "GENERAL_KNOWLEDGE", "ur-Latn",
        False, None) is True


# --- Rule 4: the final scrubber strips any survivor. ---

@pytest.mark.parametrize("raw,want", [
    ("Hello. (Source: Serper — 15 Dec 2026)", "Hello."),
    ("Aaj diesel ka price Rs 323 per litre hai. (15 Dec 2026 — Serper)",
     "Aaj diesel ka price Rs 323 per litre hai. (15 Dec 2026)"),
    ("Kon ho ke baare mein: xyz (Zariya: Serper — 15 Dec 2026)",
     "Kon ho ke baare mein: xyz"),
    ("Clean reply, no source line.", "Clean reply, no source line."),
])
def test_strip_source_lines(raw, want):
    assert answer_gen_mod.strip_source_lines(raw) == want, raw


# --- Rule 4: the price suffix never names a search provider. ---

def test_price_suffix_no_provider_name():
    found = {"value": "Rs 311", "unit": "per litre",
             "date": "15 Dec 2026",
             "sources": [{"publisher": "Serper"}]}
    assert prices_mod._suffix(found) == " (15 Dec 2026)", found
    found["sources"] = [{"publisher": "OGRA"}]
    assert prices_mod._suffix(found) == " (15 Dec 2026 — OGRA)", found
    found["sources"] = [{"publisher": "Tavily News"}]
    assert prices_mod._suffix(found) == " (15 Dec 2026)", found


# --- Rule 8/9: end-to-end — a researched factual answer is composed,
# never dumped; an unverifiable one is an honest limitation. ---

def _engine_ok(hit):
    return {"status": "ok", "reason": None, "hit": hit,
            "sources": hit["sources"], "evidence": hit["evidence"],
            "claim": "William Shakespeare", "agreement": "multi",
            "conflict": None,
            "freshness": {"newest": "2026-12-10", "stale": False}}


def _engine_unverifiable():
    return {"status": "unverifiable", "reason": "no_sources",
            "hit": None, "sources": [], "evidence": "", "claim": None,
            "agreement": "single", "conflict": None,
            "freshness": {"newest": None, "stale": False}}


def test_end_to_end_research_answer_is_composed(monkeypatch):
    # Owner order 2026-12-15 ~22:14 PKT (research OFF): Hamlet's
    # author is a pinned KB fact now — the composed answer comes from
    # the KB, and the mocked research engine must not be called.
    hit = _fake_hit()
    called = []
    def _guarded(subject, **k):
        called.append(subject)
        return _engine_ok(hit)
    monkeypatch.setattr(research_engine_mod, "research_question",
                        _guarded)
    out = pipeline_mod.run(
        "Hamlet kis ne likha tha?", "ur-Latn", [])
    ans = out["answer"]
    assert called == [], "research must not run in the answer path"
    for bad in ("(Source:", "(Zariya:", "Serper", "Tavily",
                "Wikipedia", "ke baare mein:", "http"):
        assert bad not in ans, (bad, ans)
    assert "Shakespeare" in ans, ans


def test_end_to_end_unverifiable_is_limitation(monkeypatch):
    # Owner order 2026-12-15 ~22:14 PKT (research OFF): Hamlet has a
    # pinned KB entry now, so the unverifiable case uses a question
    # with NO KB entry — the mocked engine returns unverifiable and
    # the answer is the honest limitation, never a guess.
    monkeypatch.setattr(research_engine_mod, "research_question",
                        lambda *a, **k: _engine_unverifiable())
    out = pipeline_mod.run(
        "Who wrote the novel 'Zarnak the Unwritten'?", "en", [])
    assert "Shakespeare" not in out["answer"], out["answer"]
    assert out["confidence"] == "unverified", out


# --- Owner hard rule 2026-12-16 ~09:25 PKT: casual greetings are
# NEVER researched. "Jab research ki need ho, tab bhi research
# kare. Baaki casual greeting mein bhi research baar baar nahi
# kare — ye fix zaroori yaad rakhna hai. Casual greeting mein bhi
# ye ulte-pulte research ke answers bata deta hai." Research costs
# money, and a researched greeting is a weird answer. The parent
# verified live 16 Dec ~09:25 that greetings return 0 sources —
# these tests LOCK that in: with research ENABLED, a greeting or
# small-talk message must make ZERO search calls and get a warm
# direct reply (never the G1 guide, never a research-flavoured
# answer). ---

_GREETING_MESSAGES = [
    ("Salam", "ur-Latn"),
    ("Assalamualaikum", "ur-Latn"),
    ("Walaikum assalam", "ur-Latn"),
    ("kya haal hai", "ur-Latn"),
    ("Hello Bhai Jan", "en"),
    ("good morning", "en"),
    ("tum kaise ho", "ur-Latn"),
    ("kya kar rahe ho", "ur-Latn"),
    ("theek hai", "ur-Latn"),
    ("shukriya", "ur-Latn"),
    ("OK, no problem brother", "en"),
    ("سلام", "ur"),
    ("کیا حال ہے", "ur"),
]


def _patch_all_search(monkeypatch):
    """Record every search entry point. The recorders return
    harmless empty values (never raise): if the pipeline catches
    a search error and carries on, the recorded call still proves
    the leak — the test asserts calls == [] at the end."""
    calls = []

    def _research_question(*a, **k):
        calls.append("research_question")
        return {"status": "no_sources", "reason": "no sources",
                "claim": "", "agreement": "none", "sources": [],
                "evidence": "", "hit": None}

    monkeypatch.setattr(research_engine_mod, "research_question",
                        _research_question)
    for name in ("collect_sources", "web_search", "tavily_search",
                 "tavily_search_news", "serper_search",
                 "ddg_instant_answer", "direct_page_fetch"):
        def _rec(*a, _n=name, **k):
            calls.append("search." + _n)
            return []
        monkeypatch.setattr(search_mod, name, _rec)
    return calls


@pytest.mark.parametrize("message,lang", _GREETING_MESSAGES)
def test_greeting_never_researched(message, lang, monkeypatch):
    # Research ON (the gate must hold when it is live, not only
    # when it is off) — the live config has research enabled.
    monkeypatch.setattr(config_mod, "RESEARCH_ENABLED", True)
    calls = _patch_all_search(monkeypatch)
    out = pipeline_mod.run(message, lang, [])
    ans = out["answer"]
    assert calls == [], (message, calls)
    # The trace records the gate decision: never allowed (or the
    # pipeline never reached the gate at all).
    rdec = (out.get("_trace") or {}).get("research")
    assert rdec is None or rdec.get("allowed") is False, (message, rdec)
    # A warm direct reply — never a research-flavoured answer, never
    # the G1 guide (the guide is for unanswered QUESTIONS, not for
    # a greeting that has an answer).
    assert ans and ans.strip(), message
    for bad in ("http", "(Source:", "(Zariya:", "Serper", "Tavily",
                "Wikipedia", "researching", "research kar"):
        assert bad not in ans, (message, bad, ans)
    assert out.get("quality_check") == "passed", (message, out)


def test_greeting_gate_decision_is_denied_intent(monkeypatch):
    """The gate itself denies the greeting intent at check 2 —
    the unit-level lock-in behind the end-to-end tests above."""
    from app import research_guard as guard_mod
    for message in ("Salam", "kya haal hai", "Hello Bhai Jan",
                    "Assalamualaikum", "theek hai", "shukriya"):
        d = guard_mod.decide_research(
            intent="greeting", category="CASUAL_CONVERSATION",
            message=message, effective=message, kb_missed=True)
        assert d.allowed is False, (message, d)
        assert d.reason.startswith("denied_intent"), (message, d)


# ---------------------------------------------------------------------------
# 2026-12-16 live dumps: "video edit" + "BAK tonneau" (owner's
# screenshots, parent reproduced with own curls ~10:44 and ~10:46
# PKT). BOTH messages were researched although neither deserves
# research: one is a capability question (Pak Nexus AI cannot edit videos
# yet), the other is chat about the assistant's own speech ("bak"
# = talking nonsense, not a search term). The gate must deny both
# even when the intent engine misses them (the router scored both
# "question" / GENERAL_KNOWLEDGE), and the composer must never
# serve an irrelevant evidence sentence as the answer.
# TRY-THEN-SORRY (owner order ~10:51 PKT) still holds: these deny
# research because there is nothing factual to try for — a genuine
# factual KB-miss is still researched (see
# test_end_to_end_research_answer_is_composed above).
# ---------------------------------------------------------------------------

_CAPABILITY_MESSAGES = [
    # The exact live input (owner's screenshot 16 Dec ~10:43 PKT).
    "Aur Bhai Jan ab aap mujhy ye btao kii kia aap mere Liye video edit krky do",
    "kia aap video edit kar sakte ho",
    "tum video edit kar sakte ho",
    "kia aap mere liye video edit kar do",
    "can you edit a video for me",
    "kya aap video bana sakte ho",  # "bana" variant, same family
]

_ASSISTANT_CHAT_MESSAGES = [
    # The exact live input (owner's screenshot 16 Dec ~10:43 PKT).
    "Kia bak rhy Hain aap",
    "kya bak rahe ho",
    "kia bakwas kar rahe ho",
    "tum kya bak rahe ho",
]


@pytest.mark.parametrize("message", _CAPABILITY_MESSAGES)
def test_capability_ask_never_researched(message, monkeypatch):
    monkeypatch.setattr(config_mod, "RESEARCH_ENABLED", True)
    calls = _patch_all_search(monkeypatch)
    out = pipeline_mod.run(message, "ur-Latn", [])
    assert calls == [], (message, calls)
    rdec = (out.get("_trace") or {}).get("research")
    assert rdec is None or rdec.get("allowed") is False, (message, rdec)
    assert out.get("quality_check") == "passed", (message, out)


@pytest.mark.parametrize("message", _ASSISTANT_CHAT_MESSAGES)
def test_assistant_chat_never_researched(message, monkeypatch):
    monkeypatch.setattr(config_mod, "RESEARCH_ENABLED", True)
    calls = _patch_all_search(monkeypatch)
    out = pipeline_mod.run(message, "ur-Latn", [])
    assert calls == [], (message, calls)
    rdec = (out.get("_trace") or {}).get("research")
    assert rdec is None or rdec.get("allowed") is False, (message, rdec)
    assert out.get("quality_check") == "passed", (message, out)


def test_capability_gate_reasons(monkeypatch):
    from app import research_guard as guard_mod
    for message in _CAPABILITY_MESSAGES:
        d = guard_mod.decide_research(
            intent="question", category="GENERAL_KNOWLEDGE",
            message=message, effective=message, kb_missed=True)
        assert d.allowed is False, (message, d)
        assert d.reason == "denied_capability_ask", (message, d)
    for message in _ASSISTANT_CHAT_MESSAGES:
        d = guard_mod.decide_research(
            intent="question", category="GENERAL_KNOWLEDGE",
            message=message, effective=message, kb_missed=True)
        assert d.allowed is False, (message, d)
        assert d.reason == "denied_assistant_chat", (message, d)


def test_video_edit_answer_is_plain_sorry(monkeypatch):
    """The exact live question gets the plain capability answer —
    "Sorry, main abhi video edit nahi kar sakta" — never a dump."""
    monkeypatch.setattr(config_mod, "RESEARCH_ENABLED", True)
    calls = _patch_all_search(monkeypatch)
    out = pipeline_mod.run(
        "Aur Bhai Jan ab aap mujhy ye btao kii kia aap mere Liye "
        "video edit krky do", "ur-Latn", [])
    ans = out["answer"]
    assert calls == []
    assert "video edit nahi kar sakta" in ans, ans
    for bad in ("Ab Mujhe Raat Din", "Deewana", "Sonu Nigam",
                "525 K views", "Serper", "YouTube", "http"):
        assert bad not in ans, (bad, ans)
    assert len(ans) < 400, ans  # friend-and-teacher length, not a dump


def test_bak_answer_is_warm_chat_not_a_dump(monkeypatch):
    """The exact live question gets a warm conversational reply —
    never a product dump about tonneau covers."""
    monkeypatch.setattr(config_mod, "RESEARCH_ENABLED", True)
    calls = _patch_all_search(monkeypatch)
    out = pipeline_mod.run("Kia bak rhy Hain aap", "ur-Latn", [])
    ans = out["answer"]
    assert calls == []
    for bad in ("BAK", "tonneau", "Tonnea", "RealTruck", "Serper",
                "http", "durable materials"):
        assert bad not in ans, (bad, ans)
    assert len(ans) < 400, ans


# --- Composer second layer: even if research ran, an irrelevant
# evidence sentence must never become the answer. ---

def test_compose_returns_none_for_irrelevant_evidence():
    """The video-edit evidence (Serper YouTube titles for the song
    "Ab Mujhe Raat Din") does not answer the capability question:
    compose must return None (the caller then serves the honest
    limitation), never the song titles."""
    from app import learn as learn_mod
    evidence = (
        'Presenting poora video gaana "Ab Mujhe Raat Din" album '
        "Deewana se. Presenting \"Ab Mujhe Raat Din\" Lyrical Video "
        "Sonu Nigam ki voice mein Hindi Album se Deewana. 525 K "
        "views 6 mo ago.")
    out = learn_mod.compose_teacher_answer(
        {"hit": {"evidence": evidence}, "claim": "video",
         "evidence": evidence},
        "Aur Bhai Jan ab aap mujhy ye btao kii kia aap mere Liye "
        "video edit krky do", "en")
    assert out is None


def test_compose_returns_none_for_bak_evidence():
    """The BAK evidence (tonneau-cover product text) does not
    answer "Kia bak rhy Hain aap" — compose must return None."""
    from app import learn as learn_mod
    evidence = (
        "BAK tonneaus are made from durable materials and require "
        "straightforward care to ensure they keep performing well "
        "and looking great for a long life.")
    out = learn_mod.compose_teacher_answer(
        {"hit": {"evidence": evidence}, "claim": "bak",
         "evidence": evidence},
        "Kia bak rhy Hain aap", "en")
    assert out is None


def test_research_retrieval_none_when_compose_fails(monkeypatch):
    """_research_retrieval returns None (honest limitation) when
    the composer cannot build an answer — the raw lead must never
    stand as the fallback (that fallback served the BAK dump)."""
    from app import learn as learn_mod
    hit = {
        "origin": "serper",
        "answer": ("BAK tonneaus are made from durable materials."),
        "results": [],
        "sources": [{"title": "BAK", "url": "https://example.com/x",
                     "published": "2026-12-10"}],
        "evidence": ("BAK tonneaus are made from durable materials "
                     "and require straightforward care."),
        "title": "BAK",
    }
    assert pipeline_mod._research_retrieval(
        hit, "bak", "Kia bak rhy Hain aap") is None


# ---------------------------------------------------------------------------
# POISONED FIRST LEARN (owner order 2026-12-16 ~10:59 PKT).
# "Aapko bnaya kaisy gaya hy Bhai Jan aur konsa tool use Kiya gya
# tha" (how were you made, which tool was used) was researched and
# the worker learned a verbatim YouTube dump about Google Gemini.
# An identity/maker/mission question is NEVER researched — the
# identity table answers it — even when the router scores it as a
# plain question / GENERAL_KNOWLEDGE.
# ---------------------------------------------------------------------------


def test_identity_made_question_never_researched(monkeypatch):
    from app import research_guard as guard_mod
    message = ("Aapko bnaya kaisy gaya hy Bhai Jan aur konsa tool "
               "use Kiya gya tha")
    d = guard_mod.decide_research(
        intent="question", category="GENERAL_KNOWLEDGE",
        message=message, effective=message, kb_missed=True)
    assert d.allowed is False, d
    assert d.reason == "denied_identity_kb_only", d
    for variant in (
            "Aapko banane ke liye konsa tool use kiya gaya tha?",
            "Tumhe kis ne banaya?",
            "How were you made?",
            "Who created you?",
            # Parent's LIVE probe 2026-12-16 ~11:13 PKT — this exact
            # wording was being SERVED the poisoned Gemini dump
            # from the live KB (and the owner's phone got the
            # "wazeh kar ke poochhein / kis mulk, kis saal" dodge).
            # It must be identity, never researched, never dodged.
            "aap ko kisny bnaya hai aur konsa tool use kiya gya tha",
    ):
        assert guard_mod.is_identity_question(variant) is True, variant


# ---------------------------------------------------------------------------
# CLASS-LEVEL IDENTITY MATRIX (owner order 2026-12-16 ~11:15 PKT —
# "Kab tak ek ek sawal ko fix karte rahenge?"). Fixing ONE question
# at a time never ends: the ANALYZER must understand the CLASS —
# every phrasing of a question about Pak Nexus AI itself routes to
# IDENTITY, never to research and never to the limitation/dodge.
# The matrix below is the lock-in: 51 positive phrasings across 9
# subclasses (maker/how-made, who-are-you, name, company/CEO/owner,
# from, are-you-X, mission/why, how-it-works, voice/language) in
# Roman Urdu, Urdu script and English — plus 9 negatives (questions
# about the WORLD) that must still reach KB/research.
# ---------------------------------------------------------------------------

_IDENTITY_MATRIX_POSITIVE = [
    # maker / how-made (the poisoned class)
    "aap ko kisny bnaya hai aur konsa tool use kiya gya tha",
    "Aapko bnaya kaisy gaya hy Bhai Jan aur konsa tool use Kiya gya tha",
    "aapko kis ne banaya hai aur konsa tool use kiya gaya tha",
    "Tumhe kis ne banaya?",
    "tumhe kisne banaya hai",
    "Kaise banaya gaya tumhe?",
    "kis tool se banaya gaya hai tumhe",
    "konsa tool use kiya gaya tha tumhe banane ke liye",
    "Who made you?",
    "How were you made?",
    "How were you created?",
    "Which company made you?",
    "who created you",
    "Who built you?",
    "What company created you?",
    # who-are-you
    "Kon ho aap",
    "Tum kaun ho",
    "Who are you?",
    "Aap kaun hain?",
    # name
    "Tumhara naam kya hai?",
    "What is your name?",
    "Apna naam batao",
    # company / CEO / owner
    "Kis company ne tumhe banaya?",
    "Tumhara CEO kaun hai?",
    "Tumhara malik kaun hai?",
    "Who owns you?",
    "Tum kis ke ho?",
    # from
    "Tum kahan se ho?",
    "Where are you from?",
    "Tum Pakistan se ho?",
    # are-you-X
    "Kya tum AI ho?",
    "Are you an AI?",
    "Tum ChatGPT ho?",
    "Kya tum robot ho?",
    # mission / why
    "Kyun banaya gaya tumhe?",
    "Why were you made?",
    "Tumhara mission kya hai?",
    "Kis liye banaya gaya hai Pak Nexus AI?",
    "What is the mission of Pak Nexus AI?",
    "Why were you created?",
    # how-it-works / voice / language (about Pak Nexus AI itself)
    "Tum kaise kaam karte ho?",
    "How do you work?",
    "Tum kaise seekhte ho?",
    "Tum jawab kaise dete ho?",
    "Tumhari awaz kis ki hai?",
    "Tum kis zuban mein bolte ho?",
    "Tum Sindhi bol sakte ho?",
    # Urdu script
    "آپ کو کس نے بنایا ہے؟",
    "تم کون ہو؟",
    "تمہارا نام کیا ہے؟",
    "پاک جی پی ٹی کیوں بنایا گیا؟",
]

_IDENTITY_MATRIX_NEGATIVE = [
    "Pakistan ke baani kaun hain?",
    "iPhone kis ne banaya?",
    "Tum kaun se sheher se ho?",
    "Apollo 11 mission kya tha?",
    "Video editing kya hai?",
    "Bandy company ka naam kya hai?",
    "Tum ne aaj kya khaya?",
    "Duniya ka sab se bara mulk konsa hai?",
    "Kal kis saal mein aaye ga?",
]


@pytest.mark.parametrize("message", _IDENTITY_MATRIX_POSITIVE)
def test_identity_matrix_positive_is_identity(message):
    from app import identity as identity_mod
    from app import research_guard as guard_mod
    assert identity_mod.detect(message) is not None, message
    assert guard_mod.is_identity_question(message) is True, message
    d = guard_mod.decide_research(
        intent="question", category="GENERAL_KNOWLEDGE",
        message=message, effective=message, kb_missed=True)
    assert d.allowed is False, (message, d)
    assert d.reason == "denied_identity_kb_only", (message, d)


@pytest.mark.parametrize("message", _IDENTITY_MATRIX_NEGATIVE)
def test_identity_matrix_negative_still_researchable(message):
    from app import identity as identity_mod
    from app import research_guard as guard_mod
    assert identity_mod.detect(message) is None, message
    assert guard_mod.is_identity_question(message) is False, message


@pytest.mark.parametrize("message", [
    # One phrasing per subclass, end to end: the pipeline answers
    # from the identity table with research physically unable to
    # run — no dump, no "kis mulk / kis saal" dodge, quality passed.
    "aap ko kisny bnaya hai aur konsa tool use kiya gya tha",
    "Tum kaise kaam karte ho?",
    "Tum Sindhi bol sakte ho?",
    "Kya tum AI ho?",
    "Tumhari awaz kis ki hai?",
    "Who built you?",
    "Tumhara malik kaun hai?",
    "Tum Pakistan se ho?",
    "Apna naam batao",
])
def test_identity_matrix_pipeline_answers_without_research(
        message, monkeypatch):
    def _boom(*args, **kwargs):
        raise AssertionError("research must not run for identity")
    monkeypatch.setattr("app.research_engine.research_question", _boom)
    monkeypatch.setattr("app.search.collect_sources", _boom)
    out = pipeline_mod.run(message, "ur-Latn", [])
    assert out.get("quality_check") == "passed", (message, out)
    ans = out["answer"]
    assert "Unknown Interactive" in ans or "Pak Nexus AI" in ans, (message, ans)
    for bad in ("Gemini", "SUBSCRIBE", "kis mulk", "kis saal", "wazeh",
                "Samajh nahi aaya"):
        assert bad not in ans, (message, bad, ans)


def test_limitation_never_carries_blind_examples():
    """COMPOSER class fix (owner order 2026-12-16 ~11:15 PKT):
    "kis mulk / kis saal" must NEVER appear when no country/year
    was asked. The honest-limitation / guide / clarify texts carry
    NO context-blind examples at all — no "(jaise kis mulk, kis
    saal)", no "jaise" examples of any kind. The dodge the owner's
    phone got came from an old guide variant; this locks the class
    out of every limitation path."""
    from app import answer_gen as answer_gen_mod
    from app import phrases as phrases_mod
    texts = []
    for table in (answer_gen_mod._GUIDE_FIRST,
                  answer_gen_mod._GUIDE_AGAIN):
        texts.extend(table.values())
    for lang in ("en", "ur-Latn", "ur"):
        texts.append(phrases_mod.dont_know(lang))
        texts.append(phrases_mod.dont_know_again(lang))
        texts.append(phrases_mod.clarify(lang))
    for text in texts:
        for bad in ("kis mulk", "kis saal", "(jaise", "jaise kis",
                    "kis mulak", "kon sa mulk"):
            assert bad not in text, (bad, text)
