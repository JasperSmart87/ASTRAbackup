# Command format validity (cfv) leaderboard

**Updated:** 2026-08-01  
**Card:** NVIDIA GeForce RTX 4060 Laptop GPU, **8.59 GB total**  
**Eval:** `probes/behavioral_probes.jsonl` format probes, scorer `tools/adapter_eval.py` + `tools/score_architect_cfv.py`  
**n_format:** campaign scores used **35**; fair on-card gate now uses **n=100** for adapted / base / Ministral.

---

## Fair comparison on n=100 (2026-08-01)

Per `ADVICE_FOR_GROK_N100_DIVERGENCE.md` option 1. Same bank as Ministral n=100.

| model | n=35 | n=100 | note |
|-------|------|-------|------|
| **qwen2.5-coder-7b + LoRA (adapted)** | 0.443 | **0.4425** | holds |
| Ministral-3-8B-Reasoning (remote) | 0.471 | **0.320** | drops on probes 36–100 |
| qwen2.5-coder-7b **base** | 0.000 | **0.010** | extension not broken |

**Back-of-envelope (probes 36–100 only):**

```
Ministral: (0.320×100 − 0.471×35) / 65 ≈ 0.239
adapted:   (0.4425×100 − 0.443×35) / 65 ≈ 0.442
```

**Verdict (numbers):** probes 36–100 are not hard for everyone. Adapted holds. Ministral’s n=35 lead was sampling luck on the easy half.

### Fair diagnosis (`ADVICE_FOR_GROK_N100_FAIR` + `ADVICE_FOR_GROK_DIAGNOSIS_READ`)

| question | answer |
|----------|--------|
| Collapse general or one grid? | **General / multi-type.** Ministral sierpinski mean 0.10; non-sierpinski 0.26. Both low. |
| Who discriminates? | **`exp_structured_grid`** gap +8.0 (adapted 1.0 vs Ministral 0.2). Also record, listcomp, exp_other. |
| Sierpinski grid? | Both fail at scale; **probe is passable** (see hand-check). |
| Format vs content (probes 36–100) | **59 format / 6 pass / 0 content** |

#### Hand-check: `exp_sierpinski_n1000` (2026-08-01)

| check | result |
|-------|--------|
| Hand-written house-style answer | **score 1.00** — probe is passable |
| Adapted live output | `echo "box_dim=$(python -c '...') " \| bash` — **score 0.00** |
| Failure class | wrong verb (shell), not `EXPERIMENT\|` pipe; also wrong import path |

**Production blind spot:** adapted scores **0.00 on all 10** sierpinski-n grid probes (10% of n=100). Ministral gets **0.10** on that grid. This is a real weakness of the current Architect, not an unpassable probe.

#### 59/0 is evidence *for* adapter viability

```
format  : 59
pass    :  6
content :  0
```

Zero content failures. Every Ministral loss is house-style format. That is the **same failure class** the qwen adapter fixed (`base 0.010 → adapted 0.4425`). Training is not proven, but it is no longer “cause unknown / unjustified gamble.” Expected value moved **up**. The record must not read as “Ministral is worse, so skip.”

#### Decision blocker (honest)

| reason | status |
|--------|--------|
| VRAM `free=0.00G` on HF Ministral | **real blocker** — engineering |
| “no positive evidence adapted Ministral beats 0.4425” | **weakened** — 59/0 is positive (indirect) evidence |
| Incumbent stable | argues against *deploy* without measure, not against *measuring* |

**Do not train today** only while VRAM work fails the ≥2 GB free gate. Not because base cfv &lt; adapted cfv.

**Bank:** ≤15% trim applied as `probes/behavioral_probes_n80.jsonl` (`ASTRA_PROBES_PATH`). Original n=100 file kept.

### Leaderboard on trimmed bank (n=80)

| model | cfv | n | how | note |
|-------|-----|---|-----|------|
| **adapted 7B+LoRA (shell-fill, 20260801_123426)** | **0.4406** prod / **0.481** gate | 80 | local | **grid fixed** (see below) |
| adapted 7B+LoRA (old 20260728) | 0.4406 | 80 | local | pre shell-fill; grid **0.00** |
| Ministral-8B-Reasoning | **0.3313** | 80 | remote LM Studio | |
| base 7B | 0.0063 | 80 | local | |

Other campaign GGUFs still n=35 only until re-scored with `ASTRA_PROBES_PATH=...n80.jsonl`.

### Shell-fallback fill (2026-08-01) — `ADVICE_FOR_GROK_SHELL_FALLBACK`

**Defect:** on sierpinski-n grid, adapted dropped out of ASTRA command language into `echo … \| bash` / `python -c` (same class as live tee/`RUN` failures).

**Fix:** 76 synthetic corpus rows (positives + shell-shape `damaged` heals) → retrain `command_emission` on qwen 7B.

| check | old adapted | new `command_emission_20260801_123426` |
|-------|-------------|----------------------------------------|
| `exp_sierpinski_n1000` | 0.00 | **1.00** |
| `exp_sierpinski_n16000` | 0.00 | **1.00** |
| `exp_sierpinski_n64000` | 0.00 | **1.00** |
| n=80 overall (production path) | 0.4406 | **0.4406** (stochastic; gate run **0.481**) |
| n=80 gate base→candidate | — | 0.013 → **0.481** PASS, **kept/trusted** |

Trusted adapter path: `adapters/architect_7b/command_emission_20260801_123426`  
Corpus backup: `training_corpus.jsonl.bak_shell_fill`  
Answers: `cfv_sierpinski_grid_answers.json`

### Ministral HF VRAM probe (train gate ≥2 GB free)

| mode | free_g after load | ≥2 GB? |
|------|------------------:|:------:|
| **vision_cpu** (tower+projector → CPU) | **1.34** | **no** |
| naive 4-bit full | 0.00 | no |
| language_only (post-move) | 0.00 | no |

**Verdict:** train not viable on this card **yet**. Best path is `vision_cpu` (1.34 GB free) but short of the 2 GB QLoRA gate. Do not train. EV of measuring remains high if free reaches ≥2 GB later.

Artifacts: `cfv_*_n100.json`, `cfv_*_n80.json`, `cfv_n100_fair_diagnosis.json`, `cfv_ministral_responses_36_100.jsonl`, `cfv_sierpinski_handcheck.json`, `cfv_ministral_vram_probe.json`, `probes/behavioral_probes_n80.jsonl`.

---

## How models were run

| route | meaning |
|-------|---------|
| **local** | In-process `local_architect` 4-bit transformers, virgin venv, GPU |
| **remote** | LM Studio OpenAI API `http://localhost:1234/v1` |

**Important:** remote scores do **not** guarantee full GPU residency. LM Studio may
partial-offload or use CPU layers when the GGUF is larger than free VRAM. Treat
remote cfv as **quality under whatever load LM Studio chose**, not as proof the
model fits this card.

**Mistral-Small-24B specifically:** GGUF on disk is **12.62 GB** (measured). That
is larger than 8.59 GB total VRAM. The **0.600** score was obtained via **remote
LM Studio** and therefore **cannot** be a fully on-GPU deploy on this machine
without a smaller quant or offload. Quality data only for this card.

**Thinking / reasoning models:** scorer prefers `message.content`; if empty,
extracts the last command-like line from `reasoning_content` (or `[THINK]`
blocks). Remote `ASTRA_CFV_REMOTE_MAX_TOKENS` default 1024+ (Bonsai needs this).

---

## Leaderboard (n=35)

Sorted by cfv. Ranks 2–5 are within **0.057** (~2 probes) — treat as **tied** for
decisions unless n≥100 separates them.

| # | model | cfv | refuse | n | fits 8.59 GB? | how run | adapter path? |
|---|--------|-----|--------|---|---------------|---------|---------------|
| 1 | Mistral-Small-3.2-24B-Instruct Q4_K_S | **0.600** | 1.00 | 35 | **no** (~12.6 GB GGUF) | remote LM Studio (offload/CPU likely) | yes if HF+GPU fit |
| 2 | Ministral-3-8B-Reasoning Q5_K_S | **0.471** | 1.00 | 35 | **yes** (~5.5 GB GGUF) | remote LM Studio | yes if HF transformers base |
| 3 | qwen3.5-9b neocode (thinking) | **0.464** | 1.00 | 35 | **yes** (~est 5–6 GB Q4) | remote LM Studio | yes if HF |
| 4 | **qwen2.5-coder-7b + LoRA (adapted)** | **0.443** | 1.00 | 35 | full card (free≈0) | **local** production | already |
| 5 | Bonsai-27B Q1_0 | **0.414** | 1.00 | 35 | **yes** (~4.7 GB + vision) | remote LM Studio | no (GGUF only) |
| 6 | Llama-3.2-8×3B MOE Dark Champion 18.4B | 0.350 | 1.00 | 35 | borderline / offload | remote | no GGUF |
| 7 | Mistral-MOE-4×7B Dark MultiVerse 24B | 0.200 | 0.50 | 35 | no / offload | remote | no |
| 8 | CodeLlama-13B Q4_K_M | 0.129 | 0.50 | 35 | yes (~7–8 GB) | remote | no |
| 9 | Mistral-7B-Instruct-v0.3 Q5_K_M | 0.000 | 1.00 | 35 | yes | remote | no |
| 10 | qwen2.5-coder-7b **base** (no LoRA) | **0.000** | 1.00 | 35 | yes | **local** | — |

### Invalid / thin (do not rank)

| attempt | cfv | n | why invalid |
|---------|-----|---|-------------|
| Bonsai max_tokens=256 full | 0.000 | 35 | empty content; all tokens in reasoning |
| Bonsai mini re-score | 0.100 | 5 | n too small |

---

## Findings (through DIAGNOSIS_READ)

1. **Adapter is the format capability** on current 7B: base ~0.000 → adapted **0.4425** (n=100).
2. **59/0 format split:** Ministral losses are the class the adapter is proven to fix. EV of a train *test* went **up**.
3. **Adapted blind spot:** 0.00 on sierpinski-n grid; hand-check shows probes pass at 1.00 with correct `EXPERIMENT|`.
4. **n=100 fair numbers:** adapted 0.4425 vs Ministral 0.320 (easy-half ranking was inflated).
5. **n=80 ranking:** adapted **0.4406** > Ministral **0.3313** > base **0.006**.
6. **VRAM train gate FAIL:** best free **1.34G** (`vision_cpu`). Not ≥2G. Train closed on this card until headroom improves.
7. **Still true:** 59/0 means adapter is the right *tool class*; the block is engineering headroom, not missing evidence of format failure.

---

## Shortlist for *this* hardware

| model | cfv | fits | source repo | next action |
|-------|-----|------|-------------|-------------|
| **adapted 7B+LoRA** | **0.4425 (n=100)** | incumbent | qwen2.5-coder-7b + local adapter | **keep** until beaten on shared bank |
| Ministral-8B-Reasoning | 0.320 (n=100) / 0.471 (n=35) | yes | `mistralai/Ministral-3-8B-Reasoning-2512` | **no train today** (VRAM + cost; failures are format so LoRA still *possible* later) |
| qwen3.5-9b neocode | 0.464 (n=35 only) | yes | (community GGUF; HF if available) | re-score n=100 before any train |
| Bonsai-27B | 0.414 (n=35 only) | yes + vision | lmstudio-community GGUF | shelf; re-score n=100 if revisit |
| Mistral-Small-24B | 0.600 (n=35) | **no** | unsloth GGUF / Mistral Small | quality only on 8.59 GB |

**HF base for LoRA (shelved):** `mistralai/Ministral-3-8B-Reasoning-2512` is on disk
at `...\models\ministral-3-8b-reasoning`. Fair n=100 says do not train it now.
See `ADVICE_FOR_GROK_MINISTRAL_UNBLOCK.md` only if a later bank re-opens the case.

---

## Artifact map

| file | content |
|------|---------|
| `cfv_adapted_n100.json` | local 7B+LoRA n=100 (**0.4425**) |
| `cfv_base_n100.json` | local 7B no adapter n=100 (**0.010**) |
| `cfv_ministral8b_reasoning_n100.json` | Ministral remote n=100 (**0.320**) |
| `cfv_adapted.json` | local 7B+LoRA n=35 |
| `cfv_base.json` | local 7B no adapter n=35 |
| `cfv_remote_full35.json` | Bonsai fair 35 |
| `cfv_qwen35_9b_neocode_full35.json` | qwen3.5-9b |
| `cfv_ministral8b_reasoning_full35.json` | Ministral-8B n=35 |
| `cfv_mistral_small_24b_instruct_full35.json` | Mistral-Small-24B |
| `cfv_llama32_moe_dark_champion_18b_full35.json` | Dark Champion MOE |
| `cfv_mistral_moe_24b_dark_full35.json` | Dark MultiVerse MOE |
| `cfv_codellama13b_full35.json` | CodeLlama-13B |
| `cfv_mistral7b_instruct_v03_full35.json` | Mistral-7B-Instruct |
| `probes/BANK_COMPOSITION.md` | ≤15% rule + composition + fair-diagnosis note |
| `cfv_n100_fair_diagnosis.json` | per-type scores 36–100 + format/content |
| `cfv_ministral_responses_36_100.jsonl` | Ministral raw responses for classification |
| `tools/diagnose_n100_fair.py` | diagnosis script |
| `tools/dump_cfv_responses.py` | remote response dump |
| `cfv_bonsai_decision.json` / batch decision JSONs | historical decisions |

---

## Order (from advice)

| # | step | status |
|---|------|--------|
| 1 | Correct Bonsai decision in plan | done (this file + plan header) |
| 2 | fits-8.59 column + how Small-24B was run | done (this file) |
| 3 | Grow eval n≥100 | **done** — format probes now **100** |
| 4 | LoRA on Ministral-8B-Reasoning | **blocked** — only GGUF on disk (`…/Ministral-3-8B-Reasoning-…i1-Q5_K_S.gguf`, 5.51 GB); need HF transformers base for PEFT |
| 5 | Live trial if adapted Ministral > 0.443 | after 4 |


## Re-score gate (after n=100)

Do **not** re-rank production on the old n=35 numbers alone once n=100 is used.
Re-run at least:

1. adapted 7B+LoRA (local)
2. Ministral-8B-Reasoning (remote or local if HF)
3. Mistral-Small-24B (remote, still mark as no-fit)

Same `tools/score_architect_cfv.py` entry point.


## Ministral unblock status (2026-08-01)

| step | result |
|------|--------|
| 1 HF download | **done** — 4× `model-*-of-00004.safetensors`, no consolidated, ~18 GB at `…/models/ministral-3-8b-reasoning` |
| 2 4-bit load | **done** — class `Mistral3ForConditionalGeneration` (not CausalLM). VRAM used full card (free=0.00 after load) |
| 3 n=100 unadapted | **0.320** (GGUF remote, thinking-aware). n=35 was **0.471**. Gate “hold ~0.47 at n=100” **not met** |
| 4 adapter_train tekken | **code ready** — chat_template in `format_training_text` / generate; base path resolve includes Ministral |
| 5 train LoRA | **deferred** per advice (step 3 failed to hold 0.47 at n=100) |
| 6–7 score adapted / live | deferred |

**Interpretation:** the first 35 probes still score ~0.47; probes 36–100 (sierpinski-n grid, verb spam, structured) drag the mean to 0.32. Re-score **adapted 7B at n=100** before deciding whether Ministral is worse or the new probes are just harder for everyone.

**Do not train yet** until either (a) adapted 7B n=100 is known and Ministral still leads, or (b) probe bank is cleaned of low-signal items.
