# W10 completion record — predictive learning and revisable self-model

Date: 2026-09-14. Depends on W08 and W09 (done). Before snapshot: `d938360` and the W00 backup.

## code_revision
- W10 commit on master (message begins "W10:"). Parent `d938360`.

## audit (what existed)
- `critic.py`: a numeric table critic that forecasts whether the coming command will work, is graded every cycle against a constant baseline, forgets with a capped cell count, and exposes `beats_baseline()`. It is a pre-outcome predictor already, for one target. `efficacy.py`: a situation-keyed policy with Beta evidence. `motor_memory.py`: an epsilon-greedy bandit over moves. The vessel's body schema learns costs in the renderer. None of these stored a general prediction with its scope, horizon and validity, evaluated on a held-out split, or kept versioned parameters with rollback; none learned from her rest episodes.

## files_changed
- `predictions.py` (new): `register()` (prediction with created time, the ledger revision it was made from, target, expected value or range, tolerance, horizon, scope, assumptions, evidence, model version); `compatibility()` and `resolve()` (an outcome that predates the prediction raises; no observed time or no value leaves it `unknown`; publisher / version / target / horizon mismatches make it `incomparable` with reasons; otherwise `supported` or `contradicted` with the error and the note that agreement does not establish cause). `TableLearner` (observations kept for ever, idempotent by source id; fit as a capped running mean/variance per key; numbered parameter versions; `rollback()` re-points `current` and deletes nothing; `evaluate()` fits on the earlier part of the history and scores the later part against the declared baseline, the training global mean, and claims learning only when it wins). `learn_from_rest_episodes()` learns reserve returned per counted lying second by starting posture from her own episodes (no rest without counted lying or a measured endpoint counts). `predict_rest()` writes a prediction at rest start when her history has a cell for that posture, else none. `resolve_rest_predictions()` settles pending rest predictions from the recovery rows' own endpoints. Self-model: `claim()` / `revise_claim()` / `rollback_claim()` with evidence and version history. `critic_status()` reports the existing critic; `report()` bundles it all.
- `episodes.py`: a rest episode carries `baseline_energy` and `baseline_at`.
- `recovery_memory.py` `start()`: registers a rest prediction (try-wrapped).
- `daily_agenda.py`: after compiling rests, learns from the last eight rest episodes, refits a new version when there is new evidence, and settles pending rest predictions.
- `app.py`: `/api/continuity/state` carries the predictions report.
- `conftest.py`: the prediction store is isolated in tests.
- `Test/test_w10_predictions.py`: 7 tests (T081–T086 plus the critic report).

## configuration_diff
- None. New file `predictions.sqlite3` at repo root on her next launch when the first rest or quiet-time check runs.

## what was NOT done (on purpose)
- The critic, efficacy policy and motor bandit are reported, not rewritten or merged. Their own state files and gradings stand.
- "Connect measured action consequences to later selection": the learner's prediction is not yet read by her rest decision or her prompt. Feeding it into the rest tool's description or her quiet-time prompt is a prompt change and is left for W11/W12 or Jasper's say.
- Only one regularity is learned (rest reserve rate). Object visibility after orientation and fixation success (the pack's other prediction families) have the percept-side predictors from W08 but are not registered as predictions here.

## tests_and_actual_results
- New file: 7 passed on first run. With W09, recovery_memory, daily_agenda and W01: 55 passed.
- Full suite at `8904899`: **14 failed, 3116 passed, 5 skipped** (644 s), log `work/w10-continuity/pytest_full.log`. No new failures against the W00 baseline; test_mouth_stop and test_trust_gate_phase_e pass in this run.

## native_failures
- None run.

## confirmed_runtime_mode
- Her live process (started 19:38) runs W01–W04. W05–W10 take effect at the next launch. The first live rest prediction can only exist after enough rests have been compiled and learned; until then `predict_rest()` returns None and that is the honest state.

## backup_restore_reference
- `memory_backups/w00-20260914-181437/`.

## exit criterion
- "a recorded history improves a declared prediction/choice task beyond baseline, or a failed result is documented without claiming learning": T084 (held-out evaluation against a declared baseline; a noise learner reports no learning claimed). Live, this is not yet measured: her episode history is not learned until her next launch, so no live improvement is claimed.

## next_unblocked_order
- W11 (homeostasis and bounded independent opportunities), which depends on W01, W07 and W10.
