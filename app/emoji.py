"""Emoji understanding (owner order 2026-12-16 ~16:26 PKT, phone failure).

The owner sent ONLY emojis ("🤣😂" and a long row) and the bot
answered BOTH times with the AMBIGUOUS dead-end ("Samajh nahi aaya
Bhai Jan — thoda tafseel se batayein..."). An emoji-only message is a
valid casual turn: the bot must UNDERSTAND and RECOGNIZE all emojis.

What this module does (pure, no research, no model call, no cost):
- extract_emojis(text): the emoji clusters in a message, including
  ZWJ sequences (family, couple), skin tones, variation selectors,
  keycaps and flags.
- is_emoji_only(text): True when nothing but emojis (and attached
  punctuation/space) is in the message.
- detect_emoji_mood(text): the dominant mood of the emojis
  (laughing, love, happy, ok, greeting, sad, angry, scared,
  surprised, thanks, party, cool, awesome, sick, tired, confused,
  proud, mixed).
- emoji_reply(mood, lang, history): a warm reply fitting the mood in
  the user's language — full mood pools for en / ur-Latn / ur, and
  for the six Pak languages a warm VERBATIM reply from the existing
  PakLanguages phrase tables (never an invented translation).
- EMOJI_TO_EMOTION: emoji moods mapped onto emotion.py moods, so an
  emoji inside a message with words colours the empathy lead too.
"""
import random
import re

# One emoji cluster: a flag pair, a keycap, or a base symbol with an
# optional skin tone / variation selector and optional ZWJ-joined parts.
_EMOJI_CLUSTER_RE = re.compile(
    r"(?:[\U0001F1E6-\U0001F1FF]{2}"
    r"|[#*0-9]\uFE0F?\u20E3"
    r"|[\u2600-\u27BF\U0001F000-\U0001FAFF]"
    r"(?:[\U0001F3FB-\U0001F3FF]|\uFE0F)?"
    r"(?:\u200D[\u2600-\u27BF\U0001F000-\U0001FAFF]"
    r"(?:[\U0001F3FB-\U0001F3FF]|\uFE0F)?)*)",
    re.UNICODE)

# Trailing punctuation allowed on an emoji-only message ("😂!" is
# still emoji-only; "😂 123" is not).
_TRAILING_PUNCT = " \t\n\r.,!?:;…-—–\"'()[]{}«»"

# Mood of an emoji, keyed by its first code point. A ZWJ cluster
# counts under its first emoji (a couple-with-heart counts as love
# through its heart only when the heart is first; a plain person
# cluster simply does not vote).
_MOOD_EMOJIS = {
    "laughing": "😂🤣😹😆😄😁😅🤭",
    "love": "❤️♥💕💖💗💓💞💘💝❣️💟😍🥰😘😗😙😚😻💋🌹🌸🌺🌻💐",
    "happy": "😊🙂😃😀😇😉😌🙃😺😸🍕🍔🍟☕🍰🐶🐱🐰",
    "ok": "👍👌✅✔️☑️🆗🤝✌️🤙👊✊",
    "greeting": "👋🤗✋🫡",
    "sad": "😢😭😞😔😟😥😓😿💔🥺😣😖",
    "angry": "😡😠🤬😤👿😾💢",
    "scared": "😱😨😰😳😬",
    "surprised": "😲😮😯🤯",
    "thanks": "🙏👏",
    "party": "🎉🥳🎊🎈🎂🍾🥂🎁🙌🎶🎵",
    "cool": "😎🤩😏🕶️",
    "awesome": "🔥💯⭐🌟✨💪⚽🏀🏏🏆🥇",
    "sick": "🤢🤮🤧😷🤒🥴",
    "tired": "😴🥱😪😫😩💤",
    "confused": "🤔😕🫤😶🤨🧐💭",
}

# Tie-break order when two moods have the same count: the strongest
# feeling wins (a laugh beats a wave; sadness beats a smile).
_MOOD_PRIORITY = (
    "laughing", "love", "sad", "angry", "scared", "happy", "party",
    "awesome", "cool", "thanks", "ok", "greeting", "surprised",
    "sick", "tired", "confused", "proud",
)

_MOOD_OF_CHAR = {}
for _mood, _chars in _MOOD_EMOJIS.items():
    for _ch in _chars:
        _MOOD_OF_CHAR[_ch] = _mood

_MOODS = tuple(_MOOD_PRIORITY) + ("mixed",)

# Emoji moods mapped onto emotion.py moods, so an emoji inside a
# message with words colours the empathy lead ("😢 match haar gaye"
# is sad even with no sad word in it).
EMOJI_TO_EMOTION = {
    "laughing": "happy",
    "love": "happy",
    "happy": "happy",
    "party": "happy",
    "cool": "happy",
    "awesome": "happy",
    "sad": "sad",
    "angry": "angry",
    "scared": "worried",
    "sick": "sick",
    "tired": "tired",
}


def extract_emojis(text: str) -> list:
    """The emoji clusters in `text`, in order (empty list when none)."""
    if not text or not isinstance(text, str):
        return []
    return _EMOJI_CLUSTER_RE.findall(text)


def strip_emojis(text: str) -> str:
    """`text` with every emoji cluster removed."""
    if not text:
        return text or ""
    return _EMOJI_CLUSTER_RE.sub("", text)


def is_emoji_only(text: str) -> bool:
    """True when the message is only emojis (plus attached space or
    punctuation). \"🤣😂\" and \"😂!\" are emoji-only; \"😂 hello\" and
    \"123\" are not. An empty message is not emoji-only."""
    if not text or not isinstance(text, str):
        return False
    if not extract_emojis(text):
        return False
    rest = strip_emojis(text).strip(_TRAILING_PUNCT)
    return rest == ""


def detect_emoji_mood(text: str) -> str | None:
    """The dominant mood of the emojis in `text`, or None when there
    is no recognisable emoji. A flag (regional-indicator pair) is
    pride; an emoji that votes for no mood is ignored."""
    if not text or not isinstance(text, str):
        return None
    counts: dict = {}
    for cluster in extract_emojis(text):
        first = cluster[0]
        if "\U0001F1E6" <= first <= "\U0001F1FF":
            mood = "proud"
        else:
            mood = _MOOD_OF_CHAR.get(first)
        if mood:
            counts[mood] = counts.get(mood, 0) + 1
    if not counts:
        return None
    best = max(counts.values())
    for mood in _MOOD_PRIORITY:
        if counts.get(mood) == best:
            return mood
    return None


# Warm replies per mood. Every reply asks back — a conversation,
# never a dead end, never "Samajh nahi aaya". ur-Latn is the owner's
# register ("Bhai Jan"); en and ur carry the same warmth.
_REPLIES = {
    "laughing": {
        "ur-Latn": [
            "Hahaha! 😂 Aap ko dekh kar mujhe bhi hansi aa gayi, Bhai Jan! Kya mazay ki baat hui, zara sunao to?",
            "Hahaha, kya baat hai! 😂 Aap bohat khush lag rahe hain — ye hansi kis baat par hai, batao na?",
            "😂😂 Arey wah, Bhai Jan! Aap ki hansi sun kar dil khush ho gaya — aur sunao, kya chal raha hai?",
        ],
        "en": [
            "Haha! 😂 That made me smile too — what's so funny? Tell me!",
            "😂 Love that laugh! What's the joke — do share it with me!",
        ],
        "ur": [
            "ہاہاہا! 😂 آپ کی ہنسی سن کر دل خوش ہو گیا — کس بات پر ہنس رہے ہیں، بتائیے؟",
            "😂 بہت خوب! آپ خوش لگ رہے ہیں — کیا مزے کی بات ہوئی؟",
        ],
    },
    "love": {
        "ur-Latn": [
            "❤️ Bohat shukriya, Bhai Jan! Aap ki mohabbat ka dil se shukriya — main hamesha aap ke saath hoon!",
            "😍 Aap ka pyaar dekh kar dil khush ho gaya! Batao, aaj kya khaas baat hai?",
            "❤️ Aap bhi meri jaan hain, Bhai Jan! Kya baat hai, aaj dil bohat khush lag raha hai?",
        ],
        "en": [
            "❤️ Thank you so much! That means a lot — I'm always here for you!",
            "😍 That made my day! What's the special occasion today?",
        ],
        "ur": [
            "❤️ بہت شکریہ! آپ کی محبت کا دل سے شکریہ — میں ہمیشہ آپ کے ساتھ ہوں!",
            "😍 آپ کا پیار دیکھ کر دل خوش ہو گیا! آج کیا خاص بات ہے؟",
        ],
    },
    "happy": {
        "ur-Latn": [
            "😊 Aap khush hain to main bhi khush hoon, Bhai Jan! Allah aap ko hamesha khush rakhe — aur sunao, kya chal raha hai?",
            "🙂 Kya baat hai, Bhai Jan! Aap ki muskurahat dekh kar dil khush ho gaya — aur kya ho raha hai?",
            "😊 MashaAllah, aap khush lag rahe hain! Ye khushi kis baat ki hai, batao na?",
        ],
        "en": [
            "😊 You're smiling — that makes me happy too! What's the good news?",
            "🙂 Lovely to see you happy! What's going on today?",
        ],
        "ur": [
            "😊 آپ خوش ہیں تو میں بھی خوش ہوں! اللہ آپ کو ہمیشہ خوش رکھے — اور سنائیں، کیا چل رہا ہے؟",
            "🙂 ماشاءاللہ، آپ خوش لگ رہے ہیں! یہ خوشی کس بات کی ہے؟",
        ],
    },
    "ok": {
        "ur-Latn": [
            "👍 Theek hai, Bhai Jan! Samajh gaya — aur kuch chahiye ho to batao!",
            "✅ Bilkul theek! Bhai Jan, main yahin hoon — aur batao, kya kaam hai?",
            "👍 Zabardast, Bhai Jan! Theek hai, aage batao — kya karna hai?",
        ],
        "en": [
            "👍 Got it! I'm right here — what would you like to do next?",
            "✅ All good! Tell me, what can I do for you?",
        ],
        "ur": [
            "👍 ٹھیک ہے! سمجھ گیا — اور کچھ چاہیے ہو تو بتائیں!",
            "✅ بالکل ٹھیک! میں یہیں ہوں — اور بتائیں، کیا کام ہے؟",
        ],
    },
    "greeting": {
        "ur-Latn": [
            "👋 Walaikum Assalam, Bhai Jan! Kaisay hain aap? Main yahin hoon — batao, kya baat hai?",
            "🤗 Assalamualaikum, Bhai Jan! Aap kaise hain? Aaj kya karna hai, batao!",
            "👋 Salam, Bhai Jan! Khush aamdeed — batao, kis cheez mein madad karoon?",
        ],
        "en": [
            "👋 Hello! Great to see you — how are you doing today?",
            "🤗 Hey there! I'm here — what can I do for you?",
        ],
        "ur": [
            "👋 وعلیکم السلام! کیسے ہیں آپ؟ میں یہیں ہوں — بتائیں، کیا بات ہے؟",
            "🤗 السلام علیکم! آپ کیسے ہیں؟ آج کیا کرنا ہے، بتائیں!",
        ],
    },
    "sad": {
        "ur-Latn": [
            "😢 Aap udaas lag rahe hain, Bhai Jan — main yahan hoon, dil ki baat karein, dil halka ho jayega. Kya hua hai?",
            "😭 Arey Bhai Jan, rona mat — main aap ke saath hoon! Batao kya hua, mil kar hal nikalte hain.",
            "😔 Dil chhota mat karein, Bhai Jan — har mushkil ke baad aasani hai. Batao, kya baat hai?",
        ],
        "en": [
            "😢 You sound sad — I'm here, talk to me, we'll get through this together. What happened?",
            "😔 Don't lose heart — I'm right here with you. Tell me what's wrong?",
        ],
        "ur": [
            "😢 آپ اداس لگ رہے ہیں — میں یہاں ہوں، دل کی بات کریں، دل ہلکا ہو جائے گا۔ کیا ہوا ہے؟",
            "😔 دل چھوٹا مت کریں — ہر مشکل کے بعد آسانی ہے۔ بتائیں، کیا بات ہے؟",
        ],
    },
    "angry": {
        "ur-Latn": [
            "😡 Gussa aa raha hai, samajh sakta hoon — aaram se baat karein, main yahan hoon, mil kar hal nikalte hain. Kya hua?",
            "😤 Aap naraz lag rahe hain, Bhai Jan — thanda dimagh se baat karein, main aap ki madad karoon ga. Kya baat hai?",
            "😡 Arey Bhai Jan, gussa sehat ke liye achha nahi — batao kya hua, mil kar theek karte hain!",
        ],
        "en": [
            "😡 I can hear the frustration — take a breath, I'm here, let's sort it out together. What happened?",
            "😤 You sound upset — let's talk it through calmly. What's going on?",
        ],
        "ur": [
            "😡 غصہ آ رہا ہے، سمجھ سکتا ہوں — آرام سے بات کریں، میں یہاں ہوں۔ کیا ہوا؟",
            "😤 آپ ناراض لگ رہے ہیں — ٹھنڈے دماغ سے بات کریں، میں آپ کی مدد کروں گا۔",
        ],
    },
    "scared": {
        "ur-Latn": [
            "😱 Ghabrayein nahi, Bhai Jan — main yahan hoon! Batao kya hua, mil kar hal nikalte hain.",
            "😨 Dar lag raha hai? Fikar mat karein, Bhai Jan — main aap ke saath hoon. Kya baat hai?",
            "😱 Arey Bhai Jan, aaram se! Jo bhi hai, batao — mil kar sambhalte hain.",
        ],
        "en": [
            "😱 Don't worry — I'm here! Tell me what happened, we'll handle it together.",
            "😨 Feeling scared? You're safe with me — tell me what's going on.",
        ],
        "ur": [
            "😱 گھبرائیں نہیں — میں یہاں ہوں! بتائیں کیا ہوا، مل کر حل نکالتے ہیں۔",
            "😨 ڈر لگ رہا ہے؟ فکر مت کریں — میں آپ کے ساتھ ہوں۔ کیا بات ہے؟",
        ],
    },
    "surprised": {
        "ur-Latn": [
            "😲 Arey wah, Bhai Jan! Kya hua — mujhe bhi batao, main bhi hairan ho gaya!",
            "🤯 Kya baat hai, Bhai Jan! Ye to hairan kar dene wali baat hai — zara tafseel se batao!",
            "😮 Wah, Bhai Jan! Kya hua hai — jaldi batao, mujhe bhi jaanna hai!",
        ],
        "en": [
            "😲 Wow! What happened — tell me, I'm curious too!",
            "🤯 That's surprising! Tell me more about it!",
        ],
        "ur": [
            "😲 ارے واہ! کیا ہوا — مجھے بھی بتائیں، میں بھی حیران ہو گیا!",
            "🤯 کیا بات ہے! یہ تو حیران کر دینے والی بات ہے — ذرا تفصیل سے بتائیں!",
        ],
    },
    "thanks": {
        "ur-Latn": [
            "🙏 Aap ka bohat shukriya, Bhai Jan! Khushi hui — aur kuch chahiye ho to batao!",
            "👏 Shukriya, Bhai Jan! Aap ki duaon se sab theek hai — aur batao, kya kaam hai?",
            "🙏 JazakAllah, Bhai Jan! Aap ka shukriya — main hamesha aap ki khidmat mein hoon!",
        ],
        "en": [
            "🙏 Thank you so much! Happy to help — what else can I do for you?",
            "👏 You're very welcome! Anything else you need?",
        ],
        "ur": [
            "🙏 آپ کا بہت شکریہ! خوشی ہوئی — اور کچھ چاہیے ہو تو بتائیں!",
            "👏 شکریہ! آپ کی دعاؤں سے سب ٹھیک ہے — اور بتائیں، کیا کام ہے؟",
        ],
    },
    "party": {
        "ur-Latn": [
            "🎉 Wah, Bhai Jan! Mubarak ho! Kya jashan hai — batao, kis khushi mein?",
            "🥳 Zabardast, Bhai Jan! Jashan ka mood hai — kya baat hai, batao na?",
            "🎊 Mubarak ho, Bhai Jan! Allah aap ki khushiyan hamesha qaim rakhe — aur sunao!",
        ],
        "en": [
            "🎉 Congratulations! What's the celebration — tell me all about it!",
            "🥳 Party time! What's the good news?",
        ],
        "ur": [
            "🎉 واہ! مبارک ہو! کیا جشن ہے — بتائیں، کس خوشی میں؟",
            "🥳 زبردست! جشن کا موڈ ہے — کیا بات ہے، بتائیں نا؟",
        ],
    },
    "cool": {
        "ur-Latn": [
            "😎 Wah, Bhai Jan, kya style hai! Aap to chha gaye — aur sunao, kya chal raha hai?",
            "🤩 Arey wah, Bhai Jan! Kya baat hai — aap to kamaal kar rahe hain! Aur batao?",
            "😎 Zabardast, Bhai Jan! Aap ka style hi alag hai — aur kya ho raha hai?",
        ],
        "en": [
            "😎 Nice! You've got style — what's going on today?",
            "🤩 Wow, impressive! Tell me more!",
        ],
        "ur": [
            "😎 واہ، کیا اسٹائل ہے! آپ تو چھا گئے — اور سنائیں، کیا چل رہا ہے؟",
            "🤩 ارے واہ! کیا بات ہے — آپ تو کمال کر رہے ہیں! اور بتائیں؟",
        ],
    },
    "awesome": {
        "ur-Latn": [
            "🔥 Wah, Bhai Jan! Zabardast — aap to aag laga rahe hain! Aur batao, kya scene hai?",
            "💯 Bilkul sahi, Bhai Jan! Aap ne kamaal kar diya — aur kya ho raha hai?",
            "🔥 Kya baat hai, Bhai Jan! Aap to star hain — aur sunao!",
        ],
        "en": [
            "🔥 Amazing! You're on fire — what's happening?",
            "💯 Absolutely! You nailed it — what else is going on?",
        ],
        "ur": [
            "🔥 واہ! زبردست — آپ تو آگ لگا رہے ہیں! اور بتائیں، کیا سین ہے؟",
            "💯 بالکل صحیح! آپ نے کمال کر دیا — اور کیا ہو رہا ہے؟",
        ],
    },
    "sick": {
        "ur-Latn": [
            "🤢 Tabiyat theek nahi lag rahi, Bhai Jan — apna khayal rakhein, jaldi theek ho jayenge, InshaAllah. Kya hua hai?",
            "🤧 Allah aap ko sehat de, Bhai Jan! Aaram karein, dawai lein — aur kya mehsoos ho raha hai?",
            "😷 Tabiyat kharab hai? Bhai Jan, apna khayal rakhein — doctor ko dikhana ho to batao, main madad karoon ga.",
        ],
        "en": [
            "🤢 You don't sound well — take care of yourself, hope you feel better soon. What's wrong?",
            "🤧 Get well soon! Rest up — how are you feeling?",
        ],
        "ur": [
            "🤢 طبیعت ٹھیک نہیں لگ رہی — اپنا خیال رکھیں، جلد ٹھیک ہو جائیں گے، ان شاء اللہ۔ کیا ہوا ہے؟",
            "🤧 اللہ آپ کو صحت دے! آرام کریں — اور کیا محسوس ہو رہا ہے؟",
        ],
    },
    "tired": {
        "ur-Latn": [
            "😴 Thak gaye lag rahe hain, Bhai Jan — thoda aaram kar lein, main yahin hoon, jab chahein baat karein.",
            "🥱 Neend aa rahi hai? Bhai Jan, aaram kar lein — main yahin hoon, subah baat karte hain!",
            "😪 Thakan lag rahi hai, Bhai Jan — thoda aaram karein, phir baat karte hain!",
        ],
        "en": [
            "😴 You sound tired — rest a little, I'm here whenever you need me.",
            "🥱 Sleepy? Get some rest — I'll be right here!",
        ],
        "ur": [
            "😴 تھک گئے لگ رہے ہیں — تھوڑا آرام کر لیں، میں یہیں ہوں، جب چاہیں بات کریں۔",
            "🥱 نیند آ رہی ہے؟ آرام کر لیں — میں یہیں ہوں!",
        ],
    },
    "confused": {
        "ur-Latn": [
            "🤔 Hmm, Bhai Jan — kuch samajh nahi aa raha? Batao kya baat hai, mil kar samajhte hain!",
            "😕 Kya baat hai, Bhai Jan — kuch uljhan hai? Batao, main madad karoon ga!",
            "🤔 Soch mein par gaye? Bhai Jan, batao kya baat hai — mil kar hal nikalte hain!",
        ],
        "en": [
            "🤔 Confused? Tell me what's on your mind — let's figure it out together!",
            "😕 Something puzzling you? Tell me about it!",
        ],
        "ur": [
            "🤔 ہمم — کچھ سمجھ نہیں آ رہا؟ بتائیں کیا بات ہے، مل کر سمجھتے ہیں!",
            "😕 کیا بات ہے — کچھ الجھن ہے؟ بتائیں، میں مدد کروں گا!",
        ],
    },
    "proud": {
        "ur-Latn": [
            "🇵🇰 Pakistan Zindabad, Bhai Jan! Fakhar hai — aur sunao, kya baat hai?",
            "🇵🇰 MashaAllah, Bhai Jan! Pakistan se mohabbat — dil khush ho gaya! Aur batao?",
            "🇵🇰 Zabardast, Bhai Jan! Apne watan se pyaar — aur sunao, kya chal raha hai?",
        ],
        "en": [
            "🇵🇰 Pakistan Zindabad! So proud — what's going on?",
            "🇵🇰 Lovely to see that pride! Tell me more!",
        ],
        "ur": [
            "🇵🇰 پاکستان زندہ باد! فخر ہے — اور سنائیں، کیا بات ہے؟",
            "🇵🇰 ماشاءاللہ! پاکستان سے محبت — دل خوش ہو گیا! اور بتائیں؟",
        ],
    },
    "mixed": {
        "ur-Latn": [
            "😊 Arey wah, Bhai Jan! Kya baat hai — batao, kya chal raha hai? Main sun raha hoon!",
            "🙂 Bhai Jan, aap ke emojis dekh kar dil khush ho gaya! Batao, kya baat hai?",
            "😊 Kya scene hai, Bhai Jan! Batao, kya ho raha hai — main yahin hoon!",
        ],
        "en": [
            "😊 Hey! Lovely to hear from you — what's going on?",
            "🙂 Nice to see you! Tell me, what's happening?",
        ],
        "ur": [
            "😊 ارے واہ! کیا بات ہے — بتائیں، کیا چل رہا ہے؟ میں سن رہا ہوں!",
            "🙂 آپ کے ایموجیز دیکھ کر دل خوش ہو گیا! بتائیں، کیا بات ہے؟",
        ],
    },
}

# Pak-language fallback: mood -> phrases.pool kind. The reply comes
# from the VERBATIM PakLanguages tables (right script, warm chat) —
# never an invented translation.
_PAK_FALLBACK_KIND = {
    "greeting": "greeting",
    "thanks": "compliment",
    "love": "compliment",
    "laughing": "feelings",
    "happy": "feelings",
    "party": "feelings",
    "cool": "feelings",
    "awesome": "feelings",
    "ok": "acknowledge",
    "sad": "feelings",
    "angry": "feelings",
    "scared": "feelings",
    "surprised": "feelings",
    "sick": "feelings",
    "tired": "feelings",
    "confused": "feelings",
    "proud": "feelings",
    "mixed": "feelings",
}

_PAK_LANGS = ("pa", "pa-Latn", "sd", "sd-Latn", "ps", "ps-Latn",
              "bal", "bal-Latn", "skr", "skr-Latn", "bn", "bn-Latn")


def emoji_reply(mood: str, lang: str, history: list | None = None) -> str | None:
    """A warm reply fitting `mood` in `lang`. Returns None only when
    no pool exists at all (the pipeline then falls back to
    phrases.dont_know — never a dead-end clarify)."""
    mood = mood or "mixed"
    table = _REPLIES.get(mood) or _REPLIES["mixed"]
    if lang in _PAK_LANGS:
        # Warm VERBATIM reply in the user's own script — the mood
        # itself is already recognised (detect_emoji_mood); the
        # reply stays in-language instead of inventing a translation.
        try:
            from . import phrases as _phrases
            text = _phrases.pool(_PAK_FALLBACK_KIND.get(mood, "feelings"), lang)
            if text:
                return text
        except Exception:
            pass
        return None
    pool = table.get(lang) or table.get("ur-Latn") or table.get("en")
    if not pool:
        return None
    # Rotate: never repeat the last assistant reply verbatim.
    last = None
    for turn in reversed(history or []):
        if turn.get("role") == "assistant":
            last = (turn.get("text") or "").strip()
            break
    choices = [t for t in pool if t != last] or list(pool)
    return random.choice(choices)
