# W02 completion record — shared evidence, identity and clock contracts

Date: 2026-09-14. Depends on W00 (done). Before snapshot: `9b1c122` (W01) and the W00 backup `memory_backups/w00-20260914-181437/`.

## code_revision
- W02 commit on master (message begins "W02:"). Parent `9b1c122`.

## files_changed
- `evidence_contract.py` (new, adapter only): identity (agent_id `astra`, per-process boot_id, branch_id from `ASTRA_BRANCH_ID` default `canonical`, model identity from the architect path and its config hash); `observation()` with statuses current_observed / missing / invalid (non-finite or out-of-range is refused with the reason, never clamped; zero stays a measurement); `freshness()` and `per_source_freshness()` (each source on its own clock; a heartbeat vouches for nothing else); `admit()` (a late packet goes to history and does not displace a newer current); `alignment()` and `receipt_age()` (different clocks give no gap unless an offset error is stated; receipt age is flagged as not measured age); `comparable()` (publisher, version, quantity, units, clock, status); `envelope()` and `validate_event()` in the pack's event shape; `Dedup` (same id + same payload = duplicate, same id + different payload = conflict, neither overwrites); adapters `body_packet_envelope`, `native_claim`, `retrieved_text` that type their sources.
- `body_telemetry.py`: an accepted packet's admission gains `envelope` (vessel clock as observed_time, wall time as received). Wrapped in try; an adapter failure is recorded as `envelope_error` and never refuses a packet the lease admitted. Refused packets get no envelope. All existing keys and behaviour unchanged.
- `Test/test_w02_evidence_contract.py`: 16 tests (T017–T024 plus envelope validation, dedup and the intake wiring).

## configuration_diff
- New optional env `ASTRA_BRANCH_ID` (default `canonical`). Nothing else.

## what was NOT changed (on purpose)
- No store schema changed. `committed_sequence` stays None in every envelope: acceptance order is W03's ledger.
- The vessel still sends no wall time on the body packet itself; its `t` is the page clock. The envelope states that and states that the offset is unmeasured. Measuring it is renderer work, not done here.
- `interoception`, `world_state`, `recovery_memory` read paths untouched. Their existing comparison rules (publisher, measurement version) already match `comparable()`; they were not rewritten to call it.

## tests_and_actual_results
- New file: 16 passed. With body_telemetry, world_state and the W01 file: all passed (see terminal line in the session; the body_sense failure from the W00 baseline is unchanged and not in this set).
- One of my new tests had a helper bug on first run (adding 0.2 to a None time); fixed in the test (−10).

## native_failures
- None run. W02 is deterministic.

## confirmed_runtime_mode
- She runs the pre-W01 code until restarted. W01 and W02 take effect together at the next launch.

## backup_restore_reference
- `memory_backups/w00-20260914-181437/`.

## exit criterion
- "Every admitted test event is attributable and temporally interpretable without invented values": met for the envelope path in tests. Live packets now carry producer, clocks and category. Attribution on the older stores (turn journal, world events) is unchanged and remains as they were.

## next_unblocked_order
- W03 (durable ledger and consistent snapshots), which depends on W02.
