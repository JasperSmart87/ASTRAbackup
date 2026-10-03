# W04 completion record — shadow pulse and health isolation

Date: 2026-09-14. Depends on W03 (done). Before snapshot: `7279421` (W03) and the W00 backup.

## code_revision
- W04 commit on master (message begins "W04:"). Parent `7279421`.

## files_changed
- `shadow_pulse.py` (new): `ShadowPulse` worker thread. Capabilities are an empty frozenset and `act()` only raises; the module imports none of the action, model, network or subprocess modules (asserted by test on its AST). Bounded ingress (default 64) with coalescing of equivalent events to the newest reading; the kept event carries `coalesced = {count, observed_from, observed_to}` so observation density is not fabricated; over the bound an ordinary event is rejected and counted; critical events (user or system category; stop, action_request, action_status, correction types) bypass the bound. Per-source round-robin drain. Each tick appends to the continuity ledger, checkpoints every N ticks, runs each probe in its own daemon thread joined only for the probe timeout (a hung probe is marked `stalled` and abandoned, never awaited; `submit()` and `stop()` never wait on it), compares the ledger projection with a live state reader and reports differences without correcting anything, and measures its overhead (process CPU fraction since start, RSS growth via psutil, tick wall time) beside declared targets (`TARGETS`: 2% idle CPU, 25 MB RSS growth, 50 ms tick). Default probes: Chroma heartbeat on any service this process started (0.4 s timeout, never starts one) and the model's online flag (a property read, never a generation).
- `app.py`: the pulse starts with her other watchers unless `ASTRA_SHADOW_PULSE=0`; the body route hands each admitted packet's envelope plus an energy observation to the pulse (coalesced per tick, try-wrapped, cannot refuse a packet); new read-only `GET /api/continuity/state` returns pulse status, health, overhead and the ledger snapshot headline.
- `evidence_contract.py`: `payload_hash()` factored out so a coalesced event's hash matches its payload.
- `Test/test_w04_shadow_pulse.py`: 8 tests (T035–T040 plus body admission feed and the shadow comparison).

## configuration_diff
- New optional env `ASTRA_SHADOW_PULSE` (default on) and `ASTRA_SHADOW_PULSE_PERIOD` (default 5 s). No existing default changed. Watch is not enabled; the pulse has no actuator.

## finding recorded under T036
- Pulse-rate invariance holds for current state, not for history: coalescing inside a tick stands a newer reading in for older ones, so the last-known history depends on the schedule. The pack accepts coalescing when counts are recorded; the count and span are now on the kept event, and the test pins current-state invariance plus the recorded density rather than claiming history invariance.

## tests_and_actual_results
- New file: 8 passed. With W01–W03, body_telemetry, world_state and recovery_memory: 81 passed.
- Full suite at `2d0aac6`: **15 failed, 3054 passed, 5 skipped** (668 s), log `work/w04-continuity/pytest_full.log`. Against the W00 baseline: no new failures; one baseline failure (test_mouth_stop) now passes. The other 15 are the baseline's, unfixed.
- Suite defect found and fixed on the way: `Test/test_core_modules.py` replaced the stdlib `time.sleep` with a no-op and never restored it, so every later test that sleeps stopped waiting. Four W04 tests failed only inside the full run for that reason. The test now restores what it patched (commit `2d0aac6`), and the W04 tests wait on an Event. This is a change to an existing test, made because it poisoned the regression command W00 preserved; revert if unwanted.
- My first T036 assertion demanded equality and then a difference on the same dict (−10); fixed in the test.

## native_failures
- None run. W04 is deterministic.

## confirmed_runtime_mode
- Corrected later the same evening: she was restarted at 19:38:48 (after `2d0aac6`) and the pulse has run live since. Read at 20:32 from `/api/continuity/state`: 643 ticks at 5 s, 108 submitted, 55 appended, 0 rejected, 0 probe timeouts, both probes ok, tick wall mean 11.2 ms and max 32 ms (within the 50 ms target).
- Two live findings. (1) 53 of the 54 body packets were counted as duplicates of the first: the packet envelope's dedup key came from a payload that was the same every time. Fixed after W06 (each packet carries its vessel time in the payload and a per-packet dedup key), tested, committed with the ledger file. (2) The overhead measure is process-wide: CPU fraction 0.26 and RSS growth 1026 MB are her whole process (model loads included), not the pulse, so `within_targets` for those two is not a statement about the pulse. A per-thread measure is needed before T039 can be called met live; tick wall time is the only pulse-specific number.
- `continuity_ledger.sqlite3` now exists at repo root as her live state and is committed like her other state.

## backup_restore_reference
- `memory_backups/w00-20260914-181437/`.

## exit criterion
- "no shadow effects, declared overhead measured, faults do not freeze the continuity owner": no effects by construction and by test (T035, T030); overhead measured in test against declared targets (T039, in-test idle CPU fraction under 0.5 asserted, the 2% target is reported not asserted, since a test process is not her idle process); hung model and hung Chroma probes leave `submit`, `stop` and the ledger transaction free (T037, T038).

## next_unblocked_order
- W05 (durable action lifecycle and ownership reconciliation), which depends on W03 and W04.
