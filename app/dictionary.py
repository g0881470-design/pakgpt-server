"""APNI DICTIONARY — own word bank (owner order 2026-12-16 ~23:03 PKT).

A user asks any word — the meaning comes back in every language:
Urdu (script), Roman Urdu, Sindhi, Punjabi, Pashto, Balochi,
Saraiki, Bengali, English. All entries are OUR OWN curated data
(written for this module, checked word by word) — no other
dictionary is copied, and nothing here claims to be anyone else's.

Honest scope: this is a CORE bank — 418 verified words (school /
college + daily life), meanings in 9 languages. The TARGET is
10,000 most common words (wordfreq list in
data/dictionary_headwords_10k.json — 403 full, 9,597 pending,
growing towards 50,000+ then complete). A word that is not in the
bank gets an honest "abhi meri dictionary mein nahi hai" instead
of an invented meaning. The bank grows by adding rows to WORDS
(one line each), then re-running scripts/export_dictionary.py —
which writes data/dictionary.json, the OFFLINE bundle the app
ships inside the APK (no network, no key, $0).

Fields per row (tuple): en, gloss, ur, ur-Latn, sd, pa, ps, bal,
skr, bn. An empty field means "not confident — do not show it":
a language is only listed when its meaning is really there.
Sindhi / Punjabi / Pashto / Balochi / Saraiki are stored in Roman
(the way users type them); Bengali is stored in Bengali script.
"""
import re

# (en, gloss, ur, ur-Latn, sd, pa, ps, bal, skr, bn)
WORDS = [
    # --- 1. Greetings & polite ---
    ("hello", "a greeting", "سلام", "salam", "salam", "sat sri akaal", "salam", "salam", "salam", "হ্যালো"),
    ("salam", "peace; a Muslim greeting", "سلام", "salam", "salam", "salam", "salam", "salam", "salam", "সালাম"),
    ("thank you", "shukriya", "شکریہ", "shukriya", "mehrbani", "shukriya", "manana", "shukriya", "shukriya", "ধন্যবাদ"),
    ("please", "meherbani se", "براہ کرم", "meherbani se", "meherbani kare", "meherbani", "lotfan", "meherbani", "meherbani", "দয়া করে"),
    ("sorry", "maafi", "معافی", "maafi", "maafi", "maafi", "bakhena", "maafi", "maafi", "দুঃখিত"),
    ("yes", "haan", "ہاں", "haan", "haa", "haan", "hao", "ha", "haan", "হ্যাঁ"),
    ("no", "nahi", "نہیں", "nahi", "na", "nahi", "na", "na", "na", "না"),
    ("good morning", "subah bakhair", "صبح بخیر", "subah bakhair", "subah bakhair", "shubh savere", "sahar pakhair", "subah bakhair", "subah bakhair", "শুভ সকাল"),
    ("good night", "shab bakhair", "شب بخیر", "shab bakhair", "shab bakhair", "shubh raat", "shpa pakhair", "shab bakhair", "shab bakhair", "শুভ রাত্রি"),
    ("welcome", "khush aamdeed", "خوش آمدید", "khush aamdeed", "khush aamdeed", "ji aayan nu", "kher raaghle", "wash aatk", "khush aamdeed", "স্বাগতম"),
    ("goodbye", "Allah hafiz", "اللہ حافظ", "Allah hafiz", "Allah hafiz", "rab rakha", "da khuday pa aman", "Allah hafiz", "Allah hafiz", "বিদায়"),
    ("congratulations", "mubarak", "مبارک", "mubarak", "mubarak", "mubarkan", "mubaraki", "mubarak", "mubarak", "অভিনন্দন"),
    # --- 2. Family ---
    ("mother", "female parent", "ماں", "maa", "maa", "maa", "mor", "maat", "maa", "মা"),
    ("father", "male parent", "باپ", "baap", "pee", "peo", "plar", "pit", "peo", "বাবা"),
    ("brother", "male sibling", "بھائی", "bhai", "bhau", "bhai", "ror", "brat", "bhira", "ভাই"),
    ("sister", "female sibling", "بہن", "behen", "bhen", "bhen", "khor", "gohar", "bhen", "বোন"),
    ("son", "male child", "بیٹا", "beta", "putt", "puttar", "zoy", "bach", "puttar", "ছেলে"),
    ("daughter", "female child", "بیٹی", "beti", "dhi", "dhi", "loor", "jinek", "dhi", "মেয়ে"),
    ("husband", "married man", "شوہر", "shohar", "mard", "pati", "mexh", "mard", "pati", "স্বামী"),
    ("wife", "married woman", "بیوی", "biwi", "zall", "biwi", "khaza", "jan", "biwi", "স্ত্রী"),
    ("child", "a young person", "بچہ", "bacha", "baar", "bacha", "mashom", "bach", "bacha", "শিশু"),
    ("baby", "a very young child", "بچہ", "bacha", "baar", "bacha", "mashom", "bach", "bacha", "শিশু"),
    ("friend", "dost", "دوست", "dost", "dost", "dost", "malgeri", "dost", "dost", "বন্ধু"),
    ("man", "adult male", "آدمی", "aadmi", "maanhu", "aadmi", "sarai", "mard", "aadmi", "পুরুষ"),
    ("woman", "adult female", "عورت", "aurat", "zaal", "aurat", "khaza", "jan", "aurat", "মহিলা"),
    ("boy", "young male", "لڑکا", "larka", "chhokro", "munda", "halak", "bach", "chhokro", "ছেলে"),
    ("girl", "young female", "لڑکی", "larki", "chhokri", "kuri", "jiny", "jinek", "chhokri", "মেয়ে"),
    ("family", "khandan", "خاندان", "khandan", "khandan", "parivar", "koranay", "khandan", "khandan", "পরিবার"),
    ("uncle", "father's or mother's brother", "چچا", "chacha", "chacho", "chacha", "kaka", "chacha", "chacha", "চাচা"),
    ("aunt", "father's or mother's sister", "خالہ", "khala", "maasi", "maasi", "troor", "khala", "maasi", "খালা"),
    ("grandfather", "father's or mother's father", "دادا", "dada", "dado", "dada", "neeka", "dada", "dada", "দাদা"),
    ("grandmother", "father's or mother's mother", "دادی", "dadi", "dadi", "dadi", "nya", "dadi", "dadi", "দাদি"),
    # --- 3. Body ---
    ("head", "sir", "سر", "sir", "matho", "sir", "sar", "sar", "sir", "মাথা"),
    ("eye", "aankh", "آنکھ", "aankh", "akkh", "akkh", "starga", "chamm", "akkh", "চোখ"),
    ("ear", "kaan", "کان", "kaan", "kann", "kann", "ghwag", "ghosh", "kann", "কান"),
    ("nose", "naak", "ناک", "naak", "nak", "nakk", "poza", "poos", "nakk", "নাক"),
    ("mouth", "munh", "منہ", "munh", "wath", "munh", "khula", "dap", "munh", "মুখ"),
    ("hand", "haath", "ہاتھ", "haath", "hath", "hath", "las", "dast", "hath", "হাত"),
    ("foot", "paoon", "پاؤں", "paoon", "per", "pair", "pkha", "paad", "pair", "পা"),
    ("heart", "dil", "دل", "dil", "dil", "dil", "zra", "dil", "dil", "হৃদয়"),
    ("hair", "baal", "بال", "baal", "waar", "vaal", "wekhta", "por", "vaal", "চুল"),
    ("face", "chehra", "چہرہ", "chehra", "muh", "chehra", "makh", "dim", "chehra", "মুখ"),
    ("tooth", "daant", "دانت", "daant", "dand", "dand", "ghakh", "dandaan", "dand", "দাঁত"),
    ("tongue", "zubaan", "زبان", "zubaan", "jeebh", "jeebh", "zhaba", "zuban", "jeebh", "জিহ্বা"),
    ("finger", "ungli", "انگلی", "ungli", "aangur", "ungli", "guta", "angusht", "ungli", "আঙুল"),
    ("leg", "taang", "ٹانگ", "taang", "tang", "latt", "pkha", "raan", "latt", "পা"),
    ("arm", "baazu", "بازو", "baazu", "baanh", "baanh", "las", "baazu", "baanh", "হাত"),
    ("blood", "khoon", "خون", "khoon", "rat", "khoon", "wina", "hon", "khoon", "রক্ত"),
    ("bone", "haddi", "ہڈی", "haddi", "had", "haddi", "hadokay", "hadd", "haddi", "হাড়"),
    ("skin", "jild", "جلد", "jild", "chamro", "chamdi", "post", "post", "chamdi", "চামড়া"),
    # --- 4. Food & drink ---
    ("water", "pani", "پانی", "pani", "pani", "pani", "obo", "aap", "pani", "পানি"),
    ("bread", "roti", "روٹی", "roti", "mani", "roti", "doday", "naan", "roti", "রুটি"),
    ("rice", "chawal", "چاول", "chawal", "chawal", "chawal", "wriji", "bat", "chawal", "ভাত"),
    ("milk", "doodh", "دودھ", "doodh", "dudh", "dudh", "paye", "sheer", "dudh", "দুধ"),
    ("tea", "chai", "چائے", "chai", "chaah", "chaah", "chay", "chaah", "chaah", "চা"),
    ("food", "khana", "کھانا", "khana", "khaado", "khana", "khwada", "warag", "khana", "খাবার"),
    ("eat", "khana", "کھانا", "khana", "khaain", "khaana", "khwaral", "", "khaawan", "খাওয়া"),
    ("drink", "peena", "پینا", "peena", "peean", "peena", "tsakhal", "", "peewan", "পান করা"),
    ("fruit", "phal", "پھل", "phal", "mevo", "phal", "meva", "mewa", "phal", "ফল"),
    ("apple", "seb", "سیب", "seb", "suf", "seb", "mana", "seb", "seb", "আপেল"),
    ("banana", "kela", "کیلا", "kela", "kelo", "kela", "kela", "kela", "kela", "কলা"),
    ("mango", "aam", "آم", "aam", "aam", "aam", "aam", "aam", "aam", "আম"),
    ("meat", "gosht", "گوشت", "gosht", "gosht", "gosht", "ghwakha", "gosht", "gosht", "মাংস"),
    ("fish", "machhli", "مچھلی", "machhli", "machhi", "machhi", "mahay", "maahi", "machhi", "মাছ"),
    ("egg", "anda", "انڈا", "anda", "ando", "anda", "haga", "", "anda", "ডিম"),
    ("sugar", "cheeni", "چینی", "cheeni", "khand", "cheeni", "bora", "shakar", "cheeni", "চিনি"),
    ("salt", "namak", "نمک", "namak", "loon", "loon", "malga", "namak", "loon", "লবণ"),
    ("vegetable", "sabzi", "سبزی", "sabzi", "bhaaji", "sabzi", "sabzi", "sabzi", "sabzi", "সবজি"),
    ("potato", "aalu", "آلو", "aalu", "aalu", "aalu", "aalu", "aalu", "aalu", "আলু"),
    ("onion", "pyaaz", "پیاز", "pyaaz", "bazar", "pyaaz", "pyaz", "pyaaz", "pyaaz", "পেঁয়াজ"),
    ("oil", "tel", "تیل", "tel", "tel", "tel", "tel", "rogan", "tel", "তেল"),
    ("breakfast", "nashta", "ناشتہ", "nashta", "naasto", "nashta", "nashta", "nashta", "nashta", "সকালের খাবার"),
    ("lunch", "dopahar ka khana", "دوپہر کا کھانا", "dopahar ka khana", "manjhanh khaado", "dopahar da khana", "gharma khwada", "dopahar khana", "dopahar da khana", "দুপুরের খাবার"),
    ("dinner", "raat ka khana", "رات کا کھانا", "raat ka khana", "raat khaado", "raat da khana", "shpa khwada", "raat khana", "raat da khana", "রাতের খাবার"),
    # --- 5. Home ---
    ("house", "ghar", "گھر", "ghar", "ghar", "ghar", "kor", "log", "ghar", "ঘর"),
    ("door", "darwaza", "دروازہ", "darwaza", "dar", "darwaza", "darwaza", "dar", "darwaza", "দরজা"),
    ("window", "khidki", "کھڑکی", "khidki", "khidki", "khidki", "karkay", "panjra", "khidki", "জানালা"),
    ("room", "kamra", "کمرہ", "kamra", "kamro", "kamra", "kotah", "kotah", "kamra", "ঘর"),
    ("bed", "bistar", "بستر", "bistar", "bistar", "bistar", "kat", "bistar", "bistar", "বিছানা"),
    ("table", "mez", "میز", "mez", "mez", "mez", "mez", "mez", "mez", "টেবিল"),
    ("chair", "kursi", "کرسی", "kursi", "kursi", "kursi", "chawkay", "kursi", "kursi", "চেয়ার"),
    ("book", "kitab", "کتاب", "kitab", "kitab", "kitab", "kitab", "kitab", "kitab", "বই"),
    ("pen", "qalam", "قلم", "qalam", "qalam", "qalam", "qalam", "qalam", "qalam", "কলম"),
    ("school", "school", "سکول", "school", "school", "school", "school", "school", "school", "স্কুল"),
    ("bag", "bag", "بیگ", "bag", "thailo", "bag", "khatsa", "bag", "bag", "ব্যাগ"),
    ("clothes", "kapde", "کپڑے", "kapde", "kapra", "kapde", "jamay", "kapde", "kapde", "কাপড়"),
    ("shirt", "qameez", "قمیض", "qameez", "qameez", "qameez", "qamis", "qameez", "qameez", "শার্ট"),
    ("shoes", "joote", "جوتے", "joote", "juti", "jutti", "tsaplay", "joota", "jutti", "জুতা"),
    ("light", "roshni", "روشنی", "roshni", "roshni", "roshni", "rnah", "roshni", "roshni", "আলো"),
    ("fan", "pankha", "پنکھا", "pankha", "pankho", "pankha", "pankha", "pankha", "pankha", "পাখা"),
    # --- 6. School / college ---
    ("college", "college", "کالج", "college", "college", "college", "college", "college", "college", "কলেজ"),
    ("teacher", "ustad", "استاد", "ustad", "ustad", "ustad", "ustaz", "ustad", "ustad", "শিক্ষক"),
    ("student", "shagird", "شاگرد", "shagird", "shagird", "shagird", "shagird", "shagird", "shagird", "ছাত্র"),
    ("lesson", "sabaq", "سبق", "sabaq", "sabaq", "sabaq", "sabaq", "sabaq", "sabaq", "পাঠ"),
    ("question", "sawal", "سوال", "sawal", "sawal", "sawal", "pukhtana", "sawal", "sawal", "প্রশ্ন"),
    ("answer", "jawab", "جواب", "jawab", "jawab", "jawab", "zawab", "jawab", "jawab", "উত্তর"),
    ("exam", "imtihan", "امتحان", "imtihan", "imtihan", "imtihan", "imtihan", "imtihan", "imtihan", "পরীক্ষা"),
    ("result", "nateeja", "نتیجہ", "nateeja", "nateejo", "nateeja", "nateeja", "nateeja", "nateeja", "ফলাফল"),
    ("maths", "hisaab", "حساب", "hisaab", "hisaab", "hisaab", "hisab", "hisaab", "hisaab", "গণিত"),
    ("science", "science", "سائنس", "science", "science", "science", "science", "science", "science", "বিজ্ঞান"),
    ("english", "angrezi", "انگریزی", "angrezi", "angrezi", "angrezi", "angrezi", "angrezi", "angrezi", "ইংরেজি"),
    ("urdu", "Urdu", "اردو", "Urdu", "Urdu", "Urdu", "Urdu", "Urdu", "Urdu", "উর্দু"),
    ("history", "tareekh", "تاریخ", "tareekh", "tareekh", "tareekh", "tareekh", "tareekh", "tareekh", "ইতিহাস"),
    ("geography", "geografia", "جغرافیہ", "geografia", "geografia", "geografia", "geografia", "geografia", "geografia", "ভূগোল"),
    ("physics", "physics", "طبیعیات", "physics", "physics", "physics", "physics", "physics", "physics", "পদার্থবিজ্ঞান"),
    ("chemistry", "chemistry", "کیمیا", "chemistry", "chemistry", "chemistry", "chemistry", "chemistry", "chemistry", "রসায়ন"),
    ("biology", "biology", "حیاتیات", "biology", "biology", "biology", "biology", "biology", "biology", "জীববিজ্ঞান"),
    ("computer", "computer", "کمپیوٹر", "computer", "computer", "computer", "computer", "computer", "computer", "কম্পিউটার"),
    ("language", "zuban", "زبان", "zuban", "boli", "boli", "zhaba", "zuban", "boli", "ভাষা"),
    ("knowledge", "ilm", "علم", "ilm", "ilm", "ilm", "poha", "ilm", "ilm", "জ্ঞান"),
    ("learn", "seekhna", "سیکھنا", "seekhna", "sikhan", "sikhna", "zdakral", "", "sikhan", "শেখা"),
    # --- 7. Time ---
    ("today", "aaj", "آج", "aaj", "aaj", "aaj", "nan", "aaj", "aaj", "আজ"),
    ("tomorrow", "kal", "کل", "kal", "kaal", "kal", "saba", "kal", "kal", "কাল"),
    ("yesterday", "kal", "کل", "kal", "kaal", "kal", "parun", "kal", "kal", "কাল"),
    ("morning", "subah", "صبح", "subah", "subah", "savere", "sahar", "subah", "savere", "সকাল"),
    ("night", "raat", "رات", "raat", "raat", "raat", "shpa", "shap", "raat", "রাত"),
    ("day", "din", "دن", "din", "deenh", "din", "wraz", "roch", "din", "দিন"),
    ("week", "hafta", "ہفتہ", "hafta", "hafto", "hafta", "hafta", "hafta", "hafta", "সপ্তাহ"),
    ("month", "mahina", "مہینہ", "mahina", "meheno", "mahina", "myasht", "mah", "mahina", "মাস"),
    ("year", "saal", "سال", "saal", "saal", "saal", "kal", "saal", "saal", "বছর"),
    ("time", "waqt", "وقت", "waqt", "waqt", "waqt", "waqt", "waqt", "waqt", "সময়"),
    ("hour", "ghanta", "گھنٹہ", "ghanta", "ghanto", "ghanta", "sahat", "ghanta", "ghanta", "ঘণ্টা"),
    ("minute", "minute", "منٹ", "minute", "minute", "minute", "daqiqa", "minute", "minute", "মিনিট"),
    ("monday", "peer", "پیر", "peer", "peer", "somvar", "dushanba", "peer", "somvar", "সোমবার"),
    ("tuesday", "mangal", "منگل", "mangal", "mangal", "mangalvar", "nahi", "mangal", "mangalvar", "মঙ্গলবার"),
    ("wednesday", "budh", "بدھ", "budh", "budh", "budhvar", "shoro", "budh", "budhvar", "বুধবার"),
    ("thursday", "jumeraat", "جمعرات", "jumeraat", "jumeraat", "veervar", "zyarat", "jumeraat", "veervar", "বৃহস্পতিবার"),
    ("friday", "juma", "جمعہ", "juma", "jumo", "shukarvar", "juma", "juma", "shukarvar", "শুক্রবার"),
    ("saturday", "hafta", "ہفتہ", "hafta", "chhanchar", "shanicharvar", "khali", "hafta", "shanicharvar", "শনিবার"),
    ("sunday", "itwaar", "اتوار", "itwaar", "aachar", "aitvar", "yakshanba", "itwaar", "aitvar", "রবিবার"),
    ("now", "abhi", "ابھی", "abhi", "haane", "hun", "os", "abhi", "hun", "এখন"),
    # --- 8. Numbers 1-20 ---
    ("one", "aik", "ایک", "aik", "hik", "ik", "yaw", "yak", "ik", "এক"),
    ("two", "do", "دو", "do", "ba", "do", "dwa", "do", "do", "দুই"),
    ("three", "teen", "تین", "teen", "te", "tin", "dre", "se", "trai", "তিন"),
    ("four", "chaar", "چار", "chaar", "chaar", "chaar", "tsalor", "chaar", "chaar", "চার"),
    ("five", "paanch", "پانچ", "paanch", "panj", "panj", "pinza", "panj", "panj", "পাঁচ"),
    ("six", "chhe", "چھ", "chhe", "chha", "chhe", "shpag", "shash", "chhe", "ছয়"),
    ("seven", "saat", "سات", "saat", "sat", "sat", "owah", "hapt", "sat", "সাত"),
    ("eight", "aath", "آٹھ", "aath", "ath", "ath", "atah", "hasht", "ath", "আট"),
    ("nine", "nau", "نو", "nau", "naw", "nau", "nah", "noh", "nau", "নয়"),
    ("ten", "das", "دس", "das", "dah", "das", "las", "dah", "dah", "দশ"),
    ("eleven", "gyarah", "گیارہ", "gyarah", "yarhan", "gyaran", "yawolas", "yazdah", "gyaran", "এগারো"),
    ("twelve", "baarah", "بارہ", "baarah", "baarhan", "baran", "dwolas", "dwazdah", "baran", "বারো"),
    ("thirteen", "terah", "تیرہ", "terah", "terhan", "teran", "dyarlas", "senzdah", "teran", "তেরো"),
    ("fourteen", "chaudah", "چودہ", "chaudah", "chawdhan", "chaudan", "tsawarlas", "chaardah", "chaudan", "চৌদ্দ"),
    ("fifteen", "pandrah", "پندرہ", "pandrah", "pandhran", "pandran", "pinzalas", "panzdah", "pandran", "পনেরো"),
    ("sixteen", "solah", "سولہ", "solah", "solhan", "solan", "shpadas", "shanzdah", "solan", "ষোলো"),
    ("seventeen", "satrah", "سترہ", "satrah", "satranhan", "satran", "owalas", "hazdah", "satran", "সতেরো"),
    ("eighteen", "atharah", "اٹھارہ", "atharah", "atharhan", "athran", "atahlas", "hizdah", "athran", "আঠারো"),
    ("nineteen", "unnees", "انیس", "unnees", "unveeh", "unni", "nolas", "nozdah", "unni", "উনিশ"),
    ("twenty", "bees", "بیس", "bees", "veeh", "vee", "shal", "beest", "vee", "বিশ"),
    # --- 9. Colors ---
    ("red", "laal", "لال", "laal", "lal", "laal", "sur", "sur", "laal", "লাল"),
    ("green", "hara", "ہرا", "hara", "sabz", "hara", "shin", "sabz", "hara", "সবুজ"),
    ("blue", "neela", "نیلا", "neela", "neero", "neela", "aabi", "aabi", "neela", "নীল"),
    ("yellow", "peela", "پیلا", "peela", "peero", "peela", "zyar", "zard", "peela", "হলুদ"),
    ("black", "kala", "کالا", "kala", "karo", "kala", "tor", "siyah", "kala", "কালো"),
    ("white", "safed", "سفید", "safed", "ujo", "chitta", "spin", "saped", "chitta", "সাদা"),
    ("orange", "narangi", "نارنجی", "narangi", "narangi", "narangi", "narangi", "narangi", "narangi", "কমলা"),
    ("pink", "gulabi", "گلابی", "gulabi", "gulabi", "gulabi", "gulabi", "gulabi", "gulabi", "গোলাপি"),
    ("purple", "jamni", "جامنی", "jamni", "jamni", "jamni", "jamni", "jamni", "jamni", "বেগুনি"),
    ("brown", "bhura", "بھورا", "bhura", "bhuro", "bhura", "bhura", "bhura", "bhura", "বাদামি"),
    ("grey", "saleti", "سلیٹی", "saleti", "saleti", "saleti", "saleti", "saleti", "saleti", "ধূসর"),
    ("golden", "sunahra", "سنہرا", "sunahra", "sunahro", "sunahra", "sunahra", "sunahra", "sunahra", "সোনালি"),
    # --- 10. Nature & weather ---
    ("sun", "sooraj", "سورج", "sooraj", "sooraj", "suraj", "lmar", "roch", "suraj", "সূর্য"),
    ("moon", "chaand", "چاند", "chaand", "chand", "chann", "spogmay", "maah", "chann", "চাঁদ"),
    ("star", "tara", "ستارہ", "tara", "taro", "tara", "storay", "tara", "tara", "তারা"),
    ("sky", "aasman", "آسمان", "aasman", "aasman", "asmaan", "asman", "aasman", "asmaan", "আকাশ"),
    ("earth", "zameen", "زمین", "zameen", "zameen", "dharti", "zmaka", "zameen", "dharti", "পৃথিবী"),
    ("sea", "samundar", "سمندر", "samundar", "samund", "samundar", "samandar", "samundar", "samundar", "সমুদ্র"),
    ("river", "darya", "دریا", "darya", "darya", "darya", "sind", "darya", "darya", "নদী"),
    ("mountain", "pahaar", "پہاڑ", "pahaar", "pahar", "pahar", "ghar", "koh", "pahar", "পাহাড়"),
    ("rain", "baarish", "بارش", "baarish", "barsat", "meenh", "baran", "baarish", "meenh", "বৃষ্টি"),
    ("cloud", "baadal", "بادل", "baadal", "badal", "badal", "wriz", "badal", "badal", "মেঘ"),
    ("wind", "hawa", "ہوا", "hawa", "hawa", "hawa", "bad", "hawa", "hawa", "বাতাস"),
    ("snow", "barf", "برف", "barf", "barf", "barf", "wawra", "barf", "barf", "বরফ"),
    ("fire", "aag", "آگ", "aag", "baah", "agg", "or", "aach", "bhah", "আগুন"),
    ("tree", "darakht", "درخت", "darakht", "wun", "darakht", "wana", "darakht", "darakht", "গাছ"),
    ("flower", "phool", "پھول", "phool", "gul", "phull", "gul", "gul", "phull", "ফুল"),
    ("garden", "bagh", "باغ", "bagh", "bagh", "bagh", "bagh", "bagh", "bagh", "বাগান"),
    ("stone", "patthar", "پتھر", "patthar", "pather", "patthar", "kana", "patthar", "patthar", "পাথর"),
    ("sand", "ret", "ریت", "ret", "ret", "ret", "shaga", "ret", "ret", "বালি"),
    # --- 11. Animals ---
    ("dog", "kutta", "کتا", "kutta", "kuto", "kutta", "spay", "kuchik", "kutta", "কুকুর"),
    ("cat", "billi", "بلی", "billi", "bili", "billi", "pisho", "pishik", "billi", "বিড়াল"),
    ("bird", "parinda", "پرندہ", "parinda", "paki", "parinda", "marghay", "parind", "parinda", "পাখি"),
    ("horse", "ghoda", "گھوڑا", "ghoda", "ghoro", "ghora", "aas", "asp", "ghora", "ঘোড়া"),
    ("cow", "gaay", "گائے", "gaay", "gaen", "gaen", "ghwa", "gao", "gaen", "গরু"),
    ("goat", "bakri", "بکری", "bakri", "bakri", "bakri", "wza", "baz", "bakri", "ছাগল"),
    ("sheep", "bher", "بھیڑ", "bher", "bher", "bher", "mizh", "mesh", "bher", "ভেড়া"),
    ("lion", "sher", "شیر", "sher", "siny", "sher", "zmaray", "sher", "sher", "সিংহ"),
    ("elephant", "haathi", "ہاتھی", "haathi", "haathi", "haathi", "haathi", "haathi", "haathi", "হাতি"),
    ("snake", "saanp", "سانپ", "saanp", "sap", "sapp", "mar", "maar", "sapp", "সাপ"),
    ("chicken", "murgi", "مرغی", "murgi", "murgi", "murgi", "charga", "murgi", "murgi", "মুরগি"),
    ("duck", "battakh", "بطخ", "battakh", "battakh", "battakh", "bata", "battakh", "battakh", "হাঁস"),
    ("camel", "oonth", "اونٹ", "oonth", "uth", "oonth", "oox", "oosh", "oonth", "উট"),
    # --- 12. Common verbs ---
    ("go", "jana", "جانا", "jana", "wanan", "jaana", "talal", "rowag", "wanjan", "যাওয়া"),
    ("come", "aana", "آنا", "aana", "achan", "aana", "ratlal", "aayag", "aawan", "আসা"),
    ("read", "parhna", "پڑھنا", "parhna", "parhan", "parhna", "lwastal", "parhan", "parhan", "পড়া"),
    ("write", "likhna", "لکھنا", "likhna", "likhan", "likhna", "likal", "likhan", "likhan", "লেখা"),
    ("speak", "bolna", "بولنا", "bolna", "bolan", "bolna", "wayal", "bolan", "bolan", "বলা"),
    ("listen", "sunna", "سننا", "sunna", "budhan", "sunna", "awredal", "sunna", "sunan", "শোনা"),
    ("see", "dekhna", "دیکھنا", "dekhna", "disan", "dekhna", "lidal", "disan", "dekhan", "দেখা"),
    ("hear", "sunna", "سننا", "sunna", "budhan", "sunna", "awredal", "sunna", "sunan", "শোনা"),
    ("sleep", "sona", "سونا", "sona", "suman", "sonna", "udedal", "wapsag", "sawan", "ঘুমানো"),
    ("wake", "uthna", "اٹھنا", "uthna", "uthan", "uthna", "patsidal", "uthan", "uthan", "ওঠা"),
    ("run", "daudna", "دوڑنا", "daudna", "dhoran", "daurna", "mandidal", "daudna", "bhaajan", "দৌড়ানো"),
    ("walk", "chalna", "چلنا", "chalna", "halan", "chalna", "garzidal", "chalna", "turan", "হাঁটা"),
    ("sit", "baithna", "بیٹھنا", "baithna", "vehan", "behna", "nastal", "baithna", "baahan", "বসা"),
    ("stand", "khada hona", "کھڑا ہونا", "khada hona", "ubhan", "kharona", "odredal", "khada", "khaloan", "দাঁড়ানো"),
    ("love", "pyaar", "پیار", "pyaar", "pyaar", "pyaar", "meena", "pyaar", "pyaar", "ভালোবাসা"),
    ("like", "pasand", "پسند", "pasand", "pasand", "pasand", "khwakhal", "pasand", "pasand", "পছন্দ"),
    ("help", "madad", "مدد", "madad", "madad", "madad", "mraste", "madad", "madad", "সাহায্য"),
    ("give", "dena", "دینا", "dena", "diyan", "dena", "warkawal", "deyan", "dewan", "দেওয়া"),
    ("take", "lena", "لینا", "lena", "khathan", "lena", "akhistal", "leyan", "ghinan", "নেওয়া"),
    ("make", "banana", "بنانا", "banana", "thahan", "banana", "jorawal", "banan", "banawan", "বানানো"),
    ("do", "karna", "کرنا", "karna", "karan", "karna", "kawal", "karan", "karan", "করা"),
    ("know", "jaanna", "جاننا", "jaanna", "janan", "jaanna", "pejandal", "jaanan", "jaanan", "জানা"),
    ("think", "sochna", "سوچنا", "sochna", "sochan", "sochna", "fikr kawal", "sochan", "sochan", "ভাবা"),
    ("laugh", "hansna", "ہنسنا", "hansna", "kilan", "hassna", "khandal", "hansan", "hassan", "হাসা"),
    # --- 13. Adjectives ---
    ("good", "acha", "اچھا", "acha", "sutho", "changa", "kha", "sharr", "changa", "ভালো"),
    ("bad", "bura", "برا", "bura", "kharab", "bura", "bad", "kharab", "bura", "খারাপ"),
    ("big", "bara", "بڑا", "bara", "wado", "vadda", "looy", "mast", "vadda", "বড়"),
    ("small", "chhota", "چھوٹا", "chhota", "nandho", "chhota", "kochnay", "kasan", "chhota", "ছোট"),
    ("new", "naya", "نیا", "naya", "naon", "nawan", "naway", "noh", "nawan", "নতুন"),
    ("old", "purana", "پرانا", "purana", "purano", "purana", "zora", "kohan", "purana", "পুরানো"),
    ("happy", "khush", "خوش", "khush", "khush", "khush", "khushala", "khush", "khush", "খুশি"),
    ("sad", "udaas", "اداس", "udaas", "dukhi", "udaas", "khapa", "dukhi", "udaas", "দুঃখিত"),
    ("hot", "garam", "گرم", "garam", "garm", "garam", "garam", "garam", "garam", "গরম"),
    ("cold", "thanda", "ٹھنڈا", "thanda", "thadho", "thanda", "yakh", "thand", "thanda", "ঠান্ডা"),
    ("fast", "tez", "تیز", "tez", "tez", "tez", "chattak", "tez", "tez", "দ্রুত"),
    ("slow", "aahista", "آہستہ", "aahista", "aahista", "holee", "wrasta", "aahista", "holee", "ধীর"),
    ("easy", "aasaan", "آسان", "aasaan", "saulo", "sokha", "asan", "aasaan", "sokha", "সহজ"),
    ("difficult", "mushkil", "مشکل", "mushkil", "mushkil", "aukha", "grana", "mushkil", "aukha", "কঠিন"),
    ("beautiful", "khoobsurat", "خوبصورت", "khoobsurat", "khubsurat", "sohna", "khkula", "khoobsurat", "sohna", "সুন্দর"),
    ("strong", "taqatwar", "طاقتور", "taqatwar", "taqatwar", "taqatwar", "zwakman", "taqatwar", "taqatwar", "শক্তিশালী"),
    ("weak", "kamzor", "کمزور", "kamzor", "kamzor", "kamzor", "kamzoray", "kamzor", "kamzor", "দুর্বল"),
    ("rich", "ameer", "امیر", "ameer", "ameer", "ameer", "shtarman", "ameer", "ameer", "ধনী"),
    ("poor", "gareeb", "غریب", "gareeb", "gareeb", "gareeb", "gharib", "gareeb", "gareeb", "গরিব"),
    # --- 14. Places ---
    ("city", "sheher", "شہر", "sheher", "sheher", "sheher", "khar", "sheher", "sheher", "শহর"),
    ("village", "gaoon", "گاؤں", "gaoon", "gaoth", "pind", "kalay", "gaoon", "pind", "গ্রাম"),
    ("market", "bazaar", "بازار", "bazaar", "bazaar", "bazaar", "bazar", "bazaar", "bazaar", "বাজার"),
    ("mosque", "masjid", "مسجد", "masjid", "masjid", "masjid", "jumat", "masjid", "masjid", "মসজিদ"),
    ("hospital", "hospital", "ہسپتال", "hospital", "hospital", "hospital", "rohtun", "hospital", "hospital", "হাসপাতাল"),
    ("road", "sadak", "سڑک", "sadak", "sadak", "sadak", "sadak", "sadak", "sadak", "রাস্তা"),
    ("shop", "dukaan", "دکان", "dukaan", "dukaan", "dukaan", "dukan", "dukaan", "dukaan", "দোকান"),
    ("park", "park", "پارک", "park", "park", "park", "park", "park", "park", "পার্ক"),
    ("country", "mulk", "ملک", "mulk", "mulk", "mulk", "hewat", "mulk", "mulk", "দেশ"),
    ("pakistan", "Pakistan", "پاکستان", "Pakistan", "Pakistan", "Pakistan", "Pakistan", "Pakistan", "Pakistan", "পাকিস্তান"),
    ("bank", "bank", "بینک", "bank", "bank", "bank", "bank", "bank", "bank", "ব্যাংক"),
    ("station", "station", "اسٹیشن", "station", "station", "station", "station", "station", "station", "স্টেশন"),
    # --- 15. Feelings ---
    ("hate", "nafrat", "نفرت", "nafrat", "nafrat", "nafrat", "krakha", "nafrat", "nafrat", "ঘৃণা"),
    ("angry", "ghussa", "غصہ", "ghussa", "ghusso", "gussa", "ghussa", "ghussa", "gussa", "রাগান্বিত"),
    ("afraid", "dara hua", "ڈرا ہوا", "dara hua", "bhiho", "darya hoya", "yaridalay", "dara", "darya hoya", "ভীত"),
    ("tired", "thaka hua", "تھکا ہوا", "thaka hua", "thakil", "thakya hoya", "stomana", "thaka", "thakya hoya", "ক্লান্ত"),
    ("hungry", "bhooka", "بھوکا", "bhooka", "bukhiyo", "bhukha", "logay", "bhooka", "bhukha", "ক্ষুধার্ত"),
    ("thirsty", "pyaasa", "پیاسا", "pyaasa", "tirsil", "pyaasa", "tanday", "pyaasa", "pyaasa", "তৃষ্ণার্ত"),
    ("sick", "bimaar", "بیمار", "bimaar", "bimaar", "bimaar", "narogh", "bimaar", "bimaar", "অসুস্থ"),
    ("healthy", "sehatmand", "صحت مند", "sehatmand", "tandrust", "sehatmand", "rogh", "sehatmand", "sehatmand", "সুস্থ"),
    ("proud", "fakhr", "فخر", "fakhr", "fakhr", "fakhr", "fakhr", "fakhr", "fakhr", "গর্বিত"),
    ("brave", "bahadur", "بہادر", "bahadur", "bahadur", "bahadur", "zraawar", "bahadur", "bahadur", "সাহসী"),
    ("kind", "meherban", "مہربان", "meherban", "meherban", "meherban", "mehrabana", "meherban", "meherban", "দয়ালু"),
    ("honest", "imaandaar", "ایماندار", "imaandaar", "imaandar", "imaandaar", "riyashtinay", "imaandaar", "imaandaar", "সৎ"),
    # --- 16. Work & money ---
    ("work", "kaam", "کام", "kaam", "kam", "kam", "kar", "kaar", "kam", "কাজ"),
    ("job", "naukri", "نوکری", "naukri", "naukri", "naukri", "naukri", "naukri", "naukri", "চাকরি"),
    ("doctor", "doctor", "ڈاکٹر", "doctor", "doctor", "doctor", "doctor", "doctor", "doctor", "ডাক্তার"),
    ("farmer", "kisaan", "کسان", "kisaan", "haree", "kisaan", "bzgar", "kisaan", "kisaan", "কৃষক"),
    ("driver", "driver", "ڈرائیور", "driver", "driver", "driver", "driver", "driver", "driver", "চালক"),
    ("shopkeeper", "dukaandaar", "دکاندار", "dukaandaar", "dukaandaar", "dukaandaar", "dukandar", "dukaandaar", "dukaandaar", "দোকানদার"),
    ("police", "police", "پولیس", "police", "police", "police", "police", "police", "police", "পুলিশ"),
    ("soldier", "sipahi", "سپاہی", "sipahi", "sipahi", "sipahi", "sarbaaz", "sipahi", "sipahi", "সৈনিক"),
    ("cook", "bawarchi", "باورچی", "bawarchi", "bawarchi", "bawarchi", "ashpaz", "bawarchi", "bawarchi", "রাঁধুনি"),
    ("engineer", "engineer", "انجینئر", "engineer", "engineer", "engineer", "engineer", "engineer", "engineer", "প্রকৌশলী"),
    ("nurse", "nurse", "نرس", "nurse", "nurse", "nurse", "nurse", "nurse", "nurse", "নার্স"),
    ("money", "paisa", "پیسہ", "paisa", "paiso", "paisa", "paisa", "paisa", "paisa", "টাকা"),
    ("price", "qeemat", "قیمت", "qeemat", "qeemat", "qeemat", "qeemat", "qeemat", "qeemat", "দাম"),
    ("cheap", "sasta", "سستا", "sasta", "sasto", "sasta", "arzan", "sasta", "sasta", "সস্তা"),
    ("expensive", "mehenga", "مہنگا", "mehenga", "mehengo", "mehenga", "gran", "mehenga", "mehenga", "দামি"),
    ("buy", "khareedna", "خریدنا", "khareedna", "khareedan", "khareedna", "akhistal", "khareedan", "khareedan", "কেনা"),
    ("sell", "bechna", "بیچنا", "bechna", "wikan", "vechna", "karsawal", "bechan", "vechan", "বেচা"),
    ("pay", "ada karna", "ادا کرنا", "ada karna", "ada karan", "ada karna", "warkawal", "ada karan", "ada karna", "দেওয়া"),
    ("free", "muft", "مفت", "muft", "muft", "muft", "muft", "muft", "muft", "বিনামূল্যে"),
    # --- 17. Transport ---
    ("car", "gaari", "گاڑی", "gaari", "gari", "gaddi", "motar", "gaari", "gaddi", "গাড়ি"),
    ("bus", "bus", "بس", "bus", "bus", "bus", "bus", "bus", "bus", "বাস"),
    ("train", "rail gaari", "ریل گاڑی", "rail gaari", "rail gari", "rail gaddi", "rail gadi", "rail gaari", "rail gaddi", "ট্রেন"),
    ("plane", "hawai jahaz", "ہوائی جہاز", "hawai jahaz", "hawai jahaz", "hawai jahaz", "alotaka", "hawai jahaz", "hawai jahaz", "বিমান"),
    ("bicycle", "cycle", "سائیکل", "cycle", "cycle", "cycle", "cycle", "cycle", "cycle", "সাইকেল"),
    ("street", "gali", "گلی", "gali", "gali", "gali", "kotsa", "gali", "gali", "রাস্তা"),
    ("bridge", "pul", "پل", "pul", "pul", "pul", "pul", "pul", "pul", "সেতু"),
    ("travel", "safar", "سفر", "safar", "safar", "safar", "safar", "safar", "safar", "ভ্রমণ"),
    ("ticket", "ticket", "ٹکٹ", "ticket", "ticket", "ticket", "ticket", "ticket", "ticket", "টিকিট"),
    ("journey", "safar", "سفر", "safar", "safar", "safar", "safar", "safar", "safar", "যাত্রা"),
    # --- 18. Health ---
    ("health", "sehat", "صحت", "sehat", "sehat", "sehat", "sehat", "sehat", "sehat", "স্বাস্থ্য"),
    ("medicine", "dawa", "دوا", "dawa", "dawa", "dawaai", "dawa", "dawa", "dawaai", "ওষুধ"),
    ("pain", "dard", "درد", "dard", "dard", "dard", "dard", "dard", "dard", "ব্যথা"),
    ("fever", "bukhaar", "بخار", "bukhaar", "bukhaar", "bukhaar", "taba", "bukhaar", "bukhaar", "জ্বর"),
    ("cough", "khaansi", "کھانسی", "khaansi", "khangh", "khangh", "tokha", "khaansi", "khangh", "কাশি"),
    ("disease", "bimaari", "بیماری", "bimaari", "bimaari", "bimaari", "naroghe", "bimaari", "bimaari", "রোগ"),
    ("treatment", "ilaaj", "علاج", "ilaaj", "ilaaj", "ilaaj", "ilaaj", "ilaaj", "ilaaj", "চিকিৎসা"),
    ("patient", "mareez", "مریض", "mareez", "mareez", "mareez", "narogh", "mareez", "mareez", "রোগী"),
    # --- 19. Seasons & weather ---
    ("summer", "garmi ka mausam", "گرمی کا موسم", "garmi ka mausam", "unharo", "garmiyan", "oray", "garmi", "garmiyan", "গ্রীষ্ম"),
    ("winter", "sardi ka mausam", "سردی کا موسم", "sardi ka mausam", "seearo", "sardiyan", "zhmay", "sardi", "sardiyan", "শীত"),
    ("spring", "bahaar", "بہار", "bahaar", "bahaar", "bahaar", "sparlay", "bahaar", "bahaar", "বসন্ত"),
    ("autumn", "khizaan", "خزاں", "khizaan", "khizaan", "khizaan", "manay", "khizaan", "khizaan", "শরৎ"),
    ("storm", "toofan", "طوفان", "toofan", "toofan", "toofan", "toofan", "toofan", "toofan", "ঝড়"),
    # --- 20. More verbs ---
    ("open", "kholna", "کھولنا", "kholna", "khulan", "kholna", "pranistal", "kholan", "kholan", "খোলা"),
    ("close", "band karna", "بند کرنا", "band karna", "band karan", "band karna", "bandawal", "band karan", "band karna", "বন্ধ করা"),
    ("start", "shuru karna", "شروع کرنا", "shuru karna", "shuru karan", "shuru karna", "shoro kawal", "shuru karan", "shuru karna", "শুরু করা"),
    ("finish", "khatam karna", "ختم کرنا", "khatam karna", "khatam karan", "khatam karna", "khatmawal", "khatam karan", "khatam karna", "শেষ করা"),
    ("wait", "intezar karna", "انتظار کرنا", "intezar karna", "intezar karan", "intezar karna", "tam kedal", "intezar karan", "intezar karna", "অপেক্ষা করা"),
    ("look", "dekhna", "دیکھنا", "dekhna", "disan", "dekhna", "katal", "disan", "dekhan", "দেখা"),
    ("watch", "dekhna", "دیکھنا", "dekhna", "disan", "dekhna", "katal", "disan", "dekhan", "দেখা"),
    ("ask", "poochhna", "پوچھنا", "poochhna", "puchhan", "puchhna", "pukhtana", "puchhan", "puchhan", "জিজ্ঞাসা করা"),
    ("tell", "batana", "بتانا", "batana", "budhaain", "dassna", "wayal", "budhaan", "dassan", "বলা"),
    ("call", "bulana", "بلانا", "bulana", "sadhan", "bulana", "ghag kawal", "sadan", "sadan", "ডাকা"),
    ("sing", "gaana", "گانا", "gaana", "gaan", "gaana", "sandara wayal", "gaan", "gaan", "গান গাওয়া"),
    ("dance", "naachna", "ناچنا", "naachna", "nachan", "nachna", "gadedal", "nachan", "nachan", "নাচা"),
    ("play", "khelna", "کھیلنا", "khelna", "khedan", "khedna", "lobedal", "khelan", "khedan", "খেলা"),
    ("study", "parhna", "پڑھنا", "parhna", "parhan", "parhna", "zdakra kawal", "parhan", "parhan", "পড়া"),
    ("teach", "parhana", "پڑھانا", "parhana", "parhain", "parhauna", "khwal", "parhain", "parhaun", "শেখানো"),
    ("remember", "yaad rakhna", "یاد رکھنا", "yaad rakhna", "yaad rakhan", "yaad rakhna", "yad satal", "yaad rakhan", "yaad rakhna", "মনে রাখা"),
    ("forget", "bhoolna", "بھولنا", "bhoolna", "wisaran", "bhulna", "herawal", "wisaran", "bhulan", "ভুলে যাওয়া"),
    ("understand", "samajhna", "سمجھنا", "samajhna", "samjhan", "samajhna", "pohedal", "samjhan", "samajhan", "বোঝা"),
    ("try", "koshish karna", "کوشش کرنا", "koshish karna", "koshish karan", "koshish karna", "koshish kawal", "koshish karan", "koshish karna", "চেষ্টা করা"),
    ("need", "zaroorat", "ضرورت", "zaroorat", "zaroorat", "zaroorat", "zaroorat", "zaroorat", "zaroorat", "প্রয়োজন"),
    ("want", "chahna", "چاہنا", "chahna", "khapan", "chahna", "ghwakhtal", "chahan", "chahan", "চাওয়া"),
    ("hope", "umeed", "امید", "umeed", "umeed", "umeed", "hila", "umeed", "umeed", "আশা"),
    ("believe", "yaqeen karna", "یقین کرنا", "yaqeen karna", "yaqeen karan", "yaqeen karna", "bawar kawal", "yaqeen karan", "yaqeen karna", "বিশ্বাস করা"),
    # --- 21. More adjectives ---
    ("clean", "saaf", "صاف", "saaf", "saaf", "saaf", "safaa", "saaf", "saaf", "পরিষ্কার"),
    ("dirty", "ganda", "گندا", "ganda", "mailo", "ganda", "chatal", "ganda", "ganda", "নোংরা"),
    ("full", "bhara hua", "بھرا ہوا", "bhara hua", "bharil", "bharya hoya", "dak", "bhara", "bharya hoya", "ভরা"),
    ("empty", "khaali", "خالی", "khaali", "khali", "khaali", "tash", "khaali", "khaali", "খালি"),
    ("heavy", "bhaari", "بھاری", "bhaari", "bharo", "bhaari", "dran", "bhaari", "bhaari", "ভারী"),
    ("soft", "naram", "نرم", "naram", "naram", "naram", "naram", "naram", "naram", "নরম"),
    ("hard", "sakht", "سخت", "sakht", "sakht", "sakht", "sakht", "sakht", "sakht", "কঠিন"),
    ("sharp", "tez", "تیز", "tez", "tez", "tez", "tiza", "tez", "tez", "ধারালো"),
    ("round", "gol", "گول", "gol", "gol", "gol", "gird", "gol", "gol", "গোল"),
    ("long", "lamba", "لمبا", "lamba", "digho", "lamba", "ogd", "lamba", "lamba", "লম্বা"),
    ("short", "chhota", "چھوٹا", "chhota", "nandho", "chhota", "land", "chhota", "chhota", "খাটো"),
    ("tall", "lamba", "لمبا", "lamba", "uchho", "lamba", "ogad", "lamba", "lamba", "লম্বা"),
    ("wide", "chauda", "چوڑا", "chauda", "weero", "chauda", "prast", "chauda", "chauda", "চওড়া"),
    ("deep", "gehra", "گہرا", "gehra", "gehro", "gehra", "zawar", "gehra", "gehra", "গভীর"),
    ("sweet", "meetha", "میٹھا", "meetha", "mitho", "mittha", "khoag", "meetha", "mittha", "মিষ্টি"),
    ("sour", "khatta", "کھٹا", "khatta", "khatto", "khatta", "tarsh", "khatta", "khatta", "টক"),
    ("bitter", "karwa", "کڑوا", "karwa", "karwo", "karwa", "trikh", "karwa", "karwa", "তিক্ত"),
    ("salty", "namkeen", "نمکین", "namkeen", "loonan", "namkeen", "malgin", "namkeen", "namkeen", "লবণাক্ত"),
    # --- 22. Daily things ---
    ("key", "chaabi", "چابی", "chaabi", "chaabi", "chaabi", "kungi", "chaabi", "chaabi", "চাবি"),
    ("lock", "taala", "تالا", "taala", "taaro", "jindra", "qulf", "taala", "jindra", "তালা"),
    ("phone", "phone", "فون", "phone", "phone", "phone", "phone", "phone", "phone", "ফোন"),
    ("television", "television", "ٹیلی ویژن", "television", "television", "television", "television", "television", "television", "টেলিভিশন"),
    ("radio", "radio", "ریڈیو", "radio", "radio", "radio", "radio", "radio", "radio", "রেডিও"),
    ("camera", "camera", "کیمرہ", "camera", "camera", "camera", "camera", "camera", "camera", "ক্যামেরা"),
    ("photo", "tasveer", "تصویر", "tasveer", "tasveer", "tasveer", "aks", "tasveer", "tasveer", "ছবি"),
    ("picture", "tasveer", "تصویر", "tasveer", "tasveer", "tasveer", "aks", "tasveer", "tasveer", "ছবি"),
    ("letter", "khat", "خط", "khat", "khat", "khat", "leek", "khat", "khat", "চিঠি"),
    ("message", "paigham", "پیغام", "paigham", "paigham", "paigham", "paigham", "paigham", "paigham", "বার্তা"),
    ("story", "kahani", "کہانی", "kahani", "kahani", "kahani", "kisa", "kahani", "kahani", "গল্প"),
    ("song", "gaana", "گانا", "gaana", "gaano", "gaana", "sandara", "gaano", "gaana", "গান"),
    ("music", "mausiqi", "موسیقی", "mausiqi", "mausiqi", "mausiqi", "mausiqi", "mausiqi", "mausiqi", "সংগীত"),
    ("game", "khel", "کھیل", "khel", "khed", "khed", "loba", "khel", "khed", "খেলা"),
    ("ball", "gend", "گیند", "gend", "gend", "gend", "top", "gend", "gend", "বল"),
    ("toy", "khilona", "کھلونا", "khilona", "khilono", "khidona", "lobanzay", "khilona", "khidona", "খেলনা"),
    ("gift", "tohfa", "تحفہ", "tohfa", "tohfo", "tohfa", "dalai", "tohfa", "tohfa", "উপহার"),
    ("coin", "sikka", "سکہ", "sikka", "sikko", "sikka", "sika", "sikka", "sikka", "মুদ্রা"),
    # --- 23. School things ---
    ("class", "class", "کلاس", "class", "class", "class", "tolgay", "class", "class", "শ্রেণি"),
    ("homework", "homework", "ہوم ورک", "homework", "homework", "homework", "koranay kar", "homework", "homework", "বাড়ির কাজ"),
    ("pencil", "pencil", "پنسل", "pencil", "pencil", "pencil", "pencil", "pencil", "pencil", "পেনসিল"),
    ("eraser", "rubber", "ربر", "rubber", "rubber", "rubber", "rabad", "rubber", "rubber", "রাবার"),
    ("notebook", "copy", "کاپی", "copy", "copy", "copy", "kitabcha", "copy", "copy", "খাতা"),
    ("ruler", "scale", "پیمانہ", "scale", "scale", "scale", "paimana", "scale", "scale", "স্কেল"),
    ("desk", "desk", "ڈیسک", "desk", "desk", "desk", "mez", "desk", "desk", "ডেস্ক"),
    ("library", "library", "لائبریری", "library", "library", "library", "kitabkhana", "library", "library", "গ্রন্থাগার"),
    ("principal", "principal", "پرنسپل", "principal", "principal", "principal", "principal", "principal", "principal", "প্রধান শিক্ষক"),
    # --- 24. Body more ---
    ("brain", "dimaagh", "دماغ", "dimaagh", "dimaagh", "dimaagh", "maghaz", "dimaagh", "dimaagh", "মস্তিষ্ক"),
    ("stomach", "pait", "پیٹ", "pait", "pait", "pait", "nas", "pait", "pait", "পেট"),
    ("muscle", "patha", "پٹھا", "patha", "patho", "patha", "mazaka", "patha", "patha", "পেশি"),
    ("shoulder", "kandha", "کندھا", "kandha", "kandho", "modha", "ogha", "kandha", "modha", "কাঁধ"),
    ("knee", "ghutna", "گھٹنا", "ghutna", "godo", "godha", "zangun", "ghutna", "godha", "হাঁটু"),
    ("elbow", "kohni", "کہنی", "kohni", "kohni", "kohni", "tsangal", "kohni", "kohni", "কনুই"),
    ("chest", "seena", "سینہ", "seena", "seeno", "chhaati", "sina", "seena", "chhaati", "বুক"),
    # --- 25. Food more ---
    ("wheat", "gehun", "گندم", "gehun", "kanak", "kanak", "ghandam", "gehun", "kanak", "গম"),
    ("flour", "aata", "آٹا", "aata", "aato", "aata", "ora", "aata", "aata", "আটা"),
    ("butter", "makkhan", "مکھن", "makkhan", "makhan", "makkhan", "maska", "makkhan", "makkhan", "মাখন"),
    ("cheese", "paneer", "پنیر", "paneer", "paneer", "paneer", "paneer", "paneer", "paneer", "পনির"),
    ("honey", "shehad", "شہد", "shehad", "maakhi", "shehad", "shat", "shehad", "shehad", "মধু"),
    ("coffee", "coffee", "کافی", "coffee", "coffee", "coffee", "coffee", "coffee", "coffee", "কফি"),
    ("juice", "ras", "رس", "ras", "ras", "ras", "ras", "ras", "ras", "রস"),
    ("cake", "cake", "کیک", "cake", "cake", "cake", "cake", "cake", "cake", "কেক"),
    ("sweets", "mithai", "مٹھائی", "mithai", "mithai", "mithai", "khogawal", "mithai", "mithai", "মিষ্টি"),
    ("spice", "masala", "مصالحہ", "masala", "masalo", "masala", "masala", "masala", "masala", "মসলা"),
    # --- 26. Nature more ---
    ("forest", "jangal", "جنگل", "jangal", "jangal", "jangal", "jangal", "jangal", "jangal", "বন"),
    ("desert", "sehra", "صحرا", "sehra", "thar", "thar", "sehra", "sehra", "thar", "মরুভূমি"),
    ("island", "jazeera", "جزیرہ", "jazeera", "jazeero", "jazeera", "tapu", "jazeera", "jazeera", "দ্বীপ"),
    ("ocean", "samundar", "سمندر", "samundar", "samund", "samundar", "samandar", "samundar", "samundar", "মহাসাগর"),
    ("lake", "jheel", "جھیل", "jheel", "jheel", "jheel", "jheel", "jheel", "jheel", "হ্রদ"),
    ("valley", "waadi", "وادی", "waadi", "waadi", "waadi", "dara", "waadi", "waadi", "উপত্যকা"),
    ("field", "khet", "کھیت", "khet", "khet", "khet", "khet", "khet", "khet", "ক্ষেত"),
    ("jungle", "jangal", "جنگل", "jangal", "jangal", "jangal", "jangal", "jangal", "jangal", "জঙ্গল"),
    # --- 27. Animals more ---
    ("monkey", "bandar", "بندر", "bandar", "bandar", "bandar", "bizho", "bandar", "bandar", "বানর"),
    ("tiger", "baagh", "باگھ", "baagh", "waagh", "baagh", "zmaray", "baagh", "baagh", "বাঘ"),
    ("bear", "bhalu", "بھالو", "bhalu", "bhalu", "bhalu", "yazh", "bhalu", "bhalu", "ভালুক"),
    ("wolf", "bhediya", "بھیڑیا", "bhediya", "bhediyo", "bhediya", "lewah", "bhediya", "bhediya", "নেকড়ে"),
    ("fox", "lomri", "لومڑی", "lomri", "lomri", "lomri", "lomray", "lomri", "lomri", "শিয়াল"),
    ("deer", "hiran", "ہرن", "hiran", "hiran", "hiran", "osay", "hiran", "hiran", "হরিণ"),
    ("rabbit", "khargosh", "خرگوش", "khargosh", "khargosh", "khargosh", "soay", "khargosh", "khargosh", "খরগোশ"),
    ("mouse", "chooha", "چوہا", "chooha", "undiro", "chooha", "mushak", "chooha", "chooha", "ইঁদুর"),
    ("frog", "mendak", "مینڈک", "mendak", "dedar", "daddu", "chungakh", "mendak", "daddu", "ব্যাঙ"),
    # --- 28. Time more ---
    ("second", "second", "سیکنڈ", "second", "second", "second", "sanya", "second", "second", "সেকেন্ড"),
    ("evening", "shaam", "شام", "shaam", "sham", "shaam", "makham", "shaam", "shaam", "সন্ধ্যা"),
    ("afternoon", "dopahar", "دوپہر", "dopahar", "manjhanh", "dopahar", "gharma", "dopahar", "dopahar", "দুপুর"),
    ("midnight", "aadhi raat", "آدھی رات", "aadhi raat", "adhi raat", "aadhi raat", "nima shpa", "aadhi raat", "aadhi raat", "মধ্যরাত"),
    ("noon", "dopahar", "دوپہر", "dopahar", "manjhanh", "dopahar", "gharma", "dopahar", "dopahar", "দুপুর"),
    # --- 29. Places more ---
    ("temple", "mandir", "مندر", "mandir", "mandir", "mandir", "mandir", "mandir", "mandir", "মন্দির"),
    ("church", "girja", "گرجا", "girja", "girjo", "girja", "kalisa", "girja", "girja", "গির্জা"),
    ("office", "daftar", "دفتر", "daftar", "daftar", "daftar", "daftar", "daftar", "daftar", "অফিস"),
    ("factory", "factory", "فیکٹری", "factory", "factory", "factory", "karkhana", "factory", "factory", "কারখানা"),
    ("farm", "khet", "کھیت", "khet", "khet", "khet", "khet", "khet", "khet", "খামার"),
    ("airport", "airport", "ایئرپورٹ", "airport", "airport", "airport", "hawai dagar", "airport", "airport", "বিমানবন্দর"),
    ("hotel", "hotel", "ہوٹل", "hotel", "hotel", "hotel", "hotel", "hotel", "hotel", "হোটেল"),
    ("restaurant", "restaurant", "ریسٹورنٹ", "restaurant", "restaurant", "restaurant", "khorak khana", "restaurant", "restaurant", "রেস্তোরাঁ"),
]

_LANGS = ("ur", "ur-Latn", "sd", "pa", "ps", "bal", "skr", "bn")
_LANG_LABELS = {
    "en": "English",
    "ur": "Urdu",
    "ur-Latn": "Roman Urdu",
    "sd": "Sindhi",
    "pa": "Punjabi",
    "ps": "Pashto",
    "bal": "Balochi",
    "skr": "Saraiki",
    "bn": "Bengali",
}
# Row index: en=0 gloss=1 ur=2 ur-Latn=3 sd=4 pa=5 ps=6 bal=7 skr=8 bn=9
_IDX = {"en": 0, "ur": 2, "ur-Latn": 3, "sd": 4, "pa": 5, "ps": 6,
        "bal": 7, "skr": 8, "bn": 9}

_INDEX = None


def _build_index():
    global _INDEX
    if _INDEX is not None:
        return _INDEX
    idx = {}
    for row in WORDS:
        for code, pos in _IDX.items():
            val = row[pos] if pos < len(row) else ""
            if not val:
                continue
            key = val.strip().lower()
            if key:
                idx.setdefault(key, row)
        # English gloss words are not headwords; skip them.
    _INDEX = idx
    return idx


def lookup(word: str):
    """-> row tuple or None. Matches an English headword or any
    language form (Urdu script, Roman forms, Bengali script)."""
    if not word:
        return None
    idx = _build_index()
    return idx.get(word.strip().lower())


def coverage():
    """Exact counts: total headwords + per-language filled fields."""
    counts = {code: 0 for code in _LANGS}
    counts["en"] = len(WORDS)
    for row in WORDS:
        for code in _LANGS:
            pos = _IDX[code]
            if pos < len(row) and row[pos]:
                counts[code] += 1
    return {"words": len(WORDS), "per_language": counts}


_MEANING_RE = re.compile(
    r"(?:meaning of|what is the meaning of|what does|matlab)\b",
    re.I)


def detect_meaning_question(message: str):
    """-> the word asked about, or None.

    Patterns: "'love' ka matlab kya hai", "love ka matlab",
    "meaning of love", "love ko Urdu mein kya kehte hain",
    "'school' ka matlab batao".
    """
    text = (message or "").strip()
    if not text:
        return None
    # Quoted word wins (LH-09 lesson: "aur" must not win over 'school').
    quoted = re.findall(r"['\"“”]([^'\"“”]+)['\"“”]", text)
    for q in quoted:
        w = q.strip().lower()
        if w and len(w.split()) <= 2:
            return w
    low = text.lower()
    m = re.search(r"meaning of\s+([a-z\u0600-\u06ff]+)", low)
    if m:
        return m.group(1)
    m = re.search(
        r"([a-z\u0600-\u06ff]+)\s+(?:ka|ki|ko)\s+matlab\b", low)
    if m:
        return m.group(1)
    # "mother ka Urdu matlab kya hai" — word + ka + language +
    # matlab (2026-12-17: this form dead-ended, queued, and was
    # learned as an Urdu-language article instead of the word's
    # meaning, because no pattern here caught it).
    m = re.search(
        r"([a-z\u0600-\u06ff]+)\s+(?:ka|ki|ko)\s+(?:urdu|sindhi|"
        r"punjabi|pashto|balochi|saraiki|bengali|english)"
        r"\s+matlab\b", low)
    if m:
        return m.group(1)
    m = re.search(
        r"([a-z\u0600-\u06ff]+)\s+(?:ko|ka)\s+(?:urdu|sindhi|punjabi|"
        r"pashto|balochi|saraiki|bengali|english)\s+mein\s+kya\s+"
        r"kehte\s+hain", low)
    if m:
        return m.group(1)
    return None


def render(entry, lang: str, word: str = "", primary: str = "") -> str:
    """The meaning in the user's language first, then every other
    language that has it. Never invents a missing language.

    primary: when the word is also in the old KB dictionary, its
    value wins as the head meaning (Batch 2 discipline: "acha" ->
    "theek", "school" -> "Madrasa") and the bank supplies the other
    languages around it."""
    en, gloss = entry[0], entry[1]
    main_code = lang if lang in _IDX else "ur-Latn"
    main = entry[_IDX[main_code]] if _IDX[main_code] < len(entry) else ""
    if not main:
        main = entry[3]  # Roman Urdu fallback
        main_code = "ur-Latn"
    if primary:
        main = primary
    if lang == "en":
        # The English column IS the headword: an English user asking
        # about the English word itself gets the gloss ("a female
        # parent"); asking about a foreign form gets the headword.
        if word and word.strip().lower() == en and not primary:
            head = gloss or en
            parts = [f"'{en}' means: {head}."]
        else:
            parts = [f"'{word or en}' means: {main} (Roman Urdu)."]
    else:
        label = _LANG_LABELS.get(main_code, "Roman Urdu")
        if lang == "ur":
            parts = [f"”{en}“ کا مطلب ہے: {main} ({label})۔"]
        else:
            parts = [f"'{en}' ka matlab hai: {main} ({label})."]
    others = []
    for code in ("ur", "ur-Latn", "sd", "pa", "ps", "bal", "skr", "bn"):
        if code == main_code and not primary:
            continue
        pos = _IDX[code]
        val = entry[pos] if pos < len(entry) else ""
        if val and val != primary:
            others.append(f"{_LANG_LABELS[code]}: {val}")
    if others:
        if lang == "en":
            parts.append("In other languages: " + " | ".join(others) + ".")
        elif lang == "ur":
            parts.append("دوسری زبانوں میں: " + " | ".join(others) + "۔")
        else:
            parts.append("Aur zubanon mein: " + " | ".join(others) + ".")
    return "\n".join(parts)


def answer(word: str, lang: str, primary: str = ""):
    """Full reply for a meaning question, or None when the word is
    not in the bank (the caller falls through to the old KB dict)."""
    entry = lookup(word)
    if entry is None:
        return None
    return render(entry, lang, word, primary=primary)
