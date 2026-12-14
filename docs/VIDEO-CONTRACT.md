# /v1/video — Contract (PakGPT server)

**Status:** live on Railway since 2026-12-14 ~13:20 PKT (U2 first scene);
Stage 2 prompt-driven live 2026-12-14 (see §7).

## §0. Standing requirements (owner's orders — never re-litigate)

### 0.1 PROMPT-DRIVEN, NOT ONE-CLIP REPLAY (2026-12-14 ~13:12 PKT)

Owner (voice note, Whisper-verified): *"Aisa na ho ke khaali aik hi
clip banaye. User us ko jis tareeqe ki prompt de, usi hisaab se woh
video banaye. Aisa na ho ke khaali aik hi clip, jo aap ne sample
bheja tha, wohi banaye. Aisa hua to phir ghalat ho jayega."*

- The engine generates a **NEW video for EVERY prompt** (characters,
  scene, motion, dialogue per the prompt).
- The scene registry (`app/video_scenes.py` APPROVED) is only a
  starting set / **cache**: a prompt that parses to exactly a
  registered scene reuses it; ANY other prompt renders a fresh
  **dynamic scene** (`dyn_...`) via `app/video_prompt.py` +
  `app/video_renderer/render_prompt.py`.
- A prompt **NEVER** gets `422 scene_not_available` and **NEVER**
  replays the sample clip. (An explicit `scene_id` that does not
  exist still 422s — that is a client error, not a prompt.)
- A cache hit requires BOTH: the prompt parses to the registered
  scene's parameters AND names it by keyword. Defaults alone (a
  gibberish prompt parsing to walk/sunrise/village) render a fresh
  dynamic scene — they must not replay the sample.

### 0.2 INVISIBLE — NO VISIBLE VIDEO FEATURE ANYWHERE (2026-12-14 ~13:13 PKT)

Owner (voice note, Whisper-verified, amplified re-transcription):
*"Video generator ... na dikhe. Woh engine ke andar ho video
generation wala feature — jaise aap ke andar dekho, aap ke andar
feature mein nahi dikhta."*

- Like Muse: there is **NO video-generation button, picker, toggle
  or screen anywhere in the app**. The user just asks in plain chat
  and the video is made. The feature lives **INSIDE the engine**.
- The server's job: accept a plain prompt, return a video. No
  scene-picker data is a user-facing feature — `scenes_live_ids`
  in `/v1/health` is a machine hint only, never rendered as a
  picker.
- **FLAG FOR THE APP BUILDER (v1.16.17):** the v1.16.16 app client
  has a scene picker in its video flow — **REMOVE it in v1.16.17**.
  The v1.16.17 client detects video intent from plain chat text
  only (same invisible-tool rule as image generation: no button,
  no icon, no toggle), submits the prompt, polls, and plays the
  result. Do not ship a picker in any later version.

## §1. Endpoints

| Route | Method | Result |
|---|---|---|
| `/v1/video` | POST | 202 + job (queued) |
| `/v1/video/{job_id}` | GET | status + progress (+ result when ready) |
| `/v1/video/{job_id}/download` | GET | mp4 file (Range supported) |

Auth: same as `/v1/answer` — `Authorization: Bearer <install_id>`.
Error shape: same `{"detail": ...}` as the rest of the server.

## §2. Submit body

```json
{
  "install_id": "anon-<uuid>",
  "prompt": "Ayaan walks in the village at night",
  "scene_id": null,
  "duration_s": 6,
  "language": "ur",
  "voice_id": null,
  "music": "off",
  "client_version": "1.16.17"
}
```

- `prompt`: 1–500 chars, required. Plain chat text — the only input
  the user ever gives.
- `scene_id`: optional. When given it must be a registered scene.
  The app MUST NOT send one (invisible rule, §0.2) — prompts only.
- `duration_s`: 5–10. Registered scenes ignore it (fixed duration);
  dynamic scenes honour it (default 6).
- `language`: ur | en | pa | sd | ps | bal | skr (optional).
- `voice_id`: a speaking scene needs its assigned voice; a
  non-speaking scene (all v1 scenes are silent) rejects any
  voice_id with 422 `voice_not_available` — never substituted.
  No voice registry exists yet.
- `music`: off | on | music-only | voiceover | silent.

## §3. What the prompt can ask for (Stage 2 v1 — honest scope)

The code-rendered engine understands, in English + Roman Urdu +
Urdu script:

| Axis | Values in v1 |
|---|---|
| motion | walk \| stand (sit → stand + note; seated pose is Stage 2b) |
| time | sunrise \| day \| sunset \| night (dusk → sunset) |
| setting | village path \| field |
| character | Ayaan only (named others → Ayaan + note; new character code is Stage 2b) |
| cloak | grey \| black \| brown \| green \| blue |
| duration | 5–10 s |
| dialogue | extracted from quotes / "says ..." and stored on the job — the video is SILENT in v1; spoken dialogue waits for the own voice engine (which does not exist yet). The job never claims a voice. |

The 202 response for a dynamic scene carries `scene_summary` —
one factual line generated from the parameters only
(e.g. "Ayaan walking in the village at night"). The ready
result carries `dynamic: true` + the same summary.

## §4. Job lifecycle

queued → rendering → verifying → ready | failed. One renderer at
a time, FIFO. Progress: `frames_done` / `frames_total` / percent.
Poll after 10 s; the app polls at most 10 minutes.

Verification runs on the CLEAN master, before watermarking:
- walk scenes: V1–V7 (frame count, format, flicker, jerk, motion,
  no-glide, walk shape) — `video_renderer/verify_clip1.py`.
- other motions: G1–G6 (frame count, format, flicker, absolute
  jerk ≤ 2.0/255, motion every frame, breathing) —
  `video_renderer/verify_generic.py`. The ratio jerk gate (V4)
  misfires on near-static scenes (clip 2's lesson: absolute change
  was 0.17% while the ratio failed) — generic scenes use the
  absolute threshold.
- A failed gate is never served, never patched into a pass.

Watermark: the **P logo mark ONLY** (app's green rounded-square
icon, white "P"), bottom-right corner, applied AFTER verification.
No "PakGPT" text, no company name, no text pill. The watermarked
file must match the clean master exactly on duration, resolution,
fps and frame count (re-checked before ready).

## §5. Limits (recorded choices, design §5.4/§6)

- 5 submits/hour per token, 10/hour per IP; polls under the
  existing 60/hour per-token limit. One active job per install
  (second submit → 429). Queue cap 5 → 503 `video_queue_full`.
- Retention: 24 h for ready files, 7 days for failed-job metadata.
  After expiry the status record stays with `result: null` +
  `error.code: "video_expired"`; download after expiry → 410.
- `estimated_wait_s`: null until render times are measured
  (a guessed number presented as an estimate is worse than null).
- Scene-vs-prompt conflict: the scene wins, recorded on the job.
- A job belonging to another install is 404, not 403.
- Download is not separately rate-limited in v1.
- **Jobs do NOT survive a server redeploy (KNOWN LIMIT, 2026-12-14
  ~14:05 PKT).** The job store is disk-JSON under
  `data/video_jobs/` on the Railway ephemeral filesystem; a
  deploy wipes it. A job submitted across a redeploy 404s on
  status AND download, and a re-submit after the wipe returns
  202 (no 429) because the first record is gone. This is
  exactly what happened to the parent's jobs
  `vid_e715688f0ef65d7e` / `vid_b46385bf9944a407` during the
  Round 9 redeploy — the status route itself is proven live
  (2026-12-14 ~14:12 PKT: submit 202 in 0.51 s, poll 200s,
  ready ~22 s, download 200 in 0.81 s, ffprobe 144 frames /
  6.000 s / 1280×720 / 24 fps, frame 72 P logo bottom-right).
  Durable fix: persistent job store — Railway Volume (owner
  dashboard action) or Firestore (still "disabled" on the
  server; needs the owner's `FIRESTORE_ENABLED=1` + service
  account). Until then the APP CLIENT must treat a status 404
  on a job it submitted as "job lost, re-submit once" — never
  as a permanent failure.
- **APP CLIENT TIMEOUT (flagged for the app builder, 2026-12-14
  ~14:10 PKT):** the v1.16.16 video download uses a 15 s read
  timeout while the server cold start is ~20 s — downloads
  fail on cold starts. The app must raise that timeout
  (≥ 60 s) in v1.16.17, alongside removing the scene picker
  (§0.2).

## §6. Errors

| Code | Meaning |
|---|---|
| 422 array | body validation (prompt length, duration, language, music) |
| 422 `scene_not_available` | explicit scene_id unknown / not approved |
| 422 `voice_not_available` | voice requested on a non-speaking scene, or missing/invalid voice on a speaking scene |
| 401 | missing/invalid Bearer, or token ≠ install_id |
| 429 | rate limit, or a second active job for the install |
| 503 | `video_queue_full` |
| 404 | unknown job, or another install's job |
| 409 | `video_not_ready` (download before ready) |
| 410 | `video_expired` |

Error order: body validation (422) BEFORE auth (401), then
429 / 503.

## §7. Live history

- 2026-12-14 ~13:20 PKT: route live, registry EMPTY (safe default);
  U2 submit → 422 `scene_not_available` by design (7/7 live checks).
- 2026-12-14 ~13:18 PKT: **FIRST LIVE RENDER** — U2 registered
  under the owner's blanket approval (12:32 PKT); live submit →
  202 in 0.53 s, job `vid_98f29bda1937ef0e`, ready in ~31 s;
  downloaded mp4 280,455 B, H.264, 1280×720, 24 fps, 144 frames,
  6.000 s; frame 72 parent-verified: Ayaan walking at sunrise,
  green P logo bottom-right corner, no text.
- 2026-12-14 ~14:12 PKT: **404 BUG CLOSED — status route proven
  live end-to-end.** Parent's jobs `vid_e715688f0ef65d7e` /
  `vid_b46385bf9944a407` 404'd during the Round 9 redeploy
  (ephemeral disk wiped the job store — see §5). Fresh live
  job `vid_ae89f9452f3d57fe`: submit 202 in 0.51 s → rendering
  125/144 → 144/144 → verifying → ready ~22 s (checks
  `verdict: pass`, foot_slide 0.0, flicker 0.16%) → download
  200 in 0.81 s, 273,617 B; ffprobe h264 1280×720 24 fps
  144 frames 6.000 s; frame 72: 1,650 green-dominant px in
  the bottom-right 90×90 (P logo), 0 in centre. The route
  was never broken; the durable fix is a persistent store.
- Stage 2 (this contract): prompt-driven + invisible. First
  prompt-driven live render: see SERVER-STRENGTHENING-REPORT.md §17.

## §8. Open items (Stage 2b and later)

- Seated pose (sit → stand fallback today).
- New characters (Sheru Bhai et al. — character code, not a reskin).
- Own voice engine (speaking scenes; voice registry; dialogue
  voicing). The own-voice TTS does not exist yet (STT built,
  v1.16.12); no vendor TTS ever.
- Photorealistic rendering (Stage 3, GPU worker — needs the
  owner's go-ahead for pay-per-use GPU rental).
- Push notification on ready (the app polls today).
- `estimated_wait_s` once render times are measured.
