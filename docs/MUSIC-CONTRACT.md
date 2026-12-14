# /v1/music — Contract (PakGPT server)

**Status:** live on Railway since 2026-12-14 (Stage 1, synth-v1 —
instrumental only). See §7 for the live verification numbers.

## §0. Standing requirements (owner's orders — never re-litigate)

### 0.1 OWN ENGINE ONLY — REAL MUSIC AUDIO, LIKE SUNO, NOT LYRICS (2026-12-14 ~14:33 PKT)

Owner (voice notes, Whisper-verified): *"music ke lyrics nahi,
balke Suno AI ki tarah jo music generate kare"* — the music engine
must generate ACTUAL MUSIC AUDIO like Suno AI, not just lyrics —
and *"music wala feature ab server ke through app ke andar bhi
daal do"* (2026-12-14 ~14:57 PKT). Every verified feature goes
into the app — test it, add it, keep adding.

- Stage 1 ships the own-code synth engine (algorithmic composition
  + additive / Karplus-Strong synthesis, `app/music_renderer/`):
  real audio, real genres, original melodies, no vendor, no GPU,
  no cost. It is the music equivalent of the video renderer's
  own-code frames: modest quality, fully ours.
- **It is NOT a sung song and NOT Suno-quality — never claim
  either.** The PoC verdict says so in plain words, and the job
  record says `vocal: false` on every Stage 1 job. Sung songs are
  Stage 2 (self-hosted neural engine, GPU worker) — later, after
  its own probe passes.
- The owner listened to the 4 PoC tracks and LOVED them
  (2026-12-14 ~14:53 PKT): *"dil khush kar diya, kya music banaya
  hai, main to bilkul impress hua hoon."* Stage 0 exit criterion
  (≥3/4 "good enough as background music") is MET. He also said
  our engine's first track (30 s + 1-min same track) is something
  no other AI could make.

### 0.2 INVISIBLE — NO VISIBLE MUSIC FEATURE ANYWHERE (same rule as image + video)

- Like Muse: there is **NO music button, picker, toggle or screen
  anywhere in the app**. The user just asks in plain chat
  ("gaana banao", "song banao") and the song is made. The feature
  lives **INSIDE the engine**.
- The server's job: accept a plain prompt, return a song. No
  genre-picker data is a user-facing feature — `genres_live` in
  `/v1/health` is a machine hint only, never rendered as a picker.
- **FLAG FOR THE APP BUILDER (v1.16.17):** the music client is
  NEW in v1.16.17 — build it invisible from the first version
  (intent detection from plain chat text only, in-chat genre
  choice chips when several genres are live, audio bubble on
  ready). Never add a music button, icon, toggle or tab. Any
  music button found in a build is a defect.

### 0.3 EVERY GENRE IS A CATALOGUE, BUILT ONE AT A TIME

- Genres are a fixed table (`app/music_genres.py`), added one at a
  time after testing. Five live at launch: ghazal, pop, folk,
  lofi, cinematic — each gated 8/8 before going live.
- Qawwali and naat/hamd are NOT live: qawwali needs its own test
  design; naat/hamd is GATED (spec v2 §6). Do not add them without
  their own test pack + gate.
- A prompt naming a real singer or a copied song is refused
  (422 `prompt_not_allowed`). Original music, invented original
  voices only — never an imitation of a real person, never a copy.

## §1. Endpoints

| Route | Method | Result |
|---|---|---|
| `/v1/music` | POST | 202 + job (queued) |
| `/v1/music/{job_id}` | GET | status + progress (+ result when ready) |
| `/v1/music/{job_id}/download` | GET | mp3 file |

Auth: same as `/v1/answer` — `Authorization: Bearer <install_id>`
(header AND body `install_id`, must match). Error shape: same
`{"detail": ...}` as the rest of the server.

## §2. Submit — POST /v1/music

**Request:**

```json
{
  "install_id": "anon-<uuid>",
  "prompt": "Slow Urdu ghazal, soft tabla, 60 BPM",
  "lyrics": "[Verse]\nQamar ki roshni...",
  "genre": "ghazal",
  "voice_id": "sahir-v1",
  "duration_s": 60,
  "language": "ur",
  "seed": 7,
  "client_version": "1.16.17"
}
```

| Field | Required | Rules |
|---|---|---|
| `install_id` | Yes | UUID shape (optionally `anon-` prefixed); malformed → 422. |
| `prompt` | Yes | 1–500 chars after trimming. A real singer's name or a copied song title → 422 `prompt_not_allowed`. |
| `lyrics` | No | Max 2,000 chars. Stage 1 renders an instrumental for the lyrics' genre/tempo (`vocal: false`, `lyrics_used: false`) — never pretends it is sung. |
| `genre` | No | Must be in the live genre table; unknown → 422 `genre_not_available`. Omitted → parsed from the prompt by keyword; no keyword → default `ghazal` (recorded as `genre_source: "default"` on the job). |
| `voice_id` | No | No voice registry exists yet (Stage 2): ANY `voice_id` → 422 `voice_not_available`. |
| `duration_s` | No | 15–180 s, default 60. |
| `language` | No | `ur`, `en`, `pa`, `sd`, `ps`, `bal`, `skr`. Default `ur`. Unknown → 422. |
| `seed` | No | Integer. Same prompt + seed = same audio (gate G8). Omitted → derived from the prompt hash, echoed in the response. |
| `client_version` | No | Diagnostics only. |

**Check order:** body validation (422) FIRST, then auth (401),
then rate limit (429) / queue full (503). A client that gets a
422 fixes the body; a 401 fixes the token.

**Rate limits:** 5 submits/hour per token, 10/hour per IP; one
active job per install (a second submit → 429); queue cap 5 →
503 `music_queue_full`. Polls under the existing 60/hour
per-token limit. Caps are fair-use / cost-protection, never a
paywall, never shown as "upgrade for more".

**Success — HTTP 202:**

```json
{
  "job_id": "mus_<unique-id>",
  "status": "queued",
  "genre": "ghazal",
  "language": "ur",
  "duration_s": 60,
  "engine": "synth-v1",
  "vocal": false,
  "seed": 7,
  "created_at": "2026-12-14T00:00:00Z",
  "estimated_wait_s": null,
  "poll_after_s": 5,
  "status_url": "/v1/music/mus_<unique-id>"
}
```

`estimated_wait_s` is `null` until render times are measured.
`poll_after_s` is 5 (synth renders in seconds).

## §3. Status — GET /v1/music/{job_id}

Auth Bearer (same install). 404 for unknown / other install's job
(never confirms another install's job exists). Status enum:
`queued → rendering → verifying → ready / failed`.
`progress: {stage, stage_label, percent}` — `percent` is a number
only when the server genuinely knows it (verifying: `null`, never
"almost done" — verification can still fail).

**Ready response** (`result` present, `error` absent):

```json
{
  "job_id": "mus_<unique-id>",
  "status": "ready",
  "genre": "ghazal",
  "language": "ur",
  "duration_s": 60,
  "engine": "synth-v1",
  "vocal": false,
  "progress": {"stage": "ready", "stage_label": "Ready", "percent": 100},
  "result": {
    "audio_url": "/v1/music/mus_<unique-id>/download",
    "duration_s": 60,
    "sample_rate": 44100,
    "channels": 1,
    "codec": "mp3",
    "format": "mp3",
    "file_size_bytes": 721650,
    "vocal": false,
    "lyrics_used": false,
    "expires_at": "2026-12-15T00:00:00Z",
    "checks": {"verdict": "pass", "peak_dbfs": -1.0, "rms_dbfs": -12.1,
               "clipped_samples": 0, "silent_pct": 0.0}
  },
  "created_at": "2026-12-14T00:00:00Z",
  "updated_at": "2026-12-14T00:00:00Z"
}
```

A `ready` job whose `result` is `null` means expired
(`error.code: music_expired`). A `failed` job carries
`error: {code: "music_failed", message: "..."}` (user-facing,
translated by the client).

## §4. Download — GET /v1/music/{job_id}/download

Auth Bearer (same install). Only after `status: "ready"`.
Success: HTTP 200, `Content-Type: audio/mpeg`,
`Content-Disposition: attachment; filename="pakgpt-music-<job_id>.mp3"`,
bytes streamed to a file (never into a String, never through a
256 KB cap — a 3-minute MP3 is ~4.3 MB). 409 if not ready
(`music_not_ready`), 410 if expired (`music_expired`), 404 if
unknown / other install's job.

## §5. Quality gates — how a track is verified before it ships

Gates run on the CLEAN master (pre-delivery WAV) + a delivery
check on the MP3. A failed gate is never served, never patched
into a pass. (`app/music_renderer/verify_music.py`.)

| # | Gate | Bar |
|---|---|---|
| G1 | Format | MP3, 192 kbps, 44.1 kHz, mono; WAV mono 16-bit PCM 44.1 kHz |
| G2 | Duration | Within 0.1 s of `duration_s` |
| G3 | Not silent | <10% of 100 ms windows below −50 dBFS |
| G4 | No clipping | 0 samples at full scale |
| G5 | Headroom | peak ≤ −1 dBFS |
| G6 | Loudness | RMS in [−30, −8] dBFS |
| G7 | DC offset | \|mean\| < 0.01 |
| G8 | Not constant / determinism | std > 1e-4; same prompt + seed = byte-identical WAV (verified by test, not per job) |

G9–G11 (lyric fidelity, nuqta probe, melody similarity) are
vocal/neural gates — not applicable to the synth engine, recorded
as such. The Suno blind-test gate (spec v2 §7) is the ONLY way
any "better than Suno" wording is ever earned.

## §6. /v1/health — availability gate

```json
"music": {
  "enabled": true,
  "engine": "synth-v1",
  "vocal": false,
  "queue_depth": 0,
  "genres_live": ["ghazal", "pop", "folk", "lofi", "cinematic"],
  "voices_live": []
}
```

The app reads it before any music offer. If the `music` object
is absent, `enabled` is false, or `genres_live` is empty → warm
"still learning" reply, nothing submitted, never a substitute file.

## §7. Live verification (server writer's own checks)

Filled in at deploy time — see SERVER-STRENGTHENING-REPORT.md §17
for the numbers (health, one job per genre, download ffprobe +
gates, error-path probes).

## §8. App-client flags (v1.16.17)

- Music client is NEW in v1.16.17 — build it invisible from the
  first version (§0.2). Intent detection from plain chat text
  only ("gaana banao", "song banao", "mujhe ek ghazal sunao",
  "make a song"); true negatives that must NOT trigger: questions
  *about* music ("gaana kaise banta hai?"), asking to *play* a
  song the user already has, a lyrics-only request ("ghazal likh
  do" — that is text, not audio). When in doubt, do not trigger —
  default to the text answer.
- Availability gate: cached `GET /v1/health` → `music.enabled` +
  `genres_live` (fresh if older than 60 s, 25 s read timeout for
  cold start).
- Genre choice in chat: if exactly one genre is live, use it
  directly; if several, offer in-chat choice chips labelled in
  the user's language (local table keyed by genre id — an id the
  app does not know is never offered). The user never types a
  genre id, voice id, or seed. Lyrics, when the user gave them,
  travel in the `lyrics` field unchanged.
- Submit → poll → download: `POST /v1/music` (status-aware POST —
  202 is success), poll every 5 s (`poll_after_s` from the submit
  response), 15 s per-poll timeout, 10-minute max polling cap,
  then stop with a manual "Abhi check karein" button. One poll in
  flight; a failed poll is never a failed job. One active job per
  install — a second request while one renders gets "Aapka ek
  gaana pehle se ban raha hai — pehle woh mukammal hone dein."
- Generating state (honest, server-reported only): one generating
  bubble per job — "Gaana queue mein hai…", "Gaana ban raha
  hai… N%", "Gaana check ho raha hai…" (no percentage while
  verifying), never an invented percentage.
- Result — the audio bubble: on `ready`, download once, save to
  app-private storage, replace the generating bubble with an audio
  bubble: inline player (play/pause, seek, duration, e.g. "1:00"),
  lyrics shown line-by-line under the player when the job carried
  lyrics. Share + Save actions. Caption: "Aapka gaana tayyar hai!"
  For synth jobs the bubble says plainly what it is — an
  instrumental ("bina awaaz ke, sirf music") — never a singer's
  name, never "Sahir sang this" when no voice sang.
- Background + notification: same pattern as video — foreground
  service keeps the poll loop alive while backgrounded
  (10-minute cap), local notification `"Aapka gaana tayyar hai"`
  (new id, builder confirms no collision with video/music ids)
  posted only when the job finished while the user was NOT
  watching, only when notifications are ON + permission granted,
  never on failure, never twice for one job, never carrying a job
  id, URL, prompt, or lyrics. No FCM push in v1.
- Errors (Roman Urdu primary, user's language otherwise, never a
  status code, never a raw `detail` string): genre not available →
  "Ye tarz abhi tayyar nahi hai — koi aur tarz try karein.";
  voice not ready → "Is gaane ki awaaz abhi tayyar nahi hai —
  thoda der baad dobara koshish karein."; rate limit → "Aap thoda
  jaldi bhej rahe hain — ek minute ruk kar dobara koshish
  karein."; queue full → "Gaana banane wali line abhi bhari hui
  hai — thoda der baad dobara koshish karein."; expired → "Ye
  gaana khatam ho gaya hai — naya gaana banayein."; failed → the
  server's `error.message` translated, default "Kuch ghalat ho
  gaya — thoda der baad dobara koshish karein." + "Dobara koshish
  karein" (new submit, never re-poll a failed job).
- Transport: status-aware POST + status-aware GET + streaming
  binary download (Range support, 8 KB chunks, no in-memory
  whole-file buffer, no 256 KB cap). No change to the chat path;
  music failures are never silent-fallbacks (there is no on-device
  music engine).
- Persistence: `{job_id, genre, prompt, language, duration_s,
  status, created_at, chat_id}` persisted with the generating
  message (same store as chat history); on app start, non-terminal
  jobs resume with one immediate poll; a `ready` job never
  downloaded is downloaded on next open (before `expires_at`;
  after it, the expired wording). Logs carry `job_id` + `status`
  only — never prompt text or lyrics in a shared/crash log.
- **v1.16.17 also carries:** video download timeout 15 s → ≥60 s
  + REMOVE the video scene picker (video invisibility order,
  docs/VIDEO-CONTRACT.md §0.2).
