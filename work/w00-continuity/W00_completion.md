# W00 completion record — audit, manifest and recoverable baseline

Date: 2026-09-14. Pack: Astra_Continuity_Planning_Pack_v1 (Downloads; checksums verified; kept outside the repo).
Everything below is measured this session unless marked otherwise.

## code_revision
- Audit taken at `ecc89e6`. Baseline commit `aa89ae3` ("W00 baseline") captures the working tree as it stood, on master, no branch.
- Note: `memory_catalog.sqlite3` (3.4 GB), `turn_journal.sqlite3` and `world.sqlite3` were untracked before and are tracked from `aa89ae3` on. Repo pack is now 2.16 GiB. `.git` also holds stale `tmp_pack_*`/`tmp_obj_*` garbage from earlier interrupted operations (not touched).

## files_changed
- Production code: none. Only `work/w00-continuity/` (this record, the backup/restore script, its report, the pytest log, the scratch restore) and a new folder under `memory_backups/`.

## configuration_diff
- None. No flag, constant, model, or launcher changed. Watch not enabled.

## tests_and_actual_results (T006)
- Command: `ASTRA_LOG_FILE=0 .venv\Scripts\python.exe -m pytest Test -q -p no:cacheprovider`
- Result: **16 failed, 3008 passed, 5 skipped, 6 subtests passed, 702 s**. Log: `work/w00-continuity/pytest_full.log`.
- The pack's "161 passing tests" figure is not added to this; it was a focused set from the handoff, not this suite.
- Failures, as they stand at `aa89ae3` (recorded, not fixed):
  1. test_advantage_updates::test_lesson_allowed_when_no_signal — coping state probe never called.
  2. test_body_sense::test_learned_costs_and_pre_update_errors_reach_native_model_without_body_narration.
  3. test_body_text_columns::test_more_than_want_is_ragged_in_her_real_log — reads her real log.
  4. test_core_modules::test_bat_files_are_crlf and 14. test_watch_her_play::test_the_bat_is_still_crlf — both launchers are LF now.
  5–6. test_history_speakers (two) — system ask carries an empty speaker field.
  7. test_impulse::test_the_vessel_acts_on_an_urge — vessel source no longer matches the asserted snippet.
  8. test_mouth_stop — watcher stop timing.
  9–10. test_no_bare_except_pass — repo bare except-pass count 179 against budget 150; tools budget likewise.
  11. test_person_memory::test_multiface_photo_rejected — ValueError not raised.
  12. test_quiet_day::test_coping_whispers_and_jurist_settles.
  13. test_skills::test_app_wires_watch_skill.
  14. test_trust_gate_phase_e::test_pre_refuses_to_open_blind_session.
  15. test_vessel_chat_overlay::test_felt_and_idle_stay_out_of_chat — 6 messages reached chat, 1 expected.
- Not verified: which of these were already failing before this session's vessel work. No earlier full-suite log exists to compare against.

## native_failures
- None run in W00. No model generation was requested by this work order.

## confirmed_runtime_mode (T005, fresh inspection)
- Local llm mode via `run_astra_local.bat` (`ASTRA_LLM_MODE=local`), on purpose. Working context 8192, max tokens 2048, architect input cap 8192.
- Running at the time of this record: supervisor, her app, Discord bridge (four python processes); her log wrote at 18:31:48 today.
- Watch: no such flag exists in `config.py`; nothing named Watch is enabled.
- Rest timer: latest recovery episode `fe456e9a…` status `timer_elapsed`, 596 s lying observed, endpoint fatigue unreported (empty map, not zero).
- Publisher: `43180370-e8aa-4fba-8df1-48748045ebd8`, measurement version 6 (from that episode's latest sample).

## pending_action_and_intention_ids
- Actions: `world.sqlite3.body_commands` holds one row, `vif4c36df2b18e44db8d4977647b1361a2-9` (attend palette, source astra_choice, 2026-09-08). No outcome field in the row; outcome lives in `body_actions` (47,971 rows).
- Intentions: no intention store exists yet (W06). Goal state lives in `goal_stack.py` / `continuity.py` obligations.

## backup_restore_reference (T003, T004)
- Backup: `memory_backups/w00-20260914-181437/` — all five SQLite stores via the SQLite online backup API from read-only connections, each `PRAGMA integrity_check` ok, SHA-256 in `MANIFEST.json`. Chroma `astra_memories/` copied as plain files with lock files skipped: **not transaction-consistent**, recorded as such.
- Isolated restore: `work/w00-continuity/restore/`, integrity ok on all five, hashes match the backup.
- T003 pass: episode `f8ec911b…` restored with 0.0472 on four joints at 1788925486.289 (later than its start 1788925434.02) and endpoint fatigue `{}` (unknown, not zero).
- T004 pass: `body_commands` rows identical to live; turn journal 291 rows, last row identical to live.
- Script and full report: `work/w00-continuity/w00_backup_restore.py`, `backup_restore_report.json`.

## responsibility map (T001) and runtime manifest (T002)
- Delivered in the audit message of 2026-09-14 (module-to-row table; duplicate owners: episodes across body_continuity / recovery_memory / hippocampus; obligations across continuity.py / goal_stack.py; root shims for foresight / arbiter / honesty forwarding to astra_v4). T001's "no duplicate-owner ambiguity" is therefore **not met yet**; the ambiguities are named, not resolved. Resolving them is W02/W03 work, not W00.

## known limitations
- The Chroma copy is best-effort. A consistent Chroma backup needs her memory service stopped or its own snapshot path.
- Sixteen suite failures are carried into W01 as the baseline, unfixed.
- The pack's budget defaults (4096 total, 2816 input) are stale against the live 8192 cap.

## next_unblocked_order
- W01 (semantic repair and context accounting) and W02 (evidence/identity/clock contracts) both depend only on W00. The pack says W01 first.
