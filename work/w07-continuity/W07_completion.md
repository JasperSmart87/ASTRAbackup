# W07 completion record — workspace, cognitive gate and native decisions

Date: 2026-09-14. Depends on W01, W04 and W06 (done). Before snapshot: `57ba511` and the W00 backup.

## code_revision
- W07 commit on master (message begins "W07:"). Parent `57ba511`.

## files_changed
- `workspace.py` (new): `Candidate` (kind, ref, producer, policy, event id, eligible time, priority, expiry, provenance list); `Workspace.offer()` merges re-offers keeping every provenance entry, bounds ordinary candidates (lowest priority, oldest evicted with a reason), never evicts a commitment; `expire()` drops stale ordinary candidates with the reason; `select()` picks one focal item (priority, commitment bonus, age promotion, minus how often that producer was served) and keeps the others with their scores; `subscribe()`/`broadcast()` hand the focus and evidence to consumers that return what changed, errors recorded per consumer; `CycleBudget` (4 tool calls, 6 generations, 1 repair, 180 s) reports exhaustion as a fact; `classify_native_output()` marks prose promises non-executable; `outcome_from_receipts()` names the path (action, further_read, no_action, incomplete with reason, interrupted); `recheck()` marks a focal item stale when new events touch it; `continuation()` is done only when she finished and nothing is outstanding.
- `daily_agenda.py`: every due activity and every open commitment opportunity is offered as a candidate with its provenance; one is selected and named in her prompt ("In focus this cycle: … eligible because …"; the others are listed for context); the focus is broadcast to two consumers, the continuity ledger (a `focus` event) and the intention store (a `focus_<kind>` event plus body facts); after the turn the cycle is recorded with its outcome, progress and outstanding questions.
- `Test/test_w07_workspace.py`: 9 tests (T061–T068 plus the free-time integration).

## configuration_diff
- None.

## what was NOT done (on purpose)
- The native loop itself (`memory_agent._run`) was not rewritten. It already gives one neutral repair, treats prose without a tool call as no decision, and ends an exhausted budget with a `decision_budget` receipt; the workspace reads those receipts rather than duplicating the loop. Cycle budgets are counted by `CycleBudget` but the loop's own `max_rounds` remains the enforced limit.
- Her conversational turns are untouched. The workspace runs on the quiet-time check only.
- `recheck()` exists and is tested; no caller feeds it events yet (the quiet cycle is short and single-focus).

## tests_and_actual_results
- New file: 9 passed after one assertion fix (the focal pick between two equal items follows the listing order, newest first; I had assumed the older one, −10). With daily_agenda and W06: 33 passed.
- Full suite at `8d6912e`: **16 failed, 3093 passed, 5 skipped** (702 s), log `work/w07-continuity/pytest_full.log`. One failure is new against the W00 baseline: `test_self_improve.py::test_pre_creates_snapshot`, whose `tools/self_checkpoint.py --pre` subprocess exceeded the test's 180 s ceiling. Run alone afterwards it passed in 125 s. It does not touch W07 code; it runs her eval and a git commit, and it passed in the W04–W06 full runs. Under the full suite's load it crossed the ceiling. Recorded as a timing failure, not fixed. test_mouth_stop passes in this run.
- Finding for Jasper, not acted on: the W00 baseline commit (`aa89ae3`, made with `git add -A`) tracked `memory_catalog.sqlite3` (3.4 GB) and the whole `memory_backups/` folder (nine catalog snapshots, about 13 GB) that earlier sessions had left untracked. `git status` is still fast, but any commit that touches the changing catalog hashes gigabytes, which is the likely reason her own self-checkpoint now takes two minutes. Untracking them (`git rm --cached`, files stay on disk) would restore the earlier state going forward; the history already holds them and only a rewrite would shrink it. That is a decision about her repo, so it is left to him.

## native_failures
- None run. How she answers a focused prompt is a native result and was not exercised live.

## confirmed_runtime_mode
- Her live process (started 19:38) runs W01–W04. W05–W07 take effect at the next launch.

## backup_restore_reference
- `memory_backups/w00-20260914-181437/`.

## exit criterion
- "native action, further-read, defer and no-action paths work; broadcast has measurable consumers; no generated explanation substitutes for a tool": T064/T068 (paths named from receipts), T063 (consumers report effects; two live consumers wired), T065 (promise never executed).
- Defer is represented as `no_action` with the item kept as a candidate for a later cycle (it is not removed on a finish without action); a distinct defer verb was not added to her tools.

## next_unblocked_order
- W08 (perception and attention feedback), which depends on W02 and W07.
