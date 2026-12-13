"""The 7-stage answer pipeline (ChatGPT follow-up audit, Stage 1:
"perfect the Router" — the server must NOT repeat the app's
positional if/else dispatch).

  User Message -> Intent -> Context -> Retrieval -> Reasoning
  -> Answer -> Quality Check

Each stage is one function with one job; a stage never reaches past
the next one. The Quality Check (stage 7, app/quality.py) is a gate
on EVERY answer: if it fails, the server answers honestly instead of
emitting the bad answer. The biggest problem this fixes is the one
ChatGPT named: the user asks one thing and the answer goes another
direction.

Engines (the 7-engine roadmap) map to stages:
  1. Intelligent Router      -> stage_intent
  2. Context & Memory Engine -> stage_context (follow-ups, repeat-topic)
  3. Knowledge Retrieval     -> stage_retrieval (KB / research / news)
  4. Reasoning Engine        -> stage_reasoning (verified maths, era
                                 conflicts, 2-source research checks)
  5. Language Engine         -> stage_language (same-language render)
  6. Response Generator      -> stage_response (assemble the contract)
  7. Evaluation & Improvement-> stage_quality_check (the gate) + tests

Auto-learning rule (mandatory): NOTHING from a user's statement is
ever written into the permanent KB by this pipeline. Unknown
questions go to the /v1/learn APPROVAL queue (app/learn.py) and
enter the KB only after verification (multi-source / admin approval).
There is no code path in this module that writes to the KB.
"""
import random
import re
from dataclasses import dataclass, field

from . import config, kb, language, math_solver, news as news_mod
from . import phrases, quality, research, second_brain, tone, translator
from . import weather as weather_mod
from .router import route

# ---------------------------------------------------------------------------
# Roman Urdu -> English topic words (the app's translation table, S1 subset).
# Without this, "pakistan ki tareekh batao" can never match the English KB.
# ---------------------------------------------------------------------------
TRANSLATE = {
    "tareekh": "history", "samundar": "ocean", "samandar": "ocean",
    "bara": "large", "bari": "large", "sab": "most", "se": "",
    "kaunsa": "which", "konsa": "which", "kaunsi": "which",
    "kitne": "how many", "kitna": "how much", "kahan": "where",
    "kab": "when", "kaise": "how", "kya": "what", "hai": "is",
    "batao": "", "btao": "", "mujhe": "", "meri": "", "mera": "",
    "ke": "of", "ki": "of", "ka": "of", "bare": "about", "baare": "about",
    "mein": "in", "main": "in", "aur": "and", "kaisa": "how",
    "ai": "artificial intelligence",
}

_REFERENCE_RE = re.compile(
    r"\b(its|his|her|their|him|them|uska|uski|iska|iski|us ka|us ke|"
    r"yeh|wo|that|this|it|wahan|wahaan)\b", re.IGNORECASE)

_REPEAT_PREFIX = {
    "en": "Explaining again — ",
    "ur-Latn": "Dobara samjha raha hoon — ",
    "ur": "دوبارہ سمجھا رہا ہوں — ",
}


@dataclass
class Retrieval:
    """What stage 3 found, before reasoning and rendering."""
    text: str = ""
    confidence: str = "unverified"
    sources: list = field(default_factory=list)
    origin: str = "honest"  # kb | research_leader | research_population |
    # news | math | dictionary | second_brain | conversational | honest
    evidence: str = ""      # source snippet (contradiction check)
    claim: str = ""         # the fact asserted (name / amount)
    score: float | None = None  # KB whole-topic overlap, if any
    render: str = "raw"     # raw | kb | math | leader | population | dict
    render_data: dict = field(default_factory=dict)
    conversational: bool = False
    repeat: bool = False


# ---------------------------------------------------------------------------
# Stage 1 — Intent.
# ---------------------------------------------------------------------------

def stage_intent(message: str, lang: str, history: list):
    """Route the message: category + intent + topic + entities."""
    return route(message, lang, history or [])


# ---------------------------------------------------------------------------
# Stage 2 — Context (follow-ups, repeat-topic, entity resolution).
# ---------------------------------------------------------------------------

def _last_user_topic(history: list):
    """The last real user question (not a repeat, not gibberish)."""
    for turn in reversed(history or []):
        if turn.get("role") != "user":
            continue
        text = (turn.get("text") or "").strip()
        if len(text.split()) < 3:
            continue
        if re.match(r"^(.)\1{3,}$", text.lower().replace(" ", "")):
            continue
        if "dobara" in text.lower() or "phir se" in text.lower():
            continue
        return text
    return None


def _resolve_followup(message: str, history: list) -> str:
    """Resolve pronouns (its/his/uska/iska/wahan) from history.

    The entity comes from the USER's own earlier turns first (the user
    defines the topic), and must be a word the KB actually knows —
    triggers AND answers (a capital like "Islamabad" lives in an
    answer, not a trigger — the amendment's known-fail). "wahan"
    prefers a PLACE (a capital city or country name). A person
    pronoun must resolve to a PERSON, never to a thing. Returns the
    message unchanged when nothing resolves.
    """
    if not history:
        return message
    pronouns = re.compile(
        r"\b(its|his|her|their|him|them|uska|uski|iska|iski|us ka|us ke|"
        r"yeh|wo|that|this|it|wahan|wahaan)\b", re.IGNORECASE)
    if not pronouns.search(message):
        return message
    entries = kb.load_kb()
    kb_tokens = set()
    person_tokens = set()
    place_tokens = set()
    for entry in entries:
        trig = entry["trigger"].lower()
        toks = {w for w in re.findall(r"[a-z]+", trig) if len(w) >= 4}
        kb_tokens.update(toks)
        # Answer words count too (capitals live in answers).
        kb_tokens.update(
            w for w in re.findall(r"[a-z]+", entry["answer"].lower())
            if len(w) >= 4)
        if trig.startswith(("who is", "who was")):
            person_tokens.update(toks)
        # Places: capital cities + countries.
        m = re.match(r"^(.+?) is the capital of (.+?)\.?$",
                     entry["answer"].strip())
        if m:
            place_tokens.add(m.group(1).strip().lower())
            place_tokens.add(re.sub(r"^the ", "", m.group(2).strip().lower()))
    thing_tokens = set()
    for entry in entries:
        if entry["trigger"].lower().startswith(
                ("what is", "what are", "what was", "where is", "where are",
                 "how many", "how much", "when did", "when was", "which is")):
            thing_tokens.update(
                w for w in re.findall(r"[a-z]+", entry["trigger"].lower())
                if len(w) >= 4)
    person_tokens -= thing_tokens
    matched = pronouns.search(message)
    ref = matched.group(1).lower() if matched else ""
    is_person = ref in ("his", "her", "him", "their", "them", "uska",
                        "uski", "us ka", "us ke")
    is_place = ref in ("wahan", "wahaan")
    _NOT_ENTITIES = {"tell", "what", "when", "where", "which", "how", "why",
                     "this", "that", "there", "here", "give", "show", "about",
                     "with", "because", "hello", "hi", "hey", "salam",
                     "assalam", "walaikum", "good", "morning", "evening",
                     "afternoon"}
    ordered = [t for t in history if t.get("role") == "user"] + \
              [t for t in history if t.get("role") == "assistant"]
    # "wahan" (there) points at the place JUST named — scan most recent
    # first, so the assistant's "Islamabad is the capital of Pakistan."
    # wins over the user's earlier "Pakistan". Other references keep
    # the user-first order (the user defines the topic).
    if is_place:
        ordered = list(reversed(ordered))

    def _ok(word: str) -> bool:
        w = word.lower()
        if w in _NOT_ENTITIES or w not in kb_tokens:
            return False
        if is_person and w not in person_tokens:
            return False
        if is_place and w not in place_tokens:
            return False
        return True

    for turn in ordered:
        text = turn.get("text", "")
        for word in re.findall(r"\b([A-Z][a-z]{3,})\b", text):
            if _ok(word):
                return pronouns.sub(word, message, count=1)
        for word in re.findall(r"\b([a-z]{4,})\b", text.lower()):
            if _ok(word):
                return pronouns.sub(word.capitalize(), message, count=1)
    # "wahan" with no place found: fall back to any entity (a city is
    # usually the topic even when the KB has no capital entry for it).
    if is_place:
        for turn in ordered:
            text = turn.get("text", "")
            for word in re.findall(r"\b([A-Z][a-z]{3,})\b", text):
                if word.lower() in kb_tokens \
                        and word.lower() not in _NOT_ENTITIES:
                    return pronouns.sub(word, message, count=1)
    return message


def stage_context(message: str, decision, history: list):
    """Resolve the message against history.

    Returns (effective_message, repeat_topic_text_or_None)."""
    if decision.intent == "repeat_topic":
        last = _last_user_topic(history)
        if last:
            return last, last
        return message, None
    if decision.category == "FOLLOW_UP":
        return _resolve_followup(message, history or []), None
    return message, None


# ---------------------------------------------------------------------------
# Stage 3 — Retrieval.
# ---------------------------------------------------------------------------

def _pick(pool, history):
    """Rotate a pool so the same reply is not repeated in this session.
    Pool items may be strings or (topic, text) tuples; rotation is
    compared on the reply TEXT, never on the tuple."""
    used = {t.get("text", "") for t in (history or [])
            if t.get("role") == "assistant"}

    def _text(item):
        return item[1] if isinstance(item, tuple) else item

    fresh = [p for p in pool if _text(p) not in used]
    return random.choice(fresh if fresh else pool)


def _pool_text(kind: str, lang: str, history):
    """A conversational reply of `kind` in `lang` (rotated)."""
    text = phrases.pool(kind, lang)
    if text is None:
        return None
    if isinstance(text, list):
        return _pick(text, history)
    return text


def _to_english_topic(text: str) -> str:
    words = re.findall(r"[a-z]+", text.lower())
    out = [TRANSLATE.get(w, w) for w in words]
    return " ".join(w for w in out if w)


def _era_note(effective: str, lang: str):
    """'current X in 1850' cannot be true. Returns the note or None."""
    year_m = re.search(r"\b(1[0-9]{3}|20[0-2][0-9])\b", effective)
    if not year_m or "current" not in effective.lower():
        return None
    if int(year_m.group(1)) >= 2024:
        return None
    year = year_m.group(1)
    if lang == "ur-Latn":
        return (f"Ek wazahat: {year} ka 'current' nahi hota — {year} mein jo tha "
                "wo alag waqt tha.")
    if lang == "ur":
        return (f"ایک وضاحت: {year} کا 'موجودہ' نہیں ہوتا — {year} میں جو تھا "
                "وہ الگ وقت تھا۔")
    return (f"One correction: there is no 'current' in {year} — that was a "
            "different time.")


def _research_first(effective: str, lang: str):
    """S2 research for leader / population questions, any category.

    Returns a Retrieval or None. An era conflict (past year + current)
    returns an honest limitation, never a researched guess."""
    era = _era_note(effective, lang)
    leader = research.detect_leader_question(effective)
    pop = research.detect_population_question(effective)
    if leader is None and pop is None:
        return None
    if era is not None:
        return Retrieval(
            text=era + "\n" + phrases.dont_know(lang),
            confidence="unverified", origin="honest", render="raw")
    if leader is not None:
        role, country = leader
        found = research.research_leader(role, country)
        if found:
            return Retrieval(
                text="", confidence="partial", sources=found["sources"],
                origin="research_leader", evidence=found["evidence"],
                claim=found["name"], render="leader",
                render_data={"name": found["name"], "role": found["role"],
                             "country": found["country"],
                             "since": found["since"]})
    if pop is not None:
        found = research.research_population(pop)
        if found:
            return Retrieval(
                text="", confidence="partial", sources=found["sources"],
                origin="research_population", evidence=found["evidence"],
                claim=found["amount"], render="population",
                render_data={"place": found["place"],
                             "amount": found["amount"]})
    return None


def stage_retrieval(message: str, effective: str, decision, lang: str,
                    history: list, repeat_topic):
    """Find the answer's raw material. Never invents: a miss returns
    an honest limitation (origin 'honest')."""
    category = decision.category
    intent = decision.intent

    # 1. Ambiguous / gibberish -> one short clarification, never a fact.
    if decision.needs_clarification:
        return Retrieval(text=phrases.clarify(lang), confidence="verified",
                         origin="conversational", render="raw",
                         conversational=True)

    # 2. Negated learn-request -> brief acknowledgement. NEVER a roadmap.
    if intent == "negated_learn_request":
        text = _pool_text("negated_learn", lang, history) or \
            phrases.dont_know(lang)
        return Retrieval(text=text, confidence="verified",
                         origin="conversational", render="raw",
                         conversational=True)

    # 3. Sarcasm BEFORE everything else conversational: a sarcastic jab
    # must never get a tone-deaf thank-you (the S1 failure) — and it
    # must be caught whatever the router scored, because a sarcastic
    # sentence rarely carries a casual-category signal.
    if tone.detect_sarcasm(message, history or []):
        reply = tone.sarcasm_reply(lang)
        if reply is None:  # native-script Pak code: no sarcasm line
            reply = phrases.dont_know(lang)
        return Retrieval(text=reply, confidence="verified",
                         origin="conversational", render="raw",
                         conversational=True)

    # 4. Greeting -> warm reply + a question back (rotated).
    if category == "GREETING":
        text = _pool_text("greeting", lang, history) or phrases.dont_know(lang)
        return Retrieval(text=text, confidence="verified",
                         origin="conversational", render="raw",
                         conversational=True)

    # 5. Casual conversation.
    if category == "CASUAL_CONVERSATION":
        if intent == "compliment":
            text = _pool_text("compliment", lang, history) or phrases.dont_know(lang)
        elif intent == "joke_request":
            text = _pool_text("joke", lang, history) or phrases.dont_know(lang)
        elif intent == "anger":
            text = _pool_text("anger", lang, history) or phrases.dont_know(lang)
        elif intent == "whats_up":
            text = _pool_text("whats_up", lang, history) or phrases.dont_know(lang)
        else:
            # Small talk / "just chat": START a topic, never bounce it.
            starter = _pool_text("topic_starter", lang, history)
            text = starter[1] if isinstance(starter, tuple) else starter
            text = text or phrases.dont_know(lang)
        return Retrieval(text=text, confidence="verified",
                         origin="conversational", render="raw",
                         conversational=True)

    # 6. Maths -> the verified solver (structured, for rendering).
    if category == "MATHEMATICAL":
        solved = math_solver.solve_structured(message)
        if solved:
            kind, data = solved
            return Retrieval(text="", confidence="verified", origin="math",
                             render="math", render_data={"kind": kind, **data})
        return Retrieval(text=phrases.dont_know(lang), confidence="unverified",
                         origin="honest", render="raw")

    # 7. Follow-up that could not be resolved: say so, don't guess.
    if category == "FOLLOW_UP" and effective == message \
            and _REFERENCE_RE.search(message) and not repeat_topic:
        text = _pool_text("unresolved_ref", lang, history) or phrases.dont_know(lang)
        return Retrieval(text=text, confidence="unverified",
                         origin="conversational", render="raw",
                         conversational=True)

    # 8. Repeat-topic: re-answer the last topic from the KB.
    if repeat_topic:
        query = repeat_topic
        if lang in ("ur-Latn", "ur"):
            query = _to_english_topic(repeat_topic)
        hit = kb.lookup(query)
        if hit:
            entry, score, conf = hit
            return Retrieval(text=entry["answer"], confidence=conf,
                             origin="kb", score=score, render="kb",
                             repeat=True)
        return Retrieval(text=phrases.dont_know(lang), confidence="unverified",
                         origin="honest", render="raw")

    # 9. S2 research first (leader / population), any category.
    researched = _research_first(effective, lang)
    if researched is not None:
        return researched

    # 9b. Live weather (Open-Meteo, free, no key) — any category.
    weather_place = weather_mod.detect_weather_question(effective)
    if weather_place is not None:
        if weather_place == "":
            # No city given: ask which city, never guess one.
            if lang == "ur-Latn":
                text = "Kis sheher ka mausam poochna hai? Sheher ka naam batayein."
            elif lang == "ur":
                text = "کس شہر کا موسم پوچھنا ہے؟ شہر کا نام بتائیں۔"
            else:
                text = "Which city's weather would you like to know? Please tell me the city name."
            return Retrieval(text=text, confidence="verified",
                             origin="conversational", render="raw",
                             conversational=True)
        found = weather_mod.get_weather(weather_place)
        if found:
            return Retrieval(text="", confidence="partial",
                             sources=found["sources"], origin="weather",
                             render="weather", render_data=found)
        return Retrieval(text=phrases.dont_know(lang),
                         confidence="unverified", origin="honest",
                         render="raw")

    # 10. Current affairs / breaking news -> fresh RSS, dated, partial.
    if category in ("CURRENT_AFFAIRS", "BREAKING_NEWS"):
        topic = decision.topic or _to_english_topic(effective)
        items, err = news_mod.fetch_news(topic=topic, lang=lang, limit=5)
        if err or not items:
            return Retrieval(text=phrases.dont_know(lang),
                             confidence="unverified", origin="honest",
                             render="raw")
        sources = [{"title": it["title"], "url": it["url"],
                    "published": it["published"], "publisher": it["source"]}
                   for it in items]
        era = _era_note(effective, lang)
        if lang == "ur-Latn":
            lines = [f"Taazi khabrein ({items[0]['published']}):"]
            lines += [f"- {it['title']} ({it['source']}, {it['published']})"
                      for it in items[:3]]
            lines.append("Ye headlines se hai — poori tasdeeq ke liye sources dekhein.")
        else:
            lines = [f"Latest headlines ({items[0]['published']}):"]
            lines += [f"- {it['title']} ({it['source']}, {it['published']})"
                      for it in items[:3]]
            lines.append("This is from the headlines — check the sources for full confirmation.")
        if era:
            lines.insert(0, era)
        return Retrieval(text="\n".join(lines), confidence="partial",
                         sources=sources, origin="news", render="raw")

    # 11. Knowledge questions -> KB, then second brain, then honest limit.
    query = effective
    if lang in ("ur-Latn", "ur"):
        query = _to_english_topic(effective)
    if category == "MULTILINGUAL":
        d = kb.load_dict()
        for word in re.findall(r"[a-z]+", query.lower()):
            if word in d:
                return Retrieval(text="", confidence="verified",
                                 origin="dictionary", render="dict",
                                 render_data={"word": word,
                                              "meaning": d[word]})
        for word in re.findall(r"[a-z]+", query.lower()):
            for key, val in d.items():
                if val.lower() == word:
                    return Retrieval(text="", confidence="verified",
                                     origin="dictionary", render="dict",
                                     render_data={"word": key,
                                                  "meaning": word})
    hit = kb.lookup(query)
    if hit:
        entry, score, conf = hit
        if entry["answer"] == "JOKE":
            text = _pool_text("joke", lang, history) or phrases.dont_know(lang)
            return Retrieval(text=text, confidence="verified",
                             origin="conversational", render="raw",
                             conversational=True)
        if entry["answer"] == "QUOTE":
            text = _pool_text("quote", lang, history) or phrases.dont_know(lang)
            return Retrieval(text=text, confidence="verified",
                             origin="conversational", render="raw",
                             conversational=True)
        return Retrieval(text=entry["answer"], confidence=conf,
                         origin="kb", score=score, render="kb")
    if second_brain.available():
        answer_text, status = second_brain.ask(query, lang, history or [])
        if status == "ok" and answer_text:
            return Retrieval(text=answer_text, confidence="partial",
                             origin="second_brain", render="raw")
    return Retrieval(text=phrases.dont_know(lang), confidence="unverified",
                     origin="honest", render="raw")


# ---------------------------------------------------------------------------
# Stage 4 — Reasoning.
# ---------------------------------------------------------------------------

def stage_reasoning(retrieval: Retrieval, decision, lang: str):
    """Verify what retrieval found. Maths is computed, not guessed;
    research is capped at 'partial' (one pipeline, one source, is not
    certainty); a KB hit keeps the score the lookup measured."""
    if retrieval.origin in ("research_leader", "research_population"):
        retrieval.confidence = "partial"  # never "verified" from research
    return retrieval


# ---------------------------------------------------------------------------
# Stage 5 — Language (render the reasoning in the user's language).
# ---------------------------------------------------------------------------

def stage_language(retrieval: Retrieval, lang: str):
    """Render the retrieved fact in the reply language.

    Pak languages (pa/sd/ps/bal/skr, both scripts): an unrenderable
    factual answer becomes the in-language honest limitation — never
    an English answer. For en / ur-Latn / ur, an unrenderable fact
    stays English and is flagged language_gap by the quality gate
    (measured, not claimed fluent)."""
    text = retrieval.text
    gap = False
    if retrieval.render == "kb":
        rendered = translator.render_kb_answer(text, lang)
        if rendered is not None:
            text = rendered
        elif phrases.is_pak_language(lang):
            # Pak language + unrenderable fact: honest limitation, and
            # the confidence MUST drop with it (a "verified" I-don't-know
            # would be a lie).
            return (phrases.dont_know(lang),
                    Retrieval(text="", confidence="unverified",
                              origin="honest", render="raw"), True)
        else:
            gap = True  # English factual answer for a non-English request
    elif retrieval.render == "math":
        rendered = translator.render_math(retrieval.render_data["kind"],
                                          retrieval.render_data, lang)
        if rendered is not None:
            text = rendered
        elif phrases.is_pak_language(lang):
            return (phrases.dont_know(lang),
                    Retrieval(text="", confidence="unverified",
                              origin="honest", render="raw"), True)
        else:
            d = retrieval.render_data
            if d["kind"] == "percent":
                text = f"{d['pct']}% of {d['base']} is {d['result']}."
            elif d["kind"] == "equation":
                text = f"x = {d['x']}."
            else:
                text = f"{d['expr']} = {d['result']}."
            gap = True
    elif retrieval.render == "leader":
        d = retrieval.render_data
        rendered = translator.render_leader(d["name"], d["role"],
                                            d["country"], d["since"], lang)
        if rendered is not None:
            text = rendered
        elif phrases.is_pak_language(lang):
            return (phrases.dont_know(lang),
                    Retrieval(text="", confidence="unverified",
                              origin="honest", render="raw"), True)
        else:
            text = (f"The current {d['role']} of {d['country']} is "
                    f"{d['name']}"
                    f"{' (in office since ' + d['since'] + ')' if d['since'] else ''}.")
            gap = True
    elif retrieval.render == "population":
        d = retrieval.render_data
        rendered = translator.render_population(d["place"], d["amount"], lang)
        if rendered is not None:
            text = rendered
        elif phrases.is_pak_language(lang):
            return (phrases.dont_know(lang),
                    Retrieval(text="", confidence="unverified",
                              origin="honest", render="raw"), True)
        else:
            text = f"The population of {d['place']} is {d['amount']}."
            gap = True
    elif retrieval.render == "dict":
        d = retrieval.render_data
        rendered = translator.render_dict(d["word"], d["meaning"], lang)
        if rendered is not None:
            text = rendered
        elif phrases.is_pak_language(lang):
            return (phrases.dont_know(lang),
                    Retrieval(text="", confidence="unverified",
                              origin="honest", render="raw"), True)
        else:
            text = f"'{d['word']}' means '{d['meaning']}'."
            gap = True
    elif retrieval.render == "weather":
        rendered = translator.render_weather(retrieval.render_data, lang)
        if rendered is not None:
            text = rendered
        elif phrases.is_pak_language(lang):
            return (phrases.dont_know(lang),
                    Retrieval(text="", confidence="unverified",
                              origin="honest", render="raw"), True)
        else:
            d = retrieval.render_data
            cond = f" with {d.get('condition_en')}" if d.get("condition_en") else ""
            text = (f"The weather in {d['place']} is {d.get('temp_c')}°C"
                    f"{cond}.")
            gap = True
    if retrieval.repeat and _REPEAT_PREFIX.get(lang):
        text = _REPEAT_PREFIX[lang] + text
    return text, retrieval, gap


# ---------------------------------------------------------------------------
# Stage 6 — Response Generator. Stage 7 — Quality Check (the gate).
# ---------------------------------------------------------------------------

def stage_response(text: str, retrieval: Retrieval, decision,
                   quality_check: str, language_gap: bool):
    return {
        "answer": text,
        "sources": retrieval.sources,
        "category": decision.category,
        "confidence": retrieval.confidence,
        "fallback": False,
        "quality_check": quality_check,
        "language_gap": language_gap,
    }


def run(message: str, lang: str, history: list, category_hint=None):
    """Run the full pipeline. Returns the /v1/answer contract dict
    (minus transport fields)."""
    history = history or []
    # Stage 1 — Intent.
    decision = stage_intent(message, lang, history)
    # Stage 2 — Context.
    effective, repeat_topic = stage_context(message, decision, history)
    # Stage 3 — Retrieval.
    retrieval = stage_retrieval(message, effective, decision, lang,
                                history, repeat_topic)
    # Stage 4 — Reasoning.
    retrieval = stage_reasoning(retrieval, decision, lang)
    # Stage 5 — Language.
    text, retrieval, gap = stage_language(retrieval, lang)
    # Stage 6 — Response Generator (provisional; stage 7 may replace it).
    out = stage_response(text, retrieval, decision, "passed", gap)
    # Stage 7 — Quality Check (the gate).
    passed, failed, gate_gap = quality.check(
        text, question=message, language=lang, category=decision.category,
        confidence=retrieval.confidence, sources=retrieval.sources,
        origin=retrieval.origin,
        conversational=retrieval.conversational,
        score=retrieval.score, evidence=retrieval.evidence,
        claim=retrieval.claim)
    if gate_gap:
        out["language_gap"] = True
    if not passed:
        # Never emit the bad answer: the honest limitation instead,
        # in the user's language, with the check name for observability.
        return {
            "answer": phrases.dont_know(lang),
            "sources": [],
            "category": decision.category,
            "confidence": "unverified",
            "fallback": False,
            "quality_check": "failed:" + failed,
            "language_gap": False,
        }
    return out
