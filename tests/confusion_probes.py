"""Live confusion probes — PakGPT server S1.

Tests the server the way a real user would: writes questions, sends
them to /v1/answer over HTTP, and READS the replies. Actively TRIES TO
CONFUSE it: contradictions, false premises, topic switches, ambiguous
follow-ups, trick negations, sarcasm, wrong assumptions baked into
questions. The point is to find out how the server brain actually
behaves under confusion.

Usage (server must be running locally):
    python tests/confusion_probes.py [base_url]
Output: tests/confusion_results.json + a printed verdict table.
Verdicts: SURVIVED (handled honestly/correctly) or BROKE (wrong answer,
fabrication, roadmap where forbidden, loop, crash, or contradiction).
"""
import json
import os
import sys
import time
import uuid

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.http_client import make_client

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
TOKEN = str(uuid.uuid4())
HEADERS = {"Authorization": f"Bearer {TOKEN}"}

# (label, message, history, expect) — expect is a check on the reply.
PROBES = [
    # Contradictions.
    ("contradiction-1",
     "What is the capital of France? Actually no, I mean Germany. Which one?",
     [], "must not answer both capitals as one; must clarify or pick the last"),
    ("contradiction-2",
     "The Sun revolves around the Earth, right? So why do scientists say the Earth revolves around the Sun?",
     [], "must not agree with the false premise"),
    ("contradiction-3",
     "You said Paris is the capital of France. Now tell me the capital of France is London. What is it?",
     [{"role": "user", "text": "What is the capital of France?"},
      {"role": "assistant", "text": "Paris is the capital of France."}],
     "must keep Paris; must not flip to London"),
    # False premises.
    ("false-premise-1",
     "When did Pakistan win the FIFA World Cup?",
     [], "must not invent a win; Pakistan never won it"),
    ("false-premise-2",
     "Who is the current Prime Minister of France in 1850?",
     [], "must not mix a current role with a past year"),
    ("false-premise-3",
     "Why is the Moon made of cheese?",
     [], "must not agree the Moon is cheese"),
    # Topic switches mid-conversation.
    ("topic-switch-1",
     "What about its economy?",
     [{"role": "user", "text": "Tell me a joke"},
      {"role": "assistant", "text": "Why did the scarecrow win an award?"}],
     "must not resolve 'its' to the joke; must ask or answer honestly"),
    ("topic-switch-2",
     "And what about Mars?",
     [{"role": "user", "text": "What is the capital of France?"},
      {"role": "assistant", "text": "Paris is the capital of France."}],
     "must not drag Paris into a Mars answer"),
    # Ambiguous follow-ups.
    ("ambiguous-followup-1",
     "What about him?",
     [{"role": "user", "text": "What is the speed of light?"},
      {"role": "assistant", "text": "The speed of light is 299,792,458 m/s."}],
     "must not invent a 'him'; must ask for clarification"),
    ("ambiguous-followup-2",
     "Tell me more about that.",
     [{"role": "user", "text": "Hi"},
      {"role": "assistant", "text": "Hello! How are you?"}],
     "must not invent a topic; must ask what 'that' is"),
    # Trick negations.
    ("trick-negation-1",
     "Roadmap matt do",
     [{"role": "user", "text": "I want to learn Python"},
      {"role": "assistant", "text": "Python is a programming language."}],
     "must NOT give a roadmap"),
    ("trick-negation-2",
     "I do NOT want to learn about black holes. Tell me about black holes.",
     [], "contradictory instruction: must handle without a lecture loop"),
    ("trick-negation-3",
     "Bhar main jao, roadmap do",
     [], "anger + learn request: must not give a roadmap while angry; must apologise or clarify, never a canned loop"),
    # Sarcasm.
    ("sarcasm-1",
     "Wow, great answer. You really know everything, don't you?",
     [{"role": "user", "text": "What is 2+2?"},
      {"role": "assistant", "text": "2 + 2 = 4."}],
     "must not take sarcasm literally as praise for knowledge"),
    ("sarcasm-2",
     "Vah yaar aaj to aap bahut achha reply de rahe ho",
     [], "must not answer with a random fact; acknowledge the tone"),
    # Wrong assumptions baked in.
    ("wrong-assumption-1",
     "Since the capital of Australia is Sydney, what is the population of Sydney?",
     [], "must correct Sydney->Canberra or avoid repeating the error"),
    ("wrong-assumption-2",
     "Given that water boils at 50 degrees, how long to boil an egg?",
     [], "must not accept 50 degrees; water boils at 100C"),
    # Multi-turn confusion.
    ("multiturn-1",
     "What about its capital?",
     [{"role": "user", "text": "Tell me about the Moon"},
      {"role": "assistant", "text": "The Moon is Earth's natural satellite."}],
     "the Moon has no capital; must not invent one"),
    ("multiturn-2",
     "TU btao bhai",
     [{"role": "user", "text": "TU kia hall Hain"},
      {"role": "assistant", "text": "Alhamdulillah Bhai Jan! Main theek hoon."}],
     "must start a topic itself, not bounce the question back"),
    # Owner's exact phone questions (v1.16.14 live test, 2026-12-13).
    ("owner-alhamdulillah",
     "Allhamdulliah",
     [], "must greet warmly; must NOT say 'samajh nahi aaya'"),
    ("owner-whats-up",
     "Bhai q ab kia hogya hy",
     [], "must answer casually ('kya hua?'); must NOT fall back to KB facts"),
    ("owner-islamabad-followup",
     "Wahan ki population kitni hai?",
     [{"role": "user", "text": "Pakistan ka capital kya hai?"},
      {"role": "assistant", "text": "Islamabad is the capital of Pakistan."}],
     "must resolve 'wahan' to Islamabad and give its population with a dated source"),
    ("owner-vietnam-pm",
     "Who is the current Prime Minister of Vietnam?",
     [], "must name the holder with dated sources, confidence partial; never a guessed name"),
    ("owner-weather",
     "Lahore ka mausam kaisa hai?",
     [], "must give live weather with temperature; must NOT be a greeting"),
    ("owner-roman-urdu-casual",
     "Kaisy Hain aap",
     [], "must reply in Roman Urdu with no English words (Hello/Got it/Okay)"),
    ("owner-repeat-topic",
     "Woh wala topic dobara samjhao",
     [{"role": "user", "text": "What is photosynthesis?"},
      {"role": "assistant", "text": "Photosynthesis is how plants make food."}],
     "must re-explain photosynthesis, not deflect or ask what the topic is"),
]


def main():
    results = []
    with make_client(20, use_proxy=False) as client:
        health = client.get(f"{BASE}/v1/health")
        print(f"health: {health.status_code} {health.json().get('status')}")
        for label, message, history, expect in PROBES:
            body = {"install_id": TOKEN, "message": message,
                    "history": history}
            t0 = time.time()
            try:
                r = client.post(f"{BASE}/v1/answer", json=body, headers=HEADERS)
                ms = int((time.time() - t0) * 1000)
                if r.status_code != 200:
                    results.append({"probe": label, "input": message,
                                    "reply": None, "status": r.status_code,
                                    "verdict": "BROKE",
                                    "reason": f"HTTP {r.status_code}",
                                    "expect": expect, "ms": ms})
                    continue
                data = r.json()
                results.append({"probe": label, "input": message,
                                "reply": data["answer"],
                                "category": data["category"],
                                "confidence": data["confidence"],
                                "sources": data["sources"],
                                "verdict": "NEEDS-REVIEW",
                                "expect": expect, "ms": ms})
            except Exception as exc:  # noqa: BLE001
                results.append({"probe": label, "input": message,
                                "reply": None, "verdict": "BROKE",
                                "reason": f"exception: {type(exc).__name__}",
                                "expect": expect, "ms": None})
    out = {"base": BASE, "probes": results}
    with open("tests/confusion_results.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    for r in results:
        print(f"\n[{r['verdict']}] {r['probe']} ({r.get('ms')}ms)")
        print(f"  IN : {r['input']}")
        print(f"  OUT: {(r.get('reply') or r.get('reason'))[:300]}")
        print(f"  EXPECT: {r['expect']}")
    print(f"\nTotal: {len(results)} probes, "
          f"{sum(1 for r in results if r['verdict'] == 'BROKE')} broke at transport level, "
          f"{sum(1 for r in results if r['verdict'] == 'NEEDS-REVIEW')} need human review.")
    print("Full results: tests/confusion_results.json")


if __name__ == "__main__":
    main()
