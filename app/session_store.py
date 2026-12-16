"""Per-install session facts (Deploy E follow-up, 2026-12-15).

The server was stateless between requests: session facts came only
from the `history` the client sent with each request. The app does
not always resend history, so a plain "Mera naam Muzamil hai" was
treated as unanswerable and queued for learning, and the next turn
forgot the name entirely (live, 2026-12-15 ~23:24 PKT).

This module keeps a small per-install record of the facts the user
STATED (extracted values only — never raw message text), keyed
strictly by install_id:

  load(install_id)   -> facts dict ({} when none / expired / sentinel)
  save(install_id, facts) -> persist the merged record
  clear(install_id, key=None) -> drop one key, or the whole record
  persist(install_id, history, message, memory_action=None)
      -> save the facts from this turn (history + current message),
         honouring the memory_action from the pipeline.

Rules (privacy + safety):
- Only allowlisted fact keys (+ "prefs") are stored; anything else
  is dropped on save. Raw message text never reaches disk.
- Records expire after 30 days of no update.
- The all-zeros install_id used by the test-suite is never stored
  (the suite shares it across tests — storing under it would leak
  facts between unrelated tests).
- install_id is never logged. Writes are atomic (tmp + rename).
- Single worker (Dockerfile --workers 1) so no two processes race
  on the file; the atomic rename still protects a torn write.
"""
import json
import os
import time

from . import config

_EXPIRY_S = 30 * 24 * 3600
_ZERO = "00000000-0000-0000-0000-000000000000"

# In-process cache (memory upgrade, owner order 2026-12-16 ~16:03 PKT:
# the memory system must be FAST like ChatGPT's). The pipeline loads
# the stored facts on EVERY /v1/answer, and the old code parsed the
# whole JSON file on every load — fine at 100 installs, ~250 ms at
# 100k. The parsed dict is cached, keyed by (path, mtime_ns, size);
# any write (here or by another process) invalidates it. Writes
# refresh the entry. Single worker (Dockerfile --workers 1), so no
# cross-process races; the mtime check still protects a torn read.
_CACHE = {"path": None, "mtime_ns": None, "size": None, "data": None}
_STATS = {"loads": 0, "cache_hits": 0, "load_ms_total": 0.0,
          "last_load_ms": 0.0, "saves": 0}

# Allowlist: exactly the keys extract_facts() can produce, plus the
# "prefs" sub-dict. Anything else is dropped on save.
_ALLOWED_KEYS = frozenset((
    "name", "colour", "allergy", "shift", "language", "exam", "shop",
    "shop_city", "team", "destination", "birthday_day", "birthday_age",
    "birthday_who", "diet", "car", "salary", "camera", "pet",
    "pet_name", "crop", "class", "subject", "work_end", "weight_lost",
    "wedding_month", "wedding_who", "city", "profession", "sugar_high",
    "interview", "bill_high", "solar", "child", "child_age",
    "child_likes", "fav_sport", "origin",
    # Personal memory (owner order 2026-12-16 ~16:28 PKT).
    "fav_food", "fav_drink", "fav_music", "fav_film", "fav_book",
    "fav_game", "hobby", "sleep_time", "wake_time", "namaz", "people",
    "my_birthday", "exam_date", "mood", "cheer_up", "remember_note",
    "dislike",
))


def store_path():
    """Where the store file lives (resolved on every call, so tests
    and env changes take effect without a restart — mirrors
    learn.queue_path())."""
    return os.environ.get("SESSION_FACTS_PATH") or config.SESSION_FACTS_PATH


def _valid(install_id):
    return bool(install_id) and install_id != _ZERO


def _read_all(_count=True):
    path = store_path()
    try:
        st = os.stat(path)
    except OSError:
        return {}
    if (_CACHE["path"] == path
            and _CACHE["mtime_ns"] == st.st_mtime_ns
            and _CACHE["size"] == st.st_size
            and _CACHE["data"] is not None):
        if _count:
            _STATS["cache_hits"] += 1
        return _CACHE["data"]
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    _CACHE.update({"path": path, "mtime_ns": st.st_mtime_ns,
                   "size": st.st_size, "data": data})
    return data


def _write_all(data):
    path = store_path()
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)
    try:
        st = os.stat(path)
    except OSError:
        _CACHE.update({"path": None, "mtime_ns": None, "size": None,
                       "data": None})
        return
    _CACHE.update({"path": path, "mtime_ns": st.st_mtime_ns,
                   "size": st.st_size, "data": data})
    _STATS["saves"] += 1


def stats():
    """Recall timing for /v1/health — counts and timings only,
    never a fact, a name, or an install_id."""
    loads = _STATS["loads"]
    return {
        "loads": loads,
        "cache_hits": _STATS["cache_hits"],
        "cache_hit_rate": round(_STATS["cache_hits"] / loads, 3)
                          if loads else 0.0,
        "last_load_ms": round(_STATS["last_load_ms"], 2),
        "avg_load_ms": round(_STATS["load_ms_total"] / loads, 2)
                       if loads else 0.0,
        "saves": _STATS["saves"],
        # records reads the store without counting itself as a hit,
        # or the hit rate would exceed 1.0 on a quiet server.
        "records": len(_read_all(_count=False)),
    }


def reset_stats():
    """Diagnostics/test hook: clear the recall counters and the
    in-process cache (a test that re-points SESSION_FACTS_PATH
    gets a fresh cache through the path key anyway)."""
    _STATS.update({"loads": 0, "cache_hits": 0, "load_ms_total": 0.0,
                   "last_load_ms": 0.0, "saves": 0})
    _CACHE.update({"path": None, "mtime_ns": None, "size": None,
                   "data": None})


def _clean_facts(facts):
    """Drop everything that is not an allowlisted extracted fact."""
    out = {}
    for key, value in (facts or {}).items():
        if key == "prefs":
            if isinstance(value, dict):
                prefs = {pk: pv for pk, pv in value.items()
                         if isinstance(pv, (str, bool, int))}
                if prefs:
                    out["prefs"] = prefs
        elif key == "people" and isinstance(value, dict):
            # People: role -> name, both short strings. Anything
            # else in the dict is dropped (never raw text).
            people = {rk: rv for rk, rv in value.items()
                      if isinstance(rk, str) and isinstance(rv, str)
                      and len(rk) <= 20 and len(rv) <= 40}
            if people:
                out["people"] = dict(list(people.items())[:8])
        elif key in _ALLOWED_KEYS and isinstance(value, (str, bool, int)):
            out[key] = value
    return out


def load(install_id):
    """Stored facts for this install, or {} when there is no record,
    it expired (>30 days), or the install_id is unusable."""
    if not _valid(install_id):
        return {}
    t0 = time.perf_counter()
    try:
        rec = _read_all().get(install_id)
        if not isinstance(rec, dict):
            return {}
        try:
            updated = float(rec.get("updated_at", 0))
        except (TypeError, ValueError):
            return {}
        if time.time() - updated > _EXPIRY_S:
            return {}
        facts = rec.get("facts")
        if not isinstance(facts, dict):
            return {}
        return _clean_facts(facts)
    finally:
        dt = (time.perf_counter() - t0) * 1000.0
        _STATS["loads"] += 1
        _STATS["load_ms_total"] += dt
        _STATS["last_load_ms"] = dt


def save(install_id, facts):
    """Persist the (already merged) facts for this install."""
    if not _valid(install_id):
        return
    facts = _clean_facts(facts)
    if not facts:
        return
    data = _read_all()
    data[install_id] = {"facts": facts, "updated_at": time.time()}
    _write_all(data)


def clear(install_id, key=None):
    """Drop one fact key, or the whole record when key is None.

    A dotted key (``people.ami``) drops one named person from the
    people dict; the dict itself is dropped when it becomes empty.
    """
    if not _valid(install_id):
        return
    data = _read_all()
    rec = data.get(install_id)
    if not isinstance(rec, dict):
        return
    if key is None:
        data.pop(install_id, None)
    elif "." in key:
        top, sub = key.split(".", 1)
        facts = rec.get("facts")
        if isinstance(facts, dict) and isinstance(
                facts.get(top), dict) and sub in facts[top]:
            facts[top].pop(sub, None)
            if not facts[top]:
                facts.pop(top, None)
            rec["facts"] = facts
            rec["updated_at"] = time.time()
            data[install_id] = rec
        else:
            return
    else:
        facts = rec.get("facts")
        if isinstance(facts, dict) and key in facts:
            facts.pop(key, None)
            rec["facts"] = facts
            rec["updated_at"] = time.time()
            data[install_id] = rec
        else:
            return
    _write_all(data)


def personal_stats():
    """Personal-memory counts for /v1/health — counts only, never a
    fact, a name, or an install_id. Reads the store without
    counting itself as a cache hit."""
    try:
        from . import session_facts as _sf
        personal = _sf.PERSONAL_KEYS
    except Exception:
        personal = frozenset()
    records = 0
    facts = 0
    for rec in _read_all(_count=False).values():
        if not isinstance(rec, dict):
            continue
        stored = rec.get("facts")
        if not isinstance(stored, dict):
            continue
        n = 0
        for key, value in stored.items():
            if key in personal:
                if isinstance(value, dict):
                    n += len(value)
                else:
                    n += 1
        if n:
            records += 1
            facts += n
    return {"records": records, "facts": facts}


def persist(install_id, history, message, memory_action=None):
    """Save the facts from this turn (history + current message),
    honouring the pipeline's memory_action. Called from
    answer.answer() after run(). Never raises — persistence must
    never break answering."""
    if not _valid(install_id):
        return
    try:
        if memory_action in ("clear_session", "clear_all"):
            clear(install_id)
            return
        from . import session_facts as session_facts_mod
        # Keys the forget turn just deleted: the history re-teaches
        # them (the teaching turn is still in it), so they must be
        # dropped from this turn's extraction too — otherwise the
        # fact comes straight back in the same turn it was forgotten.
        _dropped = set()
        if memory_action == "delete_name":
            # Delete the key on disk FIRST: pop()+save() below cannot
            # persist the deletion when the name was the ONLY fact —
            # save() early-returns on empty facts, so the record (and
            # the name) survived the forget (live 2026-12-16: "mera
            # naam bhool jao" then "Mera naam kya hai?" still
            # answered "Bilal"). clear(key=) writes the record even
            # when its facts become empty.
            clear(install_id, key="name")
            _dropped.add("name")
        elif isinstance(memory_action, str) and memory_action.startswith(
                "delete_key:"):
            _dkey = memory_action.split(":", 1)[1]
            clear(install_id, key=_dkey)
            _dropped.add(_dkey.split(".", 1)[0])
        elif memory_action == "delete_personal":
            for _k in session_facts_mod.PERSONAL_KEYS:
                clear(install_id, key=_k)
            _dropped.update(session_facts_mod.PERSONAL_KEYS)
        stored = load(install_id)
        new_facts = session_facts_mod.extract_facts(
            list(history or []) + [{"role": "user", "text": message}])
        if _dropped:
            new_facts = {k: v for k, v in new_facts.items()
                         if k not in _dropped}
        merged = session_facts_mod.merge_facts(stored, new_facts)
        save(install_id, merged)
    except Exception:
        return
