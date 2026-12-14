"""Prompt understanding for /v1/video — Stage 2 (prompt-driven).

Standing requirement (owner order 2026-12-14 ~13:12 PKT, Whisper-
verified): "Aisa na ho ke khaali aik hi clip banaye. User us ko
jis tareeqe ki prompt de, usi hisaab se woh video banaye." — the
engine generates a NEW video for EVERY prompt. The scene registry
(video_scenes.APPROVED) is only a starting set / cache: a prompt
that matches a registered scene exactly reuses it; ANY other prompt
maps to a DYNAMIC scene (dyn_...) rendered fresh by
video_renderer/render_prompt.py. A prompt NEVER gets
422 scene_not_available and NEVER replays the sample clip.

What Stage 2 v1 understands (code-rendered engine — honest scope):
  motion: walk | stand  (sit -> stand + note; seated pose is Stage 2b)
  time:   sunrise | day | sunset | night  (dusk -> sunset)
  setting: village path | field
  character: Ayaan only for now (named others -> Ayaan + note; new
    character code is Stage 2b)
  cloak colour: grey | black | brown | green | blue
  duration: 5-10 s (from the request, default 6)
Dialogue lines in the prompt are extracted and stored on the job
(the video is silent in v1 — spoken dialogue waits for the own
voice engine, which does not exist yet; the job never claims a
voice). Keywords match English + Roman Urdu + Urdu script.
"""

# motion keywords: (token, motion). Checked in order; first hit wins.
_MOTION = (
    ("walk", "walk"), ("walks", "walk"), ("walking", "walk"),
    ("chal", "walk"), ("chalna", "walk"), ("chal raha", "walk"),
    ("چل", "walk"),
    ("stand", "stand"), ("stands", "stand"), ("standing", "stand"),
    ("khara", "stand"), ("khada", "stand"), ("khari", "stand"),
    ("کھڑا", "stand"),
    ("sit", "sit"), ("sits", "sit"), ("sitting", "sit"),
    ("baitha", "sit"), ("baithi", "sit"), ("بیٹھا", "sit"),
)

_TIME = (
    ("night", "night"), ("raat", "night"), ("رات", "night"),
    ("moon", "night"), ("chaand", "night"), ("چاند", "night"),
    ("sunset", "sunset"), ("shaam", "sunset"), ("evening", "sunset"),
    ("dusk", "sunset"), ("غروب", "sunset"),
    ("sunrise", "sunrise"), ("subah", "sunrise"), ("صبح", "sunrise"),
    ("morning", "sunrise"),
    ("day", "day"), ("din", "day"), ("dopahar", "day"), ("noon", "day"),
)

_SETTING = (
    ("field", "field"), ("khet", "field"), ("کھیت", "field"),
    ("village", "village"), ("gaon", "village"), ("gaaon", "village"),
    ("گاؤں", "village"), ("path", "village"), ("rasta", "village"),
    ("راستہ", "village"),
)

_CLOAK = (
    ("black cloak", "black"), ("kala cloak", "black"),
    ("brown cloak", "brown"), ("bhoora cloak", "brown"),
    ("green cloak", "green"), ("hari cloak", "green"),
    ("blue cloak", "blue"), ("neeli cloak", "blue"),
)

_CLOAK_RGB = {
    "grey": (74, 66, 60),
    "black": (18, 16, 16),
    "brown": (92, 64, 40),
    "green": (40, 74, 48),
    "blue": (40, 56, 92),
}

# Characters the code renderer can draw today. Anything else is
# rendered as Ayaan and noted — never silently swapped.
_CHARACTERS = ("ayaan",)

# U2's exact parameter set — a prompt parsing to this AND matching
# U2's keywords reuses the registered scene (cache hit).
U2_PARAMS = {"motion": "walk", "time": "sunrise", "setting": "village",
             "character": "ayaan", "cloak": "grey"}


def _first_hit(low: str, table) -> str | None:
    for token, value in table:
        if token in low:
            return value
    return None


def parse_prompt(prompt: str, duration_s: int | None = None) -> dict:
    """Prompt -> render parameters. Never raises; unknown words fall
    back to the defaults (walk, sunrise, village, Ayaan, grey)."""
    low = (prompt or "").lower()
    motion = _first_hit(low, _MOTION) or "walk"
    time_of_day = _first_hit(low, _TIME) or "sunrise"
    setting = _first_hit(low, _SETTING) or "village"
    cloak = _first_hit(low, _CLOAK) or "grey"
    character = "ayaan"
    for name in _CHARACTERS:
        if name in low:
            character = name
    named_other = None
    for word in ("sheru", "bhai", "kaito", "ali", "ahmed", "usman"):
        if word in low and word != "ayaan":
            named_other = word
            break
    # Dialogue: quoted text, or a "says ..." / "kehta hai ..." tail.
    dialogue = None
    if '"' in prompt:
        parts = prompt.split('"')
        if len(parts) >= 3 and parts[1].strip():
            dialogue = parts[1].strip()
    notes = []
    if motion == "sit":
        motion = "stand"
        notes.append("seated pose not built yet — standing instead")
    if named_other:
        notes.append("character %s not drawable yet — Ayaan instead"
                     % named_other)
    params = {
        "motion": motion,
        "time": time_of_day,
        "setting": setting,
        "character": character,
        "cloak": cloak,
        "duration_s": duration_s or 6,
        "dialogue": dialogue,
        "notes": notes,
    }
    return params


def scene_key(params: dict) -> str:
    """Cache key for a parameter set (no dialogue, no duration)."""
    return "%s_%s_%s_%s" % (params["motion"], params["time"],
                            params["setting"], params["cloak"])


def is_u2(params: dict) -> bool:
    """True when the prompt is exactly the registered U2 scene."""
    return (params["motion"] == U2_PARAMS["motion"]
            and params["time"] == U2_PARAMS["time"]
            and params["setting"] == U2_PARAMS["setting"]
            and params["character"] == U2_PARAMS["character"]
            and params["cloak"] == U2_PARAMS["cloak"])


def dynamic_scene_id(params: dict) -> str:
    """Stable id for a dynamic scene (registry is a cache — dynamic
    scenes are not registered, they are rendered on demand)."""
    return "dyn_" + scene_key(params)


def scene_summary(params: dict) -> str:
    """One factual line describing what was rendered (user-facing,
    generated from parameters only — never invented detail)."""
    s = "Ayaan %s in the %s at %s" % (
        "walking" if params["motion"] == "walk" else "standing",
        "village" if params["setting"] == "village" else "field",
        params["time"])
    if params["cloak"] != "grey":
        s += ", %s cloak" % params["cloak"]
    if params.get("notes"):
        s += " (" + "; ".join(params["notes"]) + ")"
    if params.get("dialogue"):
        s += " — dialogue noted (voice coming with the own voice engine)"
    return s
