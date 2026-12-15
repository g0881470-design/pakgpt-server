"""CD-ECHO-04 standalone Lahore fix (2026-12-15): the follow-up shape
(FU-02) passed, but the natural standalone question
"Lahore ke baare mein batao" still returned the bundled
"More about Lahore:" English bullet list — in English even though
the question was Roman Urdu.

The bundled data/kb.json "lahore" entry is a "More about X:" bullet
list with no answer_ur_latn. Fixed by an override entry in
data/kb_server_additions.json (trigger "lahore", override true):
prose English answer + prose Roman Urdu answer_ur_latn. data/kb.json
is never edited in place.

Covered here:
  * "Lahore ke baare mein batao" -> Roman Urdu prose, Badshahi
    Masjid + Lahore Fort, no "More about", no bullets
  * "Tell me about Lahore" -> English prose, Badshahi Mosque +
    Lahore Fort, no "More about", no bullets
  * "Lahore kya hai?" -> Roman Urdu prose, no bullets
  * FU-02 follow-up shape still works (history mentions Lahore,
    follow-up "ye kis sheher ki baat hai?" -> Lahore)
"""
import sys
import uuid

sys.path.insert(0, "/home/hatch/workspace/apk-build/pakgpt-server")

from fastapi.testclient import TestClient  # noqa: E402

from app.language import detect_language, english_strength  # noqa: E402
from app.main import app  # noqa: E402

TOKEN = str(uuid.uuid4())
client = TestClient(app)

DEAD_ENDS = [
    "I didn't quite catch that",
    "Is ka jawab mere paas abhi nahi hai",
    "Is ka jawab bhi mere paas abhi nahi hai",
    "اس کا جواب میرے پاس ابھی نہیں ہے",
]


def _ask(message, lang="ur-Latn", history=None):
    r = client.post(
        "/v1/answer",
        json={"install_id": TOKEN, "message": message,
              "history": history or [], "language": lang},
        headers={"Authorization": f"Bearer {TOKEN}"},
    )
    assert r.status_code == 200, (message, r.text)
    return r.json()["answer"]


def _assert_no_list_shape(message, ans):
    assert "More about" not in ans, (message, ans)
    assert "•" not in ans, (message, ans)
    for dead in DEAD_ENDS:
        assert dead not in ans, (message, ans)


def test_lahore_standalone_roman_urdu_prose():
    ans = _ask("Lahore ke baare mein batao")
    _assert_no_list_shape("Lahore ke baare mein batao", ans)
    assert english_strength(ans) < 2, ans
    assert detect_language(ans) == "ur-Latn", ans
    assert "Badshahi Masjid" in ans, ans
    assert "Lahore Fort" in ans, ans


def test_lahore_standalone_english_prose():
    ans = _ask("Tell me about Lahore", lang="en")
    _assert_no_list_shape("Tell me about Lahore", ans)
    assert detect_language(ans) == "en", ans
    assert "Badshahi Mosque" in ans, ans
    assert "Lahore Fort" in ans, ans


def test_lahore_kya_hai_roman_urdu():
    ans = _ask("Lahore kya hai?")
    _assert_no_list_shape("Lahore kya hai?", ans)
    assert english_strength(ans) < 2, ans
    assert "Badshahi Masjid" in ans, ans


def test_lahore_followup_shape_still_works():
    # FU-02 exact turns from memory_context_battery_1.json: history
    # mentions Lahore, follow-up asks "wahan ki sab se mashhoor jagah".
    hist = [
        {"role": "user", "text": "Lahore ki mashhoor khana kya hai?"},
        {"role": "assistant",
         "text": "Lahore ke mashhoor khane nihari, paye aur lassi hain."},
    ]
    ans = _ask("aur wahan ki sab se mashhoor jagah kaun si hai?",
               history=hist)
    _assert_no_list_shape("aur wahan ki sab se mashhoor jagah kaun si hai?",
                          ans)
    assert "Lahore" in ans or "Badshahi" in ans, ans
    assert english_strength(ans) < 2, ans
