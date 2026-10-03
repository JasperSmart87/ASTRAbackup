# W01 completion record — semantic repair and context accounting

Date: 2026-09-14. Depends on W00 (done, see work/w00-continuity/). Before snapshot: `aa89ae3` plus the W00 backup `memory_backups/w00-20260914-181437/`.

## code_revision
- W01 commit on master (see `git log`, message begins "W01:"). Parent `aa89ae3`.

## files_changed
- `recovery_memory.py` model_view: `available_simulated_reserve` gains `quantity`, `scale` and a per-direction `meaning` (rise = more simulated reserve available, not expenditure, metabolic activity, stress or pleasure; fall = less available, not effort; unchanged; not comparable when unmeasured). `lying_coverage` gains `planned_seconds`, `observed_span_seconds`, `seconds_in_span_not_counted_as_lying`, `samples_missing`, `end_sample_gap_seconds`, `latest_posture_sample` and a `meaning` line. All existing keys unchanged; the compact table carries the same fields.
- `body_sense.py` normalized_reading: the reserve meaning adds "A rise is more simulated reserve available, not expenditure, metabolic activity or stress."
- `local_architect.py`: new `plan_budget()` (prompt + answer allowance + margin must fit the working context; the allowance includes reasoning tokens and markers; refused below RESERVE_MIN) and `last_budget()`. `_generate_locked` now plans before generating on every call, clips the answer allowance to the room, logs a clip, refuses with the reason. The input cap check is kept.
- `llm.py`: the token ledger records the exact rendered prompt count and the allowed answer for local calls instead of a chars/4 estimate.
- `Test/test_w01_reserve_and_headroom.py`: 9 tests (T007–T011 on the body56 fixture and synthetic rises/falls/unchanged/missing; T012–T014 on the plan).

## configuration_diff
- New optional env `ASTRA_LOCAL_BUDGET_MARGIN` (default 256). No existing default changed. No body constant, pose recipe, physics or fatigue value changed. The 6-second lying interval rule is untouched.

## tests_and_actual_results
- New file: 9 passed.
- Affected set (recovery_memory, body_sense, local_architect, memory_agent_focus, body_history_context, conversation_flow, direct_local_runtime, new file): 178 passed, 1 failed, 6 subtests passed. The one failure is `test_body_sense.py::test_learned_costs_and_pre_update_errors_reach_native_model_without_body_narration`, already red in the W00 baseline; it is not touched by this change.
- Body56 follow-up context replay re-run through the ministral tokenizer (no weights, no generation): six calls at 2975, 2906, 4284, 3200, 1826, 3328 tokens. Every call fits with a 512-token answer under the live 8192 context. Under the pack's 4096 assumption, call 3 would be refused. Evidence: `work/w01-continuity/body56_replay_headroom.json`, `body56-rest-context-replay-20260914.json`.
- The peak is 4284, above the handoff's 4089: the recovery view has grown since 8 September, including this change's extra fields.

## native_failures
- None run. T016 (fresh native semantic variants, tool reasoning and speech continuation on the live model) was **not run**. Doing it means sending prompts through her live conversation while she is on her own; that is Jasper's call. The deterministic side (fixture replay, projection, headroom) is complete.

## confirmed_runtime_mode
- She is running the pre-W01 code. The change takes effect at her next restart.

## pending_action_and_intention_ids
- Unchanged from W00.

## backup_restore_reference
- `memory_backups/w00-20260914-181437/` (taken before any W01 edit).

## known limitations and mistakes
- `plan_budget` uses WORKING (8192) as the context bound. The loaded model declares 262,144 positions, so the true limit is memory and time, and 8192 is the declared operating budget, not a hardware fact.
- `token_account.fit_messages` upstream still trims on a chars/4 estimate; the exact check is at the model boundary, which is the one that refuses. Not changed in W01.
- My edit script rewrote `local_architect.py` line endings to LF; restored to CRLF before committing (−10).
- Re-running the replay script overwrote `work/body-sense-20260908/body56-rest-context-replay.json` (8 September capture, max 4089 tokens) with today's capture. The old file is not recoverable; its headline numbers survive in the handoff text (−10).
- One of my new tests had wrong arithmetic on first run; fixed in the test, not the code (−10).

## next_unblocked_order
- W02 (shared evidence, identity and clock contracts), which depends only on W00.
