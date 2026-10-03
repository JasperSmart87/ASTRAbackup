# W03 completion record — durable ledger and consistent snapshots

Date: 2026-09-14. Depends on W02 (done). Before snapshot: `e730534` (W02) and the W00 backup.

## code_revision
- W03 commit on master (message begins "W03:"). Parent `e730534`.

## files_changed
- `continuity_ledger.py` (new): one SQLite file `continuity_ledger.sqlite3` (WAL), serialized appends under a process lock and `BEGIN IMMEDIATE`; the row and its committed sequence commit together or not at all. Repeated delivery (same id, or same producer dedup key, same payload hash) returns the original receipt and has no second effect; the same id with a different payload is refused and nothing is overwritten. Pure `reduce()` (no clock, no I/O) builds the projection: current observations vs last-known history (via `evidence_contract.admit`), pending actions keyed by action id, pending bridges, bridge refs, corrections, tombstones. `snapshot()` reads one committed revision inside one transaction and returns a copy. `replay()` rebuilds from the first event and has no effects path; `append(..., effects=)` runs effects only after commit and only for accepted live appends. `checkpoint()` stores the projection at a sequence; a checkpoint from another reducer version is ignored and the state rebuilt from the start. `correct()` appends a correction pointing at the exact old event; the old row is never edited. `tombstone()` replaces a payload in place, keeps id and sequence, and refuses without a named backup reference. `bridge_ref()` points at a row in another store by id (no copy). `bridge_write()` / `bridge_attempt()` track a cross-store write as explicit pending state, retried idempotently by ref, and never claimed atomic with the target.
- `recovery_memory.py` `start()`: after saving the episode, a `bridge_ref` names it in the ledger (try-wrapped; never fails the rest).
- `turn_journal.py` `record()`: same, for each turn row.
- `conftest.py`: the ledger path is isolated per test session like her other stores.
- `Test/test_w03_continuity_ledger.py`: 12 tests (T025–T034 plus effects-after-commit and invalid-envelope refusal).

## configuration_diff
- None. New file `continuity_ledger.sqlite3` appears at repo root on her next launch when the first turn or rest is recorded. It is her state and rides along with the rest.

## what was NOT done (on purpose)
- Body packets are not appended per arrival. The pack says raw high-rate telemetry is not written every pulse; the admitted envelope from W02 is available to a subscriber (W04's shadow pulse) which can coalesce.
- The other stores are referenced, not migrated. No reader was switched to the ledger. `world_state`, `recovery_memory`, `turn_journal`, `memory_catalog` remain authoritative for their rows.
- Snapshot fields beyond W03 (scene, attention, goals, intention, expected events, conflicts) are not filled; they are later orders.

## tests_and_actual_results
- New file: 12 passed on first run. With W01, W02, recovery_memory, body_telemetry, world_state and every test file that imports turn_journal: see the terminal line captured in the session (all passed).
- Confirmed no `continuity_ledger.sqlite3` was created at repo root by the test run.

## native_failures
- None run. W03 is deterministic.

## confirmed_runtime_mode
- She runs pre-W01 code until restarted. W01–W03 take effect together at the next launch.

## backup_restore_reference
- `memory_backups/w00-20260914-181437/`.

## exit criterion
- "replay yields the same projection, duplicates have one effect, crash recovery does not fabricate continuity": met in tests (T029, T025, T027/T032). Recovery after a checkpoint applies only later events and a redelivered commitment stays one.

## next_unblocked_order
- W04 (shadow pulse and health isolation), which depends on W03.
