# W06 completion record — goals and prospective memory

Date: 2026-09-14. Depends on W03 and W05 (done). Before snapshot: `5a3a0d8` and the W00 backup.

## code_revision
- W06 commit on master (message begins "W06:"). Parent `5a3a0d8`.

## files_changed
- `intentions.py` (new): goals and intentions in `intentions.sqlite3`. `propose()` stores a goal with its origin (native, user, system, researcher, retrieved) as `proposed`; `adopt()` needs the id of the deciding turn or event and records who adopted it; `native_authored` is true only for a native adoption. Capacity (5 active, 20 waiting) returns `review_required` and changes nothing. `commit()` attaches a trigger in a bounded language (time_after, time_at, event, quantity over a whitelist of body facts) to an adopted goal; strings carrying code, paths or links are refused; prerequisites come from a fixed list; delegated execution must name its delegation source. `evaluate()` checks triggers against caller-supplied facts and events, consumes each satisfying id once, and raises an opportunity (`native_decision`, `delegated_execute`, `prerequisite_review` when premises are unverified, `review` at expiry). It executes nothing. `on_boot()` marks every active intention's prerequisites unverified; `verify_prerequisites()` accepts only evidence observed since boot. `revise()` keeps the old trigger in history at a new revision; `abandon()` records reason and evidence. Opportunities are marked presented against the turn that showed them. Every change mirrors into the continuity ledger.
- `daily_agenda.py`: the existing free-time check evaluates intentions, and open opportunities appear in her quiet-time prompt as commitments whose condition was met, worded as an invitation to decide; they are marked presented against that turn. Facts handed to triggers are the current internal levels with their sample time, nothing else. A due opportunity can start a quiet-time turn even with no saved activity.
- `app.py`: boot calls `intentions.on_boot(BOOT_ID)` before the outbox recovery.
- `compass.py`: a WANT she states is mirrored as a goal with origin native, adopted by that decision, in the waiting set. The compass file is unchanged and still authoritative for wants.
- `conftest.py`: the store is isolated in tests.
- `Test/test_w06_intentions.py`: 16 tests (T053–T060 plus prompt wording and ledger provenance).

## configuration_diff
- None. New file `intentions.sqlite3` at repo root on her next launch when the first want or goal is recorded.

## what was NOT done (on purpose)
- No execution path for delegated opportunities. They are flagged with their delegation source and resource limit; a later order may execute them.
- Directives from Jasper (`directives.py`) are not mirrored as proposed goals; her prompt already carries them.
- Triggers on world events are supported by the language but no caller feeds events yet; the free-time check passes body quantities only.

## tests_and_actual_results
- New file: 16 passed on first run. With daily_agenda and W05: 40 passed.
- Full suite at `857913c`: **15 failed, 3085 passed, 5 skipped** (712 s), log `work/w06-continuity/pytest_full.log`. No new failures against the W00 baseline; test_mouth_stop passes in this run.

## native_failures
- None run. W06 is deterministic. What she does with an opportunity in her prompt is a native result and was not exercised live.

## confirmed_runtime_mode
- Corrected: her process was restarted at 19:38:48 today (start time of the python processes), fifty seconds after commit `2d0aac6`, so she has been running W01–W04 since then. `/api/continuity/state` answered live at 20:32 with the shadow pulse running (643 ticks, 55 events, probes ok, tick wall mean 11 ms, max 32 ms). W05 and W06 are not in that process and take effect at the next launch.

## backup_restore_reference
- `memory_backups/w00-20260914-181437/`.

## exit criterion
- "a commitment survives a silent interval and restart, fires at most once per declared trigger, and can be abandoned after changed evidence": T054, T055, T056, T057.

## next_unblocked_order
- W07 (workspace, cognitive gate and native decisions), which depends on W01, W04 and W06.
