"""Generic gates for dynamic (non-walk) scenes — standing, and any
future motion that has no foot-plant kinematics.

Same return shape as verify_clip1.verify_clip:
{"verdict": "pass"|"fail", "foot_slide_px": 0.0,
 "flicker_max_jump_pct": float, "checks": [...]}.

Gates (all computed, none eyeballed):
  G1  frame count on disk == 24 * duration, all frames distinct
  G2  ffprobe: duration, 1280x720, 24 fps, H.264, yuv420p, frames
  G3  no black flicker (max neighbour brightness jump <= 25%)
  G4  no jerk — ABSOLUTE threshold (max frame diff <= 2.0/255):
      the ratio gate (V4) misfires on near-static scenes, where the
      median diff is tiny and any mouth/breath change breaks the
      ratio (clip 2's V4 lesson: absolute change was 0.17%).
  G5  motion in every frame (min consecutive diff > 0)
  G6  breathing present (hip_y range >= 1.0 px in kinematics)
"""
import hashlib
import json
import os
import subprocess

import numpy as np
from PIL import Image


def verify_generic(frames_dir: str, mp4_path: str, kin_path: str,
                   expected_frames: int, expected_duration: float) -> dict:
    results = []

    def check(name, passed, detail):
        results.append((name, bool(passed), detail))

    names = sorted(f for f in os.listdir(frames_dir)
                   if f.endswith(".png"))
    hashes, sizes = set(), set()
    for n in names:
        p = os.path.join(frames_dir, n)
        sizes.add(os.path.getsize(p))
        with open(p, "rb") as fh:
            hashes.add(hashlib.md5(fh.read()).hexdigest())
    check("G1 frame count = %d" % expected_frames,
          len(names) == expected_frames, "%d PNG frames" % len(names))
    check("G1 all frames non-identical",
          len(hashes) == len(names) and len(sizes) > 1,
          "%d distinct md5 hashes / %d distinct file sizes over %d frames"
          % (len(hashes), len(sizes), len(names)))

    probe = json.loads(subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_format", "-show_streams",
         "-of", "json", mp4_path]))
    st = probe["streams"][0]
    fmt = probe["format"]
    check("G2 duration %.1f s" % expected_duration,
          abs(float(fmt["duration"]) - expected_duration) < 0.01,
          "%s s" % fmt["duration"])
    check("G2 resolution 1280x720",
          st["width"] == 1280 and st["height"] == 720,
          "%dx%d" % (st["width"], st["height"]))
    check("G2 fps 24", st["r_frame_rate"] == "24/1", st["r_frame_rate"])
    check("G2 codec H.264 yuv420p",
          st["codec_name"] == "h264" and st["pix_fmt"] == "yuv420p",
          "%s / %s" % (st["codec_name"], st["pix_fmt"]))
    check("G2 frame count %d" % expected_frames,
          int(st["nb_frames"]) == expected_frames,
          "%s frames" % st["nb_frames"])
    size_b = int(fmt["size"])
    check("G2 file size sane", 50000 < size_b < 5000000,
          "%d bytes (%.1f KB)" % (size_b, size_b / 1024))

    means, diffs = [], []
    prev = None
    for n in names:
        a = np.asarray(Image.open(os.path.join(frames_dir, n)).convert("L"),
                       dtype=np.float32)
        means.append(float(a.mean()))
        if prev is not None:
            diffs.append(float(np.abs(a - prev).mean()))
        prev = a
    means = np.array(means)
    diffs = np.array(diffs)
    jump = np.abs(means[1:-1] - means[:-2]) / np.maximum(means[:-2], 1e-6)
    jump = np.maximum(
        jump,
        np.abs(means[1:-1] - means[2:]) / np.maximum(means[2:], 1e-6))
    check("G3 no black flicker (max neighbour brightness jump <= 25%)",
          jump.max() <= 0.25 and means.min() > 5,
          "max jump %.1f%%, darkest frame mean %.1f/255, brightest %.1f"
          % (jump.max() * 100, means.min(), means.max()))
    check("G4 no jerk (max frame diff <= 2.0/255, absolute)",
          diffs.max() <= 2.0,
          "max frame diff %.2f/255, median %.2f" % (diffs.max(),
                                                    float(np.median(diffs))))
    check("G5 motion in every frame (min consecutive diff > 0)",
          diffs.min() > 0,
          "min diff %.2f, mean diff %.2f over %d frame pairs"
          % (diffs.min(), diffs.mean(), len(diffs)))

    with open(kin_path) as fh:
        kin = json.load(fh)["kinematics"]
    hips = [k["hip_y"] for k in kin]
    check("G6 breathing present (hip_y moves)",
          max(hips) - min(hips) >= 1.0,
          "hip_y range %.1f px over %d frames"
          % (max(hips) - min(hips), len(kin)))

    all_pass = all(p for _, p, _ in results)
    return {
        "verdict": "pass" if all_pass else "fail",
        "foot_slide_px": 0.0,
        "flicker_max_jump_pct": round(float(jump.max()) * 100, 2),
        "checks": results,
    }
