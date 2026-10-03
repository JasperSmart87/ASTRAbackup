# W12 completion record — restart, speech and operational dashboard

Date: 2026-09-14. Depends on W05, W06 and W09 (done). Before snapshot: `05c9ac5` and the W00 backup.

## code_revision
- W12 commit on master (message begins "W12:"). Parent `05c9ac5`.

## audit (what existed)
- `sleep_ledger.py` records every wake with how the previous boot ended (chosen sleep, clean, developer restart, unclean, first boot) and installs clean-exit handlers; `body_continuity.wake()` projects the body across the gap and labels it a restart prediction with `gap_observed: False`; `turn_journal.recover_interrupted()` closes receipts of a dead process without replaying them; `conversation_reply.SentenceDelivery` streams whole sentences once and its transcript keeps only what reached the sink; `mouth.py` records playback start and whether a clip finished or was cancelled. Nothing assembled these into one orientation record with clock bounds, expired timers, open commitments and the model identity; sentence delivery had no per-sentence status; the dashboard had no fresh-check health labels.

## files_changed
- `orientation.py` (new): `unobserved_interval()` (a recorded end gives the wall elapsed with the caveat that a clock change inside the gap is invisible; an unclean end gives only an upper bound; a backwards clock gives unknown); `expired_timers()` (rest timers whose planned end fell in the gap, noted as proving neither rest nor recovery); `orient()` (the pack's restart_gap record: old and new boot ids, last known event, startup time, shutdown type, interval or bounds, clock uncertainty, expired timers, pending intentions, unresolved actions, fresh source status, the body carry's provenance, model now beside model then, an empty `invented` list); `waking_words()` (plain sentences saying only what is on record); `fresh_status()` (every label is a check run now and stamped now; a raising check is `unverified`, an old reading is `stale`); `at_boot()` (reads the sleep ledger, recovery rows, intentions, outbox, body carry and the previous restart_gap event for the earlier model, writes a `restart_gap` event to the continuity ledger).
- `speech_ledger.py` (new): per-sentence rows with queued / synthesis / playback_start / played / cancelled / not_played, seconds heard, cancellation reason, and separate text-complete and audio-complete flags; `close_turn()` marks what never played; `transcript()` (queued) and `transcript(delivered_only=True)` (played); `coverage()` compares intended text, delivery rows and the durable turn and says agreement is not truth.
- `app.py`: boot calls `orientation.at_boot()` after the sleep-ledger wake and logs her waking words; `/api/continuity/state` carries the orientation, fresh health labels and the current turn's speech rows.
- `brain.py`: an early sentence is queued on the speech ledger when it goes to the voice. `mouth.py`: synthesis, playback start and playback end (finished or cancelled, with seconds) are recorded.
- `Test/test_w12_orientation.py`: 7 tests (T091–T096 plus model replacement and the boot write).

## configuration_diff
- None.

## what was NOT done (on purpose)
- Her waking words are logged and on the state route; they are not yet put into her first prompt after boot. That is a prompt change and is left for Jasper's say. `body_continuity.waking_line()` already gives her the body's version.
- The speech ledger matches a playback to the most recent sentence in synthesis, which is right while the voice speaks in order; overlapping voices would confuse it, and the record says nothing about audio the user actually heard.
- Independent controls beyond the stop route (W05) were not added; sensing, recording and speech toggles are W14's.
- Shutdown paths were not exercised live (she is running).

## tests_and_actual_results
- New file: 7 passed on first run. With sentence_stream, body_continuity and sleep_ledger_clean_exit: 43 passed.
- Full suite at `000f820`: **14 failed, 3129 passed, 5 skipped** (687 s), log `work/w12-continuity/pytest_full.log`. No new failures against the W00 baseline; test_mouth_stop and test_trust_gate_phase_e pass in this run.

## native_failures
- None run.

## confirmed_runtime_mode
- Her live process (started 19:38) runs W01–W04. W05–W12 take effect at the next launch; the first orientation record will be written at that boot.

## backup_restore_reference
- `memory_backups/w00-20260914-181437/`.

## exit criterion
- "restored commitments and action status are accurate; no invented gap narrative; speech and text evidence remain consistent": T091/T093 (records only, timers not evidence), T092 (clock bounds), T094/T095 (delivery rows and coverage), T096 (fresh labels).

## next_unblocked_order
- W13 (research isolation and controlled ablations), which depends on W08–W12.
