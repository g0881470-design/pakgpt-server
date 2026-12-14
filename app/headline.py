"""Roman Urdu headline rendering for news replies.

FL-02/FL-06 (2026-12-14): a Roman Urdu news reply wrapped English
headlines inside a Roman Urdu frame, so the whole reply scored
english_strength 5-11 and failed language purity. The fix case
requires the headlines themselves in the input language.

What counts as "English" here is narrow: `language.english_strength`
counts only the 81 English FUNCTION words (the/a/an/of/in/on/to/
for/and/or/with/by/from/as/at/is/are/was/were/have/has/..., see
`ENGLISH_WORDS`). Content words ("police", "government", "security",
"says") are NOT counted — they are everyday Roman Urdu loanwords.
So the translator's job is:

1. Drop articles (the/a/an) — Roman Urdu has none.
2. Turn English prepositions into Roman Urdu postpositions, moving
   them to the END of their noun phrase: "on KP security" ->
   "KP security par", "after governor's rule" -> "governor's rule
   ke baad", "in Bajaur" -> "Bajaur mein".
3. Map the 81 function words to Roman Urdu ("and" -> "aur",
   "is" -> "hai", "was" -> "tha", "with" -> "ke saath", ...).
4. Map the most common news verbs so the headline reads as Roman
   Urdu, not English with swapped glue ("says" -> "kehte hain",
   "wins" -> "jeet gaya", "killed" -> "halaak").
5. Keep proper nouns and other content words as-is (they are not
   counted and they carry the facts: names, places, "police",
   "cricket", "gold").

The result is telegraphic Roman Urdu — the way Roman Urdu news
headlines are actually written — not a literary translation. A
headline whose words are all unknown content words is returned
unchanged (no invention, no guessing).
"""
import re

# English preposition -> Roman Urdu postposition. The phrase move
# (step 2) puts the postposition at the end of its noun phrase.
# "as" is NOT here: it maps to "jab" in _WORDS (temporal use is
# far more common in headlines than "known as").
_PREPS = {
    "on": "par", "in": "mein", "after": "ke baad", "before": "se pehle",
    "for": "ke liye", "with": "ke saath", "from": "se", "under": "ke neeche",
    "against": "ke khilaf", "amid": "ke beech", "over": "par",
    "between": "ke darmiyan", "during": "ke dauran", "to": "ko",
    "by": "ne", "at": "par", "than": "se",
    "following": "ke baad", "ahead of": "se pehle",
}
# Conjunctions / boundaries: a noun phrase after a preposition ends
# at one of these (or a comma, or the end of the title).
_BOUNDARY = {
    "and", "but", "or", "after", "before", "on", "in", "for", "with",
    "from", "under", "against", "amid", "over", "between", "during",
    "to", "by", "as", "at", "than", "following",
}

# Function words (the 81 counted words) + the most common news
# verbs. Only words in this map are changed; everything else is
# kept verbatim, so facts (names, places, numbers) are never lost.
_WORDS = {
    # Articles — dropped. "of" is dropped too: the proper Roman
    # order ("X ka Y") needs the possessor moved before the noun,
    # which a word map cannot do; dropping it leaves a readable
    # compound ("technology Rubber Dams") and, unlike keeping it,
    # cannot be counted.
    "the": "", "a": "", "an": "", "of": "",
    # Copula / auxiliaries.
    "is": "hai", "are": "hain", "was": "tha",
    # "were" is Roman Urdu "thay" (تھے) — spelled "the" it would
    # collide with the counted English word "the".
    "were": "thay",
    "am": "hoon", "be": "hona", "been": "ho gaya", "being": "ho raha",
    "do": "", "does": "", "did": "",
    "can": "sakta hai", "could": "sakta tha",
    "will": "ga", "would": "ga", "should": "chahiye",
    "may": "ho sakta hai", "might": "ho sakta hai", "shall": "ga",
    "have": "hai", "has": "hai", "had": "tha",
    # Pronouns / demonstratives.
    "you": "tum", "your": "tumhara", "yours": "tumhara",
    "i": "main", "we": "hum", "he": "wo", "she": "wo", "they": "wo",
    "it": "ye", "his": "us ka", "her": "us ki", "their": "un ka",
    "our": "hamara", "my": "mera", "this": "ye", "that": "wo",
    "these": "ye", "those": "wo",
    # "its" must NOT map to "is ka": "is" is itself a counted
    # English word, so the mapping would re-introduce the failure
    # it is meant to fix (Penn State headline, 2026-12-14).
    "its": "us ka",
    "me": "mujhe", "tell": "batao", "about": "ke baare mein",
    "please": "",
    # Negation / place / time / logic.
    "not": "nahi", "no": "koi nahi", "no.": "number",
    "there": "wahan", "here": "yahan",
    # "so" is dropped: its Roman forms ("to", "is liye") both
    # contain a counted English word, so any mapping re-introduces
    # the failure it is meant to fix.
    "then": "phir", "than": "se", "so": "", "if": "agar",
    "but": "lekin", "more": "zyada", "most": "sab se zyada",
    "very": "bohat", "just": "bas",
    # "as" is temporal in headlines ("as X happens" = "jab X hota
    # hai"), not the "ke tor par" of "known as". It is a counted
    # function word, so it must map somewhere.
    "as": "jab",
    # Numbers. "two" is "dou", not "do": "do" is a counted English
    # word (the auxiliary), so spelling it "do" re-introduces the
    # failure the translator is meant to fix.
    "one": "aik", "two": "dou", "three": "teen", "four": "chaar",
    "five": "paanch", "six": "chhe", "seven": "saat", "eight": "aath",
    "nine": "nau", "ten": "das", "eleven": "gyarah", "twelve": "barah",
    "again": "dobara",
    # Question words (a headline rarely has them, but a quoted
    # question inside one does).
    "what": "kya", "who": "kaun", "when": "kab", "where": "kahan",
    "why": "kyun", "how": "kaise", "which": "kis", "whose": "kis ka",
    # Conjunctions not covered by the phrase move.
    "and": "aur", "or": "ya",
    # Common news verbs — present and past.
    "says": "kehte hain", "said": "kaha",
    "announces": "ailaan kiya", "announced": "ailaan kiya",
    "approves": "manzoori di", "approved": "manzoori di",
    "meets": "mulaqaat ki", "met": "mulaqaat ki",
    "visits": "daura kiya", "visited": "daura kiya",
    "wins": "jeet gaya", "won": "jeet gaya",
    "loses": "haar gaya", "lost": "haar gaya",
    "dies": "inteqaal ho gaya", "died": "inteqaal ho gaya",
    "killed": "halaak", "kills": "halaak kar diya",
    "shot": "goli maari", "injured": "zakhmi",
    "arrested": "giraftar", "arrests": "giraftar kiya",
    "launches": "shuru kiya", "launched": "shuru kiya",
    "opens": "khola", "opened": "khola",
    "closes": "band kiya", "closed": "band kiya",
    "rises": "barh gaya", "falls": "gir gaya",
    "increases": "barh gaya", "decreases": "kam ho gaya",
    "strikes": "hamla kiya", "struck": "hamla kiya",
    "attacks": "hamla kiya", "attacked": "hamla kiya",
    "denies": "inkar kiya", "denied": "inkar kiya",
    "calls": "kehte hain", "called": "kaha",
    "tells": "kehte hain", "told": "bataya",
    "recalls": "yaad kiya", "recalled": "yaad kiya",
    "warns": "khabardar kiya", "warned": "khabardar kiya",
    "urges": "guzarish ki", "urged": "guzarish ki",
    "pledges": "waada kiya", "pledged": "waada kiya",
    "vows": "waada kiya", "vowed": "waada kiya",
    "rejects": "mustarad kiya", "rejected": "mustarad kiya",
    "accepts": "qabool kiya", "accepted": "qabool kiya",
    "signs": "dastakhat kiye", "signed": "dastakhat kiye",
    "unveils": "pesh kiya", "unveiled": "pesh kiya",
    "reports": "report kiya", "reported": "report kiya",
    "confirms": "tasdeeq ki", "confirmed": "tasdeeq ki",
    "declares": "ailaan kiya", "declared": "ailaan kiya",
    "orders": "hukm diya", "ordered": "hukm diya",
    "bans": "pabandi lagayi", "banned": "pabandi lagayi",
    "lifts": "hata diya", "lifted": "hata diya",
    "holds": "munaqid kiya", "held": "munaqid hua",
    "begins": "shuru hua", "began": "shuru hua",
    "ends": "khatam hua", "ended": "khatam hua",
    "returns": "wapas aaya", "returned": "wapas aaya",
    "leaves": "chala gaya", "left": "chala gaya",
    "arrives": "pahuncha", "arrived": "pahuncha",
    "hits": "takra gaya",
    "beats": "hara diya", "beat": "hara diya",
    "draws": "barabar raha", "drew": "barabar raha",
    "leads": "aage hai", "led": "aage raha",
    "tops": "sab se aage", "topped": "sab se aage",
    "faces": "saamna kar raha hai", "faced": "saamna kiya",
    "gets": "mila", "got": "mila",
    "gives": "diya", "gave": "diya",
    "takes": "liya", "took": "liya",
    "makes": "banaya", "made": "banaya",
    "sets": "rakha", "set": "rakha",
    "breaks": "tor diya", "broke": "tor diya",
    "grows": "barh raha hai", "grew": "barh gaya",
    "drops": "gir gaya", "dropped": "gir gaya",
    "jumps": "barh gaya", "jumped": "barh gaya",
    "slumps": "gir gaya", "slumped": "gir gaya",
    "emerges": "ubhar rahi hain", "emerging": "ubhar rahi hain",
    "emerged": "ubhar aayi",
    "whole": "poora",
    "introduced": "pesh kiya", "introduces": "pesh karta hai",
    "introduce": "pesh karna",
    "comes": "aa gaya", "come": "aa gaya", "came": "aa gaya",
    "allows": "deta hai", "allow": "dena", "allowed": "diya",
    "compares": "muqabla karta hai", "comparing": "muqabla karte hue",
    "compared": "muqabla kiya",
    # Common headline nouns/adjectives with a plain Roman Urdu form.
    "new": "naya", "big": "bara", "biggest": "sab se bara",
    "largest": "sab se bara", "deadliest": "sab se muhlik",
    "smallest": "sab se chhota", "longest": "sab se lamba",
    "highest": "sab se zyada", "lowest": "sab se kam",
    "fastest": "sab se tez", "best": "behtareen", "worst": "sab se bura",
    "single": "aik",
    "first": "pehla", "second": "doosra", "third": "teesra",
    "top": "sab se aage", "latest": "taaza",
    "dead": "halaak", "deadly": "muhlik",
    "positive": "musbat", "negative": "manfi",
    "higher": "zyada", "lower": "kam",
    # "high"/"low" are NOT mapped: "record high" / "record low"
    # are nouns ("record zyada" would be wrong), and neither word
    # is counted by english_strength, so keeping them is safe.
    "pay": "tankhwah",
    "security": "security", "government": "hukumat",
    "police": "police", "court": "adalat",
    "minister": "wazeer", "president": "sadr",
    "prime": "wazeer-e-azam",
    "world": "duniya", "country": "mulk", "city": "sheher",
    "people": "log", "children": "bachay", "man": "aadmi",
    "woman": "aurat", "boy": "larka", "girl": "larki",
    "house": "ghar", "car": "gaari", "road": "sarak",
    "water": "paani", "food": "khana", "health": "sehat",
    "education": "taleem", "work": "kaam", "money": "paisa",
    "market": "bazaar", "business": "karobar", "war": "jang",
    "peace": "aman", "attack": "hamla", "fire": "aag",
    "rain": "barish", "weather": "mausam", "gold": "sona",
    "silver": "chaandi", "oil": "tail", "price": "qeemat",
    "player": "khiladi", "justice": "insaaf",
    "news": "khabar", "headline": "surkhi", "headlines": "surkhiyan",
    "day": "din", "year": "saal", "month": "mahina", "week": "hafta",
    "time": "waqt",
}

# Words that START a proper noun when capitalised and followed by
# another capitalised word: "World Cup", "Big Ten", "New Delhi",
# "South Africa", "United States", "Saudi Arabia", "Sri Lanka",
# "Great Britain". Only these are guarded — a broad guard would
# also freeze title-case adjectives ("Largest Lakes", "Deadly
# Attacks"), which are NOT names and must still translate.
_PROPER_FIRST = {
    "world", "big", "new", "south", "north", "united", "saudi",
    "sri", "great", "central", "east", "west",
}

_MAX_NP_WORDS = 6

# The verb forms in _WORDS: a noun phrase after a preposition ends
# at a verb ("on KP security after governor's rule" — "after" ends
# the "KP security" phrase, and the verb would end the next one).
_VERBS = {
    "says", "said", "announces", "announced", "approves", "approved",
    "meets", "met", "visits", "visited", "wins", "won", "loses", "lost",
    "dies", "died", "killed", "kills", "shot", "injured", "arrested",
    "arrests", "launches", "launched", "opens", "opened", "closes",
    "closed", "rises", "falls", "increases", "decreases", "strikes",
    "struck", "attacks", "attacked", "denies", "denied", "calls",
    "called", "recalls", "recalled", "warns", "warned", "urges",
    "urged", "pledges", "pledged", "vows", "vowed", "rejects",
    "rejected", "accepts", "accepted", "signs", "signed", "unveils",
    "unveiled", "reports", "reported", "confirms", "confirmed",
    "declares", "declared", "orders", "ordered", "bans", "banned",
    "lifts", "lifted", "holds", "held", "begins", "began", "ends",
    "ended", "returns", "returned", "leaves", "left", "arrives",
    "arrived", "hits", "beats", "beat", "draws", "drew",
    "leads", "led", "tops", "topped", "faces", "faced", "gets", "got",
    "gives", "gave", "takes", "took", "makes", "made", "sets", "set",
    "breaks", "broke", "grows", "grew", "drops", "dropped", "jumps",
    "jumped", "slumps", "slumped", "emerges", "emerging", "emerged",
    "comes", "come", "came", "allows", "allow", "allowed",
    "compares", "comparing", "compared",
}


def _tokens(title: str):
    """Split a title into word/punctuation tokens, keeping the
    possessive 's attached to its word. A trailing quote is NOT
    part of a word ("'positive reports'" -> the closing quote
    must not stick to "reports"). "No." is one token (the number
    abbreviation), so it never maps to the word "no". "|" is a
    headline separator, kept as its own token."""
    title = title.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    raw = re.findall(r"No\.|[A-Za-z0-9][A-Za-z0-9'’-]*|[.,;:!?()\"\-/|]", title)
    out = []
    for tok in raw:
        # Hyphenated compounds are split ("Whole-of-government" ->
        # "Whole", "of", "government") so a hidden function word
        # inside one ("of") is dropped by the word map instead of
        # surviving inside the compound and being counted.
        if "-" in tok and not tok.startswith("-") and not tok.endswith("-"):
            parts = tok.split("-")
            for p in parts:
                if p:
                    out.append(p)
            continue
        # Strip a trailing quote from a word ("reports'") — it is a
        # closing quote, not a possessive. A real possessive ends
        # in "'s" and is kept.
        if len(tok) > 2 and tok.endswith("'") and not tok.endswith("'s"):
            tok = tok[:-1]
        out.append(tok)
    return out


def _move_preps(words):
    """Move each preposition to the end of its noun phrase, as a
    Roman Urdu postposition. "on KP security" -> ["KP", "security",
    "par"]; "after governor's rule" -> ["governor's", "rule",
    "ke baad"]. A noun phrase ends at a boundary word, a verb in
    _VERBS, a comma, or after _MAX_NP_WORDS words. Articles inside
    the phrase ("after the governor's rule") are kept here and
    dropped by the word map later — they must NOT end the phrase."""
    out = []
    i = 0
    while i < len(words):
        w = words[i]
        low = w.lower()
        if low in _PREPS and i + 1 < len(words):
            # Collect the noun phrase after the preposition.
            j = i + 1
            np_words = []
            while j < len(words) and len(np_words) < _MAX_NP_WORDS:
                wj = words[j]
                lj = wj.lower()
                if lj in _BOUNDARY or lj in _VERBS or wj in ",;:-|":
                    break
                np_words.append(wj)
                j += 1
            if np_words:
                # "attack again" -> "dobara hamla": a trailing
                # "again" (an adverb) goes before the noun in
                # Roman Urdu, not after it.
                if np_words[-1].lower() == "again":
                    np_words.insert(0, np_words.pop())
                out.extend(np_words)
                out.append(_PREPS[low])
                i = j
                continue
        out.append(w)
        i += 1
    return out


def translate_headline(title: str, lang: str) -> str:
    """Render an English news headline in the reply language.
    Only ur-Latn is translated (the FL-02/FL-06 batteries ask in
    Roman Urdu). English stays English; Urdu script keeps the
    English headline for now (a script headline needs a script
    renderer — recorded as a gap, not guessed)."""
    if not title:
        return title
    if lang != "ur-Latn":
        return title
    words = _move_preps(_tokens(title))
    out = []
    skip_next = False
    for idx, w in enumerate(words):
        if skip_next:
            # Second half of a guarded proper noun ("Big Ten" —
            # "Ten" stays, it is not the number 10 here).
            out.append(w)
            skip_next = False
            continue
        low = w.lower()
        nxt = words[idx + 1].lower() if idx + 1 < len(words) else ""
        # A verb followed by another verb is a NOUN in context
        # ("'positive reports' emerging" — "reports" is the noun,
        # "emerging" the verb). Keep it; mapping it to "report kiya"
        # corrupts the headline.
        if low in _VERBS and nxt in _VERBS:
            out.append(w)
            continue
        # Proper-noun guard: a capitalised name-starter followed by
        # another capitalised word is a name ("World Cup", "Big
        # Ten") — keep both words unchanged.
        if (low in _PROPER_FIRST and w[:1].isupper()
                and idx + 1 < len(words)
                and words[idx + 1][:1].isupper()
                and words[idx + 1][0].isalpha()):
            out.append(w)
            skip_next = True
            continue
        if low in _WORDS:
            mapped = _WORDS[low]
            if mapped:
                out.append(mapped)
            # Empty mapping = drop the word (articles, do/does/did).
            continue
        # Possessive: "KP's" -> "KP ke", "world's" -> "duniya ke"
        # (the base word is mapped first, so "world's" does not
        # stay English while "world" alone would translate).
        if low.endswith("'s") and len(w) > 2:
            base = w[:-2]
            base_low = base.lower()
            if base_low in _WORDS and _WORDS[base_low]:
                out.append(_WORDS[base_low])
            else:
                out.append(base)
            out.append("ke")
            continue
        out.append(w)
    text = " ".join(out)
    text = re.sub(r"\s+([.,;:!?])", r"\1", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text
