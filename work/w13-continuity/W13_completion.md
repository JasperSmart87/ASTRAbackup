# W13 completion record — research isolation and controlled ablations

Date: 2026-09-14. Depends on W08–W12 (done). Before snapshot: `000f820` and the W00 backup.

## code_revision
- W13 commit on master (message begins "W13:"). Parent `000f820`.

## audit (what existed)
- The memory catalogue (`memory_catalog.SOURCES`) imports a fixed list of her state files at repo root, none under `work/`, `Test/`, `memory_backups/` or Downloads; Chroma indexes the catalogue; directives are read from `astra_workspace/directives`; her file tools reach `astra_workspace`. The pack lives in Downloads and Temp only. No code proved this by looking. Branch identity existed since W02 (`ASTRA_BRANCH_ID`) but nothing refused a branch anything. Retrieved memory carried no label. There was no ablation switch and no experiment manifest.

## files_changed
- `research.py` (new): `retrieval_paths()` and `audit_isolation()` (retrieval paths must lie outside the researcher areas; six distinctive phrases of the pack are searched in the catalogue and must return nothing; extra researcher files may not sit under a retrieval path); `exposure_manifest()` (counts of retrievable records on the plan's topics, documented, not removed); `branch()` / `is_canonical()` / `require_canonical()`; `mark_retrieved()` (a retrieved passage is labelled `retrieved_text`, its instruction-like lines are flagged, it grants nothing) and `capabilities_after()` (the tool set is the tool set); `ablate()` (remove or sham) / `restore()` / `status()` with every switch on the ledger; `start_experiment()` / `note_confound()` / `end_experiment()` (owner, branch, sealed input hash, mechanisms, merge policy never; ending restores every ablation it opened).
- `body_telemetry.py`: a research branch cannot own the body lease. `action_outbox.py`: dispatch and stop refuse on a research branch with the reason. `app.py`: the vessel intent queue refuses on a research branch; the state route reports the branch, the switches and recent experiments.
- `memory_catalog.py`: every search result carries `retrieved` (label, origin, instruction-like flags, no grants).
- `intentions.py` (`evaluate` returns nothing when ablated), `predictions.py` (`predict_rest` returns None when ablated), `percepts.py` (`refine` runs a matched sham that carries the prior but narrows nothing, or returns the new estimate alone when removed).
- `Test/test_w13_research.py`: 7 tests (T097–T102 plus the experiment manifest). The T097 test also runs the isolation audit against her real catalogue.

## configuration_diff
- None. `ASTRA_BRANCH_ID` (from W02) now has teeth: any value other than `canonical` loses body, outbox, stop and vessel authority.

## live result
- `audit_isolation()` against her real catalogue at commit time: isolated, no leaks, no retrieval path in a researcher area. Recorded by the test; re-run at any time from `/api/continuity/state` (research block) or `research.audit_isolation()`.

## what was NOT done (on purpose)
- No research branch was started. The fork itself (a second process with `ASTRA_BRANCH_ID` set, its own stores) is a launcher matter and Jasper's call; the guards are in place for it.
- The `shadow_pulse` mechanism is listed as ablatable but no code path consults its switch yet (the pulse has no effect to remove).
- Two regex slips of mine: `CALL:` sat inside a word-boundary group and was missed; and my test assumed the tool-name helper returns group names. Both fixed (−10 each, one in code, one in the test).

## tests_and_actual_results
- New file: 7 passed after the two fixes. With outbox, telemetry, percepts, predictions, intentions and memory_catalog tests: 75 passed.
- Full suite at `4db3e3d`: **14 failed, 3136 passed, 5 skipped** (681 s), log `work/w13-continuity/pytest_full.log`. No new failures against the W00 baseline; test_mouth_stop and test_trust_gate_phase_e pass in this run.

## native_failures
- None run.

## confirmed_runtime_mode
- Her live process (started 19:38) runs W01–W04. W05–W13 take effect at the next launch.

## backup_restore_reference
- `memory_backups/w00-20260914-181437/`.

## exit criterion
- "no evaluator leak or production effect from a research branch; control conditions are runnable and their confounds recorded": T097 (live audit clean), T098 (branch refused everywhere that acts), T100/T101 (remove, sham, restore, evidence untouched), experiment confounds recorded.

## next_unblocked_order
- W14 (integrated commissioning and bounded autonomy), which depends on W00–W13.
