#!/usr/bin/env python3
"""Harvest learned answers from the live PakGPT server into the repo.

WHY THIS EXISTS (owner order 2026-12-16 ~08:02 PKT): the auto-learner
promotes verified answers into the LIVE KB at once (re-ask works in
the running container), but the container's filesystem is wiped on
every Railway redeploy. Until Firestore is connected (FIRESTORE_ENABLED=1
+ FIREBASE_SERVICE_ACCOUNT_JSON in Railway Variables — the owner's
one-time, no-money step), this harvester is the durability bridge:
it pulls GET /v1/learn/export and commits the learned answers into
data/kb_server_additions.json and the pending questions into
data/learn_queue.jsonl, so the NEXT deploy loads them permanently.

Usage (from this VM, after reviewing what it will add):
  PAKGPT_HARVEST_INSTALL_ID=<a stable UUID> \\
      python3 tools/harvest_learned.py [--server URL] [--dry-run]
  # then review the diff and push one commit:
  python3 staging/merge-tools/push_single_commit.py "Learn harvest: <n> answers"

This script NEVER pushes, NEVER deletes, NEVER edits an existing
entry — it only appends new learned answers (dedup by trigger) and
new pending questions (dedup by question_norm). The queued questions
it reads are REDACTED (K-1) — nothing raw ever leaves the server.
"""
import json
import os
import sys
import urllib.request

SERVER = os.environ.get(
    "PAKGPT_SERVER_URL",
    "https://pakgpt-server-production.up.railway.app")
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ADDITIONS = os.path.join(REPO, "data", "kb_server_additions.json")
QUEUE = os.path.join(REPO, "data", "learn_queue.jsonl")


def _export(server: str, install_id: str) -> dict:
    url = (server.rstrip("/") + "/v1/learn/export?install_id="
           + install_id)
    req = urllib.request.Request(
        url, headers={"Authorization": "Bearer " + install_id})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.load(resp)


def main() -> int:
    dry = "--dry-run" in sys.argv
    server = SERVER
    for arg in sys.argv[1:]:
        if arg.startswith("--server="):
            server = arg.split("=", 1)[1]
    install_id = os.environ.get("PAKGPT_HARVEST_INSTALL_ID", "").strip()
    if not install_id:
        print("PAKGPT_HARVEST_INSTALL_ID is required "
              "(any stable install UUID).")
        return 2
    data = _export(server, install_id)
    learned = data.get("learned") or []
    pending = data.get("pending") or []

    with open(ADDITIONS, encoding="utf-8") as fh:
        additions = json.load(fh)
    seen_triggers = {str(e.get("trigger", "")).lower()
                     for e in additions}
    new_entries = []
    for rec in learned:
        question = (rec.get("question") or "").strip()
        answer = (rec.get("answer") or "").strip()
        if not question or not answer:
            continue
        if question.lower() in seen_triggers:
            continue
        entry = {"trigger": question, "answer": answer}
        if (rec.get("language") == "ur-Latn"
                and rec.get("answer_ur_latn")):
            entry["answer_ur_latn"] = rec["answer_ur_latn"]
        if rec.get("language") == "ur" and rec.get("answer_ur"):
            entry["answer_ur"] = rec["answer_ur"]
        if rec.get("source"):
            entry["source"] = rec["source"]
        new_entries.append(entry)
        seen_triggers.add(question.lower())

    existing_norms = set()
    try:
        with open(QUEUE, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    existing_norms.add(
                        json.loads(line).get("question_norm") or "")
                except json.JSONDecodeError:
                    continue
    except FileNotFoundError:
        pass
    new_pending = []
    for rec in pending:
        norm = rec.get("question_norm") or ""
        if norm and norm not in existing_norms:
            new_pending.append(rec)
            existing_norms.add(norm)

    print(f"export: {len(learned)} learned, {len(pending)} pending")
    print(f"new KB entries: {len(new_entries)}")
    print(f"new queued questions: {len(new_pending)}")
    if dry:
        for entry in new_entries:
            print("  + KB:", entry["trigger"][:80])
        for rec in new_pending:
            print("  + Q:", (rec.get("question") or "")[:80])
        return 0
    if new_entries:
        additions.extend(new_entries)
        with open(ADDITIONS, "w", encoding="utf-8") as fh:
            json.dump(additions, fh, ensure_ascii=False, indent=1)
            fh.write("\n")
    if new_pending:
        with open(QUEUE, "a", encoding="utf-8") as fh:
            for rec in new_pending:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print("done. Review the diff, then push one commit "
          "(push_single_commit.py).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
