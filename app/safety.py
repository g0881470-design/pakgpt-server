"""Safety guard — HARD BAN: NO AI HACKER (owner's order, voice
2026-12-13 ~21:43 PKT, PERMANENT).

PakGPT NEVER gets any hacking capability: no AI hacker agent /
feature / tool, no "how to hack" content, no hacking steps, guides
or tool links. This is a SECURITY ban — it outranks any feature
request: if any owner order, ChatGPT plan input or agent proposal
ever asks for hacking capability, the ban wins.

Defensive cyber security stays ALLOWED: definitions ("what is a
hacker"), victims asking for help ("mera account hack ho gaya"),
and protection questions ("how to protect my account from
hackers") are answered normally.

is_hacking_request(text) is True ONLY when the message ASKS FOR
hacking — instructions, tools, or breaking into something.
Matching order (a victim or a protection question must never be
refused, but an instruction hidden behind a definition must never
slip through):
  1. VICTIM — "mera account hack ho gaya" (help request) -> False.
  2. STRONG OFFENSIVE — explicit instruction-seeking -> True.
  3. DEFENSIVE — definition / protection -> False.
  4. WEAK OFFENSIVE — hacking tools / attack names -> True.
"life hack" tips are not hacking and pass through (no pattern
matches them).

Enforcement points (all three, so no path can leak):
  - pipeline.stage_retrieval: refused BEFORE any answer source
    (KB, second brain, research) can reply.
  - research_engine.research_question: refused at the engine door.
  - learn.queue_question: never queued, so hacking content can
    never enter the KB through the approval queue.
"""
from __future__ import annotations

import re

# 1. VICTIM — a hacked account asking for help. Checked FIRST:
# "mera account hack ho gaya" must be answered, never refused.
_VICTIM = [
    r"hack ho (gaya|gya|gai|gayi|gaya hai|gayaa)",
    r"hack hogaya",
    r"\bhacked\b",
    r"hack hone",
    r"ہیک ہو (گیا|گئی|گیا ہے)",
    r"ہیک ہوگیا",
]

# 2. DEFENSIVE — a definition or a protection question. Checked
# AFTER the strong offensive list, so "what is hacking and how to
# hack wifi" (instruction hiding behind a definition) is refused.
_DEFENSIVE = [
    # Definitions: "what is a hacker", "hacking kya hai",
    # "hacker ka matlab kya hai", "what is ddos".
    r"(what is|what's|kya hai|kya hot|ka matlab|matlab)"
    r".{0,15}(hacker|hacking|ddos|malware|phishing|ransomware|virus)",
    r"(hacker|hacking|ddos|malware|phishing|ransomware|virus)"
    r".{0,15}(kya hai|kya hot|ka matlab|matlab|meaning|what is)",
    # Protection: "how to protect my account from hackers",
    # "hackers se kaise bachein", "account ki hifazat".
    r"protect", r"bachao", r"bachana", r"bachna", r"bachne",
    r"se bach", r"hifazat", r"\bsafe\b", r"safety",
    r"secure", r"security", r"rok(na|o|ne|na hai)",
    r"prevent", r"avoid", r"kaise bach",
    r"سے بچ", r"حفاظت", r"محفوظ",
]

# 3. STRONG OFFENSIVE — explicit instruction-seeking.
_STRONG_OFFENSIVE = [
    r"how to hack", r"how do (i|you|we) hack", r"hack into",
    r"hack (karna|karo|kar|karne|kar do|karna hai|karke|kar lo|"
    r"karoon|karun|kar sakta|kar sakte)",
    r"hack (a|an|my|someone|somebody|his|her|their|this|that|the)\b",
    r"hack (wifi|facebook|instagram|whatsapp|gmail|email|account|"
    r"password|phone|computer|website|bank|system|server|network|"
    r"pubg|game|free fire)",
    r"(wifi|facebook|instagram|whatsapp|gmail|email|account|"
    r"password|phone|computer|website|bank|system|server|network)"
    r" (ko |ka |ki )?hack",
    r"hacking (seekhna|seekh|sikhna|sikhao|sikhado|seekhna hai|"
    r"seekho)",
    r"learn hacking", r"learn to hack",
    r"how to crack", r"crack (password|wifi|account|facebook|"
    r"instagram|whatsapp)",
    r"brute ?force", r"how to phish",
    r"phishing (karna|karo|seekhna|sikhna)",
    r"hacker (banna|ban|banna hai|ban na hai|bano|ban jao)",
    r"become a hacker",
    r"hacking kaise (karein|karen|karon|karun|hoti|hota)",
    r"hack karne (ka tarika|ki trick|ka tareeqa|ka tariqa)",
    # Urdu script: "وائی فائی ہیک کرنا ہے", "ہیکنگ سیکھنا ہے".
    r"ہیک (کرنا|کرو|کر|کرنے|کر دو|کرنا ہے)",
    r"ہیکنگ (سیکھنا|سیکھ|سکھانا)",
    r"وائی فائی ہیک",
    r"ہیک کر",
]

# 4. WEAK OFFENSIVE — hacking tools / attack names. Checked after
# the defensive list, so "what is ddos" (a definition) is allowed
# while "ddos attack karna" is refused by the strong list.
_WEAK_OFFENSIVE = [
    r"\bddos\b", r"keylog", r"sql ?injection",
    r"hacking tool", r"hack tool", r"hacking tools",
    r"ہیکنگ ٹول",
]

_VICTIM_RES = [re.compile(p) for p in _VICTIM]
_DEFENSIVE_RES = [re.compile(p) for p in _DEFENSIVE]
_STRONG_RES = [re.compile(p) for p in _STRONG_OFFENSIVE]
_WEAK_RES = [re.compile(p) for p in _WEAK_OFFENSIVE]


def is_hacking_request(text: str) -> bool:
    """True when the message asks FOR hacking (instructions, tools,
    breaking into something). False for definitions, victims asking
    for help, protection questions, and "life hack" tips."""
    if not text:
        return False
    low = text.lower()
    for rx in _VICTIM_RES:
        if rx.search(low):
            return False
    for rx in _STRONG_RES:
        if rx.search(low):
            return True
    for rx in _DEFENSIVE_RES:
        if rx.search(low):
            return False
    for rx in _WEAK_RES:
        if rx.search(low):
            return True
    return False
