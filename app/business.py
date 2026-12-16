"""Karobar helper — CORE feature (owner order 2026-12-16 ~22:55 PKT).

Dukaan / business ki madad, Pakistani karobar ke hisaab se:
- munafa / nuksaan (khareeda X, becha Y)
- daam tay karna (cost + % munafa -> bechne ka daam)
- discount (X par Y% chhoot -> aakhri daam)
- aik kilo / aik piece ka daam (X rupay mein Y kilo)
- customer ko jawab likhna (polite message draft)

Everything is computed, never guessed: the numbers come only
from the user's message. A message that is not a business
calculation or a draft request returns None and falls through
to the normal pipeline (KB / research).
"""
import re

_URDU_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")


def _to_digits(s: str) -> str:
    return s.translate(_URDU_DIGITS)


def _num(s: str):
    try:
        return float(_to_digits(s).replace(",", "").strip())
    except (ValueError, AttributeError):
        return None


def _fmt(n) -> str:
    if n is None:
        return ""
    if abs(n - round(n)) < 1e-9:
        return str(int(round(n)))
    return f"{n:,.2f}".rstrip("0").rstrip(".")


_NUM = r"(\d[\d,]*\.?\d*)"
_BUY_WORDS = ("khareed", "kharida", "kharidi", "kharid", "bought",
              "lagat", "cost", "liye", "liya",
              "خریدا", "خرید", "خریدنا", "لاگت")
_SELL_WORDS = ("becha", "bechi", "bech", "sold", "sale", "farokht",
              "بیچا", "بیچنا", "فروخت")


def _nearest_number(text: str, word_pos: int, before=True):
    """The number closest to word_pos (before it by default)."""
    best, best_d = None, None
    for m in re.finditer(_NUM, text):
        if before and m.end() > word_pos:
            continue
        if not before and m.start() < word_pos:
            continue
        d = abs((m.end() if before else m.start()) - word_pos)
        if best_d is None or d < best_d:
            best, best_d = m.group(1), d
    return _num(best) if best is not None else None


def _find_word(text: str, words):
    low = text.lower()
    for w in words:
        i = low.find(w)
        if i >= 0:
            return i
    return -1


def detect_business(message: str):
    """-> (kind, data) or None.

    kinds: "profit" | "pricing" | "discount" | "unit" | "draft".
    """
    text = (message or "").strip()
    low = _to_digits(text.lower())
    if not text:
        return None

    # Customer-reply draft: "customer ko jawab likho: ..." / "grahak
    # ko message likho ..." — the quoted / trailing text is the
    # customer's words; the draft answers them politely.
    m = re.search(
        r"\b(customer|grahak|gahak)\b.{0,30}"
        r"\b(jawab|message|reply|msg)\b.{0,20}"
        r"\b(likho|likh do|banao|likh dein)\b\s*[:\-]?\s*(.*)$",
        low, re.S)
    if m:
        topic = m.group(4).strip().strip("\"'“”").strip()
        return ("draft", {"topic": topic})

    buy_i = _find_word(low, _BUY_WORDS)
    sell_i = _find_word(low, _SELL_WORDS)
    pct_m = re.search(r"(\d[\d,]*\.?\d*)\s*(?:%|percent|feesad|fisad)", low)

    # Profit / loss: bought at X, sold at Y.
    if buy_i >= 0 and sell_i >= 0:
        buy = _nearest_number(low, buy_i)
        sell = _nearest_number(low, sell_i)
        if buy is None or sell is None:
            nums = [_num(n) for n in re.findall(_NUM, low)]
            nums = [n for n in nums if n is not None]
            if len(nums) >= 2:
                buy, sell = nums[0], nums[1]
        if buy is not None and sell is not None and buy > 0:
            return ("profit", {"buy": buy, "sell": sell})

    # Pricing: cost X + Y% munafa -> selling price.
    if pct_m and re.search(
            r"\b(cost|lagat|khareed|munafa|margin|faida|profit)\b", low):
        cost = None
        cm = re.search(r"\b(?:cost|lagat)\b[^0-9]{0,12}" + _NUM, low)
        if cm:
            cost = _num(cm.group(1))
        if cost is None:
            nums = [_num(n) for n in re.findall(_NUM, low)]
            nums = [n for n in nums if n is not None]
            if len(nums) >= 2:
                cost = nums[0]
        pct = _num(pct_m.group(1))
        if cost is not None and pct is not None:
            return ("pricing", {"cost": cost, "pct": pct})

    # Discount: X par Y% discount / off / chhoot.
    if pct_m and re.search(r"\b(discount|off|chhoot|chut|kami)\b", low):
        nums = [_num(n) for n in re.findall(_NUM, low)]
        nums = [n for n in nums if n is not None]
        pct = _num(pct_m.group(1))
        if len(nums) >= 2 and pct is not None:
            price = nums[0] if nums[0] != pct else nums[1]
            return ("discount", {"price": price, "pct": pct})

    # Unit price: X rupay mein Y kilo / darjan / piece / litre.
    m = re.search(
        _NUM + r"\s*(?:rupay|rupay|rs\.?|rupees?)\s*(?:mein|me|main)?\s*"
        + _NUM + r"\s*(kilo|kg|darjan|dozen|piece|litre|liter|meter|metre|packet|daba|box)\b",
        low)
    if m:
        total, qty, unit = _num(m.group(1)), _num(m.group(2)), m.group(3)
        if total is not None and qty:
            return ("unit", {"total": total, "qty": qty, "unit": unit})
    return None


_INTRO = {
    "profit": {
        "en": "Hisaab:",
        "ur-Latn": "Hisaab:",
        "ur": "حساب:",
    },
}


def _t(table: dict, lang: str, key: str) -> str:
    return (table.get(key, {}).get(lang)
            or table.get(key, {}).get("ur-Latn", ""))


def render(kind: str, data: dict, lang: str) -> str:
    if lang not in ("en", "ur-Latn", "ur"):
        lang = "ur-Latn"
    if kind == "profit":
        buy, sell = data["buy"], data["sell"]
        diff = sell - buy
        pct = diff / buy * 100
        if lang == "en":
            if diff >= 0:
                return (f"Profit: Rs {_fmt(diff)} — you bought at Rs {_fmt(buy)} "
                        f"and sold at Rs {_fmt(sell)}.\n"
                        f"Profit % = {_fmt(pct)}% (profit / cost × 100).")
            return (f"Loss: Rs {_fmt(-diff)} — you bought at Rs {_fmt(buy)} "
                    f"and sold at Rs {_fmt(sell)}.\n"
                    f"Loss % = {_fmt(-pct)}% (loss / cost × 100).")
        if lang == "ur":
            if diff >= 0:
                return (f"منافع: {_fmt(diff)} روپے — آپ نے {_fmt(buy)} روپے میں خریدا "
                        f"اور {_fmt(sell)} روپے میں بیچا۔\n"
                        f"منافع % = {_fmt(pct)}٪ (منافع / لاگت × 100)۔")
            return (f"نقصان: {_fmt(-diff)} روپے — آپ نے {_fmt(buy)} روپے میں خریدا "
                    f"اور {_fmt(sell)} روپے میں بیچا۔\n"
                    f"نقصان % = {_fmt(-pct)}٪ (نقصان / لاگت × 100)۔")
        if diff >= 0:
            return (f"Munafa: Rs {_fmt(diff)} — aap ne Rs {_fmt(buy)} mein khareeda "
                    f"aur Rs {_fmt(sell)} mein becha.\n"
                    f"Munafa % = {_fmt(pct)}% (munafa / lagat × 100).")
        return (f"Nuksaan: Rs {_fmt(-diff)} — aap ne Rs {_fmt(buy)} mein khareeda "
                f"aur Rs {_fmt(sell)} mein becha.\n"
                f"Nuksaan % = {_fmt(-pct)}% (nuksaan / lagat × 100).")
    if kind == "pricing":
        cost, pct = data["cost"], data["pct"]
        sell = cost * (1 + pct / 100)
        if lang == "en":
            return (f"With { _fmt(pct)}% profit on a cost of Rs {_fmt(cost)}, "
                    f"the selling price is Rs {_fmt(sell)}.\n"
                    f"Hisab: {_fmt(cost)} + {_fmt(pct)}% of {_fmt(cost)} "
                    f"(Rs {_fmt(cost * pct / 100)}) = Rs {_fmt(sell)}.")
        if lang == "ur":
            return (f"{_fmt(cost)} روپے لاگت پر {_fmt(pct)}٪ منافع کے ساتھ "
                    f"بیچنے کا دام {_fmt(sell)} روپے ہے۔\n"
                    f"حساب: {_fmt(cost)} + {_fmt(pct)}٪ یعنی {_fmt(cost * pct / 100)} روپے = {_fmt(sell)} روپے۔")
        return (f"Rs {_fmt(cost)} lagat par {_fmt(pct)}% munafa ke saath "
                f"bechne ka daam Rs {_fmt(sell)} hai.\n"
                f"Hisaab: {_fmt(cost)} + {_fmt(pct)}% yani Rs {_fmt(cost * pct / 100)} "
                f"= Rs {_fmt(sell)}.")
    if kind == "discount":
        price, pct = data["price"], data["pct"]
        final = price * (1 - pct / 100)
        if lang == "en":
            return (f"After {_fmt(pct)}% discount on Rs {_fmt(price)}, "
                    f"the price is Rs {_fmt(final)}.\n"
                    f"Hisab: {_fmt(price)} − {_fmt(pct)}% (Rs {_fmt(price * pct / 100)}) "
                    f"= Rs {_fmt(final)}.")
        if lang == "ur":
            return (f"{_fmt(price)} روپے پر {_fmt(pct)}٪ رعایت کے بعد "
                    f"دام {_fmt(final)} روپے ہے۔\n"
                    f"حساب: {_fmt(price)} − {_fmt(pct)}٪ یعنی {_fmt(price * pct / 100)} روپے = {_fmt(final)} روپے۔")
        return (f"Rs {_fmt(price)} par {_fmt(pct)}% discount ke baad "
                f"daam Rs {_fmt(final)} hai.\n"
                f"Hisaab: {_fmt(price)} − {_fmt(pct)}% yani Rs {_fmt(price * pct / 100)} "
                f"= Rs {_fmt(final)}.")
    if kind == "unit":
        total, qty, unit = data["total"], data["qty"], data["unit"]
        per = total / qty
        if lang == "en":
            return (f"One {unit} costs Rs {_fmt(per)}.\n"
                    f"Hisab: Rs {_fmt(total)} / {_fmt(qty)} {unit} = Rs {_fmt(per)}.")
        if lang == "ur":
            return (f"ایک {unit} کی قیمت {_fmt(per)} روپے ہے۔\n"
                    f"حساب: {_fmt(total)} روپے / {_fmt(qty)} {unit} = {_fmt(per)} روپے۔")
        return (f"Aik {unit} ki qeemat Rs {_fmt(per)} hai.\n"
                f"Hisaab: Rs {_fmt(total)} / {_fmt(qty)} {unit} = Rs {_fmt(per)}.")
    if kind == "draft":
        topic = data.get("topic") or ""
        if lang == "en":
            draft = ("Assalamualaikum! Thank you for your message"
                     + (f" about '{topic}'" if topic else "") +
                     ". We will help you as soon as possible, InshaAllah. "
                     "Please tell us anything else you need.")
        elif lang == "ur":
            draft = ("السلام علیکم! آپ کے پیغام کا شکریہ"
                     + (f" — ”{topic}“ کے بارے میں" if topic else "") +
                     "۔ ہم جلد از جلد آپ کی مدد کریں گے، ان شاء اللہ۔ "
                     "مزید کچھ چاہیے ہو تو ضرور بتائیں۔")
        else:
            draft = ("Assalamualaikum! Aap ke message ka shukriya"
                     + (f" — '{topic}' ke baare mein" if topic else "") +
                     ". Hum jald az jald aap ki madad karenge, InshaAllah. "
                     "Aur kuch chahiye ho to zaroor batayein.")
        if lang == "en":
            return f"Customer ko ye jawab bhej sakte hain:\n{draft}"
        if lang == "ur":
            return f"کسٹمر کو یہ جواب بھیج سکتے ہیں:\n{draft}"
        return f"Customer ko ye jawab bhej sakte hain:\n{draft}"
    return ""
