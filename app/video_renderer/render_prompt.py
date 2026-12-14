# PakGPT Video Engine — Stage 2, prompt-driven renderer.
#
# A NEW video for EVERY prompt (owner order 2026-12-14 ~13:12 PKT):
# the prompt is parsed by app/video_prompt.py into parameters
# (motion, time of day, setting, cloak colour, duration) and this
# module renders fresh frames for those parameters. It NEVER replays
# clip 1 — a night walk has a night sky, a standing scene has a
# standing character, a 10 s clip has 240 frames.
#
# Own engine ONLY: every frame is drawn in code (Python PIL +
# numpy), reusing the proven gait math from render_clip1.py
# (foot_state, draw_character, ik_2bone — imported, not copied).
# No third-party video tool, no vendor picture/audio, no paid
# service, no slides — every second is generated motion.
#
# Honest scope (Stage 2 v1): motion walk | stand; time sunrise |
# day | sunset | night; setting village path | field; character
# Ayaan only; silent (dialogue waits for the own voice engine).
# Sit falls back to stand (video_prompt records the note).
"""Parameterised prompt renderer — one fresh video per prompt."""

import json
import math
import os
import random
import time

import numpy as np
from PIL import Image, ImageDraw

from . import render_clip1 as base

W, H = 1280, 720
FPS = 24
GROUND_Y = 600

# --- palettes -----------------------------------------------------------
# sky stops (y, rgb), sun/moon (x, y, r, colour, glow alphas),
# ground colours, cloud alpha, stars?
PALETTES = {
    "sunrise": {
        "sky": [(0.00, (26, 16, 58)), (0.30, (94, 46, 92)),
                (0.55, (196, 88, 66)), (0.75, (240, 150, 60)),
                (1.00, (250, 196, 96))],
        "orb": (980, 400, 46, (255, 226, 150)),
        "glow": ((180, 26), (130, 40), (90, 60)),
        "field": (96, 110, 44), "dirt": (150, 118, 70),
        "grass_edge": (112, 126, 52), "dirt_edge": (140, 108, 62),
        "hills": (58, 34, 64), "trees": (34, 58, 38),
        "cloud_alpha": 60, "stars": False,
    },
    "day": {
        "sky": [(0.00, (90, 160, 220)), (0.50, (150, 200, 235)),
                (1.00, (220, 240, 250))],
        "orb": (980, 150, 52, (255, 250, 210)),
        "glow": ((150, 20), (110, 30), (80, 45)),
        "field": (110, 150, 70), "dirt": (190, 165, 110),
        "grass_edge": (120, 160, 80), "dirt_edge": (175, 150, 95),
        "hills": (90, 130, 90), "trees": (50, 100, 55),
        "cloud_alpha": 90, "stars": False,
    },
    "sunset": {
        "sky": [(0.00, (40, 16, 60)), (0.35, (120, 40, 70)),
                (0.60, (210, 80, 50)), (0.80, (250, 140, 60)),
                (1.00, (255, 190, 90))],
        "orb": (980, 470, 58, (255, 170, 90)),
        "glow": ((200, 30), (150, 45), (100, 65)),
        "field": (90, 95, 45), "dirt": (140, 105, 60),
        "grass_edge": (105, 110, 50), "dirt_edge": (130, 95, 55),
        "hills": (52, 30, 58), "trees": (30, 50, 35),
        "cloud_alpha": 55, "stars": False,
    },
    "night": {
        "sky": [(0.00, (6, 8, 28)), (0.50, (14, 20, 52)),
                (1.00, (28, 36, 72))],
        "orb": (980, 180, 40, (235, 238, 245)),
        "glow": ((140, 18), (100, 28), (70, 40)),
        "field": (30, 42, 30), "dirt": (52, 44, 34),
        "grass_edge": (36, 48, 32), "dirt_edge": (46, 38, 30),
        "hills": (16, 18, 32), "trees": (12, 24, 18),
        "cloud_alpha": 35, "stars": True,
    },
}

CLOAK_RGB = {
    "grey": (74, 66, 60), "black": (18, 16, 16), "brown": (92, 64, 40),
    "green": (40, 74, 48), "blue": (40, 56, 92),
}


def _build_sky(pal):
    ys = np.linspace(0, 1, H)
    img = np.zeros((H, W, 3), dtype=np.uint8)
    for ch in range(3):
        vals = np.interp(ys, [s[0] for s in pal["sky"]],
                         [s[1][ch] for s in pal["sky"]])
        img[:, :, ch] = np.repeat(vals[:, None], W, axis=1)
    sky = Image.fromarray(img, "RGB")
    d = ImageDraw.Draw(sky, "RGBA")
    ox, oy, orad, ocol = pal["orb"]
    for r, alpha in pal["glow"]:
        d.ellipse([ox - r, oy - r, ox + r, oy + r],
                  fill=ocol + (alpha,))
    d.ellipse([ox - orad, oy - orad, ox + orad, oy + orad],
              fill=ocol + (255,))
    if pal["stars"]:
        rng = random.Random(7)
        for _ in range(140):
            x, y = rng.randint(0, W - 1), rng.randint(0, 380)
            a = rng.randint(120, 255)
            d.ellipse([x, y, x + 2, y + 2], fill=(255, 255, 255, a))
    return sky


def _build_hills(width, height, color):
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


def _build_treeline(width, base_y, height, color, seed):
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


def _draw_character_stand(draw, frame, root_sx, hip_y):
    """Ayaan standing: feet planted, slow breathing bob, arms hang
    with a tiny sway. Same silhouette style as the walk."""
    sh_x = root_sx + 4
    sh_y = hip_y - 100
    sway = 2.0 * math.sin(2 * math.pi * frame / (FPS * 3))
    # cloak (behind torso)
    cloak = [(sh_x - 12, sh_y + 6), (sh_x + 6, sh_y + 10),
             (root_sx - 6, hip_y + 34), (root_sx - 50 + sway, hip_y + 42),
             (root_sx - 34 + sway * 0.5, hip_y - 20)]
    draw.polygon(cloak, fill=base.C_CLOAK)
    # legs: straight down to planted feet
    for dx, color in ((-8, base.C_FAR), (8, base.C_NEAR)):
        ankle_x, ankle_y = root_sx + dx, GROUND_Y - 12
        kx, ky = base.ik_2bone(root_sx, hip_y, ankle_x, ankle_y,
                               base.LEG_THIGH, base.LEG_SHIN,
                               knee_forward=True)
        base.limb(draw, root_sx, hip_y, kx, ky, ankle_x, ankle_y, 15,
                  color)
        base.draw_shoe(draw, ankle_x, GROUND_Y, 0, color)
    # torso
    torso = [(sh_x - 17, sh_y), (sh_x + 19, sh_y + 6),
             (root_sx + 26, hip_y - 16), (root_sx - 22, hip_y - 12)]
    draw.polygon(torso, fill=base.C_NEAR)
    # arms hang, tiny sway
    for side, color in ((+1, base.C_FAR), (-1, base.C_NEAR)):
        swing = side * 0.06 * math.sin(2 * math.pi * frame / (FPS * 3))
        shx, shy = sh_x + 2, sh_y + 12
        elbow_x = shx + 55 * math.sin(swing)
        elbow_y = shy + 55 * math.cos(swing)
        hand_x = elbow_x + 50 * math.sin(swing + 0.05)
        hand_y = elbow_y + 50 * math.cos(swing + 0.05)
        base.limb(draw, shx, shy, elbow_x, elbow_y, hand_x, hand_y, 11,
                  color)
    # head + spiky hair, facing right
    hx, hy = sh_x + 14, sh_y - 26
    draw.ellipse([hx - 21, hy - 21, hx + 21, hy + 21], fill=base.C_NEAR)
    spikes = [((hx - 20, hy - 8), (hx - 26, hy - 26), (hx - 8, hy - 16)),
              ((hx - 8, hy - 16), (hx - 10, hy - 34), (hx + 4, hy - 20)),
              ((hx + 4, hy - 20), (hx + 8, hy - 36), (hx + 16, hy - 18)),
              ((hx + 16, hy - 18), (hx + 24, hy - 28), (hx + 20, hy - 8))]
    for tri in spikes:
        draw.polygon(tri, fill=base.C_HAIR)
    draw.rectangle([sh_x + 2, sh_y - 12, sh_x + 14, sh_y + 4],
                   fill=base.C_NEAR)


class PromptRenderer:
    """One renderer instance per job (holds palette + motion)."""

    def __init__(self, params):
        self.p = params
        self.pal = PALETTES[params["time"]]
        self.n_frames = FPS * int(params["duration_s"])
        self.sky = _build_sky(self.pal)
        self.hills = _build_hills(1280, 130, self.pal["hills"])
        self.treeline = _build_treeline(1280, 120, 90, self.pal["trees"], 7)
        self.cloud = base.build_cloud()
        self.clouds = [(150, 90, 1.0), (620, 150, 0.7), (1050, 70, 1.2)]
        self.dust = base.Dust()
        # cloak colour applies to the shared character module
        base.C_CLOAK = CLOAK_RGB[params["cloak"]]

    def render_frame(self, frame):
        pal = self.pal
        img = self.sky.copy()
        draw = ImageDraw.Draw(img, "RGBA")
        motion = self.p["motion"]
        if motion == "walk":
            root_wx = base.ROOT_X0 + base.SPEED * frame
            cam_x = base.CAM_FACTOR * (root_wx - base.ROOT_X0)
        else:  # stand: fixed root, static camera
            root_wx = base.ROOT_X0 + 300.0
            cam_x = 0.0

        # clouds (parallax 0.1, 1 px/frame drift — guarantees every
        # frame differs even in a near-static standing scene)
        for (cx, cy, sc) in self.clouds:
            sx = (cx - cam_x * 0.1 + frame * 1.0) % (W + 300) - 150
            cloud = self.cloud.resize((int(260 * sc), int(70 * sc)))
            img.paste(cloud, (int(sx), int(cy)), cloud)

        # hills (0.25) and far treeline (0.45)
        for strip, factor, top in ((self.hills, 0.25, 420),
                                   (self.treeline, 0.45, 460)):
            off = int(cam_x * factor) % W
            img.paste(strip, (-off, top), strip)
            img.paste(strip, (W - off, top), strip)

        # ground: village path (dirt band) or full field (grass)
        if self.p["setting"] == "field":
            draw.rectangle([0, 520, W, H], fill=pal["field"])
            draw.rectangle([0, 520, W, 528], fill=pal["grass_edge"])
        else:
            draw.rectangle([0, 520, W, 560], fill=pal["field"])
            draw.rectangle([0, 560, W, H], fill=pal["dirt"])
            draw.rectangle([0, 560, W, 574], fill=pal["grass_edge"])
            draw.rectangle([0, 574, W, 582], fill=pal["dirt_edge"])

        # mid trees (0.7)
        for t in base.MID_TREES:
            sx = t["wx"] - cam_x * 0.7
            if -160 < sx < W + 160:
                th, tw = t["h"], t["w"]
                draw.ellipse([sx - tw / 2, GROUND_Y - th, sx + tw / 2,
                              GROUND_Y - th * 0.25],
                             fill=t["shade"] + (255,))
                draw.rectangle([sx - 5, GROUND_Y - th * 0.4, sx + 5,
                                GROUND_Y], fill=(40, 26, 18, 255))

        kin = {"frame": frame, "motion": motion,
               "time": self.p["time"], "setting": self.p["setting"]}
        if motion == "walk":
            # path stones (1.0)
            for (wx, wy) in base.STONES:
                sx = wx - cam_x
                if -20 < sx < W + 20:
                    draw.ellipse([sx - 6, wy - 3, sx + 6, wy + 3],
                                 fill=(120, 92, 54, 255))
            p = (frame % base.CYCLE) / base.CYCLE
            hip_lift = 3.0 - 3.0 * math.cos(4 * math.pi * (p - 0.17))
            hip_y = GROUND_Y - base.HIP_H - hip_lift
            foot_l = base.foot_state(frame, 0)
            foot_r = base.foot_state(frame, 12)
            for (fx, _fy, _a, planted, _px), off in ((foot_l, 0),
                                                     (foot_r, 12)):
                if planted and (frame - off) % base.CYCLE == 0 and frame > 0:
                    self.dust.spawn(frame, fx)
            self.dust.draw(draw, frame, cam_x)
            base.draw_character(draw, frame, root_wx, cam_x, hip_y,
                                foot_l, foot_r)
            kin.update({
                "phase": round(p, 4),
                "root_world_x": round(root_wx, 2),
                "root_screen_x": round(root_wx - cam_x, 2),
                "cam_x": round(cam_x, 2),
                "hip_y": round(hip_y, 2),
                "hip_lift": round(hip_lift, 2),
                "foot_L": {"world_x": round(foot_l[0], 2),
                           "y": round(foot_l[1], 2),
                           "angle": round(foot_l[2], 2),
                           "planted": foot_l[3],
                           "plant_x": round(foot_l[4], 2)},
                "foot_R": {"world_x": round(foot_r[0], 2),
                           "y": round(foot_r[1], 2),
                           "angle": round(foot_r[2], 2),
                           "planted": foot_r[3],
                           "plant_x": round(foot_r[4], 2)},
            })
        else:
            breathe = 3.5 * math.sin(2 * math.pi * frame / (FPS * 3))
            hip_y = GROUND_Y - base.HIP_H - 2.0 - breathe
            _draw_character_stand(draw, frame, root_wx - cam_x, hip_y)
            kin.update({
                "root_world_x": round(root_wx, 2),
                "root_screen_x": round(root_wx - cam_x, 2),
                "cam_x": round(cam_x, 2),
                "hip_y": round(hip_y, 2),
                "foot_L": {"world_x": round(root_wx - 8, 2),
                           "y": float(GROUND_Y), "angle": 0,
                           "planted": True,
                           "plant_x": round(root_wx - 8, 2)},
                "foot_R": {"world_x": round(root_wx + 8, 2),
                           "y": float(GROUND_Y), "angle": 0,
                           "planted": True,
                           "plant_x": round(root_wx + 8, 2)},
            })

        # foreground grass tufts (1.0), below y=660 — tips sway so
        # even a standing scene has motion in every frame
        sway = 2.0 * math.sin(2 * math.pi * frame / 48.0)
        for (wx, wy) in base.TUFTS:
            sx = wx - cam_x
            if -20 < sx < W + 20:
                for dx in (-6, 0, 6):
                    draw.line([(sx + dx, wy),
                               (sx + dx * 1.6 + sway, wy - 22)],
                              fill=(70, 96, 40, 255), width=3)
        return img.convert("RGB"), kin

    def main(self, frames_dir, kin_path):
        os.makedirs(frames_dir, exist_ok=True)
        t0 = time.time()
        kinematics = []
        for f in range(self.n_frames):
            img, kin = self.render_frame(f)
            img.save(os.path.join(frames_dir, "frame_%04d.png" % f))
            kinematics.append(kin)
            if f % 24 == 0 or f == self.n_frames - 1:
                print("frame %3d/%d  (%.1fs elapsed)"
                      % (f + 1, self.n_frames, time.time() - t0),
                      flush=True)
        with open(kin_path, "w") as fh:
            json.dump({"fps": FPS, "frames": self.n_frames, "width": W,
                       "height": H, "case": "prompt",
                       "params": self.p, "kinematics": kinematics},
                      fh, indent=1)
        print("DONE: %d frames in %.1fs -> %s"
              % (self.n_frames, time.time() - t0, frames_dir))
        print("kinematics -> %s" % kin_path)
