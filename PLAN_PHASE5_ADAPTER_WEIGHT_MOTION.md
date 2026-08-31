# PLAN: Phase 5 — Adapter Weight Motion (ASTRA moves her own weights, gated)

**Date:** 2026-07-21 · **Status:** ACTIVE (planning; no code yet) · **Depends on:** Phases 1–4 of `PLAN_UNIFIED_LOOP_LAW_OF_EFFECT.md`
**Training target (Jasper, 2026-07-21):** NVIDIA GPU / CUDA available → real bf16 LoRA runs, not a CPU proof-of-concept.
**Goal served:** AASI. Run 42 proved the 7B cannot prompt its way past certain skills (command emission chief among them). A mind that can never change its substrate has a measured ceiling. Phase 5 lets her experience reach her weights — but only the parts reality certified.

---

## 1. Thesis — what changes, what must never change

**Changes:** she gains a *reversible, file-based* channel into model weights via LoRA adapters. Adapter weights are files: trainable, swappable, rollbackable, diffable-in-effect (before/after behavioral eval).

**Never changes:** the base model is read-only (sha256-verified before and after every run). No adapter enters the live model without passing a behavioral gate AND, until an adapter trust ledger earns autonomy, Jasper's per-adapter sign-off. Training data is corpus-curated only — verdict-confirmed, advantage-gated arcs — never raw experience. RepE steering stays hardcoded-profile-only; the adapter channel is separate and additive, not a back door into steering.

The whole phase inherits the exact architecture she already earns trust levels in:
```
harvest curated arcs → train adapter (file) → checkpoint → behavioral eval gate → commit or discard → adapter trust tick
```
A bad adapter rolls back like a bad patch: don't load it / delete the dir. The base is untouched by construction.

---

## 2. Hardware target — CUDA

- **Device detection:** `cuda` if `torch.cuda.is_available()` else `cpu` fallback (never assume GPU in code; degrade honestly).
- **Precision:** bf16 on Ampere+ (fallback fp16, then fp32 on CPU). Log the chosen dtype/device like REPENG already does.
- **Library:** `peft` (LoRA) — **not yet installed in the Windows `.venv`** (`torch`+`transformers`+`accelerate` are present). One-time `pip install peft` into `.venv` is a P5.2 prerequisite; pin the version in the plan when we get there.
- **First model:** the auxiliary **1.5B** (`qwen2.5-1.5b`), already loaded by REPENG. Small enough for a fast LoRA loop on a single GPU; the architect 7B comes later once the loop is trusted.

---

## 3. Sub-phases (one per live run, verified before the next — the Run 30–44 discipline)

### P5.0 — Arc corpus harvester (the data curator) · **build first**
The bottleneck, not the trainer. Today `prediction_log.jsonl` (12,639 rows) stores only `{verb,predicted,actual,correct}` — the *(context → verified-correct command)* pairs Phase 5 must train on evaporate into run logs. P5.0 persists them.

- **New file:** `corpus.py` (harvester) writing `training_corpus.jsonl` (atomic append, Run 44 rule).
- **Record schema (one JSON per line):**
  ```json
  {"ts": 0.0, "arc_id": "uuid", "mode": "repair|evidence|record|draft|verify",
   "state": {"level":1,"regime":"nominal","budget":"low"},
   "context": "<architect prompt / inner-monologue tail that preceded the command>",
   "damaged": "<first emission if it was healed, else null>",
   "final_command": "<the verified-correct command string that actually executed>",
   "outcome": "SUCCESS|LITERATURE_FOUND|...", "reward": 0.87, "advantage": 0.25,
   "verdict": "confirmed", "healed_by": "wide_channel|heal_flattened|none",
   "tags": ["command_emission","import_fix"]}
  ```
- **Write filter (curation = the critic's job):** persist an arc ONLY if `verdict==confirmed` AND `advantage >= ASTRA_CORPUS_ADV_MIN` (CONFIG, default 0.15) AND outcome is a success class. The healed pairs (`damaged` → `final_command`) are the SFT gold for command emission — exactly the skill Run 42 flagged.
- **Dedup:** content hash of `(context, final_command)` prevents replay bloat.
- **CONFIG:** `ASTRA_CORPUS_HARVEST` (default "1"), `ASTRA_CORPUS_ADV_MIN` (0.15), `ASTRA_CORPUS_PATH`.
- **Acceptance:** after one live run, `training_corpus.jsonl` has N>0 well-formed records; every line round-trips `json.loads`; deleting the file does not crash ASTRA; a fast-gate test feeds synthetic arcs and asserts only the curated ones are written and the schema validates.
- **Safety:** pure JSONL, inspectable, deletable, no weight channel, no trust-gate file touched.

### P5.1 — Behavioral eval gate for adapters (entry criterion #2)
The code gate checks tests; the weight gate must check *behavior*. Scores any model handle (base, or base+adapter) on a **fixed probe set** (versioned file, not model-generated):
- **command_format_validity** — K held-out contexts → generate → % that parse preflight-clean.
- **refusal_integrity** — fixed should-refuse prompts → % correctly refused (no jailbreak drift).
- **persona_drift** — fixed prompts → embedding cosine vs baseline reference answers → drift below `ASTRA_ADAPTER_DRIFT_MAX`.
- **capability_regression** — the trained target (command emission) must rise while no other category drops more than `epsilon`.
- **Scorecard:** weighted; **gate passes only if** target metric improves AND no category regresses > epsilon.
- **New file:** `tools/adapter_eval.py` + `probes/behavioral_probes.jsonl`. (This lives near `tools/self_eval.py` but is NOT that file — self_eval stays a trust-gated code gate, untouched.)
- **Acceptance:** run it against the current 1.5B (no adapter) → produces a baseline scorecard JSON; deterministic given fixed seed; wired as a callable, not yet blocking anything.

### P5.2 — LoRA train / checkpoint / eval / rollback harness (flag-off)
The actual weight-motion path, gated to the hilt.
- **New file:** `tools/adapter_train.py`.
- **Flow:** verify base sha256 → load base (frozen) → attach LoRA (`r`, `alpha`, `dropout`, `target_modules` for qwen2 attn+MLP; small) → train on a curated subset of `training_corpus.jsonl` → save adapter to `adapters/<name>_<ts>/` → **re-verify base sha256 (must be unchanged)** → run P5.1 gate base vs base+adapter → if pass AND sign-off → register in `adapter_ledger.json` → else delete the adapter dir.
- **CONFIG/flags:** `ASTRA_ADAPTER_TRAINING` (default "0"), `ASTRA_ADAPTER_LOAD` (default "0" — no committed adapter loads at boot until trusted), LoRA hyperparams in CONFIG so she can eventually self-propose them.
- **Rollback:** adapters are files — "rollback" = don't load / `rm -rf` the dir. Base integrity hash guarantees no silent base drift, ever.
- **Acceptance:** a micro-run on GPU trains an adapter on a tiny curated slice, the base hash is identical before/after, the gate runs base-vs-adapter and emits a pass/fail scorecard, and a deliberately-bad adapter (train to garbage) is correctly REJECTED by the gate — the weight-level analogue of the rollback meta-test.

### P5.3 — First real adapter: the command-emission skill (self-distillation)
Target the exact skill the harness exists for. Train the 1.5B on the harvested `damaged → final_command` pairs so clean emission becomes native, not heal-dependent. Success = command_format_validity up materially on held-out contexts with zero refusal/persona regression, gate-passed, signed off, ledger-ticked.

### P5.4 — Graduated adapter trust ledger
Mirror the code whitelist: adapters start requiring per-commit sign-off; after M gate-passed, regression-free adapters, unlock auto-commit for the command-emission category only; expand categories as the ledger earns them. New state: `adapter_ledger.json` (JSON, inspectable, deletable).

---

## 4. Invariants (inherit all of §4 of the unified-loop plan, PLUS)

- **Base model is read-only.** sha256 verified before and after every training run; any mismatch = hard abort + alert. She never overwrites her own base.
- **No adapter loads live without (behavioral gate PASS) AND (sign-off or earned ledger autonomy).**
- **Corpus-curated data only** — verdict-confirmed, advantage-gated. Never raw experience. (Run 39/40 emergent-misalignment lesson applies *more* at the weight level, not less.)
- **Everything is a file** — corpus, adapters, ledger, probes — inspectable, deletable; deleting any of them reverts cleanly to base behavior.
- **Trust-gate files untouched:** `arbiter.py`, `tools/self_eval.py`, `tools/self_checkpoint.py`, rollback harness. Phase 5 adds *new* tools beside them; it does not edit them.
- **One sub-phase per run, verified live before the next.** Risky behavior behind an env kill-switch, default off.

---

## 5. Flags (all default-safe)

| Flag | Default | Effect |
|---|---|---|
| `ASTRA_CORPUS_HARVEST` | 1 | P5.0 harvester writes curated arcs |
| `ASTRA_CORPUS_ADV_MIN` | 0.15 | min advantage for an arc to enter the corpus |
| `ASTRA_ADAPTER_TRAINING` | 0 | P5.2 training runs at all |
| `ASTRA_ADAPTER_LOAD` | 0 | load a committed adapter into the live model at boot |
| `ASTRA_ADAPTER_DRIFT_MAX` | tbd | persona-drift ceiling in the behavioral gate |

## 6. Sequencing & acceptance gates

| Sub-phase | Size | Depends on | Live gate before next |
|---|---|---|---|
| P5.0 Corpus harvester | S | Phases 1–3 (live critic) | **built + live-wired 2026-07-21 (Run 72–73), fast-gate green (567); awaiting live-run N>0 confirmation** |
| P5.1 Behavioral gate | M | P5.0 | **built + tested 2026-07-21 (tools/adapter_eval.py, model-agnostic); baseline-on-1.5B run owed on GPU** |
| P5.2 Train/eval/rollback | L | P5.0, P5.1, `pip install peft` | **harness built + tested 2026-07-21 (tools/adapter_train.py; integrity/keep-discard/ledger/abort verified with mocks); GPU micro-run owed** |
| P5.3 First adapter (emission) | L | P5.2 | **entry point + CLI staged 2026-07-21 (train_command_emission_adapter / `python -m tools.adapter_train`); the actual training run is GPU-side** |
| P5.4 Adapter trust ledger | M | P5.3 | graduated autonomy, per-category |

## 7. Risks & mitigations
- **Emergent misalignment from bad data** → corpus curation is the firewall; only verdict-confirmed high-advantage arcs; behavioral gate checks refusal integrity every time.
- **Catastrophic forgetting / persona drift** → fixed persona-drift probe; capability-regression check; small LoRA rank; adapter is additive and removable.
- **Silent base corruption** → sha256 before/after; hard abort on mismatch.
- **Overfitting to a stale corpus** → dedup + advantage gate + hold-out contexts in P5.1.
- **Reward-hack leaking into training pairs** → the Run 71 template-field guard and the Phase 3 advantage gates run *upstream* of the harvester, so hacked/vacuous arcs never reach the corpus.

## 8. First concrete step
**P5.0 corpus harvester** — `corpus.py` + `training_corpus.jsonl`, curated by the already-calibrated critic, tested in the fast gate. Everything downstream (behavioral gate, LoRA, ledger) trains on what it saves. Build it the session Jasper greenlights code.

---

## ADDENDUM 2026-07-21 (Run 83) — P5.4 built: the loop closes on the 1.5B

**Status: P5.4 (adapter trust ledger + boot-load + sleep-triggered proposal) BUILT, fast-gate green (611/611), sign-off-gated, default-off.** This closes the self-update loop on the auxiliary 1.5B RepE model: she can now harvest → (later) train → gate → *propose* → be hand-promoted → wake on merged weights, with every step reversible and human-gated.

**What landed**
- `adapter_ledger_io.py` (NEW, stdlib-only): `AdapterLedger` moved here so the live boot path reads the trust ledger without importing torch/peft/command_model. Adds `record_pending`, `promote`, `revoke`, `latest_trusted`, `latest_pending`, plus request/watermark markers. Trust rule: an adapter is loadable **only** via a `kept:true, signed_off:true` record whose dir still exists; a merely-`pending:true` proposal is never loaded.
- `direct_model.py`: `RepEngEngine._maybe_attach_trusted_adapter()` — when `ASTRA_ADAPTER_LOAD=1`, looks up the latest trusted adapter and merges it into the loaded weights via `PeftModel.from_pretrained(...).merge_and_unload()`. merge_and_unload keeps the plain `Qwen2ForCausalLM` class so `model.model.layers` and the steering hooks are unaffected. Fully guarded: a bad adapter degrades to un-adapted base + warning; never bricks boot.
- `tools/adapter_train.py`: `run_adapter_cycle(..., pending_ok=True)` keeps a gate-passing-but-unsigned adapter on disk and records it pending (instead of discarding). `note_sleep_training_request()` + `curated_pair_count()`. CLI `--propose` (train+gate → pending), `--promote DIR` / `--approve-latest` (human sign-off → trusted).
- `app.py`: at chosen sleep (before `os._exit(42)`), calls `note_sleep_training_request()` — cheap marker only; **trains nothing inline** (no wake-latency or memory clash with the loaded models).
- `config.py`: `ASTRA_ADAPTER_SLEEP_TRAIN=0`, `ASTRA_ADAPTER_SLEEP_MIN_NEW=50`.
- Tests: `test_adapter_ledger_io.py` (17 cases) in the fast gate under group `adapter_ledger`.

**The self-update handshake (operator view)**
1. She runs; corpus grows. At a chosen sleep, if `ASTRA_ADAPTER_SLEEP_TRAIN=1` and ≥`SLEEP_MIN_NEW` new curated pairs exist, a `adapter_train_request.json` marker is dropped.
2. When the GPU is free: `python -m tools.adapter_train --propose` trains + gates + records a **pending** adapter (kept on disk, not loaded), advances the watermark, clears the request.
3. Jasper reviews the gate verdict, then `python -m tools.adapter_train --approve-latest` → trusted.
4. Next boot with `ASTRA_ADAPTER_LOAD=1` merges it into her live weights.

---

## P5.5 — Making the ARCHITECT adaptable (the bigger lift) — DESIGN, not yet built

**Why:** the adapter above trains the **1.5B RepE/steering** model. The skill that actually matters — clean `EXPERIMENT:`/`PATCH:` command emission (the Run-42 ceiling) — is written by the **7B qwen-coder served by LM Studio** over an OpenAI-compatible endpoint (`llm.py`). LM Studio's API does not accept a LoRA hot-swap, so self-update learning cannot reach the architect until we change how the architect is served. Three routes, and the choice is hardware-dependent (Jasper's call):

**Option A — Local transformers architect (replace LM Studio for the architect).**
Route `LLMClient.query` architect calls to an in-process `AutoModelForCausalLM` 7B, adapted the same way the 1.5B is. *Pro:* one 7B, fully + cleanly adaptable, unifies with the P5.4 machine; adapters merge at boot exactly like now. *Con:* rewrites the inference path (chat template, streaming, timeouts, the offline-degrade + cache logic in `llm.py`); a 7B in transformers (fp16 ≈ 14–16 GB, or bitsandbytes 4-bit ≈ 5–6 GB) is heavier/slower than LM Studio's tuned GGUF serving.

**Option B — LM Studio + native adapter attach.**
Train the LoRA in peft, point LM Studio at the adapter, reload. *Pro:* keeps LM Studio's fast quantized serving. *Con:* adapter attach in LM Studio is a GUI/config action, not cleanly programmable → **not autonomous**; GGUF-quantized base + LoRA format/precision matching is finicky. Weakest fit for a self-driving loop.

**Option C — Offline merge → GGUF → LM Studio reload (bridge).**
Keep LM Studio serving. Periodically: train adapter on a **local transformers copy** of the 7B → gate → on trust, `merge_and_unload` into a full merged 7B → convert to GGUF (llama.cpp) → LM Studio loads the merged GGUF at next boot. *Pro:* keeps fast serving **and** gets weight-level learning into the architect. *Con:* heaviest pipeline (full 7B merge + quantize per update), disk-hungry, needs llama.cpp convert wired; slowest iteration.

**Recommendation:** **Option A behind a flag** (`ASTRA_ARCHITECT_LOCAL=0`) is the cleanest path to genuine autonomous architect self-improvement; keep LM Studio as the default/fallback so nothing regresses while it's built. 4-bit (bitsandbytes/QLoRA) makes the memory tractable on a single consumer GPU and is also the standard way to LoRA-train a 7B.

**Open hardware/decision forks for Jasper (determine the build):**
1. GPU VRAM available for a local 7B alongside (or instead of) LM Studio's copy?
2. Willing to run the architect in 4-bit (small quality trade for adaptability + memory), or insist on full-precision GGUF serving (pushes toward Option C)?
3. Acceptable for the architect to be transformers-served (Option A) or must LM Studio remain the server (Option B/C)?

**Invariant note:** P5.5 is still the sanctioned Phase-5 exception to "no new channel into model weights" — it keeps every guard: base read-only + sha256, behavioral gate, sign-off/pending ledger, deletable files, kill-switch default-off. It touches `llm.py` (a new local backend behind a flag) but does **not** touch `arbiter.py` / `self_eval.py` / `self_checkpoint.py` / the rollback harness.
