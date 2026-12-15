"""Critical Intelligence Repair Batch 1 (2026-12-15): Intent Engine +
Research Gate + genre follow-up.

Audit regression set: T01/T02/T04 must flip to PASS; T03 answers from
the new AI-model KB entry; T08 research stays allowed; T05/T06/T07/
T09/T10 unchanged. Genre follow-up (owner report 2026-12-15 ~06:49
PKT): a bare genre word after the genre question routes to music
generation, never the AMBIGUOUS dead-end.
"""
import uuid

import pytest
from fastapi.testclient import TestClient

from app import intent as intent_mod
from app import research_guard as guard_mod
from app.main import app

GENRE_HIST = [
    {"role": "user", "text": "Song bnao aap aik acha sa"},
    {"role": "assistant",
     "text": "Zaroor! Main aap ke liye gaana bana sakta hoon. Batao, kis "
             "tarah ka gaana chahiye — ghazal, pop, folk, lofi ya "
             "cinematic? App mein 'gaana banao' likh kar genre chunein, "
             "gaana tayyar ho jayega."},
]


def _decide(msg, lang="en", hist=None):
    return intent_mod.detect_intent(msg, lang, hist or [])


# --- Intent unit tests -------------------------------------------------

def test_t01_capability_question():
    d = _decide("Can you create a diagram?")
    assert d is not None and d.intent == "CAPABILITY_QUESTION"
    assert d.artifact == "diagram" and d.confidence >= 0.9
    assert d.rule == "cap-1"


def test_t01_capability_variants():
    assert _decide("Can you make a song?").intent == "CAPABILITY_QUESTION"
    assert _decide("Can you create an image?").artifact == "image"
    assert _decide("Could you draw a flowchart?").intent \
        == "CAPABILITY_QUESTION"


def test_t02_diagram_request():
    d = _decide("Make a diagram of Pakistan's economy.")
    assert d is not None and d.intent == "DIAGRAM_REQUEST"
    assert d.topic == "Pakistan's economy"


def test_t02_diagram_no_topic():
    d = _decide("Draw a flowchart")
    assert d is not None and d.intent == "DIAGRAM_REQUEST"
    assert d.missing_slot == "diagram topic"


def test_t04_clarification():
    d = _decide("Can you explain this in Roman Urdu?", "ur-Latn")
    assert d is not None and d.intent == "CLARIFICATION_REQUEST"
    assert "Roman Urdu" in d.missing_slot


def test_t03_educational():
    d = _decide("Explain what an AI model is.")
    assert d is not None and d.intent == "EDUCATIONAL_REQUEST"


def test_t08_research():
    d = _decide("Can you search today's news?")
    assert d is not None and d.intent == "RESEARCH_REQUEST"


def test_coding_request():
    d = _decide("Write a Python function to sort a list")
    assert d is not None and d.intent == "CODING_REQUEST"


def test_coding_definition_is_not_request():
    # "What is Python?" is a definition, not a write-code request.
    assert _decide("What is Python?") is None


def test_creative_request():
    # The ROUTER owns creative routing (the engine deliberately
    # returns None — see _creative). The boundaries the engine
    # would break are asserted here: sher stays GENERAL_KNOWLEDGE
    # (step 5b composes anyway), ghazal-sunao is music.
    assert _decide("Write a poem about life.") is None
    from app.router import route as _route
    assert _route("Write a poem about life.", "en", []).category \
        == "CREATIVE"
    assert _route("Mujhe aik sher sunao", "ur-Latn", []).category \
        == "GENERAL_KNOWLEDGE"
    assert _route("mujhe ek ghazal sunao", "ur-Latn", []).intent \
        == "music_request"


def test_make_song_stays_music_flow():
    # "gaana banao" is the music flow (audio), not the lyric
    # composer — the engine must not steal the canonical trigger.
    assert _decide("gaana banao") is None
    assert _decide("Song bnao aap aik acha sa") is None
    # "Write a song" (lyrics) goes to the composer via the router.
    assert _decide("Write a song about love") is None
    from app.router import route as _route
    assert _route("Write a song about love", "en", []).category \
        == "CREATIVE"


def test_bare_joke_stays_with_joke_pool():
    # The proven joke path owns bare joke asks; the engine must not
    # move "Tell me a joke." to the composer.
    assert _decide("Tell me a joke.") is None
    assert _decide("Mujhe aik joke sunao") is None


def test_identity_not_stolen():
    assert _decide("What is your name?") is None
    assert _decide("Tumhara naam kya hai?") is None


def test_greeting():
    d = _decide("Assalamualaikum")
    assert d is not None and d.intent == "GREETING"


def test_genre_followup_all_genres():
    for word, gid in (("Lo-fi", "lofi"), ("Ghazal", "ghazal"),
                      ("Pop", "pop"), ("Folk", "folk"),
                      ("Cinematic", "cinematic")):
        d = _decide(word, "ur-Latn", GENRE_HIST)
        assert d is not None, word
        assert d.intent == "music_request", word
        assert d.topic == gid, word


def test_genre_followup_needs_history():
    # A bare genre word with NO music history stays ambiguous.
    assert _decide("Lo-fi", "ur-Latn", []) is None
    assert _decide("Ghazal", "ur-Latn", []) is None


def test_genre_followup_guards():
    # Lyrics and definitions never become a genre pick. ("Ghazal
    # likh do" is creative writing on the server — the composer
    # owns it — but it must NOT route to music generation.)
    for msg in ("Ghazal likh do", "Ghazal kya hoti hai",
                "Lofi acha hai"):
        d = _decide(msg, "ur-Latn", GENRE_HIST)
        assert d is None or d.intent != "music_request", msg


# --- Blast-radius guards: the engine must NOT steal these ----------

def test_engine_does_not_steal_language_requests():
    # "Explain AI in Roman Urdu" is MULTILINGUAL (router-owned).
    assert _decide("Explain AI in Roman Urdu") is None


def test_engine_does_not_steal_aaj_questions():
    # "aaj" is an everyday word, not a research marker: weather
    # and date detectors own these.
    assert _decide("Aaj mosam kaisa hai?") is None
    assert _decide("Aaj kya hai?") is None
    assert _decide("Aaj ka din kaisa guzra?") is None


def test_engine_does_not_steal_meaning_questions():
    # "X ka matlab kya hai?" names its word: dictionary path.
    assert _decide("Crickt ka matlab kya hai?") is None


def test_engine_does_not_steal_repeat_topic():
    hist = [{"role": "user", "text": "What is photosynthesis?"},
            {"role": "assistant", "text": "Photosynthesis is ..."}]
    assert _decide("Woh wala topic dobara samjhao", "ur-Latn",
                   hist) is None


def test_engine_keeps_language_as_topic():
    # A language as the TOPIC of a learn request ("Urdu seekhna
    # hai") is the router's learn_request (curated roadmap), not
    # a generic engine educational decision.
    assert _decide("Urdu seekhna hai") is None
    from app.router import route as _route
    d = _route("Urdu seekhna hai", "ur-Latn", [])
    assert d.category == "EDUCATIONAL" and d.intent == "learn_request"


# --- Batch 1b: two pre-existing live fails (Dec 14 snapshots) ----

def test_taza_khabar_detects_roman_urdu():
    # FL-02 Q53-V3: "Taza khabar batao" detected ps-Latn because
    # the Pashto phrase "za kha" matched INSIDE "taZA KHAbar" —
    # a raw-substring accident. Multi-word markers now need word
    # boundaries, so the news ask detects Roman Urdu and the news
    # step renders Roman Urdu headlines, never English ones.
    from app.language import detect_language
    assert detect_language("Taza khabar batao") == "ur-Latn"


def test_english_pronoun_followup_resolves():
    # FC-046 EN-01: "Where is he now?" (Imran Khan history) never
    # scored FOLLOW_UP — "he"/"she"/"they" were missing from the
    # reference words and the resolver, so the research subject
    # became "he now" and returned a song album.
    from app.router import route as _route
    from app.pipeline import stage_context as _stage
    hist = [{"role": "user", "text": "Who is Imran Khan?"},
            {"role": "assistant",
             "text": "Imran Khan — the former cricketer who led "
                     "Pakistan to win the 1992 Cricket World Cup, "
                     "and later became the Prime Minister of "
                     "Pakistan (2018–2022)."},
            {"role": "user", "text": "Who is his son?"},
            {"role": "assistant",
             "text": "I don't have the answer to this yet."}]
    d = _route("Where is he now?", "en", hist)
    assert d.category == "FOLLOW_UP"
    eff, _rep = _stage("Where is he now?", d, hist)
    assert "Imran Khan" in eff
    # The no-pronoun guard still holds (FL-03 Q10).
    assert _route("Phir kya hua?", "ur-Latn", hist).category \
        == "CASUAL_CONVERSATION"


def test_research_guard_uses_resolved_message():
    # TSB-03: a switch-back rewrite ("wapas train ki baat...") is
    # a recorded resolution — the guard must build the query from
    # the RESOLVED message, not the original. Before this fix the
    # query was "wapas train baat us" ("us" read as United States
    # by the search engine) and the answer came back as American
    # rail content.
    from app import research_guard as _rg
    d = _rg.decide_research(intent="question",
                            category="GENERAL_KNOWLEDGE",
                            message="wapas train ki baat karte hain "
                                    "— us train mein sab se sasti "
                                    "class kaun si hai?",
                            effective="train train mein sab se sasti "
                                      "class kaun si hai?",
                            kb_missed=True, history_resolved=False)
    assert d.allowed
    assert "wapas" not in d.query and "us" not in d.query.split()
    assert "train" in d.query


def test_tsb03_train_cheapest_class_from_kb():
    # The cheapest-train-class fact now lives in the KB, so the
    # topic-switch-back answer never goes to the research lottery.
    from app.pipeline import run as _run
    hist = [{"role": "user",
             "text": "Rawalpindi jaane wali train ka ticket kitne "
                     "ka hota hai?"},
            {"role": "assistant",
             "text": "Ticket ki qeemat class par depend karti hai, "
                     "AC class mehengi hoti hai."},
            {"role": "user", "text": "ab mujhe aik kahani sunao."},
            {"role": "assistant",
             "text": "Aik dafa aik badshah tha jo apni riaya se "
                     "bohat pyar karta tha..."}]
    out = _run("wapas train ki baat karte hain — us train mein sab "
               "se sasti class kaun si hai?", "ur-Latn", hist)
    ans = (out.get("answer") or "").lower()
    assert "economy" in ans and "sasti" in ans, out.get("answer")
    assert "badshah" not in ans and "kahani" not in ans


# --- Research guard unit tests -----------------------------------------

DENY_CASES = [
    ("capability_question", "GENERAL_KNOWLEDGE",
     "Can you create a diagram?"),
    ("diagram_request", "GENERAL_KNOWLEDGE",
     "Make a diagram of Pakistan's economy."),
    ("image_request", "GENERAL_KNOWLEDGE", "Create an image of a cat"),
    ("coding_request", "CODING", "Write a Python function to sort"),
    ("creative_request", "CREATIVE", "Write a poem about the moon"),
    ("greeting", "GREETING", "Assalamualaikum"),
    ("acknowledge", "CASUAL_CONVERSATION", "Theek hai"),
    ("joke_request", "CASUAL_CONVERSATION", "Tell me a joke"),
    ("dua_request", "CASUAL_CONVERSATION", "Mujhe aik dua batao"),
    ("music_request", "CASUAL_CONVERSATION", "Gaana banao"),
    ("video_request", "CASUAL_CONVERSATION", "Video banao"),
    ("playback", "CASUAL_CONVERSATION", "Gaana chalao"),
    ("link_request", "CASUAL_CONVERSATION", "Website ka link do"),
    ("payment_request", "CASUAL_CONVERSATION", "Payment kaise karun"),
    ("opinion", "CASUAL_CONVERSATION", "Tumhe cricket pasand hai?"),
    ("complaint", "CASUAL_CONVERSATION", "App slow hai"),
    ("source_question", "CASUAL_CONVERSATION", "Ye kahan se liya?"),
    ("repeat_request", "CASUAL_CONVERSATION", "Phir se batao"),
    ("negated_learn_request", "CASUAL_CONVERSATION",
     "Main ye nahi seekhna chahta"),
    ("clarification_request", "AMBIGUOUS",
     "Can you explain this in Roman Urdu?"),
    # FC-112 (2026-12-15, owner order ~13:03 PKT): a "capital of X"
    # question must NEVER be researched — the KB holds the world
    # capitals table, and research returned a CapitaLand earnings
    # dump for "What is the capital of Malaysia". The KB answers
    # capitals; a KB miss gets the honest limitation, never research.
    ("question", "GENERAL_KNOWLEDGE",
     "What is the capital of Australia?"),
]

ALLOW_CASES = [
    ("question", "GENERAL_KNOWLEDGE", "What is quantum computing?"),
    ("question", "GENERAL_KNOWLEDGE", "Who wrote the novel War and Peace?"),
    # FC-112 note (2026-12-15): "What is the capital of Australia?"
    # was here until the owner order made capital questions
    # KB-only — it moved to DENY_CASES. A non-capital factual
    # question keeps the allow slot.
    ("question", "GENERAL_KNOWLEDGE",
     "What is the largest desert in the world?"),
    ("question", "GENERAL_KNOWLEDGE",
     "When did the French Revolution begin?"),
    ("question", "EDUCATIONAL", "Explain photosynthesis in plants"),
    ("question", "EDUCATIONAL", "How does a jet engine work?"),
    ("question", "TECHNICAL", "How does a refrigerator cool food?"),
    ("question", "TECHNICAL", "What is the speed of light?"),
    ("question", "HISTORICAL", "Who was the first Mughal emperor?"),
    ("question", "HISTORICAL", "When was the printing press invented?"),
    ("question", "ANALYTICAL", "Why did the Roman Empire fall?"),
    ("question", "ANALYTICAL", "What causes earthquakes?"),
    ("research_request", "CURRENT_AFFAIRS",
     "What is the latest news about Pakistan?"),
    ("research_request", "CURRENT_AFFAIRS",
     "Search today's weather in Karachi"),
    ("question", "GENERAL_KNOWLEDGE", "What is the largest ocean?"),
    ("question", "GENERAL_KNOWLEDGE",
     "How many planets are in the solar system?"),
    ("question", "GENERAL_KNOWLEDGE", "Who painted the Mona Lisa?"),
    ("question", "GENERAL_KNOWLEDGE",
     "What is the chemical formula of water?"),
    ("question", "GENERAL_KNOWLEDGE",
     "Where is the Eiffel Tower located?"),
    ("question", "GENERAL_KNOWLEDGE", "What is DNA made of?"),
]


@pytest.mark.parametrize("intent,category,msg", DENY_CASES)
def test_gate_denies(intent, category, msg):
    d = guard_mod.decide_research(intent=intent, category=category,
                                  message=msg, effective=msg,
                                  kb_missed=True)
    assert d.allowed is False, (msg, d)


@pytest.mark.parametrize("intent,category,msg", ALLOW_CASES)
def test_gate_allows(intent, category, msg):
    d = guard_mod.decide_research(intent=intent, category=category,
                                  message=msg, effective=msg,
                                  kb_missed=True)
    assert d.allowed is True, (msg, d)
    assert d.query, msg


def test_gate_capability_subject_rejected():
    assert guard_mod.extract_subject_checked(
        "Can you create a diagram?") is None
    assert guard_mod.extract_subject_checked(
        "create diagram") is None
    assert guard_mod.extract_subject_checked(
        "What is quantum computing?") == "quantum computing"


def test_gate_no_subject_denied():
    d = guard_mod.decide_research(intent="question",
                                  category="GENERAL_KNOWLEDGE",
                                  message="What is it?",
                                  effective="What is it?",
                                  kb_missed=True)
    assert d.allowed is False
    assert d.reason == "denied_no_subject"


# --- Pipeline (TestClient, no network for these paths) ------------------

def _ask(msg, lang="en", hist=None):
    tok = str(uuid.uuid4())
    with TestClient(app) as c:
        r = c.post("/v1/answer",
                   json={"install_id": tok, "message": msg,
                         "history": hist or [], "language": lang},
                   headers={"Authorization": "Bearer " + tok})
    return r.json()


def test_t01_live_shape():
    d = _ask("Can you create a diagram?")
    assert d["category"] != "GENERAL_KNOWLEDGE"
    assert d["sources"] == []
    a = d["answer"].lower()
    assert "yes" in a and "topic" in a
    assert "tavily" not in a and "source:" not in a


def test_t02_live_shape():
    d = _ask("Make a diagram of Pakistan's economy.")
    assert d["category"] != "GENERAL_KNOWLEDGE"
    a = d["answer"]
    assert "Pakistan" in a and "•" in a
    assert "agriculture" not in a.lower()  # never the bare KB paragraph


def test_t04_live_shape():
    d = _ask("Can you explain this in Roman Urdu?", "ur-Latn")
    a = d["answer"]
    assert "Kis cheez" in a
    assert "Us sawal ka jawab mere paas abhi nahi hai" not in a


def test_t03_live_shape():
    d = _ask("Explain what an AI model is.")
    a = d["answer"].lower()
    assert "ai model" in a and "mathematical" in a
    assert "trained" in a or "train" in a


def test_genre_followup_live():
    d = _ask("Lo-fi", "ur-Latn", GENRE_HIST)
    assert d["category"] == "CASUAL_CONVERSATION"
    a = d["answer"]
    assert "Lo-fi" in a and "gaana banao lofi" in a
    assert "Samajh nahi aaya" not in a
    assert "didn't quite catch" not in a.lower()


def test_genre_followup_live_all_genres():
    for word, gid in (("Ghazal", "ghazal"), ("Pop", "pop"),
                      ("Folk", "folk"), ("Cinematic", "cinematic")):
        d = _ask(word, "ur-Latn", GENRE_HIST)
        assert "Samajh nahi aaya" not in d["answer"], word
        assert ("gaana banao " + gid) in d["answer"], word
