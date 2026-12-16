# KB growth + self-training roadmap (owner orders 2026-12-16 ~11:49 PKT)

## Where the KB stands (16 Dec 2026)

- KB: **5,195 docs** (learned records included; the poisoned Gemini
  dump is being removed — see the poisoned-learn fix).
- KB → SFT export (delivered 16 Dec ~11:48, parent-verified):
  **5,119 rows** — KB 5,011 · phrasebook 12 · dict 35 · identity 53 ·
  price 8. Per language: en 2,899 · ur-Latn 2,167 · ur 39 · sd 5 ·
  sd-Latn 2 · skr 2 · skr-Latn 1 · pa 1 · bn 2 · ps 1.
- **Sindhi is the thinnest priority language** — 5 KB rows, 5,446 SFT
  rows in the frozen 100k. Build target: **15,000 Sindhi rows**.
- The frozen 100k SFT dataset (training planner, Route B) already
  exists; the live SFT bank below feeds the NEXT dataset, it does
  not replace the frozen one.

## The SFT bank (built — this deploy)

`app/sft_bank.py` — every answer the auto-learner VERIFIES and
promotes into the KB is also proposed as one training row, in the
exact chat format the 1B training builder consumes (same system
prompt, same fields as `kb-sft-data.jsonl`):

```json
{"messages": [{"role": "system", "content": "You are Pak Nexus AI..."},
               {"role": "user", "content": "<question>"},
               {"role": "assistant", "content": "<verified answer>"}],
 "language": "en", "family": "LEARNED", "id": "learned-<sha1>"}
```

- Only verified answers reach the bank: multi-source + composed +
  no verbatim dump + never identity + never time-sensitive. The
  upstream verifier already refused the rest; `promote_to_kb`
  refuses identity a second time (defense in depth).
- Rows dedupe by normalized question; empty/too-long answers are
  refused; nothing in the path raises.
- Storage mirrors the learn queue: Firestore collection `sft_bank`
  when connected, else disk `data/sft_bank.jsonl` (same redeploy
  caveat as the learn queue until Firestore variables are set).
- Visible in `/v1/health`: `sft_bank_rows`, `learn_rejected_dump`
  (records whose verification failed on the verbatim-dump guard —
  proof the guard works). Rows are harvestable via
  `GET /v1/learn/export` → `sft_bank` key.

## Staged KB growth — honest numbers

No daily limit is imposed on the learner (owner order: parameters
first, full speed). The real limits are (a) how fast the queue
fills — it fills from questions users actually ask — and (b) free
search latency/quota. The numbers below are what the code can
sustain, not wishes.

| Stage | What | Rate | KB target |
|---|---|---|---|
| 1 — live now | Learner-driven: every verified learn adds 1 KB doc + 1 SFT row. Worker: 5 records/min, 60 s loop, continuous. | Queue-limited: ~5–50 verified docs/day at current (single-user) traffic; ceiling 7,200/day if the queue were always full | 5,195 → ~5,500 in a month |
| 2 — next build | Curated bulk ingestion: verified bulk sources per language (Wikipedia/Wikidata dumps, phrasebooks, dictionaries), same verification rules, Sindhi first | 1,000–5,000 docs/week once the ingestion pipeline exists (NOT built yet — roadmap) | 10k in 2–3 months, 100k long-term |
| 3 — training data | Frozen 100k SFT + KB export 5,119 + live bank rows merged per fine-tune | Each fine-tune merges the bank (dedupe against the frozen 100k first) | Sindhi 5,446 → 15,000 rows |

**Trillions-scale KB: aspirational, not a plan.** A trillion docs
needs industrial crawling, storage and verification no free tier
can hold. The honest target is verified quality + per-language
coverage (Sindhi first), not a trillion unverified rows. A million
verified docs is the real long-term horizon, and only with bulk
ingestion (Stage 2) + the training pipeline.

## Self-training in 1–2 weeks — what is real vs roadmap

- **DONE (this deploy):** the fast verified auto-learner (60 s
  loop, batch 5, continuous) + the SFT bank (learner → verified
  row → bank) + health counters proving both move.
- **REALISTIC in 1–2 weeks:** the loop proven live (health counters
  moving, re-ask tests passing, bank rows growing) + the first
  merge of bank rows into the training data + a first LoRA
  fine-tune run on Colab (Route B: ~2 hrs GPU for full SFT).
- **NOT achievable in 1–2 weeks on free resources:** full neural
  self-training of a billion-parameter model inside the server.
  Neural training needs a GPU; the Railway free tier has none
  (and tiny RAM). Training runs on Colab GPU; the server-side
  part is the learner loop + the bank + wiring the trained model
  in afterwards.
- **Serving the trained model (roadmap):** a 1.5B fp16 model is
  ~3 GB — the Railway free tier cannot serve it as-is. Options:
  quantized GGUF (~1 GB) + a host with enough RAM, or an API
  host. No serving decision yet; do not claim the model is live
  until a serving route is built and verified.

## Verification rules (unchanged — owner order: never learn wrong again)

1. ≥ 2 distinct source domains, research status "ok", real claim.
2. Composed answer only — never a verbatim dump (overlap guard,
   ≥ 2 sentences at ≥ 0.9 overlap = rejected, counted in health).
3. Identity/mission questions: never researched, never learned.
4. Time-sensitive facts (prices, leaders, news): never learned.
5. Every learned record carries its evidence domains; the export
   shows them for admin review.
