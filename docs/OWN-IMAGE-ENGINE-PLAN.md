# PakGPT — Our Own Image Engine (Stage 2)

**Owner's order (2026-12-13 ~21:35 PKT):** "Image generation, NANO
BANANA waghera KISI KA BHI mat karo, APNA ENGINE banao. Har cheez
PAKISTAN ki zaati, apni. Har engine hamara apna zaati engine ho, THE
UNKNOWN INTERACTIVE walon ka."

**Rule:** NO other company's image model is used — no Nano Banana, no
Google image model, nothing else's. Stage 1 (Pollinations, free
no-key) is TEMPORARY only. Stage 2 is OUR OWN engine, trained by us,
on our own data, in our own style.

## 1. What the engine is

- **Base model:** SDXL 1.0 (open weights, Stability AI — free to use
  and fine-tune under its open licence). The base is open; the
  fine-tune is OURS.
- **Method:** LoRA fine-tune (rank 8–16, ~2–4M trainable parameters)
  on our own data/style. LoRA keeps the base frozen and trains a
  small adapter — cheap to train, cheap to store (~20–100 MB), easy
  to swap for new styles later.
- **Style target:** PakGPT's own look — clean, warm, Pakistani
  subjects and settings, Roman Urdu prompts understood. The style
  comes from OUR data, not from copying any other model's output.

## 2. Dataset — own data only

- **200–500 images to start** (first experiment: 100–200).
- **Allowed:** images we own or made for PakGPT, and public-domain
  images (e.g. Wikimedia Commons, public domain). Every image's
  source is recorded.
- **NOT allowed:** copyrighted images, any singer/actor/celebrity
  face, any other company's branded output, any image we do not
  have the right to train on.
- Each image gets a short caption (English + Roman Urdu where the
  subject is Pakistani), so Roman Urdu prompts work.

## 3. First small experiment (free resources only — $0)

| Item | Scope |
|---|---|
| GPU | Kaggle free (T4 x2, 30 h/week) **or** Colab free (T4) — whichever is available, no card |
| Images | 100–200 (own data, captioned) |
| LoRA rank | 8 (small, fast) |
| Steps | ~1,000 |
| Time | ~1–2 hours on a T4 |
| Cost | **$0** — no paid GPU, no card, no purchase |
| Deliverable | A LoRA checkpoint + a 10-prompt eval (Roman Urdu + English) |

**Eval bar (honest):** the LoRA must beat Pollinations on OUR style
in a side-by-side on the same 10 prompts. It is NEVER claimed to
beat any other company's model until measured — and no other
company's model is a target at all. If the first experiment does
not beat Pollinations, the dataset/style is fixed and it runs again
— the experiment is small on purpose so a retry costs nothing.

## 4. Serving — NOT solved, stated plainly

A trained LoRA needs a GPU host to serve images. Railway's free
tier has NO GPU, so the server cannot serve the model itself today.
Options to evaluate LATER (with the owner's explicit approval):
Hugging Face Inference Endpoints, Replicate, or any free-tier GPU
host that exists then. No purchase, no decision now. Until serving
is solved, Stage 1 (Pollinations) stays live and the LoRA is
trained and evaluated offline.

## 5. What this plan does NOT do

- No paid GPU (Kaggle/Colab free tiers only, no card).
- No other company's image model (no Nano Banana, no Google image
  model, nothing else's) — not as a route, not as a fallback, not
  as an "upgrade path".
- No training on copyrighted images or real people's faces.
- No claim of quality until the eval is run and measured.

## 6. Sequence

1. Dataset: collect + caption 100–200 own/public-domain images.
2. Experiment 1: LoRA rank 8, ~1,000 steps, free T4.
3. Eval: 10 prompts side-by-side vs Pollinations.
4. Report the result (pass/fail + numbers) — then decide the next
   experiment (bigger dataset, higher rank, new style).
5. Serving decision: only after the LoRA beats Stage 1 — with the
   owner's approval.
