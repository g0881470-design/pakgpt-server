# Vendored into the PakGPT server repo (owner order 2026-12-14 ~12:41 PKT:
# /v1/video serves this own engine). Source: pakgpt-server-staging/
# new-features/video-engine-stage1/renderer/render_clip1.py — the staging
# copy is the dev original; THIS copy is what Railway runs. Keep the two
# in sync when the renderer changes; the server worker imports this module
# and overrides its OUT_DIR/FRAMES_DIR/KIN_PATH globals per job, then
# calls main(). No functional change was made to the vendored script.
#!/usr/bin/env python3
"""
PakGPT Video Engine — Stage 1, Clip 1 (renderer)
================================================
Battery case: U2 — Walking, outdoor, no dialogue (walk-cycle baseline).
  Scene: Ayaan (16, spiky black hair, dark shalwar kameez, grey cloak)
  walks along a village path at sunrise, fields on both sides, dust
  rising at his feet. Side view, single shot, one character, one action.
  Picture-only (voice is the separate own-voice track, not ready).

Own engine ONLY: every frame is drawn in code (Python PIL + numpy).
No third-party video tool, no vendor picture/audio, no paid service,
no slides — every second is generated motion.

Walk-cycle rules (video_lipsync_walkcycle_spec.md §3):
  * 24-frame cycle (1 s at 24 fps), 4 poses: Contact / Down / Passing / Up.
  * Foot PLANTED during stance: foot world-x is constant from Contact
    until toe lift-off (root-motion matching, §3.3 method 2). No gliding.
  * Hip lowest at Down, highest at Up; bob 3-5% of leg length.
  * Arms swing opposite the legs. Foot roll: heel-strike toe-up 20 deg,
    flat by Down, heel-up 30 deg at lift-off.
  * 6 s clip = 6 cycles = 12 steps (>= 6 steps required by U2).

Camera: single shot, tracking beside the character (battery U2 camera),
framing fixed — no cuts, no zoom. Background layers scroll at different
parallax factors (sky 0, hills 0.25, far trees 0.45, mid trees 0.7,
ground/path 1.0). The character drifts left-to-right across the frame
while the camera tracks at 55% of his speed.

Output:
  frames  -> output/clip1-frames/frame_%04d.png  (144 frames, 1280x720)
  kinematics log -> output/clip1-kinematics.json (per-frame foot/hip/root
                    positions, used by the verification script)
Character: 2D silhouette-style Ayaan (dark silhouette against sunrise).
No text overlays, no watermark, no logo.
"""

import json
import math
import os
import random
import sys
import time

import numpy as np
from PIL import Image, ImageDraw

# ---------------------------------------------------------------- settings
W, H = 1280, 720
FPS = 24
DUR_S = 6
N_FRAMES = FPS * DUR_S            # 144
GROUND_Y = 600                    # ground line (feet land here)
CYCLE = 24                        # frames per walk cycle (1 s)
STANCE_FRAMES = 15                # frames a foot stays planted per cycle
STEP_LEN = 95.0                   # px between alternating foot plants
STRIDE = 2 * STEP_LEN             # px between same-foot plants
SPEED = STRIDE / CYCLE            # root advance px/frame = 7.9167
ROOT_X0 = 200.0                   # root world-x at frame 0
CAM_FACTOR = 0.55                 # camera tracks at 55% of root speed
LEG_THIGH, LEG_SHIN = 78.0, 74.0  # leg segment lengths (leg ~150 px)
HIP_H = 148.0                     # hip height above ground (straight leg)
BOB_AMP = 6.0                     # hip bob total travel (4% of leg length)

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(HERE, "..", "output")
FRAMES_DIR = os.path.join(OUT_DIR, "clip1-frames")
KIN_PATH = os.path.join(OUT_DIR, "clip1-kinematics.json")

# Character colours (silhouette style — dark figure vs sunrise)
C_NEAR = (22, 14, 10)             # near limbs / torso
C_FAR = (46, 32, 24)              # far limbs (depth cue)
C_CLOAK = (74, 66, 60)            # grey cloak (battery U2 character note)
C_HAIR = (16, 10, 8)
C_DUST = (214, 178, 132)

rng = random.Random(42)


# ---------------------------------------------------------------- helpers
def smoothstep(u):
    u = max(0.0, min(1.0, u))
    return u * u * (3 - 2 * u)


def ik_2bone(hx, hy, tx, ty, l1, l2, knee_forward=True):
    """Return knee (kx, ky) for a 2-bone limb hip->target. Knee points
    forward (walking direction) for legs, backward for arms."""
    dx, dy = tx - hx, ty - hy
    d = math.hypot(dx, dy)
    d = min(d, l1 + l2 - 0.01)
    d = max(d, abs(l1 - l2) + 0.01)
    a = math.atan2(dy, dx)
    cos_a = (l1 * l1 + d * d - l2 * l2) / (2 * l1 * d)
    ang = math.acos(max(-1.0, min(1.0, cos_a)))
    ka = a - ang if knee_forward else a + ang
    return hx + l1 * math.cos(ka), hy + l1 * math.sin(ka)


def rot_point(cx, cy, x, y, deg):
    """Rotate (x, y) around (cx, cy) by deg (screen coords, y down)."""
    r = math.radians(deg)
    c, s = math.cos(r), math.sin(r)
    return cx + (x - cx) * c - (y - cy) * s, cy + (x - cx) * s + (y - cy) * c


def limb(draw, x0, y0, x1, y1, x2, y2, width, color):
    """Two-segment limb with rounded joints."""
    draw.line([(x0, y0), (x1, y1)], fill=color, width=width)
    draw.line([(x1, y1), (x2, y2)], fill=color, width=width)
    r = width // 2
    for (x, y) in ((x0, y0), (x1, y1), (x2, y2)):
        draw.ellipse([x - r, y - r, x + r, y + r], fill=color)


def tree_hash(i):
    """Deterministic pseudo-random in [0, 1) from an integer index."""
    x = (i * 2654435761) % (2 ** 32)
    x ^= x >> 13
    x = (x * 1274126177) % (2 ** 32)
    return (x % 10000) / 10000.0


# ---------------------------------------------------------------- sky (precomputed once)
def build_sky():
    """Sunrise gradient + sun + glow, as one static image (parallax 0)."""
    # vertical gradient stops: (y, rgb)
    stops = [
        (0.00, (26, 16, 58)),     # deep indigo top
        (0.30, (94, 46, 92)),     # purple-pink
        (0.55, (196, 88, 66)),    # orange-pink
        (0.75, (240, 150, 60)),   # gold-orange
        (1.00, (250, 196, 96)),   # horizon gold
    ]
    ys = np.linspace(0, 1, H)
    img = np.zeros((H, W, 3), dtype=np.uint8)
    for ch in range(3):
        vals = np.interp(
            ys,
            [s[0] for s in stops],
            [s[1][ch] for s in stops],
        )
        img[:, :, ch] = np.repeat(vals[:, None], W, axis=1)
    sky = Image.fromarray(img, "RGB")
    d = ImageDraw.Draw(sky, "RGBA")
    # sun glow + disc (fixed screen position — sky layer never scrolls)
    sun_x, sun_y, sun_r = 980, 400, 46
    for r, alpha in ((180, 26), (130, 40), (90, 60)):
        d.ellipse([sun_x - r, sun_y - r, sun_x + r, sun_y + r],
                  fill=(255, 190, 90, alpha))
    d.ellipse([sun_x - sun_r, sun_y - sun_r, sun_x + sun_r, sun_y + sun_r],
              fill=(255, 226, 150, 255))
    return sky


def build_cloud():
    """One soft cloud sprite (transparent)."""
    img = Image.new("RGBA", (260, 70), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    for (cx, cy, rx, ry) in ((60, 45, 55, 18), (120, 35, 70, 24),
                             (190, 48, 60, 18), (140, 50, 80, 16)):
        d.ellipse([cx - rx, cy - ry, cx + rx, cy + ry],
                  fill=(255, 220, 200, 60))
    return img


def build_treeline(width, base_y, height, color, seed):
    """A wide strip of distant tree silhouettes (tiles horizontally)."""
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    r = random.Random(seed)
    x = -20
    while x < width + 20:
        tw = r.randint(50, 110)
        th = r.randint(int(height * 0.45), height)
        cx = x + tw // 2
        d.ellipse([cx - tw // 2, base_y - th, cx + tw // 2,
                   base_y + 10], fill=color + (255,))
        d.rectangle([cx - 4, base_y - th // 3, cx + 4, base_y + 10],
                    fill=color + (255,))
        x += r.randint(35, 70)
    return img


def build_hills(width, height, color):
    """Rolling hill silhouette strip (tiles horizontally)."""
    img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    pts = [(0, height)]
    x = 0
    while x <= width:
        pts.append((x, height - 40 - 45 * math.sin(x / 260.0)
                    - 20 * math.sin(x / 97.0 + 1.3)))
        x += 20
    pts.append((width, height))
    d.polygon(pts, fill=color + (255,))
    return img


SKY = build_sky()
CLOUD = build_cloud()
HILLS = build_hills(1280, 130, (58, 34, 64))
TREELINE = build_treeline(1280, 120, 90, (34, 58, 38), 7)
CLOUDS = [(150, 90, 1.0), (620, 150, 0.7), (1050, 70, 1.2)]  # x, y, scale

# mid-tree world layout: spacing 260 px, deterministic jitter/height
MID_TREES = []
for i in range(-2, 40):
    j = tree_hash(i)
    MID_TREES.append({
        "wx": i * 260 + j * 120,
        "h": 130 + tree_hash(i + 100) * 90,
        "w": 70 + tree_hash(i + 200) * 50,
        "shade": (26 + int(tree_hash(i + 300) * 14),
                  58 + int(tree_hash(i + 400) * 16),
                  28 + int(tree_hash(i + 500) * 10)),
    })

# path stones + grass tufts (world positions, parallax 1.0)
STONES = [(i * 173 + tree_hash(i + 600) * 90, 612 + tree_hash(i + 700) * 90)
          for i in range(40)]
TUFTS = [(i * 97 + tree_hash(i + 800) * 55, 668 + tree_hash(i + 900) * 45)
         for i in range(60)]


# ---------------------------------------------------------------- gait
def foot_state(frame, offset):
    """Foot world position for one foot.

    offset: contact frame of this foot within the cycle (0 = left, 12 = right).
    Returns (world_x, y, angle_deg, planted_bool, plant_x).
    Stance (frames 0-14 of the foot's cycle): world_x is EXACTLY the plant
    position — the foot does not move while planted (no glide).
    Swing (frames 15-23): smoothstep travel to the next plant, with lift.
    """
    rel = frame - offset
    k = rel // CYCLE
    qf = rel % CYCLE
    contact_frame = offset + k * CYCLE
    plant_x = ROOT_X0 + SPEED * contact_frame + STEP_LEN / 2.0
    if qf < STANCE_FRAMES:
        sq = qf / STANCE_FRAMES
        angle = 20.0 - 50.0 * sq      # +20 heel-strike toe-up -> -30 heel-up
        return plant_x, float(GROUND_Y), angle, True, plant_x
    u = (qf - STANCE_FRAMES) / (CYCLE - STANCE_FRAMES)
    s = smoothstep(u)
    x = plant_x + STRIDE * s
    y = GROUND_Y - 38.0 * math.sin(math.pi * u)
    angle = -30.0 + 50.0 * s          # heel-up -> toe-up at next contact
    return x, y, angle, False, plant_x


def draw_shoe(draw, fx, fy, angle_deg, color):
    """Shoe polygon rotated about the ankle point (fx, fy-4)."""
    cx, cy = fx, fy - 4
    pts = [(fx - 10, fy - 9), (fx + 17, fy - 9), (fx + 17, fy),
           (fx - 10, fy)]
    rp = [rot_point(cx, cy, x, y, -angle_deg) for (x, y) in pts]
    draw.polygon(rp, fill=color)


def draw_character(draw, frame, root_wx, cam_x, hip_y, foot_l, foot_r):
    """Silhouette Ayaan, side view facing right. Screen x = world - cam."""
    p = (frame % CYCLE) / CYCLE
    root_sx = root_wx - cam_x
    hip_x = root_sx
    lean = 5.0  # slight forward lean (deg, visual only)
    sh_x = hip_x + 12            # shoulder x (leaned forward)
    sh_y = hip_y - 100           # shoulder y

    # --- cloak (behind torso): flares back, sways once per step
    sway = 6.0 * math.sin(2 * math.pi * p)
    cloak = [(sh_x - 12, sh_y + 6), (sh_x + 6, sh_y + 10),
             (hip_x - 6, hip_y + 34), (hip_x - 58 + sway, hip_y + 42),
             (hip_x - 40 + sway * 0.5, hip_y - 20)]
    draw.polygon(cloak, fill=C_CLOAK)

    # --- far leg (right foot) then near leg (left foot): IK thigh+shin
    for (fx, fy, angle, _planted, _px), color in (
            (foot_r, C_FAR), (foot_l, C_NEAR)):
        ankle_x, ankle_y = fx - cam_x, fy - 12
        kx, ky = ik_2bone(hip_x, hip_y, ankle_x, ankle_y,
                          LEG_THIGH, LEG_SHIN, knee_forward=True)
        limb(draw, hip_x, hip_y, kx, ky, ankle_x, ankle_y, 15, color)
        draw_shoe(draw, fx - cam_x, fy, angle, color)

    # --- kameez torso (shoulders to knees)
    torso = [(sh_x - 17, sh_y), (sh_x + 19, sh_y + 6),
             (hip_x + 26, hip_y - 16), (hip_x - 22, hip_y - 12)]
    draw.polygon(torso, fill=C_NEAR)

    # --- arms: swing opposite the legs, elbows slightly bent.
    # Left arm opposite left leg: left leg is forward when p in (0, .5).
    leg_swing = math.sin(2 * math.pi * p)          # + = left leg forward
    for side, color in ((+1, C_FAR), (-1, C_NEAR)):
        # side +1 = far arm (right), swings with right leg = -leg_swing
        swing = -side * leg_swing * 0.45           # rad, +/- ~26 deg
        shx, shy = sh_x + 2, sh_y + 12
        elbow_x = shx + 55 * math.sin(swing)
        elbow_y = shy + 55 * math.cos(swing)
        hand_x = elbow_x + 50 * math.sin(swing + 0.35)
        hand_y = elbow_y + 50 * math.cos(swing + 0.35)
        limb(draw, shx, shy, elbow_x, elbow_y, hand_x, hand_y, 11, color)

    # --- head + spiky hair, facing right
    hx, hy = sh_x + 14, sh_y - 26
    draw.ellipse([hx - 21, hy - 21, hx + 21, hy + 21], fill=C_NEAR)
    # spiky hair: triangles on top/back of the head
    spikes = [((hx - 20, hy - 8), (hx - 26, hy - 26), (hx - 8, hy - 16)),
              ((hx - 8, hy - 16), (hx - 10, hy - 34), (hx + 4, hy - 20)),
              ((hx + 4, hy - 20), (hx + 8, hy - 36), (hx + 16, hy - 18)),
              ((hx + 16, hy - 18), (hx + 24, hy - 28), (hx + 20, hy - 8))]
    for tri in spikes:
        draw.polygon(tri, fill=C_HAIR)
    # neck
    draw.rectangle([sh_x + 2, sh_y - 12, sh_x + 14, sh_y + 4], fill=C_NEAR)


# ---------------------------------------------------------------- dust
class Dust:
    """Dust puffs spawned at each foot contact, in world coords."""

    def __init__(self):
        self.parts = []  # (wx, y, vx, vy, born_frame, size)

    def spawn(self, frame, wx):
        for _ in range(5):
            self.parts.append((wx + rng.uniform(-8, 8),
                               GROUND_Y - rng.uniform(0, 4),
                               rng.uniform(-1.6, 0.4),
                               rng.uniform(-1.4, -0.4),
                               frame, rng.uniform(3, 5)))

    def draw(self, draw, frame, cam_x):
        alive = []
        for (wx, y, vx, vy, born, size) in self.parts:
            age = frame - born
            if age > 20:
                continue
            alive.append((wx, y, vx, vy, born, size))
            sx = wx + vx * age - cam_x
            sy = y + vy * age - age * 0.35
            r = size + age * 0.45
            a = max(0, 150 - age * 8)
            if 0 < sx < W and 0 < sy < H and a > 0:
                draw.ellipse([sx - r, sy - r * 0.7, sx + r, sy + r * 0.7],
                             fill=C_DUST)
        self.parts = alive


DUST = Dust()


# ---------------------------------------------------------------- frame render
def render_frame(frame):
    img = SKY.copy()
    draw = ImageDraw.Draw(img, "RGBA")
    root_wx = ROOT_X0 + SPEED * frame
    cam_x = CAM_FACTOR * (root_wx - ROOT_X0)

    # clouds (parallax 0.1)
    for (cx, cy, sc) in CLOUDS:
        sx = (cx - cam_x * 0.1) % (W + 300) - 150
        cloud = CLOUD.resize((int(260 * sc), int(70 * sc)))
        img.paste(cloud, (int(sx), int(cy)), cloud)

    # hills (0.25) and far treeline (0.45) — tiling strips
    for strip, factor, top in ((HILLS, 0.25, 420), (TREELINE, 0.45, 460)):
        off = int(cam_x * factor) % W
        img.paste(strip, (-off, top), strip)
        img.paste(strip, (W - off, top), strip)

    # fields: two bands below the treeline
    draw.rectangle([0, 520, W, 560], fill=(96, 110, 44))
    draw.rectangle([0, 560, W, H], fill=(150, 118, 70))   # dirt path
    draw.rectangle([0, 560, W, 574], fill=(112, 126, 52))  # grass edge
    draw.rectangle([0, 574, W, 582], fill=(140, 108, 62))

    # mid trees (0.7), behind the character
    for t in MID_TREES:
        sx = t["wx"] - cam_x * 0.7
        if -160 < sx < W + 160:
            th, tw = t["h"], t["w"]
            draw.ellipse([sx - tw / 2, GROUND_Y - th, sx + tw / 2,
                          GROUND_Y - th * 0.25], fill=t["shade"] + (255,))
            draw.rectangle([sx - 5, GROUND_Y - th * 0.4, sx + 5, GROUND_Y],
                           fill=(40, 26, 18, 255))

    # path stones (1.0)
    for (wx, wy) in STONES:
        sx = wx - cam_x
        if -20 < sx < W + 20:
            draw.ellipse([sx - 6, wy - 3, sx + 6, wy + 3],
                         fill=(120, 92, 54, 255))

    # --- gait state
    p = (frame % CYCLE) / CYCLE
    hip_lift = 3.0 - 3.0 * math.cos(4 * math.pi * (p - 0.17))  # 0..6
    hip_y = GROUND_Y - HIP_H - hip_lift
    foot_l = foot_state(frame, 0)    # left foot contacts on frames 0,24,...
    foot_r = foot_state(frame, 12)   # right foot contacts on frames 12,36,...

    # dust at each new contact
    for (fx, _fy, _a, planted, _px), off in ((foot_l, 0), (foot_r, 12)):
        if planted and (frame - off) % CYCLE == 0 and frame > 0:
            DUST.spawn(frame, fx)
    DUST.draw(draw, frame, cam_x)

    draw_character(draw, frame, root_wx, cam_x, hip_y, foot_l, foot_r)

    # foreground grass tufts (1.0), drawn last for depth — kept below y=660
    for (wx, wy) in TUFTS:
        sx = wx - cam_x
        if -20 < sx < W + 20:
            for dx in (-6, 0, 6):
                draw.line([(sx + dx, wy), (sx + dx * 1.6, wy - 22)],
                          fill=(70, 96, 40, 255), width=3)

    return img.convert("RGB"), {
        "frame": frame,
        "phase": round(p, 4),
        "root_world_x": round(root_wx, 2),
        "root_screen_x": round(root_wx - cam_x, 2),
        "cam_x": round(cam_x, 2),
        "hip_y": round(hip_y, 2),
        "hip_lift": round(hip_lift, 2),
        "foot_L": {"world_x": round(foot_l[0], 2), "y": round(foot_l[1], 2),
                   "angle": round(foot_l[2], 2), "planted": foot_l[3],
                   "plant_x": round(foot_l[4], 2)},
        "foot_R": {"world_x": round(foot_r[0], 2), "y": round(foot_r[1], 2),
                   "angle": round(foot_r[2], 2), "planted": foot_r[3],
                   "plant_x": round(foot_r[4], 2)},
    }


def main():
    global DUST
    # Fresh dust per render: the module-level DUST singleton carries
    # particles with born frames from a previous render, so on
    # render 2 their age (frame - born) goes NEGATIVE, the puff
    # radius goes negative, and PIL raises ValueError (x1 < x0).
    # This bit the live server's second U2 job in one process.
    DUST = Dust()
    os.makedirs(FRAMES_DIR, exist_ok=True)
    t0 = time.time()
    kinematics = []
    for f in range(N_FRAMES):
        img, kin = render_frame(f)
        img.save(os.path.join(FRAMES_DIR, "frame_%04d.png" % f))
        kinematics.append(kin)
        if f % 24 == 0 or f == N_FRAMES - 1:
            print("frame %3d/%d  (%.1fs elapsed)"
                  % (f + 1, N_FRAMES, time.time() - t0), flush=True)
    with open(KIN_PATH, "w") as fh:
        json.dump({"fps": FPS, "frames": N_FRAMES, "width": W, "height": H,
                   "case": "U2", "kinematics": kinematics}, fh, indent=1)
    print("DONE: %d frames in %.1fs -> %s" % (N_FRAMES, time.time() - t0,
                                              FRAMES_DIR))
    print("kinematics -> %s" % KIN_PATH)


if __name__ == "__main__":
    main()
