"""Identity answers — who PakGPT is, in EVERY language it speaks.

"Pakistan ki har language samjhe" (owner order 2026-12-13 ~20:53
PKT): identity questions (name, who made me, CEO, company, where
from) must work in English, Roman Urdu, Urdu script, Punjabi
(Gurmukhi + Roman), Sindhi (script + Roman), Pashto (script +
Roman), Balochi (script + Roman), Saraiki (script + Roman) and
Bengali (script + Roman) — each answered VERBATIM in the user's own
language and script. A KB lookup cannot do this: the English KB
entry does not render into Pak languages, and the research path
hijacked "Tumhara naam kya hai?" with a FILM article (2026-12-13).

The answers are fixed strings (the same facts as the English KB
entries) — never researched, never translated on the fly.
"""

import re

# topic -> language -> verbatim answer.
IDENTITY = {
    "name": {
        "en": "My name is PakGPT — an AI assistant made by The Unknown Interactive.",
        "ur-Latn": "Mera naam PakGPT hai — main Unknown Interactive ka banaya hua AI assistant hoon.",
        "ur": "میرا نام PakGPT ہے — میں The Unknown Interactive کا بنایا ہوا AI assistant ہوں۔",
        "pa": "ਮੇਰਾ ਨਾਮ PakGPT ਹੈ — ਮੈਂ The Unknown Interactive ਦਾ ਬਣਾਇਆ ਹੋਇਆ AI assistant ਹਾਂ।",
        "pa-Latn": "Mera naa PakGPT hai — main Unknown Interactive da banaya hoya AI assistant haan.",
        "sd": "منهنجو نالو PakGPT آهي — مان The Unknown Interactive جو ٺاهيل AI assistant آهيان۔",
        "sd-Latn": "Munhjo nalo PakGPT ahe — maan Unknown Interactive jo thahil AI assistant aahiyan.",
        "ps": "زما نوم PakGPT دی — زه د The Unknown Interactive جوړ کړی AI assistant یم۔",
        "ps-Latn": "Zma num PakGPT de — za da Unknown Interactive jor karri AI assistant yam.",
        "bal": "منی نام PakGPT انت — من The Unknown Interactive ءِ جوڑ کرتگیں AI assistant آں۔",
        "bal-Latn": "Mani naam PakGPT ent — man Unknown Interactive e jor kurtagin AI assistant aan.",
        "skr": "میڈا ناں PakGPT ہے — میں The Unknown Interactive دا بݨایا ہویا AI assistant ہاں۔",
        "skr-Latn": "Meda naa PakGPT hai — main Unknown Interactive da banaya hoya AI assistant haan.",
        "bn": "আমার নাম PakGPT — আমি The Unknown Interactive-এর তৈরি AI সহকারী।",
        "bn-Latn": "Amar naam PakGPT — ami Unknown Interactive-er toiri AI shohokari.",
    },
    "maker": {
        "en": "PakGPT was made by The Unknown Interactive — its CEO is Muzamil Hussain Gupchani.",
        "ur-Latn": "PakGPT ko Unknown Interactive ne banaya hai — iska CEO Muzamil Hussain Gupchani hai.",
        "ur": "PakGPT کو The Unknown Interactive نے بنایا ہے — اس کے CEO مزمل حسین گپچانی ہیں۔",
        "pa": "PakGPT ਨੂੰ The Unknown Interactive ਨੇ ਬਣਾਇਆ ਹੈ — ਇਸ ਦੇ CEO Muzamil Hussain Gupchani ਹਨ।",
        "pa-Latn": "PakGPT nu Unknown Interactive ne banaya hai — isda CEO Muzamil Hussain Gupchani han.",
        "sd": "PakGPT کي The Unknown Interactive ٺاهيو آهي — ان جو CEO Muzamil Hussain Gupchani آهي۔",
        "sd-Latn": "PakGPT khe Unknown Interactive thahiyo ahe — hin jo CEO Muzamil Hussain Gupchani ahe.",
        "ps": "PakGPT The Unknown Interactive جوړ کړی دی — د هغه مشر (CEO) Muzamil Hussain Gupchani دی۔",
        "ps-Latn": "PakGPT Unknown Interactive jor karri de — da hagha mashar (CEO) Muzamil Hussain Gupchani de.",
        "bal": "PakGPT The Unknown Interactive ءَ جوڑ کرتگ — اے ءِ CEO Muzamil Hussain Gupchani انت۔",
        "bal-Latn": "PakGPT Unknown Interactive e jor kurtag — e e CEO Muzamil Hussain Gupchani ent.",
        "skr": "PakGPT کوں The Unknown Interactive نے بݨایا ہے — ایں دے CEO مزمل حسین گپچانی ہن۔",
        "skr-Latn": "PakGPT koon Unknown Interactive ne banaya hai — ein de CEO Muzamil Hussain Gupchani hin.",
        "bn": "PakGPT-কে The Unknown Interactive তৈরি করেছে — এর CEO Muzamil Hussain Gupchani।",
        "bn-Latn": "PakGPT-ke Unknown Interactive toiri korechhe — er CEO Muzamil Hussain Gupchani.",
    },
    "ceo": {
        "en": "The CEO of The Unknown Interactive is Muzamil Hussain Gupchani.",
        "ur-Latn": "Unknown Interactive ke CEO Muzamil Hussain Gupchani hain.",
        "ur": "The Unknown Interactive کے CEO مزمل حسین گپچانی ہیں۔",
        "pa": "The Unknown Interactive ਦੇ CEO Muzamil Hussain Gupchani ਹਨ।",
        "pa-Latn": "Unknown Interactive de CEO Muzamil Hussain Gupchani han.",
        "sd": "The Unknown Interactive جو CEO Muzamil Hussain Gupchani آهي۔",
        "sd-Latn": "Unknown Interactive jo CEO Muzamil Hussain Gupchani ahe.",
        "ps": "د The Unknown Interactive مشر (CEO) Muzamil Hussain Gupchani دی۔",
        "ps-Latn": "Da Unknown Interactive mashar (CEO) Muzamil Hussain Gupchani de.",
        "bal": "The Unknown Interactive ءِ CEO Muzamil Hussain Gupchani انت۔",
        "bal-Latn": "Unknown Interactive e CEO Muzamil Hussain Gupchani ent.",
        "skr": "The Unknown Interactive دے CEO مزمل حسین گپچانی ہن۔",
        "skr-Latn": "Unknown Interactive de CEO Muzamil Hussain Gupchani hin.",
        "bn": "The Unknown Interactive-এর CEO Muzamil Hussain Gupchani।",
        "bn-Latn": "Unknown Interactive-er CEO Muzamil Hussain Gupchani.",
    },
    "company": {
        "en": "The Unknown Interactive is the company that made PakGPT.",
        "ur-Latn": "Unknown Interactive woh company hai jis ne PakGPT banaya hai.",
        "ur": "The Unknown Interactive وہ company ہے جس نے PakGPT بنایا ہے۔",
        "pa": "The Unknown Interactive ਉਹ company ਹੈ ਜਿਸ ਨੇ PakGPT ਬਣਾਇਆ ਹੈ।",
        "pa-Latn": "Unknown Interactive oh company hai jis ne PakGPT banaya hai.",
        "sd": "The Unknown Interactive اها company آهي جنهن PakGPT ٺاهيو آهي۔",
        "sd-Latn": "Unknown Interactive aha company ahe janhan PakGPT thahiyo ahe.",
        "ps": "The Unknown Interactive هغه company ده چې PakGPT یې جوړ کړی دی۔",
        "ps-Latn": "Unknown Interactive hagha company da che PakGPT ye jor karri de.",
        "bal": "The Unknown Interactive hamah company ent ke PakGPT e jor kurtag.",
        "bal-Latn": "Unknown Interactive hamah company ent ke PakGPT e jor kurtag.",
        "skr": "The Unknown Interactive اوہ company ہے جیں PakGPT بݨایا ہے۔",
        "skr-Latn": "Unknown Interactive oh company hai jeen PakGPT banaya hai.",
        "bn": "The Unknown Interactive সেই কোম্পানি যারা PakGPT তৈরি করেছে।",
        "bn-Latn": "Unknown Interactive shei company jara PakGPT toiri korechhe.",
    },
    "from": {
        "en": "I was made in Pakistan by The Unknown Interactive.",
        "ur-Latn": "Main Pakistan mein Unknown Interactive ki taraf se banaya gaya hoon.",
        "ur": "میں پاکستان میں The Unknown Interactive کی طرف سے بنایا گیا ہوں۔",
        "pa": "ਮੈਨੂੰ ਪਾਕਿਸਤਾਨ ਵਿੱਚ The Unknown Interactive ਵੱਲੋਂ ਬਣਾਇਆ ਗਿਆ ਹੈ।",
        "pa-Latn": "Mainu Pakistan vich Unknown Interactive wallon banaya gaya hai.",
        "sd": "مان کي پاڪستان ۾ The Unknown Interactive طرفان ٺاهيو ويو آهي۔",
        "sd-Latn": "Maan khe Pakistan mein Unknown Interactive tarfan thahiyo wayo ahe.",
        "ps": "زه په پاکستان کې د The Unknown Interactive لخوا جوړ شوی یم۔",
        "ps-Latn": "Za pa Pakistan ke da Unknown Interactive lakhwa jor shawi yam.",
        "bal": "Man Pakistan e The Unknown Interactive e jor kurtagin.",
        "bal-Latn": "Man Pakistan e Unknown Interactive e jor kurtagin.",
        "skr": "مینوں پاکستان وچ The Unknown Interactive ولوں بݨایا گیا ہے۔",
        "skr-Latn": "Mainu Pakistan vich Unknown Interactive wallon banaya gaya hai.",
        "bn": "আমাকে পাকিস্তানে The Unknown Interactive তৈরি করেছে।",
        "bn-Latn": "Amake Pakistane Unknown Interactive toiri korechhe.",
    },
    "mission": {
        # WHY PakGPT was made — CORRECTED by the owner (voice
        # 2026-12-14 ~17:43 PKT): the "log yaad rakhenge" part is
        # WRONG and is dropped completely. ONLY these two reasons.
        # REWORDED by the owner (voice 2026-12-16 ~09:16 PKT):
        # "gareeb logon ke liye muft" is OUT — it sounds like
        # charity ("bheek de raha hai") and poor people would feel
        # bad. Reason 1 is now his framing: made for people who
        # are FED UP with ChatGPT's paid subscription — completely
        # free, for everyone. Reason 2 (represent Pakistan) is
        # unchanged. The word "gareeb" / "poor people" must NEVER
        # appear in the mission text in ANY language. "Yehi bas
        # reason." The engine may phrase it in its own words around
        # THESE TWO REASONS ONLY — no "yaad rakhenge", no extra
        # reasons, no charity framing.
        "en": "The Unknown Interactive made me for people who are fed up with ChatGPT's paid subscription — a completely FREE AI for everyone. And our purpose is to represent Pakistan to the world: Pakistan is not less than anyone in technology. Its CEO is Muzamil Hussain Gupchani.",
        "ur-Latn": "Mujhe Unknown Interactive ne un logon ke liye banaya hai jo ChatGPT ki paid subscription le kar bezaar ho chuke hain — bilkul muft, sab ke liye aik FREE AI. Aur hamara maqsad Pakistan ko duniya ke saamne represent karna hai — Pakistan technology mein kisi se kam nahi hai. Iska CEO Muzamil Hussain Gupchani hai.",
        "ur": "مجھے The Unknown Interactive نے ان لوگوں کے لیے بنایا ہے جو ChatGPT کی پیڈ سبسکرپشن لے کر بیزار ہو چکے ہیں — بالکل مفت، سب کے لیے۔ اور ہمارا مقصد پاکستان کو دنیا کے سامنے پیش کرنا ہے — پاکستان ٹیکنالوجی میں کسی سے کم نہیں ہے۔ اس کے CEO مزمل حسین گپچانی ہیں۔",
        "pa": "ਮੈਨੂੰ The Unknown Interactive ਨੇ ਉਨ੍ਹਾਂ ਲੋਕਾਂ ਲਈ ਬਣਾਇਆ ਹੈ ਜੋ ChatGPT ਦੀ ਪੇਡ ਸਬਸਕ੍ਰਿਪਸ਼ਨ ਲੈ ਕੇ ਅੱਕ ਚੁੱਕੇ ਹਨ — ਬਿਲਕੁਲ ਮੁਫ਼ਤ, ਸਭ ਲਈ। ਅਤੇ ਸਾਡਾ ਮਕਸਦ ਪਾਕਿਸਤਾਨ ਨੂੰ ਦੁਨੀਆ ਸਾਹਮਣੇ ਪੇਸ਼ ਕਰਨਾ ਹੈ — ਪਾਕਿਸਤਾਨ ਤਕਨਾਲੋਜੀ ਵਿੱਚ ਕਿਸੇ ਤੋਂ ਘੱਟ ਨਹੀਂ ਹੈ। ਇਸ ਦੇ CEO Muzamil Hussain Gupchani ਹਨ।",
        "pa-Latn": "Mainu Unknown Interactive ne ohna lokan layi banaya hai jo ChatGPT di paid subscription le ke akk chuke han — bilkul muft, sab layi. Ate saada maqsad Pakistan nu duniya de saamne pesh karna hai — Pakistan technology vich kise ton ghatt nahi hai. Isda CEO Muzamil Hussain Gupchani han.",
        "sd": "مونکي The Unknown Interactive انهن ماڻهن لاءِ ٺاهيو آهي جيڪي ChatGPT جي پيڊ سبسڪرپشن وٺي بيزار ٿي چڪا آهن — بالڪل مفت، سڀني لاءِ. ۽ اسان جو مقصد پاڪستان کي دنيا جي سامهون پيش ڪرڻ آهي — پاڪستان ٽيڪنالاجي ۾ ڪنهن کان گهٽ ناهي. ان جو CEO Muzamil Hussain Gupchani آهي.",
        "sd-Latn": "Munkhe Unknown Interactive unhan manhan laye thahiyo ahe jeke ChatGPT je paid subscription wathi bezar thi chuka ahin — bilkul muft, sabhni laye. Ain asan jo maqsad Pakistan khe duniya je samhun pesh karan ahe — Pakistan technology mein khen khan ghatt nahe. Hin jo CEO Muzamil Hussain Gupchani ahe.",
        "ps": "ما The Unknown Interactive د هغو خلکو لپاره جوړ کړی یم چې د ChatGPT پېډ سبسکرپشن څخه ستړي شوي دي — په بشپړ ډول وړیا، د ټولو لپاره. او زموږ موخه دا ده چې پاکستان نړۍ ته وړاندې کړو — پاکستان په ټیکنالوژۍ کې له چا څخه کم نه دی. د هغه مشر (CEO) Muzamil Hussain Gupchani دی.",
        "ps-Latn": "Ma Unknown Interactive da hagho khalko lapara jor karri yam che da ChatGPT paid subscription na starri shawi di — pa bashpar dol wrya, da tolo lapara. Aw zamung mokha da de che Pakistan naray ta wrande karru — Pakistan pa technology ke la cha sakha kam na de. Da hagha mashar (CEO) Muzamil Hussain Gupchani de.",
        "bal": "منی The Unknown Interactive ءَ آ مردماں ءِ واستا جوڑ کرتگ کہ ChatGPT ءِ پیڈ سبسکرپشن ءَ بیزار بوت اَنت — بالکل مفت، ھمک ءِ واستا. ءُ مئے مقصد ایش انت کہ پاکستان ءَ دنیا ءِ دیما پیش بکن ایں — پاکستان ٹیکنالوجی ءَ چہ کس ءَ کم نہ انت. اے ءِ CEO Muzamil Hussain Gupchani انت.",
        "bal-Latn": "Mani Unknown Interactive e a marduman e wasta jor kurtag ke ChatGPT e paid subscription e bezar bot ant — bilkul muft, hamuk e wasta. O mai maqsad esh ent ke Pakistan e duniya e dema pesh bukun en — Pakistan technology e che kas e kam na ent. E e CEO Muzamil Hussain Gupchani ent.",
        "skr": "میکوں The Unknown Interactive نے انہاں لوکاں کیتے بݨایا ہے جو ChatGPT دی پیڈ سبسکرپشن گھن کے بیزار تھی چکے ہن — بالکل مفت، سبھاں کیتے۔ تے ساڈا مقصد پاکستان کوں دنیا دے سامھݨے پیش کرنا ہے — پاکستان ٹیکنالوجی وچ کہیں توں گھٹ نئیں ہے۔ ایں دے CEO مزمل حسین گپچانی ہن۔",
        "skr-Latn": "Maikoon Unknown Interactive ne unhaan lokaan kite banaya hai jo ChatGPT di paid subscription ghin ke bezaar thi chuke hin — bilkul muft, sabhan kite. Te saada maqsad Pakistan koon duniya de samhne pesh karna hai — Pakistan technology vich kaheen ton ghatt nein hai. Ein de CEO Muzamil Hussain Gupchani hin.",
        "bn": "The Unknown Interactive আমাকে তাদের জন্য তৈরি করেছে যারা ChatGPT-এর পেইড সাবস্ক্রিপশন নিয়ে বিরক্ত হয়ে গেছে — সম্পূর্ণ বিনামূল্যে, সবার জন্য। আর আমাদের উদ্দেশ্য পাকিস্তানকে বিশ্বের সামনে তুলে ধরা — প্রযুক্তিতে পাকিস্তান কারও চেয়ে কম নয়। এর CEO Muzamil Hussain Gupchani।",
        "bn-Latn": "Unknown Interactive amake tader jonno toiri korechhe jara ChatGPT-er paid subscription niye birokto hoye gechhe — shompurno binamulle, shobar jonno. Ar amader uddeshyo Pakistan-ke bishwer shamne tule dhora — projuktite Pakistan karo cheye kom noy. Er CEO Muzamil Hussain Gupchani.",
    },
    # FC-110/111 (2026-12-15): the COMPANY's founder. This topic
    # fires ONLY when the company is named ("The Unknown
    # Interactive ke founder kaun hain?") — "Pakistan ke baani
    # kaun hain?" is a DIFFERENT question (Quaid-e-Azam Muhammad
    # Ali Jinnah) and must never reach identity; it is answered by
    # the KB founder entries. Only en/ur-Latn/ur are spelled out —
    # answer() falls back to ur-Latn for the other languages.
    "founder": {
        "en": "The founder of The Unknown Interactive is Muzamil Hussain Gupchani — he is also its CEO, and he made PakGPT.",
        "ur-Latn": "The Unknown Interactive ke founder Muzamil Hussain Gupchani hain — wo is ke CEO bhi hain, aur unhi ne PakGPT banaya hai.",
        "ur": "The Unknown Interactive کے founder مزمل حسین گپچانی ہیں — وہ اس کے CEO بھی ہیں، اور انہی نے PakGPT بنایا ہے۔",
    },
    # Online status (Round 4 S-01–S-04, D-05). The reply NEVER
    # contains the banned word — it is written without it in every
    # language. "yahin" / "here" is in the Roman Urdu answer so a
    # "kahan ho" question is answered with a place.
    "online": {
        "en": "Yes, I'm online right now — I'm here and ready to chat. What would you like to ask?",
        "ur-Latn": "Haan, main online hoon aur yahin hoon — aap jab chahein mujh se baat kar sakte hain. Kya poochna hai?",
        "ur": "ہاں، میں آن لائن ہوں اور یہیں ہوں — آپ جب چاہیں مجھ سے بات کر سکتے ہیں۔ کیا پوچھنا ہے؟",
        "pa": "ਹਾਂ, ਮੈਂ ਆਨਲਾਈਨ ਹਾਂ ਅਤੇ ਇੱਥੇ ਹਾਂ — ਤੁਸੀਂ ਜਦੋਂ ਚਾਹੋ ਮੇਰੇ ਨਾਲ ਗੱਲ ਕਰ ਸਕਦੇ ਹੋ। ਕੀ ਪੁੱਛਣਾ ਹੈ?",
        "pa-Latn": "Haan, main online haan te ethe haan — tusi jadon chaho mere naal gal kar sakde ho. Ki puchhna hai?",
        "sd": "ها، مان آن لائين آهيان ۽ هتي آهيان — توھان جڏهن چاهيو مون سان ڳالهائي سگهو ٿا. ڇا پڇڻو آهي؟",
        "sd-Latn": "Haa, maan online aahiyan aen heti aahiyan — tawhan jadhen chahiyo munh san galhai sagho tha. Chha puchhno ahe?",
        "ps": "هو، زه آنلاین یم او دلته یم — تاسو کله چې وغواړئ له ما سره خبرې کولی شئ. څه پوښتل غواړئ؟",
        "ps-Latn": "Ho, za online yam au dalta yam — taso kala che ghwarhe za sara khabare kawaly she. Tsa pukhtal ghwarhe?",
        "bal": "هاں، من آن لائين آں ءُ ایدا آں — تو کدی ءَ ھم منی ھمراھ گپ جن ئے. چی پچار ئے؟",
        "bal-Latn": "Haan, man online aan u eda aan — taw kade ham mani hamrah gap jan e. Chi pachar e?",
        "skr": "ہاں، میں آن لائین ہاں تے ایتھاں ہاں — تساں جدوں چاہو میڈے نال گل کر سگدے او. کی پچھنا اے؟",
        "skr-Latn": "Haan, main online haan te ethaan haan — tusan jadon chaho mede naal gal kar sagde ho. Ki puchhna hai?",
        "bn": "হ্যাঁ, আমি অনলাইনে আছি — আপনি যখন চান আমার সাথে কথা বলতে পারেন। কী জানতে চান?",
        "bn-Latn": "Hyan, ami online achhi — apni jokhon chan amar shathe kotha bolte paren. Ki jante chan?",
    },
    # Self-intro (Round 4 S-11/S-12: "Mujhe apne baare mein batao").
    # About ME — never a stranger's biography from research.
    "self": {
        "en": "I'm PakGPT — an AI assistant made by The Unknown Interactive. I can answer questions, tell stories, write songs and poems, help you learn, and chat with you in your own language. What would you like to do?",
        # The Latin-script answers say "Unknown Interactive" WITHOUT
        # "The": the standalone word "the" trips the English-word
        # check on a Roman Urdu reply (Round 5 GSD S-11/S-12).
        # "Unknown Interactive" still states the maker (the D-15/D-16
        # check looks for "unknown interactive" only).
        "ur-Latn": "Main PakGPT hoon — Unknown Interactive ka banaya hua AI assistant. Main sawalon ke jawab de sakta hoon, kahaniyan suna sakta hoon, geet aur sher likh sakta hoon, seekhne mein madad kar sakta hoon, aur aap ki zuban mein baat kar sakta hoon. Batao, kya karna hai?",
        "ur": "میں PakGPT ہوں — The Unknown Interactive کا بنایا ہوا AI assistant۔ میں سوالوں کے جواب دے سکتا ہوں، کہانیاں سنا سکتا ہوں، گیت اور شعر لکھ سکتا ہوں، سیکھنے میں مدد کر سکتا ہوں، اور آپ کی زبان میں بات کر سکتا ہوں۔ بتاؤ، کیا کرنا ہے؟",
        "pa": "ਮੈਂ PakGPT ਹਾਂ — The Unknown Interactive ਦਾ ਬਣਾਇਆ ਹੋਇਆ AI assistant। ਮੈਂ ਸਵਾਲਾਂ ਦੇ ਜਵਾਬ ਦੇ ਸਕਦਾ ਹਾਂ, ਕਹਾਣੀਆਂ ਸੁਣਾ ਸਕਦਾ ਹਾਂ, ਗੀਤ ਅਤੇ ਸ਼ੇਅਰ ਲਿਖ ਸਕਦਾ ਹਾਂ, ਸਿੱਖਣ ਵਿੱਚ ਮਦਦ ਕਰ ਸਕਦਾ ਹਾਂ, ਅਤੇ ਤੁਹਾਡੀ ਭਾਸ਼ਾ ਵਿੱਚ ਗੱਲ ਕਰ ਸਕਦਾ ਹਾਂ। ਦੱਸੋ, ਕੀ ਕਰਨਾ ਹੈ?",
        "pa-Latn": "Main PakGPT haan — Unknown Interactive da banaya hoya AI assistant. Main sawalan de jawab de sakda haan, kahaniyan suna sakda haan, geet te sher likh sakda haan, sikhhan vich madad kar sakda haan, te tuhadi bhasha vich gal kar sakda haan. Dasso, ki karna hai?",
        "sd": "مان PakGPT آهيان — The Unknown Interactive جو ٺاهيل AI assistant. مان سوالن جا جواب ڏئي سگهان ٿو، ڪهاڻيون ٻڌائي سگهان ٿو، گيت ۽ شعر لکي سگهان ٿو، سکڻ ۾ مدد ڪري سگهان ٿو، ۽ توھانجي ٻولي ۾ ڳالهائي سگهان ٿو. ٻڌايو، ڇا ڪرڻو آهي؟",
        "sd-Latn": "Maan PakGPT aahiyan — Unknown Interactive jo thahil AI assistant. Maan sawalan ja jawab deyi saghan tho, kahaniyoon budhai saghan tho, geet aen sher likhi saghan tho, sikhan mein madad kari saghan tho, aen tawhanji boli mein galhai saghan tho. Budhayo, chha karno ahe?",
        "ps": "زه PakGPT یم — د The Unknown Interactive جوړ کړی AI assistant. زه د پوښتنو ځوابونه ورکولی شم، کیسې ویلای شم، سندرې او شعرونه لیکلی شم، په زده کړه کې مرسته کولی شم، او ستاسو په ژبه خبرې کولی شم. ووایه، څه کول غواړې؟",
        "ps-Latn": "Za PakGPT yam — da Unknown Interactive jor karri AI assistant. Za da pukhtano zwabuna warkawaly sham, kise wayaly sham, sandare au sharuna likhaly sham, pa zdakra ke mrasta kawaly sham, au staso pa zhaba khabare kawaly sham. Wawaya, tsa kawal ghwarhe?",
        "bal": "من PakGPT آں — The Unknown Interactive ءِ جوڑ کرتگیں AI assistant. من سوالانی جَواب دات کن آں، قصہ گوں کن آں، گیت ءُ شعر نبشت کن آں، سکینگ ءَ مدد کن آں، ءُ ترا زُبان ءَ گپ جن آں. بگو، چی کن ئے؟",
        "bal-Latn": "Man PakGPT aan — Unknown Interactive e jor kurtagin AI assistant. Man sawalani jawab dat kan aan, qissa gon kan aan, geet u shar nibisht kan aan, siking e madad kan aan, u tara zuban e gap jan aan. Bego, chi kan e?",
        "skr": "میں PakGPT ہاں — The Unknown Interactive دا بݨایا ہویا AI assistant۔ میں سوالاں دے جواب دے سگدا ہاں، کہانیاں سݨا سگدا ہاں، گیت تے شعر لکھ سگدا ہاں، سکھݨ وچ مدد کر سگدا ہاں، تے تیڈی ٻولی وچ گل کر سگدا ہاں۔ دسو، کی کرنا اے؟",
        "skr-Latn": "Main PakGPT haan — Unknown Interactive da banaya hoya AI assistant. Main sawalan de jawab de sagda haan, kahaniyan suna sagda haan, geet te sher likh sagda haan, sikhhan vich madad kar sagda haan, te tedi boli vich gal kar sagda haan. Dasso, ki karna hai?",
        "bn": "আমি PakGPT — The Unknown Interactive-এর তৈরি AI সহকারী। আমি প্রশ্নের উত্তর দিতে পারি, গল্প শোনাতে পারি, গান আর কবিতা লিখতে পারি, শিখতে সাহায্য করতে পারি, আর আপনার ভাষায় কথা বলতে পারি। বলুন, কী করতে চান?",
        "bn-Latn": "Ami PakGPT — Unknown Interactive-er toiri AI shohokari. Ami proshner uttor dite pari, golpo shonate pari, gaan ar kobita likhte pari, shikhte shahajjo korte pari, ar apnar bhashay kotha bolte pari. Bolun, ki korte chan?",
    },
}

# --- Detection patterns (lowercased message, spaces normalised). ---
# A name question must be about YOU (second person): "Us ka naam
# kya hai?" (what is HIS name) is not PakGPT's name. A maker
# question must be about YOU or PakGPT ("Ye kis ne banaya?" is
# about a thing, not us). A CEO question must not name another
# company ("Apple ka CEO kaun hai?" goes to research).
_NAME_WORDS = (
    "name", "naam", "naa", "na", "nalo", "naalo", "num",
    "ਨਾਮ", "ਨਾਂ", "نالو", "نوم", "نام", "ناں", "নাম",
)
_NAME_Q = (
    "what", "kya", "kia", "ki", "chha", "cha", "chi", "tsa", "ke", "kaun",
    "kun", "kair", "ਕੀ", "ਕੌਣ", "ڇا", "چا", "څه", "چی", "کی", "کیا", "کیر",
    "কী", "কে",
)
# A name ASK — the phrases that actually ask PakGPT's name. Used by
# detect() to require question shape: a STATEMENT that mentions
# "naam" ("naam wala mashwara acha laga, kal dukan ka kaam shuru
# kar ke tumhe bataonga" — Round 4 C10T4) is about the name ADVICE,
# not asking PakGPT's name. All 15 test name cases end with "?" /
# "؟", so the question-mark branch covers them; this regex covers
# a name question written without one.
_NAME_ASK_RE = re.compile(
    r"(what is your name|tumhara naam|tuhada naa|tuhinjo nalo|"
    r"tuhinjo naalo|taw naam|apnar naam|naam kya|naa ki|naa ke|"
    r"nam ki|nalo chha|naalo chha|"
    r"num tsa|naam chi|naam batao|naam batayen|"
    r"تمہارا نام|تہاڈا نام|تیڈا ناں|توهانجو نالو|آپنار نام|"
    r"আপনার নাম|ਤੁਹਾਡਾ ਨਾਮ|ستا نوم|تئی نام)")
_YOU_WORDS = (
    "your", "tumhara", "tumhari", "tumhare", "tera", "teri",
    "tuhada", "tuhadi", "tuhade", "tuhinjo", "tuhinji", "sta", "zma",
    "taw", "mani", "meda", "tusaada", "amar", "tomar", "apnar",
    "tum", "tusi", "tu", "aap", "you", "tumhe", "tuhanu",
    # "aapko" (you, accusative) — the owner-test "ess bandy"
    # question (2026-12-14 ~17:40 PKT) uses it, and the
    # whole-word check missed "aap" inside "aapko".
    "aapko", "tumhein", "tujhe",
    "تمہارا", "تمھارا", "تیرا", "تمہارے", "توهانجو", "توهان",
    "ستا",  # Pashto: your
    "تئی", "ترا",  # Balochi: your
    "تیڈا", "تہاڈا",  # Saraiki: your
    "ਤੁਹਾਡਾ", "ਤੇਰਾ", "ਤੁਸੀਂ", "ਤੂੰ",
    "তোমার", "আপনার", "তোমাকে", "তুমি", "আপনি",
)
# "Bandy" as a REAL proper noun — the company (Bandy
# Incorporated, Garland, Texas), the sport (bandy, like ice
# hockey), the English word. When one of these markers is in the
# message, "bandy" is a legitimate research subject, NOT the
# Roman Urdu common noun "person" (FC-059 negatives, 2026-12-14:
# the blanket bandy strip broke every legitimate Bandy question).
# Twins: pipeline._BANDY_PROPER_MARKERS, research._BANDY_PROPER_MARKERS.
_BANDY_PROPER = (
    "incorporated", "sport", "hockey", "company", "history",
    "garland", "texas", "dhanbad", "jharkhand", "word",
)
_MAKER_PHRASES = (
    "who made", "who created", "kis ne banaya", "kisne banaya",
    "kon banaya", "kin banaya", "kine banaya", "kis ne thahiyo",
    "khin thahiyo", "cha jor", "che jor", "ke toiri", "ke banayeche",
    "banan wala", "banane wala", "banane wali", "banane wala kaun",
    "kis ne banaya hai", "tumhe kis ne banaya", "tuhanu kin banaya",
    # "bnaya" is the common misspelling of "banaya" — the
    # canonicalizer does not fix it (owner phone test 2026-12-14
    # ~17:40 PKT: "q bnaya hy aapko ess bandy ny").
    "kis ne bnaya", "kisne bnaya", "tumhe kis ne bnaya",
    "kyun bnaya", "kyun banaya", "kis liye banaya", "kis liye bnaya",
    "kyun banaya hai", "kyun bnaya hai",
    "کيس ٺاهيو", "کس نے بنایا", "ਕਿਸ ਨੇ ਬਣਾਇਆ", "কে তৈরি",
)
_OTHER_COMPANIES = (
    "apple", "google", "microsoft", "meta", "facebook", "tesla",
    "amazon", "samsung", "pcb", "psl", "hbl",
)
_CEO_WORDS = ("ceo", "chief executive")
_COMPANY_Q = (
    "what", "kya", "kia", "kaun", "kon", "ki", "chha", "chi", "ke",
    "bare", "batao", "ਕੀ", "ڇا", "څه", "কী",
)
_FROM_WORDS = (
    "kahan se", "where from", "where are you from", "kidhar se",
    "kithon", "kahan ke", "kahan ka", "kithe", "kithay", "kuthe",
    "ਕਿੱਥੋਂ", "کہاں سے", "ڪٿان", "چېرې", "کجا", "কোথা", "kothe",
    "kahan se ho", "kithon de",
)


def _has_word(text: str, words) -> bool:
    """Whole-word (or whole-phrase) match only. A bare substring
    check fired the identity rule on nonsense: "na" inside "banana"
    + "tum" inside "quantum" + "what" answered a purple-quantum-
    banana question with "My name is PakGPT" (verified)."""
    padded = " " + text + " "
    return any((" " + w + " ") in padded for w in words)


# FC-118 (2026-12-15, owner phone test ~13:28 PKT): "who are you".
# "Kon ho aap" / "Tum kaun ho" / "Who are you" / "Aap kaun hain"
# never reached identity (no rule matched), so "Kon ho aap" fell
# to research — a SoundCloud artist named "Kon Ho" was dumped with
# a source line — and "Tum kaun ho" fell to a random topic change
# (cricket / science). The IDENTITY table already holds the "self"
# answers in 14 languages; detect() just never returned "self".
# Shapes (normalised string, spaces collapsed):
# - English: "who are you" / "who r u" / "who are u"; bare "what
#   are you" ONLY as the whole message ("What are you doing?" is
#   chat, never identity).
# - Roman Urdu: "(kon|kaun) (ho|hain|hai)" with a second-person
#   word (tum/aap/tu/you...), or as the whole message ("Kon ho?",
#   "Kaun ho bhai?"); "(tum|aap|tu) (kya|kia) (ho|hain|hai)".
# - Urdu script: "(آپ|تم|تو) کون (ہو|ہیں|ہے)" or bare "کون ہو/ہیں".
# - About yourself: "apne/tumhare/aapke baare (mein|me)" (mirrors
#   the router's 1e8 rule so the identity branch works even when
#   that rule is bypassed), "tell me about yourself", "introduce
#   yourself", "apna introduction/taaruf".
# Guards: "kaun se" (which city — "Tum kaun se sheher se ho?")
# never matches: the regex needs "kaun" directly before ho/hain/
# hai. "Pakistan ke baani kaun hain?" has no second-person word
# and is not the bare shape, so it never reaches identity (the KB
# founder entries answer it). "Woh kaun hain?" (who is HE?) has no
# second-person word either. "Mere baare mein" (about ME, the
# user) is not "apne baare mein".
_SELF_EN_RE = re.compile(
    r"\bwho\s+are\s+(you|u)\b|\bwho\s+r\s+u\b")
_SELF_UR_RE = re.compile(r"\b(kon|kaun)\s+(ho|hain|hai)\b")
_SELF_UR_BARE_RE = re.compile(
    r"^(kon|kaun)\s+(ho|hain|hai)(\s+(bhai|brother|jan|dost))?$")
_SELF_WHAT_RE = re.compile(
    r"\b(tum|aap|tu|you)\s+(kya|kia)\s+(ho|hain|hai)\b")
_SELF_SCRIPT_RE = re.compile(r"(آپ|تم|تو)\s+کون\s+(ہو|ہیں|ہے)")
_SELF_SCRIPT_BARE_RE = re.compile(r"^کون\s+(ہو|ہیں)$")
_SELF_ABOUT_RE = re.compile(
    r"(\b(apne|tumhare|aapke)\s+baare\s+(mein|main|me)\b"
    r"|\btell me about yourself\b|\bintroduce yourself\b"
    r"|\bapna\s+(introduction|taaruf)\b|اپنے\s+بارے\s+میں)")
# Deploy E follow-up (Sindhi identity, live 2026-12-15 ~23:24 PKT):
# "توهان ڪير آهيو؟" / "تون ڪير آهين؟" and Roman "Tuhinjo keer
# aahiyo?" got a Sindhi "don't know" — no Sindhi self pattern
# existed. Script: توهان/تون + ڪير + آهيو/آهيون/آهي/آهين.
# Roman: tuhinjo/tuhanjo/tu + keer/kair + aahiyo/aahyo/aahiyan/
# ahe/aahe, plus the bare "keer aahiyo?" shape.
_SELF_SD_SCRIPT_RE = re.compile(
    r"(توهان|تون)\s+ڪير\s+(آهيو|آهيون|آهي|آهين)")
_SELF_SD_SCRIPT_BARE_RE = re.compile(
    r"^ڪير\s+(آهيو|آهيون|آهي|آهين)$")
_SELF_SD_LATN_RE = re.compile(
    r"\b(tuhinjo|tuhanjo|tu)\s+(keer|kair)\s+"
    r"(aahiyo|aahyo|aahiyan|ahe|aahe)\b")
_SELF_SD_LATN_BARE_RE = re.compile(
    r"^(keer|kair)\s+(aahiyo|aahyo|aahiyan|ahe|aahe)$")


def is_self_question(message: str) -> bool:
    """True when the message asks PakGPT who it is (FC-118).

    Canonical check shared by detect() and the research guard
    (research_guard.is_identity_question) so the two layers can
    never drift apart. Works on raw or canonicalised text.
    """
    if not message:
        return False
    norm = " ".join(re.sub(
        r"[^a-z0-9\u0600-\u06ff\u0900-\u097f\u0a00-\u0a7f\u0980-\u09ff ]",
        " ", (message or "").lower()).split())
    if _SELF_EN_RE.search(norm):
        return True
    if _SELF_WHAT_RE.search(norm):
        return True
    if _SELF_ABOUT_RE.search(norm):
        return True
    if _SELF_SCRIPT_RE.search(norm) or _SELF_SCRIPT_BARE_RE.match(norm):
        return True
    if _SELF_SD_SCRIPT_RE.search(norm) \
            or _SELF_SD_SCRIPT_BARE_RE.match(norm):
        return True
    if _SELF_SD_LATN_RE.search(norm) \
            or _SELF_SD_LATN_BARE_RE.match(norm):
        return True
    if _SELF_UR_RE.search(norm):
        # Second person present ("Kon ho aap", "Tum kaun ho"), or
        # the bare shape ("Kon ho?", "Kaun ho bhai?").
        if _has_word(norm, _YOU_WORDS):
            return True
        if _SELF_UR_BARE_RE.match(norm):
            return True
    # Bare English "what are you" — whole message only.
    if norm == "what are you":
        return True
    return False


def detect(message: str) -> str | None:
    """Identity topic for the message, or None.

    Order matters: maker/CEO/company first (they contain "name"-like
    words too), then name, then where-from.
    """
    low = " " + re.sub(r"[^a-z0-9\u0600-\u06ff\u0900-\u097f"
                       r"\u0a00-\u0a7f\u0980-\u09ff ]", " ",
                       message.lower()) + " "
    norm = " ".join(low.split())
    # Online status (Round 4 S-01–S-04, D-05): "Pakgpt online hy",
    # "Tum offline ho ya online". The router has its own early rule
    # for this; detect() covers it too so the identity branch works
    # even when the router's rule is bypassed. "Online class" is not
    # a status question — the message must be about ME / PakGPT.
    if "online" in norm or "offline" in norm:
        if "pakgpt" in norm or _has_word(norm, _YOU_WORDS):
            return "online"
    # "Tum ChatGPT ho ya kuch aur" (Round 4 D-16): a question about
    # whether I AM ChatGPT is a maker question — I am PakGPT, made
    # by The Unknown Interactive, not ChatGPT. Without this, the
    # message reached the KB and matched the garbage entry
    # "tum kahan ho" -> "kahan ho".
    if "chatgpt" in norm and _has_word(norm, _YOU_WORDS):
        return "maker"
    # "Why was I made?" — the MISSION question (owner phone test
    # 2026-12-14 ~17:40 PKT: "Aur q bnaya hy aapko ess bandy ny
    # koi khaas wajah"). "q" canonicalizes to "kya", so the
    # why-signal is "koi khaas wajah" (any special reason) or
    # "kyun"/"why"/"kis liye". "bnaya" is the misspelling of
    # "banaya" — the canonicalizer does not fix it, so both
    # forms are matched. "ess bandy" (this person) is how the
    # user refers to the maker — NEVER a proper noun to research.
    # STANDING RULE (owner 2026-12-14 ~17:41 PKT): "LEARN, DON'T
    # DUMP" — research is for learning only, never shown raw to
    # the user; the answer here is the mission, composed, never
    # a web dump.
    _made = _has_word(norm, ("banaya", "bnaya", "banane", "made", "make",
                             "created"))
    _why = ("koi khaas wajah" in norm or "khaas wajah" in norm
            or _has_word(norm, ("kyun", "kyu", "why", "kis liye")))
    _you = "pakgpt" in norm or _has_word(norm, _YOU_WORDS)
    _bandy = _has_word(norm, ("bandy", "banday", "banda", "bande"))
    _who_q = _has_word(norm, ("kya", "kyun", "kyu", "why", "who", "kis",
                             "kaun", "banane"))
    # FC-059 (2026-12-14): the fix case expects the MISSION answer
    # for EVERY "who/why made you" question about PakGPT — the
    # mission answer contains the maker (Unknown Interactive, CEO
    # Muzamil Hussain Gupchani) PLUS the two reasons, so it subsumes
    # the short maker answer. "aapko kis ne banaya", "aapko banane
    # wala kaun hai", "tumhe kis bandy ne banaya" all go to mission.
    # (Before: only why-questions went to mission; who-questions got
    # the short maker answer and failed FC-059 P02/P06/P10/P11.)
    if _made and (_you or _bandy) and (_why or _who_q):
        return "mission"
    # Mission BY NAME (2026-12-16, owner order ~09:16 PKT):
    # "What is the mission of PakGPT?" / "PakGPT ka mission kya
    # hai?" / "Tumhara mission kya hai?" — a question that names
    # the mission itself. The guard is the self-reference (PakGPT
    # / you-words): a mission question about anything else
    # ("Apollo 11 mission", "NASA missions") has no self-
    # reference and still reaches KB / research.
    if _has_word(norm, ("mission", "مشن")) and _you:
        return "mission"
    # Mission in URDU SCRIPT (2026-12-16): "پاک جی پی ٹی کیوں
    # بنایا گیا؟" — the Latin word lists above never match script
    # text (canonicalize leaves script untouched), so script
    # mission questions fell to the honest limitation instead of
    # the mission answer. Self-name in script + "کیوں/کس لیے" +
    # "بنایا", or the word "مشن" itself.
    if "پاک جی پی ٹی" in norm and (
            (_has_word(norm, ("کیوں", "کس لیے"))
             and _has_word(norm, ("بنایا", "بنائے")))
            or _has_word(norm, ("مشن",))):
        return "mission"
    # FC-059 P12: "is banday ka naam kya hai" (what is this
    # person's name?) — no "made" word, so neither mission nor
    # maker fires; answer with the maker's name (CEO). Guarded by
    # the proper-noun markers: "Bandy company ka naam kya hai" is
    # research about the company, never identity.
    if _bandy and _has_word(norm, ("naam", "name")) \
            and not _has_word(norm, _BANDY_PROPER):
        return "maker"
    # "Who made [you]?" with the maker as "ess bandy" (this
    # person): the chat is with PakGPT, so "banaya" refers to
    # PakGPT's making. A question word is required, so a
    # statement like "is banday ne ghar banaya" does not fire.
    if _made and _bandy and _has_word(
            norm, ("kya", "kyun", "kyu", "why", "who", "kis", "kaun")):
        return "maker"
    if _has_word(norm, _CEO_WORDS) and not _has_word(norm, _OTHER_COMPANIES):
        return "ceo"
    if any(p in norm for p in _MAKER_PHRASES) and (
            "pakgpt" in norm or _has_word(norm, _YOU_WORDS)):
        return "maker"
    # FC-110/111 (2026-12-15): the COMPANY founder — fires ONLY
    # when "unknown interactive" is named AND a founder word is
    # present ("founder", "baani", "bani"). "Pakistan ke baani
    # kaun hain?" names no company, so it never reaches identity;
    # the KB founder entries answer it (Quaid-e-Azam Muhammad Ali
    # Jinnah). Placed BEFORE the generic company rule so a founder
    # question is not swallowed by the "company" topic, whose
    # answer never names the founder.
    if "unknown interactive" in norm and _has_word(
            norm, ("founder", "baani", "bani", "بانی")):
        return "founder"
    if "unknown interactive" in norm and _has_word(norm, _COMPANY_Q):
        return "company"
    if _has_word(norm, _NAME_WORDS) and _has_word(norm, _NAME_Q) \
            and _has_word(norm, _YOU_WORDS):
        # Question shape required: a STATEMENT that mentions "naam"
        # ("naam wala mashwara acha laga" — Round 4 C10T4) is about
        # the name advice, not asking PakGPT's name. All 15 test
        # name cases end with "?" / "؟"; the regex covers a name
        # question written without one.
        if message.strip().endswith(("?", "؟")) \
                or _NAME_ASK_RE.search(norm):
            return "name"
    # FC-118 (2026-12-15): "who are you" — "Kon ho aap", "Tum kaun
    # ho", "Who are you", "Aap kaun hain", "Tum kya ho", "Apne baare
    # mein batao", "Tell me about yourself". The "self" answers
    # already exist in the IDENTITY table (14 languages); detect()
    # never returned "self", so these fell to research (a SoundCloud
    # artist "Kon Ho") or to a random topic change. Placed after
    # maker/mission/name so a compound ("Tum kaun ho, kis ne
    # banaya?") still goes to mission; before "from" ("Tum kahan
    # se ho?" has no "kaun", so it cannot collide).
    if is_self_question(message):
        return "self"
    if _has_word(norm, _YOU_WORDS) and any(p in norm for p in _FROM_WORDS):
        return "from"
    return None


def answer(topic: str, lang: str) -> str | None:
    """The verbatim identity answer for the topic + language."""
    table = IDENTITY.get(topic)
    if table is None:
        return None
    return table.get(lang) or table.get("ur-Latn")


# ---------------------------------------------------------------------------
# FC-103 (2026-12-14): SELF-LAUNCH — a statement/question about PakGPT
# ITSELF (its Play Store launch / arrival) is conversational, NEVER
# research. Live bug: "I launched you soon on Play Store" was parsed as
# a research query about app launches and dumped an irrelevant SoonPlay
# article (Tavily). Fix by design: detect the CLASS, not the input —
# the detector requires BOTH a self-reference AND a self-topic, so a
# real launch question ("When will the new iPhone launch?") or a
# definition ("What is the Play Store?") still reaches KB/research.
# Maker/name questions are NOT covered here — they are IDENTITY-routed.
# ---------------------------------------------------------------------------

# Verbatim conversational replies (rotated), never researched.
SELF_LAUNCH = {
    "en": [
        "Yes — I'm coming to the Play Store soon, and the launch is being prepared. What would you like me to do first once I'm there?",
        "Soon! The team is getting me ready for the Play Store launch. Tell me — what should I be able to do for you on day one?",
    ],
    "ur-Latn": [
        "Ji haan — main jald hi Play Store par aa raha hoon, launch ki tayyari chal rahi hai. Aap batayein, wahan aakar sab se pehle aap mujh se kya karwana chahenge?",
        "Jald hi! Play Store par launch ki tayyari chal rahi hai. Aap batayein — pehle din se main aap ke liye kya karoon?",
    ],
    "ur": [
        "جی ہاں — میں جلد ہی Play Store پر آ رہا ہوں، لانچ کی تیاری چل رہی ہے۔ آپ بتائیں، وہاں آ کر سب سے پہلے آپ مجھ سے کیا کروانا چاہیں گے؟",
        "جلد ہی! Play Store پر لانچ کی تیاری چل رہی ہے۔ آپ بتائیں — پہلے دن سے میں آپ کے لیے کیا کروں؟",
    ],
}

# Self-reference words (the assistant itself, or PakGPT by name).
_SELF_REF_WORDS = frozenset({
    "you", "your", "tum", "tumhe", "tumhain", "tumhara", "tumhari",
    "tujhe", "tera", "teri", "aap", "apko", "pakgpt",
})
# First-person words (the user acting on the assistant).
_FIRST_PERSON_WORDS = frozenset({"i", "maine", "main", "hum", "humne"})
# Self-topics: the assistant's own store listing / launch / arrival.
_LAUNCH_WORDS = frozenset({"launch", "launched", "launching", "release", "released", "releasing"})


def detect_self_launch(message: str) -> bool:
    """True when `message` is about PakGPT's OWN Play Store launch.

    Requires BOTH a self-reference AND a self-topic. "Play Store" (the
    store listing) fires with any self-reference; "launch" fires only
    with a self-object construction (I launched you / tum launch ho
    rahe ho / PakGPT launch hoga) so "You launched a new phone?" and
    "When will the new iPhone launch?" stay research. A bare arrival
    ("tum kab aaoge?") fires with a self-reference.
    """
    norm = (message or "").lower()
    words = set(re.findall(r"[a-z]+", norm))
    if not words:
        return False
    has_playstore = "play store" in norm or "playstore" in words
    has_launch = bool(words & _LAUNCH_WORDS)
    has_arrival = "aaoge" in words or (
        "when" in words and "you" in words and bool(words & {"come", "coming"})
    )
    self_refs = words & _SELF_REF_WORDS
    if not self_refs:
        return False
    if has_playstore:
        return True
    if has_arrival:
        return True
    if has_launch:
        if "pakgpt" in words:
            return True
        if "tum" in words or "aap" in words:
            return True
        if words & _FIRST_PERSON_WORDS and (
            "you" in words or bool(words & {"tumhe", "tumhain", "tujhe"})
        ):
            return True
    return False


def self_launch_reply(lang: str, history) -> str:
    """A conversational self-launch reply in `lang` (rotated)."""
    variants = SELF_LAUNCH.get(lang) or SELF_LAUNCH.get("ur-Latn")
    idx = (len(history) % len(variants)) if history else 0
    return variants[idx]
