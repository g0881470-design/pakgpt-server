"""Music prompt parsing + safety — prompt -> genre/seed, and the
prompt_not_allowed refusal.

Own engine only. A prompt that names a real singer or a copied
song is refused (422 prompt_not_allowed) rather than passed to
any engine: PakGPT music is original music with invented original
voices, never an imitation of a real person and never a copy of
an existing song (design §10). The denylist below is a first-pass
list of the most-requested names/titles, not an exhaustive index
of the world's music — it is checked by substring, case-folded,
and it is deliberately short so a false positive (e.g. a common
word inside a name) stays unlikely. Song-title detection beyond
these iconic titles is a later stage, not assumed here.
"""
import hashlib

from . import music_genres as genres

# Real singers whose name in a prompt means "imitate this person"
# — refused. Invented PakGPT voices (Noor / Veer / Sahir / Meher)
# are the only voices the engine may ever name, and only once the
# Stage 2 voice registry exists.
_BLOCKED_SINGERS = (
    # Pakistani
    "atif aslam", "rahat fateh ali khan", "nusrat fateh ali khan",
    "ali zafar", "momina mustehsan", "abida parveen", "mehdi hassan",
    "ghulam ali", "noor jehan", "farida khanam", "hadika kiani",
    "bilal khan", "shafqat amanat ali",
    # Indian / Bollywood
    "arijit singh", "lata mangeshkar", "kishore kumar",
    "mohammed rafi", "asha bhosle", "shreya ghoshal",
    "sonu nigam", "udit narayan", "alka yagnik",
    # International
    "taylor swift", "ed sheeran", "adele", "beyonce", "justin bieber",
    "ariana grande", "bruno mars", "coldplay", "the beatles",
    "michael jackson", "elvis presley", "freddie mercury",
)

# Iconic song titles — a prompt asking for one of these by name is
# a request for a copy, not an original. Kept ONLY to titles that
# are unambiguous as song names: an ordinary word or phrase that
# also happens to be a song title (\"mohabbat\", \"tere bin\",
# \"kabhi kabhi\") is deliberately NOT on this list, because it
# would refuse ordinary prompts.
_BLOCKED_TITLES = (
    "tum hi ho", "dil diyan gallan", "lag ja gale",
    "aaj jaane ki zid na karo",
    "bohemian rhapsody", "shape of you", "let it be",
    "imagine", "hotel california",
)


def prompt_not_allowed(prompt: str) -> str | None:
    """The blocked name/title found in the prompt, or None.

    Returns the matched string (for the 422 detail / logs only —
    never echoed to the user as a song offer)."""
    low = " " + prompt.lower() + " "
    for name in _BLOCKED_SINGERS:
        if (" " + name + " ") in low or low.strip() == name:
            return name
    for title in _BLOCKED_TITLES:
        if (" " + title + " ") in low:
            return title
    return None


def derive_seed(prompt: str) -> int:
    """Stable seed from the prompt hash (same prompt -> same audio
    when no seed is given — the determinism gate G8)."""
    digest = hashlib.sha256(prompt.encode("utf-8")).hexdigest()
    return int(digest[:8], 16) % 100_000


def parse_prompt(prompt: str, genre: str | None = None,
                 duration_s: int | None = None) -> dict:
    """Prompt (+ optional explicit genre) -> render params.

    Explicit genre wins; otherwise the prompt's genre keyword
    wins; otherwise the default genre (ghazal). The resolved genre
    is always recorded on the job, so the client can show it.
    Duration is honoured as requested (15-180 s, validated by the
    route); the synth renders any length in that range."""
    if genre is not None:
        resolved = genre
        source = "explicit"
    else:
        mapped = genres.map_prompt_to_genre(prompt)
        if mapped is not None:
            resolved, source = mapped, "prompt"
        else:
            resolved, source = genres.DEFAULT_GENRE, "default"
    return {"genre": resolved, "genre_source": source,
            "duration_s": duration_s or 60}


def music_summary(params: dict) -> str:
    """One-line summary of a music job's params (logs/status)."""
    return "%s %ss" % (params["genre"], params["duration_s"])
