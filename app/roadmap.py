"""Learning roadmaps — a study plan for "X seekhna hai".

A roadmap is ADVICE, not a factual claim: a short staged plan the
user can follow. It is hand-written (curated), never researched and
never invented on the fly — the topics below are the standard,
well-known first steps for each subject. Anything else gets the
generic 4-step plan with the user's own topic named.

100-question battery #73-74 (2026-12-13): "Python seekhna hai" /
"Mujhe English seekhni hai" got the honest limitation — the router
already yielded intent=learn_request, but the pipeline had no
handler for it. Negated requests ("Roadmap matt do") are NOT
roadmaps: they are handled earlier, in the pipeline's negated-learn
branch, and must never reach here.
"""

import re

# Words stripped when extracting the topic from the request.
_LEARN_STRIP = re.compile(
    r"\b(mujhe|mujhko|main|mein|seekhna|seekhni|sekhna|seekhni hai|"
    r"seekhna hai|learn|learning|sikhna|sikhao|parhna|hai|hain|ho|"
    r"chahiye|kya|kaise|ka|ki|ko|to|bhi|aik|ek)\b", re.IGNORECASE)

# topic key -> display name (Roman Urdu / English / Urdu script).
_TOPICS = {
    "python": ("Python", "Python", "پائتھن"),
    "english": ("English", "English", "انگریزی"),
    "urdu": ("Urdu", "Urdu", "اردو"),
    "math": ("Maths", "Maths", "ریاضی"),
    "maths": ("Maths", "Maths", "ریاضی"),
    "freelancing": ("Freelancing", "Freelancing", "فری لانسنگ"),
    "trading": ("Trading", "Trading", "ٹریڈنگ"),
    "driving": ("Driving", "Driving", "ڈرائیونگ"),
    "cooking": ("Cooking", "Cooking", "کھانا پکانا"),
}

# topic key -> 4 weekly steps (Roman Urdu / English / Urdu script).
# Each step is one concrete, standard first action.
_STEPS = {
    "python": {
        "ur-Latn": [
            "Hafta 1: Python ki buniyad — variables, loops aur if/else. Roz 1 ghanta practice karo.",
            "Hafta 2: Functions, lists aur dictionaries seekho — chhote chhote programs likho.",
            "Hafta 3: Files aur OOP (classes) — apna pehla bara program banao.",
            "Hafta 4: Aik chhota project banao — jaise calculator ya to-do list app. Roz practice jari rakho.",
        ],
        "en": [
            "Week 1: Python basics — variables, loops and if/else. Practise 1 hour a day.",
            "Week 2: Functions, lists and dictionaries — write small programs every day.",
            "Week 3: Files and OOP (classes) — build your first bigger program.",
            "Week 4: Build a small project — like a calculator or a to-do list app. Keep practising daily.",
        ],
        "ur": [
            "ہفتہ 1: پائتھن کی بنیاد — variables، loops اور if/else۔ روز 1 گھنٹہ practice کریں۔",
            "ہفتہ 2: Functions، lists اور dictionaries سیکھیں — چھوٹے چھوٹے programs لکھیں۔",
            "ہفتہ 3: Files اور OOP (classes) — اپنا پہلا بڑا program بنائیں۔",
            "ہفتہ 4: ایک چھوٹا project بنائیں — جیسے calculator یا to-do list app۔ روز practice جاری رکھیں۔",
        ],
    },
    "english": {
        "ur-Latn": [
            "Hafta 1: Roz 10 naye English alfaz seekho aur basic grammar (tenses) parho.",
            "Hafta 2: Roz 15 minute English bolo — aaine ke samne ya kisi dost se.",
            "Hafta 3: English videos dekho — pehle subtitles ke saath, phir bina subtitles ke.",
            "Hafta 4: Roz aik paragraph English mein likho aur kisi se English mein baat karo.",
        ],
        "en": [
            "Week 1: Learn 10 new English words a day and study basic grammar (tenses).",
            "Week 2: Speak English 15 minutes a day — in front of a mirror or with a friend.",
            "Week 3: Watch English videos — first with subtitles, then without.",
            "Week 4: Write one paragraph in English every day and talk to someone in English.",
        ],
        "ur": [
            "ہفتہ 1: روز 10 نئے English الفاظ سیکھیں اور basic grammar (tenses) پڑھیں۔",
            "ہفتہ 2: روز 15 منٹ English بولیں — آئینے کے سامنے یا کسی دوست سے۔",
            "ہفتہ 3: English videos دیکھیں — پہلے subtitles کے ساتھ، پھر بغیر subtitles کے۔",
            "ہفتہ 4: روز ایک paragraph English میں لکھیں اور کسی سے English میں بات کریں۔",
        ],
    },
}

_GENERIC_STEPS = {
    "ur-Latn": [
        "Hafta 1: {topic} ki buniyad samjho — basic kitabein ya videos se shuru karo, roz 30 minute.",
        "Hafta 2: Roz practice karo — chhote chhote exercises ya sawal hal karo.",
        "Hafta 3: Aik dost ya teacher se apni ghaltiyan check karwao aur un ko theek karo.",
        "Hafta 4: Aik chhota project ya test khud karo — jo seekha hai us ko istemal karo.",
    ],
    "en": [
        "Week 1: Understand the basics of {topic} — start with a basic book or videos, 30 minutes a day.",
        "Week 2: Practise daily — small exercises or questions.",
        "Week 3: Have a friend or teacher check your mistakes and fix them.",
        "Week 4: Do a small project or test yourself — use what you learned.",
    ],
    "ur": [
        "ہفتہ 1: {topic} کی بنیاد سمجھیں — basic کتابیں یا videos سے شروع کریں، روز 30 منٹ۔",
        "ہفتہ 2: روز practice کریں — چھوٹے چھوٹے exercises یا سوالات حل کریں۔",
        "ہفتہ 3: ایک دوست یا teacher سے اپنی غلطیاں check کروائیں اور ان کو ٹھیک کریں۔",
        "ہفتہ 4: ایک چھوٹا project یا test خود کریں — جو سیکھا ہے اس کو استعمال کریں۔",
    ],
}

_INTRO = {
    "ur-Latn": "{topic} seekhne ka roadmap — 4 hafton ka plan:",
    "en": "Your roadmap to learn {topic} — a 4-week plan:",
    "ur": "{topic} سیکھنے کا roadmap — 4 ہفتوں کا plan:",
}

_OUTRO = {
    "ur-Latn": "Roz thoda thoda karo — roz practice hi asli seekh hai. Kisi hafta ke baare mein tafseel chahiye to pooch lo!",
    "en": "Do a little every day — daily practice is the real learning. Ask me if you want detail on any week!",
    "ur": "روز تھوڑا تھوڑا کریں — روز practice ہی اصلی سیکھ ہے۔ کسی ہفتہ کے بارے میں تفصیل چاہیے تو پوچھ لیں!",
}


def detect_learn_topic(message: str) -> str | None:
    """The subject of a learn request, or None.

    "Python seekhna hai" -> "python". "Mujhe English seekhni hai"
    -> "english". Returns the topic KEY when known, else the raw
    cleaned subject (for the generic plan), else None.
    """
    cleaned = _LEARN_STRIP.sub(" ", message.lower())
    cleaned = re.sub(r"[^a-z ]", " ", cleaned)
    words = [w for w in cleaned.split() if len(w) >= 2]
    if not words:
        return None
    for w in words:
        if w in _TOPICS:
            return w
    return " ".join(words[:2])


def roadmap(message: str, lang: str) -> str | None:
    """The roadmap text for a learn request, in the reply language."""
    topic_key = detect_learn_topic(message)
    if topic_key is None:
        return None
    lang = lang if lang in ("ur-Latn", "en", "ur") else "ur-Latn"
    if topic_key in _TOPICS:
        display = _TOPICS[topic_key][
            {"ur-Latn": 0, "en": 1, "ur": 2}[lang]]
    else:
        display = topic_key.title()
    steps = _STEPS.get(topic_key, {}).get(lang)
    if steps is None:
        steps = [s.format(topic=display) for s in _GENERIC_STEPS[lang]]
    lines = [_INTRO[lang].format(topic=display)]
    lines.extend(f"• {s}" for s in steps)
    lines.append(_OUTRO[lang])
    return "\n".join(lines)
