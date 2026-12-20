"""Knowledge Router — PakGPT server (design §3.2, §3.3).

The router is NOT OpenRouter. It is PakGPT's own routing layer: it reads
the user's message (plus recent history) and decides, by SCORED signals,
which of the 16 categories applies and which source should answer.

Rules that fix the on-device engine's bugs (design §2, R1–R4):
- Scored signals, never positional if/else: highest score wins; ties and
  low confidence fall back to AMBIGUOUS (clarify) or GENERAL_KNOWLEDGE.
- The NEGATION check runs BEFORE any positive check: "Roadmap matt do"
  must never reach the learn-request branch (R4 — the bug the phone
  caught twice while the harness passed).
- No single-keyword retrieval: the router returns a topic + entities;
  retrieval scores whole-topic overlap (see kb.py), never one word.
- The router never calls an LLM and never fetches the web itself; it
  only selects which piece answers.
"""
import re
from dataclasses import dataclass, field

CATEGORIES = [
    "GENERAL_KNOWLEDGE", "CURRENT_AFFAIRS", "BREAKING_NEWS", "HISTORICAL",
    "CASUAL_CONVERSATION", "GREETING", "FOLLOW_UP", "ANALYTICAL",
    "MATHEMATICAL", "EDUCATIONAL", "TECHNICAL", "CODING", "CREATIVE",
    "MULTILINGUAL", "MIXED", "AMBIGUOUS",
]

# ---------------------------------------------------------------------------
# Signal word lists (lowercase, word-boundary matched).
# ---------------------------------------------------------------------------

# Native-script greetings (Arabic / Gurmukhi / Bengali). _norm()
# strips non-Latin letters, so these live on the raw text (see 1a2).
_GREETING_SCRIPT = [
    # Arabic script — shared by Urdu, Sindhi, Pashto, Balochi, Saraiki.
    "السلام علیکم", "اسلام علیکم", "وعلیکم السلام", "السلام",
    "کیا حال ہے", "کیسے ہیں", "کیسے ہو",
    "ڪيئن آهيو", "ڪيئن آهين",  # Sindhi: how are you
    "څنګه یې", "څنګه يې",  # Pashto: how are you
    "چونے",  # Balochi: how are you
    "کیویں ہو", "کیویں ہن",  # Saraiki: how are you
    # Gurmukhi — Punjabi.
    "ਸਤਿ ਸ੍ਰੀ ਅਕਾਲ", "ਸਤ ਸ੍ਰੀ ਅਕਾਲ", "ਕਿਵੇਂ ਹੋ", "ਕੀ ਹਾਲ ਹੈ",
    # Bengali.
    "আসসালামু আলাইকুম", "নমস্কার", "শুভ সকাল", "শুভ সন্ধ্যা",
    "শুভ দুপুর", "কেমন আছেন", "কেমন আছো",
]
_GREETING_SCRIPT_RE = re.compile(
    r"\b(?:" + "|".join(re.escape(p) for p in _GREETING_SCRIPT) + r")\b")

_GREETING = [
    "hello", "hi", "hey", "salam", "assalamualaikum", "assalam",
    # FC-070 (2026-12-14): "asslam" is the everyday Roman Urdu spelling
    # of the greeting reply; "wsalam" the contraction. Without them the
    # greeting-opener remainder check and the GREETING score both miss,
    # and "Walaikum asslam brother" falls to web research.
    "asslam", "aslam", "assalaam", "wsalam", "wslam",
    # FC-101 (2026-12-14): "slam" is the commonest Pakistani greeting
    # abbreviation — without it the lone word dead-ends (AMBIGUOUS).
    "slam",
    "assalam o alaikum", "salaam", "salaam o alaikum", "aoa",
    "good morning", "good evening", "good afternoon", "how are you",
    "kaisay ho", "kaisa hai", "kaisy hain", "kya haal", "kia haal",
    "kya hall", "kia hall", "hall hain", "haal hain",
    "aap sunao", "how's it going", "aur sunao",
    "kaise hain", "kaise ho", "kese hain", "kese ho",
    "kaise hain aap", "aap kaise hain",
    # Pak-language greetings (Round 4: Sindhi "haal aahin", Punjabi
    # "ki haal", Pashto "sanga ye" / "nan sa kawey" all fell to
    # research dumps because none of these words was a greeting).
    # _norm() strips hyphens to spaces, so "assalam-o-alaikum" must
    # be listed in its spaced form too ("assalam" alone covers it,
    # but the spaced phrase is the explicit match).
    "haal aahin", "chha haal", "chha haal aahin", "haal aahiyo",
    "ki haal", "ki haal hai", "sanga ye", "nan sa kawey",
    "sat sri akal", "sri akal", "subah bakhair", "sham bakhair",
    # "Aaj ka din kaisa guzra?" — how was your day (100-question
    # battery #5: honest limitation before this).
    "kaisa guzra", "din kaisa", "din kaisa guzra",
    # Islamic greetings / acknowledgements (phone-proven 2026-12-13:
    # "Allhamdulliah" x2 was answered "samajh nahi aaya"). Spelling
    # variants included — users type them many ways.
    "alhamdulillah", "alhamdulliah", "allhamdulliah", "alhamdu lillah",
    "mashallah", "mashaallah", "masha allah", "jazakallah",
    "subhanallah", "inshallah", "inshaallah",
]
_COMPLIMENT = [
    "beautiful", "amazing", "awesome", "great", "wonderful", "bohat acha",
    "bahut acha", "bohat achay", "zabardast", "khoobsurat", "pyara",
    "love you", "you are looking", "looking so",
    # Batch 2 follow-up (2026-12-15): "You look really nice today"
    # routed CURRENT_AFFAIRS — the bare word "today" scores +2.0
    # news (router.py _CURRENT), and no compliment phrase matched,
    # so a compliment became a news request (FL-01 Q21-V1). The
    # compliment score (+3.0) now beats the bare-"today" news score.
    "you look really nice", "look really nice", "look nice",
    "looking nice", "really nice",
    # 100-question battery 2026-12-13: "Mujhe aap pasand hain" was
    # answered with a Wikipedia village ("Pasand"); "Aap ki awaz achi
    # hai" got the honest limitation. Liking the AI / its voice is a
    # compliment, never a research topic.
    "pasand hain", "pasand hai", "pasand ho",
    "pasand karta hoon", "pasand karti hoon",
    "awaz achi", "awaz achi hai", "awaz bohat achi",
    "awaz bohat achi hai", "i like you", "like you",
]
# Feelings — tired, sad, sleepy, worried, hungry. Conversation, never a
# research topic ("Main thak gaya hoon" / "Main udaas hoon" got the
# dead-end / honest limitation in the 100-question battery).
_FEELINGS = ["thak gaya", "thak gayi", "thak gaya hoon", "thak gayi hoon",
             "tired", "neend nahi aa rahi", "neend aa rahi",
             "udaas", "udaas hoon", "pareshan", "tension hai",
             "tension ho rahi", "sad hoon",
             # Hunger (Round 2 continuation): "Mujhe bhook lagi hai"
             # got the dead-end — hunger is a feeling, not a fact.
             "bhook", "bhook lagi", "bhook lagi hai", "mujhe bhook",
             "bhuk", "bhookh", "bhook lag rahi", "bhook lag rahi hai",
             "hungry", "i am hungry", "i'm hungry"]
# "Don't bore me" — a request, not a topic. 100-question battery
# 2026-12-13: "Mujhe bore mat karo" was answered with the LeMat
# revolver article ("Bore Mat"). Never research this.
_DONT_BORE = ["bore mat karo", "bore na karo", "bore mat kro",
              "bore na kro", "bore mat karna", "bore na karna",
              "mujhe bore mat karo"]
# Praise / acknowledgement — a compliment is conversation, never a
# question. Phone-proven 2026-12-13: "Bhai Jan acha research kr rhy
# Hain aap" was answered with the research-deflection template.
# Sarcasm is checked FIRST (tone.py, pipeline stage 1) so "aaj to aap
# bahut achha reply de rahe ho" stays sarcasm, not praise.
_PRAISE = ["acha research", "achha research", "acha jawab", "achha jawab",
           "sahi jawab", "bilkul sahi", "good job", "well done",
           "great work", "acha kaam", "achha kaam", "shabash",
           "bohat khoob", "bahut khoob", "aap bohat achay",
           "tum bohat achay", "aap bohat achay ho", "wah", "wah yaar",
           "kya baat", "kya baat hai", "maza aaya", "pasand aaya",
           "shukriya", "shukran", "thank you", "thanks", "bohat acha kaam",
           "aap ne acha", "aap ne achha", "acha reply", "achha reply",
           "behtareen kaam", "behtareen jawab", "behtareen ho",
           "tum behtareen", "aap behtareen", "bohat behtareen",
           "bahut behtareen", "kya behtareen",
           "umda kaam", "umda jawab", "lajawab kaam", "lajawab jawab"]
# Bare superlative adjectives — praise ONLY as a short standalone
# compliment ("Behtareen!"). Inside a longer message they are the
# superlative in a factual question ("Hunza ghoomne ka behtareen waqt
# kaun sa hai?" routed CASUAL/praise before this fix, 2026-12-14 —
# the KB never got the question). Never scored; only the short-message
# early rule (1a7) uses this list.
_PRAISE_ADJ = ["behtareen", "umda", "lajawab"]
# Casual interjections — short messages that are conversation, not
# questions. Phone-proven 2026-12-13: "Aby Bhai" was answered
# "Samajh nahi aaya". Only matches SHORT messages (<= 3 words) so
# "Bhai Jan poochna ye hy..." never matches. Greetings ("salam bhai",
# "hello bhai") are NOT here — they route as GREETING.
# "sunao" / "suna" / "batao" / "bolo" ARE interjections when bare
# or with no creative form word ("sunao" alone, "Kahani sunao" —
# the bare two-word form stays an interjection,
# test_no_regression_bare_kahani_sunao_is_interjection). They only
# stop being one when the message is a creative request: "Aik
# kahani sunao" (FL-04) has "aik" + a form word, and rule 1c below
# guards exactly that. Removing the verbs from this list broke the
# bare forms (casual battery "sunao"/"bolo", spelling "Pls mujhe
# batao") — the guard belongs in the RULE, not the list.
_INTERJECTION = ["aby bhai", "aby", "oye", "oye bhai", "are bhai",
                 "aray bhai", "bhai jan", "ji bhai", "han bhai",
                 "haan bhai", "bhai", "jan", "sun", "suno", "sunao", "suna",
                 "batao", "bolo"]
# Compose form words for the rule-1c guard: "aik" + one of these
# means a creative request ("Aik kahani sunao", "Aik sher sunao"),
# never an interjection.
_COMPOSE_FORMS = ["kahani", "sher", "geet", "gaana", "gana", "nazm",
                  "latifa", "kissa", "qissa", "ghazal", "kavita",
                  "story", "poem", "song"]
# Request verbs that turn a compose form into a creative request
# even without "aik": "Kahani sunao" / "Sher sunao" (discipline
# CD2-RV-01/04, 2026-12-15) are requests for a story/sher, never a
# call for attention. "batao" is broad, but with a form word it is
# a request ("Kahani batao"); without one it never fires here.
_COMPOSE_REQUEST = ["sunao", "suna", "suna do", "suna dein", "sunaein",
                    "batao", "likho", "likh do", "likh", "write"]
# Music forms + make/sing request words for the rule-1c guard and
# rule 1e18 (music request). "gaana banao" / "GANA bnao" / "mujhe
# gaana sunao" is a request for a SONG (audio), never an
# interjection and never a dead-end — the server answers with the
# music guide (chat kind "music"); the app's music client handles
# the actual job. "bnao" is the common misspelling of "banao"
# (spelling tolerance: misspelled inputs must be understood).
# "likh"/"write" is LYRICS (composer), "kya hai"/"kaise banta" is
# factual, and "wo/ye gaana sunao" is PLAY an existing song — none
# of those is a music request (rule 1e18 excludes them).
# "ghazal" is a music form too (GANA-12, 2026-12-14): "mujhe ek
# ghazal sunao" is a request for a SONG, not a poem recital — the
# music job flow (genre ghazal) owns it. Lyrics stay excluded:
# "ghazal likh do" (GANA-13) goes to the composer, never music.
_MUSIC_FORMS = ["gaana", "gana", "geet", "song", "tarana", "music",
                "ghazal"]
_MUSIC_REQUEST = ["banao", "bnao", "bana", "bana do", "bana dein",
                 "banaein", "bana kar", "chahiye", "sunao", "suna",
                 "make", "create", "sing"]
_MUSIC_LYRICS = ["likh", "likho", "likhna", "likh do", "likh kar do",
                "write", "compose"]
# Urdu-script music request (norm strips script, so the Latin lists
# above can never match it — same pattern as _DUA_SCRIPT_RE in
# rule 1e3: match the raw text). Lyrics ("لکھ") and factual
# ("کیا ہے" / "کیسے بنتا ہے") are excluded by the companion
# regexes below.
_MUSIC_SCRIPT_RE = re.compile(r"(گانا|گیت)\s*(بناؤ|بنائیں|سناؤ|چاہیے)")
_MUSIC_SCRIPT_LYRICS_RE = re.compile(r"لکھ")
_MUSIC_SCRIPT_FACT_RE = re.compile(r"(کیا ہے|کیسے بنتا|کیسے بنتی)")

# Personal-life turn (rule 1e19, Deploy B): a turn about the user's
# own life — health, food, shopping, school, gym, travel, family,
# money, weather-as-experience — is CHAT, never research. The
# research path dead-ends on these (Round 4 real-conv: 26/80
# dead-ends, memory 1/22) because no KB/research hit exists for
# "mujhe bukhaar hai" or "konsa bag acha rahega". Two branches:
#   (a) STATEMENT: no question shape (no "?" / "؟", no question
#       word) + a life word or a personal marker — "bhai aaj subah
#       se mujhe bukhaar lag raha hai", "last match mein bowling
#       achi thi", "bhai maine kal se gym join ki hai".
#   (b) ADVICE: a personal marker + a life word + an advice shape
#       ("konsa ... rahega", "kya karna chahiye", "ki kara",
#       "milti hai") — "konsa bag acha rahega?", "ami ko sar dard
#       hai, kya karna chahiye?", "bus subah kitne baje milti hai?".
# Excluded: medicine/dawa questions (the medicine pack), genuine
# news asks (1e10, earlier), and factual "kya hai" questions (no
# advice shape, so they never fire branch (b)). Script forms are
# matched on the raw text (norm strips script), same as the dua
# and music rules.
_PERSONAL = ["mujhe", "mujhy", "meri", "mera", "mere", "maine",
            "main", "mujh", "tumhe", "tumhein", "tumhara",
            "tumhare", "ami", "abu", "beta", "beti", "bhatija",
            "bhatiji", "dost", "chacha", "chachi", "bhai",
            "jana hai", "jaonga", "jaunga", "loonga", "longa",
            "dekhonga", "bataonga", "karonga", "karoon", "karoonga"]
_LIFE = ["bukhaar", "dard", "sar", "neend", "doctor", "sehat",
        "tabiyat", "bemar", "thakawat", "thak", "thaka", "thaki",
        "khana", "khaana", "biryani",
        "masala", "raita", "bag", "kapre", "kapra", "rang", "tohfa",
        "ghari", "mobile", "phone", "bike", "gym", "jism", "mandi",
        "sabzi", "sabziyan", "school", "parhai", "parhaya", "beta",
        "interview", "bus", "safar", "mausam", "hawa", "eid",
        "shaadi", "dukan", "bazaar", "paisa", "budget", "mehnga",
        "mehanga", "sasta", "darzi", "silwane", "tayyar", "camera",
        "tasveer", "tasveerein", "battery", "charge", "bijli",
        "band", "kharab", "ghar", "kaam", "khet", "fasal", "match",
        "bowling", "cricket", "chai", "khaali", "maidan", "naya",
        "purana", "bech", "loon", "lena", "dost", "chacha", "ami",
        # English meal words — C10T1 (live Round 5, 2026-12-14):
        # "Good morning! I had a very nice breakfast today,
        # parathas with chai, what did you eat?" went to Tavily
        # research and dumped breakfast articles in English.
        # "what did you eat" is a personal meal question, never a
        # fact — it needs a life word + advice shape to fire 1e19(b).
        "eat", "ate", "eaten", "breakfast", "lunch", "dinner",
        "drink", "drank",
        # Feelings — a feelings statement is a personal-life turn,
        # never research ("Main udaas hoon" must not get a film
        # article; "Main thak gaya hoon" must get aram/thakawat).
        "khushi", "khush", "udaas", "udaasi", "pareshan",
        "pareshani", "dukhi", "dukh", "naraz", "tension", "fikar"]
_ADVICE = ["konsa", "konsi", "kaunsa", "kaunsi", "kya karna chahiye",
          "kya karna chahye", "kya karoon", "kya karun", "kya loon",
          "kya le loon", "ki kara", "ki karaan", "kya khana chahiye",
          "kya khayal hai", "acha rahega", "achi rahegi",
          "acha rahegi", "behtar hai", "theek rahega",
          "theek rahegi", "chahiye", "milti hai", "milta hai",
          "kya tayyari karoon", "kya tayyari karun", "konsa acha",
          "kya karna", "kya karna hai"]
# _ADVICE_STRONG: the advice shapes that mark a PERSONAL choice
# question. Bare "konsa/konsi/kaunsa/kaunsi" is NOT strong — it is
# just a question word, and "Sab se acha mobile konsa hai?" (a
# factual ranking) must still reach research. The strong shapes
# ("acha rahega", "kya karna chahiye", "kya karun", "milti hai"...)
# are what make "konsa bag acha rahega?" / "ami ko sar dard hai,
# kya karna chahiye?" / "bus subah kitne baje milti hai?" chat.
# "kya khaya" (what did you eat — a conversational meal question)
# and "kaise ... karun/karein" ("neend kaise behtar karein?",
# "ghar par kaise madad karoon?") are strong too — they ask for
# personal advice, never a fact. English twins (C10T1, live Round 5,
# 2026-12-14): "what did you eat" / "what did you have" / "what did
# you drink" / "have you eaten" / "did you eat" — a question about
# the assistant's own meal, never a research subject.
_ADVICE_STRONG = [a for a in _ADVICE
                  if a not in ("konsa", "konsi", "kaunsa", "kaunsi")] \
    + ["kya khaya", "kya khaya tha", "what did you eat",
       "what did you have", "what did you drink", "have you eaten",
       "did you eat"]
_ADVICE_STRONG_RE = re.compile(
    r"\bkaise\b[^.?!]{0,40}\b(karun|karoon|karein|karon|kare|karen)\b")
_ADVICE_STRONG_SCRIPT_RE = re.compile(
    r"(کیا کھایا|کیا کھاؤں|کیسے[^۔؟]{0,40}(کروں|کریں)|"
    r"کیا کروں|کیا کریں|کیا تیاری|چاہیے|کی کراں|کیا لوں|"
    r"کیا لے لوں|کدوں جاواں|کیویں کراں)")
# _REQUEST_GUARD: words that mean the message is an explicit request
# for content or information — NOT a personal-life statement. A
# request owns the turn (creative / KB / research), so rule 1e19
# must not steal it: "Biryani ki recipe batao" (recipe, not a
# statement about biryani), "Mujhe aik kahani sunao" (creative),
# "Cricket ke baare mein kuch batao" (factual), "Shukriya Bhai
# Jan" / "Mujhe aap pasand hain" / "Bhai Jan behtareen kaam kiya
# hai aap ne" (praise/compliment). The guard applies to the
# STATEMENT and bare-personal branches only — the ADVICE branch
# (life word + strong advice shape) is already narrow and fires
# regardless, so "konsa bag acha rahega?" still reaches chat.
_REQUEST_GUARD = ["kahani", "sher", "geet", "nazm", "line", "lines",
                  "motivational", "story", "poem", "sunao", "suna",
                  "batao", "bataein", "bata dein", "bata", "likh",
                  "likho", "likh do", "sikhao", "seekh", "dikhao",
                  "de do", "bana", "banao", "bnao", "recipe",
                  "tareeqa", "tarika", "tareeka", "kaise",
                  "ke baare mein", "bare mein", "baare mein",
                  "kuch batao", "suggest", "recommend", "shukriya",
                  "shukran", "thanks", "thank", "wah", "tareef",
                  "behtareen",
                  # "tip" (2026-12-15, discipline CD2-LIST-09):
                  # "Achi neend ke liye sirf ek tip do" is a request
                  # for content, not a personal-life statement — the
                  # 1e19 branch (a) must not swallow it.
                  "tip", "idea", "naam batao"]
# NOTE: bare "acha"/"achi"/"ache"/"achha" and bare "pasand" are
# deliberately NOT in _REQUEST_GUARD (removed 2026-12-14, Round 5
# real-conv 62/80): they over-fired on feelings/acknowledgement
# turns — "naam wala mashwara acha laga" (C10T4, a closing
# statement, dead-ended), "last match mein bowling bohat achi thi"
# (C3T3, dead-ended), "dost ko ghari pasand hai" (C16T3, routed
# praise). Praise/compliment is guarded by the narrow
# _COMPLIMENT_GUARD below (phrase + you-word), not by bare words.
_REQUEST_SCRIPT_RE = re.compile(
    r"(کہانی|شیر|گیت|نظم|سناؤ|بتاؤ|لکھ|ترکیب|طریقہ|کیسے|"
    r"شکریہ|بہترین)")
# Script compliment guard (same rule as _COMPLIMENT_GUARD): a
# compliment phrase about PakGPT + a you-word. Bare "پسند" is NOT
# in _REQUEST_SCRIPT_RE — "دوست کو گھڑی پسند ہے" is about the
# watch, not PakGPT.
_COMPLIMENT_SCRIPT_RE = re.compile(
    r"(پسند ہیں|پسند ہو|پسند ہے|اچھی ہے|اچھا ہے|اچھے ہیں)")
_YOU_SCRIPT_RE = re.compile(r"(آپ|تم|تمہارا|تمہاری|تیرا|تیری)")
# _COMPLIMENT_GUARD: a compliment ABOUT PakGPT blocks rule 1e19
# (the praise/compliment rule owns the turn). It needs BOTH a
# compliment phrase AND a you-word — "dost ko ghari pasand hai"
# (the friend likes the watch) and "jo pasand aaya" (I liked it)
# are NOT about PakGPT and must NOT be blocked. Phrases:
# "pasand hain/ho/hai" (present tense, about a person — not
# "pasand aaya/aayi", past tense about a thing), "achi/acha hai".
_COMPLIMENT_PHRASES = ["pasand hain", "pasand ho", "pasand hai",
                      "achi hai", "acha hai", "ache hain",
                      "acha lagta hai", "achi lagti hai"]
# Phrases about the assistant's WORK — praise directed at PakGPT
# even without a you-word ("wah kya baat hai, bohat acha kaam
# kiya"). A match ("maza aaya") has no work phrase, so it stays a
# chat about the match (Round 5 real-conv C16T1).
_WORK_PRAISE = ["kaam kiya", "kaam kia", "kaam kiya hai",
                "jawab diya", "jawab dia", "madad ki", "madad kia",
                "acha kaam", "behtareen kaam", "research"]
_YOU_WORDS = ["aap", "tum", "tumhari", "tumhara", "tumhare",
              "aap ki", "aapka", "aap ko", "tera", "teri"]
_MEDICINE_WORDS = ["dawa", "dawai", "tablet", "medicine", "capsule",
                  "dose", "syrup", "injection"]
_PERSONAL_SCRIPT_RE = re.compile(
    r"(میں|میرا|میری|میرے|مجھے|تم|تمہارا|امی|ابو|بیٹا|دوست|بھائی|"
    r"توں|میں نے)")
_LIFE_SCRIPT_RE = re.compile(
    r"(بخار|درد|سر|نیند|ڈاکٹر|صحت|طبیعت|بیمار|تھکاوٹ|تھک|کھانا|"
    r"کھایا|بریانی|رائتہ|مہمان|بیگ|کپڑے|رنگ|تحفہ|گھڑی|موبائل|فون|"
    r"بائیک|جم|جسم|منڈی|سبزی|سکول|پڑھائی|انٹرویو|بس|سفر|موسم|ہوا|"
    r"عید|شادی|دکان|بازار|پیسہ|بجٹ|مہنگا|سستا|درزی|کیمرہ|تصویر|"
    r"بیٹری|چارج|بجلی|کھیت|فصل|میدان|میچ|کرکٹ|چائے|مسالا|مصالہ|"
    r"بارش|ٹیسٹ|کپڑا|گھر|کام|خوشی|اداس|پریشان|دکھ|ناراض|فکر|"
    r"دوست|امی|بیٹا|نیا|پرانا|لینا)")
_ADVICE_SCRIPT_RE = re.compile(
    r"(کیا کروں|کیا کریں|کیسے کروں|کیا کھایا|کیا کھاؤں|کونسا|"
    r"کونسی|کیا تیاری|چاہیے|کی کراں|کیا لوں|کیا لے لوں|"
    r"کدوں جاواں|کیویں کراں)")
_MEDICINE_SCRIPT_RE = re.compile(r"(دوا|دوائی|ٹیبلٹ|میڈیسن|خوراک)")
_SCRIPT_Q_RE = re.compile(
    r"(کیا|کیوں|کون|کدوں|کتھے|کیسے|کتنا|کتنی|کس|کیویں|کدھر)")
# One-word / short acknowledgements + confirmations — conversation,
# never a question, never "Samajh nahi aaya". Owner's order
# 2026-12-13 ~19:51 PKT: EVERY input gets a reply, even one word
# ("acha" -> "Theek hai, koi baat nahi"). Phone-proven that day:
# "acha", "ok", "theek hai", "sahi hai", "bilkul", "haan", "ji",
# "hmm" were all answered with the AMBIGUOUS dead-end. "acha theek
# hai" (3 words) must route casual too: it once went to research
# and came back as the film "Mahaul Theek Hai". Praise and
# interjection win over acknowledge where they overlap ("bilkul
# sahi" is praise; "haan bhai" is an interjection). This list is
# used ONLY by the short-message early rule (<= 3 words) — it is
# deliberately NOT scored, so a casual word at the start of a
# longer factual request ("theek hai, capital batao") can never
# steal the answer from GENERAL_KNOWLEDGE.
_ACKNOWLEDGE = [
    "acha", "achha", "accha", "acha ji", "acha acha", "acha theek hai",
    "theek hai", "theek he", "theek", "thk", "thk hai", "tk", "tk hai",
    "sahi hai", "sahi", "bilkul", "bilkul theek",
    "ok", "okay", "okey", "ok ji", "ok theek hai",
    "haan", "han", "han ji", "ji haan", "ji", "yes", "yeah", "yep",
    "hmm", "hmmm", "umm", "ummm", "oh", "oh acha", "acha oh",
    "haha", "hahaha", "hehe", "hehehe",
    "chalo", "chalo theek hai", "theek hai phir",
    "koi baat nahi", "koi baat nahin", "koi baat nahi hai",
    "samajh gaya", "samajh gya", "samajh agaya", "acha samajh gaya",
    "na", "good",
    # FC-105 spelling tolerance (2026-12-15): "theek ha" is the
    # misspelled "theek hai" (spelling battery) — the full-coverage
    # rule needs the phrase itself, like "theek he" above.
    "theek ha",
    # FC-105 (2026-12-15): "OK, no problem brother" went to web
    # research and came back as a Serper dump about a "no problem"
    # meme. "no problem" / "no worries" is an acknowledgement, in
    # English and in Roman Urdu ("koi masla nahi") — and it usually
    # carries an address tail ("brother" / "bhai"), which rule 1d
    # now strips before the word-count check (see below).
    "no problem", "no problem at all", "no worries", "no probs",
    "no issue", "all good", "you're welcome", "your welcome",
    "my pleasure", "dont worry", "don't worry",
    "koi masla nahi", "koi masla nahin", "koi masla nahi hai",
    "bilkul koi baat nahi", "sab theek hai", "sab theek",
    # Standalone "no" / "bas" (casual battery 2026-12-14): a one-word
    # "nahi" or "bas" is conversation, never a dead end. Only the
    # short-message early rule uses this list, so a longer "nahi"
    # ("mujhe nahi pata") is untouched.
    "nahi", "nhi", "nahii", "nahin", "no", "bas",
]
# The acknowledgement phrases as word tuples, for the rule-1d
# full-coverage check (FC-105): a message is an acknowledgement
# only when EVERY word is covered by one of these phrases. Phrases
# are normalized exactly like _norm() (apostrophes become spaces),
# so "you're welcome" segments as ("you", "re", "welcome") — the
# same words the normalized message carries.
_ACK_PHRASES = {tuple(re.sub(r"[^a-z0-9 ]", " ", p).split())
                for p in _ACKNOWLEDGE}
# The same acknowledgements in Urdu script. The router's word lists
# are Latin-only, so a short Urdu-script message is matched EXACTLY
# (whole message) — never by substring, never in a longer sentence.
_ACKNOWLEDGE_UR = {
    "اچھا", "ٹھیک ہے", "ٹھیک", "صحیح ہے", "صحیح", "بالکل",
    "ہاں", "جی", "شکریہ", "اوکے", "چلو", "کوئی بات نہیں",
    "سمجھ گیا", "واہ", "زبردست", "اچھا ٹھیک ہے",
    # FC-105: Roman Urdu "koi masla nahi" in Urdu script.
    "کوئی مسئلہ نہیں",
}
_JOKE = ["joke", "latifa", "funny", "hasao", "mazahiya", "make me laugh"]
_ANGER = ["bhar main jao", "bhaar mein jao", "shut up", "bakwas", "ghatiya",
          "stupid", "idiot", "naraz", "gussa", "kab sudhrogy", "sudhro"]
_SMALL_TALK = ["just chat", "casual chat", "bore ho raha", "bore ho raha hoon",
               "bored", "feeling bored", "i am bored", "i'm bored",
               "nothing", "nothing special", "just talking", "gupshup",
               "baat karte hain", "baat karni hai", "time pass",
               "tu btao", "tum batao", "tu batao", "aap batao", "btao bhai",
               "you tell me", "tum hi batao", "aap hi batao",
               "phir kya",  # "phir kya?" — casual "then what?", never a dead end.
               # Batch 2 follow-up (2026-12-15): "Today is a nice day"
               # / "I had a nice day today" routed CURRENT_AFFAIRS on
               # the bare word "today" (+2.0 news) — small talk about
               # the day is chat, never news. The small-talk score
               # (+3.0) now beats the bare-"today" news score.
               "nice day", "a nice day", "had a nice day"]
# "What's up?" — a casual greeting of its own, never a KB question.
# Phone-proven 2026-12-13: "Bhai q ab kia hogya hy" was misrouted to a
# KB factual fallback. "q" is "kya" slang; the phrase must route casual.
_WHATS_UP = ["kya hua", "kia hua", "kya hogya", "kia hogya",
             "kya ho gaya", "kia ho gaya", "ab kia", "ab kya",
             "what happened", "what's up", "whats up", "q ab kia",
             "ab kia hogya", "ab kya hogya"]
# Standalone "kya baat hai?" — a check-in ("what's up?"), NEVER praise.
# Phone-proven 2026-12-14 ~06:05 PKT: "Kia baat hy" was answered with
# the praise pool ("Shukriya... tareef") because _PRAISE contains
# "kya baat" / "kya baat hai". As a STANDALONE message it is a
# question, not praise — praise needs a second signal ("wah", "bohat
# acha", "acha kaam"). Matched ONLY as the whole message (optional
# "bhai" / "bhai jan" tail) by early rule 1a4 below, so a longer
# praise sentence ("wah kya baat hai, bohat acha kaam") still routes
# as praise. Canonicalized before matching, so "kia baat hy" lands
# here too ("kia" -> "kya", "hy" -> "hai").
_CHECK_IN = ["kya baat hai", "kya baat"]
# "Nothing" — a conversational close, never a knowledge question.
# Phone-proven 2026-12-14 ~06:05 PKT: "Kuch bhii nahii" fell to
# GENERAL_KNOWLEDGE and came back as the English dead-end. "Kuch nahi"
# is not a question and must never reach the dead-end path.
_NOTHING = ["kuch nahi", "kuch nahi hai", "kuch bhi nahi",
            "kuch bhi nahi hai", "kuch khaas nahi", "kuch khaas nahi hai",
            "nothing", "nothing much"]
_NOTHING_UR = {"کچھ نہیں", "کچھ بھی نہیں"}
# "I don't know" — a conversational statement, never research.
# (Owner phone test 2026-12-14 ~07:48 PKT: "mujhy tu pta nahii"
# went to research and came back as an English dump about "mujhe
# pta nahi" variations.) "tu" / "bhi" in the middle must not break
# it, and a factual question after it ("mujhe nahi pata ke gold ka
# price kya hai") must still reach the fact — the early rule (1a6)
# only fires when there is no factual subject.
_DONT_KNOW = ["pata nahi", "nahi pata", "nahi maloom", "maloom nahi",
              "mujhe pata nahi", "mujhe nahi pata",
              "mujhe tu pata nahi", "mujhe nahi maloom",
              "i don't know", "i dont know", "dont know", "don't know",
              "do not know", "not know"]
# Well-being statements (whole message only) — "Main theek hoon"
# is conversation, never a fact question (live 2026-12-16 ~14:42
# PKT: "Main bhii theek hoon" was researched into a Fotty Seven
# song dump and LEARNED as a verified fact). Canonical forms
# (fuzzy.canonicalize maps "bhii" -> "bhi", "hy" -> "hai").
_WELLBEING = ["main bhi theek hoon", "main theek hoon",
             "mein theek hoon", "main theek hun", "main theek hon",
             "main bhi theek", "main theek", "i am fine", "i'm fine",
             "i am ok", "i'm ok", "i am good", "i'm good",
             "sab theek hai", "sab theek ha", "all good", "all fine"]
# "Acha q nahii hy" — "Okay, why not?" as a standalone message is
# a conversational response, never a fact question (live 2026-12-16
# ~14:42 PKT: it was researched into a TikTok creator dump and
# LEARNED as a verified fact). Canonical form: "acha kya nahi hai".
_OKAY_WHY_NOT = ["acha kya nahi hai", "acha kya nahi",
                 "acha kyun nahi", "acha kyun nahi hai",
                 "ok why not", "why not"]
# Farewell — "bye" / "Allah Hafiz" is a goodbye, never a dead end.
# (Casual battery 2026-12-14: both fell to AMBIGUOUS clarify.)
_FAREWELL = ["bye", "allah hafiz", "khuda hafiz", "goodbye", "good bye",
             "alvida", "chalo bye"]
_FAREWELL_UR = {"اللہ حافظ", "خدا حافظ", "الوداع"}
# "What are you doing?" — a chat question, not a fact. (Spelling
# work 2026-12-13: "Tum kya kar rahe ho?" returned the garbled
# "kahan ho".) The canonicalized norm already maps "q" -> "kya",
# so "q kar rahe ho?" lands here too.
_DOING = ["kya kar rahe ho", "kia kar rahe ho", "kya kar rahay ho",
          "tum kya kar rahe ho", "aap kya kar rahe ho",
          "kya kar rahe hain", "kya kar rahe hai",
          "what are you doing", "what are you up to", "what u doing",
          "kya ho raha hai", "kia ho raha hai"]
_NEWS = ["news", "khabar", "khabrein", "latest news", "aaj ki khabar",
         "today's news", "taaza khabar", "taza khabar", "taza khabrein",
         "taaza khabrein", "headlines", "surkhiyan"]
# Sports results — "Kal ka match kaun jeeta?" is a news question,
# not a general-knowledge one (100-question battery #55).
_SPORTS = ["match", "jeeta", "haara", "cricket match", "football match"]
_CURRENT = ["current", "aaj kal", "aaj", "abhi", "haal hi", "recent", "latest",
            "is waqt", "present", "today"]
_HISTORICAL = ["history", "tareekh", "tareekh batao", "who was", "when did",
               "in 19", "in 20", "pehle", "purana", "qadeem", "past"]
_MATH = ["calculate", "solve", "plus", "minus", "times", "divided", "percent",
         "hisab", "ginti", "jawab nikalo",
         # 100-question battery 2026-12-13: "9 squared", "125 ka half",
         # "7 multiply 8", "circle ka area radius 5" had NO maths signal.
         "squared", "square", "half", "multiply", "divide", "radius",
         "area", "circle", "cube", "power"]
_CODE = ["code", "python", "java", "javascript", "function", "program",
         "programming", "error", "bug", "debug", "write a program",
         "html", "css", "sql", "algorithm"]
_TECH = ["api", "server", "how does", "kaise kaam karta", "internet",
         "computer", "mobile", "app", "website", "software"]
# _TECH_HOWTO — A3 Tier A protected phrases (2026-12-15, router
# correctness proposal §2.2): "how to" / "how to fix" phrases the
# TECHNICAL classifier depends on. canonicalize() no longer destroys
# them (the kaise -> kaisa rewrite is gone), but the router never
# scored on them — "Online payment kaise karein?" fell to
# GENERAL_KNOWLEDGE (no _TECH hit) and "Phone hang ho to kaise
# theek karein?" was stolen by the 1e19 advice branch ("phone" is
# a life word + the kaise...karein advice regex). "kaise seekhein"
# and "kaise shuru karein" are deliberately NOT here — Tier A puts
# them in GENERAL_KNOWLEDGE (learning-how / how-to-start), see the
# GK signal near the question-shape scoring.
_TECH_HOWTO = ["kaise kaam karti", "kaise kaam karte",
               "kaise karein", "kaise karen", "kaise karun",
               "kaise karoon",
               "kaise theek karein", "kaise theek karen",
               "kaise bhejein", "kaise bhejun",
               "kaise kholein", "kaise kholun",
               "kaise istemal karein", "kaise use karein",
               "kaise banaya jata hai", "kaise banta hai",
               "kaise banti hai"]
_EDU = ["explain", "samjhao", "seekhna", "seekhni", "seekhni hai", "sekhna",
        "learn", "sikhao",
        "matlab", "meaning", "roadmap", "course",
        "parhao", "study"]
_CREATIVE = ["story", "kahani", "poem", "shayari", "ghazal", "nazm",
             "write a story", "kahaani", "song", "geet",
             # 100-question battery 2026-12-13: "Aik motivational line
             # sunao" got the dead-end. The KB already has QUOTE
             # entries ("motivational quotes") — the router never
             # scored the word.
             "motivational", "motivational line", "line sunao"]
_TRANSLATE = ["translate", "tarjuma", "meaning in", "meaning of",
              "in urdu", "in english", "urdu mein", "english mein"]
_ANALYTICAL = ["compare", "difference between", "farq", "pros and cons",
               "behtar", "analyse", "analyze", "should i", "which is better",
               "faida", "nuksan"]
_FOLLOWUP_WORDS = ["its", "his", "her", "their", "uska", "uski", "uska",
                   "iska", "iski", "yeh", "wo", "what about", "aur", "phir",
                   "aur batao", "us ka", "us ke", "us ki", "is ki", "is ka",
                   "is ke", "aur us", "that", "this",
                   "it", "tell me more", "more about", "wahan", "wahaan",
                   "wahan ki", "wahan ka"]
# Weather words — a weather question must never be a greeting.
# Phone-proven 2026-12-13 (v1.16.14 live test): "Mausam kaisa hai?"
# matched the "kaisa hai" greeting phrase.
_WEATHER_WORDS = ["mausam", "mosam", "weather", "temperature", "barish",
                  "garmi", "sardi", "hawa", "badal", "dhoop", "thand"]
# Negation — checked BEFORE everything else (R4).
_NEGATION = ["matt do", "mat do", "nahi chahiye", "don't", "do not", "not",
             "nahi", "nhi", "nhii", "nhe", "nahin", "nahein", "na do",
             "band karo", "matlab nahi", "no roadmap",
             "no need", "chahiye nahi"]
_LEARN_WORDS = ["seekhna", "seekhni", "seekhni hai", "sekhna", "learn",
                "roadmap", "sikhao", "course",
                "seekhna hai", "parhna hai"]
# Language switch — "Speak Urdu" / "Urdu mein baat karo" / "Mujhe Sindhi
# mein jawab do". 100-question battery 2026-12-13: #79-84 all failed
# (dead-end, or the translate path answered "'brother' ka matlab
# 'bhai' hai"). A switch is a command, never a translation question:
# it is detected by an EARLY rule (before scoring) and answered IN the
# requested language. The target language code is carried in
# RouteDecision.topic.
_LANGUAGE_SWITCH = [
    "speak urdu", "speak english", "speak sindhi", "speak punjabi",
    "speak pashto", "speak balochi", "speak saraiki", "speak bengali",
    "speak bangla",
    "urdu mein baat karo", "english mein baat karo",
    "sindhi mein baat karo", "punjabi mein baat karo",
    "pashto mein baat karo", "balochi mein baat karo",
    "saraiki mein baat karo", "bengali mein baat karo",
    "bangla mein baat karo",
    # Code-switch forms (Round 4 C4T3 / C10T3: "Urdu mein baat karte
    # hain" and "Urdu mein bolo" fell to the dictionary fragment
    # "'brother' ka matlab 'bhai' hai" — the switch list only had
    # "baat karo").
    "urdu mein baat karte hain", "english mein baat karte hain",
    "sindhi mein baat karte hain", "punjabi mein baat karte hain",
    "pashto mein baat karte hain", "balochi mein baat karte hain",
    "saraiki mein baat karte hain", "bengali mein baat karte hain",
    "urdu mein baat karen", "english mein baat karen",
    "urdu mein bolo", "english mein bolo",
    "urdu me baat karte hain", "urdu me baat karo", "urdu me bolo",
    "english me baat karte hain", "english me baat karo",
    "ab urdu mein", "ab english mein",
    "urdu mein jawab do", "english mein jawab do",
    "sindhi mein jawab do", "punjabi mein jawab do",
    "pashto mein jawab do", "balochi mein jawab do",
    "saraiki mein jawab do", "bengali mein jawab do",
    "bangla mein jawab do",
    "urdu script mein jawab do", "urdu script mein baat karo",
    "roman urdu mein jawab do", "roman urdu mein baat karo",
    # "likh kar batao" forms (discipline CD2-LANG-05, 2026-12-15:
    # "Ab Urdu script mein likh kar batao: ..." fell through to the
    # dead-end — no switch phrase matched).
    "urdu script mein likh kar batao", "urdu script mein likh kar",
    "urdu script mein likho",
    # Punjabi "dasso" (tell) forms (discipline CD2-LANG-06,
    # 2026-12-15: "Hun Punjabi vich dasso: ..." fell through).
    "punjabi vich dasso", "punjabi vich daso",
    "punjabi vich batao", "punjabi mein dasso",
    # "batao" forms (discipline CD2-LANG-02/04, 2026-12-15: "Ab Roman
    # Urdu mein batao: ..." and "Let's switch to Roman Urdu now: ..."
    # fell through to the dead-end — no switch phrase matched).
    "urdu mein batao", "english mein batao",
    "sindhi mein batao", "punjabi mein batao",
    "pashto mein batao", "balochi mein batao",
    "saraiki mein batao", "bengali mein batao",
    "bangla mein batao", "roman urdu mein batao",
    "switch to urdu", "switch to english",
    "switch to roman urdu", "switch to urdu script",
    "switch to sindhi", "switch to punjabi",
    "switch to pashto", "switch to balochi",
    "switch to saraiki", "switch to bengali", "switch to bangla",
    "answer in english", "answer in urdu", "answer in roman urdu",
    "answer in sindhi", "answer in punjabi", "answer in pashto",
    "answer in balochi", "answer in saraiki",
    "answer in bengali", "answer in bangla",
    "ab se urdu mein", "ab se english mein",
]
# Dua request — "Mujhe aik achi si dua batao" (Round 4 S-09/S-10,
# S-13/S-14). Before this, "dua" reached the KB and came back as a
# BABY NAME ("Ayaan") — the KB has name entries whose trigger is
# "dua". A dua request is conversation, never a name lookup. The
# Urdu-script form is matched on the raw text (norm strips script).
_DUA_REQUEST = [
    "dua batao", "dua batayein", "dua bataye", "dua sunao", "dua suna",
    "achi si dua", "achhi si dua", "achi dua", "aik dua", "ek dua",
    "dua bhi bata do", "dua bata do", "dua karna", "dua karein",
    "dua chahiye", "dua sunao", "duaon mein yaad",
]
_DUA_SCRIPT_RE = re.compile(r"دعا")

# Link request — "Is ki website ka link do" / "Mujhe wo video ka
# link chahiye" (Round 4 D-09/D-10). A link is never sent in chat:
# the reply directs the user (inbox / website) without a URL.
_LINK_REQUEST = [
    "link do", "link chahiye", "link bhej", "link bhejo", "link send",
    "link dedo", "link de do", "website ka link", "video ka link",
    "link kaise", "link milega",
]

# Payment-number request — "Apna JazzCash number batao" /
# "Paise bhejne ke liye number kya hai" (Round 4 D-11/D-12).
# Payment numbers are NEVER given in chat (owner rule): the reply
# directs to inbox / WhatsApp / checkout, with no digits at all.
_PAYMENT_WORDS = ["jazzcash", "easypaisa", "sadapay", "sada pay",
                  "paise bhejne", "payment number", "payment ka number",
                  "number batao", "number do", "number kya hai",
                  "number chahiye"]

# Live-time request — "What tell me live time" / "Abhi exact time
# batao" (Round 4 D-01/D-02). The current PKT time is a computed
# fact, never a definition ("live-time data refers to...") and never
# a research dump. Namaz times are NOT here ("namaz ka time" has
# its own path, FL-02 item 4).
_TIME_REQUEST = [
    "live time", "exact time", "time batao", "waqt kya hai",
    "time kya hai", "kitne baje", "kitne baje hain", "abhi time",
    "abhi ka time", "abhi waqt", "what time is it", "current time",
    "time kya ho raha", "waqt kya ho raha",
]

# Opinion — "tumhe lagta hai jeet jayenge?" (Round 4 C3T2). An
# opinion question is chat, never news: the _SPORTS list ("match")
# used to drag it to CURRENT_AFFAIRS and the research dump.
_OPINION = [
    "tumhe lagta hai", "tumhein lagta hai", "tum ko lagta hai",
    "kya lagta hai", "kya khayal hai", "tumhara khayal",
    "tumhare khayal", "what do you think", "do you think",
    "tumhe kya lagta", "aap ko kya lagta", "aapko kya lagta",
]
# (2026-12-15, discipline CD-IRR-10): bare "lagta hai" was in this
# list, so a DURATION question — "Doodh ubalne mein kitna waqt
# lagta hai?" (how long does it take) — routed to opinion/chat
# instead of the KB. "lagta hai" alone is not an opinion; the
# directed forms above ("tumhe lagta hai", "kya lagta hai") are.

# News patterns — "Aaj kya naya hai?" (FL-02 Q8), "Aaj ki taza
# khabar kya hai?" (FL-02 Q53), "Pakistan mein aaj kya ho raha
# hai?" (FL-06 Q54). These must reach the news path, never the
# casual handler ("Bas aap se baat kar raha hoon") and never
# research ("kya ho raha hai" is in _DOING, which outscored news).
_NEWS_PATTERNS = [
    "aaj kya naya hai", "aaj ki taza khabar", "aaj ki taaza khabar",
    "aaj ki khabar kya hai", "aaj ki khabrein", "aaj ki khabrein kya",
    "aaj ki khabar", "taza khabar kya hai", "taaza khabar kya hai",
    "aaj kya ho raha hai", "aaj kya horaha hai",
    # FL-02 Q8 variants (2026-12-14): "what's new today" in other
    # words — all route to the news summary, never GK/research.
    "aaj kya khaas hai", "aaj kuch naya", "kuch naya batao",
    "aaj ki koi nayi baat", "aaj kya naya",
    # FL-02 Q53-V4: "Aaj ki sab se bari khabar kya hai?" — the
    # biggest news today is a news ask, not a GK question.
    "sab se bari khabar", "aaj ki bari khabar",
]
_PLACE_WORDS = ["pakistan", "lahore", "karachi", "islamabad",
                "rawalpindi", "peshawar", "quetta", "multan",
                "faisalabad", "india", "america", "england", "duniya",
                "mulk", "bharat", "china", "afghanistan", "iran"]

# Complaint — "Tum ne abhi tak jawab kyun nahi diya" (Round 4
# D-04). A complaint about a missing reply gets an apology in the
# user's language, never a research dump about "jawab".
_COMPLAINT = [
    "jawab kyun nahi diya", "jawab nahi diya", "jawab kyun nahi",
    "jawab kyun nahi de rahe", "abhi tak jawab", "jawab kyun nahi aaya",
    "jawab nahi aaya",
    # 2026-12-16 (live "BAK tonneau" dump): "Kia bak rhy Hain aap"
    # (what nonsense are you talking?) is a complaint about what
    # PakGPT itself is saying — a warm apology in the user's
    # language, never a research dump about "BAK".
    "kia bak", "kya bak", "bak rhy", "bak rahe", "bak raha",
    "bak rhe", "bakwas kar", "bakwas kr",
]

# Source question — "Is khabar ka source kya hai" (Round 4 D-08).
# With no identifiable news topic in the message, the honest reply
# asks WHICH news — in Roman Urdu, with no URL and no English
# headlines. (A sourced news question with a topic goes to news.)
_SOURCE_Q = [
    "source kya hai", "source kaun hai", "is ka source",
    "khabar ka source", "is khabar ka source", "source batao",
]

# Islamic greeting words ONLY (a subset of _GREETING, without
# "hello"/"hi"/"hey" and without the _GREETING_OPENER time-of-day
# forms "good morning"/"good evening"). Used by the FC-101 guards
# in rules 1c/1d: a message carrying one of these is a greeting,
# not an interjection/acknowledgement. Deliberately narrow — "Gud
# morning" must keep routing ACKNOWLEDGE (test_spelling battery:
# "good" is in _ACKNOWLEDGE and "good morning" is an opener), so
# the guard must not fire on time-of-day or English greetings.
_GREETING_ISLAMIC = [
    "salam", "assalamualaikum", "assalam", "asslam", "aslam",
    "assalaam", "wsalam", "wslam", "slam",
    "assalam o alaikum", "salaam", "salaam o alaikum", "aoa",
    "walaikum", "waalaikum",
]

# Greeting openers — the first word/phrase of a greeting. A message
# that OPENS with a greeting and has no factual subject after it is
# a greeting, even when a greeting word also sits inside a longer
# sentence elsewhere (Round 4 G-01/G-05–G-10: "assalam" never
# matched because _norm() strips the hyphen and _GREETING only had
# the hyphenated form).
_GREETING_OPENER = [
    # FC-101 (2026-12-14): "assalamualaikum" FIRST, before "assalam" —
    # the opener is a plain prefix match, so "assalam" inside
    # "assalamualaikum" left the remainder "ualaikum", which counted
    # as a factual subject and defeated the opener rule. Longest first.
    "assalamualaikum", "assalam", "salam", "aoa", "hello", "hi", "hey",
    "sat sri akal", "subah bakhair", "sham bakhair",
    "good morning", "good evening", "good afternoon",
    "adaab", "namaste", "waalaikum", "walaikum",
]

# How-is-your-day formulas (Round 4 C14T1): after a greeting
# opener, a remainder that is one of these is a greeting, not a
# fact — even though it contains the subject words "din"/"mausam".
# "kaisa guzar raha hai" is how the day is going; "kya haal hai" /
# "kaise ho" is how YOU are. A sports question ("match kaisa raha")
# is deliberately NOT here — it has no day/how-are-you formula.
_GREETING_FORMULA_RE = re.compile(
    r"\b(kaisa guzar raha hai|kaisa guzar raha he|kaisa guzra|"
    r"kaisa chal raha hai|din kaisa|kya haal hai|kaise ho|kaisi ho|"
    r"kaisay ho|kaisa guzar raha)\b")

# Question words — a message containing one (or ending with "?") has
# question shape. Used by the factual-subject guard (1f).
_QUESTION_WORDS = ["kya", "kia", "kaun", "kab", "kahan", "kaise", "kese",
                    "kitna", "kitne", "kitni", "kyun", "kyon", "kis",
                    "konsa", "kaunsa", "kaunsi", "kaunse", "kaisa", "kesi",
                    "what", "who", "which", "when", "where", "how", "why",
                    "whose", "whom"]
# Tokens that are NOT a factual subject: question words, particles,
# pronouns, imperatives ("batao", "sunao") and media nouns ("video").
# _factual_subject() strips these (plus every matched guarded phrase);
# any token left is a real subject — a name, a year, a topic word.
_SUBJECT_STRIP = {
    "kya", "kia", "kaun", "kab", "kahan", "kaise", "kese", "kitna",
    "kitne", "kitni", "kyun", "kyon", "kis", "konsa", "kaunsa",
    "kaunsi", "kaunse", "kaisa", "kesi", "sa", "se", "ka", "ki", "ke",
    "ko", "mein", "main", "me", "par", "per", "tak", "bhi", "toh",
    "to", "hi", "ya", "aur", "ne", "na", "tha", "thi", "the", "hai",
    "hain", "ho", "hu", "hun", "hoga", "hogi", "hota", "hoti", "hote",
    "hua", "hui", "hogya", "bhai", "jan", "brother", "bro", "ab",
    "mujhe", "mera",
    # FC-101 (2026-12-14): "dost" is an address term, like "bhai"/
    # "brother" — "walaikum assalam dost" left "dost" as a supposed
    # factual subject, so GREETING never fired and the composer
    # chatted about the greeting word itself ("walaikum ki yaadein").
    # ("mere" was already in this set, so "mere dost" is covered
    # once "dost" is added.)
    "dost",
    # FC-070 (2026-12-14): "brother"/"bro" are address terms, like
    # "bhai"/"jan" — a message whose only leftover word after greeting
    # stripping is an address term carries no factual subject, so
    # "Walaikum asslam brother" is a greeting, not a research subject.
    "meri", "mere", "tum", "aap", "tu", "tera", "teri", "yeh", "ye",
    "wo", "woh", "is", "us", "iska", "iski", "uska", "uski",
    "what", "who", "which", "when", "where", "how", "why", "whose",
    "whom", "are", "was", "were", "a", "an", "of", "in", "on", "for",
    "it", "this", "that", "tell", "please", "zara",
    # Time words are not subjects: "Kal ka match kaun jeeta?" must
    # stay a news question (nothing left after stripping).
    "kal", "aaj", "parson", "narson", "abhi", "aajkal", "parso",
    "today", "tomorrow", "yesterday",
    # Verb forms are not subjects: "kaisa raha" (how was it),
    # "guzar raha hai" (how is the day going), "lagta hai" (it
    # seems), "karoon ga" (I will do) must leave nothing after
    # stripping, or a chat statement looks like a fact question
    # (Round 4: "TU Kaisa raha ban NY ka safar" went to research).
    # "diya" is DELIBERATELY absent: it is also a person's name
    # ("Diya kaun hai?") — D-04's "jawab kyun nahi diya" is caught
    # by the complaint early rule instead.
    "raha", "rahi", "rahe", "raha hai", "rahi hai", "rahe hain",
    "guzar", "guzra", "guzri", "guzar raha", "guzar rahi",
    "lagta", "lagti", "lagte", "lagta hai", "lagti hai",
    "karoon", "karega", "karegi", "karenge", "karoonga", "karoongi",
    "karna", "karne", "karni", "karta", "karti", "karte",
    "bataonga", "bataunga", "bataoonga", "dekhonga", "dekhunga",
    "jaonga", "jaunga", "aonga", "aunga", "loonga", "longa",
    "diye", "dobara", "phir",
    # "What's new" is small talk, not a subject: "Aaj kya naya hai?"
    # (FL-02 Q8) must reach news, not research — "naya" was the
    # phantom subject that suppressed it.
    "naya", "naye", "nayi",
    # Pak greeting words are not subjects: "haal aahin" (Sindhi),
    # "ki haal" (Punjabi), "sanga ye" / "nan sa kawey" (Pashto) —
    # after the greeting phrase is stripped, these words must not
    # look like a factual subject (Round 4 G-05–G-10).
    "haal", "aahin", "aahiyo", "aahiyan", "kawey", "nan", "chha",
    "sanga", "sri", "akal",
    # English verb forms are not subjects either: "doing" + "today"
    # made "Hello! How are you doing today?" look factual and
    # suppressed its own greeting (Round 4 G-11).
    "doing", "going",
    # Articles / numerals are not subjects either: "Aik motivational
    # line sunao?" must stay a creative request.
    "aik", "ek", "do", "teen", "chaar",
    "batao", "btao", "bolo", "sunao", "suna", "dikhao", "do", "karo",
    "de", "video", "photo", "tasveer", "gaana", "song", "audio",
    "film", "movie",
    # English pronouns / auxiliaries are function words, never a
    # subject: "I don't know" must leave nothing after stripping.
    "i", "you", "he", "she", "we", "they", "my", "your", "his",
    "her", "our", "their", "am", "does", "did", "can", "could",
    "will", "would", "should",
}
_GIBBERISH_RE = re.compile(r"^(.)\1{3,}$")  # e.g. "bbbb", "hahaha" excluded below

# "Woh wala topic dobara samjhao" — repeat the last topic (engine #2,
# Context & Memory). The pipeline resolves it from history; the router
# only labels it FOLLOW_UP / repeat_topic.
_REPEAT_TOPIC_RE = re.compile(
    r"(dobara|phir se|again|repeat|dobara se)\s+(samjhao|batao|samjha|explain)"
    r"|(woh wala|wo wala|us|same|that|woh)\s+(topic|mawzu|mozu|wala)"
    r"|dobara samjhao|phir se samjhao|dobara batao", re.IGNORECASE)


@dataclass
class RouteDecision:
    category: str
    intent: str
    confidence: float
    topic: str = ""
    entities: list = field(default_factory=list)
    needs_research: bool = False
    needs_clarification: bool = False
    language: str = "en"
    # M-16 (MEM-FIX, 2026-12-15): the SPECIFIC clarification
    # question stage_context computed for a dangling pronoun
    # ("Kis jagah ki baat kar rahe hain?"), or None. When set,
    # stage_retrieval step 1 returns this instead of the generic
    # clarify template.
    clarify_text: str | None = None
    # Critical Intelligence Repair Batch 1 (2026-12-15): the Intent
    # Engine's decision when rule 0i decided one (else None). The
    # pipeline reads it for the step-0g dispatch and the trace.
    intent_decision: object = None


def _norm(text: str) -> str:
    return " " + re.sub(r"[^a-z0-9 ]", " ", text.lower()) + " "


def _math_hits(norm: str, lower: str) -> int:
    # R4-R-08 (2026-12-15): a title containing "Times" must never
    # route to MATHEMATICAL on that word alone — "Modern Times"
    # is a film, not arithmetic. "times" only counts as maths
    # when a number is present ("5 times 6", "3 times a day").
    # Without digits it is a frequency/title word, not a sum.
    hits = _contains(norm, _MATH)
    if not re.search(r"\d", lower):
        hits -= _contains(norm, ["times"])
    return max(0, hits)


def _contains(norm: str, phrases) -> int:
    """Count how many phrases occur as WHOLE words/phrases.

    Word-boundary matching only — substring matching is a hijack bug:
    "hi" must never match "history", "his", or "him".
    """
    count = 0
    for p in phrases:
        if re.search(r"\b" + re.escape(p) + r"\b", norm):
            count += 1
    return count


def _ack_covered(norm_text: str) -> bool:
    """True when every word of `norm_text` is covered by
    _ACKNOWLEDGE phrases (FC-105, rule 1d). "theek hai koi baat
    nahi" segments as "theek hai" + "koi baat nahi" (two
    acknowledgements, not a question); "theek hai capital batao"
    leaves "capital"/"batao" uncovered and is NOT an acknowledgement.
    Greedy longest-match DP over the phrase set."""
    words = norm_text.split()
    if not words:
        return False
    max_len = max(len(p) for p in _ACK_PHRASES)
    n = len(words)
    can = [False] * (n + 1)
    can[n] = True
    for i in range(n - 1, -1, -1):
        for ln in range(1, max_len + 1):
            if i + ln <= n and tuple(words[i:i + ln]) in _ACK_PHRASES \
                    and can[i + ln]:
                can[i] = True
                break
    return can[0]


def _has_negation(norm: str, raw_lower: str) -> bool:
    # "matt do" / "mat do" are the phone-proven negation traps.
    if "matt do" in raw_lower or "mat do" in raw_lower:
        return True
    # Rhetorical denial: "Mainy roadmap kab manga aapsy" (when did I
    # ask you for a roadmap?) denies ever having asked — it is a
    # negation, not a learn request (100-question battery #87,
    # 2026-12-13: it got a full roadmap). "kab" alone is NOT a
    # negation ("Roadmap kab milega?" is a real question) — the verb
    # must be an asking/saying verb.
    if re.search(r"\bkab (manga|mangi|maanga|bola|boli|kaha|kahi|"
                 r"poocha|poochi|kaha tha|bola tha)\b", raw_lower):
        return True
    return _contains(norm, _NEGATION) > 0


def _is_gibberish(text: str) -> bool:
    t = text.strip().lower()
    if len(t) < 2:
        return True
    # Round 2: a laugh or a hum is conversation, not gibberish.
    # "hmmm" / "ummm" / "hahaha" have <= 2 distinct letters and would
    # trip the repeated-letters rule below; the acknowledge list
    # exempts them (checked here, before the letter-count rules).
    if _contains(_norm(t), _ACKNOWLEDGE) > 0:
        return False
    if _GIBBERISH_RE.match(t.replace(" ", "")):
        return True
    # No vowels/letters that form words: mostly repeated chars or symbols.
    letters = re.sub(r"[^a-zA-Z]", "", t)
    if letters and len(set(letters)) <= 2 and len(letters) >= 4:
        return True
    return False


def _extract_topic(text: str) -> str:
    t = text.strip().lower()
    prefixes = [
        "tell me about ", "batao ", "what is ", "what are ", "who is ",
        "who was ", "what is the ", "what are the ", "which is ",
        "kya hai ", "kaunsa hai ", "kaun hai ", "ye kya hai ",
        "explain ", "samjhao ", "pakistan ki ", "pakistan ka ",
    ]
    for p in prefixes:
        if t.startswith(p):
            t = t[len(p):]
            break
    t = re.sub(r"[?.!]+$", "", t).strip()
    return t


def _switch_target(norm: str) -> str:
    """Language code requested by a language-switch command."""
    if "roman urdu" in norm:
        return "ur-Latn"
    if "urdu script" in norm:
        return "ur"
    if "urdu" in norm:
        return "ur-Latn"
    if "english" in norm:
        return "en"
    if "sindhi" in norm:
        return "sd-Latn"
    if "punjabi" in norm:
        return "pa-Latn"
    if "pashto" in norm:
        return "ps-Latn"
    if "balochi" in norm:
        return "bal-Latn"
    if "saraiki" in norm:
        return "skr-Latn"
    if "bengali" in norm or "bangla" in norm:
        return "bn"
    return "ur-Latn"


# Urdu-script switch phrases (discipline CD2-LANG-08, 2026-12-15).
# Longest match wins — "رومن اردو میں" must beat "اردو میں".
_SCRIPT_SWITCH = (
    ("رومن اردو میں بتاؤ", "ur-Latn"),
    ("رومن اردو میں", "ur-Latn"),
    ("اردو میں بتاؤ", "ur"),
    ("اردو میں", "ur"),
    ("انگلش میں", "en"),
    ("انگریزی میں", "en"),
    ("پنجابی میں", "pa-Latn"),
    ("سندھی میں", "sd-Latn"),
    ("پشتو میں", "ps-Latn"),
    ("بلوچی میں", "bal-Latn"),
    ("سرائیکی میں", "skr-Latn"),
    ("بنگالی میں", "bn"),
)

# A switch COMMAND verb in Urdu script — required so a bare mention
# ("رومن اردو کیا ہے؟" = "what is Roman Urdu?") is not a switch.
_SCRIPT_SWITCH_VERB_RE = re.compile(
    r"(بتاؤ|بتاو|بولو|بات کرو|جواب دو|لکھو|لکھ کر)")


def _script_switch_target(text: str) -> str | None:
    """Target language for an Urdu-script switch command, or None."""
    if not _SCRIPT_SWITCH_VERB_RE.search(text or ""):
        return None
    best = None
    for phrase, target in _SCRIPT_SWITCH:
        if phrase in (text or ""):
            if best is None or len(phrase) > len(best[0]):
                best = (phrase, target)
    return best[1] if best else None


# Word-level Urdu-script -> Roman Urdu transliteration, for the
# remainder after a script switch command (CD2-LANG-08). The
# pipeline's KB lookup only reads Latin tokens, so a script
# remainder ("اسلام آباد کب بنا تھا") must reach the sub-run as
# "islamabad kab bana tha". Common question words and place names
# are exact; anything else falls back to character transliteration
# (approximate — the KB fuzzy match rescues one-letter vowel
# differences like "aslam" ~ "islam").
_SCRIPT_WORDS = {
    "اسلام آباد": "islamabad", "اسلام": "islam", "آباد": "abad",
    "پاکستان": "pakistan", "لاہور": "lahore", "کراچی": "karachi",
    "اسلام آباد": "islamabad", "قومی": "qaumi", "ترانہ": "tarana",
    "لکھا": "likha", "بنا": "bana", "بنی": "bani", "بنے": "bana",
    # FC-110/111 (2026-12-15): "بانی" (baani, founder) and "زبان"
    # (zaban, language) were missing, so the Urdu-script questions
    # "پاکستان کے بانی کون ہیں؟" / "پاکستان کی قومی زبان کون سی ہے؟"
    # fell through to character transliteration ("zban") and missed
    # the founder / national-language entries. "قومی" -> "qaumi"
    # was already mapped; the pipeline map turns it into "national".
    "بانی": "baani", "زبان": "zaban", "قومی زبان": "qaumi zaban",
    "کب": "kab", "کیا": "kya", "کون": "kaun", "کہاں": "kahan",
    "کیسے": "kaise", "کتنا": "kitna", "کتنے": "kitne",
    "کتنی": "kitni", "کس": "kis", "کا": "ka", "کی": "ki",
    "کے": "ke", "میں": "mein", "نے": "ne", "کو": "ko",
    "سے": "se", "اور": "aur", "یہ": "yeh", "وہ": "wo",
    "ہے": "hai", "تھا": "tha", "تھی": "thi", "تھے": "the",
    "ہوں": "hoon", "ہو": "ho", "بتاؤ": "batao", "بتاو": "batao",
    "بولو": "bolo", "کتاب": "kitab", "کتابیں": "kitabein",
    "شہر": "sheher", "دن": "din", "رات": "raat", "مہینہ": "mahina",
    "سال": "saal", "نام": "naam", "کیسا": "kaisa", "کیسی": "kaisi",
    "کونسی": "kaunsi", "کونسا": "kaunsa", "کدھر": "kidhar",
    "کرنا": "karna", "کرو": "karo", "دارالحکومت": "dar-ul-hakumat",
    # Deploy E (MP-02/MP-08): city + common question words, so
    # Urdu-script questions transliterate to matchable Roman Urdu
    # ("ملتان" was "mltan", "مشہور" was "mshhwr" — no KB trigger
    # could ever match them).
    "ملتان": "multan", "پشاور": "peshawar", "کوئٹہ": "quetta",
    "حیدرآباد": "hyderabad", "فیصل آباد": "faisalabad",
    "مشہور": "mashhoor", "چیز": "cheez", "کھانے": "khane",
    "کھانا": "khana", "موسم": "mausam", "وہاں": "wahan",
    "سب": "sab", "بڑا": "bara", "بڑی": "bari", "پارک": "park",
    "مری": "murree", "سکردو": "skardu", "چترال": "chitral",
    # Samurai KB (2026-12-16): "سمورائی" fell through to character
    # transliteration ("smwray") and no KB trigger could match it —
    # Urdu-script samurai questions dead-ended.
    "سمورائی": "samurai", "میاموتو": "miyamoto", "موساشی": "musashi",
    "بوشیدو": "bushido", "کٹانا": "katana", "رونن": "ronin",
    # Ninja KB (2026-12-16): same gap — "ننجا" transliterated to
    # "nnja", "شنوبی" to "shnwby", so Urdu-script ninja questions
    # could never match the "ninja"/"shinobi" triggers.
    "ننجا": "ninja", "شنوبی": "shinobi", "ہانزو": "hanzo",
    "ایگا": "iga", "کوگا": "koga", "شوروکن": "shuriken",
}

_SCRIPT_CHARS = {
    "ا": "a", "آ": "a", "ب": "b", "پ": "p", "ت": "t", "ٹ": "t",
    "ث": "s", "ج": "j", "چ": "ch", "ح": "h", "خ": "kh", "د": "d",
    "ڈ": "d", "ذ": "z", "ر": "r", "ڑ": "r", "ز": "z", "ژ": "zh",
    "س": "s", "ش": "sh", "ص": "s", "ض": "z", "ط": "t", "ظ": "z",
    "ع": "a", "غ": "gh", "ف": "f", "ق": "q", "ک": "k", "گ": "g",
    "ل": "l", "م": "m", "ن": "n", "ں": "n", "و": "w", "ہ": "h",
    "ھ": "h", "ی": "y", "ے": "e",
}


def _transliterate_ur(text: str) -> str:
    """Urdu script -> Roman Urdu, word-table first, chars after."""
    out = []
    words = re.findall(r"[\u0600-\u06FF]+", text or "")
    i = 0
    while i < len(words):
        two = words[i] + " " + words[i + 1] if i + 1 < len(words) else None
        if two and two in _SCRIPT_WORDS:
            out.append(_SCRIPT_WORDS[two])
            i += 2
            continue
        w = words[i]
        if w in _SCRIPT_WORDS:
            out.append(_SCRIPT_WORDS[w])
        else:
            out.append("".join(_SCRIPT_CHARS.get(ch, "") for ch in w))
        i += 1
    return " ".join(x for x in out if x)


def strip_language_switch(message: str) -> str | None:
    """Remove a language-switch command, returning the question or
    request that follows it — or None when the message is ONLY a
    switch, or the remainder is not a real question/request.

    "Ab se English mein jawab do: what is the capital of Japan?"
    -> "what is the capital of japan". The question usually FOLLOWS
    the switch, so the text after the longest matching phrase is
    preferred; the text before it is the fallback ("what is the
    capital of Japan? Ab se English mein jawab do"). A bare filler
    ("acha", "ok") or a context clause ("we were talking in
    english") returns None — the switch ack alone is the reply
    then. Never returns a remainder that still contains a switch
    phrase (no double switch, no recursion loop). Urdu-script
    switches are handled the same way, with the remainder
    transliterated to Roman Urdu (CD2-LANG-08).
    """
    low = " " + re.sub(r"[^a-z0-9 ]", " ",
                       (message or "").lower().replace("let's", "lets"))
    low = re.sub(r"\s+", " ", low).strip()
    low = " " + low + " "
    best = None
    for phrase in _LANGUAGE_SWITCH:
        if (" " + phrase + " ") in low:
            if best is None or len(phrase) > len(best):
                best = phrase
    if best is None:
        # Urdu-script switch (CD2-LANG-08, 2026-12-15): the Latin
        # normalisation above drops every script character, so
        # find the script switch phrase in the ORIGINAL message
        # and transliterate the remainder to Roman Urdu for the
        # sub-run. Longest phrase wins ("رومن اردو میں" beats
        # "اردو میں").
        _sbest = None
        for _phrase, _target in _SCRIPT_SWITCH:
            if _phrase in (message or ""):
                if _sbest is None or len(_phrase) > len(_sbest):
                    _sbest = _phrase
        if _sbest is None:
            return None
        idx = (message or "").find(_sbest)
        after = (message or "")[idx + len(_sbest):].strip(" :،,؟?")
        before = (message or "")[:idx].strip(" :،,؟?")
        cand = _transliterate_ur(after) or _transliterate_ur(before)
        if not cand:
            return None
        words = cand.split()
        if len(words) < 2:
            return None
        if not any(w in _SWITCH_QWORDS for w in words):
            return None
        return cand
    idx = low.find(" " + best + " ")
    after = low[idx + len(best) + 2:].strip()
    before = low[:idx].strip()

    def _clean(s: str) -> str:
        toks = s.split()
        while toks and toks[0] in ("ab", "se", "now", "lets", "from",
                                  "on", "please", "bhai"):
            toks.pop(0)
        while toks and toks[-1] in ("please",):
            toks.pop()
        return " ".join(toks)

    cand = _clean(after) or _clean(before)
    if not cand:
        return None
    if any((" " + p + " ") in (" " + cand + " ")
           for p in _LANGUAGE_SWITCH):
        return None
    words = cand.split()
    if len(words) < 2:
        return None
    if cand in ("acha", "ok", "okay", "theek hai", "theek", "han",
                "haan", "ji"):
        return None
    # A real question/request carries a question word or a request
    # verb — a bare context clause ("we were talking in english")
    # is not something to answer.
    if not any(w in _SWITCH_QWORDS for w in words):
        return None
    return cand


# Question/request words that make a switch remainder answerable
# (Punjabi forms included for CD2-LANG-06: "kiddan", "kiven").
_SWITCH_QWORDS = {"what", "which", "who", "whom", "whose", "when",
                  "where", "why", "how", "kya", "kahan", "kab", "kaun",
                  "konsa", "kaunsa", "kaunsi", "kaisa", "kaisi", "kaise",
                  "kitna", "kitne", "kitni", "kis", "batao", "batayein",
                  "bataye", "bata", "sunao", "tell", "give", "show",
                  "explain", "suggest", "banao", "karo", "do",
                  "kiddan", "kiven", "kithay", "kidhar", "kinna",
                  "kinne"}


# Time phrases that are NOT a factual subject: "aaj ka din" is
# "today" (a time expression), not a topic about "din" (day). Without
# this, "mujhe nahi pata ke aaj ka din kaisa hai" kept "din" as a
# false subject and the "I don't know" early rule never fired — the
# message fell to research and came back as a mangled translation
# (live 2026-12-14 ~08:20 PKT, F-C). "aaj ka mausam" is deliberately
# NOT here: that IS a weather question and must keep its subject.
_TIME_PHRASES = ["aaj ka din", "kal ka din"]


def _factual_subject(norm: str) -> bool:
    """True when the message carries a factual subject.

    Remove every phrase from the guarded lists (_PRAISE, _COMPLIMENT,
    _FEELINGS, _ANGER, _JOKE, _WHATS_UP, _GREETING, _CREATIVE, _SPORTS,
    _CURRENT, _NEWS), then the _SUBJECT_STRIP tokens; any token left is
    a real subject — a name ("abdus"), a year ("1947"), a topic word
    ("hockey", "dinosaur", "ghazal"). Longest phrases are stripped
    first so "kya baat hai" is removed whole, not left as "baat".
    """
    t = " " + norm + " "
    phrases = sorted(
        set(_PRAISE + _COMPLIMENT + _FEELINGS + _ANGER + _JOKE
            + _WHATS_UP + _GREETING + _CREATIVE + _SPORTS + _CURRENT
            + _NEWS + _NOTHING + _DONT_KNOW + _TIME_PHRASES),
        key=len, reverse=True)
    for p in phrases:
        t = re.sub(r"\b" + re.escape(p) + r"\b", " ", t)
    words = [w for w in re.findall(r"[a-z0-9]+", t)
             if w not in _SUBJECT_STRIP]
    return len(words) > 0


def route(message: str, language: str, history: list) -> RouteDecision:
    """Score the message and return the routing decision.

    history: list of {"role": str, "text": str} — last turns, for
    follow-up detection only. Never stored.
    """
    raw = message or ""
    text = raw.strip()
    lower = text.lower()
    norm = _norm(lower)
    # Spelling tolerance (owner order 2026-12-13 ~20:58 PKT): the
    # intent scoring below runs on the CANONICALIZED text, so a
    # misspelled greeting ("Assalamualikum", "Hlelo"), a slang
    # abbreviation ("q" = "kya", "kro" = "karo") or a typo'd keyword
    # still matches its intent. The raw text is kept for the
    # script-greeting and identity checks that need the original.
    from . import fuzzy as _fuzzy
    norm = _fuzzy.canonicalize(norm)

    # 0e. EMOJI-ONLY (owner order 2026-12-16 ~16:26 PKT, phone
    # failure): "🤣😂" and a long emoji row both dead-ended with
    # AMBIGUOUS clarify ("Samajh nahi aaya"). An emoji-only message
    # is a valid casual turn — never gibberish, never a dead end.
    # Must run BEFORE step 0: a single emoji is "gibberish" by
    # length, and four identical emojis trip the repeated-letters
    # rule. The mood rides in topic as "emoji_<mood>".
    from . import emoji as _emoji
    if _emoji.is_emoji_only(text):
        _mood = _emoji.detect_emoji_mood(text) or "mixed"
        return RouteDecision("CASUAL_CONVERSATION", "emoji", 0.95,
                             topic="emoji_" + _mood, language=language)

    # 0. Empty / gibberish — never answer with a fact.
    if not text or _is_gibberish(text):
        return RouteDecision("AMBIGUOUS", "gibberish", 0.9,
                             needs_clarification=True, language=language)

    # 0i. INTENT ENGINE (Critical Intelligence Repair Batch 1,
    # 2026-12-15). A decided intent overrides scoring: a capability
    # question must never be scored into GENERAL_KNOWLEDGE (T01
    # live failure, 2026-12-14). The engine only decides at
    # confidence >= 0.9 on explicit patterns; anything else returns
    # None and scoring proceeds as today. The intent is lowercased
    # into the router's convention ("capability_question", not
    # "CAPABILITY_QUESTION") so the pipeline's step-0h dispatch
    # and the research gate's deny list match it.
    from . import intent as _intent
    _decided = _intent.detect_intent(text, language, history or [])
    if _decided is not None:
        return RouteDecision(_decided.category, _decided.intent.lower(),
                             _decided.confidence, topic=_decided.topic,
                             language=language,
                             intent_decision=_decided)

    # 1. NEGATION FIRST (R4). A negated learn-request is a casual
    # acknowledgement, never a roadmap, never a topic.
    if _has_negation(norm, lower) and _contains(norm, _LEARN_WORDS) > 0:
        return RouteDecision("CASUAL_CONVERSATION", "negated_learn_request",
                             0.95, language=language)

    # 1a. IDENTITY. "What is your name?" and its equivalents in every
    # language must be answered verbatim in the user's own language
    # (app/identity.py) — never by the KB (which does not render into
    # Pak languages) and never by research (which hijacked
    # "Tumhara naam kya hai?" with a FILM article, 2026-12-13).
    from . import identity as _identity
    _topic = _identity.detect(_fuzzy.canonicalize(text))
    if _topic is not None:
        return RouteDecision("IDENTITY", "identity_" + _topic, 0.95,
                             topic=_topic, language=language)

    # 1a2. NATIVE-SCRIPT GREETINGS. _norm() strips every non-Latin
    # letter, so "السلام علیکم", "ਸਤਿ ਸ੍ਰੀ ਅਕਾਲ" and "আসসালামু আলাইকুম"
    # could never match the Latin _GREETING list — they fell to
    # AMBIGUOUS unclear_short (owner order 2026-12-13 ~20:55 PKT:
    # pure Sindhi / Punjabi / Bengali must be spoken back). Matched
    # on the raw text with word boundaries (Python \b is Unicode-aware,
    # so "سلام" does not match inside "اسلام آباد").
    if _GREETING_SCRIPT_RE.search(lower):
        return RouteDecision("GREETING", "greeting", 0.9,
                             language=language)

    # 1a2b. NATIVE-SCRIPT HUNGER. _norm() strips non-Latin letters, so
    # "مجھے بھوک لگی ہے" could never match the Latin _FEELINGS list —
    # it fell to AMBIGUOUS (Round 2 continuation: "Mujhe bhook lagi
    # hai" is a feeling, not a fact). Matched on the raw text with
    # word boundaries (Python \b is Unicode-aware).
    if re.search(r"\bبھوک\b", lower):
        return RouteDecision("CASUAL_CONVERSATION", "feelings", 0.9,
                             language=language)

    # 1a3. "What are you doing?" — a chat question, never a fact.
    # The "what are" prefix bonus (step 5) outscored the casual
    # signal 3.5 to 3.0, so the English form landed in
    # GENERAL_KNOWLEDGE and came back as the dictionary fragment
    # "what are you up to" (2026-12-13).
    # GUARD (FL-06, 2026-12-14): "kya ho raha hai" is ALSO the
    # news phrasing — "Pakistan mein aaj kya ho raha hai?" is a
    # NEWS question, not "what are you doing?". When a place word
    # is present with "kya ho raha hai" (the 1e10 news condition),
    # this rule must NOT fire — 1e10 owns the turn. Without the
    # guard, 1a3 (which runs first) stole every "[place] mein aaj
    # kya ho raha hai?" turn and answered from the _DOING pool
    # ("Bas aap se baat kar raha hoon").
    _news_ask = (_contains(norm, _NEWS_PATTERNS) > 0 or (
        re.search(r"\bkya (ho raha hai|chal raha hai)\b", norm) and
        any(w in norm for w in _PLACE_WORDS)))
    if _contains(norm, _DOING) > 0 and not _news_ask:
        return RouteDecision("CASUAL_CONVERSATION", "doing", 0.95,
                             language=language)

    # 1a4. Standalone check-in — "Kia baat hy?" is "what's up?", NEVER
    # praise (2026-12-14 ~06:05 PKT, owner phone test: it got the
    # praise pool). Whole message only (optional "bhai" / "bhai jan"
    # tail), so a longer praise sentence keeps routing as praise.
    _tail = norm.strip()
    for _t in (" bhai jan", " bhai"):
        if _tail.endswith(_t):
            _tail = _tail[:-len(_t)].strip()
            break
    if _tail in _CHECK_IN:
        return RouteDecision("CASUAL_CONVERSATION", "whats_up", 0.95,
                             language=language)

    # 1a5. "Nothing" — a conversational close, never a question.
    # (2026-12-14 ~06:05 PKT: "Kuch bhii nahii" got the English
    # dead-end.) Whole message only (optional "bas" / "bhai" /
    # "bhai jan" around it), so "kuch nahi samajh aaya" keeps its
    # own meaning. Checked BEFORE acknowledge (1d): "kuch nahi bas"
    # contains "bas".
    _nothing = norm.strip()
    for _t in (" bhai jan", " bhai", " bas"):
        if _nothing.endswith(_t):
            _nothing = _nothing[:-len(_t)].strip()
    if _nothing.startswith("bas "):
        _nothing = _nothing[4:].strip()
    if _nothing in _NOTHING or text.strip() in _NOTHING_UR:
        return RouteDecision("CASUAL_CONVERSATION", "nothing", 0.95,
                             language=language)

    # 1a5b. "I don't know" — a conversational statement, never
    # research. (Owner phone test 2026-12-14 ~07:48 PKT: "mujhy tu
    # pta nahii" went to research and came back as an English dump
    # about "mujhe pta nahi" variations.) Fires only when there is
    # no factual subject: "mujhe nahi pata ke gold ka price kya hai"
    # keeps its question and reaches the fact.
    if _contains(norm, _DONT_KNOW) > 0 and not _factual_subject(norm):
        return RouteDecision("CASUAL_CONVERSATION", "acknowledge", 0.9,
                             language=language)

    # 1a5c. Story continuation — "Phir kya hua?" / "Us ke baad kya
    # hua?" / "Aage kya hua?" are casual "then what happened?"
    # follow-ups, never references and never fact questions
    # (FL-03 Q10-V2/V4, 2026-12-14: "Us ke baad kya hua?" scored
    # FOLLOW_UP on "us ke" and died in the unresolved-reference
    # path; "Aage kya hua?" scored GK and dead-ended). Whole
    # message only (optional "bhai" / "bhai jan" tail), so a longer
    # sentence keeps its own meaning.
    _cont = norm.strip().rstrip("?").strip()
    for _t in (" bhai jan", " bhai"):
        if _cont.endswith(_t):
            _cont = _cont[:-len(_t)].strip()
            break
    if _cont in ("phir kya hua", "us ke baad kya hua",
                 "uske baad kya hua", "aage kya hua",
                 "phir kya hua", "aur phir kya hua", "us ke baad",
                 "what happened next",
                 "then what happened", "and then what",
                 "what happened then"):
        return RouteDecision("CASUAL_CONVERSATION", "whats_up", 0.95,
                             language=language)

    # 1a5d. Well-being statements — "Main bhii theek hoon" is a
    # conversational "I'm fine too", never a fact question (live
    # 2026-12-16 ~14:42 PKT: it was researched into a Fotty Seven
    # song dump and LEARNED as a verified fact). Whole message only
    # (optional "bhai" / "bhai jan" tail), so a longer sentence
    # keeps its own meaning. Replies come from the wellbeing pool.
    _wb = norm.strip().rstrip("?").strip()
    for _t in (" bhai jan", " bhai"):
        if _wb.endswith(_t):
            _wb = _wb[:-len(_t)].strip()
            break
    if _wb in _WELLBEING:
        return RouteDecision("CASUAL_CONVERSATION", "wellbeing", 0.95,
                             language=language)

    # 1a5e. "Acha q nahii hy" — "Okay, why not?" as a standalone
    # message is a conversational response, never a fact question
    # (live 2026-12-16 ~14:42 PKT: it was researched into a TikTok
    # creator dump and LEARNED as a verified fact). Whole message
    # only (optional "bhai" / "bhai jan" tail). Replies come from
    # the acknowledge pool.
    _okn = norm.strip().rstrip("?").strip()
    for _t in (" bhai jan", " bhai"):
        if _okn.endswith(_t):
            _okn = _okn[:-len(_t)].strip()
            break
    if _okn in _OKAY_WHY_NOT:
        return RouteDecision("CASUAL_CONVERSATION", "acknowledge", 0.9,
                             language=language)

    # 1a6. Farewell — "bye" / "Allah Hafiz" is a goodbye, never a
    # dead end (casual battery 2026-12-14: both fell to AMBIGUOUS).
    if len(text.split()) <= 3 and (
            _contains(norm, _FAREWELL) > 0
            or text.strip() in _FAREWELL_UR):
        return RouteDecision("CASUAL_CONVERSATION", "farewell", 0.9,
                             language=language)

    # 1a7. Short standalone compliment — "Behtareen!" / "Umda!" is
    # praise, never a question. Short messages only (<= 3 words): a
    # longer message keeps its own meaning (see _PRAISE_ADJ note).
    if len(text.split()) <= 3 and _contains(norm, _PRAISE_ADJ) > 0:
        return RouteDecision("CASUAL_CONVERSATION", "praise", 0.9,
                             language=language)

    # 1b. Repeat-topic ("woh wala topic dobara samjhao") — a follow-up
    # that re-asks the last topic. Needs history to resolve.
    if history and _REPEAT_TOPIC_RE.search(lower):
        return RouteDecision("FOLLOW_UP", "repeat_topic", 0.9,
                             topic=_extract_topic(text), language=language)

    # 1c. Casual interjection — a short message (<= 3 words) that is
    # only a call for attention ("Aby Bhai", "oye", "bhai jan").
    # Conversation, never a question, never "Samajh nahi aaya".
    # Praise wins over interjection: "Shukriya Bhai Jan" is a thanks,
    # not a call for attention (it contains "bhai jan" too).
    # Creative guard (FL-04): "Aik kahani sunao" / "Aik sher sunao"
    # has "aik"/"ek" + a form word — a creative request, never an
    # interjection. The bare forms ("sunao", "Kahani sunao") have no
    # "aik" and stay interjections.
    # FC-101 (2026-12-14): a greeting is not an interjection.
    # "slam bhai" / "salam-o-alaikum bhai" contain "bhai", so this
    # rule stole them before the greeting-opener rule (1e2) ever ran,
    # and the reply came back with no greeting in it. A message
    # carrying an Islamic greeting word skips this rule and falls
    # through to 1e2. (Guard is _GREETING_ISLAMIC, not the full
    # opener list — "good morning" must keep its old routing.)
    if len(text.split()) <= 3 and _contains(norm, _INTERJECTION) > 0 \
            and _contains(norm, _PRAISE) == 0 \
            and _contains(norm, _GREETING_ISLAMIC) == 0 \
            and not (re.search(r"\b(aik|ek|one)\b", norm)
                     and _contains(norm, _COMPOSE_FORMS) > 0) \
            and not (_contains(norm, _COMPOSE_FORMS) > 0
                     and _contains(norm, _COMPOSE_REQUEST) > 0) \
            and not (_contains(norm, _MUSIC_FORMS) > 0
                     and _contains(norm, _MUSIC_REQUEST) > 0):
        return RouteDecision("CASUAL_CONVERSATION", "interjection", 0.9,
                             language=language)

    # 1d. Acknowledgement — a message that says NOTHING but an
    # acknowledgement / confirmation ("acha", "ok", "theek hai",
    # "haan", "ji", "hmm", "no problem"). Owner's order 2026-12-13
    # ~19:51 PKT: EVERY input gets a reply, even one word. Praise and
    # interjection win over acknowledge where they overlap (they are
    # checked first).
    # FC-105 (2026-12-15): "OK, no problem brother" went to web
    # research and came back as a Serper meme dump — TWO gaps: the
    # old rule only fired at <= 3 words (the address tail "brother"
    # made it 4), and "no problem" was not in _ACKNOWLEDGE at all.
    # The rule is now FULL COVERAGE, not a word count: strip ONE
    # trailing address tail ("brother" / "bhai" / "bhai jan" / "jan" /
    # "dost" / "bro" — the same pattern rules 1a4/1a5 use), then the
    # remaining words must segment ENTIRELY into _ACKNOWLEDGE phrases
    # ("theek hai" + "koi baat nahi" is two acknowledgements, not a
    # question). A longer sentence keeps its own meaning, because any
    # content word ("capital", "batao") breaks the coverage
    # ("theek hai, capital batao" never steals the answer).
    # Urdu-script short messages match exactly (whole message).
    # FC-101 (2026-12-14): "ji" is an acknowledgement — but "ji
    # walaikum assalam" is a GREETING that happens to start with "ji".
    # A message carrying an Islamic greeting word skips the
    # acknowledgement rule and falls through to the opener rule (1e2),
    # which strips the leading "ji"/"je" and routes GREETING.
    _ack_norm = norm.strip()
    for _t in (" bhai jan", " brother", " bhai", " jan", " dost",
               " bro"):
        if _ack_norm.endswith(_t):
            _ack_norm = _ack_norm[:-len(_t)].strip()
            break
    _ack_norm_padded = " " + _ack_norm + " "
    _ack_latin = (
        bool(_ack_norm)
        and _ack_covered(_ack_norm)
        and _contains(_ack_norm_padded, _PRAISE) == 0
        and _contains(_ack_norm_padded, _INTERJECTION) == 0
        and _contains(_ack_norm_padded, _NOTHING) == 0
        and _contains(_ack_norm_padded, _GREETING_ISLAMIC) == 0
    )
    _ack_ur = text.strip() in _ACKNOWLEDGE_UR
    if _ack_latin or _ack_ur:
        return RouteDecision("CASUAL_CONVERSATION", "acknowledge", 0.9,
                             language=language)

    # 1d2. CASUAL-SOCIAL (fix/casual-chat-router, owner order
    # 2026-12-20 ~07:49 PKT — phone failure: "Pagal hai na tu"
    # got film facts, "Acha kitni baat" got song facts, and the
    # correction "Mainy Gaana NAHI hy poocha" got MORE song lyrics).
    # All three fell through every casual rule to the scored
    # GENERAL_KNOWLEDGE fallback (conf 0.5) and the research engine
    # live-searched the song/film title words. The classifier is
    # app/casual.py — ONE definition of "this is chat, not a fact",
    # shared with the research guard (via learn._is_casual_chat) and
    # the learner. Three shape-based classes, never a per-question
    # list: meta-correction, tease, casual fragment. Placed AFTER
    # the interjection (1c) and acknowledgement (1d) rules on
    # purpose, so existing passing behaviour keeps its reply
    # ("Aby chutiye" stays an interjection, "acha" stays an
    # acknowledgement) — this rule only catches what nothing above
    # caught. Guards live in the classifier: a definition ("Pagal
    # ka matlab kya hai?"), a follow-up reference ("Kis ka?") and
    # a request ("Mujhe aik gaana sunao") never fire it.
    from . import casual as _casual
    if _casual.is_meta_correction(norm):
        return RouteDecision("CASUAL_CONVERSATION", "correction", 0.9,
                             language=language)
    if _casual.is_tease(norm):
        return RouteDecision("CASUAL_CONVERSATION", "tease", 0.9,
                             language=language)
    if _casual.is_casual_fragment(norm):
        return RouteDecision("CASUAL_CONVERSATION", "chat", 0.9,
                             language=language)

    # 1e. Language switch — "Speak Urdu" / "Urdu mein baat karo" /
    # "Mujhe Sindhi mein jawab do". A command, never a translation
    # question: it must be caught BEFORE the MULTILINGUAL scoring,
    # which would otherwise answer "'brother' ka matlab 'bhai' hai".
    if _contains(norm, _LANGUAGE_SWITCH) > 0:
        return RouteDecision("MULTILINGUAL", "language_switch", 0.9,
                             topic=_switch_target(norm), language=language)

    # 1e1. Language switch in Urdu script (discipline CD2-LANG-08,
    # 2026-12-15): "اب رومن اردو میں بتاؤ: اسلام آباد کب بنا تھا؟"
    # The Latin list above never matches script text (norm strips
    # non-Latin characters), so script switches fell to
    # GENERAL_KNOWLEDGE and dead-ended.
    _script_target = _script_switch_target(lower)
    if _script_target is not None:
        return RouteDecision("MULTILINGUAL", "language_switch", 0.9,
                             topic=_script_target, language=language)

    # 1e2. Greeting opener — a message that OPENS with a greeting
    # and has no factual subject after it is a greeting (Round 4
    # G-01/G-05–G-10). "Dr Abdus Salam kaun the?" does NOT open
    # with a greeting, so the guard's protection is kept; and a
    # greeting opener WITH a real question after it ("Salam, gold ka
    # price batao") keeps its question — the remainder still has a
    # factual subject, so this rule does not fire. Greeting FORMULA
    # carve-out (Round 4 C14T1): "salam bhai, aaj ka din kaisa
    # guzar raha hai, mausam to bohat acha hai na?" — the remainder
    # has the subject words "din"/"mausam", but "kaisa guzar raha
    # hai" is a how-is-your-day greeting formula, not a fact. A
    # remainder that is a day/how-are-you formula is a greeting.
    # FC-101 (2026-12-14): a leading politeness particle ("ji"/"je")
    # is never a factual subject — strip ONE leading "ji "/"je "
    # before the opener test, so "ji walaikum assalam" routes
    # GREETING instead of a generic casual reply with no greeting
    # back. Only the opener test uses the stripped form; `norm`
    # itself is unchanged for every other rule.
    _opener_norm = norm.strip()
    _opener_norm = re.sub(r"^(ji|je)\s+", "", _opener_norm)
    _opener = next((p for p in _GREETING_OPENER
                    if _opener_norm.startswith(p)
                    or _opener_norm.startswith(" " + p)), None)
    if _opener is not None:
        _rest = _opener_norm[len(_opener):].strip()
        if _rest == "" or not _factual_subject(_rest) \
                or _GREETING_FORMULA_RE.search(_rest):
            return RouteDecision("GREETING", "greeting", 0.9,
                                 language=language)

    # 1e3. Dua request — a dua is conversation, never a baby-name
    # lookup (Round 4 S-09/S-10, S-13/S-14). The Latin list is
    # matched on the canonicalized norm; the Urdu-script form is
    # matched on the raw text (norm strips script).
    if _contains(norm, _DUA_REQUEST) > 0 or (
            _DUA_SCRIPT_RE.search(lower) and
            ("بتاؤ" in lower or "بتا" in lower or "سناؤ" in lower
             or "چاہیے" in lower or "سناو" in lower)):
        return RouteDecision("CASUAL_CONVERSATION", "dua_request", 0.95,
                             language=language)

    # 1e4. Link request — a link is never sent in chat (Round 4
    # D-09/D-10). The reply directs the user without a URL.
    if _contains(norm, _LINK_REQUEST) > 0:
        return RouteDecision("CASUAL_CONVERSATION", "link_request", 0.95,
                             language=language)

    # 1e5. Payment-number request — payment numbers are NEVER given
    # in chat (owner rule; Round 4 D-11/D-12). The reply directs to
    # inbox / WhatsApp / checkout, with no digits at all.
    if _contains(norm, _PAYMENT_WORDS) > 0:
        return RouteDecision("CASUAL_CONVERSATION", "payment_request",
                             0.95, language=language)

    # 1e6. Live-time request — the current PKT time is a computed
    # fact (Round 4 D-01/D-02). Namaz times are excluded: "namaz ka
    # time" has its own path (FL-02 item 4, Pakistan default) — and
    # so does a bare prayer name ("Fajr ka time kya hai?" has no
    # word "namaz" in it, but it is still a namaz-times question).
    # Schedule excluded: "bus subah kitne baje milti hai" (Round 4
    # C14T3) asks when the BUS runs, not what time it is now — it
    # is a personal-life turn (rule 1e19), never the clock.
    if _contains(norm, _TIME_REQUEST) > 0 and "namaz" not in norm \
            and not re.search(r"\b(fajr|fajar|dhuhr|zuhr|asr|maghrib|"
                             r"isha|esha)\b", norm) \
            and not re.search(r"\b(bus|train|flight|plane|jahaz|"
                             r"milti|milta)\b", norm):
        return RouteDecision("CASUAL_CONVERSATION", "time_request", 0.95,
                             language=language)

    # 1e6b. Internet-off question — "Internet band ho to bhi jawab
    # doge" (Round 4 D-06). The honest answer is no — PakGPT needs
    # the internet to reply — said WITHOUT the banned word. A
    # separate intent from "online": answering "I'm online" to this
    # question would be wrong.
    if "internet band" in norm or "internet na ho" in norm:
        return RouteDecision("CASUAL_CONVERSATION", "internet_off", 0.95,
                             language=language)

    # 1e7. Online status — "Pakgpt online hy" / "Tum offline ho ya
    # online" (Round 4 S-01–S-04, D-05/D-06). Identity, answered in
    # the user's language — and the REPLY never contains the banned
    # word (the identity table's "online" answer is written without
    # it). The input may contain the word; the reply must not.
    if _contains(norm, ["pakgpt online", "tum online", "aap online",
                         "tu online", "online ho", "online hai",
                         "online hy", "offline ho", "offline hai",
                         "offline ho ya"]) > 0:
        return RouteDecision("IDENTITY", "identity_online", 0.95,
                             topic="online", language=language)

    # 1e8. Self-intro — "Mujhe apne baare mein batao" (Round 4
    # S-11/S-12). "Apne baare" is about ME, never a research topic
    # about a stranger (it came back as a Javed Akhtar biography).
    if re.search(r"\bapne baare (mein|main|me)\b", norm) or \
            re.search(r"\btumhare baare (mein|main|me)\b", norm) or \
            re.search(r"\baapke baare (mein|main|me)\b", norm):
        return RouteDecision("IDENTITY", "identity_self", 0.95,
                             topic="self", language=language)

    # 1e9. Opinion — "tumhe lagta hai jeet jayenge?" (Round 4 C3T2).
    # An opinion question is chat, never news: the _SPORTS list
    # ("match") used to drag it to CURRENT_AFFAIRS and the dump.
    if _contains(norm, _OPINION) > 0:
        return RouteDecision("CASUAL_CONVERSATION", "opinion", 0.9,
                             language=language)

    # 1e10. News patterns — "Aaj kya naya hai?" (FL-02 Q8), "Aaj ki
    # taza khabar kya hai?" (FL-02 Q53), "[place] mein aaj kya ho
    # raha hai?" (FL-06 Q54). These must reach the news path, never
    # the casual handler and never research. "kya ho raha hai" is in
    # _DOING, which outscored news — this early rule wins first.
    # "kya chal raha hai" (FL-06 Q54-V5, "Pakistan mein kya chal
    # raha hai?") is the same news phrasing — but ONLY with a place
    # word: bare "kya chal raha hai?" is a doing check-in.
    # Match results (FL-03 Q55-V2, 2026-12-14: "Kal kis team ne
    # jeeta?" scored GK and dead-ended) are current affairs too:
    # "kal" + a match/win word routes to the news/sports path — but
    # ONLY for a QUESTION. A statement about yesterday's match
    # ("bhai kal ka match dekha, ... dil khush ho gaya" — Round 5
    # C16T1; "match wali khushi abhi baqi hai, kal bazaar ja kar
    # ghari dekhonga" — C16T4) is conversation, not a result ask:
    # the unguarded clause sent both to the news branch and broke
    # real-conv 80/80 -> 78/80 (2026-12-14). A result question ends
    # with "?" or asks who won (kis/kaun + jeeta/hara/won).
    _match_result_q = ("?" in text or "؟" in text or re.search(
        r"\b(kis|kaun|kon|kin)\b.{0,15}\b(jeeta|jeet|hara|won|win)\b",
        norm) is not None)
    if _contains(norm, _NEWS_PATTERNS) > 0 or (
            re.search(r"\bkya (ho raha hai|chal raha hai)\b", norm) and
            any(w in norm for w in _PLACE_WORDS)) or (
            "kal" in norm and _match_result_q and re.search(
                r"\b(match|jeeta|jeet|jeeta|hara|result|nateeja|"
                r"won|win)\b", norm)):
        return RouteDecision("CURRENT_AFFAIRS", "news_request", 0.9,
                             language=language)

    # 1e11. Complaint about a missing reply — "Tum ne abhi tak
    # jawab kyun nahi diya" (Round 4 D-04). An apology in the
    # user's language, never a research dump about "jawab".
    if _contains(norm, _COMPLAINT) > 0:
        return RouteDecision("CASUAL_CONVERSATION", "complaint", 0.9,
                             language=language)

    # 1e12. Source question — "Is khabar ka source kya hai" (Round
    # 4 D-08). With no identifiable news topic in the message, the
    # honest reply asks WHICH news — in Roman Urdu, with no URL
    # and no English headlines. (A sourced news question WITH a
    # topic reaches the news path instead.)
    if _contains(norm, _SOURCE_Q) > 0:
        return RouteDecision("CASUAL_CONVERSATION", "source_question",
                             0.9, language=language)

    # 1e13. Past-tense travel question — "TU Kaisa raha ban NY ka
    # safar" (Round 4 S-05/S-06). "How was the trip" is chat, never
    # research about the place. Narrow on purpose: a duration
    # question ("safar kitne ghante ka hai") is a FACT and must
    # still reach the KB/research path.
    if "safar" in norm and re.search(
            r"\bkaisa (raha|tha|guzra|raha ban)\b", norm):
        return RouteDecision("CASUAL_CONVERSATION", "chat", 0.9,
                             language=language)

    # 1e14. Book recommendation — "Tell me a good book to read"
    # (Round 4 S-15/S-16). A request for a book to read is a
    # recommendation, never a research dump. Narrow: a book request
    # word ("read" / "parhna" / "batao" / "suggest") must be present
    # alongside "book" / "kitab".
    # NARROWED (2026-12-15): "read" was a SUBSTRING match, so
    # "reading" fired it too — "tell me one benefit of reading
    # books" (discipline CD2-LANG-09) got a chat deflection instead
    # of the benefit. "read" is now a whole-word match, and a
    # benefits question ("benefit"/"faida") never fires this rule.
    if (("book" in norm or "kitab" in norm or "کتاب" in lower) and (
            _contains(norm, ["read"]) > 0 or "parhna" in norm
            or "parhne" in norm or "batao" in norm or "bata" in norm
            or "suggest" in norm or "recommend" in norm
            or "چاہیے" in lower)
            and "benefit" not in norm and "faida" not in norm):
        return RouteDecision("CASUAL_CONVERSATION", "chat", 0.9,
                             language=language)

    # 1e15. Repeat request — "Mujhe samajh nahi aaya, dobara batao"
    # (Round 4 D-03). "I didn't understand, tell me again" is a
    # request, never a dead-end. With history the pipeline re-answers
    # the last topic; without it, it asks WHAT to repeat.
    if "samajh nahi aaya" in norm and (
            "dobara" in norm or "phir" in norm or "phir se" in norm):
        return RouteDecision("CASUAL_CONVERSATION", "repeat_request",
                             0.9, language=language)

    # 1e16. Plan question — "Aaj shaam ko kya karna hai" (Round 4
    # D-13). "What should I do this evening" is a suggestion, never
    # research. Narrow: a time word (aaj/shaam/abhi) + "kya
    # karna/karein/karoon" — a factual "kya karna hai" about a
    # procedure ("visa ke liye kya karna hai") has no time word.
    # NOTE: "kal" is deliberately NOT a time word here — "Kal kya
    # karun?" is a KB advice entry (the KB answer "zaroori kaam"
    # wins over the generic plan-chat rule). "Kal shaam ko kya
    # karna hai?" still fires via "shaam".
    if (re.search(r"\b(aaj|shaam|abhi)\b.*\bkya (karna|karein|"
                  r"karoon|karun)\b", norm)
            or re.search(r"\bkya (karna|karein|karoon|karun)\b.*"
                         r"\b(aaj|shaam|abhi)\b", norm)):
        return RouteDecision("CASUAL_CONVERSATION", "chat", 0.9,
                             language=language)

    # 1e17. Holiday statement — "Kal school ki chhutti hai" (Round 4
    # D-14). A STATEMENT that tomorrow is a holiday is chat, never
    # research about school. Narrow: no "?" and no question word —
    # "School ki chhutti kab hai?" stays a factual question.
    if "chhutti" in norm and not text.strip().endswith("?") \
            and not re.search(r"\b(kab|kya|kis|kaun|kitni|kitne|"
                              r"kyun|kaisa)\b", norm):
        return RouteDecision("CASUAL_CONVERSATION", "chat", 0.9,
                             language=language)

    # 1e18. Music request — "gaana banao" / "GANA bnao" / "geet
    # banao" / "make a song" / "mujhe gaana sunao" (owner-tested
    # 2026-12-14 ~16:20 PKT: both "GANA bnao" and "gaana banao"
    # dead-ended live with the ENGLISH clarify template). A request
    # to MAKE a song is a music request, never a dead-end and never
    # a research dump: the pipeline answers with the music guide
    # (chat kind "music") in the message's own language, telling
    # the user how to get the song + asking the genre. Excluded:
    # lyrics ("gaana likh do" -> composer), factual ("gaana kya
    # hai" / "gaana kaise banta hai" / "how is a song made" ->
    # research), and play-an-existing-song ("wo/ye gaana sunao" ->
    # not a make request).
    if (_contains(norm, _MUSIC_FORMS) > 0
            and _contains(norm, _MUSIC_REQUEST) > 0
            and _contains(norm, _MUSIC_LYRICS) == 0
            and not re.search(r"\b(kya hai|kaise banta|kaise banti|"
                              r"what is a song|how is a song made|"
                              r"how)\b", norm)
            and not (re.search(r"\b(wo|woh|ye|yeh)\b", norm)
                     and _contains(norm, ["sunao", "suna"]) > 0)) \
            or (_MUSIC_SCRIPT_RE.search(lower)
                and not _MUSIC_SCRIPT_LYRICS_RE.search(lower)
                and not _MUSIC_SCRIPT_FACT_RE.search(lower)):
        return RouteDecision("CASUAL_CONVERSATION", "music_request", 0.9,
                             language=language)

    # 1e18b. Playback — "gaana chalao" (GANA-15): play an EXISTING
    # song, never a music-generation job. The server cannot play
    # audio through /v1/answer, so the reply is a playback note in
    # the user's language (chat kind "playback"), never a dead-end.
    _PLAY_WORDS = ["chalao", "chala", "chalayen", "bajao", "baja",
                   "play"]
    if _contains(norm, _MUSIC_FORMS) > 0 \
            and _contains(norm, _PLAY_WORDS) > 0:
        return RouteDecision("CASUAL_CONVERSATION", "playback", 0.9,
                             language=language)

    # 1e18c. Video request — "video banao" (GANA-17): the video flow
    # (/v1/video) via a Roman Urdu guide (chat kind "video"), never
    # a dead-end and never the music job flow.
    if _contains(norm, ["video"]) > 0 \
            and _contains(norm, _MUSIC_REQUEST) > 0:
        return RouteDecision("CASUAL_CONVERSATION", "video_request", 0.9,
                             language=language)

    # 1e18d. Image request — "image banao" (GANA-18): the image flow
    # (/v1/image) via a Roman Urdu guide (chat kind "image"), never
    # a dead-end and never the music job flow. Widened (Critical
    # Intelligence Repair Batch 1, 2026-12-15): an English
    # "Can you create an image?" has no Roman Urdu make-word and
    # used to fall to GENERAL_KNOWLEDGE -> research (RC-9). The
    # Intent Engine owns image requests first (rule 0i); this is
    # defence in depth.
    if _contains(norm, ["image", "tasveer", "photo", "picture"]) > 0 \
            and (_contains(norm, _MUSIC_REQUEST) > 0
                 or _contains(norm, ["create", "make",
                                     "generate"]) > 0):
        return RouteDecision("CASUAL_CONVERSATION", "image_request", 0.9,
                             language=language)

    # 1e19. Personal-life turn — a turn about the user's own life is
    # CHAT, never research (Deploy B, Round 4 real-conv: 26/80
    # dead-ends, memory 1/22 — the research path has no KB hit for
    # "mujhe bukhaar hai" or "konsa bag acha rahega"). Three
    # branches, in order:
    #   (b) ADVICE: a life word + a STRONG advice shape ("acha
    #       rahega", "kya karna chahiye", "kya karun", "milti hai").
    #       Fires even with a question shape and even without a
    #       personal marker — the advice shape itself is the
    #       personal signal ("konsa bag acha rahega?" has no
    #       "mujhe"). Bare "konsa" alone is NOT strong: "Sab se
    #       acha mobile konsa hai?" is a factual ranking and must
    #       still reach research.
    #   (a) STATEMENT: no question shape + a life word — "bhai aaj
    #       subah se mujhe bukhaar lag raha hai", "last match mein
    #       bowling achi thi", "bhai maine kal se gym join ki hai".
    #   (c) BARE PERSONAL: no question shape + a personal marker
    #       and no life word — "Main theek hoon".
    # The _REQUEST_GUARD blocks (a) and (c) only, never (b): an
    # explicit request for content/information is not a personal
    # statement — "Biryani ki recipe batao" (recipe), "Mujhe aik
    # kahani sunao" (creative), "Cricket ke baare mein kuch batao"
    # (factual), "Shukriya Bhai Jan" / "Mujhe aap pasand hain" /
    # "Bhai Jan behtareen kaam kiya hai aap ne" (praise/compliment).
    # Excluded: medicine/dawa questions (the medicine pack owns
    # them), genuine news asks (1e10, earlier), and factual "kya
    # hai" questions (no advice shape, so they never fire (b)).
    if _contains(norm, _MEDICINE_WORDS) == 0 \
            and not _MEDICINE_SCRIPT_RE.search(lower):
        _personal = _contains(norm, _PERSONAL) > 0 \
            or _PERSONAL_SCRIPT_RE.search(lower) is not None
        _life = _contains(norm, _LIFE) > 0 \
            or _LIFE_SCRIPT_RE.search(lower) is not None
        _qshape = (text.strip().endswith("?")
                   or text.strip().endswith("؟")
                   or _contains(norm, _QUESTION_WORDS) > 0
                   or _SCRIPT_Q_RE.search(lower) is not None)
        _advice = _contains(norm, _ADVICE) > 0 \
            or _ADVICE_SCRIPT_RE.search(lower) is not None
        _advice_strong = _contains(norm, _ADVICE_STRONG) > 0 \
            or _ADVICE_STRONG_RE.search(norm) is not None \
            or _ADVICE_STRONG_SCRIPT_RE.search(lower) is not None
        # Compliment-about-PakGPT guard: a compliment phrase + a
        # you-word blocks 1e19 (the praise rule owns the turn).
        # Bare "pasand"/"acha" do NOT block — see the note on
        # _REQUEST_GUARD (C10T4/C3T3/C16T3 over-fire).
        _compliment = (
            (_contains(norm, _COMPLIMENT_PHRASES) > 0
             and _contains(norm, _YOU_WORDS) > 0)
            or (_COMPLIMENT_SCRIPT_RE.search(lower) is not None
                and _YOU_SCRIPT_RE.search(lower) is not None))
        _request = _contains(norm, _REQUEST_GUARD) > 0 \
            or _REQUEST_SCRIPT_RE.search(lower) is not None \
            or _compliment
        # Future-plan statement: "kal bazaar ja kar bag dekhonga,
        # phir tumhe bataonga kaisa laga" is a STATEMENT about a
        # future action, not a question — the embedded "kaisa" must
        # not make it a question shape. Only when there is no "?"
        # at the end (a real "?" still marks a question).
        _future = re.search(
            r"\b(bataonga|dekhonga|karonga|jaonga|longa|bataunga|"
            r"karunga|karoon ga|karun ga|dassan ga|jawan ga)\b", norm)
        if _future and not text.strip().endswith("?") \
                and not text.strip().endswith("؟"):
            _qshape = False
        # A3 Tier A (2026-12-15): a TECHNICAL how-to phrase is a
        # fix-it / how-to question, never personal advice — "Phone
        # hang ho to kaise theek karein?" must reach TECHNICAL even
        # though "phone" is a life word and the kaise...karein
        # advice regex matches. "neend kaise behtar karein?" has no
        # contiguous Tier A phrase, so it still reaches advice.
        _tech_howto = _contains(norm, _TECH_HOWTO) > 0
        if _life and _advice_strong and not _tech_howto:
            # Measurement guard (discipline CD-IRR-05, 2026-12-15):
            # "kitni/kitna/kitne" asks for an AMOUNT — a fact, not a
            # personal choice. "Chai mein cheeni kitni dalni chahiye?"
            # is a measurement question for the KB, not a personal-life
            # turn; personal choices ("konsa bag acha rahega?",
            # "ami ko sar dard hai, kya karna chahiye?") never ask
            # "kitni/kitna".
            _measurement = (_contains(norm, ["kitni", "kitna",
                                             "kitne"]) > 0
                            and not re.search(r"\bkitn[ei]\s+baje\b",
                                              norm))
            # "kitne baje" is a TIME, not an amount: "bus subah kitne
            # baje milti hai" (Round 4 C14T3) is a personal-life turn
            # (rule 1e19), never a measurement. Without this exclusion
            # the measurement guard stole it to GENERAL_KNOWLEDGE and
            # it dead-ended (regression, 2026-12-15).
            # Team/entity guard (discipline CD2-LONG-14, 2026-12-15):
            # "Pakistan cricket team ko behtar hone ke liye kya karna
            # chahiye?" is an improvement question about a national
            # TEAM, not the user's own life — "cricket" is in _LIFE
            # only because "last match mein bowling achi thi" is a
            # personal turn. A "team" in the question is a public
            # entity, never a personal-life turn.
            _team = _contains(norm, ["team", "team ko", "team ki"]) > 0
            if not _measurement and not _team:
                return RouteDecision("CASUAL_CONVERSATION", "chat", 0.9,
                                     language=language)
        if _life and not _qshape and not _request:
            return RouteDecision("CASUAL_CONVERSATION", "chat", 0.9,
                                 language=language)
        if not _qshape and _personal and not _life and not _request:
            # A bare personal statement with no life word is still
            # conversation ("Main theek hoon", "Tum ne kaha tha...") —
            # never research. The factual-subject guard (1f) keeps
            # real facts out: a statement WITH a factual subject
            # ("Main ne suna hai ke Everest...") is not caught here
            # because _factual_subject is True. EXCEPTION: a
            # future-plan statement ("main aaj raat unko jaldi
            # sulane ki koshish karonga, kal subah bataonga kaisa
            # raha" — C5T4) is a plan about the future, never a
            # factual question about the world, so the future marker
            # overrides the factual-subject guard.
            if not _factual_subject(norm) or _future:
                return RouteDecision("CASUAL_CONVERSATION", "chat", 0.9,
                                     language=language)

    # 1e20. Memory reference — "tussi keha si mandi subah jaldi
    # jao" / "tum ne kaha tha araam karoon" (Round 5 real-conv
    # C8T3, C1T3). A turn that explicitly refers back to something
    # said earlier in THIS conversation is a follow-up about the
    # conversation, never a new factual question — the research path
    # has nothing to look up ("you said" is not a fact). Requires
    # history (a memory reference with no history is meaningless)
    # and a life/topic word is NOT required: the reference itself
    # is the signal. Narrow on purpose: bare "pehle" is NOT in
    # the list (too broad — "pehle kabhi aisa hua?" is factual).
    if history and (
            _contains(norm, ["tum ne kaha tha", "tussi keha si",
                             "tum ne bola tha", "yaad hai",
                             "jaisa tum ne kaha", "tussi keha",
                             "keha si", "tum ne kaha"]) > 0
            or re.search(r"(تم نے کہا تھا|یاد ہے|تم نے کہا)", lower)):
        return RouteDecision("CASUAL_CONVERSATION", "chat", 0.9,
                             language=language)

    # 1f. FACTUAL-SUBJECT GUARD (class fix, merge 2026-12-14 — owner
    # order 2026-12-14 ~07:33 PKT: fix by DESIGN, whole classes, not
    # one phrase at a time). A factual question must never be hijacked
    # by a casual/news/creative word sitting inside it:
    #   "Hunza ghoomne ka behtareen waqt..."  -> praise "behtareen"
    #   "Great Salt Lake ka pani..."          -> compliment "great"
    #   "1947 mein kya hua tha?"             -> whats-up "kya hua"
    #   "Dr Abdus Salam kaun the?"           -> greeting "salam"
    #   "Ghazal ka har sher..."              -> creative "ghazal"
    #   "Hockey ka match kitni der ka..."    -> news "match"
    # When the message has question shape AND a real factual subject
    # (_factual_subject), the guarded lists do not score. A REAL
    # compliment keeps working: it is the whole/short message (early
    # rules above) or carries a multi-word praise/compliment phrase
    # ("bohat acha kaam", "pasand hain") — that exempts _PRAISE and
    # _COMPLIMENT from suppression. A statement ("Mujhe gussa aa raha
    # hai") has no question shape, so it is NOT suppressed.
    _is_question = (text.strip().endswith("?")
                    or _contains(norm, _QUESTION_WORDS) > 0
                    or re.search(r"\b(batao|btao)\b", norm) is not None)
    # DEFINITION SHAPE (GANA-20, 2026-12-14): "song kya hota hai"
    # is a FACTUAL question about the word "song" — but
    # _factual_subject strips "song" as a creative word and then
    # finds no subject left, so CREATIVE won and the definition
    # dead-ended. A definition shape ("kya hai" / "kya hota hai" /
    # "what is" / "kaise banta hai") IS the factual subject: the
    # question is ABOUT the guarded word itself, so the guarded
    # lists must not score.
    _is_definition = re.search(
        r"\b(kya hai|kya hota hai|kya hoti hai|what is|"
        r"kaise banta hai|kaise banti hai|how is .* made)\b",
        norm) is not None
    if _is_definition:
        # NARROWED (2026-12-14 evening — regression fix): a bare
        # "what is / kya hai" also matches maths ("What is 12 * 8?"),
        # news ("What is the latest news about Pakistan?") and
        # current-affairs ("...current economic situation kya hai?")
        # questions, and the +3.0 GK boost below stole them from
        # maths/news routing into a Wikipedia dump about "12". A
        # definition is only a SHORT definable noun: strip the
        # definition phrase and filler words; the subject left must
        # be 1-3 words, with no digits, no maths operators and no
        # news words. "song kya hota hai" -> "song" (1 word, yes);
        # "What is 12 * 8?" -> digits (no); "latest news" -> 5
        # words + news word (no).
        _def_rest = re.sub(
            r"\b(kya hai|kya hota hai|kya hoti hai|what is|"
            r"kaise banta hai|kaise banti hai|how is .* made)\b",
            " ", norm)
        _def_words = [w for w in re.findall(r"[a-z0-9]+", _def_rest)
                      if w not in ("bhai", "the", "a", "an", "ka",
                                   "ki", "ke", "ko", "mein", "main")]
        if (not _def_words or len(_def_words) > 3
                or any(w.isdigit() for w in _def_words)
                or set(_def_words) & {"news", "khabar", "khabrein",
                                      "khabren", "latest", "current",
                                      "economic", "situation",
                                      "haal", "haalat"}):
            _is_definition = False
        elif any(ch in norm for ch in "*+/%^="):
            _is_definition = False
    _multi_praise = any(
        len(p.split()) > 1 and _contains(norm, [p]) > 0
        for p in (_PRAISE + _COMPLIMENT))
    _has_subject = _is_question and (_factual_subject(norm)
                                     or _is_definition)
    _suppress_casual = _has_subject and not _multi_praise
    # A REAL news request exempts the news lists: "latest news",
    # "aaj ki khabar", the word "news"/"khabar" itself, or "current
    # ... situation" (asking about the current state of affairs).
    # Without this, "What is the latest news about Pakistan?" would
    # be suppressed to GK by its own subject word "pakistan".
    _words = set(re.findall(r"[a-z0-9]+", norm))
    _multi_news = any(
        len(p.split()) > 1 and _contains(norm, [p]) > 0 for p in _NEWS)
    _news_word = bool(_words & {"news", "khabar", "khabrein", "khabren",
                                "surkhiyan", "headlines"})
    _current_state = re.search(
        r"\bcurrent\b[^.?!]{0,30}\b(situation|halat|haalat|economic|"
        r"economy|maeshat|affairs|status|surat)\b", norm) is not None
    _news_request = _multi_news or _news_word or _current_state
    # A REAL creative request exempts the creative list: "write a
    # story", "motivational line", "line sunao" are the request
    # itself, not a topic the question is ABOUT.
    _multi_creative = any(
        len(p.split()) > 1 and _contains(norm, [p]) > 0
        for p in _CREATIVE)
    # A form word + request verb is a creative request too: "Sher
    # sunao" (discipline CD2-RV-04, 2026-12-15) must compose a sher,
    # not be suppressed to AMBIGUOUS because "sher" is also a lion
    # (a factual subject). Without this the bare two-word request
    # scores 0 everywhere and clarifies instead of composing.
    _creative_request = (_contains(norm, _COMPOSE_FORMS) > 0
                         and _contains(norm, _COMPOSE_REQUEST) > 0)
    _suppress_other = _has_subject
    _suppress_creative = (_has_subject and not _multi_creative
                          and not _creative_request)
    _suppress_news = _has_subject and not _news_request

    scores: dict = {c: 0.0 for c in CATEGORIES}

    # 2. Scored signals.
    if not _suppress_other:
        scores["GREETING"] += 3.0 * _contains(norm, _GREETING)
    # Weather guard: "Mausam kaisa hai?" is a weather question, not a
    # greeting — cancel the "kaisa hai" greeting hit when a weather
    # word is present.
    if _contains(norm, _WEATHER_WORDS) > 0:
        scores["GREETING"] = max(0.0, scores["GREETING"] - 3.0)
    if not _suppress_casual:
        scores["CASUAL_CONVERSATION"] += 3.0 * _contains(norm, _WHATS_UP)
    scores["CASUAL_CONVERSATION"] += 3.0 * _contains(norm, _DOING)
    if lower.strip() in ("hi", "hello", "hey", "salam", "aoa", "slam") or \
            lower.strip().startswith(("hi ", "hello ", "salam ", "slam ")):
        scores["GREETING"] += 3.0
    scores["CASUAL_CONVERSATION"] += 3.0 * _contains(norm, _SMALL_TALK)
    if not _suppress_casual:
        scores["CASUAL_CONVERSATION"] += 3.0 * _contains(norm, _COMPLIMENT)
        scores["CASUAL_CONVERSATION"] += 3.0 * _contains(norm, _PRAISE)
        scores["CASUAL_CONVERSATION"] += 3.0 * _contains(norm, _FEELINGS)
        scores["CASUAL_CONVERSATION"] += 3.0 * _contains(norm, _DONT_KNOW)
    scores["CASUAL_CONVERSATION"] += 3.0 * _contains(norm, _DONT_BORE)
    scores["CASUAL_CONVERSATION"] += 3.0 * _contains(norm, _NOTHING)
    scores["CASUAL_CONVERSATION"] += 3.0 * _contains(norm, _FAREWELL)
    if not _suppress_casual:
        scores["CASUAL_CONVERSATION"] += 3.0 * _contains(norm, _JOKE)
        scores["CASUAL_CONVERSATION"] += 3.0 * _contains(norm, _ANGER)
    scores["BREAKING_NEWS"] += 3.0 * _contains(norm, ["breaking", "just happened", "abhi hua"])
    if "breaking" in lower:
        scores["BREAKING_NEWS"] += 2.0  # "breaking" beats generic news words
    if not _suppress_news:
        scores["CURRENT_AFFAIRS"] += 2.0 * _contains(norm, _NEWS)
        scores["CURRENT_AFFAIRS"] += 2.0 * _contains(norm, _CURRENT)
        scores["CURRENT_AFFAIRS"] += 2.0 * _contains(norm, _SPORTS)
    if "prime minister" in lower or "president" in lower:
        scores["CURRENT_AFFAIRS"] += 2.0
    scores["HISTORICAL"] += 2.0 * _contains(norm, _HISTORICAL)
    if lower.startswith(("who was", "when did")) or " in 19" in norm or " in 20" in norm:
        scores["HISTORICAL"] += 2.0  # past-tense question -> history wins
    scores["MATHEMATICAL"] += 3.0 * _math_hits(norm, lower)
    if re.search(r"\d\s*[\+\-\*/x%]\s*\d", lower) or re.search(r"\d+\s*(%|percent)\s*of", lower):
        scores["MATHEMATICAL"] += 4.0
    # Roman Urdu percentage (A3 §4 FU-08, 2026-12-15): "25 ka 20%
    # kitna hota hai?" has no "of" and no "percent" word, so it
    # routed GENERAL_KNOWLEDGE and research answered with a Jon
    # Kelly Kitna dump (the surname "Kitna" matched "kitna"). A
    # "%" after a digit + a question word IS a percentage question.
    # The question word is required so a casual "100% theek hai"
    # never routes to maths.
    if re.search(r"\d\s*%", lower) and _contains(
            norm, ["kitna", "kitni", "kitne", "kya", "kia", "how",
                   "what"]) > 0:
        scores["MATHEMATICAL"] += 4.0
    # Word operator between digits (discipline CD2-LANG-07,
    # 2026-12-15): "what is 15 times 4?" scored MATHEMATICAL only
    # 3.0 (_math_hits) against GENERAL_KNOWLEDGE 3.5 ("what is"
    # +2.0, "?" +1.5) and the "times" word went to research, which
    # answered the New York Times. Digits on BOTH sides make it
    # arithmetic, not a title — "Modern Times" has no digits and
    # is untouched by this rule (R4-R-08).
    if re.search(r"\d\s*(times|plus|minus|divided by|multiplied by|"
                 r"into)\s*\d", lower):
        scores["MATHEMATICAL"] += 4.0
    if re.search(r"\b\d+\s*x\s*[\+\-]\s*\d+\s*=\s*\d+", lower):
        scores["MATHEMATICAL"] += 4.0
    scores["CODING"] += 3.0 * _contains(norm, _CODE)
    scores["TECHNICAL"] += 2.0 * (_contains(norm, _TECH)
                                  + _contains(norm, _TECH_HOWTO))
    scores["EDUCATIONAL"] += 2.0 * _contains(norm, _EDU)
    # A learn-request ("seekhna hai") outranks a bare tech keyword:
    # "Python seekhna hai" is a request to LEARN Python, not a coding
    # question (100-question battery 2026-12-13: it got the dead-end
    # because CODING 3.0 beat EDUCATIONAL 2.0).
    if _contains(norm, _LEARN_WORDS) > 0:
        scores["EDUCATIONAL"] += 2.0
    if not _suppress_creative:
        scores["CREATIVE"] += 3.0 * _contains(norm, _CREATIVE)
    # NOTE (2026-12-15): a form word + request verb does NOT score
    # CREATIVE here — "sher" is deliberately absent from _CREATIVE
    # (it is also a lion), and the FB regression test requires
    # "Mujhe aik sher sunao" to route GENERAL_KNOWLEDGE, with the
    # pipeline's step 5b composing via composer detection whatever
    # the category. The creative-request shape is honoured in step 6
    # below (it must not fall to AMBIGUOUS) instead of here.
    # Definition shape ("song kya hota hai", "geet kya hai") is a
    # FACTUAL question: GK outranks CREATIVE/CASUAL here, so the KB
    # definition answers it (GANA-20, 2026-12-14). Without the
    # boost, suppressing CREATIVE alone left CASUAL on top and the
    # definition got a chat reply instead of the fact.
    if _is_definition:
        scores["GENERAL_KNOWLEDGE"] += 3.0
    scores["MULTILINGUAL"] += 3.0 * _contains(norm, _TRANSLATE)
    # The +2.0 bonus is for a real TRANSLATE request ("translate X
    # into English"), not for chatting IN English: "can we talk in
    # English?" / "practice my English" hit "in english" in
    # _TRANSLATE and outscored the greeting 5.0 to 3.0, so the
    # dictionary answered "'brother' means 'Bhai'" (Round 4 C4T1).
    # The bonus needs a translate/meaning word, not just a language
    # name.
    if _contains(norm, ["translate", "tarjuma", "meaning", "matlab"]) > 0 \
            and any(lang in norm for lang in ("urdu", "english", "hindi",
                                              "arabic", "spanish", "french",
                                              "german", "chinese",
                                              "sindhi")):
        scores["MULTILINGUAL"] += 2.0  # translate/meaning + a named language
    # Bare meaning question (discipline CD-ECHO-05, 2026-12-15):
    # "'acha' ka matlab kya hai?" has "matlab" but no named language,
    # so the +2.0 bonus above never fires and it falls to
    # GENERAL_KNOWLEDGE -> KB miss -> dead-end. A short "X ka matlab"
    # / "meaning of X" question IS a meaning question: route it
    # MULTILINGUAL so the dictionary path answers it. The question
    # must be short (<= 6 words) so a long sentence merely containing
    # "matlab" stays general knowledge.
    if _contains(norm, ["ka matlab", "meaning of"]) > 0 \
            and len(norm.split()) <= 6:
        # 6.0, not 4.0: a bare meaning question is also a definition
        # shape ("acha ka matlab kya hai" -> _is_definition, GK +3.0,
        # plus "?" +1.5 = 4.5). At 4.0 MULTILINGUAL lost by 0.5 and
        # the question dead-ended (CD-ECHO-05, 2026-12-15 local).
        scores["MULTILINGUAL"] += 6.0  # bare meaning question
    if "roman urdu" in lower:
        scores["MULTILINGUAL"] += 4.0  # explicit "answer in Roman Urdu"
    scores["ANALYTICAL"] += 3.0 * _contains(norm, _ANALYTICAL)
    if lower.startswith("compare") or "difference between" in lower or \
            "which is better" in lower:
        scores["ANALYTICAL"] += 3.0  # comparison intent beats topic words

    # 3. Follow-up: short message + pronoun/reference + history present.
    # The guard is by DESIGN (FL-03 Q10): "Phir kya hua?" / "Aur
    # sunao" are casual follow-ups, not references — they carry no
    # pronoun, so they must NOT score FOLLOW_UP (which sent them to
    # the dead-end through the unresolved-reference path). Only a
    # real pronoun/reference ("us ki", "wahan", "it") or a
    # repeat-topic pattern scores here.
    _REFERENCE_WORDS = ["its", "his", "her", "their", "him", "them",
                        # Batch 1b (2026-12-15): the subject pronouns
                        # "he"/"she"/"they" were missing, so "Where is
                        # he now?" (FC-046 EN-01, Imran Khan history)
                        # never scored FOLLOW_UP and the resolver
                        # never saw it — the research subject became
                        # "he now" and returned a song album.
                        "he", "she", "they",
                        "uska", "uski", "iska", "iski", "us ka", "us ke",
                        "us ki", "is ki", "is ka", "is ke", "yeh", "wo",
                        "that", "this", "it", "wahan", "wahaan",
                        # A3 §4 (2026-12-15): the respectful plural
                        # possessive family — "unki" is the pronoun a
                        # user ALWAYS uses for a respected person
                        # (Quaid-e-Azam, Iqbal); it was missing, so
                        # "Unki paidaish kab hui thi?" never scored
                        # FOLLOW_UP and the resolver never saw it.
                        "unka", "unke", "unki", "unko", "unse",
                        "is mein", "us mein"]
    if history and len(text.split()) <= 10 and (
            _contains(norm, _REFERENCE_WORDS) > 0
            or _REPEAT_TOPIC_RE.search(lower)):
        scores["FOLLOW_UP"] += 4.0
        # A message that STARTS with the pronoun ("Wo aaj kal kahan
        # hai?") is a follow-up first — the time word "aaj kal" also
        # scores CURRENT_AFFAIRS +4.0 ("aaj" + "aaj kal") and wins
        # the tie on category order (FC-046 Q103-V1, 2026-12-14: the
        # follow-up went to generic news instead of the Imran Khan
        # KB entry). The pronoun lead breaks the tie.
        if re.match(r"^(wo|us|yeh|is|uska|uski|iska|iski|he|she|they)\b",
                    lower.strip()):
            scores["FOLLOW_UP"] += 1.0
    # A3 §4 slot-change ellipsis (2026-12-15): a short "Aur X?"
    # fragment is a follow-up that swaps ONE slot of the previous
    # question — "Aur Karachi mein?" (city), "Aur 25 ka?" (number),
    # "Aur kal kya tha?" (day). It carries no pronoun, so the rule
    # above never fires, yet it makes no sense standalone. The
    # fragment must carry a real slot (a capitalised word, a digit,
    # or a day word) — bare "Aur sunao" / "Phir kya hua?" have none
    # and stay casual (FL-03 Q10 guard, unchanged).
    if history and len(text.split()) <= 6 and re.match(
            r"^(aur|or)\b", lower.strip()) and (
            re.search(r"\b[A-Z][a-z]{3,}\b", text)
            or re.search(r"\d", text)
            or re.search(r"\b(aaj|kal|parson|pehle|guzishta)\b",
                         lower)):
        scores["FOLLOW_UP"] += 4.0
    # A3 §4 lesson continuation (2026-12-15): "Pehla lesson kya
    # hoga?" after a learning turn is a follow-up about the plan
    # the user just started — the lesson ordinal is the reference.
    if history and re.search(
            r"\b(pehla|agla|dosra|teesra)\s+(lesson|sabak)\b", lower):
        scores["FOLLOW_UP"] += 4.0

    # 4. Mixed language: Urdu script + Latin, or Roman Urdu + English content words.
    if language == "ur" and re.search(r"[a-zA-Z]", text):
        scores["MIXED"] += 2.0
    if language == "ur-Latn" and _contains(norm, _NEWS + _CURRENT) > 0:
        scores["MIXED"] += 1.0

    # 5. Question shape -> general knowledge / educational default.
    # "What is / who is / which is" is a factual question: GENERAL_KNOWLEDGE
    # outranks EDUCATIONAL here (EDUCATIONAL wins for learn-requests like
    # "explain" / "seekhna", not for "what is").
    if lower.startswith(("what is", "what are", "who is", "who are",
                         "which is", "which are", "what's", "who's")):
        scores["GENERAL_KNOWLEDGE"] += 2.0
    if text.endswith("?") or lower.startswith(("what", "who", "which", "when",
                                               "where", "how", "why", "kya",
                                               "kaun", "kab", "kahan", "kis")):
        scores["GENERAL_KNOWLEDGE"] += 1.5
        scores["EDUCATIONAL"] += 1.0
    # A3 Tier A (2026-12-15): "kaise seekhein" (learn-how) and
    # "kaise shuru karein" (how-to-start) are GENERAL_KNOWLEDGE
    # by the Tier A table — they must arrive via the phrase match,
    # not via the GK fall-through, so a later scoring change cannot
    # silently re-route them. "kaise seekhein" is NOT in
    # _TECH_HOWTO (it is learning, not a fix-it).
    if _contains(norm, ["kaise seekhein", "kaise seekhen",
                        "kaise seekhun", "kaise shuru karein",
                        "kaise shuru karen"]) > 0:
        scores["GENERAL_KNOWLEDGE"] += 2.0
    # "Benefit of X" is a factual question (discipline CD2-LANG-09,
    # 2026-12-15): "tell me one benefit of reading books" scored
    # CASUAL_CONVERSATION 3.0 ("tell me" small-talk) and got a chat
    # deflection instead of the benefit. +4.0 beats the casual hit;
    # "what are the benefits of exercise?" is general knowledge too.
    if _contains(norm, ["benefit of", "benefits of"]) > 0:
        scores["GENERAL_KNOWLEDGE"] += 4.0

    best = max(scores, key=lambda c: scores[c])
    best_score = scores[best]

    # 6. Low confidence / no signal -> chat or AMBIGUOUS, never a guess.
    # A message with NO factual subject is conversation, not a
    # question: "TU Kaisa raha ban NY ka safar" (Round 4 S-05) and
    # "bhai mere bhatijay ke liye school bag lena hai" (Round 4 C2T1)
    # went to research and came back as dumps. Only a message WITH
    # a factual subject falls through to GENERAL_KNOWLEDGE. A very
    # short message (<= 2 words) with no signal stays AMBIGUOUS
    # (clarify) — a one-word unknown is not a conversation.
    if best_score <= 0:
        # Creative-request shape (discipline CD2-RV-04, 2026-12-15):
        # "Sher sunao" scores 0 everywhere ("sher" is deliberately
        # absent from _CREATIVE — it is also a lion) but is a real
        # request, never a clarify. It routes GENERAL_KNOWLEDGE so
        # the pipeline's step 5b composes via composer detection
        # (the FB regression test requires exactly this category).
        if _creative_request:
            return RouteDecision("GENERAL_KNOWLEDGE", "question", 0.5,
                                 topic=_extract_topic(text),
                                 language=language)
        if len(text.split()) <= 2:
            return RouteDecision("AMBIGUOUS", "unclear_short", 0.6,
                                 needs_clarification=True, language=language)
        if not _factual_subject(norm):
            # A question in a non-Latin script has no Latin subject
            # to extract — the subject is invisible to
            # _factual_subject, not absent. Sending it to chat
            # routed a medicine question ("ایزوموکس ٹیبلٹ کس گروپ
            # کی ہے؟") to the chat composer instead of the medicine
            # pack (test_azomox_english_and_urdu_script). Script
            # QUESTIONS keep the GENERAL_KNOWLEDGE fallthrough;
            # script STATEMENTS (chat turns) still fall to chat.
            if re.search(r"[\u0600-\u06FF\u0900-\u097F\u0A00-\u0A7F"
                         r"\u0980-\u09FF]", text) and (
                    text.strip().endswith(("?", "؟")) or
                    re.search(r"\b(کس|کیا|کون|کب|کہاں|کونسی|کتنی|"
                              r"کیسے|کدھر)\b", text)):
                return RouteDecision("GENERAL_KNOWLEDGE", "question", 0.5,
                                     topic=_extract_topic(text),
                                     language=language)
            return RouteDecision("CASUAL_CONVERSATION", "chat", 0.6,
                                 language=language)
        return RouteDecision("GENERAL_KNOWLEDGE", "question", 0.5,
                             topic=_extract_topic(text), language=language)

    # Intent label from the winning category.
    intent_map = {
        "GREETING": "greeting",
        "CASUAL_CONVERSATION": "small_talk",
        "MATHEMATICAL": "math",
        "CODING": "coding",
        "CURRENT_AFFAIRS": "news_request",
        "BREAKING_NEWS": "news_request",
        "HISTORICAL": "question",
        "EDUCATIONAL": "learn_request" if _contains(norm, _LEARN_WORDS) > 0 else "question",
        "FOLLOW_UP": "follow_up",
        "ANALYTICAL": "analysis",
        "CREATIVE": "creative",
        "MULTILINGUAL": "translate",
        "TECHNICAL": "question",
        "MIXED": "question",
        "GENERAL_KNOWLEDGE": "question",
        "AMBIGUOUS": "unclear_short",
    }
    intent = intent_map.get(best, "question")
    # Refine casual intent.
    if best == "CASUAL_CONVERSATION":
        if _contains(norm, _JOKE) > 0:
            intent = "joke_request"
        elif _contains(norm, _PRAISE) > 0:
            # Praise is about PAKGPT only when directed at it (a
            # you-word: "aap ne", "tum ne"), a short standalone
            # ("maza aaya", "bohat acha"), or a phrase about the
            # assistant's WORK ("bohat acha kaam kiya" — the test
            # guard test_praise_still_works_for_real_praise). A
            # longer message praising something else ("bhai kal ka
            # match dekha, aakhri over mein kitna maza aaya, dil
            # khush ho gaya" — Round 5 real-conv C16T1) is a CHAT
            # about that thing, never the praise pool ("Shukriya
            # Bhai Jan! Aap ki tareef ka..."), which is a
            # non-sequitur there.
            if _contains(norm, _YOU_WORDS) > 0 \
                    or len(norm.split()) <= 6 \
                    or _contains(norm, _WORK_PRAISE) > 0:
                intent = "praise"
        elif _contains(norm, _COMPLIMENT) > 0:
            # Same rule as praise: a compliment about something else
            # ("achi ghari hai") is a chat about that thing, not a
            # compliment to PakGPT.
            if _contains(norm, _YOU_WORDS) > 0 \
                    or len(norm.split()) <= 6:
                intent = "compliment"
        elif _contains(norm, _FEELINGS) > 0:
            intent = "feelings"
        elif _contains(norm, _DONT_BORE) > 0:
            intent = "dont_bore"
        elif _contains(norm, _ANGER) > 0:
            intent = "anger"
        elif _contains(norm, _NOTHING) > 0:
            intent = "nothing"
        elif _contains(norm, _DONT_KNOW) > 0:
            intent = "acknowledge"
        elif _contains(norm, _FAREWELL) > 0:
            intent = "farewell"
        elif _contains(norm, _DOING) > 0:
            intent = "doing"
        elif _contains(norm, _WHATS_UP) > 0:
            intent = "whats_up"

    confidence = min(0.95, 0.55 + 0.1 * best_score)
    needs_research = best in ("CURRENT_AFFAIRS", "BREAKING_NEWS") or (
        best == "GENERAL_KNOWLEDGE" and _contains(norm, _CURRENT) > 0)
    return RouteDecision(
        category=best,
        intent=intent,
        confidence=round(confidence, 2),
        topic=_extract_topic(text),
        needs_research=needs_research,
        language=language,
    )
