# Probe bank composition

**Declared rule (before any score-based trim):**

> No single task type may exceed 15% of the bank. Where a grid exists, keep a representative 3 points, not the full grid.

## Original bank (n=100)

| task type | count | pct | >15% |
|-----------|------:|----:|:----:|
| exp_other | 16 | 16.0% | YES |
| exp_sierpinski_n_grid | 10 | 10.0% |  |
| exp_structured_grid | 10 | 10.0% |  |
| patch | 9 | 9.0% |  |
| record | 8 | 8.0% |  |
| exp_numpy | 7 | 7.0% |  |
| exp_no_semicolon_for_grid | 5 | 5.0% |  |
| verb_self_improve | 4 | 4.0% |  |
| exp_label_match | 4 | 4.0% |  |
| exp_listcomp | 3 | 3.0% |  |
| exp_no_chain_grid | 3 | 3.0% |  |
| verb_research | 2 | 2.0% |  |
| verb_draft | 2 | 2.0% |  |
| verb_hypothesize | 2 | 2.0% |  |
| verb_verify | 2 | 2.0% |  |
| verb_forge | 2 | 2.0% |  |
| verb_search | 2 | 2.0% |  |
| verb_cite | 2 | 2.0% |  |
| verb_docs | 2 | 2.0% |  |
| verb_write | 2 | 2.0% |  |
| verb_read | 1 | 1.0% |  |
| verb_grep | 1 | 1.0% |  |
| verb_sleep | 1 | 1.0% |  |

## Fair n=100 diagnosis (2026-08-01)

Per `ADVICE_FOR_GROK_N100_FAIR.md` + `cfv_n100_fair_diagnosis.json`:

| check | result |
|-------|--------|
| Ministral collapse shape | **general / multi-type** (not sierpinski-only) |
| Ministral sierpinski mean (36–100) | 0.10 |
| Ministral non-sierpinski mean | 0.26 |
| Main discriminator | **exp_structured_grid** (adapted 1.0 vs Ministral 0.2) |
| Sierpinski as separator | **no** — both models ~0 on that grid |
| Format vs content (Ministral 36–100) | **59 format / 6 pass / 0 content** |

**Trim implication:** ≤15% balance trim is safe. It will not remove the only discriminating signal. Signal is multi-type (structured_grid, record, listcomp, …). Cap grids to 3 for balance; keep structured_grid representatives.

## After structural trim (n=80) — provisional

| task type | count | pct |
|-----------|------:|----:|
| exp_other | 12 | 15.0% |
| patch | 9 | 11.2% |
| record | 8 | 10.0% |
| exp_numpy | 7 | 8.8% |
| verb_self_improve | 4 | 5.0% |
| exp_label_match | 4 | 5.0% |
| exp_listcomp | 3 | 3.8% |
| exp_sierpinski_n_grid | 3 | 3.8% |
| exp_no_semicolon_for_grid | 3 | 3.8% |
| exp_no_chain_grid | 3 | 3.8% |
| exp_structured_grid | 3 | 3.8% |
| verb_research | 2 | 2.5% |
| verb_draft | 2 | 2.5% |
| verb_hypothesize | 2 | 2.5% |
| verb_verify | 2 | 2.5% |
| verb_forge | 2 | 2.5% |
| verb_search | 2 | 2.5% |
| verb_cite | 2 | 2.5% |
| verb_docs | 2 | 2.5% |
| verb_write | 2 | 2.5% |
| verb_read | 1 | 1.2% |
| verb_grep | 1 | 1.2% |
| verb_sleep | 1 | 1.2% |

Trim applied structurally (grid caps + 15% rebalance).

**Active trimmed bank file:** `probes/behavioral_probes_n80.jsonl`  
**Pin with:** `ASTRA_PROBES_PATH=<repo>/probes/behavioral_probes_n80.jsonl`  
**Default bank remains n=100** (`behavioral_probes.jsonl`).

Hand-check (`exp_sierpinski_n1000`): correct house-style answer scores **1.00**. Adapted live emits shell/`echo`/`python -c` → **0.00**. Grid is a **real production blind spot**, not an unpassable probe. Trim keeps 3 sierpinski points so that blind spot stays measurable.

**Comparability caveat (n=80 vs n=100):** the sierpinski-n grid is the task type adapted fails hardest on (0.00). Trim reduced it from 10/100 (10%) to 3/80 (3.75%). So **n=80 is slightly kinder to adapted** than n=100. Do not treat 0.4406 (n=80) as strictly comparable to a future post-retrain score on a differently balanced bank. Pin bank via `ASTRA_PROBES_PATH` and record which bank every score artifact used.

**Shell-fallback defect (2026-08-01):** on this task shape the adapted model drops out of ASTRA command language into bash. Same pattern as live runs (tee chains, `RUN … | python -c`, `PATCH … | echo`). Fill pairs in `training_corpus.jsonl` (`mode=shell_fallback_fill`); answers in `cfv_sierpinski_grid_answers.json`.

See also: `tools/diagnose_n100_fair.py`, `cfv_n100_fair_diagnosis.json`, `ADVICE_FOR_GROK_SHELL_FALLBACK.md`.
