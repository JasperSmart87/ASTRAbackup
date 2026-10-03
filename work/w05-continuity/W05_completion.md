# W05 completion record — durable action lifecycle and ownership reconciliation

Date: 2026-09-14. Depends on W03 and W04 (done). Before snapshot: `2d0aac6` and the W00 backup.

## code_revision
- W05 commit on master (message begins "W05:"). Parent `2d0aac6`.

## files_changed
- `action_outbox.py` (new): durable request rows in `action_outbox.sqlite3` with the pack's lifecycle statuses. `request()` saves before any send (source and authorisation kept apart). `dispatch()` rechecks preconditions at dispatch time (body live, same publisher, same ownership epoch, not expired) and refuses with the actual reason; the send is bracketed `dispatching` → `dispatched` (delivery id recorded); a sender that raises leaves `unconfirmed`, never retried under a new id. `reconcile()` reads only the renderer's receipts (`world_state.body_history`) and maps outcomes to statuses; a terminal status is never overwritten by later receipts; a row that died mid-send gets candidate delivery ids listed and stays unconfirmed. `recover()` at boot: expired queued rows are marked, live queued rows are delivered under their original request id only when a sender and live state are given, everything sent is reconciled and nothing re-sent. `status()` is read-only and an unknown id is unknown with unselected candidates. `stop()` records and sends a stop straight to the vessel with its measured send time; the module imports no model code. `blocked_by_rest()` restricts motor actions only. Every transition mirrors into the continuity ledger.
- `body_telemetry.py`: ownership epoch advances when the lease passes to a different publisher; admissions carry it; `epoch()`; `routed_intents` drops ops stamped with an older epoch.
- `app.py`: intents carry `ownership_epoch`; boot calls `action_outbox.recover()` (no sender: nothing is re-sent at boot); `POST /api/continuity/stop` (no model, measured); `/api/continuity/state` lists pending requests.
- `world_state.py` `command()`: request → dispatch (HTTP sender carries `request_id`) → the existing outcome poll → reconcile. A refused dispatch raises with the reason. Receipt matching still uses the delivery id, as the renderer records it.
- `static/js/astra_vessel_glb.mjs`: `admitBackendOps()` runs at the three admission sites; a `stop` op cancels queued motor ops with `cancelled_by_stop` receipts, leaves `say` and `wait`, and receipts itself. Verified by reading; node is not on this machine's path so the JS was not executed here.
- `conftest.py`: the outbox path is isolated in tests.
- `Test/test_w05_action_outbox.py`: 16 tests (T041–T052 plus the world tool path).

## configuration_diff
- None. New file `action_outbox.sqlite3` appears at repo root on her next launch when the first world command or stop is recorded.

## what was NOT done (on purpose)
- Rest, sleep, sit and the other vessel verbs issued from her own reply path (`_vessel_intents` via the action registry) do not yet go through the outbox; only the native world tool does. Extending the outbox to every verb is a wider change to her acting path than W05's "extend the current command path" and is listed for W07/W12.
- The renderer still keys receipts by delivery id, not by request id. The request id rides along on the op; the mapping lives in the outbox row.

## tests_and_actual_results
- New file: 16 passed. With body_telemetry, world_state, body_command_history, body_feedback_cycle, body_action_sources and W04: all passed (see the session line).
- One of my tests assumed an order among rows with equal timestamps; fixed in the test (−10).
- Full suite at `5a3a0d8`: **14 failed, 3071 passed, 5 skipped** (606 s), log `work/w05-continuity/pytest_full.log`. Against the W00 baseline: no new failures; two baseline failures (test_mouth_stop, test_trust_gate_phase_e) pass in this run. The remaining 14 are the baseline's, unfixed.

## native_failures
- None run. W05 is deterministic.

## confirmed_runtime_mode
- She runs pre-W01 code until restarted. W01–W05 take effect together at the next launch.

## backup_restore_reference
- `memory_backups/w00-20260914-181437/`.

## exit criterion
- "no blind duplicate effect; unknown remains unknown; exact historical status survives restart and takeover": T041–T043 (no send without a row, original-id delivery, no replay after an unacknowledged send), T052 (unknown stays unknown), T045/T047 (epoch fencing, terminal status kept).

## next_unblocked_order
- W06 (goals and prospective memory), which depends on W03 and W05.
