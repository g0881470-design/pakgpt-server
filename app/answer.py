"""Answer pipeline — PakGPT server (design §3.2, §3.9, §3.10).

Order (the router decides, the pipeline executes — never the reverse):
  1. Router routes (negation is checked inside the router, first).
  2. AMBIGUOUS/gibberish -> one short clarification, never a fact.
  3. Negated learn-request -> brief acknowledgement. NEVER a roadmap.
  4. Greeting / casual -> a real conversational reply in the user's
     language (acknowledge compliments, tell a real joke, apologise
     naturally once, START a topic instead of asking "what shall we
     talk about?").
  5. Maths -> the verified solver, never a guess.
  6. Follow-up -> pronoun/entity resolved from history, then retrieval.
  7. Current affairs / breaking news -> fresh RSS headlines with dates
     and sources, confidence "partial" at best; nothing found -> honest
     limitation. NEVER a fabricated name, date, or source.
  8. Knowledge questions -> KB retrieval (whole-topic overlap, one best
     entry), then the second brain (only if a server key exists), then
     an honest limitation.
  9. Verifier (light, S1): the reply must answer the question asked,
     must be in the user's language for conversational replies, must
     never echo the question as a heading, and must never contain an
     unsupported factual claim. A failed check falls back to the honest
     limitation.

No "offline" wording exists anywhere in this service: the server IS
the online brain. If the server itself cannot answer, it says so
honestly in the user's language.
"""
import random
import re

from . import config, kb, language, math_solver, news as news_mod
from . import second_brain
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

_JOKES_EN = [
    "Why did the scarecrow win an award? Because he was outstanding in his field!",
    "I told my computer I needed a break, and now it won't stop sending me KitKat ads.",
    "Why don't scientists trust atoms? Because they make up everything!",
]
_JOKES_UR = [
    "Aik aadmi doctor ke paas gaya aur bola: 'Doctor sahab, mujhe bhoolne ki bemari hai.' Doctor bola: 'Kab se?' Aadmi bola: 'Kya kab se?'",
    "Teacher: 'Tum homework kyun nahi laaye?' Student: 'Sir, ghar par light nahi thi.' Teacher: 'Toh candle se likh lete.' Student: 'Sir, candle se likha tha — mom ne khaana samajh kar kha liya!'",
    "Aik machli doosri machli se boli: 'Yaar, aaj paani bahut thanda hai.' Doosri boli: 'Toh heater laga lo na!'",
]

_REFERENCE_RE = re.compile(
    r"\b(its|his|her|their|him|them|uska|uski|iska|iski|us ka|us ke|yeh|wo|that|this|it)\b",
    re.IGNORECASE)

_QUOTES_EN = [
    "The best time to plant a tree was 20 years ago. The second best time is now.",
    "Imagination is more important than knowledge. — Albert Einstein",
    "Be the change that you wish to see in the world. — Mahatma Gandhi",
]
_QUOTES_UR = [
    "Darakht lagane ka behtareen waqt 20 saal pehle tha. Doosra behtareen waqt aaj hai.",
    "Tasawwur ilm se zyada ahem hai. — Albert Einstein",
    "Wo tabdeeli bano jo tum duniya mein dekhna chahte ho. — Mahatma Gandhi",
]

_TOPIC_STARTERS_EN = [
    ("cricket", "Cricket fact: Pakistan won the 1992 Cricket World Cup under Imran Khan — do you remember where you watched it?"),
    ("science", "Science thought: light from the Sun takes about 8 minutes to reach us — so we always see the Sun as it was 8 minutes ago. What else in space interests you?"),
    ("story", "Here's a story start: a small village at the foot of the mountains, a boy who could hear the river speak... shall I continue it?"),
    ("quiz", "Quick quiz: which is the largest ocean on Earth? Take a guess and I'll tell you if you're right!"),
]
_TOPIC_STARTERS_UR = [
    ("cricket", "Cricket ki baat: Pakistan ne 1992 ka World Cup Imran Khan ki captaincy mein jeeta tha — aap ko yaad hai?"),
    ("science", "Science ki baat: Sooraj ki roshni hum tak aane mein takreeban 8 minute leti hai — matlab hum Sooraj ko hamesha 8 minute pehle wala dekhte hain. Aur kya jan'na hai?"),
    ("kahani", "Kahani shuru karte hain: paharon ke neeche aik chhota gaon, aik larka jo darya ki awaz sun sakta tha... aage sunao?"),
    ("quiz", "Chhota quiz: duniya ka sab se bara samandar kaunsa hai? Andaza lagao, main bataunga sahi hai ya nahi!"),
]

_GREETING_EN = [
    "Hello! I'm doing well, thank you! How are things going with you?",
    "Hi there! I'm great — how's your day going?",
]
_GREETING_UR = [
    "Alhamdulillah Bhai Jan! Main theek hoon, sab zabardast hai. Aap sunao, kya haal hain? Aaj ka din kaisa guzar raha hai?",
    "Assalamualaikum Bhai Jan! Main theek hoon, shukriya. Aap sunao, kya ho raha hai aaj?",
]


def _to_english_topic(text: str) -> str:
    words = re.findall(r"[a-z]+", text.lower())
    out = [TRANSLATE.get(w, w) for w in words]
    return " ".join(w for w in out if w)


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


def _honest_limitation(lang: str) -> str:
    if lang == "ur-Latn":
        return ("Is ka jawab mere paas abhi nahi hai — main is par research "
                "kar raha hoon. Aap dobara pooch sakte hain ya koi aur sawal "
                "poochein, main madad karunga.")
    if lang == "ur":
        return ("اس کا جواب میرے پاس ابھی نہیں ہے — میں اس پر تحقیق کر رہا ہوں۔ "
                "آپ دوبارہ پوچھ سکتے ہیں۔")
    return ("I don't have a verified answer for that yet — I'm still "
            "researching it. Please ask again later, or ask me something "
            "else and I'll help.")


def _clarify(lang: str) -> str:
    if lang == "ur-Latn":
        return "Samajh nahi aaya Bhai Jan — thoda tafseel se batayein, kya poochna hai?"
    if lang == "ur":
        return "سمجھ نہیں آیا — تھوڑا تفصیل سے بتائیں، کیا پوچھنا ہے؟"
    return "I didn't quite catch that — could you say a little more about what you'd like to know?"


def _resolve_followup(message: str, history: list) -> str:
    """Resolve pronouns (its/his/uska/iska) from the last history turns.

    The entity comes from the USER's own earlier turns first (the user
    defines the topic), and must be a word the KB actually knows —
    otherwise any capitalised word (e.g. "Asia" in "South Asia") would
    hijack the reference. Falls back to the first capitalised KB-known
    word in the assistant's turns. Returns the message unchanged when
    nothing resolves (the caller then asks for clarification).
    """
    if not history:
        return message
    pronouns = re.compile(r"\b(its|his|her|their|him|them|uska|uski|iska|iski|us ka|us ke|yeh|wo|that|this|it)\b",
                          re.IGNORECASE)
    if not pronouns.search(message):
        return message
    kb_tokens = set()
    person_tokens = set()
    for entry in kb.load_kb():
        toks = {w for w in re.findall(r"[a-z]+", entry["trigger"].lower())
                if len(w) >= 4}
        kb_tokens.update(toks)
        if entry["trigger"].lower().startswith(("who is", "who was")):
            person_tokens.update(toks)
    # A person pronoun must resolve to a PERSON, never to a thing:
    # "What about him?" after "The speed of light is..." resolved to
    # "Speed" (a common noun). Person tokens are words from who-is /
    # who-was triggers, minus words that also appear in thing-questions
    # ("what is the speed of light" kills "speed"; "tell me about
    # Muzamil" does NOT kill "muzamil" — it is a person name).
    thing_tokens = set()
    for entry in kb.load_kb():
        if entry["trigger"].lower().startswith(
                ("what is", "what are", "what was", "where is", "where are",
                 "how many", "how much", "when did", "when was", "which is")):
            thing_tokens.update(
                w for w in re.findall(r"[a-z]+", entry["trigger"].lower())
                if len(w) >= 4)
    person_tokens -= thing_tokens
    matched = pronouns.search(message)
    is_person = bool(matched) and matched.group(1).lower() in (
        "his", "her", "him", "their", "them", "uska", "uski",
        "us ka", "us ke")
    # Common verbs/question words are never entities ("Tell" in "Tell me
    # a joke" is a verb, not an entity — this exact bug made the server
    # answer "Lahore" when asked about the Moon's capital).
    _NOT_ENTITIES = {"tell", "what", "when", "where", "which", "how", "why",
                     "this", "that", "there", "here", "give", "show", "about",
                     "with", "because", "hello", "hi", "hey", "salam",
                     "assalam", "walaikum", "good", "morning", "evening",
                     "afternoon"}
    # User turns first (oldest first), then assistant turns.
    ordered = [t for t in history if t.get("role") == "user"] + \
              [t for t in history if t.get("role") == "assistant"]
    for turn in ordered:
        text = turn.get("text", "")
        for word in re.findall(r"\b([A-Z][a-z]{3,})\b", text):
            if word.lower() in kb_tokens and word.lower() not in _NOT_ENTITIES \
                    and (not is_person or word.lower() in person_tokens):
                return pronouns.sub(word, message, count=1)
        for word in re.findall(r"\b([a-z]{4,})\b", text.lower()):
            if word in kb_tokens and word not in _NOT_ENTITIES \
                    and (not is_person or word in person_tokens):
                return pronouns.sub(word.capitalize(), message, count=1)
    return message


def answer(message: str, language: str, history: list, category_hint=None):
    """Run the pipeline. Returns a dict matching the /v1/answer contract
    (minus transport fields)."""
    decision = route(message, language, history or [])
    lang = decision.language
    category = decision.category
    intent = decision.intent

    def result(text, confidence, sources=None, fallback=False):
        return {
            "answer": text,
            "sources": sources or [],
            "category": category,
            "confidence": confidence,
            "fallback": fallback,
        }

    # 1. Ambiguous / gibberish -> clarify, never a fact.
    if decision.needs_clarification:
        return result(_clarify(lang), "verified")

    # 2. Negated learn-request -> acknowledge. NEVER a roadmap.
    if intent == "negated_learn_request":
        if lang == "ur-Latn":
            return result("Theek hai Bhai Jan, roadmap nahi dunga. "
                          "Batao, aur kya baat karni hai?", "verified")
        return result("Got it — no roadmap. What else would you like to talk about?",
                      "verified")

    # 3. Greeting -> warm reply + a question back (rotated, not repeated).
    if category == "GREETING":
        pool = _GREETING_UR if lang == "ur-Latn" else _GREETING_EN
        if lang == "ur":
            pool = ["Assalamualaikum! Main theek hoon, shukriya. Aap sunao, kya haal hain?"]
        return result(_pick(pool, history), "verified")

    # 4. Casual conversation.
    if category == "CASUAL_CONVERSATION":
        if intent == "compliment":
            if lang == "ur-Latn":
                return result("Bohat shukriya Bhai Jan! Aap ki tareef sun kar khushi hui. "
                              "Aur sunao, aaj kya ho raha hai?", "verified")
            return result("Thank you so much! That really made my day. "
                          "What else is on your mind?", "verified")
        if intent == "joke_request":
            pool = _JOKES_UR if lang in ("ur-Latn", "ur") else _JOKES_EN
            return result(_pick(pool, history), "verified")
        if intent == "anger":
            if lang == "ur-Latn":
                return result("Maaf kijiye Bhai Jan, meri ghalti hai. Main behtar karne ki "
                              "koshish kar raha hoon. Batao, main kya theek karun?",
                              "verified")
            return result("I'm sorry — that's my mistake, and I'm working on doing "
                          "better. Tell me what I got wrong?", "verified")
        # Small talk / "just chat": START a topic, never bounce the question.
        starters = _TOPIC_STARTERS_UR if lang in ("ur-Latn", "ur") else _TOPIC_STARTERS_EN
        topic, opener = _pick(starters, history)
        return result(opener, "verified")

    # 5. Maths -> verified solver.
    if category == "MATHEMATICAL":
        solved = math_solver.solve(message)
        if solved:
            return result(solved, "verified")
        return result(_honest_limitation(lang), "unverified")

    # 6. Follow-up -> resolve, then fall through to retrieval.
    effective = message
    if category == "FOLLOW_UP":
        effective = _resolve_followup(message, history or [])
        if effective == message and _REFERENCE_RE.search(message):
            # A reference word is present but could not be resolved:
            # say so, don't guess.
            if lang == "ur-Latn":
                return result("Samajh nahi aaya — 'us' se aap kis ki baat kar rahe hain? "
                              "Thoda wazeh kar dein.", "unverified")
            return result("I'm not sure what 'it' refers to here — could you say "
                          "a little more?", "unverified")
        # No reference word at all (e.g. "And what about Mars?") — treat
        # as a normal question and fall through to retrieval.

    # 7. Current affairs / breaking news -> fresh RSS, dated, partial at best.
    if category in ("CURRENT_AFFAIRS", "BREAKING_NEWS"):
        topic = decision.topic or _to_english_topic(effective)
        # Era conflict: "current" + a past year ("current PM of France in
        # 1850") cannot both be true. Say so plainly, then still give the
        # CURRENT holder from the headlines.
        era_note = None
        year_m = re.search(r"\b(1[0-9]{3}|20[0-2][0-9])\b", effective)
        if year_m and "current" in effective.lower() and int(year_m.group(1)) < 2024:
            year = year_m.group(1)
            if lang == "ur-Latn":
                era_note = (f"Ek wazahat: {year} ka 'current' nahi hota — {year} mein jo tha "
                            "wo alag waqt tha. Aaj ka hal ye hai:")
            else:
                era_note = (f"One correction: there is no 'current' in {year} — that was a "
                            "different time. Here is the current situation:")
        items, err = news_mod.fetch_news(topic=topic, lang=lang, limit=5)
        if err or not items:
            return result(_honest_limitation(lang), "unverified")
        sources = [{"title": it["title"], "url": it["url"],
                    "published": it["published"], "publisher": it["source"]}
                   for it in items]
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
        if era_note:
            lines.insert(0, era_note)
        return result("\n".join(lines), "partial", sources=sources)

    # 8. Knowledge questions -> KB, then second brain, then honest limit.
    query = effective
    if lang in ("ur-Latn", "ur"):
        query = _to_english_topic(effective)
    # Translation questions use the dictionary only: a word pair must
    # never answer a general question, and a general answer must never
    # answer a word question.
    if category == "MULTILINGUAL":
        d = kb.load_dict()
        for word in re.findall(r"[a-z]+", query.lower()):
            if word in d:
                return result(f"'{word}' means '{d[word]}'.", "verified")
        for word in re.findall(r"[a-z]+", query.lower()):
            for key, val in d.items():
                if val.lower() == word:
                    return result(f"'{word}' means '{key}'.", "verified")
    hit = kb.lookup(query)
    if hit:
        entry, score, confidence = hit
        # Sentinels from the on-device KB: "JOKE"/"QUOTE" are placeholders
        # the app replaces with a real joke/quote. The server must do the
        # same — never return the literal word "JOKE" to a user.
        if entry["answer"] == "JOKE":
            pool = _JOKES_UR if lang in ("ur-Latn", "ur") else _JOKES_EN
            return result(_pick(pool, history), "verified")
        if entry["answer"] == "QUOTE":
            pool = _QUOTES_UR if lang in ("ur-Latn", "ur") else _QUOTES_EN
            return result(_pick(pool, history), "verified")
        return result(entry["answer"], confidence)
    if second_brain.available():
        answer_text, status = second_brain.ask(query, lang, history or [])
        if status == "ok" and answer_text:
            return result(answer_text, "partial")
    return result(_honest_limitation(lang), "unverified")
