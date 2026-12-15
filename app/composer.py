"""Own creative composer (owner order 2026-12-14 ~07:48 PKT, F-B).

A creative composition request ("Mujhy aik song likh kr do") must
PRODUCE the thing — a song, poem, shayari, story or joke in the
user's own language — never the dead-end ("Is ka jawab mere paas
abhi nahi hai"). Before this module, CREATIVE had no handler at all
in the pipeline: the request fell through the KB, the research
engine and the honest limitation.

Everything here is ORIGINAL — short verses and stories written for
this engine, with the user's topic woven in. No copied lyrics, no
outside model, no other engine. Each composition ends with a
question back, so the conversation keeps going (the owner's
Muse-like target: compose a fresh reply, ask back, keep talking).

Forms: song, poem (nazm), shayari, story, joke. Languages:
ur-Latn + en fully; ur (script) with script templates. Pak Roman
codes use the ur-Latn templates (the documented fallback —
understood across Pakistan).
"""
from __future__ import annotations

import random
import re

_FORMS = {
    "song": ["song", "gaana", "gana", "geet", "song likh", "gaana likh"],
    "poem": ["poem", "nazm", "poetry", "kavita"],
    "shayari": ["shayari", "sher", "ghazal", "shairi"],
    "story": ["story", "kahani", "kahaani", "qissa", "afsana"],
    "joke": ["joke", "latifa", "latifa", "mazahiya", "funny",
             # FC-117 (Deploy D): Urdu-script latifa was missing —
             # "ایک لطیفہ سناؤ" never reached the composer.
             "لطیفہ", "مذاحیہ"],
}
_REQUEST_WORDS = {"likh", "likho", "likhna", "likh do", "likh kar do",
                  "likh kr do", "suna", "sunao", "suna do", "batao",
                  "btao", "write", "compose", "create", "make",
                  "bana", "banao", "dedo", "de do", "chahiye",
                  # FC-117 (Deploy D): "Tell me a funny joke about
                  # cricket" has no other request word — "tell" is
                  # one.
                  "tell"}
_STRIP_WORDS = {"mujhe", "mujhy", "mujh", "aik", "ek", "mera", "meri",
                "mere", "ko", "ka", "ki", "ke", "par", "per", "mein",
                "main", "me", "do", "kr", "kar", "de", "please", "plz",
                "a", "an", "the", "for", "me", "please", "bhai", "jan",
                "zara", "thora", "thoda", "si", "sa", "toh", "to",
                "bhi", "aur", "ya", "na", "hai", "hain", "ho",
                "about", "on", "of", "with", "in",
                # "Another" markers (discipline CD2-RV-03, 2026-12-15):
                # "koi doosri kahani sunao" asks for a DIFFERENT story —
                # "koi doosri" is not a topic, it is the request itself.
                # Without this the composer rendered the same template
                # with topic "koi doosri" — a mangled copy, not a new
                # story.
                "koi", "doosri", "dosri", "doosra", "dosra", "doosre",
                "dosre", "nai", "nayi", "naya", "new", "another",
                "different", "phir", "dobara", "aur ek", "aik aur"}

# ---------------------------------------------------------------------------
# Original templates — {topic} is the user's topic, {ask} is the
# question back. Written for this engine; not copied from anywhere.
# ---------------------------------------------------------------------------
_SONG_UR_LATN = [
    ("{topic} ke naam ye geet hai,\n"
     "Dil se nikli hui ye baat hai.\n"
     "Chandni raat mein jo sapne bune,\n"
     "Un sapno ki ye mulaqat hai.\n\n"
     "{topic} ki khushboo har taraf hai,\n"
     "Ye zindagi bhi kitni pyari hai.\n"
     "{ask}"),
    ("Suno suno, ye geet {topic} ka hai,\n"
     "Har dhun mein chhupa aik fasana hai.\n"
     "Subah ki kiran, shaam ki chhaon,\n"
     "{topic} se hi to zamana hai.\n\n"
     "Gaate raho, muskurate raho,\n"
     "Yehi to zindagi ka tarana hai.\n"
     "{ask}"),
    ("{topic}, {topic}, dil ki sada hai,\n"
     "Ye geet to bas teri hi ada hai.\n"
     "Badal chhaye ya dhoop khile,\n"
     "{topic} ka saath har jagah hai.\n\n"
     "Aao mil kar gaayein ye geet,\n"
     "Khushiyon ki yehi to wajah hai.\n"
     "{ask}"),
]
_SONG_EN = [
    ("A song for {topic},\n"
     "Sung straight from the heart.\n"
     "In the morning light, in the evening shade,\n"
     "{topic} is where it starts.\n\n"
     "Sing along, keep smiling,\n"
     "That is how the journey goes.\n"
     "{ask}"),
    ("Listen close, this tune is {topic},\n"
     "Every note a story to tell.\n"
     "Through the rain and through the sun,\n"
     "{topic} makes everything well.\n\n"
     "So sing it loud and sing it clear,\n"
     "A song that we all know well.\n"
     "{ask}"),
]
_SONG_UR = [
    ("{topic} کے نام یہ گیت ہے،\n"
     "دل سے نکلی ہوئی یہ بات ہے۔\n"
     "چاندنی رات میں جو سپنے بنے،\n"
     "ان سپنوں کی یہ ملاقات ہے۔\n\n"
     "{topic} کی خوشبو ہر طرف ہے،\n"
     "یہ زندگی بھی کتنی پیاری ہے۔\n"
     "{ask}"),
]
_POEM_UR_LATN = [
    ("{topic} par likhi ye nazm hai,\n"
     "Har lafz mein chhupa aik raaz hai.\n"
     "Waqt guzarta hai, baatein rehti hain,\n"
     "{topic} ki yaadein har saans mein hain.\n\n"
     "Jo dil mein hai, wo kaagaz par hai,\n"
     "Ye nazm to bas aik aaghaz hai.\n"
     "{ask}"),
    ("Ye nazm {topic} par hai,\n"
     "Subah ki pehli kiran {topic} hai,\n"
     "Shaam ki thandak bhi {topic} hai.\n"
     "Zindagi ke har mod par,\n"
     "Dil ke kareeb bas {topic} hai.\n"
     "{ask}"),
]
_POEM_EN = [
    ("A poem on {topic},\n"
     "Every word holds a little light.\n"
     "Time moves on, but memories stay,\n"
     "{topic} is with us day and night.\n\n"
     "What the heart feels, the page now knows,\n"
     "This poem is where it starts.\n"
     "{ask}"),
]
_POEM_UR = [
    ("{topic} پر لکھی یہ نظم ہے،\n"
     "ہر لفظ میں چھپا ایک راز ہے۔\n"
     "وقت گزرتا ہے، باتیں رہتی ہیں،\n"
     "{topic} کی یادیں ہر سانس میں ہیں۔\n"
     "{ask}"),
]
_SHAYARI_UR_LATN = [
    ("{topic} ki baat jo dil mein utar jaye,\n"
     "Wo lamha kabhi dil se nahi jaye.\n"
     "{ask}"),
    ("Chandni raat aur {topic} ka saath,\n"
     "Dil chahta hai bas yehi har baat.\n"
     "{ask}"),
    ("{topic} se mili jo khushi hai,\n"
     "Wo khushi har khushi se judaa hai.\n"
     "{ask}"),
    # Fourth template (discipline CD2-RV-06, 2026-12-15): only three
    # shers meant the third request always repeated one of them.
    ("Raaton ki khamoshi mein {topic} ki sada,\n"
     "Dil ke har kone mein basi hai ye wafa.\n"
     "{ask}"),
]
_SHAYARI_EN = [
    ("Of {topic}, the heart keeps singing,\n"
     "A little joy that keeps on ringing.\n"
     "{ask}"),
]
_SHAYARI_UR = [
    ("{topic} کی بات جو دل میں اتر جائے،\n"
     "وہ لمحہ کبھی دل سے نہیں جائے۔\n"
     "{ask}"),
]
_STORY_UR_LATN = [
    ("Aik dafa ki baat hai, {topic} ki kahani hai.\n"
     "Aik chhota sa gaon tha, wahan aik aadmi rehta tha jo har "
     "roz subah uth kar {topic} ke baare mein sochta tha.\n"
     "Aik din us ne faisla kiya ke wo {topic} ko apni zindagi ka "
     "hissa bana lega — mehnat se, sachchai se, aur dil se.\n"
     "Waqt guzra, mushkilein aayein, lekin us ne haar nahi mani.\n"
     "Aakhir mein us ki mehnat rang layi, aur gaon ke log kehte "
     "hain: jo dil se chahe, wo mil hi jata hai.\n"
     "{ask}"),
    ("{topic} ki kahani suno.\n"
     "Aik bacha tha jo har shaam apne dada ke paas baith kar "
     "{topic} ki kahaniyan sunta tha.\n"
     "Dada kehte: beta, {topic} wo cheez hai jo insaan ko insaan "
     "banati hai — is ko kabhi mat bhoolna.\n"
     "Bacha bara hua, duniya dekhi, lekin dada ki baat dil mein "
     "rahi.\n"
     "Aaj wo bacha khud dada hai, aur apne bachon ko wahi kahani "
     "suna raha hai.\n"
     "{ask}"),
    # Third template (discipline CD2-RV-03, 2026-12-15): only two
    # stories meant the third request always repeated one of them.
    # It must contain the word "kahani" — the FB compose test
    # asserts the composed story contains it.
    ("Aik chhota sa sheher tha, wahan aik ustad rehta tha. Ye us "
     "ustad ki kahani hai jo {topic} ko apni zindagi ka usool bana "
     "chuka tha.\n"
     "Log kehte: ustad, {topic} se kya milta hai? Ustad muskurata "
     "aur kehta: {topic} se woh milta hai jo paisa nahi de sakta.\n"
     "Aik din sheher mein mushkil aayi, aur sirf ustad ke shagird "
     "khare rahe — kyunke unhon ne {topic} ko seekha tha, sirf "
     "suna nahi tha.\n"
     "Tab se sheher ke log kehte hain: {topic} sirf aik lafz nahi, "
     "aik rasta hai.\n"
     "{ask}"),
]
_STORY_EN = [
    ("A story about {topic}.\n"
     "Once there was a small village, and in it lived a person who "
     "thought about {topic} every single morning.\n"
     "One day they decided to make {topic} a part of their life — "
     "with hard work, honesty, and heart.\n"
     "Time passed, troubles came, but they never gave up.\n"
     "In the end, the hard work paid off, and the village still "
     "says: what the heart truly wants, it finds.\n"
     "{ask}"),
]
_STORY_UR = [
    ("{topic} کی کہانی سنو۔\n"
     "ایک دفعہ کا ذکر ہے، ایک چھوٹے سے گاؤں میں ایک آدمی رہتا تھا جو ہر روز صبح اٹھ کر {topic} کے بارے میں سوچتا تھا۔\n"
     "ایک دن اس نے فیصلہ کیا کہ وہ {topic} کو اپنی زندگی کا حصہ بنا لے گا — محنت سے، سچائی سے، اور دل سے۔\n"
     "وقت گزرا، مشکلیں آئیں، لیکن اس نے ہار نہیں مانی۔\n"
     "آخر میں اس کی محنت رنگ لائی، اور گاؤں کے لوگ کہتے ہیں: جو دل سے چاہے، وہ مل ہی جاتا ہے۔\n"
     "{ask}"),
]
_ASK = {
    # "topic" is an English word — it pushed a Roman Urdu lyrics
    # reply to english_strength 2 (GANA-14, 2026-12-14). "cheez"
    # is the Roman Urdu word for the same thing.
    "ur-Latn": "Kaisa laga? Koi aur cheez par sunao?",
    "en": "How did you like it? Shall I write one on another topic?",
    "ur": "کیسا لگا؟ کوئی اور موضوع بتائیں؟",
}
_DEFAULT_TOPIC = {"ur-Latn": "zindagi", "en": "life", "ur": "زندگی"}
_TEMPLATES = {
    "song": {"ur-Latn": _SONG_UR_LATN, "en": _SONG_EN, "ur": _SONG_UR},
    "poem": {"ur-Latn": _POEM_UR_LATN, "en": _POEM_EN, "ur": _POEM_UR},
    "shayari": {"ur-Latn": _SHAYARI_UR_LATN, "en": _SHAYARI_EN,
                "ur": _SHAYARI_UR},
    "story": {"ur-Latn": _STORY_UR_LATN, "en": _STORY_EN, "ur": _STORY_UR},
}


def detect_compose_request(message: str):
    """-> (form, topic) or None. A creative composition request is a
    form word (song/gaana/poem/nazm/shayari/story/joke) plus a
    request word (likh/sunao/batao/write). The topic is whatever
    content words remain; empty means the default topic."""
    low = (message or "").lower()
    form = None
    for name, words in _FORMS.items():
        for w in words:
            if re.search(r"\b" + re.escape(w) + r"\b", low):
                form = name
                break
        if form:
            break
    if form is None:
        return None
    # A definition question is NOT a request: "Kahani kya hoti hai?"
    # / "Sher kya hota hai?" / "Ghazal ka matlab kya hai?" ask what
    # the thing IS — they must reach the KB, never the composer.
    if re.search(r"\bkya (hoti|hota|hai)\b|kis ko kehte|ka matlab|"
                 r"matlab kya", low):
        return None
    # A form word alone is NOT a request: "Ghazal kya hoti hai?" is
    # a factual question about ghazal, not a request to write one.
    # A request word (likh / sunao / batao / write) must be present.
    if not any(re.search(r"\b" + re.escape(rw) + r"\b", low)
               for rw in _REQUEST_WORDS):
        return None
    words = re.findall(r"[a-z\u0600-\u06FF]+", low)
    topic_words = []
    for w in words:
        if w in _STRIP_WORDS:
            continue
        if any(w == f or w in f for f in _FORMS.get(form, [])):
            continue
        if w in _REQUEST_WORDS:
            continue
        topic_words.append(w)
    topic = " ".join(topic_words[:2])
    return form, topic


def ask_back(lang: str) -> str:
    """The question back, in the user's language (fallback ur-Latn
    for the Roman Pak codes — understood across Pakistan)."""
    return _ASK.get(lang, _ASK["ur-Latn"])


def compose(form: str, topic: str, lang: str, rng=None,
            history=None) -> str | None:
    """Compose the requested piece in the user's language. Never
    returns None for song/poem/shayari/story — the default topic
    fills in when the user gave none. Jokes come from the pool
    (phrases), so this returns None for 'joke' and the caller uses
    the pool.

    Repeat variety (discipline CD2-RV-03/06, 2026-12-15): when the
    user asks for another/doosri story or sher, the template used
    in the last assistant turn is excluded — a repeat request must
    get a DIFFERENT piece, not the same template with the word
    "doosri" substituted into it. If every template was used, the
    pool is exhausted and a repeat is allowed."""
    if form == "joke":
        return None
    lang = lang if lang in ("ur-Latn", "en", "ur") else "ur-Latn"
    templates = _TEMPLATES.get(form, {}).get(lang)
    if not templates:
        templates = _TEMPLATES.get(form, {}).get("ur-Latn")
    if not templates:
        return None
    topic = (topic or "").strip() or _DEFAULT_TOPIC[lang]
    candidates = list(templates)
    if history:
        _prior = [t.get("text", "") for t in (history or [])
                  if t.get("role") == "assistant"]
        if _prior:
            def _used(t):
                # A template is "used" if one of its long literal
                # segments (between the {topic}/{ask} slots) appears
                # in ANY earlier assistant reply — not just the last
                # one. (CD2-RV-03/06, 2026-12-15: last-turn-only
                # exclusion let the third request repeat the first
                # story/sher.) The {ask} slot must be stripped too:
                # a segment ending in the literal "{ask}" never
                # matches rendered text (regression found 2026-12-15
                # — the exclusion silently never fired). If every
                # template was used, the pool is exhausted and a
                # repeat is allowed.
                parts = [p.strip().replace("{ask}", "").strip()
                         for p in t.split("{topic}")
                         if len(p.strip().replace("{ask}", "")
                                .strip()) >= 12]
                return any(p in _text for _text in _prior
                           for p in parts)
            _fresh = [t for t in candidates if not _used(t)]
            if _fresh:
                candidates = _fresh
    template = (rng or random).choice(candidates)
    text = template.format(topic=topic, ask=_ASK[lang])
    # The topic may start lowercase ("zindagi ki kahani...") — the
    # composition itself starts with a capital.
    return text[0].upper() + text[1:] if text[:1].islower() else text
