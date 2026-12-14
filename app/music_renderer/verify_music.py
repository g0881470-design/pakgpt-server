"""Music verify gates — automatic gates G1–G7 on the CLEAN master.

Design §8.1: every track, no human, on the clean master before
it is served. A failed gate is never served, never patched into
a pass. G8 (determinism — same prompt + seed = byte-identical
WAV) is verified by test, not per job (re-rendering every job
would double the render cost for a property the renderer proves
by construction + test). G9–G11 are vocal/neural gates — not
applicable to the synth engine, recorded as such on the job.

Gates (from the PoC verifier, staging poc/verify_poc.py):
  G1 format: mono 16-bit PCM, 44,100 Hz
  G2 duration within 0.1 s of target
  G3 not silent: <10% of 100 ms windows below -50 dBFS
  G4 no clipping: 0 samples at full scale
  G5 headroom: peak <= -1 dBFS
  G6 loudness: RMS in [-30, -8] dBFS
  G7 DC offset: |mean| < 0.01
  G8 not constant / not all-zero: std > 1e-4

(Design §8.1 numbers these G1–G8 with format first and
not-constant last; the list above keeps that numbering: G1
format, G2 duration, G3 silence, G4 clipping, G5 headroom,
G6 loudness, G7 DC, G8 not-constant.)
"""
import json
import subprocess
import wave

import numpy as np

SR = 44100


def load_wav(path: str):
    """(audio float64 mono, sample_rate, channels, sampwidth)."""
    with wave.open(path, "rb") as wf:
        ch, sw, sr, n = (wf.getnchannels(), wf.getsampwidth(),
                         wf.getframerate(), wf.getnframes())
        raw = wf.readframes(n)
    if sw != 2:
        raise ValueError("expected 16-bit PCM, got %d bytes" % sw)
    audio = np.frombuffer(raw, dtype=np.int16).astype(np.float64) / 32768.0
    if ch == 2:
        audio = audio.reshape(-1, 2).mean(axis=1)
    return audio, sr, ch, sw


def verify_wav(path: str, duration_s: float) -> dict:
    """Gates G1–G8 on a WAV master. Returns a checks dict with a
    verdict and the measured numbers (never just a boolean)."""
    audio, sr, ch, sw = load_wav(path)
    dur = len(audio) / sr if sr else 0.0
    peak = float(np.max(np.abs(audio))) if len(audio) else 0.0
    rms = float(np.sqrt(np.mean(audio ** 2))) if len(audio) else 0.0
    dc = float(np.mean(audio)) if len(audio) else 0.0
    clipped = int(np.sum(np.abs(audio) >= 0.999)) if len(audio) else 0
    win = int(sr * 0.1)
    nw = len(audio) // win if win else 0
    if nw:
        wrms = np.sqrt(np.mean(audio[:nw * win].reshape(nw, win) ** 2,
                               axis=1))
        silent_frac = float(np.mean(wrms < 10 ** (-50 / 20.0)))
    else:
        silent_frac = 1.0
    loud_db = 20 * np.log10(rms) if rms > 0 else -999.0
    std = float(np.std(audio)) if len(audio) else 0.0
    checks = [
        ("format: mono 16-bit PCM, 44100 Hz",
         ch == 1 and sw == 2 and sr == 44100),
        ("duration within 0.1 s of target", abs(dur - duration_s) < 0.1),
        ("no silence: <10% silent windows", silent_frac < 0.10),
        ("no clipping: 0 samples at full scale", clipped == 0),
        ("peak <= -1 dBFS (headroom)", peak <= 10 ** (-1 / 20.0) + 1e-6),
        ("RMS loudness in [-30, -8] dBFS", -30 <= loud_db <= -8),
        ("DC offset < 0.01", abs(dc) < 0.01),
        ("not all-zero / not constant", std > 1e-4),
    ]
    failed = [name for name, passed in checks if not passed]
    return {
        "verdict": "pass" if not failed else "fail",
        "failed": failed,
        "duration_s": round(dur, 3),
        "sample_rate": sr,
        "channels": ch,
        "peak_dbfs": round(20 * np.log10(peak), 1) if peak > 0 else -999.0,
        "rms_dbfs": round(loud_db, 1),
        "clipped_samples": clipped,
        "silent_pct": round(silent_frac * 100, 1),
        "dc_offset": round(dc, 5),
    }


def verify_mp3(path: str, duration_s: float) -> dict:
    """Delivery-format check on the encoded MP3 (ffprobe): mp3
    codec, 44,100 Hz, mono, duration within 0.1 s of target."""
    try:
        out = subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_format", "-show_streams",
             "-of", "json", path], timeout=60)
        info = json.loads(out)
        stream = info["streams"][0]
        dur = float(info["format"]["duration"])
        ok = (stream.get("codec_name") == "mp3"
              and int(stream.get("sample_rate", 0)) == 44100
              and int(stream.get("channels", 0)) == 1
              and abs(dur - duration_s) < 0.1)
        return {"verdict": "pass" if ok else "fail",
                "codec": stream.get("codec_name"),
                "sample_rate": int(stream.get("sample_rate", 0)),
                "channels": int(stream.get("channels", 0)),
                "duration_s": round(dur, 3)}
    except Exception as exc:  # noqa: BLE001 - a failed check, not a crash
        return {"verdict": "fail", "error": "%s: %s" % (type(exc).__name__, exc)}
