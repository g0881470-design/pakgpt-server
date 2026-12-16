"""Unified Answer Generation — step 1 (Critical Intelligence
Repair Batch 2, 2026-12-15).

Step 1 moves the rendering into `compose()` with IDENTICAL output:
the render dispatch that lived in `pipeline.stage_language` is here
now, mechanical move only — no shape changes, no new wording. Step
2 (separate commit) switches the answer shapes on (answer / clarify
/ guide / compose / chat / limitation); each step is separately
testable, and the full battery gate must pass after each.

The flow (ANSWER_GENERATION.md): Intent -> Context (5 stores) ->
Retrieval -> Material -> COMPOSE -> VERIFY -> RESPONSE. `Material`
is the single thing compose() renders from: kind (kb | research |
pool | computed | none), text, claim, evidence, sources, confidence,
provenance. Provenance tags every material at creation (S4): the
language render may only use text that carries it.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from . import en2ur as en2ur_mod
from . import language
from . import medicines
from . import phrases
from . import research
from . import translator


@dataclass
class Material:
    """The answer's raw material, ready to compose from."""
    kind: str = "none"  # kb | research | pool | computed | none
    text: str = ""
    claim: str = ""         # the fact asserted (name / amount)
    evidence: str = ""      # source snippet (contradiction check)
    sources: list = field(default_factory=list)
    confidence: str = "unverified"
    provenance: str = ""    # "kb:<id>" | "research:<origin>:<url>" |
                            # "pool:<kind>" | "computed:<kind>" | "user"
    render: str = "raw"     # raw | kb | math | leader | population |
                            # dict | weather | rain | medicine | research
    render_data: dict = field(default_factory=dict)
    origin: str = "honest"
    conversational: bool = False
    repeat: bool = False
    memory_action: str | None = None


def to_material(retrieval) -> Material:
    """Mechanical mapping from today's Retrieval to Material.
    The kind follows the origin: KB entries and research hits are
    retrieved documents (S4); conversational pools are pool;
    computed answers (math / leader / population / dict / weather /
    medicine / news / namaz / doctor / learn / identity) are
    computed; the honest limitation is none."""
    origin = retrieval.origin or "honest"
    if origin == "kb":
        kind = "kb"
    elif origin.startswith("research_"):
        kind = "research"
    elif origin == "conversational":
        kind = "pool"
    elif origin == "honest":
        kind = "none"
    else:
        kind = "computed"
    provenance = getattr(retrieval, "provenance", "") or ""
    if not provenance:
        if kind == "research":
            _prov = origin[len("research_"):] or "research"
            provenance = f"research:{_prov}"
        elif kind == "kb":
            provenance = "kb"
        elif kind == "pool":
            provenance = "pool"
        elif kind == "computed":
            provenance = f"computed:{origin}"
        else:
            provenance = "honest"
    return Material(
        kind=kind,
        text=retrieval.text or "",
        claim=getattr(retrieval, "claim", "") or "",
        evidence=getattr(retrieval, "evidence", "") or "",
        sources=list(getattr(retrieval, "sources", []) or []),
        confidence=retrieval.confidence or "unverified",
        provenance=provenance,
        render=getattr(retrieval, "render", "raw") or "raw",
        render_data=dict(getattr(retrieval, "render_data", {}) or {}),
        origin=origin,
        conversational=bool(getattr(retrieval, "conversational", False)),
        repeat=bool(getattr(retrieval, "repeat", False)),
        memory_action=getattr(retrieval, "memory_action", None),
    )


def material_to_retrieval(material: Material, retrieval):
    """Map a (possibly replaced) Material back to a Retrieval, so
    stage_language keeps its contract. Only the honest-limitation
    replacement creates a new Retrieval; anything else returns the
    original."""
    if material.kind == "none" and material.origin == "honest":
        from .pipeline import Retrieval
        return Retrieval(text="", confidence="unverified",
                         origin="honest", render="raw")
    return retrieval


def _honest_material() -> Material:
    """The honest-limitation replacement material (step-1 shape of
    stage_language's Pak-language fallback)."""
    return Material(kind="none", text="", confidence="unverified",
                    origin="honest", render="raw")


_REPEAT_PREFIX = {
    "en": "Explaining again — ",
    "ur-Latn": "Dobara samjha raha hoon — ",
    "ur": "دوبارہ سمجھا رہا ہوں — ",
}


# ---------------------------------------------------------------------------
# Deploy G — G1: unified full-answer composer (answer shapes).
#
# Two shapes land here (Batch 2 step 2, first half):
#   * `answer` — a factual KB/research answer ends with ONE short
#     question back (friend-and-teacher voice; the conversation
#     keeps going). Only en / ur-Latn / ur; never on prices,
#     medicines, doctor, identity, maths, code, or an answer that
#     already ends in a question. One question per reply, never an
#     echo suffix (FC-051–058 discipline: the ask-back is a real
#     question, not a repeated fragment).
#   * `guide` — the honest limitation becomes a guided reply:
#     honest + a question back. Never a dead end, never
#     "ask again" (owner order 2026-12-16 ~08:33), and never a
#     word about HOW the engine learns (owner order 2026-12-16
#     ~09:27: learning is completely invisible — no "researching",
#     no "learning", no "seekh raha hoon" in any reply). The
#     second consecutive unknown gets the "again" variant so the
#     no-repeat rule's variation survives. Other languages keep
#     the bare limitation for now (G3 extends the guide).
# ---------------------------------------------------------------------------

_ASK_BACK = {
    "en": "Want to know more about it?",
    # NOTE: the Roman Urdu ask-back must contain ZERO English
    # function words — "Is ke baare mein..." starts with "Is",
    # which english_strength counts, and KB answers that already
    # carry one stray English word (a quoted motto) tip over the
    # < 2 purity bar. "Aur kuch poochna hai?" is pure Roman Urdu.
    "ur-Latn": "Aur kuch poochna hai?",
    "ur": "اس کے بارے میں اور کچھ پوچھنا ہے؟",
}

_GUIDE_FIRST = {
    # Owner order 2026-12-16 ~09:27 (Whisper-verified): the guide
    # NEVER names the mechanism — no "researching", no "learning",
    # no "seekh raha hoon". The user must never feel the model is
    # learning right now; the answer must feel like it comes from
    # the model's own long-held memory. The question IS still
    # queued invisibly for background learning (pipeline step 12)
    # — the user is simply never told about it.
    "en": ("I don't have a verified answer for that yet. Is there "
           "something else you'd like to know in the meantime?"),
    "ur-Latn": ("Is ka jawab mere paas abhi nahi hai. Tab tak koi "
                "aur sawal poochna chahein to bata dein?"),
    "ur": ("اس کا جواب میرے پاس ابھی نہیں ہے۔ اس دوران کوئی اور "
           "سوال ہو تو بتائیں؟"),
}

_GUIDE_AGAIN = {
    "en": ("I still don't have a verified answer for that one. Is "
           "there something else I can help with?"),
    "ur-Latn": ("Is ka jawab bhi mere paas abhi nahi hai. Koi aur "
                "cheez poochna chahein to bata dein?"),
    "ur": ("اس کا جواب بھی میرے پاس ابھی نہیں ہے۔ کوئی اور سوال ہو "
           "تو بتائیں؟"),
}

_PRICE_RE = re.compile(r"Rs\s*\d|OGRA|/\s*oz|\$\s*[\d,]+")


def _is_price_answer(text: str) -> bool:
    """A price answer (OGRA table, gold/silver) never gets an
    ask-back — the figure + date is the whole answer."""
    return bool(_PRICE_RE.search(text or ""))


def with_ask_back(text: str, lang: str, gap: bool) -> str:
    """Append the G1 ask-back to a rendered factual answer, or
    return the text unchanged when the shape does not apply:
    non-English-gap answers stay untouched (an English fact for a
    non-English request must not gain a Roman Urdu question), and
    an answer that already ends in a question never gains a
    second one."""
    if gap or not text or lang not in _ASK_BACK:
        return text
    stripped = text.rstrip()
    if not stripped or stripped[-1] in ("?", "؟"):
        return text
    if _is_price_answer(stripped):
        return text
    return stripped + " " + _ASK_BACK[lang]


def guide_shape(text: str, lang: str) -> str:
    """The G1 guide shape for an honest limitation. `text` is the
    limitation the pipeline produced (dont_know or dont_know_again
    for this language); the returned text is the guided reply.
    Anything else (or any other language) passes through
    unchanged."""
    if lang not in _GUIDE_FIRST:
        return text
    stripped = (text or "").strip()
    if not stripped:
        return text
    # The second consecutive unknown rides dont_know_again — the
    # guide varies with it so two unknowns never read identically.
    from . import phrases as _phrases
    if stripped == _phrases.dont_know_again(lang).strip():
        return _GUIDE_AGAIN[lang]
    if stripped == _phrases.dont_know(lang).strip():
        return _GUIDE_FIRST[lang]
    return text


def _research_answer_text(hit: dict) -> str:
    """The quotable answer text from a web_search hit, sanitized
    (fetched text is untrusted data — strip HTML, drop instruction-
    like sentences) and capped at 600 chars."""
    if hit.get("answer"):
        return research.sanitize_fetched_text(hit["answer"])[:600]
    for res in hit.get("results") or []:
        content = res.get("content") or res.get("snippet") or ""
        if content:
            return research.sanitize_fetched_text(content)[:600]
    return ""


# Research-gate scrub patterns (FC-118, 2026-12-15, Rule 4).
_SOURCE_LINE_RE = re.compile(r"\s*\((Source|Zariya|ذریعہ):[^)]*\)")
_PROVIDER_FRAG_RE = re.compile(
    r"\s+—\s*(Serper|Tavily|DuckDuckGo|Wikipedia)\b")


def strip_source_lines(text: str) -> str:
    """Remove every source line / search-provider name from a reply.

    Strips "(Source: ...)" / "(Zariya: ...)" / "(ذریعہ: ...)"
    parentheticals and " — Serper / Tavily / DuckDuckGo / Wikipedia"
    fragments (the price-suffix shape "(15 Dec 2026 — Serper)"
    keeps its date, loses the provider). Safe on ordinary prose:
    the patterns only match the attribution formats the renderers
    used to emit. The pipeline applies this to every reply (run(),
    after stage 5) so no path can leak a source line; repair()
    reuses it."""
    if not text:
        return text
    out = _SOURCE_LINE_RE.sub("", text)
    out = _PROVIDER_FRAG_RE.sub("", out)
    return out.strip()


def repair(text: str, material: Material, failed_check: str) -> str | None:
    """Regenerate-once repair (Batch 2, ANSWER_GENERATION.md):
    on a gate failure, fix the answer ONCE with a stricter shape
    instead of looping. Returns the repaired text, or None when
    the failure cannot be repaired (the caller then falls back to
    the clarifying question as before).
      - intent_match: a conversational reply leaked a research
        source line / dump marker — strip the source line. The
        leak is a rendering fault, not a content fault, so the
        repaired reply keeps its content.
      - completeness: the rendered text dropped the asserted claim
        — surface the claim as the lead, so the answer states the
        fact it asserts."""
    if failed_check == "intent_match":
        cleaned = strip_source_lines(text)
        if cleaned and cleaned != text:
            return cleaned
        return None
    if failed_check == "completeness":
        claim = (material.claim or "").strip()
        if claim and claim.lower() not in text.lower():
            return f"{claim}: {text}"
        return None
    return None


def compose(material: Material, lang: str):
    """Render the material in the reply language. Step 1: the
    stage_language dispatch, moved verbatim — identical output.

    Returns (text, gap, replacement): `gap` is True when a factual
    answer stayed English for a non-English request (measured,
    never claimed fluent); `replacement` is a new Material only
    when the render falls back to the honest limitation (Pak
    languages + unrenderable fact) — the caller maps it back to a
    Retrieval and the confidence drops with it.

    Pak languages (pa/sd/ps/bal/skr, both scripts): an unrenderable
    factual answer becomes the in-language honest limitation — never
    an English answer. For en / ur-Latn / ur, an unrenderable fact
    stays English and is flagged language_gap by the quality gate
    (measured, not claimed fluent)."""
    text = material.text
    gap = False
    if material.render == "kb":
        # Already in-language (an "answer_ur_latn" variant selected
        # by _kb_answer, or a Roman Urdu KB entry): no rendering
        # needed and NO gap flag — the answer IS in the reply
        # language. Without this, a correct Roman Urdu answer was
        # flagged language_gap because render_kb_answer only matches
        # English templates (FL-01, 2026-12-14).
        # Deploy G — G1: the ask-back applies here too (this is the
        # common path for in-language KB answers).
        if language.detect_language(text) == lang:
            return with_ask_back(text, lang, False), False, None
        rendered = translator.render_kb_answer(text, lang)
        if rendered is not None:
            text = rendered
        elif phrases.is_pak_language(lang):
            # Pak language + unrenderable fact: honest limitation, and
            # the confidence MUST drop with it (a "verified" I-don't-know
            # would be a lie).
            return (phrases.dont_know(lang), True, _honest_material())
        else:
            gap = True  # English factual answer for a non-English request
    elif material.render == "math":
        rendered = translator.render_math(material.render_data["kind"],
                                          material.render_data, lang)
        if rendered is not None:
            text = rendered
        elif phrases.is_pak_language(lang):
            return (phrases.dont_know(lang), True, _honest_material())
        else:
            d = material.render_data
            if d["kind"] == "percent":
                text = f"{d['pct']}% of {d['base']} is {d['result']}."
            elif d["kind"] == "equation":
                text = f"x = {d['x']}."
            else:
                text = f"{d['expr']} = {d['result']}."
            gap = True
    elif material.render == "leader":
        d = material.render_data
        rendered = translator.render_leader(d["name"], d["role"],
                                            d["country"], d["since"], lang)
        if rendered is not None:
            text = rendered
        elif phrases.is_pak_language(lang):
            return (phrases.dont_know(lang), True, _honest_material())
        else:
            text = (f"The current {d['role']} of {d['country']} is "
                    f"{d['name']}"
                    f"{' (in office since ' + d['since'] + ')' if d['since'] else ''}.")
            gap = True
    elif material.render == "population":
        d = material.render_data
        rendered = translator.render_population(d["place"], d["amount"], lang)
        if rendered is not None:
            text = rendered
        elif phrases.is_pak_language(lang):
            return (phrases.dont_know(lang), True, _honest_material())
        else:
            text = f"The population of {d['place']} is {d['amount']}."
            gap = True
    elif material.render == "dict":
        d = material.render_data
        rendered = translator.render_dict(d["word"], d["meaning"], lang)
        if rendered is not None:
            text = rendered
        elif phrases.is_pak_language(lang):
            return (phrases.dont_know(lang), True, _honest_material())
        else:
            text = f"'{d['word']}' means '{d['meaning']}'."
            gap = True
    elif material.render == "weather":
        rendered = translator.render_weather(material.render_data, lang)
        if rendered is not None:
            text = rendered
        elif phrases.is_pak_language(lang):
            return (phrases.dont_know(lang), True, _honest_material())
        else:
            d = material.render_data
            cond = f" with {d.get('condition_en')}" if d.get("condition_en") else ""
            text = (f"The weather in {d['place']} is {d.get('temp_c')}°C"
                    f"{cond}.")
    elif material.render == "rain":
        rendered = translator.render_rain(material.render_data, lang)
        if rendered is not None:
            text = rendered
        elif phrases.is_pak_language(lang):
            return (phrases.dont_know(lang), True, _honest_material())
        else:
            d = material.render_data
            text = (f"{d['place']}: {d['prob']}% chance of rain today.")
            gap = True
    elif material.render == "medicine":
        # Curated pack (the CACHE): fully rendered in the reply
        # language, with the doctor/pharmacist disclaimer built in.
        entry = material.render_data["entry"]
        rendered = medicines.render_medicine(entry, lang)
        if rendered is not None:
            text = rendered
        else:
            # Native-script Pak code: no rendering exists — honest
            # limitation, and the confidence drops with it.
            return (phrases.dont_know(lang), True, _honest_material())
    elif material.render == "research":
        hit = material.render_data["hit"]
        subject = material.render_data["subject"]
        is_medicine = material.render_data.get("is_medicine", False)
        rendered = None
        if is_medicine and hit.get("medicine_class"):
            title = (hit.get("title") or "").strip()
            if title:
                # Four-part medicine standard (Round 2): the curated
                # table detail (verified use + who) when the generic
                # is in it, else the Wikipedia lead as the (b)
                # evidence — never a bare class sentence. The lead
                # quote comes from hit["summary"] on the Wikipedia
                # path, or from the hit's answer text on the other
                # search paths.
                rendered = translator.render_research_medicine(
                    title, hit["medicine_class"], lang,
                    detail=hit.get("medicine_detail"),
                    summary=hit.get("summary")
                    or _research_answer_text(hit) or None)
        if rendered is None:
            answer_text = _research_answer_text(hit)
            if answer_text:
                if lang in ("ur-Latn", "ur", "pa-Latn", "sd-Latn",
                            "ps-Latn", "bal-Latn", "skr-Latn"):
                    # F-C (owner order 2026-12-14 ~07:48 PKT): the
                    # research summary itself must be in the user's
                    # language — our own EN->Roman Urdu translator
                    # (app/en2ur), never a quoted English dump. The
                    # old render_research_summary returned the
                    # English summary verbatim behind a Roman Urdu
                    # lead-in; that IS the leak. Pak Roman codes use
                    # the ur-Latn rendering (documented fallback).
                    _tlang = "ur" if lang == "ur" else "ur-Latn"
                    translated, coverage = en2ur_mod.translate(
                        answer_text, _tlang)
                    # Second screen (Batch 2): the same instruction
                    # screen on the TRANSLATED text — an instruction
                    # that only appears after en2ur translation is
                    # caught at render time, before it reaches the
                    # user (fetched text is untrusted, S5).
                    translated = research.sanitize_fetched_text(translated)
                    # Research gate (FC-118, 2026-12-15, Rules 3-5):
                    # a researched answer is the verified fact stated
                    # directly in the model's own voice — never
                    # framed as a dump ("X ke baare mein: <web
                    # text>") and never with a source line. The
                    # subject lead-in was the dump marker the owner
                    # reported (FC-112: "Kon ho ke baare mein:
                    # Khelna Con Ho SoundCloud par..."). The
                    # translated summary IS the answer.
                    rendered = translated
                    if coverage < 0.8:
                        gap = True
                else:
                    rendered = translator.render_research_summary(
                        subject, answer_text, lang)
                # A drug page with no class in its lead (ranitidine)
                # renders as an honest summary — the four-part
                # standard still requires part (d): the doctor
                # warning, appended here (Round 2).
                if is_medicine and rendered:
                    rendered += " " + translator.medicine_warning(lang)
        if rendered is not None:
            # Research gate (FC-118, Rule 4): NO source line, ever.
            # The old code appended _source_line(hit, lang) here
            # (" (Zariya: Serper — 15 Dec 2026)"); the owner
            # reported that line itself as the dump. Deleted.
            text = rendered
        elif phrases.is_pak_language(lang):
            return (phrases.dont_know(lang), True, _honest_material())
        else:
            text = _research_answer_text(hit) or phrases.dont_know(lang)
            gap = True
    # Deploy G — G1 `answer` shape: a factual KB / research answer
    # ends with one short question back (friend-and-teacher voice).
    # Computed renders (math, leader, medicine, doctor, prices...)
    # never reach this branch — kind is kb/research only here.
    if material.kind in ("kb", "research"):
        text = with_ask_back(text, lang, gap)
    if material.repeat and _REPEAT_PREFIX.get(lang):
        text = _REPEAT_PREFIX[lang] + text
    return text, gap, None
