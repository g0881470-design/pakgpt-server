"""Own English -> Roman Urdu / Urdu-script prose translator.

WHY THIS EXISTS (owner order 2026-12-14 ~07:48 PKT, F-C): a Roman
Urdu question must get a Roman Urdu reply — never an English
research dump. The old render_research_summary quoted the English
summary verbatim behind a Roman Urdu lead-in; that IS the leak.

HOW IT WORKS (our own engine — a dictionary + rule rewriter built
by us, no other model, no outside translation service):
  1. A curated English -> Roman Urdu / Urdu-script word dictionary
     (~230 common words: the words research summaries actually use).
  2. Sentence rewriting that turns English order into Roman Urdu
     order, before word translation:
       "X of Y"        -> "Y ki X"      ("price of gold" -> "sona ki qeemat")
       "X is Y"        -> "X Y hai"     (copula moves to the end)
       "X is not Y"    -> "X Y nahi hai"
       "X has Y"       -> "X ke paas Y hai"
       "in/on/at X"    -> "X mein/par"  (preposition becomes postposition)
       "for X"         -> "X ke liye", "with X" -> "X ke saath"
       "a / an / the"  -> dropped
  3. Numbers, currency ($, Rs, PKR), units, dates and capitalised
     proper nouns pass through untouched; unknown words are kept
     as-is (usually a technical term or a name) and counted, so the
     caller knows the coverage.

HONEST SCOPE: this is a first-version rule translator, not a neural
model. It makes ordinary factual prose readable Roman Urdu; it does
not handle idioms, subordinate clauses or rare words. translate()
returns (text, coverage) — coverage is the fraction of content
words that came from the dictionary. The pipeline reports it via
language_gap, never claims fluency.
"""
from __future__ import annotations

import re

# English -> (Roman Urdu, Urdu script). Multi-word phrases first
# (longest match wins at lookup time).
WORDS = {
    # --- multi-word phrases ---
    "prime minister": ("wazeer-e-azam", "وزیر اعظم"),
    "how much": ("kitna", "کتنا"),
    "how many": ("kitne", "کتنے"),
    "per ounce": ("fi ounce", "فی اونس"),
    "per tola": ("fi tola", "فی تولہ"),
    "per gram": ("fi gram", "فی گرام"),
    "per kilogram": ("fi kilo", "فی کلو"),
    "per litre": ("fi litre", "فی لیٹر"),
    "per liter": ("fi litre", "فی لیٹر"),
    "united states": ("America", "امریکہ"),
    "united kingdom": ("Bartania", "برطانیہ"),
    "saudi arabia": ("Saudi Arab", "سعودی عرب"),
    "south africa": ("South Africa", "جنوبی افریقہ"),
    "new zealand": ("New Zealand", "نیوزی لینڈ"),
    "sri lanka": ("Sri Lanka", "سری لنکا"),
    # --- pronouns ---
    "i": ("main", "میں"), "you": ("tum", "تم"), "he": ("wo", "وہ"),
    "she": ("wo", "وہ"), "it": ("ye", "یہ"), "we": ("hum", "ہم"),
    "they": ("wo", "وہ"), "this": ("ye", "یہ"), "that": ("wo", "وہ"),
    "these": ("ye", "یہ"), "those": ("wo", "وہ"),
    "my": ("mera", "میرا"), "your": ("tumhara", "تمہارا"),
    "his": ("uska", "اس کا"), "her": ("uski", "اس کی"),
    "our": ("hamara", "ہمارا"), "their": ("unka", "ان کا"),
    "me": ("mujhe", "مجھے"), "him": ("use", "اسے"),
    "us": ("hamein", "ہمیں"), "them": ("unhein", "انہیں"),
    "who": ("kaun", "کون"), "whom": ("kis ko", "کس کو"),
    "whose": ("kiska", "کس کا"), "which": ("kaunsa", "کونسا"),
    "what": ("kya", "کیا"), "when": ("kab", "کب"),
    "where": ("kahan", "کہاں"), "why": ("kyun", "کیوں"),
    "how": ("kaise", "کیسے"),
    # --- be / have / do ---
    "is": ("hai", "ہے"), "are": ("hain", "ہیں"),
    "was": ("tha", "تھا"), "were": ("thay", "تھے"),
    "be": ("ho", "ہو"), "been": ("raha", "رہا"), "am": ("hoon", "ہوں"),
    "has": ("hai", "ہے"), "have": ("hain", "ہیں"), "had": ("tha", "تھا"),
    "do": ("karo", "کرو"), "does": ("karta hai", "کرتا ہے"),
    "did": ("kiya", "کیا"), "will": ("ga", "گا"),
    "would": ("ga", "گا"), "can": ("sakta hai", "سکتا ہے"),
    "could": ("sakta tha", "سکتا تھا"),
    "should": ("chahiye", "چاہیے"), "must": ("zaroor", "ضرور"),
    "may": ("shayad", "شاید"), "might": ("shayad", "شاید"),
    # --- common verbs (base form) ---
    "go": ("jana", "جانا"), "come": ("aana", "آنا"),
    "say": ("kehna", "کہنا"), "said": ("kaha", "کہا"),
    "tell": ("batana", "بتانا"), "make": ("banana", "بنانا"),
    "take": ("lena", "لینا"), "give": ("dena", "دینا"),
    "see": ("dekhna", "دیکھنا"), "know": ("janna", "جاننا"),
    "think": ("sochna", "سوچنا"), "want": ("chahna", "چاہنا"),
    "need": ("zaroorat", "ضرورت"), "use": ("istemaal", "استعمال"),
    "find": ("dhoondna", "ڈھونڈنا"), "ask": ("poochna", "پوچھنا"),
    "work": ("kaam", "کام"), "live": ("rehna", "رہنا"),
    "play": ("khelna", "کھیلنا"), "read": ("parhna", "پڑھنا"),
    "write": ("likhna", "لکھنا"), "eat": ("khana", "کھانا"),
    "drink": ("peena", "پینا"), "sleep": ("sona", "سونا"),
    "buy": ("khareedna", "خریدنا"), "sell": ("bechna", "بیچنا"),
    "learn": ("seekhna", "سیکھنا"), "teach": ("sikhana", "سکھانا"),
    "help": ("madad", "مدد"), "like": ("pasand", "پسند"),
    "love": ("mohabbat", "محبت"), "speak": ("bolna", "بولنا"),
    "talk": ("baat", "بات"), "listen": ("sunna", "سننا"),
    "watch": ("dekhna", "دیکھنا"), "open": ("kholna", "کھولنا"),
    "close": ("band", "بند"), "start": ("shuru", "شروع"),
    "stop": ("rukna", "رکنا"), "end": ("khatam", "ختم"),
    "happen": ("hona", "ہونا"), "become": ("banna", "بننا"),
    "get": ("milna", "ملنا"), "keep": ("rakhna", "رکھنا"),
    "put": ("rakhna", "رکھنا"), "mean": ("matlab", "مطلب"),
    "try": ("koshish", "کوشش"), "call": ("bulana", "بلانا"),
    "move": ("hilna", "ہلنا"), "run": ("bhagna", "بھاگنا"),
    "walk": ("chalna", "چلنا"), "sit": ("baithna", "بیٹھنا"),
    "stand": ("khara", "کھڑا"), "fall": ("girna", "گرنا"),
    "grow": ("barhna", "بڑھنا"), "change": ("badalna", "بدلنا"),
    "increase": ("barhna", "بڑھنا"), "decrease": ("kam hona", "کم ہونا"),
    "rise": ("barhna", "بڑھنا"), "show": ("dikhana", "دکھانا"),
    "include": ("shamil", "شامل"), "contain": ("rakhna", "رکھنا"),
    "produce": ("banana", "بنانا"), "provide": ("dena", "دینا"),
    "announce": ("elaan", "اعلان"), "report": ("report", "رپورٹ"),
    "reach": ("pohanchna", "پہنچنا"), "win": ("jeetna", "جیتنا"),
    "lose": ("haarna", "ہارنا"), "cost": ("qeemat", "قیمت"),
    "pay": ("ada karna", "ادا کرنا"), "save": ("bachana", "بچانا"),
    "check": ("check", "چیک"),
    # --- nouns: money, prices, time ---
    "price": ("qeemat", "قیمت"), "rate": ("rate", "ریٹ"),
    "value": ("qeemat", "قیمت"), "cost": ("qeemat", "قیمت"),
    "gold": ("sona", "سونا"), "silver": ("chandi", "چاندی"),
    "dollar": ("dollar", "ڈالر"), "money": ("paisa", "پیسہ"),
    "market": ("bazaar", "بازار"), "trade": ("tijarat", "تجارت"),
    "business": ("karobar", "کاروبار"), "job": ("naukri", "نوکری"),
    "day": ("din", "دن"), "today": ("aaj", "آج"),
    "yesterday": ("kal", "کل"), "tomorrow": ("kal", "کل"),
    "time": ("waqt", "وقت"), "year": ("saal", "سال"),
    "month": ("mahina", "مہینہ"), "week": ("hafta", "ہفتہ"),
    "morning": ("subah", "صبح"), "night": ("raat", "رات"),
    "evening": ("shaam", "شام"), "afternoon": ("dopahar", "دوپہر"),
    "date": ("tareekh", "تاریخ"),
    # --- nouns: people, places, things ---
    "people": ("log", "لوگ"), "person": ("aadmi", "آدمی"),
    "man": ("aadmi", "آدمی"), "woman": ("aurat", "عورت"),
    "child": ("bacha", "بچہ"), "children": ("bachay", "بچے"),
    "country": ("mulk", "ملک"), "city": ("shehar", "شہر"),
    "world": ("duniya", "دنیا"), "water": ("pani", "پانی"),
    "food": ("khana", "کھانا"), "house": ("ghar", "گھر"),
    "home": ("ghar", "گھر"), "school": ("school", "سکول"),
    "book": ("kitab", "کتاب"), "car": ("gari", "گاڑی"),
    "phone": ("phone", "فون"), "news": ("khabar", "خبر"),
    "weather": ("mausam", "موسم"), "rain": ("barish", "بارش"),
    "sun": ("suraj", "سورج"), "moon": ("chand", "چاند"),
    "star": ("sitara", "ستارہ"), "earth": ("zameen", "زمین"),
    "sky": ("aasman", "آسمان"), "sea": ("samundar", "سمندر"),
    "river": ("darya", "دریا"), "mountain": ("pahar", "پہاڑ"),
    "tree": ("darakht", "درخت"), "flower": ("phool", "پھول"),
    "animal": ("janwar", "جانور"), "bird": ("parinda", "پرندہ"),
    "dog": ("kutta", "کتا"), "cat": ("billi", "بلی"),
    "health": ("sehat", "صحت"), "doctor": ("doctor", "ڈاکٹر"),
    "hospital": ("hospital", "ہسپتال"), "medicine": ("dawai", "دوا"),
    "disease": ("beemari", "بیماری"),
    "government": ("hukumat", "حکومت"), "president": ("sadr", "صدر"),
    "minister": ("wazeer", "وزیر"), "leader": ("rehnuma", "رہنما"),
    "army": ("fauj", "فوج"), "police": ("police", "پولیس"),
    "war": ("jang", "جنگ"), "peace": ("aman", "امن"),
    "history": ("tareekh", "تاریخ"), "science": ("science", "سائنس"),
    "music": ("mausiqi", "موسیقی"), "song": ("gaana", "گانا"),
    "film": ("film", "فلم"), "game": ("khel", "کھیل"),
    # Loanword adjectives, used as-is in Roman Urdu (a "romantic
    # musical film" stays one language, not half-translated).
    "romantic": ("romantic", "رومانٹک"),
    "musical": ("musical", "میوزیکل"),
    "sport": ("khel", "کھیل"), "match": ("match", "میچ"),
    "team": ("team", "ٹیم"), "player": ("khiladi", "کھلاڑی"),
    "question": ("sawal", "سوال"), "answer": ("jawab", "جواب"),
    "problem": ("masla", "مسئلہ"), "solution": ("hal", "حل"),
    "way": ("tareeqa", "طریقہ"), "thing": ("cheez", "چیز"),
    "place": ("jagah", "جگہ"), "family": ("khandan", "خاندان"),
    "friend": ("dost", "دوست"), "brother": ("bhai", "بھائی"),
    "sister": ("behen", "بہن"), "father": ("baap", "باپ"),
    "mother": ("maa", "ماں"), "son": ("beta", "بیٹا"),
    "daughter": ("beti", "بیٹی"), "name": ("naam", "نام"),
    "number": ("number", "نمبر"), "study": ("parhai", "پڑھائی"),
    "exam": ("imtehan", "امتحان"), "student": ("talib-e-ilm", "طالب علم"),
    "teacher": ("ustaad", "استاد"), "lesson": ("sabaq", "سبق"),
    "language": ("zuban", "زبان"), "english": ("angrezi", "انگریزی"),
    "urdu": ("urdu", "اردو"),
    # Research-summary words (F-C: these appear in almost every
    # researched answer, so they must translate).
    "capital": ("dar-ul-hukumat", "دارالحکومت"),
    "population": ("abadi", "آبادی"),
    "precious": ("qeemti", "قیمتی"), "metal": ("dhaat", "دھات"),
    "rupee": ("rupay", "روپے"), "rupees": ("rupay", "روپے"),
    "percent": ("feesad", "فیصد"),
    # --- adjectives ---
    "good": ("acha", "اچھا"), "bad": ("bura", "برا"),
    "big": ("bara", "بڑا"), "small": ("chota", "چھوٹا"),
    "new": ("naya", "نیا"), "old": ("purana", "پرانا"),
    "hot": ("garam", "گرم"), "cold": ("thanda", "ٹھنڈا"),
    "beautiful": ("khoobsurat", "خوبصورت"),
    "important": ("zaroori", "ضروری"), "easy": ("aasaan", "آسان"),
    "hard": ("mushkil", "مشکل"), "fast": ("tez", "تیز"),
    "slow": ("ahista", "آہستہ"), "high": ("uncha", "اونچا"),
    "low": ("neecha", "نیچا"), "strong": ("mazboot", "مضبوط"),
    "weak": ("kamzor", "کمزور"), "happy": ("khush", "خوش"),
    "sad": ("udaas", "اداس"), "rich": ("ameer", "امیر"),
    "poor": ("ghareeb", "غریب"), "long": ("lamba", "لمبا"),
    "short": ("chota", "چھوٹا"), "large": ("bara", "بڑا"),
    "great": ("azeem", "عظیم"), "best": ("behtareen", "بہترین"),
    "first": ("pehla", "پہلا"), "last": ("aakhri", "آخری"),
    "next": ("agla", "اگلا"), "current": ("maujooda", "موجودہ"),
    "latest": ("taaza", "تازہ"), "daily": ("rozana", "روزانہ"),
    "free": ("muft", "مفت"), "full": ("poora", "پورا"),
    "empty": ("khali", "خالی"), "open": ("khula", "کھلا"),
    "closed": ("band", "بند"), "true": ("sach", "سچ"),
    "false": ("jhoot", "جھوٹ"), "right": ("theek", "ٹھیک"),
    "wrong": ("ghalat", "غلط"), "same": ("aik jaisa", "ایک جیسا"),
    "different": ("alag", "الگ"), "possible": ("mumkin", "ممکن"),
    "impossible": ("namumkin", "ناممکن"), "famous": ("mashhoor", "مشہور"),
    "popular": ("maqbool", "مقبول"), "local": ("muqami", "مقامی"),
    "national": ("qomi", "قومی"),
    "international": ("bain-ul-aqwami", "بین الاقوامی"),
    "public": ("awami", "عوامی"), "private": ("zaati", "ذاتی"),
    "main": ("aham", "اہم"), "special": ("khaas", "خاص"),
    "common": ("aam", "عام"), "simple": ("seedha", "سیدھا"),
    "difficult": ("mushkil", "مشکل"), "ready": ("tayyar", "تیار"),
    "sure": ("yaqeen", "یقین"), "safe": ("mehfooz", "محفوظ"),
    "dangerous": ("khatarnaak", "خطرناک"),
    "healthy": ("sehatmand", "صحت مند"), "sick": ("beemar", "بیمار"),
    "young": ("jawan", "جوان"),
    # --- connectors / adverbs ---
    "and": ("aur", "اور"), "or": ("ya", "یا"), "but": ("lekin", "لیکن"),
    "because": ("kyunke", "کیونکہ"), "then": ("phir", "پھر"),
    "now": ("ab", "اب"), "very": ("bohat", "بہت"),
    "also": ("bhi", "بھی"), "only": ("sirf", "صرف"),
    "always": ("hamesha", "ہمیشہ"), "never": ("kabhi nahi", "کبھی نہیں"),
    "sometimes": ("kabhi kabhi", "کبھی کبھی"),
    "here": ("yahan", "یہاں"), "there": ("wahan", "وہاں"),
    "if": ("agar", "اگر"), "so": ("is liye", "اس لیے"),
    "as": ("jaisa", "جیسا"), "than": ("se", "سے"),
    "more": ("zyada", "زیادہ"), "most": ("sab se zyada", "سب سے زیادہ"),
    "less": ("kam", "کم"), "much": ("bohat", "بہت"),
    "many": ("bohat", "بہت"), "few": ("kuch", "کچھ"),
    "some": ("kuch", "کچھ"), "any": ("koi", "کوئی"),
    "all": ("sab", "سب"), "every": ("har", "ہر"),
    "each": ("har", "ہر"), "both": ("dono", "دونوں"),
    "no": ("nahi", "نہیں"), "not": ("nahi", "نہیں"),
    "yes": ("haan", "ہاں"), "please": ("meherbani", "مہربانی"),
    "thanks": ("shukriya", "شکریہ"),
    "still": ("abhi bhi", "ابھی بھی"), "already": ("pehle se", "پہلے سے"),
    "yet": ("abhi tak", "ابھی تک"), "just": ("bas", "بس"),
    "again": ("dobara", "دوبارہ"), "once": ("aik baar", "ایک بار"),
    "twice": ("do baar", "دو بار"),
    "however": ("lekin", "لیکن"), "therefore": ("is liye", "اس لیے"),
    # --- prepositions (translated in place by the swap rules) ---
    "in": ("mein", "میں"), "on": ("par", "پر"), "at": ("par", "پر"),
    "to": ("ko", "کو"), "from": ("se", "سے"),
    "for": ("ke liye", "کے لیے"), "with": ("ke saath", "کے ساتھ"),
    "of": ("ki", "کی"), "by": ("se", "سے"),
    "about": ("ke bare mein", "کے بارے میں"),
    "after": ("ke baad", "کے بعد"), "before": ("se pehle", "سے پہلے"),
    "between": ("ke darmiyan", "کے درمیان"),
    "under": ("ke neeche", "کے نیچے"), "over": ("ke upar", "کے اوپر"),
    "into": ("mein", "میں"), "through": ("se", "سے"),
    "during": ("ke doran", "کے دوران"),
    "without": ("ke baghair", "کے بغیر"),
    "against": ("ke khilaf", "کے خلاف"),
    "per": ("fi", "فی"), "via": ("ke zariye", "کے ذریعے"),
    # --- numbers ---
    "one": ("aik", "ایک"), "two": ("do", "دو"), "three": ("teen", "تین"),
    "four": ("chaar", "چار"), "five": ("paanch", "پانچ"),
    "six": ("chhe", "چھ"), "seven": ("saat", "سات"),
    "eight": ("aath", "آٹھ"), "nine": ("nau", "نو"),
    "ten": ("das", "دس"), "eleven": ("gyarah", "گیارہ"),
    "twelve": ("barah", "بارہ"), "twenty": ("bees", "بیس"),
    "thirty": ("tees", "تیس"), "forty": ("chalees", "چالیس"),
    "fifty": ("pachaas", "پچاس"), "hundred": ("sau", "سو"),
    "thousand": ("hazaar", "ہزار"), "million": ("das lakh", "دس لاکھ"),
    "billion": ("arab", "ارب"), "second": ("doosra", "دوسرا"),
    "third": ("teesra", "تیسرا"),
}

# Copula forms -> Roman Urdu (moved to clause end by the rewriter).
_COPULA = {"is": "hai", "are": "hain", "was": "tha", "were": "thay",
           "am": "hoon"}
_COPULA_SCRIPT = {"is": "ہے", "are": "ہیں", "was": "تھا",
                  "were": "تھے", "am": "ہوں"}
# Preposition -> postposition (the noun phrase moves before it).
# "per" keeps order ("fi ounce"), handled separately.
_PREP = {"in", "on", "at", "from", "to", "with", "for", "about",
         "after", "before", "between", "under", "over", "into",
         "through", "during", "without", "against", "via", "by"}
# Articles are dropped.
_ARTICLES = {"a", "an", "the"}
# Clause boundaries for the noun-phrase scans.
_BOUNDARY = {".", "!", "?", ",", ";", ":", "(", ")", '"', "'", "—", "-", "–"}
_VERBS = set()
for _w in ("go come say tell make take give see know think want need use "
           "find ask work live play read write eat drink sleep buy sell "
           "learn teach help like love speak talk listen watch open close "
           "start stop end happen become get keep put mean try call move "
           "run walk sit stand fall grow change increase decrease rise "
           "show include contain produce provide announce report reach "
           "win lose cost pay save check").split():
    _VERBS.add(_w)


# Common past-tense verb forms -> Roman Urdu (checked before the
# morphology fallback, so "was played" becomes "khela gaya tha",
# not "khelna tha").
_PAST = {
    "rose": ("barh gaya", "بڑھ گیا"), "fell": ("gir gaya", "گر گیا"),
    "increased": ("barh gaya", "بڑھ گیا"),
    "decreased": ("kam ho gaya", "کم ہو گیا"),
    "played": ("khela gaya", "کھیلا گیا"),
    "written": ("likha gaya", "لکھا گیا"),
    # fix/casual-chat-router (2026-12-20): film/song credit verbs.
    # The phone failure's mangled sentence ("likha gaya hai,
    # directed, aur produced Yash Chopra se") was a stitched
    # fragment: "written" translated but "directed"/"produced"
    # passed through in English. A composed research answer must
    # come back as full sentences in ONE language — no English
    # verbs left mid-sentence. Same passive register as "written".
    "directed": ("direct kiya gaya", "ڈائریکٹ کیا گیا"),
    "produced": ("produce kiya gaya", "پروڈیوس کیا گیا"),
    "composed": ("compose kiya gaya", "کمپوز کیا گیا"),
    "sung": ("gaya", "گایا"),
    "released": ("release hui", "ریلیز ہوئی"),
    "made": ("banaya gaya", "بنایا گیا"),
    "built": ("banaya gaya", "بنایا گیا"),
    "announced": ("elaan kiya gaya", "اعلان کیا گیا"),
    "reported": ("bataya gaya", "بتایا گیا"),
    "won": ("jeeta", "جیتا"), "lost": ("haara", "ہارا"),
    "met": ("mila", "ملا"), "said": ("kaha", "کہا"),
    "told": ("bataya", "بتایا"), "gave": ("diya", "دیا"),
    "took": ("liya", "لیا"), "came": ("aaya", "آیا"),
    "went": ("gaya", "گیا"), "saw": ("dekha", "دیکھا"),
    "got": ("mila", "ملا"), "found": ("mila", "ملا"),
    "became": ("ban gaya", "بن گیا"), "left": ("chhor diya", "چھوڑ دیا"),
    "felt": ("mehsoos kiya", "محسوس کیا"),
    "brought": ("laya", "لایا"), "began": ("shuru hua", "شروع ہوا"),
    "kept": ("rakha", "رکھا"), "held": ("rakha", "رکھا"),
    "wrote": ("likha", "لکھا"), "stood": ("khara raha", "کھڑا رہا"),
    "heard": ("suna", "سنا"), "meant": ("matlab tha", "مطلب تھا"),
    "set": ("rakha", "رکھا"), "paid": ("ada kiya", "ادا کیا"),
    "sat": ("baitha", "بیٹھا"), "spoke": ("bola", "بولا"),
    "led": ("rehnumai ki", "رہنمائی کی"),
    "understood": ("samjha", "سمجھا"), "watched": ("dekha", "دیکھا"),
    "drove": ("chalaya", "چلایا"), "wore": ("pehna", "پہنا"),
    "broke": ("toota", "ٹوٹا"), "chose": ("chuna", "چنا"),
    "woke": ("jaaga", "جاگا"), "drew": ("banaya", "بنایا"),
    "flew": ("ura", "اڑا"), "grew": ("barha", "بڑھا"),
    "threw": ("phenka", "پھینکا"), "caught": ("pakra", "پکڑا"),
    "bought": ("khareeda", "خریدا"), "taught": ("sikhaya", "سکھایا"),
    "sold": ("becha", "بیچا"), "sent": ("bheja", "بھیجا"),
    "spent": ("guzara", "گزارا"), "cut": ("kaata", "کاٹا"),
    "hit": ("mara", "مارا"), "ran": ("bhaga", "بھاگا"),
    "ate": ("khaya", "کھایا"), "drank": ("piya", "پیا"),
    "slept": ("soya", "سویا"), "read": ("parha", "پڑھا"),
}
# Time adverbs end a noun phrase ("in markets today" -> the NP is
# "markets", "today" is not part of it).
_TIME_WORDS = {"today", "yesterday", "tomorrow", "now", "daily",
               "currently", "recently", "already", "yet", "still"}


# Roman words the rewriter itself inserts ("ki" from the of-swap,
# "mein" from the prep swap, "nahi" from the negation) — they need
# script forms too, or a script reply leaks Roman words.
_ROMAN_SCRIPT = {"ki": "کی", "ka": "کا", "ke": "کے", "mein": "میں",
                 "par": "پر", "se": "سے", "ko": "کو", "hai": "ہے",
                 "hain": "ہیں", "tha": "تھا", "thay": "تھے",
                 "hoon": "ہوں", "nahi": "نہیں", "paas": "پاس",
                 "liye": "لیے", "saath": "ساتھ", "baad": "بعد",
                 "pehle": "پہلے", "neeche": "نیچے", "upar": "اوپر",
                 "darmiyan": "درمیان", "doran": "دوران",
                 "baghair": "بغیر", "khilaf": "خلاف", "zariye": "ذریعے",
                 "bare": "بارے"}


def _is_number(tok: str) -> bool:
    t = tok.replace(",", "").replace(".", "").replace("%", "")
    return t.isdigit() or bool(re.match(r"^\$?\d", tok))


def _split_sentences(text: str):
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    return [p for p in parts if p.strip()]


def _tokenize(sentence: str):
    """Words, numbers/currency and punctuation as separate tokens.

    The word class is Latin-1 aware (À-ÖØ-öø-ÿ): a name like
    "Zafón" must stay ONE token, or the translator splits it into
    "Zaf ó n" and corrupts the name in every translated answer."""
    return re.findall(r"\$[\d,]+(?:\.\d+)?|\d[\d,]*(?:\.\d+)?%?|[A-Za-zÀ-ÖØ-öø-ÿ']+|[^\sA-Za-zÀ-ÖØ-öø-ÿ0-9$]", sentence)


def _np_end(tokens, i):
    """End index (exclusive) of the noun phrase starting at i: words,
    numbers and adjectives until a verb, preposition, copula,
    article or punctuation. Past-tense verbs and time adverbs end
    the phrase too ("met the President" is not part of "Pakistan";
    "today" is not part of "markets")."""
    j = i
    while j < len(tokens):
        t = tokens[j].lower()
        if t in _BOUNDARY or t in _PREP or t in _COPULA or t in _ARTICLES:
            break
        if t in _VERBS or t in _PAST or t in _TIME_WORDS or t in (
                "is", "are", "was", "were", "has", "have",
                "will", "would", "can", "could", "and", "or",
                "but", "that", "which", "who", "when"):
            break
        if len(t) > 3 and t.endswith("ed"):
            break
        j += 1
    return j


def _apply_of_swap(tokens):
    """'X of Y' -> 'Y ki X'. Skipped when Y starts with a number or
    currency ('price of $3,753' means price = $3,753, not possession)
    — there 'of' is simply dropped."""
    out = list(tokens)
    i = 0
    while i < len(out):
        if out[i].lower() != "of":
            i += 1
            continue
        # NP before "of": walk back over words/numbers.
        s = i - 1
        while s >= 0 and out[s].lower() not in _BOUNDARY \
                and out[s].lower() not in _PREP \
                and out[s].lower() not in _COPULA \
                and out[s].lower() not in _ARTICLES \
                and out[s].lower() not in ("and", "or", "but", "that",
                                           "which", "who", "when",
                                           "has", "have", "will"):
            s -= 1
        before = out[s + 1:i]
        start = i + 1
        if start < len(out) and out[start].lower() in _ARTICLES:
            start += 1  # "price of the gold" — the article is dropped
        after_end = _np_end(out, start)
        after = out[start:after_end]
        if not before or not after:
            i += 1
            continue
        if _is_number(after[0]) or after[0].startswith("$"):
            out = out[:i] + out[i + 1:]
            continue
        out = out[:s + 1] + after + ["ki"] + before + out[after_end:]
        i = s + 1 + len(after) + 1 + len(before)
    return out


def _apply_copula(tokens):
    """Move a copula (is/are/was/were) to the clause end; 'there is'
    drops 'there'. 'X is not Y' -> 'X Y nahi <copula>'."""
    out = list(tokens)
    i = 0
    while i < len(out):
        if out[i].lower() not in _COPULA:
            i += 1
            continue
        cop = out[i]
        if i > 0 and out[i - 1].lower() == "there":
            del out[i - 1]
            i -= 1
        neg = False
        j = i + 1
        if j < len(out) and out[j].lower() in ("not", "n't"):
            neg = True
            j += 1
        # Clause end: next punctuation or end of tokens.
        end = i
        while end < len(out) and out[end] not in (".", "!", "?", ",", ";", ":"):
            end += 1
        moved = out[i:j]
        del out[i:j]
        end -= len(moved)
        insert = (["nahi"] if neg else []) + [cop]
        out[end:end] = insert
        i = end + len(insert)
    return out


def _apply_has(tokens):
    """'X has Y' -> 'X ke paas Y hai'."""
    out = list(tokens)
    i = 0
    while i < len(out):
        if out[i].lower() not in ("has", "have"):
            i += 1
            continue
        # Subject = tokens before, back to a boundary.
        s = i - 1
        while s >= 0 and out[s].lower() not in _BOUNDARY \
                and out[s].lower() not in _PREP:
            s -= 1
        out = out[:i] + ["ke", "paas"] + out[i:]
        # Move "has/have" (now shifted) to clause end as "hai/hain".
        j = i + 2
        end = j
        while end < len(out) and out[end] not in (".", "!", "?", ",", ";", ":"):
            end += 1
        has_tok = out[j]
        del out[j]
        end -= 1
        out[end:end] = ["hai" if has_tok.lower() == "has" else "hain"]
        i = end + 1
    return out


def _apply_prep_swap(tokens):
    """'PREP NP' -> 'NP POSTPOSITION'. 'per NP' keeps order
    ('fi ounce'). 'on <date>' uses 'ko'."""
    out = list(tokens)
    i = 0
    while i < len(out):
        t = out[i].lower()
        if t not in _PREP:
            i += 1
            continue
        start = i + 1
        if start < len(out) and out[start].lower() in _ARTICLES:
            start += 1  # "in the city" — the article is dropped
        end = _np_end(out, start)
        np = out[start:end]
        if not np:
            i += 1
            continue
        post = WORDS.get(t, (t, t))[0]
        if t == "on" and _is_number(np[0]):
            post = "ko"
        out = out[:i] + np + [post] + out[end:]
        i += len(np) + 1
    return out


def _translate_word(tok: str, script: bool):
    """One token -> Roman Urdu (or script). Returns (word, known)."""
    low = tok.lower()
    if low in _ARTICLES:
        return "", True
    if _is_number(tok) or tok.startswith("$"):
        return tok, True
    if low in WORDS:
        return WORDS[low][1 if script else 0], True
    if low in _ROMAN_SCRIPT:
        # A postposition the rewriter inserted ("ki", "mein", "hai"):
        # it IS the translation — known in both scripts.
        return (_ROMAN_SCRIPT[low] if script else low), True
    if low in _PAST:
        return _PAST[low][1 if script else 0], True
    if low in ("fi", "ounce", "tola", "gram", "kilo", "litre", "liter"):
        _UNITS = {"fi": ("fi", "فی"), "ounce": ("ounce", "اونس"),
                  "tola": ("tola", "تولہ"), "gram": ("gram", "گرام"),
                  "kilo": ("kilo", "کلو"), "litre": ("litre", "لیٹر"),
                  "liter": ("litre", "لیٹر")}
        return _UNITS[low][1 if script else 0], True
    # Morphology fallback: -s / -es / -ed / -ing on a known base.
    for suffix, tail in (("ies", "y"), ("es", ""), ("s", ""),
                         ("ing", ""), ("ed", "")):
        if low.endswith(suffix) and len(low) > len(suffix) + 1:
            base = low[:-len(suffix)] + tail
            if base in WORDS:
                return WORDS[base][1 if script else 0], True
    # Capitalised words are names/places — keep as-is.
    if tok[:1].isupper():
        return tok, True
    return tok, False


def _join(words):
    text = " ".join(w for w in words if w)
    text = re.sub(r"\s+([.,!?;:])", r"\1", text)
    text = re.sub(r"\s+'", "'", text)
    return text


# ---------------------------------------------------------------------------
# Deploy G — G2: proper-noun preservation (no-mangle).
#
# The "of"-swap scrambles multi-word proper nouns: "The Shadow of
# the Wind" became "Wind ki Shadow", "The Name of the Rose" lost
# its title shape. A title is not a phrase to rearrange — it is a
# NAME, and names stay verbatim in every language.
#
# Rule: protect a span when it is (a) a quoted span ('...' / "..."),
# (b) 3+ capitalised words (with optional connectors), or (c) 2
# capitalised words joined by a connector (of/with/and/de/van/von).
# A 2-word span with NO connector ("In Lahore", "Umberto Eco") is
# NOT protected — those are already handled correctly word by word
# (preposition swap / capitalised-keep), and protecting them would
# freeze the preposition ("In Lahore" would stay English "In").
# ---------------------------------------------------------------------------

_CAP = r"[A-Z][A-Za-zÀ-ÖØ-öø-ÿ'’.\-]*"
_CONN = r"(?:of|the|and|de|van|von|with|al|bin)"
_PROPER_SPAN_RE = re.compile(
    rf"\b{_CAP}(?:\s+{_CAP}|\s+(?:{_CONN}\s+){{1,2}}{_CAP})+")
_QUOTED_SPAN_RE = re.compile(r"'[^']{2,80}'|\"[^\"]{2,80}\"")
_CONN_WORDS = {"of", "the", "and", "de", "van", "von", "with", "al",
              "bin"}
# Connectors that by THEMSELVES make a 2-word span a title/name
# ("War of the Worlds", "Osama bin Laden"). "and" / "the" do NOT
# qualify: "Karachi and Pakistan" is ordinary prose — its "and"
# must still translate to "aur" (FC regression, 2026-12-16). A
# 3+-capital span is protected by the count rule regardless.
_TITLE_CONN_WORDS = {"of", "with", "de", "van", "von", "al", "bin"}


def _protect_proper_nouns(sentence: str):
    """Replace proper-noun spans with inert placeholder tokens.
    Returns (protected_sentence, restore_fn). Placeholders are
    letters-only and capitalised, so _tokenize keeps each as one
    token, the swap passes leave it alone, and _translate_word
    keeps it as-is (capitalised = name)."""
    spans = []

    def _mark(m):
        spans.append(m.group(0))
        return "\x00%d\x00" % (len(spans) - 1)

    def _mark_span(span: str) -> str:
        spans.append(span)
        return "\x00%d\x00" % (len(spans) - 1)

    # Quoted spans first (a quote IS a title by definition).
    text = _QUOTED_SPAN_RE.sub(_mark, sentence)

    def _mark_run(m):
        span = m.group(0)
        # The span regex's word class admits "." (initials like
        # "H. G. Wells") — so a sentence-final period is swallowed
        # into the span ("Zafón.") and restored mid-sentence as
        # "Zafón. se tha". The trailing sentence punctuation is
        # NOT part of the name: keep it outside the marker.
        trail = ""
        while span and span[-1] in ".,;:":
            trail = span[-1] + trail
            span = span[:-1]
        words = re.findall(r"[A-Za-zÀ-ÖØ-öø-ÿ]+", span)
        caps = [w for w in words if w[:1].isupper()]
        # Deploy G — G2: the 2-word title rule uses
        # _TITLE_CONN_WORDS, NOT _CONN_WORDS. "and" / "the" must
        # NOT qualify — "Karachi and Pakistan" is ordinary prose
        # and its "and" must still translate to "aur" (FC
        # regression, 2026-12-16: the span was frozen and "and"
        # stayed English). Only a title connector (of/with/de/van/
        # von/al/bin) makes a 2-cap span a name by itself.
        has_conn = any(w.lower() in _TITLE_CONN_WORDS for w in words)
        if len(caps) >= 3 or (len(caps) >= 2 and has_conn):
            return _mark_span(span) + trail
        return m.group(0)

    text = _PROPER_SPAN_RE.sub(_mark_run, text)

    def _placeholder(i: int) -> str:
        # Letters-only, capitalised — one token under _tokenize.
        s = ""
        n = i
        while True:
            s = chr(ord("a") + n % 26) + s
            n = n // 26 - 1
            if n < 0:
                break
        return "Zqxproper" + s

    table = {_placeholder(i): span for i, span in enumerate(spans)}
    protected = re.sub(r"\x00(\d+)\x00",
                       lambda m: _placeholder(int(m.group(1))), text)

    def _restore(out: str) -> str:
        for ph, span in table.items():
            out = out.replace(ph, span)
        return out

    return protected, _restore


def translate(text: str, lang: str = "ur-Latn"):
    """Translate English prose to Roman Urdu (ur-Latn) or Urdu script
    (ur). Returns (translated_text, coverage) where coverage is the
    fraction of content words that came from the dictionary (names,
    numbers and currency do not count against it)."""
    if not text or not text.strip():
        return "", 1.0
    script = (lang == "ur")
    sentences = []
    known = 0
    total = 0
    for sent in _split_sentences(text):
        # Deploy G — G2: proper nouns are protected BEFORE the swap
        # passes and restored after joining, so a title survives
        # translation verbatim.
        sent, _restore = _protect_proper_nouns(sent)
        tokens = _tokenize(sent)
        # Order matters: the preposition swap runs BEFORE the copula
        # move, or the predicate adjective lands inside the "in"
        # phrase ("in Lahore is hot" -> "Lahore hot mein").
        tokens = _apply_of_swap(tokens)
        tokens = _apply_prep_swap(tokens)
        tokens = _apply_copula(tokens)
        tokens = _apply_has(tokens)
        # Multi-word phrases: re-join tokens and match longest first.
        joined = " ".join(tokens)
        for phrase in sorted(
                (p for p in WORDS if " " in p), key=len, reverse=True):
            if phrase in joined.lower():
                joined = re.sub(r"\b" + re.escape(phrase) + r"\b",
                                WORDS[phrase][1 if script else 0],
                                joined, flags=re.I)
        words = []
        for tok in joined.split(" "):
            if not tok:
                continue
            if tok in (".", "!", "?", ",", ";", ":"):
                words.append(tok)
                continue
            if re.match(r"^[\W_]+$", tok):
                words.append(tok)
                continue
            w, k = _translate_word(tok, script)
            if w:
                words.append(w)
            if re.match(r"^[A-Za-z']+$", tok):
                total += 1
                if k:
                    known += 1
        s = _join(words)
        s = _restore(s)
        if s:
            sentences.append(s[0].upper() + s[1:] if s[:1].islower() else s)
    coverage = (known / total) if total else 1.0
    return " ".join(sentences), round(coverage, 2)
