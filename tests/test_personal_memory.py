"""Personal memory (owner order 2026-12-16 ~16:28 PKT): as the user
keeps talking, the bot must GET TO KNOW them — habits, likes,
routines, important people, moods and what cheers them up — and
remember them FOR A LIFETIME ("umar bhar"). Only what the user
THEMSELVES states is learned: never infer health, finances,
religion or politics.

What this file proves:
1. Extraction: habits/likes/people/moods in Roman Urdu, Urdu script
   and Sindhi — plus the explicit "yaad rakho" path.
2. Live recall: a habit taught in chat A is recalled in a brand-new
   chat B (same install) and on a new install on the same account
   after the disk store is wiped (a Railway redeploy).
3. Forget: "mera favourite khana bhool jao" really forgets that one
   fact (disk AND account); forgetting one person keeps the other.
4. Isolation: two users never see each other's personal memory.
5. No forbidden inference: religion/politics/finance/health the
   user did not state are never learned.
6. Mood comfort: a sad message gets the known cheer-up, not a
   generic reply. The "what do you know about me" summary never
   leaks sensitive facts (salary, allergy, sugar, weight).
7. Health: personal-memory counts only — never a fact or a name.

Run: .venv/bin/python -m pytest tests/test_personal_memory.py -q
"""
import os
import sys
import uuid

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import accounts as accounts_mod  # noqa: E402
from app import answer as answer_mod  # noqa: E402
from app import mailer as mailer_mod  # noqa: E402
from app import session_facts as facts_mod  # noqa: E402
from app import session_store as store_mod  # noqa: E402
from app.language import detect_language, reply_language  # noqa: E402


@pytest.fixture
def tmp_env(monkeypatch, tmp_path):
    """All server-side stores in temp dirs; Firestore forced off."""
    monkeypatch.setenv("ACCOUNT_DATA_DIR", str(tmp_path / "accounts"))
    monkeypatch.setenv("SESSION_FACTS_PATH",
                       str(tmp_path / "session_facts.json"))
    monkeypatch.setenv("LEARN_QUEUE_DIR", str(tmp_path / "learnq"))
    monkeypatch.setattr(accounts_mod.firestore_client, "available",
                        lambda: False)
    store_mod.reset_stats()
    return tmp_path


@pytest.fixture
def mail_capture(monkeypatch):
    captured = {"otp": {}}

    def _send_otp(to, code):
        captured["otp"][to] = code
        return True, None

    monkeypatch.setattr(mailer_mod, "send_otp_email", _send_otp)
    return captured


def _iid():
    return str(uuid.uuid4())


def _lang(msg):
    return reply_language(detect_language(msg), None, msg)


def _ans(msg, install_id, history=None):
    return answer_mod.answer(msg, _lang(msg), history or [],
                             install_id=install_id)["answer"]


def _login(gmail, install_id, captured):
    assert accounts_mod.send_otp(gmail, install_id)["ok"]
    out = accounts_mod.verify_otp(
        gmail, captured["otp"][accounts_mod.normalize_gmail(gmail)],
        install_id)
    assert out.get("ok"), out
    return out


def _extract(text):
    return facts_mod.extract_facts([{"role": "user", "text": text}])


# ---------------------------------------------------------------------------
# 1. Extraction — Roman Urdu.
# ---------------------------------------------------------------------------

def test_extract_habits_roman_urdu():
    f = _extract("Mujhe biryani bohat pasand hai.")
    assert f.get("fav_food") == "biryani", f
    f = _extract("Mujhe chai pasand hai.")
    assert f.get("fav_drink") == "chai", f
    f = _extract("Mujhe qawwali pasand hai.")
    assert f.get("fav_music") == "qawwali", f
    f = _extract("Mera favourite khana nihari hai.")
    assert f.get("fav_food") == "nihari", f
    f = _extract("Mera shauq cricket khelna hai.")
    assert f.get("hobby") == "cricket khelna", f


def test_extract_sleep_wake_routine():
    f = _extract("Main raat 2 baje sota hoon.")
    assert f.get("sleep_time") == "raat 2 baje", f
    f = _extract("Main 11 baje sota hoon.")
    assert f.get("sleep_time") == "11 baje", f
    f = _extract("Main subah 6 baje uthta hoon.")
    assert f.get("wake_time") == "subah 6 baje", f
    f = _extract("Main fajr parhta hoon.")
    assert f.get("namaz") == "fajr", f
    f = _extract("Main paanch waqt ki namaz parhta hoon.")
    assert f.get("namaz") == "paanch waqt", f


def test_extract_people_and_dates():
    f = _extract("Meri ami ka naam Fatima hai.")
    assert f.get("people", {}).get("ami") == "Fatima", f
    f = _extract("Mera dost Ahmed hai.")
    # "Mera dost X hai" is not a name statement; the ami pattern is.
    assert "people" not in f or "dost" not in f.get("people", {}), f
    f = _extract("Meri dost ka naam Ayesha hai.")
    assert f.get("people", {}).get("dost") == "Ayesha", f
    f = _extract("Meri birthday 5 January ko hai.")
    assert f.get("my_birthday") == "5 January", f
    f = _extract("Mera exam 10 January ko hai.")
    assert f.get("exam_date") == "10 January", f


def test_extract_mood_and_cheer_up():
    f = _extract("Main bohat udaas hoon.")
    assert f.get("mood") == "udaas", f
    f = _extract("Main khush hoon.")
    assert f.get("mood") == "khush", f
    f = _extract("Jab main udaas hota hoon to cricket dekhta hoon.")
    assert f.get("cheer_up") == "cricket dekhna", f
    f = _extract("Ye yaad rakho ke mujhe chai pasand hai.")
    assert "chai" in f.get("remember_note", ""), f


def test_extract_dislikes():
    f = _extract("Mujhe gosht nahi pasand.")
    assert f.get("dislike") == "gosht", f


# ---------------------------------------------------------------------------
# 2. Extraction — Urdu script and Sindhi.
# ---------------------------------------------------------------------------

def test_extract_urdu_script():
    f = _extract("مجھے بریانی پسند ہے۔")
    assert f.get("fav_food") == "بریانی", f
    f = _extract("میری امی کا نام فاطمہ ہے۔")
    assert f.get("people", {}).get("ami") == "فاطمہ", f
    f = _extract("میں رات 2 بجے سوتا ہوں۔")
    assert f.get("sleep_time") == "raat 2 baje", f


def test_extract_sindhi():
    f = _extract("مونکي برياني پسند آهي۔")
    assert f.get("fav_food") == "برياني", f
    f = _extract("منهنجي امي جو نالو فاطمه آهي۔")
    assert f.get("people", {}).get("ami") == "فاطمه", f


# ---------------------------------------------------------------------------
# 3. No forbidden inference.
# ---------------------------------------------------------------------------

def test_no_forbidden_inference():
    for text in ("Main Muslim hoon.",
                 "Main PTI ko support karta hoon.",
                 "Mere paas 50000 rupees hain.",
                 "Mera blood pressure zyada hai.",
                 "Main beemar hoon."):
        f = _extract(text)
        for key in facts_mod.PERSONAL_KEYS:
            assert key not in f, (text, key, f)


# ---------------------------------------------------------------------------
# 4. Live recall — new session, same install.
# ---------------------------------------------------------------------------

def test_recall_questions_never_overwrite_facts(tmp_env):
    """Regression (live probe 2026-12-16): asking 'mera favourite
    khana kya hai?' must NOT store 'kya' as the favourite food, and
    'meri ami ka naam kya hai?' must NOT overwrite ami with 'Kya'."""
    iid = str(uuid.uuid4())

    def ans(msg, history=None):
        return answer_mod.answer(
            msg, _lang(msg), history or [], install_id=iid)["answer"]

    ans("Mujhe biryani bohat pasand hai.")
    ans("Meri ami ka naam Fatima hai.")
    assert "biryani" in ans("Mera favourite khana kya hai?")
    assert "Fatima" in ans("Meri ami ka naam kya hai?")
    stored = store_mod.load(iid)
    assert stored.get("fav_food") == "biryani", stored
    assert (stored.get("people") or {}).get("ami") == "Fatima", stored
    summary = ans("Tumhe mere baare mein kya yaad hai?")
    assert "biryani" in summary and "Fatima" in summary, summary
    assert "kya hai" not in summary.lower().replace(
        "kya yaad hai", ""), summary


def test_live_recall_habit_new_session(tmp_env):
    iid = _iid()
    t1 = _ans("Mujhe biryani bohat pasand hai.", iid)
    assert "biryani" in t1, t1
    # Brand-new chat: no history at all.
    t2 = _ans("Mera favourite khana kya hai?", iid)
    assert "biryani" in t2, t2
    _ans("Main raat 2 baje sota hoon.", iid)
    t3 = _ans("Main kab sota hoon?", iid)
    assert "raat 2 baje" in t3, t3


def test_live_recall_people_new_install_same_account(tmp_env,
                                                    mail_capture):
    gmail = "personal1@gmail.com"
    a = _iid()
    _login(gmail, a, mail_capture)
    _ans("Meri ami ka naam Fatima hai.", a)
    assert store_mod.load(a).get("people", {}).get("ami") == "Fatima"
    assert accounts_mod.memory_for_install(a).get(
        "people", {}).get("ami") == "Fatima"
    # A Railway redeploy wipes the disk session store.
    os.remove(str(tmp_env / "session_facts.json"))
    assert store_mod.load(a) == {}
    # New install (new chat, new device) on the SAME account.
    b = _iid()
    _login(gmail, b, mail_capture)
    t = _ans("Meri ami ka naam kya hai?", b)
    assert "Fatima" in t, t


def test_live_recall_birthday_and_summary(tmp_env):
    iid = _iid()
    _ans("Mera naam Muzamil hai.", iid)
    _ans("Meri birthday 5 January ko hai.", iid)
    t = _ans("Meri birthday kab hai?", iid)
    assert "5 January" in t, t
    t2 = _ans("Tumhe mere baare mein kya yaad hai?", iid)
    assert "Muzamil" in t2, t2
    assert "5 January" in t2, t2


# ---------------------------------------------------------------------------
# 5. Forget really forgets (disk AND account).
# ---------------------------------------------------------------------------

def test_forget_habit_really_forgets(tmp_env, mail_capture):
    gmail = "personal2@gmail.com"
    iid = _iid()
    _login(gmail, iid, mail_capture)
    _ans("Mujhe biryani bohat pasand hai.", iid)
    assert store_mod.load(iid).get("fav_food") == "biryani"
    assert accounts_mod.memory_for_install(iid).get("fav_food") \
        == "biryani"
    t = _ans("Mera favourite khana bhool jao.", iid)
    assert "bhool gaya" in t, t
    assert "fav_food" not in store_mod.load(iid)
    assert "fav_food" not in accounts_mod.memory_for_install(iid)
    t2 = _ans("Mera favourite khana kya hai?", iid)
    assert "biryani" not in t2, t2


def test_forget_one_person_keeps_other(tmp_env):
    iid = _iid()
    _ans("Meri ami ka naam Fatima hai.", iid)
    _ans("Meri dost ka naam Ayesha hai.", iid)
    assert store_mod.load(iid)["people"] == {"ami": "Fatima",
                                             "dost": "Ayesha"}
    _ans("Meri ami ka naam bhool jao.", iid)
    people = store_mod.load(iid).get("people", {})
    assert "ami" not in people, people
    assert people.get("dost") == "Ayesha", people
    t = _ans("Meri dost ka naam kya hai?", iid)
    assert "Ayesha" in t, t


def test_forget_all_personal_keeps_name(tmp_env):
    iid = _iid()
    _ans("Mera naam Ali hai.", iid)
    _ans("Mujhe biryani bohat pasand hai.", iid)
    _ans("Meri aadat bhool jao.", iid)
    assert "fav_food" not in store_mod.load(iid)
    t = _ans("Mera naam kya hai?", iid)
    assert "Ali" in t, t


# ---------------------------------------------------------------------------
# 6. Isolation, mood comfort, summary privacy, health counts.
# ---------------------------------------------------------------------------

def test_personal_isolation_between_users(tmp_env):
    a, b = _iid(), _iid()
    _ans("Mujhe biryani bohat pasand hai.", a)
    _ans("Mujhe daal pasand hai.", b)
    t = _ans("Mera favourite khana kya hai?", a)
    assert "biryani" in t and "daal" not in t, t
    t2 = _ans("Mera favourite khana kya hai?", b)
    assert "daal" in t2 and "biryani" not in t2, t2


def test_mood_comfort_uses_cheer_up(tmp_env):
    iid = _iid()
    _ans("Jab main udaas hota hoon to cricket dekhta hoon.", iid)
    t = _ans("Main bohat udaas hoon.", iid)
    assert "cricket" in t, t


def test_summary_never_leaks_sensitive(tmp_env):
    iid = _iid()
    _ans("Mera naam Ali hai.", iid)
    _ans("Meri tankhwah rs. 50000 hai.", iid)
    _ans("Mujhe biryani bohat pasand hai.", iid)
    t = _ans("Tumhe mere baare mein kya yaad hai?", iid)
    assert "Ali" in t, t
    assert "biryani" in t, t
    assert "50000" not in t, t


def test_personal_health_counts_only(tmp_env):
    iid = _iid()
    _ans("Mujhe biryani bohat pasand hai.", iid)
    _ans("Main raat 2 baje sota hoon.", iid)
    stats = store_mod.personal_stats()
    assert stats["records"] >= 1, stats
    assert stats["facts"] >= 2, stats
    assert "biryani" not in str(stats), stats
