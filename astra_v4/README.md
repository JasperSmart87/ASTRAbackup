# ASTRA v4 — the single-law cognitive core

Built 2026-06-10 from the live-run log of the same evening. The root `csm/`
folder is your untouched backup: `python app.py` still runs unmodified v3.

## Run it

    python astra_v4/app.py

Same dashboard, same voice, same Glass Mind, same organs. The only difference
is the cognitive law layer, rebound in-process after build.

## What changed (and which log timestamp it fixes)

| Disease (log evidence) | v4 fix |
|---|---|
| Contradictory enforcement — PATCH forbidden at 20:49 ("requires RESEARCH"), mandatory at 20:51 ("requires PATCH"); no legal move existed | `arbiter.py`: ONE directive per cycle, fixed priority repair > record > verify > cite > evidence. The prompt block and the enforcement gate are rendered from the same object. Invariant: the required move is always legal. |
| READ/DEBUG illegal in every mode (20:58) so she could never quote the file a PATCH needs | Diagnostics (READ, VIEW, DEBUG, DOCS, GREP, INSTALL, CONTINUITY, LINT) are universally legal. Repair prompts embed the failing lines verbatim, fresh from disk. |
| PATCH search-text guess loop → cognitive reset (20:52–20:56) | `deliberator.py`: pre-checks PATCH against disk; a mismatch rejection embeds the closest REAL lines to copy. |
| ~25 consecutive RESEARCH moves, zero paper growth (18:44–21:13) | Research budget (6 consecutive moves without growth) → force_synthesis directive with RESEARCH/SEARCH removed. |
| Forced to cite a no-result search (19:45 class) | A cite obligation only forms when the research actually produced a source (URL present). |
| Circular experiments — the hypothesized curve typed in as the generator, then "confirmed" (19:47, C2 reached 0.65 on this) | `honesty.py`: AST detection; flagged runs are recorded as kind `demonstration` (weight 0.05) with a teaching note explaining how to produce real evidence. Stochastic / data-loading / library-algorithm scripts are never flagged. |
| Gemma junk: `<unused56>` token in code (20:31), literal `\n` scripts (19:21) | `sanitizer.py` cleans every command before execution. |
| Repair obligation aging out of the history window while the file stays broken | Disk-truth check: a referenced experiment file that fails `ast.parse` keeps repair active regardless of window. |

## Files

- `arbiter.py` — the single law (Directive + Arbiter)
- `deliberator.py` — PATCH pre-checks that teach
- `honesty.py` — circular-experiment detection
- `sanitizer.py` — model-junk stripping
- `activate.py` — in-process wiring onto the built organism
- `app.py` — dashboard entry point
- `test_astra_v4.py` — 33 pinned replays of the live-run failures

## Later additions (from live-run fixes)

- Honest reward: efficacy clamped to 0.35 after failed/blocked/flagged cycles.
- Claim dedup + paraphrase warnings; analysis experiments legal under record mode.
- Auto-import rescue, silent-run notes, schema hints on KeyError.
- Experiment retirement: two Limitations and an instrument stays dead
  (persisted in `astra_workspace/v4_state.json`, survives restarts).
- `foresight.py`: falsifiable forecasts (will_succeed true/false), directional
  surprise (65% "was the call right" / 35% semantic), confidence calibrated
  against her persisted hit rate. The oracle's surprise finally carries signal.
- Downgrade tally fixed (2026-06-11 run): tallies BEFORE the KeyError/NameError
  hint branches (which used to early-return past it) and keys on the real
  `=== RUN <path>` the runner reports, so alias names can't split the count.
- Instrument-repair legality: PATCH is legal in gather_evidence/verify_claim
  when an experiment recently failed (kills the bridge-says-PATCH /
  arbiter-blocks-PATCH contradiction); EXPERIMENT is legal under verify_claim
  (verification usually IS a computation).
- Sanitizer neutralizes headless blockers: `plt.show()` -> `plt.close('all')`,
  bare `input(...)` lines -> pass.
- PATCH prefix-hazard guard: refuses a patch whose corrected form already
  exists on disk when old_text only matches inside that corrected line
  (the 13:17 double-comma corruption).
- Preflight salvage: `VERIFY: C27 | <prose>` truncates to `VERIFY: C27`
  instead of aborting (in-process rebind of `dream.preflight_command`).
- Retired-repair exclusion (2026-06-11 evening run): a retired instrument
  that is still syntax-broken on disk no longer resurrects a repair
  directive (the arbiter consults `core.retired_experiments` and tells her
  to build a new instrument instead).
- Honesty noise loophole closed: additive/multiplicative `np.random` noise
  dressed over a closed-form sweep no longer exonerates a simulation;
  standalone random data sources (real Monte Carlo) still do.

- `families.py`: cross-rotation claim-family ledger (persisted). >5
  restatements of one idea with no drafted section -> [SATURATED] refusal;
  saturated exemplars join the grand-design AVOID block; DRAFT re-opens.
- `draft_section` arbiter mode: a supported claim with no drafted section
  demands DRAFT - writing the paper is how a line of inquiry closes.
- Inner retry: deterministic refusal prediction (arbiter block / retired /
  duplicate / saturated) + ONE cheap LLM revision inside the same cycle.
  This is draft->critique->revise in its safe, degenerate form: the law is
  the critic, the LLM only revises.
- Hobby cap: after ~12 consecutive obligation cycles, one ledger consult
  returns no obligation - the hobby/boredom/flow machinery breathes again.

## Not done yet (deliberate)

- Full draft→critique→revise on code bodies (the inner retry covers
  single-line moves only; EXPERIMENT/FORGE bodies stay un-proofread by design).
