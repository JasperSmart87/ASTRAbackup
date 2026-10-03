# W09 completion record — episodes, beliefs and consolidation boundaries

Date: 2026-09-14. Depends on W03, W06 and W07 (done). Before snapshot: `bca6c1d` and the W00 backup.

## code_revision
- W09 commit on master (message begins "W09:"). Parent `bca6c1d`.

## audit (what existed)
- Rest facts live in `recovery_memory.py` (episodes table, one row per timed rest, per-channel last readings retained since W01's predecessor work); command facts in `world_state.body_commands` / `body_actions` and, since W05, `action_outbox`. Beliefs: `beliefs.json` / `f_beliefs.json` hold persona-level trait beliefs, not evidence-linked propositions. The checker of her spoken claims (`claim_check.py`) already records judgements with a checker version and can retract a false one by pointer (`retract`). Curator produces lessons; Loom concepts; the dream cycle produces roadmap and thought frames; none of these labels an imagined outcome as such, and no store kept an interpretation apart from its evidence.

## files_changed
- `episodes.py` (new): `compile_rest()` from a recovery row (timer / observed posture / sampling as separate bounds with their own meaning lines; `last_actual_values_by_channel` with `in_final_sample` flags; `simulation_label`; outstanding questions for unknown endpoints and unestablished cause); `compile_command()` from an outbox row and receipts; `save()` idempotent by id, refusing any source category that is not simulation or sensor, keeping revisions across re-saves; `import_episode()` refuses dream / plan / forecast / native_inference / retrieved text as actual and points to `note_counterfactual()`; `interpret()` appends a revision with author, decision id, evidence ids (unknown references flagged) and optional supersedes, never touching observations; `current_interpretation()`; `propose_belief()` / `validate_belief()` (references and author only, status follows evidence present, versioned) / `correct_validation()` (points at the old revision); `retrieve()` returns supporting and contradicting evidence together from the catalogue and from beliefs, contrary hits classified by negation words and labelled as not a verdict; `correct_audit()` wraps `claim_check.retract`; `Consolidator` runs chunked work with a checkpointed cursor, yields when the foreground is busy, and stops after a time budget with at least one chunk done.
- `daily_agenda.py`: the quiet-time check compiles the last four rests into episodes (idempotent).
- `app.py`: `/api/continuity/state` lists the five most recent episodes.
- `conftest.py`: the episode store is isolated in tests.
- `Test/test_w09_episodes.py`: 7 tests (T075–T080 plus idempotent compilation from recovery memory).

## configuration_diff
- None. New file `episodes.sqlite3` at repo root on her next launch when the first quiet-time check runs.

## what was NOT done (on purpose)
- Curator lessons, Loom concepts and dream outputs are not yet written through `interpret()` / `note_counterfactual()`. The hooks exist and are labelled; wiring them means touching `dream.py` and `curator.py`, which the pack lists under this order but which change how her lessons are stored. Left for Jasper's say.
- Command episodes are compiled by function only; no caller compiles them yet (the outbox has no completed commands since her process predates W05).
- `retrieve()` classifies contrary hits by negation words. That is a retrieval aid, not a judgement, and the note says so.

## tests_and_actual_results
- New file: 7 passed after two fixes to the consolidator (a zero time budget ran four chunks because the clock had not ticked, then my fix compared against the live checkpoint instead of the run's starting cursor; −10 each, both in the code). With claim_check, daily_agenda, W07 and recovery_memory: 67 passed.
- Full suite at `d938360`: **14 failed, 3109 passed, 5 skipped** (646 s), log `work/w09-continuity/pytest_full.log`. No new failures against the W00 baseline; test_mouth_stop and test_trust_gate_phase_e pass in this run.

## native_failures
- None run.

## confirmed_runtime_mode
- Her live process (started 19:38) runs W01–W04. W05–W09 take effect at the next launch.

## backup_restore_reference
- `memory_backups/w00-20260914-181437/`.

## exit criterion
- "facts, interpretation, forecasts and counterfactuals cannot silently overwrite one another; historical evidence remains accessible": T076 (revisions never touch bounds or readings; old text stays), T078 (dream/plan/forecast refused as actual), T077 (contrary evidence returned with supporting), T079 (correction by pointer; original stays).

## next_unblocked_order
- W10 (predictive learning and revisable self-model), which depends on W08 and W09.
