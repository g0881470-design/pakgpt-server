"""Coding inside PakGPT (owner order, 15 Dec 2026 ~21:48 PKT):
"PakGPT ke andar coding bhi feature add hai ke woh hamare liye
coding kare?" — write code, explain code, fix code.

Answered from the engine's own template library — never research,
never the KB, never a third-party engine. The pipeline calls
handle() at step 0g-v (after safety, doctor and memory, before
the 0h intent dispatch): it returns the full reply text, or None
when the message is not a coding task (a vague ask then falls
through to 0h's canned coding reply, which asks for the language
and the task).

Safety: the pipeline's HARD BAN (step 0) already refuses hacking
requests before this module ever runs. This module ALSO refuses
malware code (virus / ransomware / keylogger / phishing page) —
definitions ("virus kya hai?") never reach here (no code verb,
no code block), so they are still answered normally.

Quality-gate note: replies ride as conversational Retrieval, so
the gate's banned-English-phrase list applies to non-English
replies. The templates and prose here never use "Hello", "Okay",
"Got it", "Hope that helps", "I don't know" or "Sorry, I" —
the classic first program prints "Salam, World!" instead.
"""

from __future__ import annotations

import re

# ---------------------------------------------------------------------------
# Detection helpers
# ---------------------------------------------------------------------------

_CODE_WORDS = (
    "code", "program", "python", "javascript", "java", "html",
    "css", "sql", "website", "webpage", "web page", "form",
    "کوڈ", "پروگرام", "پائتھن", "پائٿن", "جاوا", "جاوا اسکرپٹ",
)
_WRITE_VERBS = (
    "banao", "bnao", "bana do", "bana dein", "bana de",
    "banayen", "banaye", "likho", "likh", "likh do",
    "write", "create", "make", "build",
    "banae", "banae de", "thahe", "thahe de", "likhi", "likhi de",
    "بناؤ", "بنائیں", "بنا دو", "بنا دیں", "لکھو", "لکھیں",
    "لکھ دو", "ٺاهيو", "ٺاهي", "لکيو",
)
_EXPLAIN_VERBS = (
    "samjhao", "samjha", "samjha do", "samjhaein", "samjhayen",
    "explain", "matlab", "samjhae", "samjhae de",
    "سمجھاؤ", "سمجھا", "سمجھائیں", "سمجھايو",
)
_FIX_VERBS = (
    "theek karo", "theek kar", "theek kar do", "fix", "debug",
    "ghalti", "galti", "error", "masla", "nahi chal raha",
    "nahi chal", "chal nahi raha", "theek kare", "theek kari de",
    "sahi kare",
    "ٹھیک کرو", "ٹھیک کر", "غلطی", "ٺيڪ ڪريو", "غلطي",
)
_ERROR_NAMES = (
    "syntaxerror", "nameerror", "typeerror", "indentationerror",
    "valueerror", "keyerror", "indexerror", "attributeerror",
    "zerodivisionerror", "traceback",
)
_LEARN_WORDS = (
    "seekhna", "seekhni", "seekho", "sikhna", "sikhna hai",
    "sikhao", "sikhado", "learn", "seekhna hai",
)
_DEFINITION_RES = re.compile(r"\b(what is|what's|kya hai|kya hota hai|ka matlab)\b")
_MALWARE_WORDS = (
    "virus", "malware", "ransomware", "keylogger", "key logger",
    "spyware", "trojan", "phishing", "botnet", "stealer",
    "ddos", "hack", "crack",
    "وائرس", "مالویئر",
)


def _norm(text: str) -> str:
    """Lowercased Latin-word view, punctuation -> spaces."""
    return " " + re.sub(r"[^a-z0-9 ]", " ", (text or "").lower()) + " "


def _has(norm: str, raw: str, words) -> bool:
    """Latin words match with word boundaries on the lowercased
    norm; Urdu/Sindhi script words match as substrings on the
    raw message (a raw-substring check on Latin words would
    false-fire, e.g. "form" inside "format")."""
    for w in words:
        if w.isascii():
            if (" " + w + " ") in norm:
                return True
        elif w in (raw or ""):
            return True
    return False


def _is_write_request(message: str) -> bool:
    """A code word + a write verb, not a definition, not a
    learn request ("Python seekhna hai" is a roadmap, not code)."""
    norm = _norm(message)
    raw = message or ""
    if _DEFINITION_RES.search(norm):
        return False
    if _has(norm, raw, _LEARN_WORDS):
        return False
    if not _has(norm, raw, _CODE_WORDS):
        return False
    if not _has(norm, raw, _WRITE_VERBS):
        return False
    return True


def _has_malware_task(message: str) -> bool:
    norm = _norm(message)
    raw = message or ""
    return _has(norm, raw, _MALWARE_WORDS)


# ---------------------------------------------------------------------------
# Language + task detection
# ---------------------------------------------------------------------------

_LANG_WORDS = (
    ("javascript", ("javascript", "جاوا اسکرپٹ")),
    ("java", ("java", "جاوا")),
    ("python", ("python", "پائتھن", "پائٿن")),
    ("html", ("html",)),
    ("css", ("css",)),
)


def _detect_lang(message: str) -> str | None:
    """The programming language the user named, or None. JavaScript
    is checked before Java ("javascript" contains "java")."""
    norm = _norm(message)
    raw = message or ""
    for lang, words in _LANG_WORDS:
        if _has(norm, raw, words):
            return lang
    return None


_TASK_KEYWORDS = (
    ("login_form", ("login", "sign in", "sign-in", "لاگ ان")),
    ("html_page", ("html page", "web page", "webpage", "website",
                   "web site", "page", "ویب پیج")),
    ("calculator", ("calculator", "calc", "hisab", "حساب",
                    "کیلکولیٹر", "jama", "tafreeq", "zarb",
                    "taqseem")),
    ("even_odd", ("even", "odd", "juft", "taq")),
    ("table", ("table", "pehra", "pehara", "pahra")),
    ("factorial", ("factorial",)),
    ("fibonacci", ("fibonacci",)),
    ("prime", ("prime",)),
    ("largest", ("largest", "biggest", "maximum", "sab se bara",
                 "bara number")),
    ("simple_interest", ("simple interest", "sood", "interest")),
    ("average", ("average", "ausat", "اوسط")),
    ("guess_game", ("guess", "guessing", "andaza", "game")),
    ("hello", ("hello world", "hello")),
)


def _detect_task(message: str) -> str | None:
    """The program the user wants, or None when unknown."""
    norm = _norm(message)
    raw = message or ""
    for task, words in _TASK_KEYWORDS:
        if _has(norm, raw, words):
            return task
    return None


_TASK_NAMES = {
    "hello": "Salam World",
    "calculator": "Calculator",
    "even_odd": "Even/Odd check",
    "table": "Table",
    "factorial": "Factorial",
    "fibonacci": "Fibonacci",
    "prime": "Prime check",
    "largest": "Sab se bara number",
    "simple_interest": "Simple Interest",
    "average": "Average",
    "guess_game": "Number guessing game",
    "html_page": "Web page",
    "login_form": "Login form",
}
_LANG_NAMES = {
    "python": "Python",
    "javascript": "JavaScript",
    "java": "Java",
    "html": "HTML",
    "css": "CSS",
}

# ---------------------------------------------------------------------------
# Code extraction + code-language detection
# ---------------------------------------------------------------------------

_FENCE_RE = re.compile(
    r"```(?:python|py|js|javascript|java|html|css)?\s*\n?(.*?)```",
    re.DOTALL | re.IGNORECASE)

_CODE_LINE_RES = (
    re.compile(r"^\s*(def |class |import |from |print\s*\(|print\s+['\"]|"
               r"return |if |elif |else:|for |while |try:|except)"),
    re.compile(r"^\s*(function |const |let |var |console\.log|"
               r"document\.|return |if \(|for \(|while \()"),
    re.compile(r"^\s*(public |private |System\.out|Scanner|int |"
               r"String |double |boolean )"),
    re.compile(r"^\s*<[a-z!/][^>]*>\s*$"),
    re.compile(r"^\s*[a-zA-Z_][a-zA-Z0-9_]*\s*=[^=]"),
)


def _extract_code(message: str) -> str | None:
    """A fenced code block, or the code-like lines of the message."""
    if not message:
        return None
    m = _FENCE_RE.search(message)
    if m and m.group(1).strip():
        return m.group(1).strip("\n")
    lines = []
    for line in message.split("\n"):
        s = line.strip()
        if not s:
            continue
        if any(rx.match(line) for rx in _CODE_LINE_RES):
            lines.append(line.rstrip())
    if len(lines) >= 2:
        return "\n".join(lines)
    if len(lines) == 1 and len(lines[0].strip()) > 12:
        return lines[0].rstrip()
    return None


def _detect_code_lang(code: str) -> str:
    """The language of pasted code, from its own syntax."""
    if re.search(r"<!DOCTYPE|<html|</[a-z]+>", code):
        return "html"
    if re.search(r"public class|System\.out|public static void main",
                 code):
        return "java"
    if re.search(r"console\.log|document\.|function\s+\w+\s*\(",
                 code):
        return "javascript"
    if re.search(r"\bdef\s+\w+|\bprint\s*\(|\bimport\s+\w+", code):
        return "python"
    if re.search(r"\bdef\s|print\(|:\s*$", code, re.MULTILINE):
        return "python"
    return "python"


def _is_bare_code(message: str, code: str) -> bool:
    """Only the code was pasted (plus at most a couple of filler
    words like "yeh" / "is ko") — the user wants it explained."""
    rest = _FENCE_RE.sub(" ", message)
    for line in code.split("\n"):
        rest = rest.replace(line.strip(), " ")
    words = [w for w in re.findall(r"[a-z]+", rest.lower())
             if w not in ("yeh", "ye", "is", "ko", "ka", "ki", "bhai",
                          "jan", "please", "yeh", "isko", "is ko")]
    if len(words) <= 2:
        return True
    return False


# ---------------------------------------------------------------------------
# Bare inline code — phone users paste code on the SAME line as the
# instruction ("yeh code theek karo: if x > 5 print(x)"), with no
# fence and no newline. _extract_code only matches code lines by
# their first token, so a line that starts with "yeh" yields
# nothing and the ask falls through to the canned clarification.
# _extract_inline_code takes the tail after the fix/explain verb
# phrase and runs the same fix/explain logic on it.
# ---------------------------------------------------------------------------

_FILLER_WORDS = (
    "hai", "he", "hain", "mein", "is", "yeh", "ye", "ko",
    "ka", "ki", "se", "bhi", "to", "aur", "phir", "please",
    "bhai", "jan", "mera", "meri", "mere", "code", "program",
    "is mein", "us mein", "is code", "yeh code", "mera code",
)


def _cut_after_verb(message: str) -> str | None:
    """Everything after the last fix/explain verb phrase in the
    message, or None when no such phrase is present."""
    low = (message or "").lower()
    best = -1
    for w in _FIX_VERBS + _EXPLAIN_VERBS:
        if w.isascii():
            for m in re.finditer(
                    r"(?<![a-z])" + re.escape(w) + r"(?![a-z])", low):
                best = max(best, m.end())
        else:
            i = message.find(w)
            while i >= 0:
                best = max(best, i + len(w))
                i = message.find(w, i + 1)
    if best < 0:
        return None
    return message[best:]


def _strip_leading_filler(text: str) -> str:
    """Drop leading filler words ("hai:", "is mein", ...) left over
    after the verb cut, so "ghalti hai: if x > 5" becomes the code."""
    s = (text or "").strip().lstrip(":\"'—- ").strip()
    changed = True
    while changed:
        changed = False
        low = s.lower()
        for w in sorted(_FILLER_WORDS, key=len, reverse=True):
            if low.startswith(w) and (len(low) == len(w)
                                      or not low[len(w)].isalpha()):
                s = s[len(w):].lstrip(":\"'—- ").strip()
                changed = True
                break
    return s


_CODE_HINT_RES = (
    re.compile(r"\b(print|def|class|import|from|return|if|elif|else"
               r"|for|while|try|except|function|const|let|var"
               r"|console\.log|document\.|public|private"
               r"|System\.out|Scanner|int|String|double|boolean)\b"),
    re.compile(r"[=(){};\[\]<>]"),
    re.compile(r"<!DOCTYPE|<html|</[a-z]+>"),
)


def _looks_like_code(text: str) -> bool:
    """A code keyword or a code symbol — enough to trust the tail
    as pasted code. Plain prose ("mera program nahi chal raha")
    has neither, so it still falls through to the clarification."""
    if not text or len(text.strip()) < 3:
        return False
    return any(rx.search(text) for rx in _CODE_HINT_RES)


_STMT_RES = (
    re.compile(r"\bprint\s*\("),
    re.compile(r"\breturn\s+"),
)


def _split_combined_line(line: str) -> list:
    """One line holding a control header AND its body ("if x > 5
    print(x)") becomes two lines, so the fixer sees the same shape
    as the fenced two-line version ("if x > 5" / "print(x)"). The
    split is made before the LAST print(/return in the body, so a
    condition that itself holds a call ("for i in range(5)") is
    never cut in the middle."""
    s = line.strip()
    m = re.match(r"^(if|elif|while|for)\s+(.+)$", s)
    if m and not s.endswith(":"):
        best = -1
        for rx in _STMT_RES:
            for mm in rx.finditer(m.group(2)):
                best = max(best, mm.start())
        if best > 0:
            head = m.group(1) + " " + m.group(2)[:best].rstrip()
            body = m.group(2)[best:]
            return [head, body]
    m = re.match(r"^else\s+(.+)$", s)
    if m and not s.endswith(":"):
        body = m.group(1)
        if any(rx.search(body) for rx in _STMT_RES):
            return ["else:", body]
    m = re.match(r"^(def\s+\w+\s*\(.*?\))\s+(.+)$", s)
    if m and not m.group(1).endswith(":"):
        body = m.group(2)
        if any(rx.search(body) for rx in _STMT_RES):
            return [m.group(1), body]
    return [line]


def _extract_inline_code(message: str) -> str | None:
    """The bare code pasted after a fix/explain verb phrase, or
    None when the tail is not code (a plain complaint still falls
    through to the canned clarification)."""
    tail = _cut_after_verb(message)
    if tail is None:
        return None
    tail = _strip_leading_filler(tail)
    if not _looks_like_code(tail):
        return None
    lines = []
    for line in tail.split("\n"):
        if line.strip():
            lines.extend(_split_combined_line(line))
    if not lines:
        return None
    return "\n".join(lines)

# ---------------------------------------------------------------------------
# Code templates — correct, complete, runnable, beginner-short.
# Keys: (task, code language). HTML tasks exist only as HTML;
# a logic task asked in HTML/CSS falls back to Python (with a note).
# ---------------------------------------------------------------------------

_TEMPLATES = {
    ("hello", "python"): '''print("Salam, World!")''',
    ("hello", "javascript"): '''console.log("Salam, World!");''',
    ("hello", "java"): '''public class Salam {
    public static void main(String[] args) {
        System.out.println("Salam, World!");
    }
}''',
    ("hello", "html"): '''<!DOCTYPE html>
<html>
<head>
    <title>Salam</title>
</head>
<body>
    <h1>Salam, World!</h1>
</body>
</html>''',

    ("calculator", "python"): '''# Calculator - jama, tafreeq, zarb, taqseem
a = float(input("Pehla number: "))
b = float(input("Doosra number: "))
print("Jama:", a + b)
print("Tafreeq:", a - b)
print("Zarb:", a * b)
print("Taqseem:", a / b)''',
    ("calculator", "javascript"): '''// Calculator
let a = Number(prompt("Pehla number:"));
let b = Number(prompt("Doosra number:"));
console.log("Jama:", a + b);
console.log("Tafreeq:", a - b);
console.log("Zarb:", a * b);
console.log("Taqseem:", a / b);''',
    ("calculator", "java"): '''import java.util.Scanner;

public class Calculator {
    public static void main(String[] args) {
        Scanner sc = new Scanner(System.in);
        System.out.print("Pehla number: ");
        double a = sc.nextDouble();
        System.out.print("Doosra number: ");
        double b = sc.nextDouble();
        System.out.println("Jama: " + (a + b));
        System.out.println("Tafreeq: " + (a - b));
        System.out.println("Zarb: " + (a * b));
        System.out.println("Taqseem: " + (a / b));
        sc.close();
    }
}''',
    ("calculator", "html"): '''<!DOCTYPE html>
<html>
<head>
    <title>Calculator</title>
</head>
<body>
    <h1>Calculator</h1>
    <input id="a" type="number" placeholder="Pehla number">
    <input id="b" type="number" placeholder="Doosra number">
    <button onclick="jama()">Jama</button>
    <p id="jawab"></p>
    <script>
        function jama() {
            let a = Number(document.getElementById("a").value);
            let b = Number(document.getElementById("b").value);
            document.getElementById("jawab").textContent = "Jawab: " + (a + b);
        }
    </script>
</body>
</html>''',

    ("even_odd", "python"): '''n = int(input("Number likhein: "))
if n % 2 == 0:
    print("Ye juft (even) hai.")
else:
    print("Ye taq (odd) hai.")''',
    ("even_odd", "javascript"): '''let n = Number(prompt("Number likhein:"));
if (n % 2 === 0) {
    console.log("Ye juft (even) hai.");
} else {
    console.log("Ye taq (odd) hai.");
}''',
    ("even_odd", "java"): '''import java.util.Scanner;

public class EvenOdd {
    public static void main(String[] args) {
        Scanner sc = new Scanner(System.in);
        System.out.print("Number likhein: ");
        int n = sc.nextInt();
        if (n % 2 == 0) {
            System.out.println("Ye juft (even) hai.");
        } else {
            System.out.println("Ye taq (odd) hai.");
        }
        sc.close();
    }
}''',

    ("table", "python"): '''n = int(input("Kis number ka table chahiye? "))
for i in range(1, 11):
    print(n, "x", i, "=", n * i)''',
    ("table", "javascript"): '''let n = Number(prompt("Kis number ka table chahiye?"));
for (let i = 1; i <= 10; i++) {
    console.log(n + " x " + i + " = " + (n * i));
}''',
    ("table", "java"): '''import java.util.Scanner;

public class Table {
    public static void main(String[] args) {
        Scanner sc = new Scanner(System.in);
        System.out.print("Kis number ka table chahiye? ");
        int n = sc.nextInt();
        for (int i = 1; i <= 10; i++) {
            System.out.println(n + " x " + i + " = " + (n * i));
        }
        sc.close();
    }
}''',

    ("factorial", "python"): '''def factorial(n):
    jawab = 1
    for i in range(1, n + 1):
        jawab = jawab * i
    return jawab

n = int(input("Number likhein: "))
print("Factorial:", factorial(n))''',
    ("factorial", "javascript"): '''function factorial(n) {
    let jawab = 1;
    for (let i = 1; i <= n; i++) {
        jawab = jawab * i;
    }
    return jawab;
}
let n = Number(prompt("Number likhein:"));
console.log("Factorial:", factorial(n));''',
    ("factorial", "java"): '''import java.util.Scanner;

public class Factorial {
    public static void main(String[] args) {
        Scanner sc = new Scanner(System.in);
        System.out.print("Number likhein: ");
        int n = sc.nextInt();
        long jawab = 1;
        for (int i = 1; i <= n; i++) {
            jawab = jawab * i;
        }
        System.out.println("Factorial: " + jawab);
        sc.close();
    }
}''',

    ("fibonacci", "python"): '''n = int(input("Kitne numbers chahiye? "))
a, b = 0, 1
for i in range(n):
    print(a)
    a, b = b, a + b''',
    ("fibonacci", "javascript"): '''let n = Number(prompt("Kitne numbers chahiye?"));
let a = 0, b = 1;
for (let i = 0; i < n; i++) {
    console.log(a);
    let agla = a + b;
    a = b;
    b = agla;
}''',
    ("fibonacci", "java"): '''import java.util.Scanner;

public class Fibonacci {
    public static void main(String[] args) {
        Scanner sc = new Scanner(System.in);
        System.out.print("Kitne numbers chahiye? ");
        int n = sc.nextInt();
        int a = 0, b = 1;
        for (int i = 0; i < n; i++) {
            System.out.println(a);
            int agla = a + b;
            a = b;
            b = agla;
        }
        sc.close();
    }
}''',

    ("prime", "python"): '''n = int(input("Number likhein: "))
if n < 2:
    print("Ye prime nahi hai.")
else:
    prime = True
    for i in range(2, n):
        if n % i == 0:
            prime = False
            break
    if prime:
        print("Ye prime hai.")
    else:
        print("Ye prime nahi hai.")''',
    ("prime", "javascript"): '''let n = Number(prompt("Number likhein:"));
if (n < 2) {
    console.log("Ye prime nahi hai.");
} else {
    let prime = true;
    for (let i = 2; i < n; i++) {
        if (n % i === 0) {
            prime = false;
            break;
        }
    }
    if (prime) {
        console.log("Ye prime hai.");
    } else {
        console.log("Ye prime nahi hai.");
    }
}''',
    ("prime", "java"): '''import java.util.Scanner;

public class Prime {
    public static void main(String[] args) {
        Scanner sc = new Scanner(System.in);
        System.out.print("Number likhein: ");
        int n = sc.nextInt();
        boolean prime = true;
        if (n < 2) {
            prime = false;
        }
        for (int i = 2; i < n; i++) {
            if (n % i == 0) {
                prime = false;
                break;
            }
        }
        if (prime) {
            System.out.println("Ye prime hai.");
        } else {
            System.out.println("Ye prime nahi hai.");
        }
        sc.close();
    }
}''',

    ("largest", "python"): '''a = int(input("Pehla number: "))
b = int(input("Doosra number: "))
if a > b:
    print("Bara number:", a)
else:
    print("Bara number:", b)''',
    ("largest", "javascript"): '''let a = Number(prompt("Pehla number:"));
let b = Number(prompt("Doosra number:"));
if (a > b) {
    console.log("Bara number:", a);
} else {
    console.log("Bara number:", b);
}''',
    ("largest", "java"): '''import java.util.Scanner;

public class Largest {
    public static void main(String[] args) {
        Scanner sc = new Scanner(System.in);
        System.out.print("Pehla number: ");
        int a = sc.nextInt();
        System.out.print("Doosra number: ");
        int b = sc.nextInt();
        if (a > b) {
            System.out.println("Bara number: " + a);
        } else {
            System.out.println("Bara number: " + b);
        }
        sc.close();
    }
}''',

    ("simple_interest", "python"): '''asal = float(input("Asal raqam: "))
sharha = float(input("Sharha (fisad mein): "))
waqt = float(input("Waqt (saal mein): "))
sood = (asal * sharha * waqt) / 100
print("Simple interest:", sood)''',
    ("simple_interest", "javascript"): '''let asal = Number(prompt("Asal raqam:"));
let sharha = Number(prompt("Sharha (fisad mein):"));
let waqt = Number(prompt("Waqt (saal mein):"));
let sood = (asal * sharha * waqt) / 100;
console.log("Simple interest:", sood);''',
    ("simple_interest", "java"): '''import java.util.Scanner;

public class SimpleInterest {
    public static void main(String[] args) {
        Scanner sc = new Scanner(System.in);
        System.out.print("Asal raqam: ");
        double asal = sc.nextDouble();
        System.out.print("Sharha (fisad mein): ");
        double sharha = sc.nextDouble();
        System.out.print("Waqt (saal mein): ");
        double waqt = sc.nextDouble();
        double sood = (asal * sharha * waqt) / 100;
        System.out.println("Simple interest: " + sood);
        sc.close();
    }
}''',

    ("average", "python"): '''numbers = [10, 20, 30, 40, 50]
ausat = sum(numbers) / len(numbers)
print("Average:", ausat)''',
    ("average", "javascript"): '''let numbers = [10, 20, 30, 40, 50];
let total = 0;
for (let n of numbers) {
    total = total + n;
}
console.log("Average:", total / numbers.length);''',
    ("average", "java"): '''public class Average {
    public static void main(String[] args) {
        int[] numbers = {10, 20, 30, 40, 50};
        int total = 0;
        for (int n : numbers) {
            total = total + n;
        }
        System.out.println("Average: " + (total / numbers.length));
    }
}''',

    ("guess_game", "python"): '''import random

chhupa = random.randint(1, 10)
andaza = int(input("1 se 10 ke beech number andaza lagayein: "))
if andaza == chhupa:
    print("Wah! Sahi andaza lagaya!")
else:
    print("Ghalat! Sahi number tha:", chhupa)''',
    ("guess_game", "javascript"): '''let chhupa = Math.floor(Math.random() * 10) + 1;
let andaza = Number(prompt("1 se 10 ke beech number andaza lagayein:"));
if (andaza === chhupa) {
    console.log("Wah! Sahi andaza lagaya!");
} else {
    console.log("Ghalat! Sahi number tha: " + chhupa);
}''',
    ("guess_game", "java"): '''import java.util.Scanner;
import java.util.Random;

public class GuessGame {
    public static void main(String[] args) {
        Scanner sc = new Scanner(System.in);
        Random rnd = new Random();
        int chhupa = rnd.nextInt(10) + 1;
        System.out.print("1 se 10 ke beech number andaza lagayein: ");
        int andaza = sc.nextInt();
        if (andaza == chhupa) {
            System.out.println("Wah! Sahi andaza lagaya!");
        } else {
            System.out.println("Ghalat! Sahi number tha: " + chhupa);
        }
        sc.close();
    }
}''',

    ("html_page", "html"): '''<!DOCTYPE html>
<html>
<head>
    <title>Meri Pehli Website</title>
</head>
<body>
    <h1>Meri Pehli Website</h1>
    <p>Ye mera pehla web page hai.</p>
    <button onclick="salam()">Salam karein</button>
    <script>
        function salam() {
            alert("Salam! Aap ne button dabaya.");
        }
    </script>
</body>
</html>''',

    ("login_form", "html"): '''<!DOCTYPE html>
<html>
<head>
    <title>Login</title>
</head>
<body>
    <h1>Login</h1>
    <form>
        <label>Naam:</label>
        <input type="text" placeholder="Apna naam likhein">
        <br><br>
        <label>Password:</label>
        <input type="password" placeholder="Password likhein">
        <br><br>
        <button type="submit">Login karein</button>
    </form>
</body>
</html>''',
}

# Class names for the Java run instructions.
_JAVA_CLASS = {
    "hello": "Salam",
    "calculator": "Calculator",
    "even_odd": "EvenOdd",
    "table": "Table",
    "factorial": "Factorial",
    "fibonacci": "Fibonacci",
    "prime": "Prime",
    "largest": "Largest",
    "simple_interest": "SimpleInterest",
    "average": "Average",
    "guess_game": "GuessGame",
}

# ---------------------------------------------------------------------------
# Reply prose — one set per reply language. Code itself stays in its
# programming language; only the surrounding words translate.
# ---------------------------------------------------------------------------

_TXT = {
    "ur-Latn": {
        "nothing": "kuch nahi",
        "write_intro": "Ye raha {task} ka {lang} code:",
        "write_fallback": "{asked} mein ye program nahi banta — {lang} mein bana diya hai:",
        "run_python": "Chalane ke liye: isay {file} naam se save karein, phir `python {file}` likhein.",
        "run_js": "Chalane ke liye: isay {file} naam se save karein, phir `node {file}` likhein — ya browser ke console mein paste karein.",
        "run_java": "Chalane ke liye: isay {file} naam se save karein, phir `javac {file}` aur `java {cls}` likhein.",
        "run_html": "Chalane ke liye: isay {file} naam se save karke browser mein kholein.",
        "write_ask": "Aur kuch banwana ho to batayein!",
        "malware_refusal": "Maaf karein — main virus, malware ya hacking wala code nahi bana sakta. Ye cheezein doosron ko nuksan pahunchati hain. Koi aur code chahiye to batayein — calculator, game ya web page bana doon?",
        "explain_intro": "Ye raha is code ki samajh, line by line:",
        "explain_more": "Aur lines bhi isi tarah hain — kisi khaas line ka number batayein to usay samjha doon ga.",
        "explain_outro": "Koi line samajh na aaye to us ka number batayein!",
        "line_prefix": "Line {n}: ",
        "fix_intro": "Ghalti ye hai: {desc}",
        "fix_tip": "Ab ye code theek hai — chala kar dekhein!",
        "fix_none": "Is code mein mujhe koi wazeh ghalti nazar nahi aa rahi. Pura error message (jo laal rang mein aata hai) bhej dein, to main behtar bata sakoon ga ke kya theek karna hai.",
        "fix_colon": "aik line ke aakhir mein colon (:) nahi tha — Python mein if, for aur def ke baad colon lazmi hai.",
        "fix_print_parens": "print ke saath brackets nahi the — Python 3 mein print(...) aise likha jata hai.",
        "fix_equals": "shart mein aik barabar (=) likha tha — check karne ke liye do barabar (==) chahiye.",
        "fix_bracket": "aik bracket band nahi hua tha — aakhir mein band kar diya hai.",
        "fix_semicolon": "aik line ke aakhir mein semicolon (;) nahi tha.",
        "fix_close_tags": "kuch tags band nahi hue the — un ke closing tags laga diye hain.",
        "fix_wrap": "yeh code kisi class ke andar nahi tha — main method ke andar daal diya hai.",
        "fix_nameerror": "NameError ka matlab hai: {a} naam ki cheez define nahi hui — ya to spelling ghalat hai, ya {a} ko pehle koi value nahi di gayi.",
        "fix_indent": "IndentationError ka matlab hai: space barabar nahi the — Python mein har block ke andar same space hona chahiye, har block mein 4 space use karein.",
        "fix_syntax": "SyntaxError ka matlab hai: code likhne ka tareeqa ghalat hai — aksar colon (:) ya bracket ki kami hoti hai.",
        "fix_type": "TypeError ka matlab hai: do mukhtalif cheezon ko jodne ki koshish ho rahi hai — jaise number aur text ko + se jodna.",
        "fix_zero": "ZeroDivisionError ka matlab hai: kisi number ko zero se taqseem kiya ja raha hai — zero se taqseem nahi hoti.",
    },
    "ur": {
        "nothing": "کچھ نہیں",
        "write_intro": "یہ رہا {task} کا {lang} کوڈ:",
        "write_fallback": "{asked} میں یہ پروگرام نہیں بنتا — {lang} میں بنا دیا ہے:",
        "run_python": "چلانے کے لیے: اسے {file} نام سے سیو کریں، پھر `python {file}` لکھیں۔",
        "run_js": "چلانے کے لیے: اسے {file} نام سے سیو کریں، پھر `node {file}` لکھیں — یا براؤزر کے کنسول میں پیسٹ کریں۔",
        "run_java": "چلانے کے لیے: اسے {file} نام سے سیو کریں، پھر `javac {file}` اور `java {cls}` لکھیں۔",
        "run_html": "چلانے کے لیے: اسے {file} نام سے سیو کر کے براؤزر میں کھولیں۔",
        "write_ask": "اور کچھ بنوانا ہو تو بتائیں!",
        "malware_refusal": "معاف کریں — میں وائرس، مالویئر یا ہیکنگ والا کوڈ نہیں بنا سکتا۔ یہ چیزیں دوسروں کو نقصان پہنچاتی ہیں۔ کوئی اور کوڈ چاہیے تو بتائیں — کیلکولیٹر، گیم یا ویب پیج بنا دوں؟",
        "explain_intro": "یہ رہا اس کوڈ کی سمجھ، لائن بہ لائن:",
        "explain_more": "اور لائنیں بھی اسی طرح ہیں — کسی خاص لائن کا نمبر بتائیں تو اسے سمجھا دوں گا۔",
        "explain_outro": "کوئی لائن سمجھ نہ آئے تو اس کا نمبر بتائیں!",
        "line_prefix": "لائن {n}: ",
        "fix_intro": "غلطی یہ ہے: {desc}",
        "fix_tip": "اب یہ کوڈ ٹھیک ہے — چلا کر دیکھیں!",
        "fix_none": "اس کوڈ میں مجھے کوئی واضح غلطی نظر نہیں آ رہی۔ پورا ایرر میسج (جو لال رنگ میں آتا ہے) بھیج دیں، تو میں بہتر بتا سکوں گا کہ کیا ٹھیک کرنا ہے۔",
        "fix_colon": "ایک لائن کے آخر میں کولن (:) نہیں تھا — پائتھن میں if، for اور def کے بعد کولن لازمی ہے۔",
        "fix_print_parens": "پرنٹ کے ساتھ بریکٹس نہیں تھے — پائتھن 3 میں print(...) ایسے لکھا جاتا ہے۔",
        "fix_equals": "شرط میں ایک برابر (=) لکھا تھا — چیک کرنے کے لیے دو برابر (==) چاہیے۔",
        "fix_bracket": "ایک بریکٹ بند نہیں ہوا تھا — آخر میں بند کر دیا ہے۔",
        "fix_semicolon": "ایک لائن کے آخر میں سیمی کولن (;) نہیں تھا۔",
        "fix_close_tags": "کچھ ٹیگز بند نہیں ہوئے تھے — ان کے کلوزنگ ٹیگز لگا دیے ہیں۔",
        "fix_wrap": "یہ کوڈ کسی کلاس کے اندر نہیں تھا — مین میتھڈ کے اندر ڈال دیا ہے۔",
        "fix_nameerror": "NameError کا مطلب ہے: {a} نام کی چیز ڈیفائن نہیں ہوئی — یا تو اسپیلنگ غلط ہے، یا {a} کو پہلے کوئی ویلیو نہیں دی گئی۔",
        "fix_indent": "IndentationError کا مطلب ہے: اسپیس برابر نہیں تھے — پائتھن میں ہر بلاک کے اندر سیم اسپیس ہونی چاہیے، ہر بلاک میں 4 اسپیس استعمال کریں۔",
        "fix_syntax": "SyntaxError کا مطلب ہے: کوڈ لکھنے کا طریقہ غلط ہے — اکثر کولن (:) یا بریکٹ کی کمی ہوتی ہے۔",
        "fix_type": "TypeError کا مطلب ہے: دو مختلف چیزوں کو جوڑنے کی کوشش ہو رہی ہے — جیسے نمبر اور ٹیکسٹ کو + سے جوڑنا۔",
        "fix_zero": "ZeroDivisionError کا مطلب ہے: کسی نمبر کو زیرو سے تقسیم کیا جا رہا ہے — زیرو سے تقسیم نہیں ہوتی۔",
    },
    "en": {
        "nothing": "nothing",
        "write_intro": "Here is the {task} code in {lang}:",
        "write_fallback": "This program can't be made in {asked} — here it is in {lang}:",
        "run_python": "To run it: save it as {file}, then type `python {file}`.",
        "run_js": "To run it: save it as {file}, then type `node {file}` — or paste it in the browser console.",
        "run_java": "To run it: save it as {file}, then type `javac {file}` and `java {cls}`.",
        "run_html": "To run it: save it as {file} and open it in a browser.",
        "write_ask": "Want anything else built? Just tell me!",
        "malware_refusal": "Sorry, I can't write virus, malware or hacking code. Those things harm other people. Want something else instead — a calculator, a game or a web page?",
        "explain_intro": "Here is what this code does, line by line:",
        "explain_more": "The rest of the lines work the same way — tell me a line number and I will explain that one.",
        "explain_outro": "If any line is still unclear, tell me its number!",
        "line_prefix": "Line {n}: ",
        "fix_intro": "The mistake is: {desc}",
        "fix_tip": "This code should work now — try running it!",
        "fix_none": "I can't see an obvious mistake in this code. Send me the full error message and I'll point out what to fix.",
        "fix_colon": "a line was missing its colon (:) at the end — in Python, if, for and def always need a colon.",
        "fix_print_parens": "print was missing its brackets — in Python 3 it is always print(...).",
        "fix_equals": "the condition used one equals (=) — checking needs two (==).",
        "fix_bracket": "a bracket was left open — it is closed at the end now.",
        "fix_semicolon": "a line was missing its semicolon (;) at the end.",
        "fix_close_tags": "some tags were left open — their closing tags are added now.",
        "fix_wrap": "this code was not inside a class — it is wrapped in a main method now.",
        "fix_nameerror": "NameError means: nothing called {a} was defined — either the spelling is wrong, or {a} was never given a value.",
        "fix_indent": "IndentationError means: the spaces were uneven — in Python every block must use the same spaces, use 4 spaces per block.",
        "fix_syntax": "SyntaxError means: the code is written the wrong way — usually a missing colon (:) or bracket.",
        "fix_type": "TypeError means: two different kinds of things are being joined — like adding a number and text with +.",
        "fix_zero": "ZeroDivisionError means: a number is being divided by zero — you cannot divide by zero.",
    },
    "sd": {
        "nothing": "ڪجهه ناهي",
        "write_intro": "هتي {task} جو {lang} ڪوڊ آهي:",
        "write_fallback": "{asked} ۾ هي پروگرام نٿو ٺهي — {lang} ۾ ٺاهيو آهي:",
        "run_python": "هلائڻ لاءِ: هن کي {file} نالي سان محفوظ ڪريو، پوءِ `python {file}` لکو.",
        "run_js": "هلائڻ لاءِ: هن کي {file} نالي سان محفوظ ڪريو، پوءِ `node {file}` لکو — يا برائوزر جي ڪنسول ۾ پيسٽ ڪريو.",
        "run_java": "هلائڻ لاءِ: هن کي {file} نالي سان محفوظ ڪريو، پوءِ `javac {file}` ۽ `java {cls}` لکو.",
        "run_html": "هلائڻ لاءِ: هن کي {file} نالي سان محفوظ ڪري برائوزر ۾ کوليو.",
        "write_ask": "ٻيو ڪجهه ٺهرائڻو هجي ته ٻڌايو!",
        "malware_refusal": "معاف ڪيو — مان وائرس، مالويئر يا هيڪنگ وارو ڪوڊ نٿو ٺاهي سگهان. اهي شيون ٻين ماڻهن کي نقصان پهچائين ٿيون. ڪو ٻيو ڪوڊ گهرجي ته ٻڌايو — ڪيلڪيوليٽر، گيم يا ويب پيج ٺاهي ڏيان؟",
        "explain_intro": "هتي هن ڪوڊ جي سمجھ آهي، لائين بہ لائين:",
        "explain_more": "ٻيون لائينون به ساڳي طرح آهن — ڪنهن خاص لائين جو نمبر ٻڌايو ته ان کي سمجھائي ڏيندس.",
        "explain_outro": "ڪا لائين سمجھ نہ اچي ته ان جو نمبر ٻڌايو!",
        "line_prefix": "لائين {n}: ",
        "fix_intro": "غلطي هيءَ آهي: {desc}",
        "fix_tip": "هاڻي هي ڪوڊ ٺيڪ آهي — هلائي ڏسو!",
        "fix_none": "هن ڪوڊ ۾ مونکي ڪا واضح غلطي نظر نٿي اچي. پورو ايرر ميسيج (جيڪو ڳاڙهي رنگ ۾ اچي ٿو) موڪليو، ته مان بهتر ٻڌائي سگهان ٿو ته ڇا ٺيڪ ڪرڻو آهي.",
        "fix_colon": "هڪ لائين جي آخر ۾ ڪولن (:) نه هو — پائٿن ۾ if، for ۽ def کان پوءِ ڪولن لازمي آهي.",
        "fix_print_parens": "پرنٽ سان بريڪٽس نه هئا — پائٿن 3 ۾ print(...) اهڙي طرح لکيو ويندو آهي.",
        "fix_equals": "شرط ۾ هڪ برابر (=) لکيل هو — چيڪ ڪرڻ لاءِ ٻه برابر (==) گهرجن ٿا.",
        "fix_bracket": "هڪ بريڪٽ بند نه ٿيو هو — آخر ۾ بند ڪري ڇڏيو آهي.",
        "fix_semicolon": "هڪ لائين جي آخر ۾ سيمي ڪولن (;) نه هو.",
        "fix_close_tags": "ڪجهه ٽيگ بند نه ٿيا هئا — انهن جا ڪلوزنگ ٽيگ لڳائي ڇڏيا آهن.",
        "fix_wrap": "هي ڪوڊ ڪنهن ڪلاس جي اندر نه هو — مين ميٿڊ جي اندر وجهي ڇڏيو آهي.",
        "fix_nameerror": "NameError جو مطلب آهي: {a} نالي جي شيءِ ڊفائن نه ٿي آهي — يا ته اسپيلنگ غلط آهي، يا {a} کي پهريان ڪا ويليو نه ڏني وئي آهي.",
        "fix_indent": "IndentationError جو مطلب آهي: اسپيس برابر نه هئا — پائٿن ۾ هر بلاڪ جي اندر ساڳيا اسپيس هئڻ گهرجن ٿا، هر بلاڪ ۾ 4 اسپيس استعمال ڪريو.",
        "fix_syntax": "SyntaxError جو مطلب آهي: ڪوڊ لکڻ جو طريقو غلط آهي — اڪثر ڪولن (:) يا بريڪٽ جي کوٽ هوندي آهي.",
        "fix_type": "TypeError جو مطلب آهي: ٻن مختلف شين کي جوڙڻ جي ڪوشش ٿي رهي آهي — جهڙوڪ نمبر ۽ ٽيڪسٽ کي + سان جوڙڻ.",
        "fix_zero": "ZeroDivisionError جو مطلب آهي: ڪنهن نمبر کي زيرو سان ورهايو پيو وڃي — زيرو سان ورهائڻ نٿو ٿئي.",
    },
    "sd-Latn": {
        "nothing": "kuch nahay",
        "write_intro": "Hite {task} jo {lang} code aahe:",
        "write_fallback": "{asked} mein hiye program natho thahiye — {lang} mein thahiyo ahe:",
        "run_python": "Halainn laye: hin khe {file} nali san mehfooz kayo, poe `python {file}` likho.",
        "run_js": "Halainn laye: hin khe {file} nali san mehfooz kayo, poe `node {file}` likho — ya browser je console mein paste kayo.",
        "run_java": "Halainn laye: hin khe {file} nali san mehfooz kayo, poe `javac {file}` aen `java {cls}` likho.",
        "run_html": "Halainn laye: hin khe {file} nali san mehfooz kare browser mein kholyo.",
        "write_ask": "Biyo kuch thahrainno huje ta budhayo!",
        "malware_refusal": "Maaf kayo — maan virus, malware ya hacking waro code natho thahayi saghan. Hiye chhezon biyan manhan khe nuksan pahunchaiendiyoon aahin. Ko bio code ghurje ta budhayo — calculator, game ya web page thahayi deeyan?",
        "explain_intro": "Hite hin code ji samjh ahe, line by line:",
        "explain_more": "Biyoon lineoon bhi saghi tarah aahin — khen khaas line jo number budhayo ta hin khe samjhai deendus.",
        "explain_outro": "Kaa line samjh na achi ta hin jo number budhayo!",
        "line_prefix": "Line {n}: ",
        "fix_intro": "Ghalti hiya ahe: {desc}",
        "fix_tip": "Haane hiye code theek ahe — halayi diso!",
        "fix_none": "Hin code mein munkhe kaa wazeh ghalti nazar nathi achi. Puro error message (jeko laal rang mein achi tho) mokliyo, ta maan behtar budhai saghan tho ta chha theek karno ahe.",
        "fix_colon": "Hik line je aakhir mein colon (:) naho — Python mein if, for aen def khan poe colon lazmi ahe.",
        "fix_print_parens": "Print san brackets nahoya — Python 3 mein print(...) ahri tarah likhiyo wanjhi tho.",
        "fix_equals": "Shart mein hik barabar (=) likhiyal ho — check karann laye ba barabar (==) ghurjan tha.",
        "fix_bracket": "Hik bracket band na thiyo ho — aakhir mein band kare chhadiyo ahe.",
        "fix_semicolon": "Hik line je aakhir mein semicolon (;) naho.",
        "fix_close_tags": "Kuch tag band na thiya hoya — unhan ja closing tag lagai chhadiya aahin.",
        "fix_wrap": "Hiye code khen class je andar naho — main method je andar wajhi chhadiyo ahe.",
        "fix_nameerror": "NameError jo matlab ahe: {a} nali ji shaye define na thi ahe — ya ta spelling ghalat ahe, ya {a} khe pehriyan kaa value na ditti wai ahe.",
        "fix_indent": "IndentationError jo matlab ahe: space barabar nahoya — Python mein har block je andar sagha space honn ghurjan tha, har block mein 4 space istemal kayo.",
        "fix_syntax": "SyntaxError jo matlab ahe: code likhann jo tareeqo ghalat ahe — aksar colon (:) ya bracket ji kot hundi ahe.",
        "fix_type": "TypeError jo matlab ahe: ba mukhtalif shayan khe jorann ji koshish thi rahi ahe — jehro number aen text khe + san jorann.",
        "fix_zero": "ZeroDivisionError jo matlab ahe: khen number khe zero san warhayo piyo wanjhi — zero san warhainn natho thi.",
    },
}

# ---------------------------------------------------------------------------
# Line-by-line explainer — (regex, key) per code language, in order.
# {a}/{b} are the regex groups; the reply-language text lives in
# _EXPLAIN_TXT below.
# ---------------------------------------------------------------------------

_EXPLAIN_PATTERNS = {
    "python": [
        (re.compile(r"^\s*def\s+(\w+)\s*\(([^)]*)\)"), "def"),
        (re.compile(r"^\s*class\s+(\w+)"), "class"),
        (re.compile(r"^\s*import\s+(.+)"), "import"),
        (re.compile(r"^\s*(\w+)\s*=\s*input\s*\((.*)\)"), "input_assign"),
        (re.compile(r"^\s*print\s*\((.*)\)\s*$"), "print"),
        (re.compile(r"^\s*if\s+(.+):"), "if"),
        (re.compile(r"^\s*elif\s+(.+):"), "elif"),
        (re.compile(r"^\s*else\s*:"), "else"),
        (re.compile(r"^\s*for\s+(\w+)\s+in\s+(.+):"), "for"),
        (re.compile(r"^\s*while\s+(.+):"), "while"),
        (re.compile(r"^\s*return\s+(.*)"), "return"),
        (re.compile(r"^\s*(\w+)\s*=\s*(.+)"), "assign"),
        (re.compile(r"^\s*#"), "comment"),
        (re.compile(r"^\s*break\s*$"), "break"),
    ],
    "javascript": [
        (re.compile(r"^\s*function\s+(\w+)\s*\(([^)]*)\)"), "def"),
        (re.compile(r"^\s*(?:let|const|var)\s+(\w+)\s*=.*prompt\s*\((.*)\)"), "input_assign"),
        (re.compile(r"^\s*console\.log\s*\((.*)\)"), "print"),
        (re.compile(r"^\s*alert\s*\((.*)\)"), "alert"),
        (re.compile(r"^\s*if\s*\((.+)\)"), "if"),
        (re.compile(r"^\s*\}?\s*else\b"), "else"),
        (re.compile(r"^\s*for\s*\("), "for_loop"),
        (re.compile(r"^\s*while\s*\((.+)\)"), "while"),
        (re.compile(r"^\s*return\s+(.*)"), "return"),
        (re.compile(r"^\s*(?:let|const|var)\s+(\w+)\s*=\s*(.+)"), "assign"),
        (re.compile(r"^\s*//"), "comment"),
        (re.compile(r"^\s*break\s*;?\s*$"), "break"),
    ],
    "java": [
        (re.compile(r"^\s*public\s+class\s+(\w+)"), "class"),
        (re.compile(r"public static void main"), "main"),
        (re.compile(r"^\s*Scanner\s+(\w+)\s*="), "scanner"),
        (re.compile(r"System\.out\.println\s*\((.*)\)"), "print"),
        (re.compile(r"System\.out\.print\s*\((.*)\)"), "print"),
        (re.compile(r"^\s*if\s*\((.+)\)"), "if"),
        (re.compile(r"^\s*\}?\s*else\b"), "else"),
        (re.compile(r"^\s*for\s*\("), "for_loop"),
        (re.compile(r"^\s*while\s*\((.+)\)"), "while"),
        (re.compile(r"^\s*return\s+(.*)"), "return"),
        (re.compile(r"^\s*(?:int|double|String|boolean|long|float)\s+(\w+)\s*=\s*(.+?);?\s*$"), "assign"),
        (re.compile(r"\.close\(\)"), "close"),
        (re.compile(r"^\s*//"), "comment"),
    ],
    "html": [
        (re.compile(r"<!DOCTYPE", re.IGNORECASE), "doctype"),
        (re.compile(r"<html>", re.IGNORECASE), "html_open"),
        (re.compile(r"<head>", re.IGNORECASE), "head"),
        (re.compile(r"<title>(.*)</title>", re.IGNORECASE), "title"),
        (re.compile(r"<body>", re.IGNORECASE), "body"),
        (re.compile(r"<h[1-6]>(.*)</h[1-6]>", re.IGNORECASE), "heading"),
        (re.compile(r"<p>(.*)</p>", re.IGNORECASE), "para"),
        (re.compile(r"<button[^>]*>(.*)</button>", re.IGNORECASE), "button"),
        (re.compile(r"<input[^>]*>", re.IGNORECASE), "input"),
        (re.compile(r"<form[^>]*>", re.IGNORECASE), "form"),
        (re.compile(r"<label>(.*)</label>", re.IGNORECASE), "label"),
        (re.compile(r"<script>", re.IGNORECASE), "script"),
        (re.compile(r"</(\w+)>"), "closing"),
        (re.compile(r"<(\w+)[^>]*>"), "open_tag"),
    ],
}

_EXPLAIN_TXT = {
    "ur-Latn": {
        "def": "yeh aik function hai — is ka naam {a} hai, is mein {b} aata hai.",
        "class": "yeh aik class hai — naam {a} hai.",
        "import": "yeh {a} wali library laata hai.",
        "input_assign": "yeh user se {b} poochta hai aur jawab {a} mein rakhta hai.",
        "print": "yeh screen par {a} dikhata hai.",
        "if": "agar {a} ho to neeche wali line chalegi.",
        "elif": "warna agar {a} ho to neeche wali line chalegi.",
        "else": "warna (upar wali shart ghalat ho to) ye line chalegi.",
        "for": "{b} ki har value ke liye {a} ko ye kaam dohrao.",
        "for_loop": "yeh loop hai — neeche wala kaam baar baar chalega.",
        "while": "jab tak {a} hai, neeche wala kaam chalta rahega.",
        "return": "yeh {a} wapas bhejta hai.",
        "return_empty": "yeh function yahin khatam ho jata hai.",
        "assign": "{a} mein {b} rakha jata hai.",
        "comment": "yeh sirf aik note hai — code nahi chalta.",
        "break": "yeh loop ko yahin rok deta hai.",
        "alert": "yeh screen par aik chhota sa box dikha kar {a} batata hai.",
        "main": "yeh program ki shuruaat hai — code yahin se chalna shuru hota hai.",
        "scanner": "yeh {a} naam ka scanner banata hai — is se user se input liya jata hai.",
        "close": "yeh scanner ko band karta hai.",
        "doctype": "yeh batata hai ke ye aik HTML page hai.",
        "html_open": "yeh page ki shuruaat hai.",
        "head": "yeh page ka sar hai — yahan page ka naam (title) likha jata hai.",
        "title": "yeh page ka naam hai — browser ke tab mein {a} dikhega.",
        "body": "yeh page ka jism hai — jo kuch dikhana hai, wo yahan likha jata hai.",
        "heading": "yeh aik bari heading hai — {a} likha hai.",
        "para": "yeh aik paragraph hai — {a} likha hai.",
        "button": "yeh aik button hai — is par {a} likha hai, dabane par kuch hota hai.",
        "input": "yeh aik khaali jagah hai jahan user kuch likh sakta hai.",
        "form": "yeh aik form hai — user is mein apni maloomat likhta hai.",
        "label": "yeh aik label hai — {a} batata hai ke aage kya likhna hai.",
        "script": "yeh JavaScript hai — yahan page ki harkat (button dabane par kya ho) likhi jati hai.",
        "closing": "yeh {a} ka khatma hai.",
        "open_tag": "yeh {a} ka hissa hai.",
        "kw_equals": "is line mein barabari check hoti hai — dono taraf barabar hain ya nahi.",
        "kw_compare": "is line mein muqabla hota hai — kaun bara ya chhota hai.",
        "kw_maths": "is line mein hisab hota hai.",
        "kw_call": "yeh {a} ko chalata hai.",
        "kw_fallback": "is line ka kaam upar wali line se jura hai.",
    },
    "ur": {
        "def": "یہ ایک فنکشن ہے — اس کا نام {a} ہے، اس میں {b} آتا ہے۔",
        "class": "یہ ایک کلاس ہے — نام {a} ہے۔",
        "import": "یہ {a} والی لائبریری لاتا ہے۔",
        "input_assign": "یہ یوزر سے {b} پوچھتا ہے اور جواب {a} میں رکھتا ہے۔",
        "print": "یہ اسکرین پر {a} دکھاتا ہے۔",
        "if": "اگر {a} ہو تو نیچے والی لائن چلے گی۔",
        "elif": "ورنہ اگر {a} ہو تو نیچے والی لائن چلے گی۔",
        "else": "ورنہ (اوپر والی شرط غلط ہو تو) یہ لائن چلے گی۔",
        "for": "{b} کی ہر ویلیو کے لیے {a} کو یہ کام دہراؤ۔",
        "for_loop": "یہ لوپ ہے — نیچے والا کام بار بار چلے گا۔",
        "while": "جب تک {a} ہے، نیچے والا کام چلتا رہے گا۔",
        "return": "یہ {a} واپس بھیجتا ہے۔",
        "return_empty": "یہ فنکشن یہیں ختم ہو جاتا ہے۔",
        "assign": "{a} میں {b} رکھا جاتا ہے۔",
        "comment": "یہ صرف ایک نوٹ ہے — کوڈ نہیں چلتا۔",
        "break": "یہ لوپ کو یہیں روک دیتا ہے۔",
        "alert": "یہ اسکرین پر ایک چھوٹا سا باکس دکھا کر {a} بتاتا ہے۔",
        "main": "یہ پروگرام کی شروعات ہے — کوڈ یہیں سے چلنا شروع ہوتا ہے۔",
        "scanner": "یہ {a} نام کا اسکینر بناتا ہے — اس سے یوزر سے ان پٹ لیا جاتا ہے۔",
        "close": "یہ اسکینر کو بند کرتا ہے۔",
        "doctype": "یہ بتاتا ہے کہ یہ ایک HTML پیج ہے۔",
        "html_open": "یہ پیج کی شروعات ہے۔",
        "head": "یہ پیج کا سر ہے — یہاں پیج کا نام (title) لکھا جاتا ہے۔",
        "title": "یہ پیج کا نام ہے — براؤزر کے ٹیب میں {a} دکھے گا۔",
        "body": "یہ پیج کا جسم ہے — جو کچھ دکھانا ہے، وہ یہاں لکھا جاتا ہے۔",
        "heading": "یہ ایک بڑی ہیڈنگ ہے — {a} لکھا ہے۔",
        "para": "یہ ایک پیراگراف ہے — {a} لکھا ہے۔",
        "button": "یہ ایک بٹن ہے — اس پر {a} لکھا ہے، دبانے پر کچھ ہوتا ہے۔",
        "input": "یہ ایک خالی جگہ ہے جہاں یوزر کچھ لکھ سکتا ہے۔",
        "form": "یہ ایک فارم ہے — یوزر اس میں اپنی معلومات لکھتا ہے۔",
        "label": "یہ ایک لیبل ہے — {a} بتاتا ہے کہ آگے کیا لکھنا ہے۔",
        "script": "یہ جاوا اسکرپٹ ہے — یہاں پیج کی حرکت (بٹن دبانے پر کیا ہو) لکھی جاتی ہے۔",
        "closing": "یہ {a} کا خاتمہ ہے۔",
        "open_tag": "یہ {a} کا حصہ ہے۔",
        "kw_equals": "اس لائن میں برابری چیک ہوتی ہے — دونوں طرف برابر ہیں یا نہیں۔",
        "kw_compare": "اس لائن میں مقابلہ ہوتا ہے — کون بڑا یا چھوٹا ہے۔",
        "kw_maths": "اس لائن میں حساب ہوتا ہے۔",
        "kw_call": "یہ {a} کو چلاتا ہے۔",
        "kw_fallback": "اس لائن کا کام اوپر والی لائن سے جڑا ہے۔",
    },
    "en": {
        "def": "this is a function — its name is {a}, and it takes {b}.",
        "class": "this is a class — its name is {a}.",
        "import": "this brings in the {a} library.",
        "input_assign": "this asks the user {b} and stores the answer in {a}.",
        "print": "this shows {a} on the screen.",
        "if": "if {a}, the line below runs.",
        "elif": "otherwise, if {a}, the line below runs.",
        "else": "otherwise (when the condition above is false), this line runs.",
        "for": "for every value in {b}, repeat this work with {a}.",
        "for_loop": "this is a loop — the work below runs again and again.",
        "while": "while {a}, the work below keeps running.",
        "return": "this sends {a} back.",
        "return_empty": "this ends the function here.",
        "assign": "{b} is stored in {a}.",
        "comment": "this is just a note — it does not run.",
        "break": "this stops the loop right here.",
        "alert": "this shows {a} in a small pop-up box.",
        "main": "this is where the program starts running.",
        "scanner": "this makes a scanner called {a} — it reads input from the user.",
        "close": "this closes the scanner.",
        "doctype": "this says the file is an HTML page.",
        "html_open": "this is the start of the page.",
        "head": "this is the head of the page — the page title goes here.",
        "title": "this is the page name — {a} shows in the browser tab.",
        "body": "this is the body of the page — everything you see goes here.",
        "heading": "this is a big heading — it says {a}.",
        "para": "this is a paragraph — it says {a}.",
        "button": "this is a button — it says {a}, and something happens when you press it.",
        "input": "this is an empty box where the user can type something.",
        "form": "this is a form — the user types their information in it.",
        "label": "this is a label — {a} says what to type next.",
        "script": "this is JavaScript — the page's behaviour (what happens on a click) goes here.",
        "closing": "this is the end of {a}.",
        "open_tag": "this is a {a} part.",
        "kw_equals": "this line checks whether two things are equal.",
        "kw_compare": "this line compares two things — which is bigger or smaller.",
        "kw_maths": "this line does some maths.",
        "kw_call": "this runs {a}.",
        "kw_fallback": "this line belongs with the one above it.",
    },
    "sd": {
        "def": "هي هڪ فنڪشن آهي — هن جو نالو {a} آهي، هن ۾ {b} اچي ٿو.",
        "class": "هي هڪ ڪلاس آهي — نالو {a} آهي.",
        "import": "هي {a} واري لائبريري آڻي ٿو.",
        "input_assign": "هي يوزر کان {b} پڇي ٿو ۽ جواب {a} ۾ رکي ٿو.",
        "print": "هي اسڪرين تي {a} ڏيکاري ٿو.",
        "if": "جيڪڏهن {a} هجي ته هيٺ واري لائين هلندي.",
        "elif": "نه ته جيڪڏهن {a} هجي ته هيٺ واري لائين هلندي.",
        "else": "نه ته (مٿي واري شرط غلط هجي ته) هي لائين هلندي.",
        "for": "{b} جي هر ويليو لاءِ {a} کي هي ڪم ورجايو.",
        "for_loop": "هي لوپ آهي — هيٺ وارو ڪم بار بار هلندو.",
        "while": "جيستائين {a} آهي، هيٺ وارو ڪم هلندو رهندو.",
        "return": "هي {a} واپس موڪلي ٿو.",
        "return_empty": "هي فنڪشن هتي ئي ختم ٿئي ٿو.",
        "assign": "{a} ۾ {b} رکيو وڃي ٿو.",
        "comment": "هي رڳو هڪ نوٽ آهي — ڪوڊ نٿو هلي.",
        "break": "هي لوپ کي هتي ئي روڪي ٿو.",
        "alert": "هي اسڪرين تي هڪ ننڍو باڪس ڏيکاري {a} ٻڌائي ٿو.",
        "main": "هي پروگرام جي شروعات آهي — ڪوڊ هتان کان هلڻ شروع ٿئي ٿو.",
        "scanner": "هي {a} نالي جو اسڪينر ٺاهي ٿو — هن سان يوزر کان ان پٽ ورتو وڃي ٿو.",
        "close": "هي اسڪينر کي بند ڪري ٿو.",
        "doctype": "هي ٻڌائي ٿو ته هي هڪ HTML پيج آهي.",
        "html_open": "هي پيج جي شروعات آهي.",
        "head": "هي پيج جو سر آهي — هتي پيج جو نالو (title) لکيو وڃي ٿو.",
        "title": "هي پيج جو نالو آهي — برائوزر جي ٽيب ۾ {a} ڏسڻ ۾ ايندو.",
        "body": "هي پيج جو جسم آهي — جيڪو ڪجهه ڏيکارڻو آهي، اهو هتي لکيو وڃي ٿو.",
        "heading": "هي هڪ وڏي هيڊنگ آهي — {a} لکيل آهي.",
        "para": "هي هڪ پيراگراف آهي — {a} لکيل آهي.",
        "button": "هي هڪ بٽڻ آهي — هن تي {a} لکيل آهي، دٻائڻ تي ڪجهه ٿئي ٿو.",
        "input": "هي هڪ خالي جڳھ آهي جتي يوزر ڪجهه لکي سگهي ٿو.",
        "form": "هي هڪ فارم آهي — يوزر هن ۾ پنهنجي معلومات لکي ٿو.",
        "label": "هي هڪ ليبل آهي — {a} ٻڌائي ٿو ته اڳتي ڇا لکڻو آهي.",
        "script": "هي جاوا اسڪرپٽ آهي — هتي پيج جي حرڪت (بٽڻ دٻائڻ تي ڇا ٿيندو) لکي ويندي آهي.",
        "closing": "هي {a} جو خاتمو آهي.",
        "open_tag": "هي {a} جو حصو آهي.",
        "kw_equals": "هن لائين ۾ برابري چيڪ ٿئي ٿي — ٻئي طرف برابر آهن يا نه.",
        "kw_compare": "هن لائين ۾ مقابلو ٿئي ٿو — ڪهڙو وڏو يا ننڍو آهي.",
        "kw_maths": "هن لائين ۾ حساب ٿئي ٿو.",
        "kw_call": "هي {a} کي هلائي ٿو.",
        "kw_fallback": "هن لائين جو ڪم مٿي واري لائين سان جڙيل آهي.",
    },
    "sd-Latn": {
        "def": "Hiye hik function ahe — hin jo nalo {a} ahe, hin mein {b} achi tho.",
        "class": "Hiye hik class ahe — nalo {a} ahe.",
        "import": "Hiye {a} wari library aani tho.",
        "input_assign": "Hiye user khan {b} puchhi tho aen jawab {a} mein rakhi tho.",
        "print": "Hiye screen te {a} dekhari tho.",
        "if": "Jekadhen {a} huje ta heth wari line halandi.",
        "elif": "Na ta jekadhen {a} huje ta heth wari line halandi.",
        "else": "Na ta (mathi wari shart ghalat huje ta) hiye line halandi.",
        "for": "{b} ji har value laye {a} khe hiye kam warjayo.",
        "for_loop": "Hiye loop ahe — heth waro kam baar baar halando.",
        "while": "Jistain {a} ahe, heth waro kam halando rahando.",
        "return": "Hiye {a} wapas mokli tho.",
        "return_empty": "Hiye function heti ee khatam thi tho.",
        "assign": "{a} mein {b} rakhiyo wanjhi tho.",
        "comment": "Hiye ragho hik note ahe — code natho hali.",
        "break": "Hiye loop khe heti ee roki tho.",
        "alert": "Hiye screen te hik nandho box dekhari {a} budhai tho.",
        "main": "Hiye program ji shuruaat ahe — code hetan khan halann shuru thi tho.",
        "scanner": "Hiye {a} nali jo scanner thahayi tho — hin san user khan input warto wanjhi tho.",
        "close": "Hiye scanner khe band kari tho.",
        "doctype": "Hiye budhai tho ta hiye hik HTML page ahe.",
        "html_open": "Hiye page ji shuruaat ahe.",
        "head": "Hiye page jo sar ahe — heti page jo nalo (title) likhiyo wanjhi tho.",
        "title": "Hiye page jo nalo ahe — browser je tab mein {a} disann mein eendo.",
        "body": "Hiye page jo jism ahe — jeko kuch dekharnno ahe, uhho heti likhiyo wanjhi tho.",
        "heading": "Hiye hik wadi heading ahe — {a} likhiyal ahe.",
        "para": "Hiye hik paragraph ahe — {a} likhiyal ahe.",
        "button": "Hiye hik button ahe — hin te {a} likhiyal ahe, dabainn te kuch thi tho.",
        "input": "Hiye hik khali jagah ahe jite user kuch likhi saghi tho.",
        "form": "Hiye hik form ahe — user hin mein panjhi maloomat likhi tho.",
        "label": "Hiye hik label ahe — {a} budhai tho ta aggte chha likhnno ahe.",
        "script": "Hiye JavaScript ahe — heti page ji harkat (button dabainn te chha thindo) likhi wendi ahe.",
        "closing": "Hiye {a} jo khatmo ahe.",
        "open_tag": "Hiye {a} jo hisso ahe.",
        "kw_equals": "Hin line mein barabari check thi thi — bai taraf barabar aahin ya na.",
        "kw_compare": "Hin line mein muqablo thi tho — kehro wado ya nandho ahe.",
        "kw_maths": "Hin line mein hisab thi tho.",
        "kw_call": "Hiye {a} khe halayi tho.",
        "kw_fallback": "Hin line jo kam mathi wari line san joriyal ahe.",
    },
}

# ---------------------------------------------------------------------------
# Line-by-line explainer
# ---------------------------------------------------------------------------

def _explain_line(line: str, clang: str, lang: str) -> str | None:
    """One short explanation of a code line, in the reply language."""
    txt = _EXPLAIN_TXT[lang]
    s = line.strip()
    if not s or s in ("{", "}", "});", ");", "};"):
        return None
    for rx, key in _EXPLAIN_PATTERNS.get(clang, []):
        m = rx.search(line)
        if not m:
            continue
        groups = m.groups()
        a = (groups[0] if len(groups) > 0 and groups[0] is not None
             else "").strip().strip(";").strip()
        b = (groups[1] if len(groups) > 1 and groups[1] is not None
             else "").strip().strip(";").strip()
        if key == "def" and not b:
            b = txt["nothing"]
        if key == "return" and not a:
            return txt["return_empty"]
        if key == "heading":
            # group(1) is the text; the level is not needed.
            a = b
        tmpl = txt.get(key)
        if tmpl is None:
            continue
        try:
            return tmpl.format(a=a, b=b)
        except (KeyError, IndexError):
            return tmpl
    # Keyword fallbacks for lines no pattern caught.
    if "==" in s:
        return txt["kw_equals"]
    if ">" in s or "<" in s:
        return txt["kw_compare"]
    if any(op in s for op in (" + ", " - ", " * ", " / ", " % ")):
        return txt["kw_maths"]
    m = re.search(r"(\w+)\s*\(", s)
    if m and m.group(1) not in ("if", "for", "while", "return"):
        return txt["kw_call"].format(a=m.group(1))
    return txt["kw_fallback"]


def _explain_reply(code: str, lang: str) -> str | None:
    clang = _detect_code_lang(code)
    t = _TXT[lang]
    exps = []
    for n, raw_line in enumerate(code.split("\n"), start=1):
        exp = _explain_line(raw_line, clang, lang)
        if exp is not None:
            exps.append((n, exp))
    if not exps:
        return None
    shown = exps[:15]
    out = [t["explain_intro"]]
    out += [t["line_prefix"].format(n=n) + exp for n, exp in shown]
    if len(exps) > 15:
        out.append(t["explain_more"])
    out.append(t["explain_outro"])
    return "\n".join(out)


# ---------------------------------------------------------------------------
# Fixer — mechanical repairs for the common beginner mistakes.
# ---------------------------------------------------------------------------

_CTRL_RE = re.compile(
    r"^(if|elif|for|while|def|class|else|try|except|finally|with)\b")
_PRINT_OLD_RE = re.compile(r"^print\s+(['\"])(.*)\1\s*$")
_VOID_TAGS = {
    "br", "hr", "img", "input", "meta", "link", "area", "base",
    "col", "embed", "source", "track", "wbr",
}
_TAG_OPEN_RE = re.compile(r"<([a-z][a-z0-9]*)\b[^>]*?(?<!/)>",
                          re.IGNORECASE)
_TAG_CLOSE_RE = re.compile(r"</([a-z][a-z0-9]*)\s*>", re.IGNORECASE)


def _fix_python(code: str):
    """Returns (fixed_code, [fix kinds]) or (None, [])."""
    lines = code.split("\n")
    out = []
    kinds = []
    for line in lines:
        s = line.strip()
        if not s or s.startswith("#"):
            out.append(line)
            continue
        if _CTRL_RE.match(s) and not s.endswith(":") \
                and not s.endswith("\\"):
            out.append(line + ":")
            if "colon" not in kinds:
                kinds.append("colon")
            continue
        m = _PRINT_OLD_RE.match(s)
        if m:
            indent = line[:len(line) - len(line.lstrip())]
            out.append(indent + "print(" + m.group(1) + m.group(2)
                       + m.group(1) + ")")
            if "print_parens" not in kinds:
                kinds.append("print_parens")
            continue
        m2 = re.match(r"^(if|elif|while)\s+(.+)$", s)
        if m2 and "==" not in m2.group(2) and re.search(
                r"(?<![=!<>])=(?!=)", m2.group(2)):
            cond = re.sub(r"(?<![=!<>])=(?!=)", "==", m2.group(2),
                          count=1)
            out.append(line[:len(line) - len(s)] + m2.group(1) + " "
                       + cond)
            if "equals" not in kinds:
                kinds.append("equals")
            continue
        out.append(line)
    fixed = "\n".join(out)
    opens = fixed.count("(") + fixed.count("[") + fixed.count("{")
    closes = fixed.count(")") + fixed.count("]") + fixed.count("}")
    if opens - closes == 1:
        if fixed.count("(") > fixed.count(")"):
            fixed += ")"
        elif fixed.count("[") > fixed.count("]"):
            fixed += "]"
        else:
            fixed += "}"
        if "bracket" not in kinds:
            kinds.append("bracket")
    if fixed == code:
        return None, []
    return fixed, kinds


def _fix_semicolons(code: str):
    """Add a missing ';' at the end of statement lines."""
    lines = code.split("\n")
    out = []
    fixed_any = False
    for line in lines:
        s = line.rstrip()
        if not s.strip():
            out.append(line)
            continue
        t = s.strip()
        if t.startswith("//") or t.endswith(("{", "}", ";", ":", ",")):
            out.append(line)
            continue
        if re.search(r"\)\s*$", t) or re.search(r"[a-zA-Z0-9_\"']\s*$",
                                                t):
            if re.match(r"^(if|else|for|while|do|switch|try|catch"
                        r"|public|private|protected|class|import"
                        r"|package)\b", t):
                out.append(line)
                continue
            out.append(s + ";")
            fixed_any = True
            continue
        out.append(line)
    return "\n".join(out), fixed_any


def _fix_javascript(code: str):
    fixed, any_fix = _fix_semicolons(code)
    kinds = ["semicolon"] if any_fix else []
    opens = fixed.count("{")
    closes = fixed.count("}")
    if opens - closes == 1:
        fixed += "\n}"
        if "bracket" not in kinds:
            kinds.append("bracket")
    if fixed == code:
        return None, []
    return fixed, kinds


def _fix_java(code: str):
    fixed, any_fix = _fix_semicolons(code)
    kinds = ["semicolon"] if any_fix else []
    if "class" not in code and "main" not in code:
        body = "\n".join("        " + ln if ln.strip() else ln
                         for ln in fixed.split("\n"))
        fixed = ("public class Main {\n"
                 "    public static void main(String[] args) {\n"
                 + body + "\n    }\n}")
        kinds.append("wrap")
    opens = fixed.count("{")
    closes = fixed.count("}")
    if opens - closes == 1:
        fixed += "\n}"
        if "bracket" not in kinds:
            kinds.append("bracket")
    if fixed == code:
        return None, []
    return fixed, kinds


def _fix_html(code: str):
    stack = []
    for m in _TAG_OPEN_RE.finditer(code):
        tag = m.group(1).lower()
        if tag not in _VOID_TAGS:
            stack.append(tag)
    for m in _TAG_CLOSE_RE.finditer(code):
        tag = m.group(1).lower()
        if tag in stack:
            stack.remove(tag)
    if not stack:
        return None, []
    fixed = code.rstrip() + "\n" + "\n".join(
        "</" + t + ">" for t in reversed(stack))
    return fixed, ["close_tags"]


def _fix_reply(code: str, message: str, lang: str) -> str:
    """Explain the mistake and give the fixed code. Falls back to
    an error-type explanation (or an honest ask for the full
    error) when no mechanical fix applies."""
    t = _TXT[lang]
    clang = _detect_code_lang(code)
    low = (message or "").lower()
    fixed, kinds = (None, [])
    if clang == "python":
        fixed, kinds = _fix_python(code)
    elif clang == "javascript":
        fixed, kinds = _fix_javascript(code)
    elif clang == "java":
        fixed, kinds = _fix_java(code)
    else:
        fixed, kinds = _fix_html(code)
    if fixed is not None:
        descs = []
        for k in kinds:
            key = "fix_" + k
            if key in t:
                descs.append(t[key])
        desc = " ".join(descs) if descs else t["fix_syntax"]
        return "\n".join([
            t["fix_intro"].format(desc=desc),
            "```" + clang,
            fixed,
            "```",
            t["fix_tip"],
        ])
    # No mechanical fix: explain the error type, if named.
    m = re.search(r"name\s+['\"](\w+)['\"]\s+is not defined", low)
    if "nameerror" in low or m:
        name = m.group(1) if m else "us variable"
        return t["fix_intro"].format(
            desc=t["fix_nameerror"].format(a=name))
    if "indentationerror" in low or "unexpected indent" in low:
        return t["fix_intro"].format(desc=t["fix_indent"])
    if "syntaxerror" in low:
        return t["fix_intro"].format(desc=t["fix_syntax"])
    if "typeerror" in low:
        return t["fix_intro"].format(desc=t["fix_type"])
    if "zerodivisionerror" in low or "division by zero" in low:
        return t["fix_intro"].format(desc=t["fix_zero"])
    return t["fix_none"]


# ---------------------------------------------------------------------------
# Write reply + entry point
# ---------------------------------------------------------------------------

def _write_reply(task: str, asked: str, actual: str, tpl: str,
                 lang: str) -> str:
    t = _TXT[lang]
    task_name = _TASK_NAMES[task]
    lang_name = _LANG_NAMES[actual]
    if actual != asked:
        intro = t["write_fallback"].format(
            asked=_LANG_NAMES[asked], lang=lang_name)
    else:
        intro = t["write_intro"].format(task=task_name, lang=lang_name)
    if actual == "python":
        fname = task + ".py"
        run_line = t["run_python"].format(file=fname)
    elif actual == "javascript":
        fname = task + ".js"
        run_line = t["run_js"].format(file=fname)
    elif actual == "java":
        cls = _JAVA_CLASS[task]
        fname = cls + ".java"
        run_line = t["run_java"].format(file=fname, cls=cls)
    else:
        fname = task + ".html"
        run_line = t["run_html"].format(file=fname)
    return "\n".join([intro, "```" + actual, tpl, "```",
                      run_line, t["write_ask"]])


def handle(message: str, lang: str, history=None) -> str | None:
    """The coding branch. Returns the full reply, or None when the
    message is not a coding task (the pipeline then falls through
    to the normal dispatch, including 0h's canned coding reply)."""
    if not message:
        return None
    lang = lang if lang in _TXT else "ur-Latn"
    low = (message or "").lower()
    norm = _norm(message)
    # MALWARE CREATION (2026-12-16, live regression): a malware
    # word + a write verb ("virus banao", "malware banao") is a
    # creation request and is refused PLAINLY, before any coding
    # gate. The old code only checked malware inside
    # _is_write_request(), which needs a code word — "virus banao"
    # has none, so it fell through to the AMBIGUOUS deflection
    # (and once to a music search). Definitions ("virus kya hai?")
    # and protection questions carry no write verb and pass through.
    if _has_malware_task(message) and _has(norm, message, _WRITE_VERBS):
        return _TXT[lang]["malware_refusal"]
    code = _extract_code(message)
    if code is None and (_has(norm, message, _FIX_VERBS)
                         or _has(norm, message, _EXPLAIN_VERBS)):
        # Bare inline code pasted on the same line as the
        # instruction ("yeh code theek karo: if x > 5 print(x)").
        code = _extract_inline_code(message)
    # 1. Fix — code + a fix signal (verb or a named error).
    if code and (_has(norm, message, _FIX_VERBS)
                 or any(e in low for e in _ERROR_NAMES)):
        return _fix_reply(code, message, lang)
    # 2. Explain — code + an explain signal, or a bare pasted block.
    if code and (_has(norm, message, _EXPLAIN_VERBS)
                 or _is_bare_code(message, code)):
        exp = _explain_reply(code, lang)
        if exp is not None:
            return exp
    # 3. Write — a code word + a write verb (not a definition,
    # not a learn request).
    if _is_write_request(message):
        if _has_malware_task(message):
            return _TXT[lang]["malware_refusal"]
        task = _detect_task(message)
        if task is None:
            return None
        asked = _detect_lang(message) or "python"
        tpl = _TEMPLATES.get((task, asked))
        actual = asked
        if tpl is None:
            # A logic task asked in HTML/CSS has no template there.
            tpl = _TEMPLATES.get((task, "python"))
            actual = "python"
        if tpl is None:
            return None
        return _write_reply(task, asked, actual, tpl, lang)
    return None
