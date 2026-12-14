"""Music genre registry — the fixed genre table, machine-readable.

A genre is servable ONLY after its synth render passes all 8
automatic gates (G1–G8, design §8.1) on this box. All five Stage 1
genres passed: ghazal / pop / lo-fi were rendered in the PoC
(2026-12-14, 8/8 each); folk + cinematic were rendered and gated
by the server writer before this registry went live (2026-12-14
~15:00 PKT, 8/8 each, determinism MD5-verified).

Owner verdict on the PoC tracks (2026-12-14 ~14:53 PKT, voice):
\"dil khush kar diya, kya music banaya hai, main to bilkul impress
hua hoon.\" Stage 0 exit criterion (>=3/4 \"good enough as
background music\") is MET — Stage 1 ships.

Genres are added one at a time after testing (design §4). Qawwali
and naat/hamd are NOT in this table: qawwali needs its own test
design (vocal form, harmonium + tabla + handclaps,
call-and-response); naat/hamd is GATED (design §4 / spec v2 §6).
Do not add them here without their own test pack + gate.

The voice registry is EMPTY at launch (no voices exist yet):
any voice_id on a submit is 422 voice_not_available, exactly as
video's voice handling before its registry existed. Vocals are
the Stage 2 neural engine, not this route.
"""

# genre_id -> spec. Fields: bpm, root (Hz), scale (semitone offsets
# from the tonic), chords (semitone offsets, one chord per bar),
# lead ("bowed" | "pluck"), perc, swing, prompt_keywords (for
# prompt-only mapping), approval (how this genre went live).
GENRES: dict = {
    "ghazal": {
        "bpm": 60, "root": 220.0, "scale": [0, 2, 3, 5, 7, 8, 10],
        "chords": [[0, 3, 7], [-4, 0, 3], [-2, 2, 5], [-4, 0, 3]],
        "lead": "bowed", "perc": "tabla", "swing": 0.0,
        "prompt_keywords": ("ghazal", "gazal", "sarangi", "slow",
                            "soothing", "sufi"),
        "approval": "PoC 2026-12-14 (8/8 gates, 30 s + 60 s tracks); "
                    "owner loved the tracks ~14:53 PKT.",
    },
    "pop": {
        "bpm": 115, "root": 233.08, "scale": [0, 2, 4, 5, 7, 9, 11],
        "chords": [[0, 4, 7], [5, 9, 12], [7, 11, 14], [5, 9, 12]],
        "lead": "pluck", "perc": "dholak", "swing": 0.0,
        "prompt_keywords": ("pop", "dholak", "upbeat", "dance",
                            "fast", "energetic"),
        "approval": "PoC 2026-12-14 (8/8 gates, 30 s track); "
                    "owner loved the tracks ~14:53 PKT.",
    },
    "folk": {
        "bpm": 95, "root": 246.94, "scale": [0, 2, 4, 7, 9],
        "chords": [[0, 4, 7], [-3, 0, 4], [5, 9, 12], [0, 4, 7]],
        "lead": "pluck", "perc": "dholak", "swing": 0.08,
        "prompt_keywords": ("folk", "lok", "algoza", "traditional",
                            "desi", "punjabi folk"),
        "approval": "Server writer gated 2026-12-14 ~15:00 PKT "
                    "(8/8 gates, 30 s, MD5 determinism verified).",
    },
    "lofi": {
        "bpm": 73, "root": 207.65, "scale": [0, 3, 5, 7, 10],
        "chords": [[0, 3, 7, 10], [-4, 0, 3, 7], [-2, 2, 5, 8],
                   [0, 3, 7, 10]],
        "lead": "pluck", "perc": "soft", "swing": 0.12,
        "prompt_keywords": ("lofi", "lo-fi", "lo fi", "chill",
                            "relax", "study", "calm"),
        "approval": "PoC 2026-12-14 (8/8 gates, 30 s track); "
                    "owner loved the tracks ~14:53 PKT.",
    },
    "cinematic": {
        "bpm": 75, "root": 196.00, "scale": [0, 2, 3, 5, 7, 8, 10],
        "chords": [[0, 3, 7], [-4, 0, 3], [3, 7, 10], [-2, 2, 5]],
        "lead": "bowed", "perc": "timpani", "swing": 0.0,
        "prompt_keywords": ("cinematic", "film", "epic", "dramatic",
                            "background score", "orchestral"),
        "approval": "Server writer gated 2026-12-14 ~15:00 PKT "
                    "(8/8 gates, 30 s, MD5 determinism verified).",
    },
}

# No voice registry exists yet (Stage 2 neural engine). Empty by
# design — any voice_id is rejected, never substituted.
VOICES: dict = {}

# Default genre when a prompt names no genre: ghazal (the
# most-requested shape, and the design's example prompt). The job
# record carries the genre used, so the client always shows it.
DEFAULT_GENRE = "ghazal"


def get_genre(genre_id: str) -> dict | None:
    """The spec for a genre_id, or None (unknown / not live)."""
    return GENRES.get(genre_id)


def live_genre_ids() -> list:
    """Genre ids the route serves today (insertion order)."""
    return list(GENRES.keys())


def live_voice_ids() -> list:
    """Voice ids the route serves today — empty until Stage 2."""
    return list(VOICES.keys())


def map_prompt_to_genre(prompt: str) -> str | None:
    """First genre whose keyword appears in the prompt (lowercased),
    or None. Exact keyword match only — a prompt naming no genre
    gets the default, never a replay of a sample track."""
    low = " " + prompt.lower() + " "
    for genre_id, spec in GENRES.items():
        for kw in spec["prompt_keywords"]:
            if (" " + kw.lower() + " ") in low or low.strip() == kw.lower():
                return genre_id
    return None
