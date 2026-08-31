# PLAN: The Unified Loop — Law of Effect, Actor-Critic, One Organism
**Date:** 2026-07-12 · **Status:** ACTIVE — Phase 1 implemented Run 45 (awaiting live acceptance); **Phases 2–4 implemented Run 46 (2026-07-13)**: critic.py online (predict/resolve/calibration, [CRITIC] logs), advantage-clipped policy updates ON by default (kill-switch `ASTRA_ADVANTAGE_UPDATES=0`), coping/Loom lesson gate at `ASTRA_LESSON_ADV_MIN` (0.15), actor joint coded but OFF (`ASTRA_ACTOR_COUPLING=1` for the supervised run), trust ledger line rides every prompt. Live gates still owed in order: P2 calibration-beats-baseline → P3 no-saturation/kill-switch-clean → P4 supervised run. Phase 5 = destination with entry criteria (Jasper 2026-07-12: concessions are temporary)
**Goal served:** Autonomous Agentic Self-Improvement. An agent cannot improve what it cannot perceive, cannot perceive what it does not predict, and cannot learn from what it does not credit correctly.

---

## 0. The one-sentence design

Close a single loop that currently exists as five disconnected organs:

```
        SEE                PREDICT              DO                 JUDGE              CARE
  ground-truth   →   critic forecasts   →   bandit picks   →   deterministic  →   advantage-scaled
  verdict of          scalar reward         among HER OWN        Outcome            update of the
  last step           for each option        candidates          verdict            chosen option
        ↑                                                                              |
        └──────────────────────────────────────────────────────────────────────────────┘
```

Thorndike's cat: it could **see** the box, it could **do** something (paw the latch), and it had a **reason to care** (fish outside). Learning = strengthening the action that actually opened the door. PPO's contribution is the *shape* of the caring: update proportional to **advantage** (result minus expectation), with **clipped** step sizes so no single cycle can capsize the policy.

---

## 1. Inventory — what already exists, and what each piece really is

| RL concept | Existing organ | Current state |
|---|---|---|
| Environment + reward events | `outcome.classify_outcome` → `Outcome(label, success, step_advanced)` | **Works.** Deterministic, honest. Underused. |
| Observation | `last_action_result` + Run 39 verdict header | **Broken/silent** (see §2a). |
| Critic | `oracle.py` (forecast → surprise/valence) | Exists but **degenerate**: conf pinned ~0.95, surprise quantized (0.32/0.38/0.81 repeating in every log). Narrative, not numeric. Never scored against reward. |
| Second critic | Mirror verb-predictor | Degenerate (RESEARCH 80/80, known open item). |
| Actor / policy | `efficacy.EfficacyPolicy` (Thompson-sampled Beta arms per context) | Works mechanically, **decoupled from behavior** (see §2c). |
| Advantage | — | **Does not exist.** Reward is raw + crude clamps (`reward clamped 0.80 -> 0.35`). |
| Clipping | `max_evidence=12` renormalization | Half-exists (bounds saturation, not per-step size). |
| Puzzle box | Apprentice queue (Run 37) + trust ledger | Works as of Run 44. Graded boxes, escape = commit, fish = trust tick. |
| Lesson consolidation | `coping.py` learner + Loom | Works, but fires on raw temporal adjacency → superstition-prone (Run 40 purge; 2 new superstitions re-accreted live on 2026-07-12: "SELF_IMPROVE worked" 15:17, "PATCH worked" 15:18). |

Everything needed is on the table. Nothing is wired to anything.

## 2. The three broken joints (each verified in live logs)

### a. SEEING — the verdict never reaches her eyes
The Run 39 weld surfaces `GROUND-TRUTH VERDICT OF YOUR LAST STEP:` as the first line of `last_action_result` — but only if `[OUTCOME]:` is present in that string. Trace (2026-07-12):
- `dream.py:2244` appends `[OUTCOME]: …` to `clean_log`, which becomes the **history** entry.
- `dream.py:1639` derives `last_action_result` from `history[-1].split("->", 1)[1]` — so tagged successes *should* carry it, **but**:
- ~~Failure paths bypass the tag entirely~~ **CORRECTED BY DATA (Run 45): failure entries ARE tagged; the silencer is meta-line interleaving — history[-1] is almost never the command entry (12 tagged vs 18 meta lines live). Fixed: backward scan to the newest tagged entry.** `ABORTED BY PREFLIGHT` / `ABORTED BY VERIFICATION` / `[COMMAND FAILURE]` cycles never pass through the `classify_outcome` → tag path. In the 15:06→15:25 log, *every* cycle was a failure path — and failure is exactly when she most needs the verdict. Result observed live: she narrated the failed apprentice PATCH as "LITERATURE_FOUND … successful" (15:14) and built on it.
- Secondary suspects to check during implementation: history-entry truncation clipping the tail tag; chained-command summaries.

### b. PREDICTING — a critic that is never graded becomes a fortune-teller
The oracle emits a *prose* forecast with confidence ~0.95 for nearly every cycle ("I will successfully issue the next Architect command…" — unfalsifiable), then computes "surprise" as semantic mismatch. It is never asked: *what reward do you expect this action to earn?* and never scored on it. A critic that predicts nothing checkable contributes nothing to credit assignment — it just seasons the mood.

### c. CARING — reward is credited to an organ that didn't act
`EfficacyPolicy.choose()` picks an abstract intervention (`BREAK_LOOP`, `APPLY_LESSON`, …) — then the LLM monologue independently emits whatever FINAL COMMAND it likes, enforcement possibly substitutes a third thing, and the arm gets the reward for all of it. Live example (14:41): `choose → APPLY_LESSON (theta~0.98)` → model does a RESEARCH restatement → reward clamped 0.35 → APPLY_LESSON's Beta updated. The bandit is being conditioned on someone else's behavior. **This is the deepest reason "the elements aren't one unit."**

---

## 3. Design — five phases, each independently shippable and testable

### PHASE 1 — SEEING (prerequisite for everything; smallest)
**Change:** every architect-command cycle, success *or* failure, produces an `Outcome` and carries `[OUTCOME]:` into the history entry — preflight aborts, verification aborts, and command failures included (`classify_outcome` already handles error strings; route the failure paths through it). The Run 39 header then fires on every cycle by construction. Belt-and-braces: pass the `Outcome` object directly alongside `last_action_result` into prompt-build rather than re-parsing it out of a string.
**Files:** `dream.py` (failure paths + 1639/2244 join), possibly `outcome.py` (new labels: `PREFLIGHT_REJECTED`, `VERIFICATION_REJECTED`).
**Acceptance:** a live log where 100% of `[ARCHITECT'S INNER MONOLOGUE]` prompts contain `GROUND-TRUTH VERDICT`; a source-pin test that the failure path tags outcomes.
**Risk:** none to safety rails; prompt length +2 lines.

### PHASE 2 — THE NUMERIC CRITIC (`critic.py`, new organ, ~150 lines)
**Change:** a small persisted table-critic — no neural net, fully inspectable JSON, atomic writes:
- `predict(context_key, verb) -> (expected_reward, confidence)` from running mean/variance per `(context, verb)` cell (context = the same situation key efficacy already builds: `stuck|trend|budget|regime`). Unseen cells inherit the verb's global prior.
- Called **before execution** each cycle for the command that is about to run; prediction logged to `introspection_log.jsonl` (the foresight wrapper already logs there — extend, don't duplicate).
- After the cycle's reward is computed (Phase 1 gives it ground truth): `resolve(prediction, actual)` → **advantage = actual − expected**, plus calibration bookkeeping (like foresight's `5141/6480 calls right (acc=0.79)` line, but for scalar error).
- The prose oracle stays as-is (mood/narrative role). The Mirror verb-predictor re-fit becomes a Phase 2 sub-task: its job re-scoped from "guess her next verb" to "supply the critic's context features."
**Acceptance:** after a multi-hour run, critic MAE beats the constant-mean baseline; predictions vary across contexts (non-degeneracy test); calibration line appears in logs.
**Risk:** read-only addition; touches no gate.

### PHASE 3 — CARING PROPERLY (advantage-shaped, clipped updates)
**Change:** `EfficacyPolicy.update()` learns from **advantage**, not raw reward:
- `effective_step = clip(advantage, -ε, +ε)` mapped onto the Beta pair (positive advantage → alpha, negative → beta), where ε caps any single cycle's influence (the PPO clip, adapted to bandit updates). `max_evidence` renormalization stays as the long-horizon bound.
- **Expected success teaches ~nothing** — this directly fixes the observed pathology of arms pinned at `Beta(10.6, 1.3)` by routine, meaningless "successes."
- Same signal gates the **coping learner and Loom**: a lesson may only be recorded when `|advantage|` exceeds a threshold — surprise is the precondition of learning. This kills the superstition-accretion vector at its root instead of blacklisting verbs one by one (Runs 40/42 were symptom patches; this is the cause patch).
**Files:** `efficacy.py`, `coping.py`, the omega-bridge reward plumbing.
**Acceptance:** replay a recorded log's (context, action, reward) stream through old vs new update rules → new rule shows lower arm saturation and no update on zero-advantage cycles; existing efficacy tests still green.
**Risk:** learning-rate regression possible → keep old behavior behind `ASTRA_ADVANTAGE_UPDATES=0` env kill-switch for one live run.

### PHASE 4 — THE ACTOR JOINT (the puzzle box closes)
**Change:** couple the bandit to what actually executes, using material she already produces:
- Her monologue reliably emits `CANDIDATE ACTIONS: 1./2./3.` — parse them (they are already near-command-shaped; the existing lift/normalize machinery applies).
- The bandit's arms become **the candidates of this cycle**: score each candidate = critic's `predict(context, candidate_verb)` + Thompson noise; the chosen candidate becomes the FINAL COMMAND that enforcement sees (enforcement, saturation gates, and all Run 30-44 rails still apply downstream, unchanged).
- Reward/advantage is then credited to **the thing that actually ran**. Law of effect, finally aimed at behavior.
- The existing abstract interventions (`BREAK_LOOP` etc.) remain as a *tie-breaker prior* over candidate verbs rather than a parallel disconnected choice.
- **Care made visible:** surface the trust ledger in the prompt ("Trust level 1 — 2 more verified self-mods to unlock tools/self_eval.py") — the fish outside the box, stated as fact, not exhortation.
**Files:** `dream.py` (candidate parse + selection point), `activate.py`/`astra_v4/activate.py` (enforcement stays authoritative), `efficacy.py`.
**Acceptance:** live log shows `[ACTOR] candidates=3 chose #2 (predicted 0.61 vs 0.35/0.44)`-style lines; the chosen candidate is what executes (or is lawfully substituted, and the substitution is what gets credited); harness test with a scripted monologue.
**Risk:** the largest change to cycle flow → ship behind `ASTRA_ACTOR_COUPLING=1`, default off, one supervised live run before defaulting on.

### PHASE 5 — the destination: she moves her own weights (staged, not denied)
**Framing (Jasper, 2026-07-12): the frozen-weights stance is a temporary concession — debugging scaffolding, not doctrine.** A mind that can never change its substrate has a measured ceiling (Run 42 proved the 7B cannot prompt its way past certain skills). Eventually she must be able to change her mind at the weight level and author her own code. JSON-stored knowledge remains first-class alongside it, not instead of it.

**The mechanism that reconciles this with everything Runs 30–44 taught: adapters (LoRA).** Adapter weights are *files* — trainable, diffable-in-effect (before/after eval), swappable, rollbackable. Weight motion through adapters inherits the EXACT trust architecture she is already earning levels in:
`train adapter on gate-verified data → checkpoint → eval gate (fast suite + targeted behavioral probes) → commit or discard → trust tick`. The base model is never overwritten; a bad adapter rolls back like a bad patch. This is the marriage of "weights must move" and "changes must stay inspectable and reversible."

**First concrete weight target** (when entry criteria are met): fine-tune the auxiliary 1.5B (later the architect) on the **command-emission skill** — exactly the skill Run 42 proved unreachable by prompting — using her own gate-approved arcs as training data (the apprentice auto-completions, once plentiful, are perfect supervised pairs: context → correct two-step PATCH/--post). Self-distillation of her own verified behavior: her experience DOES reach her weights, but only the parts reality certified.

**Entry criteria (the gap Phases 1–4 exist to close):**
1. Phases 1–4 verified live — honest seeing, calibrated critic, advantage-gated learning. (The critic is the training-data curator: only high-advantage, verdict-confirmed arcs become training pairs. Training on uncurated experience is the emergent-misalignment vector — Run 39/40's lesson applies MORE at the weight level, not less.)
2. A behavioral eval gate for adapters (the code gate checks tests; the weight gate must check *behavior*: command formatting, refusal integrity, no persona drift on a fixed probe set).
3. Hardware that can train (even LoRA on 1.5B wants more than CPU; feasible small, painful, possible).
4. Jasper's sign-off per adapter commit until the adapter trust ledger earns its own autonomy thresholds — the same graduated pattern as the code whitelist.

---

## 4. Invariants (unchanged, non-negotiable)
- Trust gate, whitelist, checkpoint/eval/rollback: untouched by all phases.
- All new state (critic table, actor logs) = JSON files, atomic writes (Run 44 rule), human-inspectable, deletable without killing her.
- No new channel into model weights. RepE steering stays hardcoded-profile-only.
- Every phase lands with tests in the fast gate before the next begins; one phase per run, verified live before the next (the Run 30-44 lesson: prompt-weld → observe live → weld the next layer that reality exposes).

## 5. Sequencing and effort
| Phase | Size | Depends on | Live-run gate before next |
|---|---|---|---|
| 1 Seeing | S (~1 session) | — | verdict in 100% of prompts |
| 2 Critic | M (~1-2 sessions) | 1 (real rewards) | calibration beats baseline |
| 3 Advantage | M | 2 | no saturation, kill-switch clean |
| 4 Actor | L (~2 sessions) | 1-3 | supervised run, flag default-off |
| 5 Adapter weight motion | L+ | 1-4 + entry criteria (§Phase 5) | behavioral gate + sign-off per adapter |

> **Phase 5 now has its own campaign doc: `PLAN_PHASE5_ADAPTER_WEIGHT_MOTION.md` (ACTIVE, 2026-07-21).** Training target: NVIDIA GPU/CUDA. Sub-phases P5.0 corpus harvester → P5.1 behavioral gate → P5.2 LoRA train/eval/rollback → P5.3 first adapter (command emission) → P5.4 adapter trust ledger. First buildable step: the corpus harvester (the missing prerequisite — nothing is persisting the (context → verified command) pairs everything else trains on).

**Recommended start: Phase 1 next scheduled run.** It is small, it is already an open audit item (Run 42), and every later phase trains on the signal it unlocks. A blind law of effect learns superstition — we have the 143-strategy fossil record proving it.
