"""Verify a rendered clip (vendored + refactored for the server).

Source: pakgpt-server-staging/new-features/video-engine-stage1/
renderer/verify_clip1.py — the staging copy is the dev original;
THIS copy is what Railway runs. The gates (V1–V7) and thresholds
are VERBATIM from the staging script; only the shape changed:
the staging script runs at import and calls sys.exit, while the
server needs a function it can call per job — so the checks are
wrapped in verify_clip(frames_dir, mp4_path, kin_path), which
returns a dict instead of exiting or writing a report file.

Gates (all computed, none eyeballed):
  V1  frame count on disk == 144, all frames non-identical
  V2  ffprobe: duration 6.0 s, 1280x720, 24 fps, H.264, yuv420p,
      144 frames
  V3  flicker gate: no frame mean brightness deviates >25% from
      either neighbour; no fully-black frame
  V4  jerk gate: no frame-to-frame difference spike >3x the median
  V5  motion every second: min consecutive-frame difference > 0
  V6  no-glide: planted foot world-x constant during stance
  V7  walk shape: hip bob, foot lift, root travel, screen travel,
      steps counted
"""
import hashlib
import json
import os
import subprocess

import numpy as np
from PIL import Image


def verify_clip(frames_dir: str, mp4_path: str, kin_path: str,
                expected_frames: int = 144,
                expected_duration: float = 6.0) -> dict:
    """Run V1–V7 on a rendered clip. Returns:
    {"verdict": "pass"|"fail", "foot_slide_px": float,
     "flicker_max_jump_pct": float, "checks": [(name, passed, detail)]}.
    Never raises for a bad clip — a failing gate is a "fail"
    verdict, not an exception. (Missing files / ffprobe errors do
    raise — those are server errors, not gate failures.)
    expected_frames / expected_duration default to the U2 clip
    (144 / 6.0 s); dynamic walk scenes pass their own values —
    the gates are the same, only the length differs."""
    results = []  # (name, passed, detail)

    def check(name, passed, detail):
        results.append((name, bool(passed), detail))

    # ---- V1: frames on disk -------------------------------------------
    names = sorted(f for f in os.listdir(frames_dir)
                   if f.endswith(".png"))
    hashes, sizes = set(), set()
    for n in names:
        p = os.path.join(frames_dir, n)
        sizes.add(os.path.getsize(p))
        with open(p, "rb") as fh:
            hashes.add(hashlib.md5(fh.read()).hexdigest())
    check("V1 frame count = %d" % expected_frames,
          len(names) == expected_frames,
          "%d PNG frames" % len(names))
    check("V1 all frames non-identical",
          len(hashes) == len(names) and len(sizes) > 1,
          "%d distinct md5 hashes / %d distinct file sizes over %d frames"
          % (len(hashes), len(sizes), len(names)))

    # ---- V2: ffprobe ---------------------------------------------------
    probe = json.loads(subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_format", "-show_streams",
         "-of", "json", mp4_path]))
    st = probe["streams"][0]
    fmt = probe["format"]
    check("V2 duration %.1f s" % expected_duration,
          abs(float(fmt["duration"]) - expected_duration) < 0.01,
          "%s s" % fmt["duration"])
    check("V2 resolution 1280x720",
          st["width"] == 1280 and st["height"] == 720,
          "%dx%d" % (st["width"], st["height"]))
    check("V2 fps 24", st["r_frame_rate"] == "24/1", st["r_frame_rate"])
    check("V2 codec H.264 yuv420p",
          st["codec_name"] == "h264" and st["pix_fmt"] == "yuv420p",
          "%s / %s" % (st["codec_name"], st["pix_fmt"]))
    check("V2 frame count %d" % expected_frames,
          int(st["nb_frames"]) == expected_frames,
          "%s frames" % st["nb_frames"])
    size_b = int(fmt["size"])
    check("V2 file size sane", 50000 < size_b < 5000000,
          "%d bytes (%.1f KB)" % (size_b, size_b / 1024))

    # ---- V3/V4/V5: pixel-level motion on the PNG frames ----------------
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
    check("V3 no black flicker (max neighbour brightness jump <= 25%)",
          jump.max() <= 0.25 and means.min() > 5,
          "max jump %.1f%%, darkest frame mean %.1f/255, brightest %.1f"
          % (jump.max() * 100, means.min(), means.max()))
    med = float(np.median(diffs))
    check("V4 no jerk (no frame diff > 3x median)",
          diffs.max() <= 3 * med,
          "max frame diff %.2f vs median %.2f (ratio %.2f)"
          % (diffs.max(), med, diffs.max() / med))
    check("V5 motion in every frame (min consecutive diff > 0)",
          diffs.min() > 0,
          "min diff %.2f, mean diff %.2f over %d frame pairs"
          % (diffs.min(), diffs.mean(), len(diffs)))

    # ---- V6/V7: kinematics (foot plant, hip bob, travel) --------------
    with open(kin_path) as fh:
        kin = json.load(fh)["kinematics"]
    max_dev = 0.0
    for key in ("foot_L", "foot_R"):
        run = []
        for k in kin + [{"frame": 999, key: {"planted": False, "plant_x": 0}}]:
            f = k[key]
            if f["planted"]:
                run.append(f["world_x"])
            else:
                if len(run) > 1:
                    max_dev = max(max_dev, max(run) - min(run))
                run = []
    check("V6 no glide — planted foot world-x deviation = 0",
          max_dev == 0.0,
          "max deviation %.2f px across every stance run (spec limit ±2 px @1080p)"
          % max_dev)
    lifts = [k["hip_lift"] for k in kin]
    foot_lift = max(600.0 - k["foot_L"]["y"] for k in kin)
    foot_lift = max(foot_lift, max(600.0 - k["foot_R"]["y"] for k in kin))
    root_travel = kin[-1]["root_world_x"] - kin[0]["root_world_x"]
    screen_travel = kin[-1]["root_screen_x"] - kin[0]["root_screen_x"]
    contacts = sum(1 for k in kin
                   if (k["foot_L"]["planted"] and k["frame"] % 24 == 0)
                   or (k["foot_R"]["planted"] and k["frame"] % 24 == 12))
    check("V7 hip bob present (lowest at Down, highest at Up)",
          max(lifts) - min(lifts) >= 4.0,
          "hip lift range %.1f px (%.1f%% of 150 px leg)" %
          (max(lifts) - min(lifts), (max(lifts) - min(lifts)) / 150 * 100))
    check("V7 feet lift off the ground during swing",
          foot_lift > 20,
          "max foot lift %.1f px above ground" % foot_lift)
    check("V7 character travels forward (root world-x)",
          root_travel > 1000,
          "root world-x %.0f -> %.0f px (travel %.0f px)"
          % (kin[0]["root_world_x"], kin[-1]["root_world_x"], root_travel))
    check("V7 character screen position changes across the clip",
          screen_travel > 400,
          "root screen-x %.0f -> %.0f px (drift %.0f px left-to-right)"
          % (kin[0]["root_screen_x"], kin[-1]["root_screen_x"], screen_travel))
    check("V7 steps: >= %d full steps visible (one per second)"
          % int(expected_duration),
          contacts >= int(expected_duration),
          "%d foot contacts in %.0f s (%d walk cycles = %d steps)"
          % (contacts, expected_duration, int(expected_duration),
             2 * int(expected_duration)))

    all_pass = all(p for _, p, _ in results)
    return {
        "verdict": "pass" if all_pass else "fail",
        "foot_slide_px": round(float(max_dev), 2),
        "flicker_max_jump_pct": round(float(jump.max()) * 100, 2),
        "checks": results,
    }
