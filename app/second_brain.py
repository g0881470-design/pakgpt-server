"""Second brain — Pak Nexus AI server (design §7.1, §7.6).

Calls the owner's Groq / OpenRouter / Gemini key held SERVER-SIDE
(environment variables only) for hard questions the bundled KB cannot
answer. Rules:
- No key in env => the second brain is OFF. Nothing is faked.
- Keys are never logged, never returned, never stored anywhere else.
- Groq free tier (from 14 Dec 2026): 10/min, 100/day. Quota errors
  (429) are reported honestly as "second brain unavailable" — the
  pipeline then falls back to the honest limitation, never to a
  fabricated answer.
- Model choice: Groq openai/gpt-oss-120b primary, 20b fallback.
"""
from . import config, persona
from .http_client import make_client

_SYSTEM = (
    "You are Pak Nexus AI, an AI assistant made by The Unknown Interactive. "
    "Answer directly and briefly in the user's language. If you do not "
    "know the answer, say so honestly instead of guessing. Never invent "
    "facts, dates, people, or sources. " + persona.PERSONA_RULES
)


def available() -> bool:
    return bool(config.GROQ_API_KEY or config.OPENROUTER_API_KEY
                or config.GEMINI_API_KEY)


def _groq(messages, model: str):
    headers = {"Authorization": "Bearer " + config.GROQ_API_KEY,
               "Content-Type": "application/json"}
    payload = {"model": model, "messages": messages,
               "temperature": 0.4, "max_tokens": 500}
    with make_client(config.SECOND_BRAIN_TIMEOUT) as client:
        r = client.post("https://api.groq.com/openai/v1/chat/completions",
                        json=payload, headers=headers)
    if r.status_code == 429:
        return None, "quota"
    if r.status_code != 200:
        return None, f"http_{r.status_code}"
    data = r.json()
    try:
        return data["choices"][0]["message"]["content"].strip(), "ok"
    except (KeyError, IndexError, TypeError):
        return None, "bad_response"


def _openrouter(messages):
    headers = {"Authorization": "Bearer " + config.OPENROUTER_API_KEY,
               "Content-Type": "application/json"}
    payload = {"model": "openai/gpt-oss-20b", "messages": messages,
               "temperature": 0.4, "max_tokens": 500}
    with make_client(config.SECOND_BRAIN_TIMEOUT) as client:
        r = client.post("https://openrouter.ai/api/v1/chat/completions",
                        json=payload, headers=headers)
    if r.status_code == 429:
        return None, "quota"
    if r.status_code != 200:
        return None, f"http_{r.status_code}"
    try:
        return r.json()["choices"][0]["message"]["content"].strip(), "ok"
    except (KeyError, IndexError, TypeError):
        return None, "bad_response"


def _gemini(messages):
    text = "\n".join(m["content"] for m in messages)
    url = ("https://generativelanguage.googleapis.com/v1beta/models/"
           "gemini-2.0-flash:generateContent")
    headers = {"x-goog-api-key": config.GEMINI_API_KEY,
               "Content-Type": "application/json"}
    payload = {"contents": [{"parts": [{"text": text}]}],
               "generationConfig": {"temperature": 0.4, "maxOutputTokens": 500}}
    with make_client(config.SECOND_BRAIN_TIMEOUT) as client:
        r = client.post(url, json=payload, headers=headers)
    if r.status_code == 429:
        return None, "quota"
    if r.status_code != 200:
        return None, f"http_{r.status_code}"
    try:
        parts = r.json()["candidates"][0]["content"]["parts"]
        return "".join(p.get("text", "") for p in parts).strip(), "ok"
    except (KeyError, IndexError, TypeError):
        return None, "bad_response"


def ask(question: str, language: str, history: list):
    """Ask the second brain. Returns (answer_or_None, status).

    status: "ok" | "disabled" (no key) | "quota" | "http_xxx" | "bad_response"
    """
    if not available():
        return None, "disabled"
    messages = [{"role": "system", "content": _SYSTEM}]
    for turn in (history or [])[-6:]:
        role = "user" if turn.get("role") == "user" else "assistant"
        messages.append({"role": role, "content": turn.get("text", "")[:500]})
    messages.append({"role": "user",
                     "content": f"[Reply in language: {language}] {question}"})
    if config.GROQ_API_KEY:
        answer, status = _groq(messages, config.GROQ_MODEL_PRIMARY)
        if status == "ok":
            return answer, status
        if status != "quota":
            answer, status = _groq(messages, config.GROQ_MODEL_FALLBACK)
            if status == "ok":
                return answer, status
        return None, status
    if config.OPENROUTER_API_KEY:
        return _openrouter(messages)
    return _gemini(messages)
