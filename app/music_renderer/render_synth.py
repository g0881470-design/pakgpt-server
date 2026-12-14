#!/usr/bin/env python3
"""PakGPT Music Engine — Stage 1 synth renderer (LIVE).

Own code, CPU-only, no model, no vendor, no samples, no copied
melody. Algorithmic composition + additive / Karplus-Strong
synthesis, rendered to 16-bit PCM WAV with numpy + stdlib only.
Vendored from the Stage 0 PoC (staging/new-features/music-engine/
poc/render_synth.py) — merged, not re-derived, by the server
writer 2026-12-14. The genre table here is the single source of
truth for the render; app/music_genres.py carries the same table
for the route (bpm/root/scale/chords/lead/perc/swing must match —
a test asserts they do).

Pipeline: prompt params -> composition plan -> note events
-> synth render -> master (normalize + fades) -> WAV file
-> verify gates (app/music_renderer/verify_music.py).

What it is NOT: it is not a sung song, not a neural model, not
Suno-quality. The lead is a bowed-string APPROXIMATION (additive
harmonics + vibrato), not a sarangi sample. Vocals need the neural
engine (Stage 2, GPU worker) — this renderer deliberately does
not fake them. Jobs carry vocal=False and the result says so.

Deterministic: same prompt + seed -> same audio (seeded RNG).
Genres: ghazal, pop, folk, lofi, cinematic (genre table below).
"""
import argparse
import hashlib
import math
import wave

import numpy as np

SR = 44100

# --- genre table: fixed, owned, no artist names, no copied melodies ---
# scale = semitone offsets from the tonic within one octave.
GENRES = {
    # Slow ghazal: minor, sparse, sarangi-like lead + soft tabla theka.
    "ghazal": {"bpm": 60, "root": 220.0, "scale": [0, 2, 3, 5, 7, 8, 10],
               "chords": [[0, 3, 7], [-4, 0, 3], [-2, 2, 5], [-4, 0, 3]],
               "lead": "bowed", "perc": "tabla", "swing": 0.0},
    # Pakistani pop: major, driving dholak-ish groove.
    "pop": {"bpm": 115, "root": 233.08, "scale": [0, 2, 4, 5, 7, 9, 11],
            "chords": [[0, 4, 7], [5, 9, 12], [7, 11, 14], [5, 9, 12]],
            "lead": "pluck", "perc": "dholak", "swing": 0.0},
    # Folk: major pentatonic-ish, algoza-like bright lead.
    "folk": {"bpm": 95, "root": 246.94, "scale": [0, 2, 4, 7, 9],
             "chords": [[0, 4, 7], [-3, 0, 4], [5, 9, 12], [0, 4, 7]],
             "lead": "pluck", "perc": "dholak", "swing": 0.08},
    # Lo-fi: minor 7ths, soft, swung hats.
    "lofi": {"bpm": 73, "root": 207.65, "scale": [0, 3, 5, 7, 10],
             "chords": [[0, 3, 7, 10], [-4, 0, 3, 7], [-2, 2, 5, 8], [0, 3, 7, 10]],
             "lead": "pluck", "perc": "soft", "swing": 0.12},
    # Cinematic: minor, slow swell, brass-like pad lead.
    "cinematic": {"bpm": 75, "root": 196.00, "scale": [0, 2, 3, 5, 7, 8, 10],
                  "chords": [[0, 3, 7], [-4, 0, 3], [3, 7, 10], [-2, 2, 5]],
                  "lead": "bowed", "perc": "timpani", "swing": 0.0},
}


def midi_freq(root: float, semis: int) -> float:
    return root * (2.0 ** (semis / 12.0))


def note_freq(root: float, scale: list, degree: int, octave: int = 1) -> float:
    """Scale degree (can wander past the octave) -> Hz."""
    octs, idx = divmod(degree, len(scale))
    return midi_freq(root, scale[idx] + 12 * (octs + octave))


def adsr(n: int, sr: int, attack: float, decay: float, sustain: float,
         release: float) -> np.ndarray:
    """Linear ADSR envelope over n samples (times in seconds)."""
    env = np.ones(n)
    a = int(attack * sr)
    d = int(decay * sr)
    r = int(release * sr)
    if a > 0:
        env[:a] = np.linspace(0, 1, a, endpoint=False)
    if d > 0 and a + d <= n:
        env[a:a + d] = np.linspace(1, sustain, d, endpoint=False)
        env[a + d:n - r] = sustain
    if r > 0:
        env[n - r:] = np.linspace(env[n - r - 1] if n - r > 0 else sustain,
                                  0, r)
    return env


def bowed_note(freq: float, dur: float, sr: int, rng: np.random.Generator,
               gain: float = 0.5) -> np.ndarray:
    """Bowed-string approximation: additive saw harmonics with slow
    attack, 5.5 Hz vibrato, slight bow noise. NOT a sarangi sample."""
    n = int(dur * sr)
    t = np.arange(n) / sr
    vib = 1.0 + 0.006 * np.sin(2 * np.pi * 5.5 * t)
    phase = 2 * np.pi * freq * np.cumsum(vib) / sr
    sig = np.zeros(n)
    for h, amp in ((1, 1.0), (2, 0.45), (3, 0.28), (4, 0.16), (5, 0.09)):
        sig += amp * np.sin(h * phase)
    sig /= 1.98
    sig *= adsr(n, sr, attack=min(0.18, dur * 0.3), decay=0.1,
                sustain=0.85, release=min(0.25, dur * 0.3))
    sig += 0.015 * rng.standard_normal(n) * adsr(
        n, sr, 0.05, 0.05, 0.4, 0.1)  # bow noise
    return gain * sig


def pluck_note(freq: float, dur: float, sr: int, gain: float = 0.6) -> np.ndarray:
    """Karplus-Strong plucked string (physical model, no sample)."""
    n = int(dur * sr)
    period = max(2, int(round(sr / freq)))
    rng = np.random.default_rng(int(freq * 1000) % (2 ** 31))
    buf = rng.uniform(-1, 1, period)
    out = np.empty(n)
    idx = 0
    damp = 0.996
    for i in range(n):
        out[i] = buf[idx]
        nxt = buf[(idx + 1) % period]
        buf[idx] = damp * 0.5 * (buf[idx] + nxt)
        idx = (idx + 1) % period
    out *= adsr(n, sr, 0.005, 0.05, 0.7, min(0.3, dur * 0.25))
    return gain * out


def pad_chord(freqs: list, dur: float, sr: int, gain: float = 0.16) -> np.ndarray:
    """Soft detuned pad: two detuned sines per note, slow attack."""
    n = int(dur * sr)
    t = np.arange(n) / sr
    sig = np.zeros(n)
    for f in freqs:
        for det in (-0.15, 0.15):
            sig += np.sin(2 * np.pi * f * (1 + det / 100.0) * t) * 0.5
            sig += 0.25 * np.sin(2 * np.pi * f * 2 * t)
    sig /= max(1, len(freqs))
    sig *= adsr(n, sr, attack=min(0.6, dur * 0.25), decay=0.2,
                sustain=0.8, release=min(0.6, dur * 0.25))
    return gain * sig


def bass_note(freq: float, dur: float, sr: int, gain: float = 0.5) -> np.ndarray:
    n = int(dur * sr)
    t = np.arange(n) / sr
    sig = np.sin(2 * np.pi * freq * t) + 0.3 * np.sin(2 * np.pi * freq * 2 * t)
    sig *= adsr(n, sr, 0.01, 0.05, 0.9, min(0.15, dur * 0.3))
    return gain * sig


def drum_hit(kind: str, sr: int, gain: float = 0.8) -> np.ndarray:
    """Synthesised percussion — no samples. kick: pitch-drop sine;
    tabla-na: resonant burst; hat: highpassed noise; timpani: low boom."""
    rng = np.random.default_rng(1234)
    if kind == "kick":
        n = int(0.22 * sr)
        t = np.arange(n) / sr
        f = 150 * np.exp(-t * 28) + 48
        sig = np.sin(2 * np.pi * np.cumsum(f) / sr)
        sig *= np.exp(-t * 18)
        return gain * sig
    if kind == "timpani":
        n = int(0.5 * sr)
        t = np.arange(n) / sr
        sig = np.sin(2 * np.pi * 82 * t) * np.exp(-t * 6)
        return gain * 0.9 * sig
    if kind == "tabla":
        n = int(0.16 * sr)
        t = np.arange(n) / sr
        sig = (np.sin(2 * np.pi * 220 * t) * 0.7
               + np.sin(2 * np.pi * 330 * t) * 0.3)
        sig *= np.exp(-t * 30)
        sig += 0.25 * rng.standard_normal(n) * np.exp(-t * 90)
        return gain * 0.55 * sig
    if kind == "hat":
        n = int(0.06 * sr)
        noise = rng.standard_normal(n)
        sig = np.diff(np.concatenate([[0.0], noise]))  # crude highpass
        sig *= np.exp(-np.arange(n) / sr * 120)
        return gain * 0.3 * sig
    if kind == "clap":
        n = int(0.12 * sr)
        noise = rng.standard_normal(n)
        sig = noise * np.exp(-np.arange(n) / sr * 55)
        return gain * 0.35 * sig
    raise ValueError(kind)


def compose_plan(genre: str, bpm: float, duration_s: float,
                 seed: int) -> dict:
    """Prompt params -> deterministic composition plan (the part a
    neural model replaces later; the plan shape is the contract)."""
    g = GENRES[genre]
    beat = 60.0 / bpm
    n_beats = int(duration_s / beat)
    rng = np.random.default_rng(seed)
    chords = g["chords"]
    # Melody: random walk on the scale, phrase-shaped (rises, falls),
    # one note per beat, rests on ~15% of beats.
    melody = []
    deg = 3
    for b in range(n_beats):
        if rng.random() < 0.15:
            melody.append(None)
            continue
        deg += int(rng.choice([-2, -1, -1, 0, 1, 1, 2]))
        deg = max(0, min(13, deg))
        melody.append(deg)
    return {"genre": genre, "bpm": bpm, "beat_s": beat, "n_beats": n_beats,
            "chords": chords, "melody_degrees": melody, "seed": seed}


def render(plan: dict, duration_s: float) -> np.ndarray:
    g = GENRES[plan["genre"]]
    sr, beat = SR, plan["beat_s"]
    n = int(duration_s * sr)
    mix = np.zeros(n)
    rng = np.random.default_rng(plan["seed"] + 99)
    n_beats = plan["n_beats"]

    def add(sig: np.ndarray, start_s: float):
        s = int(start_s * sr)
        e = min(n, s + len(sig))
        if e > s:
            mix[s:e] += sig[:e - s]

    # Chords: one chord per 4 beats (one bar), pad + bass root.
    for bar in range(n_beats // 4 + 1):
        chord = plan["chords"][bar % len(plan["chords"])]
        start = bar * 4 * beat
        if start >= duration_s:
            break
        bar_len = min(4 * beat, duration_s - start)
        freqs = [note_freq(g["root"], g["scale"], d, octave=0) for d in chord]
        add(pad_chord(freqs, bar_len, sr), start)
        add(bass_note(freqs[0] / 2, bar_len, sr, gain=0.4), start)
    # Melody (lead) + percussion per beat.
    for b, deg in enumerate(plan["melody_degrees"]):
        start = b * beat
        swing = g["swing"] * beat if b % 2 else 0.0
        if deg is not None:
            f = note_freq(g["root"], g["scale"], deg, octave=1)
            note_dur = min(beat * 1.8, duration_s - start)
            if g["lead"] == "bowed":
                add(bowed_note(f, note_dur, sr, rng), start + swing)
            else:
                add(pluck_note(f, note_dur, sr), start + swing)
        perc = g["perc"]
        if perc == "tabla":
            if b % 4 == 0:
                add(drum_hit("kick", sr, 0.5), start)
            if b % 2 == 1:
                add(drum_hit("tabla", sr), start)
            add(drum_hit("hat", sr, 0.4), start + beat / 2)
        elif perc == "dholak":
            if b % 2 == 0:
                add(drum_hit("kick", sr, 0.7), start)
            add(drum_hit("tabla", sr, 0.8), start + beat / 2)
            if b % 4 == 2:
                add(drum_hit("clap", sr), start)
        elif perc == "soft":
            if b % 4 == 0:
                add(drum_hit("kick", sr, 0.35), start)
            add(drum_hit("hat", sr, 0.5), start + beat / 2)
        elif perc == "timpani":
            if b % 4 == 0:
                add(drum_hit("timpani", sr), start)
    # Master: fade in/out 0.5 s, normalize peak to -1 dBFS.
    fade = int(0.5 * sr)
    mix[:fade] *= np.linspace(0, 1, fade)
    mix[-fade:] *= np.linspace(1, 0, fade)
    peak = np.max(np.abs(mix))
    if peak > 0:
        mix *= (10 ** (-1 / 20.0)) / peak
    return mix


def write_wav(path: str, audio: np.ndarray) -> None:
    pcm = np.clip(audio, -1.0, 1.0)
    pcm16 = (pcm * 32767).astype(np.int16)
    with wave.open(path, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm16.tobytes())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--genre", default="ghazal", choices=list(GENRES))
    ap.add_argument("--bpm", type=float, default=None)
    ap.add_argument("--duration", type=float, default=30)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    g = GENRES[args.genre]
    bpm = args.bpm if args.bpm is not None else g["bpm"]
    plan = compose_plan(args.genre, bpm, args.duration, args.seed)
    audio = render(plan, args.duration)
    write_wav(args.out, audio)
    print("wrote %s genre=%s bpm=%s duration=%.1fs seed=%d peak=%.3f rms=%.4f"
          % (args.out, args.genre, bpm, args.duration, args.seed,
             float(np.max(np.abs(audio))),
             float(np.sqrt(np.mean(audio ** 2)))))


if __name__ == "__main__":
    main()
