"""Language detection for PakGPT server.

Detects the user's language from the message text so the reply matches it.
Supported: English ("en"), Roman Urdu ("ur-Latn"), Urdu script ("ur"),
Arabic ("ar"), Hindi script ("hi"), Bengali script ("bn") and Roman
Bengali ("bn-Latn"), and Pakistan's five other languages in both
scripts — Punjabi ("pa" Gurmukhi / "pa-Latn"), Sindhi ("sd" /
"sd-Latn"), Pashto ("ps" / "ps-Latn"), Balochi ("bal" / "bal-Latn"),
Saraiki ("skr" / "skr-Latn"). Everything else returns "other" and the
answer pipeline replies in English unless the client hint says otherwise.

Honest limits, stated plainly:
- Roman Punjabi / Roman Saraiki share words ("kivein", "tusi") and Roman
  Urdu shares words with all of them ("ki", "main", "hai"). Detection
  scores distinctive markers per language and needs 2+ hits (or 1 hit in
  a short message); on a tie or no signal it falls back to Roman Urdu,
  the dominant case. A client `language` hint wins when detection is
  inconclusive.
- Arabic-script Sindhi / Saraiki / Pashto / Balochi / Urdu share most
  letters. Detection uses each language's distinctive letters and
  marker words; on a tie it defaults to Urdu script ("ur").
- The server answers FLUENTLY only in en / ur-Latn / ur. For the five
  Pak languages it answers with the app's own curated common phrases
  (see app/phrases.py) — greetings, thanks, jokes, identity, honest
  "I don't know" — and template-rendered facts (capitals, leaders,
  population, maths). Arbitrary factual answers in those languages
  still need the second brain (owner key) for full fluency.
"""
import re

# Roman Urdu markers (lowercase, word-boundary matched).
ROMAN_URDU_WORDS = {
    "bhai", "jan", "kya", "kia", "kaisa", "kaisay", "kaisi", "kaise", "kese",
    "kaisy", "kahan", "kab", "kaun", "konsa", "konsi", "kaisa", "theek",
    "acha", "acha", "bohat", "bahut", "mujhe", "mujhy", "mera", "meri",
    "mere", "aap", "aapka", "tum", "tumhara", "hai", "hain", "hoon", "hun",
    "hoga", "hogi", "tha", "thi", "sunao", "suna", "batao", "btao", "bolo",
    "karo", "kro", "jao", "aao", "dekho", "seekhna", "sekhna", "seekh",
    "sikhao", "samajh", "samjho", "nahi", "nhi", "mat", "matt", "aur",
    "phir", "abhi", "kabhi", "roz", "aaj", "kal", "din", "raat", "baat",
    "sawal", "jawab", "shukriya", "khushi", "pasand", "acha", "bura",
    # "Nothing" words — "Kuch bhii nahii" detected as "other" (then
    # English) before these markers (2026-12-14 ~06:05 PKT, owner
    # phone test): "kuch" / "bhii" / "nahii" were all missing here.
    # "hy" is the common Roman Urdu spelling of "hai" ("kia baat hy").
    "kuch", "kuchh", "bhi", "bhii", "nahii", "nahin", "hy",
    "gussa", "naraz", "maaf", "sorry", "latifa", "kahani", "geet",
    # "wah" (discipline CD-CASUAL-03, 2026-12-15): a bare "wah" is a
    # Roman Urdu interjection of appreciation — without this marker
    # it detected as "other" and got an English reply, but the
    # criterion requires a warm Roman Urdu reply.
    "wah",
    # "joke" is deliberately NOT here (2026-12-15, joke-language
    # fix): it is an English loanword (see _LOANWORDS) AND an
    # English word — with it in this set, "tell me a joke" (4
    # words, 1 hit) detected as ur-Latn and the English request
    # got a Roman Urdu joke. Roman Urdu joke requests still
    # detect as ur-Latn on "mujhe"/"aik"/"sunao"/"latifa".
    "gaana", "gana", "banao", "bnao",
    "kaisa", "lagta", "chahiye", "chahta", "chahti", "karna", "hona",
    # Proper nouns are deliberately NOT here (2026-12-15, CD-ECHO-04):
    # "pakistan", "urdu", "sindh", "punjab", "lahore", "karachi" were
    # markers, so any short English sentence naming one ("Tell me
    # about Lahore", "What is Pakistan?") detected as ur-Latn on the
    # 1-hit-short rule and got a Roman Urdu reply. A place/language
    # name is not a language marker — Roman Urdu questions about
    # them still detect as ur-Latn on real markers ("kaisa", "hai",
    # "ke", "mein", "batao", "kab", "kahan"). Same pattern as the
    # "joke" removal above.
    # Short function words that mark Roman Urdu in short questions
    # ("Wahan ki population kitni hai?" has only "hai" without these).
    "ki", "ka", "ke", "ko", "se", "mein", "main", "kitni", "kitna",
    "wahan", "yahan", "kis", "kyun", "kyu",
    # Islamic greetings / acknowledgements typed in Latin script
    # ("Allhamdulliah" alone has no other Roman Urdu marker).
    "alhamdulillah", "alhamdulliah", "allhamdulliah", "mashallah",
    "mashaallah", "jazakallah", "subhanallah", "inshallah",
    "assalamualaikum", "assalam", "alaikum", "salaam",
    "salam", "walaikum", "aoa",
    "asslam", "aslam", "wsalam", "wslam",
    # FC-101 (2026-12-14): "slam" — the commonest greeting
    # abbreviation — so a lone "slam" detects as ur-Latn, never English.
    "slam",
    # FC-070 (2026-12-14): "asslam" / "wsalam" spellings — without them
    # a lone "wsalam" detected as English and its dead-end came back
    # in English.
    # Short acknowledgements / farewells typed alone ("han", "sahi",
    # "bas", "ji", "Allah Hafiz") — each must detect as Roman Urdu on
    # its own (casual battery 2026-12-14: they detected as "other"
    # and came back English with no client hint).
    "han", "haan", "sahi", "bas", "ji", "allah", "hafiz", "khuda",
    # Repeat-topic words ("Woh wala topic dobara samjhao").
    "dobara", "woh", "wala",
    # Common Roman Urdu REQUEST words ("Mujhy aik song likh kr do"
    # detected as English before these: only "mujhy" hit, and the
    # 6-word message missed the 1-hit-short rule — live 2026-12-14
    # ~08:55 PKT, F-B: the song came back in English). These words
    # never appear in an English sentence, so they are safe markers.
    "aik", "ek", "likh", "likho", "kr", "kar", "de", "na",
}

# English LOANWORDS routine in Roman Urdu chat: "song", "poem",
# "joke", "do" (the verb "give" — "likh kr do", "bata do"). They
# are English words, so they must NOT count as English evidence
# when a Roman Urdu marker is present — otherwise "Mujhy aik song
# likh kr do" detects as English on the word "do" alone. They are
# NOT added to ROMAN_URDU_WORDS: "Write a song" must stay English
# (it has no Roman marker, so the loanword rule never fires).
_LOANWORDS = {"song", "poem", "joke", "story", "motivational", "geet",
              "shayari", "nazm", "kahani", "film", "movie", "video",
              "photo", "do",
              # "to" is the Roman Urdu particle for "then/so" ("Ye geet
              # to bas teri hi ada hai") — it appears constantly in
              # Roman Urdu text and must not count as English evidence
              # (GANA-14, 2026-12-14: a pure Roman Urdu lyrics reply
              # scored english_strength 2 on "to" x2). Same class as
              # "is" (also Roman Urdu for "this") — "is" stays counted
              # only because it is genuinely ambiguous; "to" is not.
              "to"}

# Bare interjections (C-15, composer design v2): a last clause made
# only of these words has no question or content of its own, so it
# never steers the reply language — the question's core wins.
# "acha", "ok", "wah", "theek hai" and their kin.
_BARE_INTERJECTIONS = {
    "acha", "achha", "acha ji", "achha ji", "ok", "okay", "wah",
    "wah bhai", "theek hai", "theek", "han", "haan", "ji", "bhai",
    "bhai jan", "hmm", "oh", "arre", "oye", "acha theek hai",
    "theek hai bhai", "ok bhai", "acha bhai",
}

ENGLISH_GREETINGS = {"hi", "hello", "hey", "good morning", "good evening",
                     "good afternoon", "how are you", "how's it going"}

# English FUNCTION words (not greetings, not content words). A message
# is confidently English only when one of these hits. "ok", "thanks",
# "hi" and "hello" are deliberately NOT here: a Roman Urdu user types
# them too, so they are neutral — the client's language hint decides.
# (Round 2b, 2026-12-13: the old fallthrough returned "en" for EVERY
# marker-less message, so a Roman Urdu user typing "ok" got an
# English reply even though the app sent language="ur-Latn".)
ENGLISH_WORDS = {
    "what", "who", "when", "where", "why", "how", "which", "whose",
    "is", "are", "was", "were", "am", "be", "been", "being",
    "the", "a", "an", "of", "in", "on", "to", "for", "and", "or",
    "with", "by", "from", "as", "at", "do", "does", "did", "can",
    "could", "will", "would", "should", "may", "might", "shall",
    "you", "your", "yours", "i", "we", "he", "she", "they", "it",
    "his", "her", "their", "our", "my", "this", "that", "these",
    "those", "its", "tell", "me", "about", "please", "not", "no",
    "there", "here", "then", "than", "so", "if", "but", "more",
    "most", "very", "just", "have", "has", "had",
}

ARABIC_BLOCK = re.compile(r"[\u0600-\u06FF]")
DEVANAGARI_BLOCK = re.compile(r"[\u0900-\u097F]")
GURMUKHI_BLOCK = re.compile(r"[\u0A00-\u0A7F]")
BENGALI_BLOCK = re.compile(r"[\u0980-\u09FF]")

# Distinctive Roman-script markers per Pak language, taken from the
# app's PakLanguages marker tables (HOW_ARE_YOU / THANKS / BORED /
# FAREWELL markers + greeting words). Only words that do NOT also
# appear in common Roman Urdu are listed here.
ROMAN_PAK_MARKERS = {
    "pa-Latn": {"kiddan", "tusi", "tuhada", "tuhadi", "mainu", "changa",
                "kiddan ho", "tusi kiddan", "gal", "gallan", "dasda",
                "karange", "rakha", "dhannvad", "sat", "akal",
                # Punjabi markers from the CD2-LANG-06 battery
                # (2026-12-15): "sohna", "wadhiya", "ithay" are
                # distinctive Punjabi words — the detector must know
                # them, or a Punjabi answer is misread as Roman Urdu
                # and discarded by stage_language (LANG-06).
                "sohna", "wadhiya", "ithay"},
    # Roman Sindhi: "Tuhinjo nalo chha ahe?" detected as "other"
    # before these markers (identity failure, owner test 2026-12-13).
    "sd-Latn": {"tawhin", "tuhinjo", "tuhinji", "tawhan", "kiyen",
                "chha", "chho", "ahe", "nalo", "kair", "aahiyo",
                "aahiyan", "mukhe", "beeo", "galh", "galhiyoon",
                "khabe", "khape", "khush", "meharbani", "kayoon",
                "tawhin khe", "wadhi",
                # Deploy E-7 (Sindhi battery, 2026-12-15): "kaehri"
                # (which, f.), "keer" (who), "munhji" (my), "tuhin"
                # (you) — without them "Sindh ji gadi kaehri ahe?",
                # "Pakistan jo bani keer ahe?", "Maan Sindhi aahiyan,
                # munhji madad karo" and "Chha tuhin Sindhi samjho
                # tha?" each scored only 1 marker in 5-6 words and
                # fell to Roman Urdu / English. "gadi" and "ji" are
                # deliberately NOT markers: "gadi" is a car in Roman
                # Urdu and "ji" is "sir" there too.
                "kaehri", "keer", "munhji", "tuhin"},
    # Roman Pashto: "Sta num tsa de?" was "other".
    "ps-Latn": {"sanga", "za kha", "kha yam", "manana", "nor sa",
                "khwakha", "loba", "kawaly", "tapus", "larh", "sari",
                "ghwarhe", "pakhar", "sta", "num", "tsa", "zma"},
    # Roman Balochi: "Taw naam chi ent?" was "other".
    "bal-Latn": {"chone", "tara chone", "wash", "bekan", "man wash",
                 "goshan", "gap", "beeth", "kanage", "laote",
                 "taw", "chi", "ent", "mani", "shomay"},
    # Roman Saraiki: "naa ke" is the differentiator from Punjabi
    # ("Tuhada naa ke hai?" — "ke" alone also means "of" in Roman
    # Urdu, so only the phrase counts).
    "skr-Latn": {"tusan", "kivein", "meda", "karsaan", "karsoon",
                 "galhein", "sunawaniyaan", "hoi", "tuhadi", "tuhada",
                 "naa ke"},
    # Roman Bengali (new, owner order 2026-12-13 ~20:55 PKT).
    "bn-Latn": {"kemon", "achhen", "aachhen", "apni", "tumi", "tomar",
                "amar", "apnar", "bhalo", "dhonnobad", "kemon achhen"},
}

# Distinctive Arabic-script letters per language (Unicode code points).
# Sindhi: ٺ ٿ ڄ ڳ ڻ ڦ. Pashto: څ ځ ږ ښ ړ. Saraiki shares Sindhi's
# letters, so Saraiki is detected by words, not letters. Balochi has
# no unique letters — detected by words only.
ARABIC_SCRIPT_LETTERS = {
    "sd": set("ٺٿڄڳڻڦڌڍڙڪ"),
    "ps": set("څځږښړ"),
}

ARABIC_SCRIPT_WORDS = {
    "sd": {"آهيان", "ڪيئن", "توهان", "توھان", "مونکي", "ٻيو",
           "مهرباني", "ڪنداسين", "ڪير", "چا", "ڪهڙي", "ڪهڙو", "ڪيو",
           "آهين", "سنڌ", "سنڌي", "ڪٿي", "ڪڏهن", "ڇا", "مون"},
    "ps": {"څنګه", "زه", "یم", "مننه", "کولی", "شم"},
    # Balochi: "ہاں" is NOT distinctive — it is the everyday Punjabi /
    # Urdu word for "yes" ("ہاں بھائی، کنک دی فصل تیار اے" detected as
    # Balochi on "ہاں" alone and came back as a Dari reply, Round 4
    # C7T2). Balochi needs "بکن" / "گپ" / "چونے" to claim a message.
    "bal": {"چونے", "ترا", "من", "وش", "بکن", "گپ"},
    "skr": {"تساں", "کیویں", "میڈا", "کریسوں", "ہور", "گالھ"},
    # Punjabi Shahmukhi: "سوہنا موسم", "کھیت", "کنک", "وڈھائی" — the
    # C7 conversation (Round 4) has no Urdu function word ("ہے" /
    # "ہیں" are Urdu; Punjabi uses "اے"), so it fell to "ur" and then
    # to Balochi on "ہاں". Punjabi markers claim it first.
    "pa": {"سوہنا", "کھیت", "کنک", "وڈھائی", "اج", "توں", "ہن",
           "جاواں", "ملاں", "سویرے", "کھیتی", "دل کر رہا"},
    "ur": {"ہے", "ہیں", "میں", "کا", "کی", "کو", "سے", "اور", "نہیں"},
}


def _words(text: str) -> list:
    return re.findall(r"[a-zA-Z]+", text.lower())


def _score_roman_pak(words: list, text_lower: str) -> dict:
    scores = {}
    for lang, markers in ROMAN_PAK_MARKERS.items():
        hits = 0
        for m in markers:
            if " " in m:
                # Word-boundary match, never a raw substring: the
                # Pashto phrase "za kha" matched inside "taZA KHAbar"
                # ("Taza khabar batao" detected ps-Latn on an
                # accident, FL-02 Q53-V3, 2026-12-15) and flipped a
                # Roman Urdu news ask to English headlines.
                if re.search(r"\b" + re.escape(m) + r"\b", text_lower):
                    hits += 1
            elif m in words:
                hits += 1
        scores[lang] = hits
    return scores


def _detect_arabic_script(text: str) -> str:
    """Arabic-script text: score distinctive letters + marker words.
    Ties and no-signal default to 'ur' (the dominant case)."""
    scores = {"sd": 0, "ps": 0, "bal": 0, "skr": 0, "pa": 0, "ur": 0}
    for lang, letters in ARABIC_SCRIPT_LETTERS.items():
        for ch in text:
            if ch in letters:
                scores[lang] += 1
    for lang, markers in ARABIC_SCRIPT_WORDS.items():
        for m in markers:
            if m in text:
                scores[lang] += 1
    best = max(scores, key=lambda k: scores[k])
    if scores[best] == 0:
        return "ur"
    # Urdu-specific letters still decide when nothing else fires.
    if best == "ur" or scores[best] <= scores["ur"] and best != "ur":
        # Prefer a distinctive-letter win over word ties: if any of
        # sd/ps scored on LETTERS, take it; otherwise Urdu.
        letter_winner = None
        for lang, letters in ARABIC_SCRIPT_LETTERS.items():
            if any(ch in text for ch in letters):
                letter_winner = lang
                break
        if letter_winner:
            return letter_winner
        return "ur"
    return best


def _is_bare_interjection(clause: str) -> bool:
    """A last clause with no question or content of its own — only
    interjection / vocative words ("acha", "ok", "wah", "theek hai"
    and kin, C-15). Such a clause never steers the reply language."""
    words = _words(clause)
    if not words:
        return True
    return all(w in _BARE_INTERJECTIONS for w in words)


def _single_clause_language(clause: str):
    """Language of one clause, or None when inconclusive. Used by
    the C-15 last-clause rule in detect_language: a clause with a
    Roman Urdu marker and no English evidence is Roman Urdu; a
    clause with English evidence and no Roman Urdu marker is
    English; anything else is inconclusive and the caller falls
    through to the full-message logic."""
    words = _words(clause)
    if not words:
        return None
    pak_scores = _score_roman_pak(words, clause.lower())
    best_pak = max(pak_scores, key=lambda k: pak_scores[k])
    # Same threshold as the full-message rule: 2+ hits, or 1 hit in
    # a short clause. A single shared word ("apni" is Bengali AND
    # Roman Urdu) must never flip a long clause to another language
    # (regression 2026-12-15: the music-guide answer detected as
    # bn-Latn on "apni" alone).
    if pak_scores[best_pak] >= 2 or \
            (pak_scores[best_pak] == 1 and len(words) <= 4):
        return best_pak
    roman_hits = sum(1 for w in words if w in ROMAN_URDU_WORDS)
    english_hits = [w for w in _words(_strip_proper_nouns(clause))
                    if w in ENGLISH_WORDS and w not in _LOANWORDS]
    if roman_hits >= 2:
        return "ur-Latn"
    if roman_hits == 1 and not english_hits:
        return "ur-Latn"
    if english_hits:
        return "en"
    return None


def detect_language(text: str) -> str:
    """Return 'en', 'ur-Latn', 'ur', 'ar', 'hi', 'pa', 'pa-Latn', 'sd',
    'sd-Latn', 'ps', 'ps-Latn', 'bal', 'bal-Latn', 'skr', 'skr-Latn',
    'bn', 'bn-Latn', or 'other'."""
    if not text or not text.strip():
        return "en"
    if "roman urdu" in text.lower():
        return "ur-Latn"  # explicit "answer in Roman Urdu"
    if GURMUKHI_BLOCK.search(text):
        return "pa"
    if BENGALI_BLOCK.search(text):
        return "bn"  # Bengali script (owner order 2026-12-13 ~20:55 PKT)
    if ARABIC_BLOCK.search(text):
        # Urdu and Arabic share the script. Urdu-specific letters decide.
        if any(ch in text for ch in "ٹڈڑھےھوںںۃ"):
            return _detect_arabic_script(text)
        if any(ch in text for ch in "ٹڈڑ"):
            return _detect_arabic_script(text)
        # Heuristic: common Urdu words in script.
        if re.search(r"[\u0627\u0644\u0644\u06C1][\u06BE\u06CC]", text):
            return _detect_arabic_script(text)
        # Deploy E (Sindhi fix): a distinctive letter or marker word
        # of any Pak Arabic-script language (Sindhi ڌ ڍ ڙ ڪ, Pashto
        # څ ځ ږ, Balochi, Saraiki) also routes to the scorer — such
        # text used to fall through to "ar" and never be scored, so
        # Sindhi questions got an Arabic/Urdu fallback instead of
        # Sindhi answers.
        for _letters in ARABIC_SCRIPT_LETTERS.values():
            if any(ch in text for ch in _letters):
                return _detect_arabic_script(text)
        for _marker_words in ARABIC_SCRIPT_WORDS.values():
            if any(w in text for w in _marker_words):
                return _detect_arabic_script(text)
        return "ar"
    if DEVANAGARI_BLOCK.search(text):
        return "hi"
    # C-15 (composer design v2, discipline CD2-MIX-02/03, 2026-12-15):
    # mixed-language input follows the user's steering — the language
    # of the last clause wins; if the last clause is a bare
    # interjection ("acha", "ok", "wah", "theek hai" and kin, with no
    # question or content of its own), the language of the question's
    # core wins. Only when the clauses disagree in language does this
    # fire; otherwise the full-message logic below gives the same
    # answer. Inconclusive core -> fall through.
    _clauses = [c.strip() for c in re.split(r"[?!.]+", text)
                if c.strip()]
    if len(_clauses) >= 2:
        _core = _clauses[-1]
        if _is_bare_interjection(_core):
            _core = _clauses[-2]
        _cl = _single_clause_language(_core)
        if _cl is not None:
            return _cl
    words = _words(text)
    if not words:
        return "en"
    # The five Pak languages first: their markers are distinctive.
    # 2+ hits, or 1 hit in a short message, wins over Roman Urdu.
    pak_scores = _score_roman_pak(words, text.lower())
    best_pak = max(pak_scores, key=lambda k: pak_scores[k])
    if pak_scores[best_pak] >= 2 or \
            (pak_scores[best_pak] == 1 and len(words) <= 4):
        return best_pak
    roman_hits = sum(1 for w in words if w in ROMAN_URDU_WORDS)
    # 2+ Roman Urdu markers, or 1 marker + short message, => Roman Urdu.
    if roman_hits >= 2 or (roman_hits == 1 and len(words) <= 4):
        return "ur-Latn"
    # Loanword rule (live 2026-12-14 ~08:55 PKT, F-B): a message with
    # a Roman Urdu marker whose ONLY English evidence is loanwords
    # ("song", "poem", "do" — the verb "give") is Roman Urdu, not
    # English. A genuinely English message always has a non-loanword
    # English word ("Write a song" -> "a", "Do it" -> "it"), so this
    # never flips one.
    english_hits = [w for w in _words(_strip_proper_nouns(text))
                    if w in ENGLISH_WORDS and w not in _LOANWORDS]
    if roman_hits >= 1 and not english_hits:
        return "ur-Latn"
    # Round 2b: English needs a POSITIVE signal too. A message with
    # no marker in any language ("ok", "haan", "achha", "France") is
    # inconclusive — it returns "other" so the client's language hint
    # wins (reply_language). Before this, the fallthrough returned
    # "en" for every marker-less message, so a Roman Urdu user typing
    # "ok" got an English reply even though the app sent
    # language="ur-Latn".
    if english_hits:
        return "en"
    return "other"


def is_roman_urdu(text: str) -> bool:
    return detect_language(text) == "ur-Latn"


def _strip_proper_nouns(text: str) -> str:
    """Remove multi-word proper nouns before counting English
    function words (FC-086, 2026-12-14).

    A proper noun is ONE unit: the "in" and "the" inside
    "Rumble in the Jungle" are not an English sentence, and a
    Roman Urdu reply naming the fight must not score as English
    (live bug: the boxer record reply scored english_strength 2
    on "in" + "the" alone and failed the Roman Urdu gate).
    Only phrases that actually occur in KB answers are listed;
    nothing else is stripped.
    """
    lowered = (text or "").lower()
    for phrase in _PROPER_NOUN_PHRASES:
        lowered = lowered.replace(phrase, " ")
    return lowered


_PROPER_NOUN_PHRASES = (
    "rumble in the jungle",  # Muhammad Ali vs Foreman, 1974
    "thrilla in manila",  # Muhammad Ali vs Frazier, 1975
    "the greatest",  # Muhammad Ali's epithet
)


def english_strength(text: str) -> int:
    """How strongly English the message is: the count of English
    function words (loanwords excluded — "song" / "do" are everyday
    Roman Urdu too). 0 = no English evidence, 1 = one stray word
    ("is" is also the Roman Urdu word for "this"), 2+ = a real
    English sentence. Used by reply_language: a strong English
    detection wins over a non-English hint (FL-01, 2026-12-14).

    Function words inside a proper-noun phrase do not count
    (FC-086: "Rumble in the Jungle" is one name, not a sentence).
    """
    words = _words(_strip_proper_nouns(text or ""))
    return sum(1 for w in words
               if w in ENGLISH_WORDS and w not in _LOANWORDS)


def reply_language(detected: str, hint: str | None,
                   text: str | None = None) -> str:
    """The reply language is the user's language.

    FL-01 (2026-12-14): the DETECTED input language is the reply
    language for that turn — a confident detection always wins over
    the client's hint, because the hint is the app's setting and the
    message is what the user actually typed. The hint only decides
    inconclusive cases ("other" detection, or a weak one-word
    English greeting from a Roman Urdu user: bare "Hi" / "Hello"
    carries no English function word, so the hint wins; "Hi, how
    are you?" has three and the detection wins).

    A non-English detection always wins: a Roman Urdu marker, or a
    different script, is strong evidence the user is speaking that
    language. An English detection wins over a non-English hint only
    when it is STRONG (2+ English function words) — a single "is"
    is also Roman Urdu ("Is ka matlab kya hai?"), so one hit never
    flips a Roman Urdu chat to English. 100-question battery #2
    (2026-12-13): "Hi, how are you?" in a ur-Latn chat got an
    English reply because 'en' detection beat the hint. The hint is
    also used when detection is inconclusive ("other")."""
    supported = ("en", "ur-Latn", "ur", "ar", "hi",
                 "pa", "pa-Latn", "sd", "sd-Latn", "ps", "ps-Latn",
                 "bal", "bal-Latn", "skr", "skr-Latn",
                 "bn", "bn-Latn")
    # Arabic-script tie-break (2026-12-13): the detector returns "ur"
    # on a tie or no signal — "ur" is the DEFAULT for Arabic script,
    # not a positive identification. Sindhi / Pashto / Balochi /
    # Saraiki share Urdu's function words, so a Saraiki question like
    # "تیڈا ناں کی ہے؟" detects as "ur" on the shared words "کی" /
    # "ہے". When the client's hint names one of those languages, the
    # hint breaks the tie: the app knows the user's language setting.
    # A POSITIVE detection (distinctive letters/words) still wins.
    if detected == "ur" and hint in ("sd", "ps", "bal", "skr", "pa"):
        return hint
    # "ar" is the same kind of inconclusive: Arabic script with no
    # Urdu markers is genuine Arabic OR a Pak language with no
    # distinctive marker ("تئی نام چی انت؟" — Balochi). The hint
    # disambiguates; a hint of "ar" returns "ar" anyway.
    if detected == "ar" and hint in supported:
        return hint
    if detected in supported and detected != "en":
        return detected
    if detected == "en":
        # Strong English wins over a non-English hint (FL-01);
        # weak English (a bare greeting, one stray word) does not.
        if text is not None and english_strength(text) >= 2:
            return "en"
        if hint in supported:
            return hint
        return "en"
    if hint in supported:
        return hint
    if detected in supported:
        return detected
    return "en"
