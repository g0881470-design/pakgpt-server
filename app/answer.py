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
from .pipeline import run


def answer(message: str, language: str, history: list, category_hint=None,
           install_id=None):
    """Run the pipeline. Returns a dict matching the /v1/answer contract
    (minus transport fields). install_id threads through so unknown
    factual questions can be queued for learning (the /v1/learn
    approval queue) without the pipeline knowing about HTTP."""
    return run(message, language, history or [], category_hint, install_id)
