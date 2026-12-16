"""Answer pipeline — PakGPT server.

Thin wrapper kept for the module API (main.py + tests import
answer.answer). The real work is the 7-stage pipeline in
app/pipeline.py:

  User Message -> Intent -> Context -> Retrieval -> Reasoning
  -> Answer -> Quality Check

No "offline" wording exists anywhere in this service: the server IS
the online brain. If the server itself cannot answer, it says so
honestly in the user's language.
"""
from . import session_store as session_store_mod
from .pipeline import run


def answer(message: str, language: str, history: list, category_hint=None,
           install_id=None, request_id=None, detected_language=None):
    """Run the pipeline. Returns a dict matching the /v1/answer contract
    (minus transport fields). install_id threads through so unknown
    factual questions can be queued for learning (the /v1/learn
    approval queue) without the pipeline knowing about HTTP.
    request_id / detected_language thread through to the per-request
    trace record (RC-6, Batch 2).

    Deploy E follow-up: after run(), the facts this install stated
    (history + this turn) are persisted per-install, honouring the
    pipeline's memory_action (delete_name drops the name only,
    clear_session / clear_all drop the whole record) — so the next
    turn remembers them even when the app sends no history. Covers
    both /v1/answer and the public API: both run through here.
    Persistence never raises and never changes the answer.
    """
    out = run(message, language, history or [], category_hint, install_id,
              request_id=request_id, detected_language=detected_language)
    try:
        session_store_mod.persist(install_id, history or [], message,
                                  out.get("memory_action"))
    except Exception:
        pass
    # Deploy G (2026-12-16 ~10:12 PKT): CROSS-CHAT MEMORY — mirror
    # the merged facts into the account's durable memory (Firestore
    # when connected) so a redeploy can never wipe what the user
    # taught PakGPT; a title stated in chat ("Mujhe Boss bulao")
    # also becomes the account's address_as setting. Best-effort:
    # persistence never raises and never changes the answer.
    try:
        if install_id:
            from . import accounts as _accounts_mod
            from . import session_facts as _session_facts_mod
            # Memory upgrade (2026-12-16 ~16:03 PKT): a "bhool jao"
            # must REALLY forget. persist() already cleared the disk
            # record, but the account's durable memory kept the fact
            # and the pipeline reloaded it next chat — so the name
            # came back after being forgotten. Clear the account
            # copy first (one key for delete_name, everything for
            # clear_session / clear_all), then mirror what is left.
            _action = out.get("memory_action")
            if _action == "delete_name":
                _accounts_mod.clear_memory_for_install(install_id,
                                                       key="name")
            elif isinstance(_action, str) and _action.startswith(
                    "delete_key:"):
                _accounts_mod.clear_memory_for_install(
                    install_id, key=_action.split(":", 1)[1])
            elif _action == "delete_personal":
                for _k in _session_facts_mod.PERSONAL_KEYS:
                    _accounts_mod.clear_memory_for_install(
                        install_id, key=_k)
            elif _action in ("clear_session", "clear_all"):
                _accounts_mod.clear_memory_for_install(install_id)
            _merged = session_store_mod.load(install_id)
            if _merged:
                _accounts_mod.save_memory_for_install(install_id, _merged)
            _title = _session_facts_mod.extract_facts(
                [{"role": "user", "text": message}]).get(
                    "prefs", {}).get("address_as")
            if _title:
                _accounts_mod.set_address_for_install(install_id, _title)
    except Exception:
        pass
    return out
