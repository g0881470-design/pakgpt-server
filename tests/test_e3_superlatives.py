"""E3 superlative fix (2026-12-15): qualifier-aware KB entries.

The live E3 battery scored 65/80 because generic superlative triggers
("duniya ka sab se uncha pahar", "sab se uncha pahar") swallowed every
qualified question — K2, Nanga Parbat, Mauna Kea, Olympus Mons all came
back as Everest, and the Everest answer itself dropped the height
(8,849) in the translator's superlative render. The fix is
qualifier-specific Roman Urdu triggers with answer_ur_latn carrying the
facts, plus answer_ur_latn on the two generic Everest entries. All
facts were already verified in-KB (K2 8,611; Nanga Parbat 8,126; Mauna
Kea 10,210/4,207; Olympus Mons ~22 km; Nile 6,650 km; Antarctica
14.2M sq km; Sahara 9.2M sq km; Everest first climb 29 May 1953,
Hillary + Tenzing Norgay).
"""
import uuid

import pytest
from fastapi.testclient import TestClient

from app.main import app

CASES = [
    ("Mount Everest pehli baar kab sar hua tha?",
     ["1953", "hillary", "tenzing"], ["1889"]),
    ("Everest ki choti par sab se pehle kaun pahuncha tha?",
     ["1953", "hillary"], []),
    ("Pakistan ka sab se uncha pahar kaun sa hai?",
     ["k2", "8611"], ["everest"]),
    ("Duniya ka doosra sab se uncha pahar kaun sa hai?",
     ["k2", "8611"], ["everest"]),
    ("Duniya ka nawan sab se uncha pahar kaun sa hai?",
     ["nanga parbat", "8126"], ["everest"]),
    ("Samundar ki teh se naapa jaye to duniya ka sab se uncha pahar "
     "kaun sa hai?", ["mauna kea", "10210"], ["everest"]),
    ("Duniya ka sab se bara registan kaun sa hai?",
     ["antarctica", "142"], []),
    ("Duniya ka sab se bara garam registan kaun sa hai?",
     ["92", "africa"], []),
    ("Duniya ka sab se lamba darya kaun sa hai?", ["nile"], []),
    ("Mars par sab se uncha pahar kaun sa hai?",
     ["olympus mons", "22"], ["everest"]),
    ("Duniya ka sab se uncha pahar kaun sa hai?", ["8849"], []),
    ("Duniya ki sab se unchi choti kaun si hai?", ["8849"], []),
    ("Sab se uncha pahar kaun sa hai?", ["8849"], []),
    ("Duniya bhar mein sab se uncha pahar kaun sa hai?",
     ["8849"], []),
    ("Pakistan mein sab se uncha pahar kaun sa hai?",
     ["k2", "8611"], ["everest"]),
]


@pytest.mark.parametrize("question,markers,forbidden", CASES)
def test_e3_superlative(question, markers, forbidden):
    tok = str(uuid.uuid4())
    with TestClient(app) as c:
        r = c.post("/v1/answer",
                   json={"install_id": tok, "message": question,
                         "history": [], "language": "ur-Latn"},
                   headers={"Authorization": "Bearer " + tok})
    ans = (r.json().get("answer") or "").lower().replace(",", "")
    for m in markers:
        assert m in ans, f"{question!r}: missing {m!r} in {ans!r}"
    for f in forbidden:
        assert f not in ans, f"{question!r}: forbidden {f!r} in {ans!r}"
