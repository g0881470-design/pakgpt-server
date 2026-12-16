"""Intent Understanding Layer (Critical Intelligence Repair, Batch 1,
2026-12-15; owner-approved 2026-12-15 ~06:28 PKT).

One function, one job: decide WHAT the user wants before the router
scores anything. Runs inside router.route() as rule 0i, right after
the gibberish rule (0). Returns an IntentDecision ONLY at confidence
>= 0.9 (ordered rules, not scores); anything else returns None and
the existing scoring proceeds untouched. That bounds the blast
radius: a wrong engine rule can only affect messages that match its
explicit patterns.

The 12 intents (audit INTENT_ENGINE.md §2); the engine decides the
ones that are unambiguous patterns and leaves the rest to scoring:
  - GREETING (narrow: short exact greetings only)
  - CAPABILITY_QUESTION ("Can you create a diagram?" — never research)
  - DIAGRAM_REQUEST (imperative + diagram word)
  - IMAGE_REQUEST (image word + request verb)
  - CODING_REQUEST (code word + write/explain/debug/fix)
  - CREATIVE_REQUEST (poem/story/shayari/song forms; bare joke asks
    stay with the proven joke pool — see _creative())
  - RESEARCH_REQUEST (explicit search/latest/current/news markers)
  - EDUCATIONAL_REQUEST (explain/teach/learn + topic; dangling
    "this" goes to CLARIFICATION_REQUEST instead — T04)
  - CLARIFICATION_REQUEST (dangling this/that, clarify markers)
  - music_request (bare live-genre word answering the server's genre
    question — the owner-reported 2026-12-15 genre follow-up)
  - FOLLOW_UP / DIRECT_QUESTION / CASUAL: NOT decided here — the
    router's follow-up machinery (MEM-FIX, A3) and scoring own them.
"""
import re
from dataclasses import dataclass

INTENTS = ("GREETING", "CASUAL", "CAPABILITY_QUESTION", "DIRECT_QUESTION",
           "CREATIVE_REQUEST", "DIAGRAM_REQUEST", "IMAGE_REQUEST",
           "CODING_REQUEST", "RESEARCH_REQUEST", "EDUCATIONAL_REQUEST",
           "FOLLOW_UP", "CLARIFICATION_REQUEST", "SELF_FEATURES",
           "PERSONAL_ADVICE")

# Router category per intent (audit INTENT_ENGINE.md §4). The
# /v1/answer contract (category field) is unchanged.
_CATEGORY = {
    "GREETING": "GREETING",
    "CASUAL": "CASUAL_CONVERSATION",
    "CAPABILITY_QUESTION": "CASUAL_CONVERSATION",
    "DIRECT_QUESTION": "GENERAL_KNOWLEDGE",
    "CREATIVE_REQUEST": "CREATIVE",
    "DIAGRAM_REQUEST": "CASUAL_CONVERSATION",
    "IMAGE_REQUEST": "CASUAL_CONVERSATION",
    "CODING_REQUEST": "CODING",
    "RESEARCH_REQUEST": "CURRENT_AFFAIRS",
    "EDUCATIONAL_REQUEST": "EDUCATIONAL",
    "FOLLOW_UP": "FOLLOW_UP",
    "CLARIFICATION_REQUEST": "AMBIGUOUS",
    # SELF_FEATURES (FC-106, 2026-12-15): a question about PakGPT's
    # OWN features is conversational, never research — the web does
    # not know what PakGPT can do.
    "SELF_FEATURES": "CASUAL_CONVERSATION",
    # PERSONAL_ADVICE (FC-108 follow-up, 2026-12-15): a question
    # about the USER's own life ("mere bhai ki shaadi hai, us ke liye
    # kya tohfa loon?") is conversational advice, never research —
    # the web does not know the user's brother, mother or friend.
    "PERSONAL_ADVICE": "CASUAL_CONVERSATION",
    # Genre follow-up resolves to the music flow, not a generic
    # follow-up (owner-reported 2026-12-15: "Lo-fi" after the genre
    # question must trigger music generation, never a dead-end).
    "music_request": "CASUAL_CONVERSATION",
}


@dataclass
class IntentDecision:
    intent: str                 # one of INTENTS, or "music_request"
    confidence: float           # 0.0-1.0; only >= 0.9 is returned
    topic: str = ""             # extracted topic, if any
    missing_slot: str = ""      # what is missing ("diagram topic", ...)
    rule: str = ""              # which rule fired, for tracing
    artifact: str = ""          # capability artifact ("diagram", ...)

    @property
    def category(self) -> str:
        return _CATEGORY.get(self.intent, "GENERAL_KNOWLEDGE")


_CAPABILITY_VERBS = ("create", "make", "build", "generate", "draw",
                     "design", "write", "banao", "bnao", "banana",
                     "banayen", "banayein", "bana do", "bana", "banae",
                     "banaye", "likh", "likho",
                     # 2026-12-16 (live "video edit" dump): "edit"
                     # + the misspelled Roman Urdu action forms
                     # ("krky do", "karke do", "kar") are capability
                     # verbs too — "kia aap video edit krky do" is a
                     # capability question, never a search query.
                     "edit", "krky", "karky", "karke", "kar", "do")
_CAPABILITY_OPENERS = ("can you", "could you", "will you", "would you",
                       "kya tum", "kya aap", "tum kar sakte",
                       "aap kar sakte", "kya aap kar sakte",
                       # "kia" is the common misspelling of "kya" —
                       # without it the opener never fires and the
                       # question falls through to research (live
                       # 2026-12-16: "kia aap ... video edit krky
                       # do" became a Serper YouTube dump).
                       "kia tum", "kia aap", "kia aap kar sakte",
                       "kia tum kar sakte")
# Artifact words a capability question can ask about. "tool" is
# deliberately absent: "Can you create a hacking tool?" must never
# become a capability yes (the hacking ban owns it).
_CAPABILITY_ARTIFACTS = {
    "diagram": ("diagram", "flowchart", "flow chart", "chart",
                "mind map", "mindmap", "org chart", "uml",
                "er diagram"),
    "image": ("image", "picture", "photo", "tasveer", "tasweer",
              "pic", "illustration", "wallpaper"),
    "code": ("code", "program", "function", "python", "java",
             "javascript", "html", "css", "sql", "algorithm",
             "script", "app", "website"),
    "song": ("song", "gaana", "gana", "geet", "music"),
    "video": ("video", "clip", "film", "movie"),
    "poem": ("poem", "story", "shayari", "ghazal", "nazm", "sher",
             "kahani"),
}
_DIAGRAM_WORDS = ("diagram", "flowchart", "flow chart", "chart",
                  "mind map", "mindmap", "org chart", "uml",
                  "er diagram")
_IMAGE_WORDS = ("image", "picture", "photo", "tasveer", "tasweer",
                "pic", "illustration", "wallpaper")
_CODE_WORDS = ("code", "program", "function", "python", "java",
               "javascript", "html", "css", "sql", "algorithm",
               "debug", "error", "bug")
# "script" is deliberately NOT a code word here: "Urdu script"
# is a writing system, and "Urdu script mein likh kar batao"
# is a language-switch request, not a coding request. A real
# script ask ("Write a Python script") still fires via "python";
# a bare "write a script" falls through to the router's scoring,
# which owns the ambiguity.
_CODE_VERBS = ("write", "likh", "likho", "explain", "samjhao",
               "debug", "fix", "theek", "create", "make", "banao",
               "bnao")
_REQUEST_WORDS = ("write", "likh", "likho", "sunao", "suna", "batao",
                  "tell", "create", "make", "compose", "banao", "bnao")
_RESEARCH_MARKERS = ("search", "find", "latest", "current",
                     "taaza", "news", "khabar",
                     "khabrein", "google", "internet par", "dhoondo",
                     "dhoond")
# "aaj" / "today" / "taza" are NOT research markers on their own:
# they appear in everyday questions ("Aaj mosam kaisa hai?" is
# weather, "Aaj kya hai?" is a date) that the router's own
# detectors own. A news ask still fires via "news"/"khabar"/
# "latest"/"search" above.
# Live music genres (server genre IDs, MUSIC-CONTRACT §6). A bare
# genre word is only a music answer when the genre question was
# just asked — otherwise "Pop" alone is ambiguous, correctly.
_LIVE_GENRES = {"ghazal": "ghazal", "pop": "pop", "folk": "folk",
                "lofi": "lofi", "lo-fi": "lofi", "lo fi": "lofi",
                "cinematic": "cinematic"}
_GENRE_FILLERS = ("wala", "wali", "please", "bhai", "aik", "ek",
                  "jan", "zaroor")
_GENRE_BLOCK = ("kya", "kia", "kaise", "matlab", "likh", "likho",
                "likhna", "sunao", "suna", "batao", "hai", "hota",
                "hoti", "kaun", "kab", "kahan", "kyun")
_MUSIC_TRIGGER_WORDS = ("gaana banao", "gana banao", "song banao",
                        "music banao", "geet banao", "gaana bnao",
                        "gana bnao", "song bnao", "make a song",
                        "gaana bana do", "gaana bana dein")


def _norm_words(message: str) -> list:
    return re.findall(r"[a-z0-9\-]+", (message or "").lower())


def _contains(norm: str, words) -> bool:
    return any((" " + w + " ") in norm for w in words)


def _find_artifact(norm: str):
    for artifact, words in _CAPABILITY_ARTIFACTS.items():
        if _contains(norm, words):
            return artifact
    return None


def _music_genre_in_history(history: list) -> bool:
    """True when the genre question was just asked: an assistant
    turn naming >= 2 live genres, or a user turn with a music
    trigger ("gaana banao"). Only the last 4 turns count."""
    for turn in reversed((history or [])[-4:]):
        text = (turn.get("text") or "").lower()
        if turn.get("role") == "assistant":
            named = 0
            for g in ("ghazal", "pop", "folk", "lofi", "cinematic"):
                if re.search(r"\b" + re.escape(g) + r"\b", text):
                    named += 1
            if named == 0 and re.search(r"\blo[\s\-]?fi\b", text):
                # "lo-fi" / "lo fi" spelling, when "lofi" itself
                # was not already counted above.
                named += 1
            if named >= 2 and ("gaana" in text or "song" in text
                               or "genre" in text or "music" in text):
                return True
        elif turn.get("role") == "user":
            if any(t in text for t in _MUSIC_TRIGGER_WORDS):
                return True
    return False


def _genre_followup(message: str, history: list):
    """Bare live-genre word answering the genre question (owner
    report 2026-12-15 ~06:49 PKT). 'Lo-fi' after 'ghazal, pop, folk,
    lofi ya cinematic?' must trigger music generation, never the
    AMBIGUOUS dead-end. Guards: needs the music history, <= 3
    words, no question/lyrics verb (so 'Ghazal likh do' and
    'Ghazal kya hoti hai' never match)."""
    if not _music_genre_in_history(history):
        return None
    words = _norm_words(message)
    if not words or len(words) > 3:
        return None
    first = words[0]
    # "lo fi" is two tokens; join them for the lookup.
    if first == "lo" and len(words) >= 2 and words[1] == "fi":
        first = "lo fi"
        words = ["lo fi"] + words[2:]
    genre = _LIVE_GENRES.get(first)
    if genre is None:
        return None
    if any(w in _GENRE_BLOCK for w in words):
        return None
    if any(w not in _GENRE_FILLERS and w != first for w in words[1:]):
        # A second content word that is not a filler ("lofi acha
        # hai") is a statement, not a genre pick.
        return None
    return IntentDecision("music_request", 0.95, topic=genre,
                          rule="genre-followup")


def _personal_advice(message: str):
    """FC-108 follow-up (2026-12-15): a personal-advice question
    about the user's own life ("mere bhai ki shaadi hai, us ke liye
    kya tohfa loon?"). The detector + curated reply live in
    app/advice.py; this is only the intent-engine wrapper. Runs
    right after self-features so a personal question can never be
    scored into GENERAL_KNOWLEDGE and researched."""
    from . import advice as _advice
    det = _advice.detect_personal_advice(message)
    if det is None:
        return None
    return IntentDecision("PERSONAL_ADVICE", 0.95,
                          topic=det["occasion"], artifact=det["person"],
                          rule="adv-1")


def _self_features(message: str):
    """FC-106 (2026-12-15): a question about PakGPT's OWN features
    ("What are your core features?", "tum kya kya kar sakte ho?").
    The detector lives in app/features.py (the source of truth);
    this is only the intent-engine wrapper. Runs right after the
    greeting so a self question can never be scored into
    GENERAL_KNOWLEDGE and researched."""
    from . import features as _features
    if _features.detect_self_features(message):
        return IntentDecision("SELF_FEATURES", 0.95, rule="self-feat-1")
    return None


def _capability(norm: str, message: str):
    if not _contains(norm, _CAPABILITY_OPENERS):
        return None
    if not _contains(norm, _CAPABILITY_VERBS):
        return None
    artifact = _find_artifact(norm)
    if artifact is None:
        return None
    # "video edit" is NOT "video banao": editing a video is a
    # capability PakGPT does NOT have yet (owner order 2026-12-16
    # ~10:48 PKT: video edit is a future option; the honest answer
    # is a plain "Sorry, main abhi video edit nahi kar sakta").
    # It must never fall through to the "video" yes-answer.
    if artifact == "video" and " edit " in norm:
        artifact = "video_edit"
    # A topic after "of/about/ka" ("... diagram of Pakistan's
    # economy") rides along; without one the reply asks for it.
    topic = ""
    m = re.search(r"\b(?:of|about|ka|ki|ke)\s+(.+?)\s*[?.!؟]?\s*$",
                  message.strip(), re.IGNORECASE)
    if m and len(m.group(1).split()) >= 2:
        topic = m.group(1).strip()
    return IntentDecision("CAPABILITY_QUESTION", 0.95, topic=topic,
                          missing_slot="" if topic else
                          artifact + " topic",
                          rule="cap-1", artifact=artifact)


def _diagram(norm: str, message: str):
    if not _contains(norm, _DIAGRAM_WORDS):
        return None
    if not (_contains(norm, ("make", "create", "draw", "build",
                             "design", "banao", "bnao", "banana",
                             "banayen"))
            or re.search(r"\b(of|about|ka|ki|ke)\b", norm)):
        return None
    topic = ""
    m = re.search(r"\b(?:of|about)\s+(.+?)\s*[?.!؟]?\s*$",
                  message.strip(), re.IGNORECASE)
    if m:
        topic = m.group(1).strip()
    else:
        m2 = re.search(r"\b(?:ka|ki|ke)\s+(.+?)\s*[?.!؟]?\s*$",
                       message.strip(), re.IGNORECASE)
        if m2 and len(m2.group(1).split()) >= 2:
            topic = m2.group(1).strip()
    return IntentDecision("DIAGRAM_REQUEST", 0.95, topic=topic,
                          missing_slot="" if topic else "diagram topic",
                          rule="diag-1")


def _image(norm: str):
    if not _contains(norm, _IMAGE_WORDS):
        return None
    if not _contains(norm, ("create", "make", "generate", "draw",
                            "design", "banao", "bnao")):
        return None
    return IntentDecision("IMAGE_REQUEST", 0.95, rule="img-1")


def _coding(norm: str):
    if not _contains(norm, _CODE_WORDS):
        return None
    if not _contains(norm, _CODE_VERBS):
        return None
    # A definition ("What is Python?") is not a coding request.
    if re.search(r"\b(what is|kya hai|kya hota hai)\b", norm):
        return None
    return IntentDecision("CODING_REQUEST", 0.95, rule="code-1")


def _creative(message: str):
    # Deliberately NOT decided by the engine. The router's own
    # scoring already owns creative routing, including the
    # boundaries a blanket rule would break: "Mujhe aik sher
    # sunao" must stay GENERAL_KNOWLEDGE (sher is also "lion" —
    # the pipeline's step 5b composes via composer detection
    # whatever the category), "mujhe ek ghazal sunao" is a music
    # request, and "gaana banao" is music, not a composed song.
    # detect_compose_request() returns a form for all of those, so
    # a CREATIVE_REQUEST here overrode them (26 full-suite
    # failures, 2026-12-15). The audit's creative case ("Write a
    # poem") already routes CREATIVE by scoring, so nothing is lost.
    return None


def _clarification(norm: str, message: str, history: list):
    low = (message or "").lower().strip()
    # T04: "Can you explain this in Roman Urdu?" — a dangling
    # "this" with no history. The correct reply names the missing
    # slot ("Kis cheez ko Roman Urdu mein samjhaun?"), never the
    # generic limitation.
    if re.search(r"\bexplain\s+(this|that|it|ye|wo|is|us)\b", low):
        if not history:
            slot = "thing to explain"
            if "roman urdu" in low or "urdu" in low:
                slot = "thing to explain in Roman Urdu"
            return IntentDecision("CLARIFICATION_REQUEST", 0.95,
                                  missing_slot=slot, rule="clar-1")
        return None
    # Dangling-meaning asks ("what do you mean?", "is ka matlab?",
    # bare "matlab kya hai?"). "Crickt ka matlab kya hai?" names
    # its word (cricket) and belongs to the dictionary/meaning
    # path, never clarification — so a content word before "ka
    # matlab" blocks this rule.
    low2 = (message or "").lower()
    if re.search(r"\b(what do you mean|samajh nahi|ye kya|"
                 r"what is this)\b", low2):
        return IntentDecision("CLARIFICATION_REQUEST", 0.9,
                              missing_slot="what you mean",
                              rule="clar-2")
    if re.search(r"\b(is|us|ye|yeh|wo|woh)\s+(ka|ki)\s+matlab\b",
                 low2):
        return IntentDecision("CLARIFICATION_REQUEST", 0.9,
                              missing_slot="what you mean",
                              rule="clar-2")
    if re.match(r"^\s*matlab\b", low2) \
            and len(_norm_words(message)) <= 4:
        return IntentDecision("CLARIFICATION_REQUEST", 0.9,
                              missing_slot="what you mean",
                              rule="clar-2")
    return None


def _research(norm: str, raw: str):
    if not _contains(norm, _RESEARCH_MARKERS):
        return None
    # A question shape ("?" in the ORIGINAL message — norm strips
    # punctuation), or an explicit "for me" ask.
    if "?" in raw or "؟" in raw or _contains(
            norm, ("for me", "mujhe", "batao", "bataein", "dhoondo")):
        return IntentDecision("RESEARCH_REQUEST", 0.9, rule="res-1")
    return None


def _educational(norm: str):
    # A LEARN REQUEST ("Python seekhna hai", "Mujhe Python
    # sikhao", "I want to learn Python") is the router's
    # learn_request (EDUCATIONAL + curated 4-week roadmap) — the
    # engine must not steal it with a generic
    # EDUCATIONAL_REQUEST, or the roadmap path never runs. The
    # list mirrors router._LEARN_WORDS (import would be circular).
    if _contains(norm, ("seekhna", "seekhni", "sekhna", "learn",
                        "roadmap", "sikhao", "course", "parhna hai",
                        "seekhun", "seekhein", "seekhen")):
        return None
    if not _contains(norm, ("explain", "teach", "samjhao", "sikha")):
        return None
    if _contains(norm, _RESEARCH_MARKERS):
        return None
    # A REPEAT ask ("Woh wala topic dobara samjhao") is the
    # router's repeat_topic, not a new lesson.
    if _contains(norm, ("dobara", "phir se", "dobara samjhao",
                        "woh wala", "wo wala", "pehle wala",
                        "pehla wala")):
        return None
    # A language CONSTRAINT ("Explain AI in Roman Urdu") is a
    # MULTILINGUAL request, not a lesson: the router's language
    # handling owns it, and the engine must not steal it. (A language
    # as the TOPIC — "Urdu seekhna hai" — is still educational.)
    if _contains(norm, ("in roman urdu", "in urdu", "in english",
                        "in punjabi", "in sindhi", "in pashto",
                        "in balochi", "in saraiki", "in bengali",
                        "in hindi", "roman urdu mein", "urdu mein",
                        "english mein", "punjabi mein")):
        return None
    return IntentDecision("EDUCATIONAL_REQUEST", 0.9, rule="edu-1")


def _greeting(message: str):
    low = (message or "").strip().lower()
    if low in ("salam", "salaam", "assalamualaikum",
               "assalamu alaikum", "hello", "hi", "hey",
               "walaikum assalam", "walaikum salam",
               "aoa", "good morning", "good evening"):
        return IntentDecision("GREETING", 0.95, rule="grt-1")
    return None


def detect_intent(message: str, lang: str,
                  history: list) -> IntentDecision | None:
    """Ordered rules, first match wins. Returns None unless the
    decision is at confidence >= 0.9 — then the router must not
    override it."""
    text = (message or "").strip()
    if not text:
        return None
    norm = " " + re.sub(r"[^a-z0-9 ]", " ", text.lower()) + " "
    hist = history or []
    # 1. Bare genre word answering the genre question (music).
    d = _genre_followup(text, hist)
    if d is not None:
        return d
    # 2. Greeting.
    d = _greeting(text)
    if d is not None:
        return d
    # 2b. Self-features (FC-106): a question about PakGPT's OWN
    # features must never reach the KB or research.
    d = _self_features(text)
    if d is not None:
        return d
    # 2c. Personal advice (FC-108 follow-up): a question about the
    # user's OWN life must never reach the KB or research either.
    d = _personal_advice(text)
    if d is not None:
        return d
    # 3. Capability beats the artifact (T01): "Can you create a
    # diagram?" is a YES/NO question about ability, never a
    # diagram and never research.
    d = _capability(norm, text)
    if d is not None:
        return d
    # 4. Diagram (imperative).
    d = _diagram(norm, text)
    if d is not None:
        return d
    # 5. Image.
    d = _image(norm)
    if d is not None:
        return d
    # 6. Coding.
    d = _coding(norm)
    if d is not None:
        return d
    # 7. Creative (composer forms, except bare joke asks).
    d = _creative(text)
    if d is not None:
        return d
    # 8. Clarification (dangling "this" BEFORE educational — T04).
    d = _clarification(norm, text, hist)
    if d is not None:
        return d
    # 9. Research (explicit markers only).
    d = _research(norm, text)
    if d is not None:
        return d
    # 10. Educational (explain/teach/learn + topic).
    d = _educational(norm)
    if d is not None:
        return d
    return None


# ---------------------------------------------------------------------------
# Replies for the intents the pipeline answers at step 0g (never KB /
# research). Slot-aware; in the user's language; the mission answer
# stays the two approved reasons only — no "yaad rakhenge" anywhere.
# ---------------------------------------------------------------------------

_DIAGRAM_BRANCHES = {
    "economy": ("Sectors", "Trade & exports", "Employment",
                "Challenges"),
    "default": ("Overview", "Key parts", "How it works",
                "What to know"),
}


def _diagram_outline(topic: str, lang: str) -> str:
    """A text-diagram frame for the topic: title + outline branches.
    The branches are structural labels, never claimed facts — the
    diagram is composed from the topic words, never a web search
    and never a bare KB paragraph presented as the diagram (T02)."""
    low = topic.lower()
    branches = _DIAGRAM_BRANCHES["default"]
    if any(w in low for w in ("economy", "maeeshat", "maeshat")):
        branches = _DIAGRAM_BRANCHES["economy"]
    title = topic.strip().rstrip(".")
    if lang == "ur":
        lines = [f"{title} — خاکہ:"]
        lines += [f"• {b}" for b in branches]
        lines.append("Kis shakha ki tafseel chahiye?")
        return "\n".join(lines)
    if lang == "ur-Latn":
        lines = [f"{title} — diagram:"]
        lines += [f"• {b}" for b in branches]
        lines.append("Kis branch ki tafseel chahiye?")
        return "\n".join(lines)
    lines = [f"{title} — diagram:"]
    lines += [f"• {b}" for b in branches]
    lines.append("Which branch would you like in detail?")
    return "\n".join(lines)


def reply(intent: str, topic: str, missing_slot: str, lang: str,
          artifact: str = "") -> str | None:
    """Slot-aware reply for a step-0g intent, or None when the
    intent is not one this step answers."""
    if intent == "personal_advice":
        # FC-108 follow-up: the curated personal-advice reply, in the
        # user's language, straight from the source of truth — never
        # research, never a source line, never a dump.
        from . import advice as _advice
        return _advice.advice_text(topic or "generic",
                                   artifact or "", lang)
    if intent == "self_features":
        # FC-106: the curated own-features list, in the user's
        # language, straight from the source of truth — never
        # research, never a source line, never invented features.
        from . import features as _features
        return _features.features_text(lang)
    if intent == "capability_question":
        art = artifact or "general"
        # VIDEO EDIT (owner order 2026-12-16 ~10:48 PKT): PakGPT
        # cannot edit videos yet — video work is LATER, chatbot
        # first. The answer is a plain sorry in the user's
        # language, with what it CAN do instead — never a search
        # dump, never a yes.
        if art == "video_edit":
            if lang == "ur":
                return ("سوری، میں ابھی آپ کے لیے ویڈیو ایڈٹ نہیں کر سکتا — "
                        "ویڈیو ایڈٹ ابھی مستقبل کا آپشن ہے۔ میں ابھی آپ سے "
                        "بات کر سکتا ہوں، سوالوں کے جواب دے سکتا ہوں، اور "
                        "کوڈ یا گانے میں مدد کر سکتا ہوں۔ کچھ اور کر دوں؟")
            if lang == "ur-Latn":
                return ("Sorry, main abhi aap ke liye video edit nahi "
                        "kar sakta — video edit abhi future ka option "
                        "hai. Main abhi aap se baat kar sakta hoon, "
                        "sawalon ke jawab de sakta hoon, aur code ya "
                        "gaane mein madad kar sakta hoon. Kuch aur "
                        "kar doon?")
            return ("Sorry, I can't edit a video for you yet — video "
                    "editing is a future feature. Right now I can "
                    "chat, answer questions, and help with code or "
                    "songs. Shall I do something else for you?")
        # Image is PAUSED (owner order 2026-12-15): our own engine is
        # being built, no third-party image model — never claim the
        # capability until it is live. Same honest line in all three
        # languages; no follow-up that promises a picture.
        if art == "image":
            if lang == "ur":
                return ("ابھی نہیں — میں اپنا امیج انجن بنا رہا ہوں، اس لیے تصویر ابھی نہیں بنا سکتا۔ "
                        "جیسے ہی تیار ہوگا، تصویر بنا سکوں گا۔ فی الحال تصویر لفظوں میں بتا دوں؟")
            if lang == "ur-Latn":
                return ("Abhi nahi — main apna image engine bana raha hoon, "
                        "is liye tasveer abhi nahi bana sakta. Jaise hi "
                        "tayyar hoga, tasveer bana sakoon ga. Filhal "
                        "tasveer lafzon mein bata doon?")
            return ("Not yet — I'm building my own image engine, so I "
                    "can't make a picture right now. As soon as it's "
                    "ready, I'll be able to make images. Shall I "
                    "describe the picture in words for now?")
        if lang == "ur":
            base = {
                "diagram": "جی ہاں — میں ڈایاگرام بنا سکتا ہوں۔",
                "code": "جی ہاں — میں کوڈ میں مدد کر سکتا ہوں۔",
                "song": "جی ہاں — میں گانا بنا سکتا ہوں۔",
                "video": "جی ہاں — میں ویڈیو بنا سکتا ہوں۔",
                "poem": "جی ہاں — میں نظم/کہانی لکھ سکتا ہوں۔",
                "general": "جی ہاں، یہ میں کر سکتا ہوں۔",
            }.get(art, "جی ہاں، یہ میں کر سکتا ہوں۔")
            if topic:
                return f"{base} {topic} ka diagram bana doon?"
            if art == "diagram":
                return base + " Diagram kis topic ka ho?"
            if art == "song":
                return (base + " Kis tarah ka gaana chahiye — ghazal, "
                        "pop, folk, lofi ya cinematic?")
            return base + " Thoda aur batayein ke kya chahiye?"
        if lang == "ur-Latn":
            base = {
                "diagram": "Ji haan — main diagram bana sakta hoon.",
                "code": "Ji haan — main code mein madad kar sakta hoon.",
                "song": "Ji haan — main gaana bana sakta hoon.",
                "video": "Ji haan — main video bana sakta hoon.",
                "poem": "Ji haan — main nazm/kahani likh sakta hoon.",
                "general": "Ji haan, ye main kar sakta hoon.",
            }.get(art, "Ji haan, ye main kar sakta hoon.")
            if topic:
                return f"{base} {topic} ka diagram bana doon?"
            if art == "diagram":
                return base + " Diagram kis topic ka ho?"
            if art == "song":
                return (base + " Kis tarah ka gaana chahiye — ghazal, "
                        "pop, folk, lofi ya cinematic?")
            return base + " Thoda aur batayein ke kya chahiye?"
        base = {
            "diagram": "Yes — I can make diagrams.",
            "code": "Yes — I can help with code.",
            "song": "Yes — I can make songs.",
            "video": "Yes — I can make videos.",
            "poem": "Yes — I can write poems and stories.",
            "general": "Yes, I can do that.",
        }.get(art, "Yes, I can do that.")
        if topic:
            return f"{base} Shall I make a diagram of {topic}?"
        if art == "diagram":
            return base + " What topic should the diagram cover?"
        if art == "song":
            return (base + " What kind of song would you like — "
                    "ghazal, pop, folk, lofi or cinematic?")
        return base + " Tell me a little more about what you need."
    if intent == "diagram_request":
        if not topic:
            if lang == "ur":
                return "Diagram kis topic ka ho? Topic batayein."
            if lang == "ur-Latn":
                return "Diagram kis topic ka ho? Topic batayein."
            return "What topic should the diagram cover?"
        return _diagram_outline(topic, lang)
    if intent == "coding_request":
        if lang == "ur":
            return ("Main code mein madad kar sakta hoon. Kis language "
                    "mein, aur code ko kya karna chahiye? Ye batayein, "
                    "phir code ka structure bana doon ga.")
        if lang == "ur-Latn":
            return ("Main code mein madad kar sakta hoon. Kis language "
                    "mein, aur code ko kya karna chahiye? Ye batayein, "
                    "phir code ka structure bana doon ga.")
        return ("I can help with code. Which language, and what should "
                "the code do? Tell me that and I will build the code "
                "structure for you.")
    if intent == "clarification_request":
        slot = missing_slot or "what you mean"
        if lang == "ur":
            if "roman urdu" in slot.lower():
                return "Kis cheez ko Roman Urdu mein samjhaun?"
            return "Kis baat ka matlab pooch rahe hain? Thoda wazeh karein."
        if lang == "ur-Latn":
            if "roman urdu" in slot.lower():
                return "Kis cheez ko Roman Urdu mein samjhaun?"
            return "Kis baat ka matlab pooch rahe hain? Thoda wazeh karein."
        if "roman urdu" in slot.lower():
            return "Which thing would you like me to explain in Roman Urdu?"
        return "What do you mean? Could you say a little more?"
    return None
