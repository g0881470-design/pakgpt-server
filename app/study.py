"""Parhai helper — bachon ka teacher (owner order 2026-12-16 ~22:55 PKT).

School / college subjects, teacher jaisa jawab: seedha, saaf,
step-by-step, aik misaal ke saath — user ki apni zuban mein
(English, Roman Urdu, Urdu script, SINDHI — owner order
2026-12-16 ~23:11 PKT: har cheez Sindhi mein bhi samjhaye).
Har jawab is module mein likha hua apna text hai — facts check
kiye hue, koi dump nahi.

Strongest in 8 subjects (owner order ~23:11 PKT): science,
physics, mathematics, biology, chemistry, general knowledge,
social sciences, social studies. 54 topics.

Honest scope: a curated bank of core topics. A topic that is not
in the bank returns None and the normal pipeline (KB / research)
answers it — the bank never blocks a question it cannot teach.
"""
import re

# topic -> {"match": [keywords], "en": ..., "ur-Latn": ..., "ur": ...}
BANK = {
    "photosynthesis": {
        "match": ("photosynthesis", "zaiya taleef", "zaya taleef"),
        "en": ("Photosynthesis is how green plants make their food. "
               "The plant takes sunlight, water and carbon dioxide, "
               "and makes glucose (food) and oxygen.\n"
               "Example: a leaf in sunlight makes food for the plant "
               "and gives out oxygen — the same oxygen we breathe."),
        "ur-Latn": ("Photosynthesis wo tareeqa hai jis se hare poday "
                    "apna khana banate hain. Poda suraj ki roshni, pani "
                    "aur carbon dioxide leta hai, aur glucose (khana) "
                    "aur oxygen banata hai.\n"
                    "Misaal: dhoop mein aik patta pode ke liye khana "
                    "banata hai aur oxygen deta hai — wohi oxygen jo "
                    "hum saans lete hain."),
        "ur": ("فوٹو سنتھیسز وہ طریقہ ہے جس سے ہرے پودے اپنا کھانا بناتے ہیں۔ "
               "پودا سورج کی روشنی، پانی اور کاربن ڈائی آکسائیڈ لیتا ہے، "
               "اور گلوکوز (کھانا) اور آکسیجن بناتا ہے۔\n"
               "مثال: دھوپ میں ایک پتا پودے کے لیے کھانا بناتا ہے اور آکسیجن دیتا ہے — وہی آکسیجن جو ہم سانس لیتے ہیں۔"),
    },
    "gravity": {
        "match": ("gravity", "kashish", "saql", "girna"),
        "en": ("Gravity is the force that pulls things towards the Earth. "
               "That is why a ball thrown up always comes back down.\n"
               "Example: an apple falls from a tree to the ground — "
               "gravity pulls it down."),
        "ur-Latn": ("Gravity wo quwwat hai jo cheezon ko zameen ki taraf "
                    "kheenchti hai. Isi liye upar phenki hui gend hamesha "
                    "neeche wapas aati hai.\n"
                    "Misaal: seb darakht se zameen par girta hai — "
                    "gravity usay neeche kheenchti hai."),
        "ur": ("کشش ثقل وہ قوت ہے جو چیزوں کو زمین کی طرف کھینچتی ہے۔ اسی لیے اوپر پھینکی ہوئی گیند ہمیشہ نیچے واپس آتی ہے۔\n"
               "مثال: سیب درخت سے زمین پر گرتا ہے — کشش ثقل اسے نیچے کھینچتی ہے۔"),
    },
    "water_cycle": {
        "match": ("water cycle", "aabi chakar", "pani ka chakar", "watercycle"),
        "en": ("The water cycle is how water moves around the Earth: "
               "the sun heats sea and river water, it rises as vapour, "
               "cools into clouds, and falls back as rain.\n"
               "Steps: evaporation (bhaap banna) → condensation "
               "(baadal banna) → precipitation (baarish)."),
        "ur-Latn": ("Pani ka chakar wo tareeqa hai jis se pani zameen par "
                    "ghumta hai: suraj samundar aur darya ka pani garam "
                    "karta hai, wo bhaap ban kar upar uthta hai, thanda ho "
                    "kar baadal banta hai, aur baarish ban kar wapas girta hai.\n"
                    "Steps: evaporation (bhaap banna) → condensation "
                    "(baadal banna) → precipitation (baarish)."),
        "ur": ("پانی کا چکر وہ طریقہ ہے جس سے پانی زمین پر گھومتا ہے: سورج سمندر اور دریا کا پانی گرم کرتا ہے، وہ بھاپ بن کر اوپر اٹھتا ہے، ٹھنڈا ہو کر بادل بنتا ہے، اور بارش بن کر واپس گرتا ہے۔\n"
               "مراحل: تبخیر (بھاپ بننا) → تکثیف (بادل بننا) → بارش۔"),
    },
    "solar_system": {
        "match": ("solar system", "nizam e shamsi", "nizam-e-shamsi"),
        "en": ("The solar system is the Sun and everything that moves "
               "around it: 8 planets — Mercury, Venus, Earth, Mars, "
               "Jupiter, Saturn, Uranus and Neptune.\n"
               "Example: Earth is the third planet from the Sun, and "
               "the only one we know that has life."),
        "ur-Latn": ("Nizam-e-Shamsi suraj aur har wo cheez hai jo us ke "
                    "gird ghoomti hai: 8 sayyare — Mercury, Venus, Earth, "
                    "Mars, Jupiter, Saturn, Uranus aur Neptune.\n"
                    "Misaal: Earth suraj se teesra sayyara hai, aur wohi "
                    "aik hai jis par zindagi hai."),
        "ur": ("نظام شمسی سورج اور ہر وہ چیز ہے جو اس کے گرد گھومتی ہے: 8 سیارے — عطارد، زہرہ، زمین، مریخ، مشتری، زحل، یورینس اور نیپچون۔\n"
               "مثال: زمین سورج سے تیسرا سیارہ ہے، اور وہی ایک ہے جس پر زندگی ہے۔"),
    },
    "fractions": {
        "match": ("fraction", "kasr", "kasar"),
        "en": ("A fraction is a part of a whole: the top number "
               "(numerator) says how many parts we have, the bottom "
               "number (denominator) says how many parts the whole "
               "has.\n"
               "Example: 1/2 means one part out of two equal parts — "
               "half of a roti."),
        "ur-Latn": ("Kasr kisi poori cheez ka hissa hai: upar wala number "
                    "(numerator) batata hai ke hamare paas kitne hisse "
                    "hain, neeche wala number (denominator) batata hai "
                    "ke poori cheez mein kul kitne hisse hain.\n"
                    "Misaal: 1/2 ka matlab hai do barabar hisson mein se "
                    "aik hissa — aadhi roti."),
        "ur": ("کسر کسی پوری چیز کا حصہ ہے: اوپر والا عدد (شمار کنندہ) بتاتا ہے کہ ہمارے پاس کتنے حصے ہیں، نیچے والا عدد (مخرج) بتاتا ہے کہ پوری چیز میں کل کتنے حصے ہیں۔\n"
               "مثال: 1/2 کا مطلب ہے دو برابر حصوں میں سے ایک حصہ — آدھی روٹی۔"),
    },
    "circle_area": {
        "match": ("area of a circle", "circle ka area", "dairay ka raqba",
                  "circle area"),
        "en": ("Area of a circle = π × r² (pi times radius squared). "
               "π is about 3.14 and r is the radius — half the diameter.\n"
               "Example: radius 7 cm → area = 3.14 × 7 × 7 = 153.86 cm²."),
        "ur-Latn": ("Dairay ka raqba = π × r² (pi zarb radius ka square). "
                    "π takreeban 3.14 hota hai aur r radius hai — diameter "
                    "ka aadha.\n"
                    "Misaal: radius 7 cm ho to raqba = 3.14 × 7 × 7 = "
                    "153.86 cm²."),
        "ur": ("دائرے کا رقبہ = π × r² (پائی ضرب رداس کا مربع)۔ π تقریباً 3.14 ہوتا ہے اور r رداس ہے — قطر کا آدھا۔\n"
               "مثال: رداس 7 سینٹی میٹر ہو تو رقبہ = 3.14 × 7 × 7 = 153.86 مربع سینٹی میٹر۔"),
    },
    "parts_of_speech": {
        "match": ("parts of speech", "kalma ki aqsam", "kalme ki qismein"),
        "en": ("Parts of speech are the 8 kinds of words: noun (naam), "
               "pronoun, verb (kaam), adjective (khubi), adverb, "
               "preposition, conjunction and interjection.\n"
               "Example: in 'Ali runs fast', Ali is a noun, runs is a "
               "verb, and fast is an adverb."),
        "ur-Latn": ("Parts of speech lafzon ki 8 qismein hain: noun (naam), "
                    "pronoun, verb (kaam), adjective (khubi), adverb, "
                    "preposition, conjunction aur interjection.\n"
                    "Misaal: 'Ali runs fast' mein Ali noun hai, runs verb "
                    "hai, aur fast adverb hai."),
        "ur": ("کلمے کی اقسام الفاظ کی 8 قسمیں ہیں: اسم، ضمیر، فعل، صفت، متعلق فعل، حرف جار، حرف عطف اور حرف ندا۔\n"
               "مثال: 'Ali runs fast' میں Ali اسم ہے، runs فعل ہے، اور fast متعلق فعل ہے۔"),
    },
    "h2o": {
        "match": ("h2o", "water formula", "pani ka formula"),
        "en": ("Water's chemical formula is H₂O — one molecule of "
               "water has 2 hydrogen atoms and 1 oxygen atom.\n"
               "Example: H₂O is why water is called 'H-two-O' in "
               "science class."),
        "ur-Latn": ("Pani ka chemical formula H₂O hai — pani ke aik molecule "
                    "mein 2 hydrogen atoms aur 1 oxygen atom hota hai.\n"
                    "Misaal: isi liye science class mein pani ko 'H-two-O' "
                    "kehte hain."),
        "ur": ("پانی کا کیمیائی فارمولا H₂O ہے — پانی کے ایک مالیکیول میں 2 ہائیڈروجن ایٹم اور 1 آکسیجن ایٹم ہوتا ہے۔\n"
               "مثال: اسی لیے سائنس کلاس میں پانی کو 'H-two-O' کہتے ہیں۔"),
    },
    "heart": {
        "match": ("human heart", "dil kya hai", "heart kya hai"),
        "en": ("The human heart is a muscle that pumps blood through "
               "the whole body. It beats about 70 times a minute and "
               "has 4 chambers.\n"
               "Example: the heart sends oxygen-rich blood to every "
               "part of the body, and brings back blood that needs "
               "oxygen again."),
        "ur-Latn": ("Insani dil aik patha (muscle) hai jo khoon ko poore "
                    "jism mein pump karta hai. Ye aik minute mein "
                    "takreeban 70 dafa dharakta hai aur is ke 4 khane "
                    "hote hain.\n"
                    "Misaal: dil oxygen wala khoon jism ke har hisse tak "
                    "pahunchata hai, aur wapas wo khoon lata hai jise "
                    "dobara oxygen chahiye."),
        "ur": ("انسانی دل ایک پٹھا ہے جو خون کو پورے جسم میں پمپ کرتا ہے۔ یہ ایک منٹ میں تقریباً 70 دفعہ دھڑکتا ہے اور اس کے 4 خانے ہوتے ہیں۔\n"
               "مثال: دل آکسیجن والا خون جسم کے ہر حصے تک پہنچاتا ہے، اور واپس وہ خون لاتا ہے جسے دوبارہ آکسیجن چاہیے۔"),
    },
    "electricity": {
        "match": ("electricity", "bijli kya hai", "current kya hai"),
        "en": ("Electricity is the flow of tiny charged particles "
               "called electrons through a wire. A battery pushes "
               "them, and they make bulbs glow and fans run.\n"
               "Example: when you switch on a bulb, electrons flow "
               "through its filament and it lights up."),
        "ur-Latn": ("Bijli taar mein se chhote charged zarron (electrons) "
                    "ka behna hai. Battery unhein dhakelti hai, aur wo "
                    "bulb ko roshan karte hain aur pankha chalate hain.\n"
                    "Misaal: jab aap bulb jalate hain to electrons us ke "
                    "filament se guzarte hain aur wo roshan ho jata hai."),
        "ur": ("بجلی تار میں سے چھوٹے چارج شدہ ذروں (الیکٹران) کا بہنا ہے۔ بیٹری انہیں دھکیلتی ہے، اور وہ بلب کو روشن کرتے ہیں اور پنکھا چلاتے ہیں۔\n"
               "مثال: جب آپ بلب جلاتے ہیں تو الیکٹران اس کے فلیمنٹ سے گزرتے ہیں اور وہ روشن ہو جاتا ہے۔"),
    },
    "quaid": {
        "match": ("quaid e azam", "quaid-e-azam", "muhammad ali jinnah",
                  "baba e qaum", "founder of pakistan"),
        "en": ("Quaid-e-Azam Muhammad Ali Jinnah was the founder of "
               "Pakistan. He was born on 25 December 1876 in Karachi "
               "and led the Muslims of the subcontinent to a separate "
               "homeland, Pakistan, on 14 August 1947.\n"
               "His motto was: Unity, Faith, Discipline."),
        "ur-Latn": ("Quaid-e-Azam Muhammad Ali Jinnah Pakistan ke bani "
                    "the. Wo 25 December 1876 ko Karachi mein paida hue "
                    "aur bar-e-sagheer ke Musalmanon ko aik alag watan, "
                    "Pakistan, ki taraf le gaye — 14 August 1947.\n"
                    "Un ka motto tha: Ittehad, Yaqeen, Tanzeem."),
        "ur": ("قائد اعظم محمد علی جناح پاکستان کے بانی تھے۔ وہ 25 دسمبر 1876 کو کراچی میں پیدا ہوئے اور برصغیر کے مسلمانوں کو ایک الگ وطن، پاکستان، کی طرف لے گئے — 14 اگست 1947۔\n"
               "ان کا مقولہ تھا: اتحاد، یقین، تنظیم۔"),
    },
    "islam_pillars": {
        "match": ("arkan e islam", "islam ke arkan", "five pillars",
                  "panj arkan"),
        "en": ("The five pillars of Islam are: Shahadah (faith), "
               "Salah (prayer), Zakat (charity), Sawm (fasting in "
               "Ramadan) and Hajj (pilgrimage to Makkah).\n"
               "Example: Salah is prayed five times a day."),
        "ur-Latn": ("Islam ke paanch arkan hain: Shahadah (imaan), Salah "
                    "(namaz), Zakat (khairaat), Sawm (Ramzan ke roze) aur "
                    "Hajj (Makkah ka safar).\n"
                    "Misaal: Namaz din mein paanch dafa parhi jati hai."),
        "ur": ("اسلام کے پانچ ارکان ہیں: شہادت (ایمان)، نماز، زکوٰۃ (خیرات)، روزہ (رمضان کے روزے) اور حج (مکہ کا سفر)۔\n"
               "مثال: نماز دن میں پانچ دفعہ پڑھی جاتی ہے۔"),
    },
    # --- SCIENCE (mazboot) ---
    "atoms": {
        "match": ("atom", "atam", "atom kya hai", "atoms kya hain"),
        "en": ("An atom is the smallest unit of matter. It has a "
               "nucleus in the middle (protons + neutrons) and "
               "electrons moving around it.\n"
               "Example: a water molecule (H₂O) is made of 3 atoms — "
               "2 hydrogen and 1 oxygen."),
        "ur-Latn": ("Atom madde ki sab se chhoti ikai hai. Is ke beech "
                    "mein nucleus hota hai (protons + neutrons) aur us "
                    "ke gird electrons ghoomte hain.\n"
                    "Misaal: pani ka aik molecule (H₂O) 3 atoms se banta "
                    "hai — 2 hydrogen aur 1 oxygen."),
        "ur": ("ایٹم مادے کی سب سے چھوٹی اکائی ہے۔ اس کے بیچ میں نیوکلیس ہوتا ہے (پروٹون + نیوٹرون) اور اس کے گرد الیکٹران گھومتے ہیں۔\n"
               "مثال: پانی کا ایک مالیکیول (H₂O) 3 ایٹموں سے بنتا ہے — 2 ہائیڈروجن اور 1 آکسیجن۔"),
    },
    "states_of_matter": {
        "match": ("states of matter", "madde ki halatein", "halat e mada"),
        "en": ("Matter has three main states: solid, liquid and gas. "
               "A solid keeps its shape (ice), a liquid flows and takes "
               "the shape of its container (water), and a gas spreads "
               "everywhere (steam).\n"
               "Example: water is liquid, ice is solid, steam is gas — "
               "all three are the same thing, H₂O."),
        "ur-Latn": ("Madde ki teen main halatein hain: solid, liquid aur "
                    "gas. Solid apni shakal rakhta hai (barf), liquid "
                    "behta hai aur bartan ki shakal le leta hai (pani), "
                    "aur gas har taraf phail jati hai (bhaap).\n"
                    "Misaal: pani liquid hai, barf solid hai, bhaap gas "
                    "hai — teenon aik hi cheez hain, H₂O."),
        "ur": ("مادے کی تین اہم حالتیں ہیں: ٹھوس، مائع اور گیس۔ ٹھوس اپنی شکل رکھتا ہے (برف)، مائع بہتا ہے اور برتن کی شکل لے لیتا ہے (پانی)، اور گیس ہر طرف پھیل جاتی ہے (بھاپ)۔\n"
               "مثال: پانی مائع ہے، برف ٹھوس ہے، بھاپ گیس ہے — تینوں ایک ہی چیز ہیں، H₂O۔"),
    },
    "force": {
        "match": ("force", "quwwat", "force kya hai", "taqat kya hai"),
        "en": ("A force is a push or a pull. It can move a still "
               "object, stop a moving one, or change its direction. "
               "Force is measured in newtons (N).\n"
               "Example: kicking a ball is a push force; gravity "
               "pulling the ball down is a pull force."),
        "ur-Latn": ("Force aik dhakka ya khinchna hai. Ye ruki hui cheez "
                    "ko chala sakti hai, chalti hui ko rok sakti hai, ya "
                    "us ki direction badal sakti hai. Force newtons (N) "
                    "mein napi jati hai.\n"
                    "Misaal: gend ko laat marna push force hai; gravity "
                    "ka gend ko neeche khinchna pull force hai."),
        "ur": ("قوت ایک دھکا یا کھینچنا ہے۔ یہ رکی ہوئی چیز کو چلا سکتی ہے، چلتی ہوئی کو روک سکتی ہے، یا اس کی سمت بدل سکتی ہے۔ قوت نیوٹن (N) میں ناپی جاتی ہے۔\n"
               "مثال: گیند کو لات مارنا پش فورس ہے؛ کشش ثقل کا گیند کو نیچے کھینچنا پل فورس ہے۔"),
    },
    "energy": {
        "match": ("energy", "tawanai", "energy kya hai"),
        "en": ("Energy is the ability to do work. Its main forms are "
               "kinetic (moving), potential (stored), heat, light and "
               "electrical energy. Energy is never created or destroyed "
               "— it only changes form.\n"
               "Example: a battery stores chemical energy and turns it "
               "into electrical energy."),
        "ur-Latn": ("Energy kaam karne ki salahiyat hai. Is ki main "
                    "qismein hain: kinetic (chalti hui), potential "
                    "(jama shuda), heat, light aur electrical energy. "
                    "Energy kabhi banti ya khatam nahi hoti — sirf apni "
                    "shakal badalti hai.\n"
                    "Misaal: battery chemical energy jama karti hai aur "
                    "usay electrical energy mein badal deti hai."),
        "ur": ("توانائی کام کرنے کی صلاحیت ہے۔ اس کی اہم قسمیں ہیں: حرکی (چلتی ہوئی)، مخفی (جمع شدہ)، حرارت، روشنی اور برقی توانائی۔ توانائی کبھی بنتی یا ختم نہیں ہوتی — صرف اپنی شکل بدلتی ہے۔\n"
               "مثال: بیٹری کیمیائی توانائی جمع کرتی ہے اور اسے برقی توانائی میں بدل دیتی ہے۔"),
    },
    "light": {
        "match": ("light", "roshni kya hai", "reflection", "roshni"),
        "en": ("Light travels in straight lines at about 300,000 km "
               "per second — the fastest thing in the universe. It "
               "bounces off surfaces (reflection) and bends when it "
               "enters water or glass (refraction).\n"
               "Example: a mirror shows your face because light "
               "reflects off it into your eyes."),
        "ur-Latn": ("Roshni seedhi lakeer mein chalti hai, takreeban "
                    "300,000 km per second — kainaat ki sab se tez cheez. "
                    "Ye satahon se takra kar wapas aati hai (reflection) "
                    "aur pani ya sheeshe mein jaa kar mur jati hai "
                    "(refraction).\n"
                    "Misaal: aaina aap ka chehra is liye dikhata hai ke "
                    "roshni us se takra kar aap ki aankhon mein aati hai."),
        "ur": ("روشنی سیدھی لکیر میں چلتی ہے، تقریباً 300,000 کلومیٹر فی سیکنڈ — کائنات کی سب سے تیز چیز۔ یہ سطحوں سے ٹکرا کر واپس آتی ہے (انعکاس) اور پانی یا شیشے میں جا کر مڑ جاتی ہے (انکسار)۔\n"
               "مثال: آئینہ آپ کا چہرہ اس لیے دکھاتا ہے کہ روشنی اس سے ٹکرا کر آپ کی آنکھوں میں آتی ہے۔"),
    },
    "sound": {
        "match": ("sound", "awaz", "awaz kya hai", "sound waves"),
        "en": ("Sound is a vibration that travels through air, water "
               "or solids as a wave. It needs a medium — in space, "
               "where there is no air, there is no sound. Sound "
               "travels in air at about 343 metres per second.\n"
               "Example: when a drum is hit, its skin vibrates and "
               "the air carries that vibration to your ear."),
        "ur-Latn": ("Awaz aik larzish (vibration) hai jo hawa, pani ya "
                    "thos cheezon se lehar ki tarah guzarti hai. Isay "
                    "medium chahiye — khala mein, jahan hawa nahi, awaz "
                    "nahi hoti. Hawa mein awaz takreeban 343 metre per "
                    "second chalti hai.\n"
                    "Misaal: jab dhol bajta hai to us ki khaal larazti "
                    "hai aur hawa wo larzish aap ke kaan tak pahunchati hai."),
        "ur": ("آواز ایک لرزخ ہے جو ہوا، پانی یا ٹھوس چیزوں سے لہر کی طرح گزرتی ہے۔ اسے واسطہ چاہیے — خلا میں، جہاں ہوا نہیں، آواز نہیں ہوتی۔ ہوا میں آواز تقریباً 343 میٹر فی سیکنڈ چلتی ہے۔\n"
               "مثال: جب ڈھول بجتا ہے تو اس کی کھال لرزتی ہے اور ہوا وہ لرزخ آپ کے کان تک پہنچاتی ہے۔"),
    },
    "magnets": {
        "match": ("magnet", "maqnatisi", "magnet kya hai", "magnetic"),
        "en": ("A magnet pulls iron, nickel and cobalt towards itself. "
               "Every magnet has a north pole and a south pole: like "
               "poles push each other away, opposite poles pull each "
               "other.\n"
               "Example: a compass needle is a tiny magnet — it always "
               "points north because of the Earth's own magnetism."),
        "ur-Latn": ("Magnet loha, nickel aur cobalt ko apni taraf "
                    "kheenchta hai. Har magnet ke do pole hote hain: "
                    "north aur south. Aik jaise pole aik doosre ko "
                    "dhakelte hain, mukhalif pole khinchte hain.\n"
                    "Misaal: compass ki sui aik chhota magnet hai — wo "
                    "hamesha north ki taraf ishara karti hai, kyun ke "
                    "zameen ki apni magneti taqat hai."),
        "ur": ("مقناطیس لوہا، نکل اور کوبالٹ کو اپنی طرف کھینچتا ہے۔ ہر مقناطیس کے دو قطب ہوتے ہیں: شمال اور جنوب۔ ایک جیسے قطب ایک دوسرے کو دھکیلتے ہیں، مخالف قطب کھینچتے ہیں۔\n"
               "مثال: کمپاس کی سوئی ایک چھوٹا مقناطیس ہے — وہ ہمیشہ شمال کی طرف اشارہ کرتی ہے، کیونکہ زمین کی اپنی مقناطیسی قوت ہے۔"),
    },
    "acids_bases": {
        "match": ("acid", "tezaab", "acid kya hai", "base kya hai"),
        "en": ("Acids taste sour and turn blue litmus paper red "
               "(lemon juice, vinegar). Bases feel slippery and turn "
               "red litmus blue (soap, baking soda). Acids and bases "
               "cancel each other out — that is called neutralisation.\n"
               "Example: lemon juice is an acid (citric acid); soap "
               "water is a base."),
        "ur-Latn": ("Acid khatta hota hai aur neela litmus kagaz laal kar "
                    "deta hai (nimbu ka ras, sirka). Base phisalta hai aur "
                    "laal litmus neela kar deta hai (sabon, baking soda). "
                    "Acid aur base aik doosre ko khatam kar dete hain — "
                    "isay neutralisation kehte hain.\n"
                    "Misaal: nimbu ka ras acid hai (citric acid); sabon "
                    "ka pani base hai."),
        "ur": ("تیزاب کھٹا ہوتا ہے اور نیلا لٹمس کاغذ لال کر دیتا ہے (لیموں کا رس، سرکہ)۔ اساس پھسلتا ہے اور لال لٹمس نیلا کر دیتا ہے (صابن، بیکنگ سوڈا)۔ تیزاب اور اساس ایک دوسرے کو ختم کر دیتے ہیں — اسے نیوٹرلائزیشن کہتے ہیں۔\n"
               "مثال: لیموں کا رس تیزاب ہے (سٹرک ایسڈ)؛ صابن کا پانی اساس ہے۔"),
    },
    # --- PHYSICS (mazboot) ---
    "newton_laws": {
        "match": ("newton's law", "newton law", "newton ke qawaneen",
                  "newton ka pehla qanoon"),
        "en": ("Newton's three laws of motion:\n"
               "1. A still object stays still, and a moving object "
               "keeps moving, unless a force acts on it.\n"
               "2. Force = mass × acceleration (F = ma).\n"
               "3. Every action has an equal and opposite reaction.\n"
               "Example: a rocket goes up because its engine pushes "
               "gas down (action) and the gas pushes the rocket up "
               "(reaction)."),
        "ur-Latn": ("Newton ke motion ke teen qanoon:\n"
                    "1. Ruki hui cheez ruki rehti hai, aur chalti hui "
                    "chalti rehti hai, jab tak koi force us par na lage.\n"
                    "2. Force = mass × acceleration (F = ma).\n"
                    "3. Har action ka barabar aur mukhalif reaction hota hai.\n"
                    "Misaal: rocket upar is liye jata hai ke us ka engine "
                    "gas ko neeche dhakelta hai (action) aur gas rocket ko "
                    "upar dhakelti hai (reaction)."),
        "ur": ("نیوٹن کے حرکت کے تین قوانین:\n"
               "1. رکی ہوئی چیز رکی رہتی ہے، اور چلتی ہوئی چلتی رہتی ہے، جب تک کوئی قوت اس پر نہ لگے۔\n"
               "2. قوت = کمیت × اسراع (F = ma)۔\n"
               "3. ہر عمل کا برابر اور مخالف ردعمل ہوتا ہے۔\n"
               "مثال: راکٹ اوپر اس لیے جاتا ہے کہ اس کا انجن گیس کو نیچے دھکیلتا ہے (عمل) اور گیس راکٹ کو اوپر دھکیلتی ہے (ردعمل)۔"),
    },
    "motion": {
        "match": ("motion", "harkat", "motion kya hai", "speed kya hai",
                  "velocity"),
        "en": ("Motion is a change of position with time. Speed is "
               "distance ÷ time (km/h), and velocity is speed with a "
               "direction. Acceleration is how fast the speed itself "
               "changes.\n"
               "Example: a car going 60 km in 1 hour has a speed of "
               "60 km/h."),
        "ur-Latn": ("Motion waqt ke saath jagah badalna hai. Speed "
                    "distance ÷ time hoti hai (km/h), aur velocity "
                    "direction wali speed hai. Acceleration speed ke "
                    "badalne ki raftar hai.\n"
                    "Misaal: aik ghante mein 60 km jaane wali gari ki "
                    "speed 60 km/h hai."),
        "ur": ("حرکت وقت کے ساتھ جگہ بدلنا ہے۔ رفتار فاصلہ ÷ وقت ہوتی ہے (کلومیٹر فی گھنٹہ)، اور سمت والی رفتار ویلسٹی ہے۔ اسراع رفتار کے بدلنے کی رفتار ہے۔\n"
               "مثال: ایک گھنٹے میں 60 کلومیٹر جانے والی گاڑی کی رفتار 60 کلومیٹر فی گھنٹہ ہے۔"),
    },
    "pressure": {
        "match": ("pressure", "dabao", "pressure kya hai"),
        "en": ("Pressure is force spread over an area: Pressure = "
               "Force ÷ Area. The smaller the area, the bigger the "
               "pressure for the same force.\n"
               "Example: a sharp knife cuts because its edge is tiny — "
               "the same force gives huge pressure on a small area."),
        "ur-Latn": ("Pressure force ko area par taqseem karna hai: "
                    "Pressure = Force ÷ Area. Area jitna chhota, utni hi "
                    "zyada pressure — wohi force.\n"
                    "Misaal: tez chhuri is liye kaatti hai ke us ki dhaar "
                    "chhoti hai — wohi force chhote area par bahut zyada "
                    "pressure deta hai."),
        "ur": ("دباؤ قوت کو رقبے پر تقسیم کرنا ہے: دباؤ = قوت ÷ رقبہ۔ رقبہ جتنا چھوٹا، اتنا ہی زیادہ دباؤ — وہی قوت۔\n"
               "مثال: تیز چھری اس لیے کاٹتی ہے کہ اس کی دھار چھوٹی ہے — وہی قوت چھوٹے رقبے پر بہت زیادہ دباؤ دیتی ہے۔"),
    },
    "heat": {
        "match": ("heat", "garmi", "heat kya hai"),
        "not": ("temperature",),
        "en": ("Heat is energy that flows from a hot thing to a cold "
               "thing. Temperature measures how hot a thing is. Heat "
               "moves in three ways: conduction (touch), convection "
               "(moving air or water) and radiation (light, like the "
               "Sun).\n"
               "Example: a metal spoon in hot tea gets hot by "
               "conduction."),
        "ur-Latn": ("Heat wo energy hai jo garam cheez se thandi cheez "
                    "ki taraf behti hai. Temperature batata hai ke koi "
                    "cheez kitni garam hai. Heat teen tareeqon se chalti "
                    "hai: conduction (chhona), convection (hawa ya pani "
                    "ka chalna) aur radiation (roshni, jaise suraj).\n"
                    "Misaal: garam chai mein rakha chamach conduction se "
                    "garam ho jata hai."),
        "ur": ("حرارت وہ توانائی ہے جو گرم چیز سے ٹھنڈی چیز کی طرف بہتی ہے۔ درجہ حرارت بتاتا ہے کہ کوئی چیز کتنی گرم ہے۔ حرارت تین طریقوں سے چلتی ہے: ترسیل (چھونا)، نقل و حرکت (ہوا یا پانی کا چلنا) اور تابکاری (روشنی، جیسے سورج)۔\n"
               "مثال: گرم چائے میں رکھا چمچ ترسیل سے گرم ہو جاتا ہے۔"),
    },
    "friction": {
        "match": ("friction", "ragad", "friction kya hai"),
        "en": ("Friction is the force that opposes motion between two "
               "surfaces touching each other. Rough surfaces give more "
               "friction; smooth and oily surfaces give less.\n"
               "Example: we can walk because of friction between our "
               "shoes and the ground; ice is slippery because its "
               "friction is very low."),
        "ur-Latn": ("Friction wo force hai jo do chhoti hui satahon ke "
                    "beech motion ki mukhalfat karti hai. Khurdari "
                    "satah zyada friction deti hai; chikni aur tail wali "
                    "satah kam.\n"
                    "Misaal: hum is liye chal sakte hain ke jooton aur "
                    "zameen ke beech friction hai; barf phisalti hai "
                    "kyun ke us ki friction bahut kam hoti hai."),
        "ur": ("رگڑ وہ قوت ہے جو دو چھوئی ہوئی سطحوں کے بیچ حرکت کی مخالفت کرتی ہے۔ کھردری سطح زیادہ رگڑ دیتی ہے؛ چکنی اور تیل والی سطح کم۔\n"
               "مثال: ہم اس لیے چل سکتے ہیں کہ جوتوں اور زمین کے بیچ رگڑ ہے؛ برف پھسلتی ہے کیونکہ اس کی رگڑ بہت کم ہوتی ہے۔"),
    },
    "waves": {
        "match": ("waves", "lehrein", "wave kya hai", "lehar kya hai"),
        "en": ("A wave carries energy without carrying matter. Sound "
               "waves need a medium; light waves do not. A wave has "
               "a wavelength (distance between two peaks) and a "
               "frequency (waves per second).\n"
               "Example: ripples on water are waves — the water goes "
               "up and down, but the energy travels outwards."),
        "ur-Latn": ("Lehar energy le jati hai, madde ko nahi. Awaz ki "
                    "lehar ko medium chahiye; roshni ki lehar ko nahi. "
                    "Har lehar ki wavelength (do chotiyon ka fasla) aur "
                    "frequency (aik second mein lehrein) hoti hai.\n"
                    "Misaal: pani par banne wale halqe lehrein hain — "
                    "pani upar neeche hota hai, lekin energy bahar ki "
                    "taraf chalti hai."),
        "ur": ("لہر توانائی لے جاتی ہے، مادے کو نہیں۔ آواز کی لہر کو واسطہ چاہیے؛ روشنی کی لہر کو نہیں۔ ہر لہر کی طول موج (دو چوٹیوں کا فاصلہ) اور تعدد (ایک سیکنڈ میں لہریں) ہوتی ہے۔\n"
               "مثال: پانی پر بننے والے حلقے لہریں ہیں — پانی اوپر نیچے ہوتا ہے، لیکن توانائی باہر کی طرف چلتی ہے۔"),
    },
    # --- MATHEMATICS (mazboot) ---
    "algebra": {
        "match": ("algebra", "aljabra", "algebra kya hai", "equation"),
        "en": ("Algebra uses letters to stand for unknown numbers. "
               "The rule: whatever you do to one side of an equation, "
               "do the same to the other side.\n"
               "Example: x + 5 = 12. Take 5 from both sides: x = 7. "
               "So x is 7."),
        "ur-Latn": ("Algebra mein namaloom numbers ke liye harf (letters) "
                    "use hote hain. Usool: equation ke aik taraf jo karo, "
                    "doosri taraf bhi wohi karo.\n"
                    "Misaal: x + 5 = 12. Dono taraf se 5 hatao: x = 7. "
                    "To x 7 hai."),
        "ur": ("الجبرا میں نامعلوم اعداد کے لیے حروف استعمال ہوتے ہیں۔ اصول: مساوات کے ایک طرف جو کرو، دوسری طرف بھی وہی کرو۔\n"
               "مثال: x + 5 = 12۔ دونوں طرف سے 5 ہٹاؤ: x = 7۔ تو x 7 ہے۔"),
    },
    "percentages": {
        "match": ("percentage", "feesad", "percent kya hai", "percent"),
        "en": ("Percent means 'out of 100'. To find a percentage: "
               "(part ÷ whole) × 100.\n"
               "Example: 20 out of 25 marks = (20 ÷ 25) × 100 = 80%. "
               "A 10% discount on Rs 500 means you pay Rs 450."),
        "ur-Latn": ("Percent ka matlab hai '100 mein se'. Percentage "
                    "nikalne ke liye: (hissa ÷ poora) × 100.\n"
                    "Misaal: 25 mein se 20 number = (20 ÷ 25) × 100 = "
                    "80%. Rs 500 par 10% discount ka matlab hai aap "
                    "Rs 450 dein ge."),
        "ur": ("فیصد کا مطلب ہے '100 میں سے'۔ فیصد نکالنے کے لیے: (حصہ ÷ پورا) × 100۔\n"
               "مثال: 25 میں سے 20 نمبر = (20 ÷ 25) × 100 = 80٪۔ 500 روپے پر 10٪ رعایت کا مطلب ہے آپ 450 روپے دیں گے۔"),
    },
    "pythagoras": {
        "match": ("pythagoras", "pythagoras theorem", "masla e faisal",
                  "right triangle"),
        "en": ("Pythagoras' theorem: in a right-angled triangle, the "
               "square of the hypotenuse (longest side) equals the sum "
               "of the squares of the other two sides: a² + b² = c².\n"
               "Example: sides 3 and 4 → hypotenuse = √(3² + 4²) = "
               "√25 = 5."),
        "ur-Latn": ("Pythagoras ka theorem: aik right-angled triangle "
                    "mein hypotenuse (sab se lambi side) ka square, "
                    "baaqi do sides ke squares ke barabar hota hai: "
                    "a² + b² = c².\n"
                    "Misaal: sides 3 aur 4 hon to hypotenuse = "
                    "√(3² + 4²) = √25 = 5."),
        "ur": ("فیثاغورث کا نظریہ: ایک قائم الزاویہ مثلث میں وتر (سب سے لمبی ضلع) کا مربع، باقی دو اضلاع کے مربعوں کے برابر ہوتا ہے: a² + b² = c²۔\n"
               "مثال: اضلاع 3 اور 4 ہوں تو وتر = √(3² + 4²) = √25 = 5۔"),
    },
    "ratio": {
        "match": ("ratio", "nisbat", "ratio kya hai", "proportion"),
        "en": ("A ratio compares two numbers: 2:3 means 2 parts to "
               "3 parts. A proportion says two ratios are equal.\n"
               "Example: in a class of 20 boys and 30 girls, the "
               "boys:girls ratio is 20:30, which simplifies to 2:3."),
        "ur-Latn": ("Ratio do numbers ka mawazna hai: 2:3 ka matlab hai "
                    "2 hisse, 3 hisson ke muqable mein. Proportion kehta "
                    "hai ke do ratios barabar hain.\n"
                    "Misaal: aik class mein 20 larke aur 30 larkiyan hon "
                    "to larke:larkiyan ratio 20:30 hai, jo 2:3 banta hai."),
        "ur": ("تناسب دو اعداد کا موازنہ ہے: 2:3 کا مطلب ہے 2 حصے، 3 حصوں کے مقابلے میں۔ تناسب کہتا ہے کہ دو نسبتیں برابر ہیں۔\n"
               "مثال: ایک کلاس میں 20 لڑکے اور 30 لڑکیاں ہوں تو لڑکے:لڑکیاں تناسب 20:30 ہے، جو 2:3 بنتا ہے۔"),
    },
    "mean_median": {
        "match": ("mean kya hai", "median", "ausat", "average kya hai",
                  "ausat kya hai"),
        "not": ("meaning",),
        "en": ("Mean (average): add all the numbers and divide by how "
               "many there are. Median: the middle number when they "
               "are in order.\n"
               "Example: 4, 8, 15 → mean = (4+8+15) ÷ 3 = 9; median = "
               "8."),
        "ur-Latn": ("Mean (ausat): saare numbers jama karo aur un ki "
                    "gintee se taqseem karo. Median: numbers ko tarteeb "
                    "mein rakho to beech wala number.\n"
                    "Misaal: 4, 8, 15 → mean = (4+8+15) ÷ 3 = 9; median "
                    "= 8."),
        "ur": ("اوسط: سارے اعداد جمع کرو اور ان کی گنتی سے تقسیم کرو۔ وسطانیہ: اعداد کو ترتیب میں رکھو تو بیچ والا عدد۔\n"
               "مثال: 4, 8, 15 → اوسط = (4+8+15) ÷ 3 = 9؛ وسطانیہ = 8۔"),
    },
    "triangles": {
        "match": ("triangle", "maslas", "triangle kya hai",
                  "types of triangle"),
        "en": ("A triangle has 3 sides and 3 angles, and its angles "
               "always add up to 180°. Types: equilateral (all sides "
               "equal), isosceles (two sides equal) and scalene (all "
               "sides different).\n"
               "Example: a triangle with angles 60°, 60°, 60° is "
               "equilateral."),
        "ur-Latn": ("Triangle ki 3 sides aur 3 angles hote hain, aur us "
                    "ke angles hamesha 180° bante hain. Qismein: "
                    "equilateral (teenon sides barabar), isosceles (do "
                    "sides barabar) aur scalene (teenon mukhtalif).\n"
                    "Misaal: 60°, 60°, 60° angles wala triangle "
                    "equilateral hai."),
        "ur": ("مثلث کی 3 اضلاع اور 3 زاویے ہوتے ہیں، اور اس کے زاویے ہمیشہ 180° بنتے ہیں۔ اقسام: متساوی الاضلاع (تینوں اضلاع برابر)، متساوی الساقین (دو اضلاع برابر) اور مختلف الاضلاع (تینوں مختلف)۔\n"
               "مثال: 60°، 60°، 60° زاویے والا مثلث متساوی الاضلاع ہے۔"),
    },
    "decimals": {
        "match": ("decimal", "aasharia", "decimal kya hai"),
        "en": ("A decimal is a number with a decimal point: the digits "
               "after the point are tenths, hundredths, thousandths. "
               "0.5 is a half, 0.25 is a quarter.\n"
               "Example: 3.75 = 3 whole + 75 hundredths."),
        "ur-Latn": ("Decimal wo number hai jis mein decimal point ho: "
                    "point ke baad wale digits daswain, sowain, hazarwain "
                    "hote hain. 0.5 aadha hai, 0.25 chauthai hai.\n"
                    "Misaal: 3.75 = 3 poora + 75 sowain."),
        "ur": ("اعشاریہ وہ عدد ہے جس میں اعشاریہ کا نقطہ ہو: نقطے کے بعد والے ہندسے دسواں، سوواں، ہزارواں ہوتے ہیں۔ 0.5 آدھا ہے، 0.25 چوتھائی ہے۔\n"
               "مثال: 3.75 = 3 پورا + 75 سوواں۔"),
    },
    # --- BIOLOGY (mazboot) ---
    "cells": {
        "match": ("cell", "khalya", "cell kya hai", "khuliya"),
        "not": ("phone", "mobile", "battery", "sim"),
        "en": ("A cell is the smallest unit of life. All living things "
               "are made of cells. A cell has a nucleus (the control "
               "centre), cytoplasm (jelly-like fluid) and a membrane "
               "(the skin around it). Plant cells also have a cell "
               "wall and chloroplasts.\n"
               "Example: your body has about 37 trillion cells."),
        "ur-Latn": ("Cell zindagi ki sab se chhoti ikai hai. Har zinda "
                    "cheez cells se bani hai. Cell mein nucleus (control "
                    "centre), cytoplasm (jelly jaisa mada) aur membrane "
                    "(us ke gird ki jild) hoti hai. Pode ke cells mein "
                    "cell wall aur chloroplasts bhi hote hain.\n"
                    "Misaal: aap ke jism mein takreeban 37 trillion "
                    "cells hain."),
        "ur": ("خلیہ زندگی کی سب سے چھوٹی اکائی ہے۔ ہر زندہ چیز خلیوں سے بنی ہے۔ خلیے میں مرکزہ (کنٹرول سینٹر)، سائٹو پلازم (جیلی جیسا مادہ) اور جھلی (اس کے گرد کی جلد) ہوتی ہے۔ پودے کے خلیوں میں خلیاتی دیوار اور کلوروپلاسٹ بھی ہوتے ہیں۔\n"
               "مثال: آپ کے جسم میں تقریباً 37 کھرب خلیے ہیں۔"),
    },
    "digestion": {
        "match": ("digestion", "hazma", "digestion kya hai", "hazma kya hai"),
        "en": ("Digestion breaks food into small pieces the body can "
               "use. It starts in the mouth (chewing + saliva), goes "
               "to the stomach (acid + churning) and then the small "
               "intestine, where nutrients are absorbed into the "
               "blood.\n"
               "Example: bread is broken into glucose, which the blood "
               "carries to the cells for energy."),
        "ur-Latn": ("Hazma khane ko chhote tukdon mein todta hai jinhein "
                    "jism use kar sake. Ye munh se shuru hota hai "
                    "(chabana + thook), phir mede mein jata hai (tezaab "
                    "+ halna) aur phir chhoti aant mein, jahan ghizai "
                    "ajza khoon mein jazb hote hain.\n"
                    "Misaal: roti glucose mein toot ti hai, jise khoon "
                    "energy ke liye cells tak le jata hai."),
        "ur": ("ہاضمہ کھانے کو چھوٹے ٹکڑوں میں توڑتا ہے جنہیں جسم استعمال کر سکے۔ یہ منہ سے شروع ہوتا ہے (چبانا + تھوک)، پھر معدے میں جاتا ہے (تیزاب + ہلنا) اور پھر چھوٹی آنت میں، جہاں غذائی اجزا خون میں جذب ہوتے ہیں۔\n"
               "مثال: روٹی گلوکوز میں ٹوٹتی ہے، جسے خون توانائی کے لیے خلیوں تک لے جاتا ہے۔"),
    },
    "respiration": {
        "match": ("respiration", "saans", "breathing", "respiration kya hai"),
        "en": ("Respiration is how cells release energy from food "
               "using oxygen: glucose + oxygen → energy + carbon "
               "dioxide + water. We breathe in oxygen and breathe out "
               "carbon dioxide.\n"
               "Example: when you run, you breathe faster because "
               "your muscles need more energy — and more oxygen."),
        "ur-Latn": ("Respiration wo tareeqa hai jis se cells oxygen ki "
                    "madad se khane se energy nikalte hain: glucose + "
                    "oxygen → energy + carbon dioxide + pani. Hum oxygen "
                    "andar lete hain aur carbon dioxide bahar nikalte hain.\n"
                    "Misaal: jab aap daudte hain to aap tez saans lete "
                    "hain, kyun ke aap ke pathon ko zyada energy — aur "
                    "zyada oxygen — chahiye."),
        "ur": ("تنفس وہ طریقہ ہے جس سے خلیے آکسیجن کی مدد سے کھانے سے توانائی نکالتے ہیں: گلوکوز + آکسیجن → توانائی + کاربن ڈائی آکسائیڈ + پانی۔ ہم آکسیجن اندر لیتے ہیں اور کاربن ڈائی آکسائیڈ باہر نکالتے ہیں۔\n"
               "مثال: جب آپ دوڑتے ہیں تو آپ تیز سانس لیتے ہیں، کیونکہ آپ کے پٹھوں کو زیادہ توانائی — اور زیادہ آکسیجن — چاہیے۔"),
    },
    "food_chain": {
        "match": ("food chain", "ghiza ki zanjeer", "food web"),
        "en": ("A food chain shows who eats whom: producers (plants) "
               "make food from sunlight, herbivores eat plants, and "
               "carnivores eat herbivores.\n"
               "Example: grass → goat → lion. If the grass disappears, "
               "the whole chain breaks."),
        "ur-Latn": ("Food chain batata hai ke kaun kise khata hai: "
                    "producers (pode) suraj ki roshni se khana banate "
                    "hain, herbivores pode khate hain, aur carnivores "
                    "herbivores khate hain.\n"
                    "Misaal: ghaas → bakri → sher. Agar ghaas khatam ho "
                    "jaye to poori zanjeer toot jati hai."),
        "ur": ("غذائی زنجیر بتاتی ہے کہ کون کسے کھاتا ہے: پیدا کنندہ (پودے) سورج کی روشنی سے کھانا بناتے ہیں، سبزی خور پودے کھاتے ہیں، اور گوشت خور سبزی خوروں کو کھاتے ہیں۔\n"
               "مثال: گھاس → بکری → شیر۔ اگر گھاس ختم ہو جائے تو پوری زنجیر ٹوٹ جاتی ہے۔"),
    },
    "dna": {
        "match": ("dna", "dna kya hai", "gene", "genetics"),
        "en": ("DNA is the instruction book inside every cell. It is "
               "shaped like a twisted ladder (double helix) and made "
               "of four letters: A, T, C and G. Genes are small parts "
               "of DNA that decide traits — like eye colour.\n"
               "Example: a child gets half its DNA from each parent, "
               "which is why children look like their parents."),
        "ur-Latn": ("DNA har cell ke andar ki hidayat ki kitab hai. Ye "
                    "murhi hui seerhi (double helix) ki shakal mein hai "
                    "aur chaar harfon se banti hai: A, T, C aur G. Genes "
                    "DNA ke chhote hisse hain jo khusosiyat tay karte "
                    "hain — jaise aankhon ka rang.\n"
                    "Misaal: bacha apne DNA ka aadha hissa maa se aur "
                    "aadha baap se leta hai, isi liye bache apne "
                    "walidain jaise dikhte hain."),
        "ur": ("ڈی این اے ہر خلیے کے اندر کی ہدایت کی کتاب ہے۔ یہ مڑی ہوئی سیڑھی (ڈبل ہیلکس) کی شکل میں ہے اور چار حروف سے بنتی ہے: A، T، C اور G۔ جین ڈی این اے کے چھوٹے حصے ہیں جو خصوصیات طے کرتے ہیں — جیسے آنکھوں کا رنگ۔\n"
               "مثال: بچہ اپنے ڈی این اے کا آدھا حصہ ماں سے اور آدھا باپ سے لیتا ہے، اسی لیے بچے اپنے والدین جیسے دکھتے ہیں۔"),
    },
    "plants": {
        "match": ("plant", "poda", "plants kya hain", "poday",
                  "parts of a plant"),
        "en": ("A plant has roots (take water from soil), a stem "
               "(holds it up and carries water), leaves (make food by "
               "photosynthesis) and flowers (make seeds).\n"
               "Example: a mango tree's roots drink water, its leaves "
               "make food, and its flowers become mangoes."),
        "ur-Latn": ("Pode ke hisse: jadein (miti se pani leti hain), tana "
                    "(us ko khada rakhta hai aur pani le jata hai), patte "
                    "(photosynthesis se khana banate hain) aur phool "
                    "(beej banate hain).\n"
                    "Misaal: aam ke darakht ki jadein pani peeti hain, "
                    "us ke patte khana banate hain, aur us ke phool aam "
                    "bante hain."),
        "ur": ("پودے کے حصے: جڑیں (مٹی سے پانی لیتی ہیں)، تنا (اس کو کھڑا رکھتا ہے اور پانی لے جاتا ہے)، پتے (فوٹو سنتھیسز سے کھانا بناتے ہیں) اور پھول (بیج بناتے ہیں)۔\n"
               "مثال: آم کے درخت کی جڑیں پانی پیتی ہیں، اس کے پتے کھانا بناتے ہیں، اور اس کے پھول آم بنتے ہیں۔"),
    },
    "ecosystem": {
        "match": ("ecosystem", "maholiyati nizam", "ecosystem kya hai"),
        "en": ("An ecosystem is a community of living things (plants, "
               "animals) plus their non-living surroundings (water, "
               "air, soil) working together.\n"
               "Example: a pond is an ecosystem — fish, frogs, plants "
               "and the water all depend on each other."),
        "ur-Latn": ("Ecosystem zinda cheezon (pode, janwar) aur un ke "
                    "gird ki be-jaan cheezon (pani, hawa, miti) ka aik "
                    "nizaam hai jo aik saath kaam karta hai.\n"
                    "Misaal: aik talab aik ecosystem hai — machhli, "
                    "mendak, pode aur pani sab aik doosre par munhasir "
                    "hain."),
        "ur": ("ماحولیاتی نظام زندہ چیزوں (پودے، جانور) اور ان کے گرد کی بے جان چیزوں (پانی، ہوا، مٹی) کا ایک نظام ہے جو ایک ساتھ کام کرتا ہے۔\n"
               "مثال: ایک تالاب ایک ماحولیاتی نظام ہے — مچھلی، مینڈک، پودے اور پانی سب ایک دوسرے پر منحصر ہیں۔"),
        "sd": ("Ecosystem zinda cheezan (poda, janwar) ain unhin je "
               "chari ji be-jaan cheezan (paani, hawa, miti) jo hik "
               "nizaam aahe jehko hik saath kam kando aahe.\n"
               "Misaal: hik talaab hik ecosystem aahe — machhi, "
               "dedar, poda ain paani sabh hik beye te munhasir "
               "aahin."),
    },
    # --- CHEMISTRY ---
    "periodic_table": {
        "match": ("periodic table", "periodic table kya hai",
                  "dori jadwal", "elements"),
        "en": ("The periodic table is a chart of all 118 known "
               "elements, arranged by their atomic number. Elements "
               "in the same column behave in similar ways.\n"
               "Example: hydrogen (H, 1), oxygen (O, 8) and gold "
               "(Au, 79) are all elements on the table."),
        "ur-Latn": ("Periodic table 118 maloom elements ki aik chart "
                    "hai, jo un ke atomic number ke hisaab se tarteeb "
                    "mein hai. Aik hi column wale elements aik jaisa "
                    "bartao karte hain.\n"
                    "Misaal: hydrogen (H, 1), oxygen (O, 8) aur gold "
                    "(Au, 79) — teenon table par elements hain."),
        "ur": ("دوری جدول 118 معلوم عناصر کا ایک چارٹ ہے، جو ان کے ایٹمی نمبر کے حساب سے ترتیب میں ہے۔ ایک ہی کالم والے عناصر ایک جیسا برتاؤ کرتے ہیں۔\n"
               "مثال: ہائیڈروجن (H, 1)، آکسیجن (O, 8) اور سونا (Au, 79) — تینوں جدول پر عناصر ہیں۔"),
        "sd": ("Periodic table 118 maloom elements ji hik chart aahe, "
               "jehka unhin je atomic number je hisaab saan tarteeb "
               "mein aahe. Hik hi column wara elements hik jehro "
               "bartao kanda aahin.\n"
               "Misaal: hydrogen (H, 1), oxygen (O, 8) ain sono "
               "(Au, 79) — tinai table te elements aahin."),
    },
    "chemical_reaction": {
        "match": ("chemical reaction", "chemical reaction kya hai",
                  "kimiyai amal"),
        "en": ("A chemical reaction is when substances change into "
               "new substances. Signs: a colour change, gas bubbles, "
               "heat, light or a new smell.\n"
               "Example: burning wood is a chemical reaction — wood + "
               "oxygen becomes ash + smoke + heat."),
        "ur-Latn": ("Chemical reaction wo hai jab cheezein badal kar "
                    "nai cheezein ban jati hain. Nishaniyan: rang "
                    "badalna, gas ke bulbule, garmi, roshni ya nai boo.\n"
                    "Misaal: lakdi jalana aik chemical reaction hai — "
                    "lakdi + oxygen se raakh + dhuaan + garmi banti hai."),
        "ur": ("کیمیائی عمل وہ ہے جب چیزیں بدل کر نئی چیزیں بن جاتی ہیں۔ نشانیاں: رنگ بدلنا، گیس کے بلبلے، گرمی، روشنی یا نئی بو۔\n"
               "مثال: لکڑی جلانا ایک کیمیائی عمل ہے — لکڑی + آکسیجن سے راکھ + دھواں + گرمی بنتی ہے۔"),
        "sd": ("Chemical reaction uho aahe jadeh cheezon badli wanjhi "
               "nayon cheezon banji wanjhan. Nishaniyon: rang badlan, "
               "gas ja bulbula, garmi, roshni ya nai boo.\n"
               "Misaal: lakri saaran hik chemical reaction aahe — "
               "lakri + oxygen maan raakh + dhoonh + garmi thindi aahe."),
    },
    "metals_nonmetals": {
        "match": ("metals", "non-metals", "dhaatein", "metal kya hai"),
        "en": ("Metals (iron, copper, gold) are shiny, conduct heat "
               "and electricity, and can be bent or hammered. "
               "Non-metals (oxygen, carbon, sulphur) are usually dull, "
               "do not conduct well, and break easily.\n"
               "Example: a copper wire carries electricity — copper "
               "is a metal."),
        "ur-Latn": ("Metals (loha, taamba, sona) chamkeele hote hain, "
                    "garmi aur bijli le jate hain, aur mude ya hathaude "
                    "se badle ja sakte hain. Non-metals (oxygen, carbon, "
                    "sulphur) aam tor par be-rang hote hain, bijli "
                    "achhi tarah nahi le jate, aur aasani se toot jate "
                    "hain.\n"
                    "Misaal: taambe ki taar bijli le jati hai — taamba "
                    "aik metal hai."),
        "ur": ("دھاتیں (لوہا، تانبا، سونا) چمکیلی ہوتی ہیں، گرمی اور بجلی لے جاتی ہیں، اور مڑ یا ہتھوڑے سے بدل سکتی ہیں۔ غیر دھاتیں (آکسیجن، کاربن، سلفر) عام طور پر بے رنگ ہوتی ہیں، بجلی اچھی طرح نہیں لے جاتیں، اور آسانی سے ٹوٹ جاتی ہیں۔\n"
               "مثال: تانبے کی تار بجلی لے جاتی ہے — تانبا ایک دھات ہے۔"),
        "sd": ("Metals (loh, taambo, sono) chamkeela honda aahin, "
               "garmi ain bijli wathi wanjhanda aahin, ain murhi ya "
               "hathode saan badli saghan tha. Non-metals (oxygen, "
               "carbon, sulphur) aam tor te be-rang honda aahin, "
               "bijli suthri tarah na wathanda aahin, ain aasani saan "
               "tootanda aahin.\n"
               "Misaal: taambe ji taar bijli wathi wanjhe thi — "
               "taambo hik metal aahe."),
    },
    "carbon": {
        "match": ("carbon", "carbon kya hai"),
        "en": ("Carbon is element number 6. It is special because it "
               "can form millions of different compounds — it is in "
               "all living things, in coal, in diamonds and in the "
               "CO₂ we breathe out.\n"
               "Example: a diamond and a pencil's graphite are both "
               "pure carbon — only their structure is different."),
        "ur-Latn": ("Carbon element number 6 hai. Ye khaas hai kyun ke "
                    "ye lakhon mukhtalif compounds bana sakta hai — ye "
                    "har zinda cheez mein, koyle mein, heere mein aur "
                    "us CO₂ mein hai jo hum saans se bahar nikalte hain.\n"
                    "Misaal: heera aur pencil ki graphite — dono "
                    "khaalis carbon hain, sirf un ki banawat mukhtalif hai."),
        "ur": ("کاربن عنصر نمبر 6 ہے۔ یہ خاص ہے کیونکہ یہ لاکھوں مختلف مرکبات بنا سکتا ہے — یہ ہر زندہ چیز میں، کوئلے میں، ہیرے میں اور اس CO₂ میں ہے جو ہم سانس سے باہر نکالتے ہیں۔\n"
               "مثال: ہیرا اور پنسل کی گریفائٹ — دونوں خالص کاربن ہیں، صرف ان کی بناوٹ مختلف ہے۔"),
        "sd": ("Carbon element number 6 aahe. Hu khaas aahe chho jo hu "
               "lakhain mukhtalif compounds thaahi saghe tho — hu har "
               "zinda cheez mein, koyale mein, heere mein ain un CO₂ "
               "mein aahe jehko asaan saah saan bahar kadhoon tha.\n"
               "Misaal: heero ain pencil ji graphite — baee khaalis "
               "carbon aahin, sirf unhin ji banawat mukhtalif aahe."),
    },
    "ph_scale": {
        "match": ("ph scale", "ph kya hai", "ph value"),
        "en": ("pH measures how acidic or basic a liquid is, from 0 "
               "to 14. Below 7 is acidic (lemon juice ~2), 7 is "
               "neutral (pure water), above 7 is basic (soap ~10).\n"
               "Example: lemon juice stings a cut because its pH is "
               "low — it is a strong acid."),
        "ur-Latn": ("pH batata hai ke koi liquid kitna acidic ya basic "
                    "hai, 0 se 14 tak. 7 se neeche acidic hai (nimbu ka "
                    "ras ~2), 7 neutral hai (khaalis pani), 7 se upar "
                    "basic hai (sabon ~10).\n"
                    "Misaal: nimbu ka ras zakhm par chubhta hai kyun ke "
                    "us ka pH kam hai — ye aik tez acid hai."),
        "ur": ("پی ایچ بتاتا ہے کہ کوئی مائع کتنا تیزابی یا اساسی ہے، 0 سے 14 تک۔ 7 سے نیچے تیزابی ہے (لیموں کا رس ~2)، 7 غیر جانبدار ہے (خالص پانی)، 7 سے اوپر اساسی ہے (صابن ~10)۔\n"
               "مثال: لیموں کا رس زخم پر چبھتا ہے کیونکہ اس کا پی ایچ کم ہے — یہ ایک تیز تیزاب ہے۔"),
        "sd": ("pH budhaindo aahe ta ko liquid kitro acidic ya basic "
               "aahe, 0 maan 14 taeen. 7 maan heth acidic aahe (nimbu "
               "jo ras ~2), 7 neutral aahe (khaalis paani), 7 maan "
               "mathaan basic aahe (sabun ~10).\n"
               "Misaal: nimbu jo ras zakham te chubhndo aahe chho jo "
               "un jo pH ghat aahe — hu hik tez acid aahe."),
    },
    # --- GENERAL KNOWLEDGE ---
    "pakistan_capital": {
        "match": ("capital of pakistan", "pakistan ka darul hakumat",
                  "islamabad"),
        "en": ("The capital of Pakistan is Islamabad. It became the "
               "capital in 1967, replacing Karachi. It sits at the "
               "foot of the Margalla Hills, next to Rawalpindi.\n"
               "Example: the Parliament, the Supreme Court and the "
               "President's house are all in Islamabad."),
        "ur-Latn": ("Pakistan ka darul hakumat Islamabad hai. Ye 1967 "
                    "mein darul hakumat bana, Karachi ki jagah. Ye "
                    "Margalla ki pahariyon ke daaman mein hai, "
                    "Rawalpindi ke paas.\n"
                    "Misaal: Parliament, Supreme Court aur Sadar ka "
                    "ghar — teenon Islamabad mein hain."),
        "ur": ("پاکستان کا دارالحکومت اسلام آباد ہے۔ یہ 1967 میں دارالحکومت بنا، کراچی کی جگہ۔ یہ مارگلہ کی پہاڑیوں کے دامن میں ہے، راولپنڈی کے پاس۔\n"
               "مثال: پارلیمنٹ، سپریم کورٹ اور صدر کا گھر — تینوں اسلام آباد میں ہیں۔"),
        "sd": ("Pakistan jo darul hakumat Islamabad aahe. Hu 1967 "
               "mein darul hakumat thiyo, Karachi ji jagah. Hu "
               "Margalla ji pahariyon je daaman mein aahe, Rawalpindi "
               "je vehje.\n"
               "Misaal: Parliament, Supreme Court ain Sadar jo ghar — "
               "tinai Islamabad mein aahin."),
    },
    "pakistan_provinces": {
        "match": ("provinces of pakistan", "pakistan ke soobe",
                  "soobe kitne hain"),
        "en": ("Pakistan has 4 provinces: Punjab, Sindh, Khyber "
               "Pakhtunkhwa and Balochistan — plus Gilgit-Baltistan "
               "and Azad Jammu and Kashmir.\n"
               "Example: Lahore is the capital of Punjab, Karachi of "
               "Sindh, Peshawar of Khyber Pakhtunkhwa and Quetta of "
               "Balochistan."),
        "ur-Latn": ("Pakistan ke 4 soobe hain: Punjab, Sindh, Khyber "
                    "Pakhtunkhwa aur Balochistan — is ke ilawa "
                    "Gilgit-Baltistan aur Azad Jammu and Kashmir.\n"
                    "Misaal: Lahore Punjab ka, Karachi Sindh ka, "
                    "Peshawar Khyber Pakhtunkhwa ka aur Quetta "
                    "Balochistan ka darul hakumat hai."),
        "ur": ("پاکستان کے 4 صوبے ہیں: پنجاب، سندھ، خیبر پختونخوا اور بلوچستان — اس کے علاوہ گلگت بلتستان اور آزاد جموں و کشمیر۔\n"
               "مثال: لاہور پنجاب کا، کراچی سندھ کا، پشاور خیبر پختونخوا کا اور کوئٹہ بلوچستان کا دارالحکومت ہے۔"),
        "sd": ("Pakistan ja 4 sooba aahin: Punjab, Sindh, Khyber "
               "Pakhtunkhwa ain Balochistan — hin khaan ilawa "
               "Gilgit-Baltistan ain Azad Jammu ain Kashmir.\n"
               "Misaal: Lahore Punjab jo, Karachi Sindh jo, Peshawar "
               "Khyber Pakhtunkhwa jo ain Quetta Balochistan jo darul "
               "hakumat aahe."),
    },
    "national_symbols": {
        "match": ("national animal", "national bird", "qaumi nishan",
                  "national flower", "markhor"),
        "en": ("Pakistan's national symbols: animal — the Markhor; "
               "bird — the Chukar partridge; flower — Jasmine; tree — "
               "the Deodar; sport — field hockey.\n"
               "Example: the Markhor, a wild goat with spiral horns, "
               "lives in the mountains of northern Pakistan."),
        "ur-Latn": ("Pakistan ke qaumi nishan: janwar — Markhor; "
                    "parinda — Chakor; phool — Jasmine; darakht — "
                    "Deodar; khel — field hockey.\n"
                    "Misaal: Markhor, ghumao-daar seengon wala aik "
                    "jangli bakra, shimali Pakistan ki pahariyon mein "
                    "rehta hai."),
        "ur": ("پاکستان کے قومی نشان: جانور — مارخور؛ پرندہ — چکور؛ پھول — چنبیلی؛ درخت — دیودار؛ کھیل — فیلڈ ہاکی۔\n"
               "مثال: مارخور، گھماؤ دار سینگوں والا ایک جنگلی بکرا، شمالی پاکستان کی پہاڑیوں میں رہتا ہے۔"),
        "sd": ("Pakistan ja qaumi nishan: janwar — Markhor; parindo — "
               "Chakor; phul — Jasmine; wun — Deodar; khed — field "
               "hockey.\n"
               "Misaal: Markhor, ghumao-daar sengan waro hik jangli "
               "bakro, uttar Pakistan ji pahariyon mein rehndo aahe."),
    },
    "continents": {
        "match": ("continents", "continents kitne hain", "barre azam"),
        "en": ("There are 7 continents: Asia, Africa, North America, "
               "South America, Antarctica, Europe and Australia. Asia "
               "is the largest — Pakistan is in Asia.\n"
               "Example: the River Indus flows through Asia, in "
               "Pakistan."),
        "ur-Latn": ("Duniya mein 7 continents hain: Asia, Africa, "
                    "North America, South America, Antarctica, Europe "
                    "aur Australia. Asia sab se bara hai — Pakistan "
                    "Asia mein hai.\n"
                    "Misaal: darya-e-Sindh Asia se guzarta hai, "
                    "Pakistan mein."),
        "ur": ("دنیا میں 7 براعظم ہیں: ایشیا، افریقہ، شمالی امریکہ، جنوبی امریکہ، انٹارکٹیکا، یورپ اور آسٹریلیا۔ ایشیا سب سے بڑا ہے — پاکستان ایشیا میں ہے۔\n"
               "مثال: دریائے سندھ ایشیا سے گزرتا ہے، پاکستان میں۔"),
        "sd": ("Duniya mein 7 continents aahin: Asia, Africa, North "
               "America, South America, Antarctica, Europe ain "
               "Australia. Asia sabh khaan wado aahe — Pakistan Asia "
               "mein aahe.\n"
               "Misaal: daryah-e-Sindh Asia maan guzrando aahe, "
               "Pakistan mein."),
    },
    "oceans": {
        "match": ("oceans", "oceans kitne hain", "samundar kitne hain"),
        "en": ("There are 5 oceans: Pacific, Atlantic, Indian, "
               "Southern and Arctic. The Pacific is the largest. "
               "Pakistan's coast is on the Arabian Sea, part of the "
               "Indian Ocean.\n"
               "Example: Karachi sits on the Arabian Sea."),
        "ur-Latn": ("Duniya mein 5 samundar (oceans) hain: Pacific, "
                    "Atlantic, Indian, Southern aur Arctic. Pacific "
                    "sab se bara hai. Pakistan ka sahil Arabian Sea par "
                    "hai, jo Indian Ocean ka hissa hai.\n"
                    "Misaal: Karachi Arabian Sea par hai."),
        "ur": ("دنیا میں 5 سمندر ہیں: بحر الکاہل، بحر اوقیانوس، بحر ہند، جنوبی سمندر اور قطبی سمندر۔ بحر الکاہل سب سے بڑا ہے۔ پاکستان کا ساحل بحیرہ عرب پر ہے، جو بحر ہند کا حصہ ہے۔\n"
               "مثال: کراچی بحیرہ عرب پر ہے۔"),
        "sd": ("Duniya mein 5 samund (oceans) aahin: Pacific, "
               "Atlantic, Indian, Southern ain Arctic. Pacific sabh "
               "khaan wado aahe. Pakistan jo sahil Arabian Sea te "
               "aahe, jehko Indian Ocean jo hiso aahe.\n"
               "Misaal: Karachi Arabian Sea te aahe."),
    },
    # --- SOCIAL SCIENCES / SOCIAL STUDIES ---
    "democracy": {
        "match": ("democracy", "jamhooriyat", "jamhooriyat kya hai"),
        "en": ("Democracy is government by the people: citizens vote "
               "to choose their leaders, and leaders rule by law, not "
               "by force. Its pillars are free elections, free speech "
               "and equal rights.\n"
               "Example: in Pakistan, people vote in general "
               "elections to choose the National Assembly."),
        "ur-Latn": ("Jamhooriyat awam ki hukumat hai: shehri vote de "
                    "kar apne rehnuma chunte hain, aur rehnuma qanoon "
                    "se hukumat karte hain, taqat se nahi. Is ke sutoon "
                    "hain: aazaad election, aazaadi-e-izhar aur barabar "
                    "ke haqooq.\n"
                    "Misaal: Pakistan mein log aam election mein vote "
                    "de kar Qaumi Assembly chunte hain."),
        "ur": ("جمہوریت عوام کی حکومت ہے: شہری ووٹ دے کر اپنے رہنما چنتے ہیں، اور رہنما قانون سے حکومت کرتے ہیں، طاقت سے نہیں۔ اس کے ستون ہیں: آزاد الیکشن، آزادی اظہار اور برابر کے حقوق۔\n"
               "مثال: پاکستان میں لوگ عام الیکشن میں ووٹ دے کر قومی اسمبلی چنتے ہیں۔"),
        "sd": ("Jamhooriyat awam ji hukumat aahe: shehri vote ddey "
               "pahinjo rehnuma chundanda aahin, ain rehnuma qanoon "
               "saan hukumat kanda aahin, taqat saan na. Un ja sutoon "
               "aahin: aazaad election, aazaadi-e-izhar ain barabar ja "
               "haq.\n"
               "Misaal: Pakistan mein log aam election mein vote ddey "
               "Qaumi Assembly chundanda aahin."),
    },
    "constitution": {
        "match": ("constitution", "aain", "aain kya hai",
                  "1973 constitution"),
        "en": ("A constitution is the supreme law of a country — it "
               "says how the state works, what the government can and "
               "cannot do, and what rights citizens have. Pakistan's "
               "current constitution is from 1973.\n"
               "Example: the constitution says every citizen is equal "
               "before the law."),
        "ur-Latn": ("Aain kisi mulk ka sab se bara qanoon hai — ye "
                    "batata hai ke riyasat kaise chalegi, hukumat kya "
                    "kar sakti hai aur kya nahi, aur shehri ke kya "
                    "haqooq hain. Pakistan ka maujooda aain 1973 ka hai.\n"
                    "Misaal: aain kehta hai ke har shehri qanoon ke "
                    "saamne barabar hai."),
        "ur": ("آئین کسی ملک کا سب سے بڑا قانون ہے — یہ بتاتا ہے کہ ریاست کیسے چلے گی، حکومت کیا کر سکتی ہے اور کیا نہیں، اور شہری کے کیا حقوق ہیں۔ پاکستان کا موجودہ آئین 1973 کا ہے۔\n"
               "مثال: آئین کہتا ہے کہ ہر شہری قانون کے سامنے برابر ہے۔"),
        "sd": ("Aain kanhin mulk jo sabh khaan wado qanoon aahe — hu "
               "budhaindo aahe ta riyasat kiyan halandi, hukumat "
               "chha kari saghe thi ain chha na, ain shehri ja chha "
               "haq aahin. Pakistan jo maujoodo aain 1973 jo aahe.\n"
               "Misaal: aain chayo tho ta har shehri qanoon je "
               "saamhan barabar aahe."),
    },
    "indus_valley": {
        "match": ("indus valley", "mohenjo daro", "mohenjo-daro",
                  "sindhu tehzeeb"),
        "en": ("The Indus Valley Civilisation (about 2500 BCE) was "
               "one of the world's first great civilisations, in "
               "present-day Pakistan and India. Its cities "
               "Mohenjo-daro and Harappa had planned streets, drains "
               "and baths.\n"
               "Example: Mohenjo-daro, in Sindh, had covered drains — "
               "a sign of a very advanced city."),
        "ur-Latn": ("Indus Valley Civilisation (takreeban 2500 BCE) "
                    "duniya ki pehli bari tehzeebon mein se aik thi, "
                    "maujooda Pakistan aur India mein. Is ke sheher "
                    "Mohenjo-daro aur Harappa mein planned sadkein, "
                    "naliyan aur hamam the.\n"
                    "Misaal: Sindh mein Mohenjo-daro mein dhaki hui "
                    "naliyan theen — aik bahut tarqee yafta sheher ki "
                    "nishani."),
        "ur": ("وادی سندھ کی تہذیب (تقریباً 2500 قبل مسیح) دنیا کی پہلی بڑی تہذیبوں میں سے ایک تھی، موجودہ پاکستان اور بھارت میں۔ اس کے شہر موہنجو دڑو اور ہڑپہ میں منصوبہ بند سڑکیں، نالیاں اور حمام تھے۔\n"
               "مثال: سندھ میں موہنجو دڑو میں ڈھکی ہوئی نالیاں تھیں — ایک بہت ترقی یافتہ شہر کی نشانی۔"),
        "sd": ("Indus Valley Civilisation (takreeban 2500 BCE) duniya "
               "ji pehri wadi tehzeeban maan hik hui, maujooda "
               "Pakistan ain India mein. Un ja sheher Mohenjo-daro ain "
               "Harappa mein planned sadkoon, naaliyoon ain hamam hua.\n"
               "Misaal: Sindh mein Mohenjo-daro mein dhakiyal "
               "naaliyoon huyoon — hik bahut tarqee yafta sheher ji "
               "nishani."),
    },
    "mughal_empire": {
        "match": ("mughal", "mughal saltanat", "mughal empire", "akbar",
                  "babur"),
        "en": ("The Mughal Empire ruled much of the subcontinent "
               "from 1526 to 1857. Babur founded it; Akbar the Great "
               "expanded it; Shah Jahan built the Taj Mahal in Agra.\n"
               "Example: the Badshahi Mosque in Lahore was built by "
               "the Mughal emperor Aurangzeb."),
        "ur-Latn": ("Mughal Saltanat ne 1526 se 1857 tak bar-e-sagheer "
                    "ke bare hisse par hukumat ki. Babur ne is ki "
                    "bunyaad rakhi; Akbar-e-Azam ne isay phailaya; Shah "
                    "Jahan ne Agra mein Taj Mahal banwaya.\n"
                    "Misaal: Lahore ki Badshahi Masjid Mughal badshah "
                    "Aurangzeb ne banwai thi."),
        "ur": ("مغل سلطنت نے 1526 سے 1857 تک برصغیر کے بڑے حصے پر حکومت کی۔ بابر نے اس کی بنیاد رکھی؛ اکبر اعظم نے اسے پھیلایا؛ شاہ جہاں نے آگرہ میں تاج محل بنوایا۔\n"
               "مثال: لاہور کی بادشاہی مسجد مغل بادشاہ اورنگزیب نے بنوائی تھی۔"),
        "sd": ("Mughal Saltanat 1526 maan 1857 taeen bar-e-sagheer je "
               "wade hisse te hukumat kayi. Babur un ji bunyaad "
               "rakhi; Akbar-e-Azam un khe phahilayo; Shah Jahan Agra "
               "mein Taj Mahal banrayo.\n"
               "Misaal: Lahore ji Badshahi Masjid Mughal badshah "
               "Aurangzeb banrayi hui."),
    },
}

# Sindhi (Roman) answers for the topics above that were written
# before the Sindhi order (2026-12-16 ~23:11 PKT: "Har cheez
# SINDHI mein bhi samjhaye"). New topics carry "sd" inline; these
# live here so the old bank is untouched. detect_study merges them.
SD_TEXTS = {
    "photosynthesis": ("Photosynthesis uho tareeqo aahe jinh saan saba "
        "poda pahinjo khaado thaahin. Podo sooraj ji roshni, paani ain "
        "carbon dioxide watho tho, ain glucose (khaado) ain oxygen "
        "thaahindo aahe.\nMisaal: dhoop mein hik pano podi laye khaado "
        "thaahindo aahe ain oxygen dindo aahe — uho hi oxygen jehro "
        "asaan saah khanoon tha."),
    "gravity": ("Gravity uha quwwat aahe jehka cheezan khe zameen "
        "ddaanhin khenche thi. Hinh laye mathaan phenkayal gendo "
        "hamesha heth wapas achi thi.\nMisaal: anb wun maan zameen te "
        "kirndo aahe — gravity un khe heth khenche thi."),
    "water_cycle": ("Paani jo chakar uho tareeqo aahe jinh saan paani "
        "zameen te ghumndo aahe: sooraj samund ain daryah jo paani "
        "garam kando aahe, uho bhaap bani mathaan wanjando aahe, "
        "thadho thi badal thindo aahe, ain barsaat bani wapas kirndo "
        "aahe.\nMarhala: evaporation (bhaap thiyan) → condensation "
        "(badal thiyan) → precipitation (barsaat)."),
    "solar_system": ("Nizam-e-Shamsi sooraj ain har uha cheez aahe "
        "jehka un je chari ghumndi aahe: 8 sayyara — Mercury, Venus, "
        "Earth, Mars, Jupiter, Saturn, Uranus ain Neptune.\nMisaal: "
        "Earth sooraj maan teesro sayyaro aahe, ain uho hi hik aahe "
        "jinh te zindagi aahe."),
    "fractions": ("Kasr kanhin poori cheez jo hiso aahe: mathaan "
        "waro number (numerator) budhaindo aahe ta asaan wat kitra "
        "hisa aahin, hethaan waro number (denominator) budhaindo "
        "aahe ta poori cheez mein kul kitra hisa aahin.\nMisaal: 1/2 "
        "jo matlab aahe ba hisan maan hik hiso — adhi mani."),
    "circle_area": ("Dairay jo raqbo = π × r² (pi zarb radius jo "
        "square). π takreeban 3.14 hondo aahe ain r radius aahe — "
        "diameter jo adho.\nMisaal: radius 7 cm huje ta raqbo = "
        "3.14 × 7 × 7 = 153.86 cm²."),
    "parts_of_speech": ("Parts of speech lafzan joon 8 qismon aahin: "
        "noun (naalo), pronoun, verb (kam), adjective (khoobi), "
        "adverb, preposition, conjunction ain interjection.\nMisaal: "
        "'Ali runs fast' mein Ali noun aahe, runs verb aahe, ain "
        "fast adverb aahe."),
    "h2o": ("Paani jo chemical formula H₂O aahe — paani je hik "
        "molecule mein 2 hydrogen atoms ain 1 oxygen atom hondo "
        "aahe.\nMisaal: hinh laye science class mein paani khe "
        "'H-two-O' chayo wanjhe tho."),
    "heart": ("Insani dil hik patho aahe jehko khoon khe poori jism "
        "mein pump kando aahe. Hu hik minute mein takreeban 70 dafa "
        "dharkan kando aahe ain un ja 4 khana honda aahin.\nMisaal: "
        "dil oxygen waro khoon jism je har hisse taeen pahunchayindo "
        "aahe, ain wapas uho khoon anindo aahe jinh khe wari oxygen "
        "khape."),
    "electricity": ("Bijli taar mein chhota charged zarra (electrons) "
        "jo wahno aahe. Battery unhin khe dhakindi aahe, ain uhe "
        "bulb khe roshan kanda aahin ain pankho halayinda aahin.\n"
        "Misaal: jadeh asaan bulb jalayoon tha ta electrons un je "
        "filament maan guzran tha ain hu roshan thi wanjando aahe."),
    "quaid": ("Quaid-e-Azam Muhammad Ali Jinnah Pakistan ja baani "
        "hua. Hu 25 December 1876 te Karachi mein paida thiya ain "
        "bar-e-sagheer je Musalmanan khe hik alag watan, Pakistan, "
        "ddaanhin wathi waya — 14 August 1947.\nUn jo motto huo: "
        "Ittehad, Yaqeen, Tanzeem."),
    "islam_pillars": ("Islam ja panj arkan aahin: Shahadah (imaan), "
        "Salah (namaz), Zakat (khairaat), Sawm (Ramzan ja roza) ain "
        "Hajj (Makkah jo safar).\nMisaal: Namaz deenh mein panj dafa "
        "parhi wanjhe thi."),
    "atoms": ("Atom madde ji sabh khaan nandhi ikai aahe. Un je vich "
        "mein nucleus hondo aahe (protons + neutrons) ain un je "
        "chari electrons ghumanda aahin.\nMisaal: paani jo hik "
        "molecule (H₂O) 3 atoms maan thahiyal aahe — 2 hydrogen ain "
        "1 oxygen."),
    "states_of_matter": ("Madde joon tin main halaton aahin: solid, "
        "liquid ain gas. Solid pahinji shakal rakhe tho (barf), "
        "liquid wahe tho ain bartan ji shakal wathi wanjhe tho "
        "(paani), ain gas har pase phahli wanjhe thi (bhaap).\n"
        "Misaal: paani liquid aahe, barf solid aahe, bhaap gas aahe "
        "— tinai hik hi cheez aahin, H₂O."),
    "force": ("Force hik dhako ya khenchno aahe. Hu beethal cheez "
        "khe halayi saghe tho, halndar khe beehari saghe tho, ya un "
        "ji direction badlayi saghe tho. Force newtons (N) mein mapi "
        "wanjhe thi.\nMisaal: gend khe laat hanan push force aahe; "
        "gravity jo gend khe heth khenchno pull force aahe."),
    "energy": ("Energy kam karan ji salahiyat aahe. Un joon main "
        "qismon aahin: kinetic (halndar), potential (jama thiyal), "
        "heat, light ain electrical energy. Energy kadahin bhi na "
        "thahindi aahe na khatam thindi aahe — sirf pahinji shakal "
        "badlayindi aahe.\nMisaal: battery chemical energy jama kandi "
        "aahe ain un khe electrical energy mein badlayindi aahe."),
    "light": ("Roshni seedhi lakeer mein halndi aahe, takreeban "
        "300,000 km per second — kainaat ji sabh khaan tez cheez. Hu "
        "satahan maan takrayi wapas achi thi (reflection) ain paani "
        "ya sheeshe mein wanjhi murji wanjhe thi (refraction).\n"
        "Misaal: aaino tawhinjo chehro hinh laye dikhare tho jo "
        "roshni un maan takrayi tawhinji akhin mein achi thi."),
    "sound": ("Aawaz hik larzish aahe jehka hawa, paani ya thos "
        "cheezan maan lehar ji tarah guzrandi aahe. Un khe medium "
        "khape — khala mein, jithe hawa naahe, aawaz bhi naahe. Hawa "
        "mein aawaz takreeban 343 metre per second halndi aahe.\n"
        "Misaal: jadeh dhol wajando aahe ta un ji khaal larzandi "
        "aahe ain hawa uha larzish tawhinje kann taeen pahunchayindi "
        "aahe."),
    "magnets": ("Magnet loh, nickel ain cobalt khe pahinji ddaanhin "
        "khenche tho. Har magnet ja ba pole honda aahin: north ain "
        "south. Hik jehra pole hik beye khe dhakelinda aahin, "
        "mukhalif pole khenchanda aahin.\nMisaal: compass ji sui hik "
        "nandho magnet aahe — hu hamesha north ddaanhin ishara kandi "
        "aahe, chho jo zameen ji pahinji magneti taqat aahe."),
    "acids_bases": ("Acid khatto hondo aahe ain neero litmus kagaz "
        "laal kari chhadindo aahe (nimbu jo ras, sirko). Base "
        "phisalndo aahe ain laal litmus neero kari chhadindo aahe "
        "(sabun, baking soda). Acid ain base hik beye khe khatam "
        "kari chhadinda aahin — hin khe neutralisation chayo wanjhe "
        "tho.\nMisaal: nimbu jo ras acid aahe (citric acid); sabun "
        "jo paani base aahe."),
    "newton_laws": ("Newton ja motion ja tin qanoon:\n1. Beethal "
        "cheez beethal rehndi aahe, ain halndar cheez halndi rehndi "
        "aahe, jadeh taeen ko force un te na lage.\n2. Force = mass × "
        "acceleration (F = ma).\n3. Har action jo barabar ain "
        "mukhalif reaction hondo aahe.\nMisaal: rocket mathaan hinh "
        "laye wanjando aahe jo un jo engine gas khe heth dhakindo "
        "aahe (action) ain gas rocket khe mathaan dhakindi aahe "
        "(reaction)."),
    "motion": ("Motion waqt saan jagah badlan aahe. Speed distance ÷ "
        "time hundi aahe (km/h), ain velocity direction wari speed "
        "aahe. Acceleration speed je badlan ji raftar aahe.\nMisaal: "
        "hik ghante mein 60 km wanjhan wari gadi ji speed 60 km/h "
        "aahe."),
    "pressure": ("Pressure force khe area te taqseem karan aahe: "
        "Pressure = Force ÷ Area. Area jetro nandho, utri hi wadhik "
        "pressure — uho hi force.\nMisaal: tez chhuri hinh laye "
        "kaatindi aahe jo un ji dhaar nandhi aahe — uho hi force "
        "nandhe area te bahut wadhik pressure dindo aahe."),
    "heat": ("Heat uha energy aahe jehka garam cheez maan thadhi "
        "cheez ddaanhin wahndi aahe. Temperature budhaindo aahe ta ko "
        "cheez kitri garam aahe. Heat tin tareeqan saan halndi aahe: "
        "conduction (chhoon), convection (hawa ya paani jo halan) "
        "ain radiation (roshni, jiyan sooraj).\nMisaal: garam chai "
        "mein rakhyal chamcho conduction saan garam thi wanjando "
        "aahe."),
    "friction": ("Friction uha force aahe jehka ba chhoyal satahan "
        "je vich motion ji mukhalfat kandi aahe. Khurdari satah "
        "wadhik friction dindi aahe; chikni ain tel wari satah ghat.\n"
        "Misaal: asaan hinh laye hali saghoon tha jo jutan ain "
        "zameen je vich friction aahe; barf phisaldi aahe chho jo "
        "un ji friction bahut ghat hundi aahe."),
    "waves": ("Lehar energy wathi wanjhe thi, madde khe na. Aawaz ji "
        "lehar khe medium khape; roshni ji lehar khe na. Har lehar "
        "ji wavelength (ba chotin jo faslo) ain frequency (hik "
        "second mein leharoon) hundi aahe.\nMisaal: paani te thiyan "
        "wara halqa leharoon aahin — paani mathaan heth thindo aahe, "
        "lekin energy bahar ddaanhin halndi aahe."),
    "algebra": ("Algebra mein namaloom numbers laye harf (letters) "
        "use thinda aahin. Usool: equation je hik pase jo karo, beye "
        "pase bhi uho hi karo.\nMisaal: x + 5 = 12. Bahee pasan maan "
        "5 hatao: x = 7. Ta x 7 aahe."),
    "percentages": ("Percent jo matlab aahe '100 maan'. Percentage "
        "kadhan laye: (hiso ÷ pooro) × 100.\nMisaal: 25 maan 20 "
        "number = (20 ÷ 25) × 100 = 80%. Rs 500 te 10% discount jo "
        "matlab aahe tawhin Rs 450 deenda."),
    "pythagoras": ("Pythagoras jo theorem: hik right-angled triangle "
        "mein hypotenuse (sabh khaan dighi side) jo square, baqi ba "
        "sides je squares je barabar hondo aahe: a² + b² = c².\n"
        "Misaal: sides 3 ain 4 hujan ta hypotenuse = √(3² + 4²) = "
        "√25 = 5."),
    "ratio": ("Ratio ba numbers jo mawazno aahe: 2:3 jo matlab aahe "
        "2 hisa, 3 hisan je muqable mein. Proportion chayo tho ta ba "
        "ratios barabar aahin.\nMisaal: hik class mein 20 chokra ain "
        "30 chokriyon hujan ta chokra:chokriyon ratio 20:30 aahe, "
        "jehko 2:3 thindo aahe."),
    "mean_median": ("Mean (ausat): saara numbers jama kayo ain "
        "unhin ji ginti saan taqseem kayo. Median: numbers khe "
        "tarteeb mein rakho ta vich waro number.\nMisaal: 4, 8, 15 → "
        "mean = (4+8+15) ÷ 3 = 9; median = 8."),
    "triangles": ("Triangle joon 3 sides ain 3 angles honda aahin, "
        "ain un ja angles hamesha 180° thinda aahin. Qismon: "
        "equilateral (tinai sides barabar), isosceles (ba sides "
        "barabar) ain scalene (tinai mukhtalif).\nMisaal: 60°, 60°, "
        "60° angles waro triangle equilateral aahe."),
    "decimals": ("Decimal uho number aahe jinh mein decimal point "
        "huje: point khaan poey wara digits daswaan, sowaan, "
        "hazarwaan honda aahin. 0.5 adho aahe, 0.25 chauthai aahe.\n"
        "Misaal: 3.75 = 3 pooro + 75 sowaan."),
    "cells": ("Cell zindagi ji sabh khaan nandhi ikai aahe. Har "
        "zinda cheez cells maan thahiyal aahe. Cell mein nucleus "
        "(control centre), cytoplasm (jelly jehro mado) ain membrane "
        "(un je chari ji jild) hundi aahe. Pode je cells mein cell "
        "wall ain chloroplasts bhi honda aahin.\nMisaal: tawhinji "
        "jism mein takreeban 37 trillion cells aahin."),
    "digestion": ("Hazmo khaane khe nandhan tukran mein todindo "
        "aahe jinhin khe jism use kari saghe. Hu wath maan shuru "
        "thindo aahe (chaban + thuk), poe mede mein wanjando aahe "
        "(tezaab + halan) ain poe nandhi aant mein, jithe ghizai "
        "ajza khoon mein jazb thinda aahin.\nMisaal: mani glucose "
        "mein tootandi aahe, jinh khe khoon energy laye cells taeen "
        "wathi wanjando aahe."),
    "respiration": ("Respiration uho tareeqo aahe jinh saan cells "
        "oxygen ji madad saan khaane maan energy kadhanda aahin: "
        "glucose + oxygen → energy + carbon dioxide + paani. Asaan "
        "oxygen andar khanoon tha ain carbon dioxide bahar kadhoon "
        "tha.\nMisaal: jadeh tawhin dhoranda aahyo ta tawhin tez "
        "saah khanda aahyo, chho jo tawhinje pathan khe wadhik "
        "energy — ain wadhik oxygen — khape."),
    "food_chain": ("Food chain budhaindi aahe ta ker kenh khe "
        "khaayindo aahe: producers (poda) sooraj ji roshni maan "
        "khaado thaahinda aahin, herbivores poda khaayinda aahin, "
        "ain carnivores herbivores khe khaayinda aahin.\nMisaal: "
        "ghaas → bakri → sher. Je ghaas khatam thi wanje ta poori "
        "zanjeer tootandi aahe."),
    "dna": ("DNA har cell je andar ji hidayat ji kitab aahe. Hu "
        "murhiyal seerhi (double helix) ji shakal mein aahe ain "
        "chaar harfan maan thahiyal aahe: A, T, C ain G. Genes DNA "
        "ja nandha hisa aahin jehka khusosiyat tay kanda aahin — "
        "jiyan akhin jo rang.\nMisaal: baar pahinjo DNA jo adho "
        "hiso maa maan ain adho pee maan wathando aahe, hinh laye "
        "baar pahinji walidain jehra disanda aahin."),
    "plants": ("Pode ja hisa: jadoon (miti maan paani wathandiyoon), "
        "tano (un khe khado rakhe tho ain paani wathi wanjando aahe), "
        "panna (photosynthesis saan khaado thaahinda aahin) ain phul "
        "(beej thaahinda aahin).\nMisaal: anb je wun joon jadoon "
        "paani peendiyoon, un ja panna khaado thaahinda aahin, ain "
        "un ja phul anb thinda aahin."),
}

_TEACH_RE = re.compile(
    r"\b(kya hai|kya hota hai|samjhao|samjha do|explain|define|"
    r"ka matlab|kya matlab|batao|kya|what is|what are|kaise|"
    r"chha aahe|chha|kiyen|samjhaayo)\b",
    re.I)

_INTRO = {
    "en": "Chalo samajhte hain — ",
    "ur-Latn": "Chalo samajhte hain — ",
    "ur": "چلو سمجھتے ہیں — ",
    "sd": "Halo samjhoon — ",
    "sd-Latn": "Halo samjhoon — ",
}


def detect_study(message: str, lang: str):
    """-> teacher answer in the user's language, or None when the
    topic is not in the bank (the caller falls through to KB /
    research). Only fires for a question / explanation request.

    Languages: en / ur-Latn / ur / sd / sd-Latn (Roman Sindhi —
    owner order 2026-12-16 ~23:11 PKT: "Har cheez SINDHI mein bhi
    samjhaye"). Any other language falls back to Roman Urdu."""
    text = (message or "").strip()
    if not text:
        return None
    low = text.lower()
    if not _TEACH_RE.search(low):
        return None
    if lang in ("sd", "sd-Latn"):
        want = "sd"
    elif lang in ("en", "ur", "ur-Latn"):
        want = lang
    else:
        want = "ur-Latn"
    for key, topic in BANK.items():
        if any(k in low for k in topic.get("not", ())):
            continue
        if any(k in low for k in topic["match"]):
            if want == "sd":
                body = topic.get("sd") or SD_TEXTS.get(key)
            else:
                body = topic.get(want)
            body = body or topic.get("ur-Latn")
            return _INTRO.get(want, _INTRO["ur-Latn"]) + body
    return None
