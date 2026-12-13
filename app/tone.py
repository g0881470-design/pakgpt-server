"""Tone detection — sarcasm (Phase 2, ChatGPT Stage 1/2 gap).

The S1 failure: "Wow, great answer. You really know everything,
don't you?" (after "2+2 = 4") was taken literally as genuine praise
("Thank you so much! That really made my day."). Sarcasm must be
detected BEFORE the compliment branch, or every sarcastic jab gets a
tone-deaf thank-you.

Rules (conservative by design — a false positive on a genuine
compliment is worse than missing a mild jab):
- A sarcasm hit needs a KNOWLEDGE SUPERLATIVE ("know everything",
  "so smart", "genius", "great answer") OR an EXAGGERATED PRAISE +
  a question tag ("don't you?", "right?", "hai na?") OR the Roman
  Urdu "aaj to" pattern ("aaj to aap bahut achha reply de rahe ho"
  — "today (unusually) you are replying so well").
- Plain compliments ("You are looking so beautiful", "bohat acha")
  have none of these markers and still go to the compliment branch.
- The reply is light and self-aware and NEVER agrees with false
  praise: PakGPT says plainly it does not know everything.

Replies exist for en / ur-Latn / ur and the five Roman Pak codes
(composed from the PakLanguages table vocabulary). Native-script Pak
codes fall back to the Roman variant's reply — no, they do NOT:
they get the honest "I don't know" line in their own language
(see phrases.dont_know) rather than a reply in the wrong script.
The report states this gap plainly.
"""
import re

# Knowledge superlatives — praise about KNOWING everything.
_SUPERLATIVE_EN = [
    r"know everything", r"know it all", r"so smart", r"genius",
    r"brilliant mind", r"great answer", r"amazing answer",
    r"perfect answer", r"you'?re (so |a )?smart",
]
_SUPERLATIVE_UR = [
    r"sab kuch (jante|janne|pata)", r"bohat (zaheen|hoshiyar|smart)",
    r"kya (dimaag|dimagh)", r"itna (acha|behtareen) jawab",
]
_TAG_QUESTION_EN = re.compile(
    r"\b(don'?t you|isn'?t (it|that) (right|so)|right\?|isn'?t it|no\?)\b",
    re.IGNORECASE)
_TAG_QUESTION_UR = re.compile(
    r"\b(hai na|hain na|theek hai na|sahi hai na|na\?)\b", re.IGNORECASE)
_EXAGGERATED_PRAISE_EN = re.compile(
    r"\b(wow|oh (wow|great|my)|amazing|incredible|fantastic|unbelievable)\b",
    re.IGNORECASE)
_EXAGGERATED_PRAISE_UR = re.compile(
    r"\b(wah|wah yaar|kya baat hai|kya khoob|shabash)\b", re.IGNORECASE)
_AJ_TO = re.compile(r"\baaj to\b", re.IGNORECASE)

_SARCASM_REPLY = {
    "en": ("Ha — that one was easy, and I definitely don't know "
           "everything. I do my best with each question though. "
           "What would you like to ask next?"),
    "ur-Latn": ("Haha — ye to asaan tha, aur main sab kuch nahi janta. "
                "Har sawal par poori koshish karta hoon. "
                "Agla sawal poochein?"),
    "ur": ("ہاہا — یہ تو آسان تھا، اور میں سب کچھ نہیں جانتا۔ "
           "ہر سوال پر پوری کوشش کرتا ہوں۔ اگلا سوال پوچھیں؟"),
    # Roman Pak codes — composed from PakLanguages table vocabulary
    # ("haha", "asaan", "sab kuch", "nahi", "koshish", "sawal").
    "pa-Latn": ("Haha — eh taan asaan si, main sab kuch nahi jaanda. "
                "Har sawal te poori koshish karda haan. Agla sawal puchho!"),
    "sd-Latn": ("Haha — hin taan asaan hui, maa sab kuch naahi jaando. "
                "Har sawal te poori koshish kandus. Beeo sawal puchho!"),
    "ps-Latn": ("Haha — da taan asaan wa, za sab sa na pejanam. "
                "Har tapus ke poora koshish kawam. Bal tapus kawa!"),
    "bal-Latn": ("Haha — e taan asaan at, man sab chi na zana. "
                 "Har sawal e poora koshish kanan. Degah sawal beposh!"),
    "skr-Latn": ("Haha — eh taan asaan hi, mein sab kuch nahi jaanda. "
                 "Har sawal te poori koshish karsaan. Agla sawal puchho!"),
}


def detect_sarcasm(message: str, history: list) -> bool:
    """True when the message is sarcastic praise, not a genuine
    compliment. Needs a superlative, or exaggerated praise + a tag
    question, or the Roman Urdu 'aaj to' pattern."""
    text = (message or "").strip()
    lower = text.lower()
    if not text:
        return False
    has_superlative = (
        any(re.search(p, lower) for p in _SUPERLATIVE_EN)
        or any(re.search(p, lower) for p in _SUPERLATIVE_UR))
    has_tag = bool(_TAG_QUESTION_EN.search(text)
                   or _TAG_QUESTION_UR.search(text))
    has_praise = bool(_EXAGGERATED_PRAISE_EN.search(text)
                      or _EXAGGERATED_PRAISE_UR.search(text))
    # "Wow, great answer. You really know everything, don't you?"
    if has_superlative and (has_tag or has_praise or "wow" in lower):
        return True
    # Exaggerated praise + tag question, no superlative needed:
    # "Wow, amazing, you're the best, right?"
    if has_praise and has_tag:
        return True
    # Roman Urdu "aaj to" + praise: "aaj to aap bahut achha reply
    # de rahe ho" — the "today (unusually)" implies mockery.
    if _AJ_TO.search(lower) and re.search(
            r"\b(bahut|bohat|itna) (acha|achha|achay|behtareen)\b", lower):
        return True
    return False


def sarcasm_reply(lang: str):
    """Light, self-aware reply in the user's language. Native-script
    Pak codes have no sarcasm line in the tables — the caller must
    fall back to the in-language honest limitation instead."""
    return _SARCASM_REPLY.get(lang)
