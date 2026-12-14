"""Video scene registry — the sample-first gate, machine-readable.

A scene is servable ONLY after: (a) the clip-builder renders it,
(b) the independent verifier passes it with measured numbers,
(c) the parent passes the technical gate, (d) the owner watches it
and answers APPROVED. Until all four are done, the scene is NOT in
APPROVED and submits for it get 422 scene_not_available.

APPROVED is EMPTY at launch (2026-12-14): clip 1 (U2, walk, 6 s)
passed all verifier gates, but owner approval is still pending
(CLIP2-PLAN.md blocker B-CLIP2-1 / B-SB-1 — "Clip-1 owner approval
is STILL pending — no approval is recorded anywhere in staging").
An empty registry is the safe default, not a failure: the route
exists and answers honestly, and U2 enters APPROVED the moment the
owner approves clip 1 (one line: move the record + fill the
approval note).

UPDATE 2026-12-14 ~13:15 PKT — U2 IS NOW APPROVED AND LIVE. The
owner's blanket approval order (voice note ~12:32 PKT, Whisper-
verified: "Approval jaye tel lene... samjho de diya hai. Kaam ko
jaari rakho") covers all pending approvals, including clip 1; the
parent verified the logo-only copy personally (12:34 PKT: P logo
bottom-right corner, no text, 6.000 s, 1280x720, 24 fps). U2 moved
from PENDING to APPROVED on that authority — recorded here, not
assumed.

UPDATE 2026-12-14 ~13:30 PKT — STAGE 2 (prompt-driven, owner order
~13:12 PKT): the registry is now only a CACHE / starting set. A
prompt that parses to exactly a registered scene reuses it; ANY
other prompt renders a NEW dynamic scene (scene_id "dyn_...") via
app/video_prompt.py + video_renderer/render_prompt.py — never 422,
never a replay of the sample clip. Dynamic scenes are NOT
registered here; they are rendered on demand per prompt.

INVISIBLE (owner order ~13:13 PKT): no video button/picker exists
anywhere in the app — the user asks in plain chat and the video is
made; the feature lives INSIDE the engine. The v1.16.16 app
client's scene picker must be REMOVED in v1.16.17 (flagged in
docs/VIDEO-CONTRACT.md for the app builder).

PENDING holds the specs that are built but not yet approved, so the
server can name WHY a scene is unavailable instead of pretending
it does not exist. A PENDING scene is never servable.
"""

# scene_id -> spec. Fields: motion, character lock, camera, default
# duration (s), audio ("silent" | "music-only" | "voiceover"),
# voice_id (None for non-speaking scenes), renderer module,
# verifier function, prompt_keywords (for prompt-only mapping).
APPROVED: dict = {
    "U2": {
        "motion": "walk",
        "character": "Ayaan (16, spiky black hair, dark shalwar kameez, grey cloak)",
        "camera": "side view, single shot, tracking beside the character",
        "duration_s": 6,
        "audio": "silent",
        "voice_id": None,
        "renderer": "render_clip1",
        "verifier": "verify_clip1",
        "prompt_keywords": ("walk", "chalna", "chal", "village", "gaaon",
                            "sunrise", "subah", "path", "rasta", "ayaan"),
        "approval": "2026-12-14 blanket approval (owner voice ~12:32 PKT: "
                    "'samjho de diya hai'); parent-verified logo-only copy "
                    "12:34 PKT (P logo bottom-right corner, no text).",
        "approval_note": "Clip 1 passed all verifier gates (V1–V7, "
                         "2026-12-14); FIRST LIVE SCENE, registered "
                         "2026-12-14 ~13:15 PKT under the owner's blanket "
                         "approval order.",
    },
}

PENDING = {}


def get_scene(scene_id: str) -> dict | None:
    """The approved spec for a scene_id, or None (unknown or not
    yet approved — both are 422 scene_not_available at submit)."""
    return APPROVED.get(scene_id)


def is_approved(scene_id: str) -> bool:
    return scene_id in APPROVED


def live_scene_ids() -> list:
    """Scene ids the server will actually serve (health + app)."""
    return sorted(APPROVED.keys())


def map_prompt_to_scene(prompt: str) -> str | None:
    """Prompt-only mapping: the prompt must match an APPROVED scene
    by keyword. No approved scene matches -> None (422
    scene_not_available). The server never invents a scene."""
    low = (prompt or "").lower()
    best = None
    best_hits = 0
    for sid, spec in APPROVED.items():
        hits = sum(1 for kw in spec.get("prompt_keywords", ())
                   if kw in low)
        if hits > best_hits:
            best, best_hits = sid, hits
    return best if best_hits > 0 else None


def why_not_available(scene_id: str) -> str:
    """Human reason for a 422 (logs only — never a user-facing
    string that leaks the gate)."""
    if scene_id in PENDING:
        return "pending owner approval"
    return "unknown scene"
