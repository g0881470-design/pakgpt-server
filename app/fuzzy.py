"""Spelling tolerance — understand misspelled inputs.

Owner's order (voice 2026-12-13 ~20:58 PKT): "Spelling mistake bhi
ho raha hai — chahe hum GHALAT spelling batayein, but ye SAMAJH
jaye, matlab samajh jaye." The server must understand typos, Roman
Urdu spelling variants, slang abbreviations ("q" = "kya", "kro" =
"karo") and mixed spellings — the MEANING, not the exact letters.

Two layers:
1. CANONICAL — a word-level map of the misspellings and slang the
   owner and his users actually type (greetings, Alhamdulillah
   variants, one-letter abbreviations, common English typos).
   Applied to the router's normalized text, the identity check and
   the KB topic translation. Word-boundary only, so "ap" never
   rewrites "apple" and "q" never rewrites a word containing q.
2. Levenshtein fuzzy matching — the KB lookup (app/kb.py) matches a
   query token to a trigger token within edit distance 1 (4+ letter
   words) or 2 (8+ letter words), so unknown typos ("captal",
   "populaton") still land. A fuzzy-only match is capped at score
   0.85, so it can never claim "verified" — the answer is honest
   about how sure it is.

Deliberately NOT mapped: words whose misspelling is also a real
word in another language ("kha" = eat / where, "wo" = woh / who,
"ni" in Punjabi = no) — the fuzzy layer handles those instead.
"""
import re

CANONICAL = {
    # --- Roman Urdu slang / abbreviations (whole word only). ---
    "q": "kya", "kro": "karo", "btao": "batao", "btaen": "batayen",
    "tm": "tum", "ap": "aap", "mjhe": "mujhe", "mujhy": "mujhe",
    "ni": "nahi", "nh": "nahi", "nhi": "nahi", "nahii": "nahi",
    "nahin": "nahi", "hy": "hai", "bhii": "bhi", "kuchh": "kuch",
    "thk": "theek", "thek": "theek",
    "achha": "acha", "acha": "acha",
    "bht": "bohat", "boht": "bohat", "bahut": "bohat", "bhot": "bohat",
    "kia": "kya", "kesa": "kaisa",
    "kbi": "kabhi", "abi": "abhi", "aj": "aaj",
    "shukria": "shukriya", "thnx": "thanks", "thanku": "thanks",
    "slm": "salam", "salm": "salam",
    "snao": "sunao", "smajh": "samajh", "jwab": "jawab",
    "swal": "sawal", "krna": "karna", "sekhna": "seekhna",
    "sikhna": "seekhna", "chahye": "chahiye",
    "tumhra": "tumhara", "tumra": "tumhara", "tmhra": "tumhara",
    "tuhda": "tuhada", "nam": "naam",
    # Deploy E follow-up (Sindhi identity): the natural Roman
    # Sindhi double-a spellings — "naalo" (name) and "aahe" (is) —
    # must canonicalize to the single-a forms the identity rules
    # match ("Tuhinjo naalo chha aahe?" -> "tuhinjo nalo chha ahe?").
    "naalo": "nalo", "aahe": "ahe",
    "mosam": "mausam", "mousam": "mausam",
    "zabardst": "zabardast", "khusi": "khushi",
    "psand": "pasand", "gusa": "gussa", "nraz": "naraz", "maf": "maaf",
    "dubara": "dobara", "fir": "phir", "blkull": "bilkul",
    "lateefa": "latifa", "sory": "sorry",
    # --- Greetings / Islamic phrases, every spelling users type. ---
    "assalamualikum": "assalamualaikum",
    "salamualikum": "assalamualaikum",
    # FC-070 (2026-12-14): "asslam" is the everyday Roman Urdu spelling
    # of the greeting reply — it matched nothing, so "Walaikum asslam
    # brother" fell to a web-research dump about the greeting itself.
    # "wsalam" is the common contraction of "walaikum assalam".
    "asslam": "assalam", "aslam": "assalam", "assalaam": "assalam",
    # FC-101 (2026-12-14): "slam" is the commonest Pakistani greeting
    # abbreviation — it matched nothing, so the lone word dead-ended.
    "slam": "salam",
    "wsalam": "walaikum assalam", "wslam": "walaikum assalam",
    "waalaikum": "walaikum", "wlaikum": "walaikum",
    "walikum": "walaikum", "waleikum": "walaikum",
    "alhamdulliah": "alhamdulillah",
    "allhamdulliah": "alhamdulillah",
    "alhamdullilah": "alhamdulillah",
    "alhumdulillah": "alhamdulillah",
    "alhamdulila": "alhamdulillah",
    "alhamdolillah": "alhamdulillah",
    "mashaallah": "mashallah",
    "inshaallah": "inshallah",
    # --- Common English typos. ---
    "hlelo": "hello", "helo": "hello", "hallo": "hello",
    "thnaks": "thanks",
    "wat": "what", "wer": "where", "wen": "when", "hw": "how",
    "yor": "your", "yur": "your",
    "wich": "which", "hu": "who", "u": "you", "yu": "you",
    "yuo": "you", "nad": "and", "hte": "the", "teh": "the",
    "tihs": "this", "abuot": "about", "becuase": "because",
    "freind": "friend", "languag": "language",
    "knowlege": "knowledge", "libary": "library",
    "pls": "please", "plz": "please", "gud": "good", "tym": "time",
    "oky": "ok", "okk": "ok", "dat": "date",
    "tommorow": "tomorrow", "wrld": "world", "schol": "school",
    "stdy": "study", "leran": "learn",
    "taht": "that", "thier": "their",
    "adress": "address", "recieve": "receive",
    "seperate": "separate", "occured": "occurred",
    "untill": "until", "withing": "within",
    # --- KB / maths / medicine words users mistype. ---
    "crickt": "cricket", "criket": "cricket",
    "captal": "capital", "captial": "capital",
    "populaton": "population", "popultion": "population",
    "wether": "weather", "weathr": "weather",
    "multply": "multiply", "multiplie": "multiply",
    "pluss": "plus", "minas": "minus", "divde": "divide",
    "squard": "squared", "sqared": "squared", "haf": "half",
    "pakistn": "pakistan", "pakstn": "pakistan",
    "paracetmol": "paracetamol",
    "persent": "percent", "parcent": "percent",
    "traf": "taraf", "janwr": "janwar", "barsh": "barish",
    "gya": "gaya", "gai": "gayi", "hal": "haal",
    "kaisay": "kaise", "kaisy": "kaise",
    # "pta" is the everyday Roman Urdu spelling of "pata" (know):
    # "mujhy tu pta nahii" (owner phone test 2026-12-14 ~07:48 PKT)
    # must canonicalize to "pata" so the "I don't know" rule sees it.
    "pta": "pata",
}

_WORD_RE = re.compile(r"[a-z]+")


def canonicalize(text: str) -> str:
    """Replace whole Latin words by their canonical spelling.

    Non-Latin words pass through untouched (script text is never
    rewritten). Only words in CANONICAL change.
    """
    # FC-101 (2026-12-14): phrase-level first — the spaced/hyphenated
    # greeting "assalam o alaikum" / "salam-o-alaikum" / "salaam o
    # alaikum" is ONE greeting, but word-by-word canonicalization
    # leaves "assalam" as a topic noun and "alaikum" as a salient word
    # ("assalam ki baat ... alaikum ki baat yaad rahegi"). Normalise
    # the whole phrase to "assalamualaikum" before word substitution.
    # The pattern needs the full greeting frame, so a bare "o" in any
    # other sentence is untouched.
    text = re.sub(
        r"\b(?:assalam|salam|salaam)\s*[- ]\s*o\s*[- ]\s*alaikum\b",
        "assalamualaikum", text.lower())
    text = text.lower()

    def _sub(m):
        return CANONICAL.get(m.group(0), m.group(0))
    return _WORD_RE.sub(_sub, text)


def levenshtein(a: str, b: str) -> int:
    """Edit distance between two short words (DP, O(len(a)*len(b)))."""
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1,
                           prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def max_fuzzy_dist(word: str) -> int:
    """Allowed edit distance for a word: 0 for short words (a 1-letter
    typo in a 3-letter word is a different word), 1 for 4-7 letters,
    2 for 8+ letters."""
    if len(word) < 4:
        return 0
    if len(word) < 8:
        return 1
    return 2


def close_enough(query_word: str, vocab_word: str) -> bool:
    """True when the two words are the same up to a typo."""
    if query_word == vocab_word:
        return True
    d = max_fuzzy_dist(query_word)
    if d == 0 or abs(len(query_word) - len(vocab_word)) > d:
        return False
    # Same first letter: a typo rarely changes the first letter, and
    # it stops "captal" matching "capital" AND "hospital" at once.
    if query_word[0] != vocab_word[0]:
        return False
    return levenshtein(query_word, vocab_word) <= d
