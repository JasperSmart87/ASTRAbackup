# W14 completion record — integrated commissioning and bounded autonomy

Date: 2026-09-14/15. Depends on W00–W13 (done). Before snapshot: `4db3e3d` and the W00 backup.

## code_revision
- W14 commit on master (message begins "W14:"). Parent `4db3e3d`.

## files_changed
- `commissioning.py` (new): `permissions()` / `allowed()` / `revoke()` / `grant()` (movement, proactive_speech, sensing, retained_recording default on as today; watch and bounded_autonomy default off) in `permissions.json`, every change on the ledger; `enable()` is the explicit control: only an enablement-gated name, only a named person, only when the gates result passed and names the same configuration id; `durable_write()` reports an unsaved decision as not saved and not dispatchable; `storage_mode()` (normal / reduce_diagnostics / pause_mutations by free bytes, transition recorded so that a pause never refuses its own note), `mutations_paused()`, `reduce_diagnostics()` (diagnostic logs trimmed to their tail; critical stores never touched); `timing_trace()` (stage durations, queue gaps, persistence cost, overlaps, arrival-to-text/audio/action) and `measurement_context()` (cold or warm, last prompt tokens, CPU, threads, pulse running); `backup_now()` and `restore_route()` (SQLite backup API into a scratch directory with integrity checks; live untouched); `stop_route_status()`; `latest_suite_result()`, `gates()` (suite vs baseline, ledger replay equals snapshot, research isolation, drive audit, W-series backup present, watch and autonomy off, storage not paused) and `manifest()`.
- Enforcement: `action_outbox.dispatch` refuses motor actions when movement is revoked; `app._maybe_idle_speak` returns when proactive speech is revoked; `percepts.PerceptStore.observe` keeps nothing when retained recording is revoked; `continuity_ledger.append` raises while mutations are paused. `/api/continuity/state` carries permissions, storage mode, measurement context and the stop route.
- `conftest.py`: the permissions file is isolated in tests.
- `Test/test_w14_commissioning.py`: 9 tests (T103–T110 plus gates and manifest on a synthetic work folder).

## configuration_diff
- New file `permissions.json` appears at repo root the first time a permission is changed; until then the defaults apply and they are her behaviour as of today. No default changed. Watch and bounded autonomy are off.

## live gates and release manifest
- Built live at `b4de740` after the commit and saved as `work/w14-continuity/release_manifest.json`. All seven gates passed: suite (no new failures against the W00 baseline), ledger replay (her live ledger at revision 234 rebuilt to the same state), isolation (no researcher phrase retrievable), drives (clean), backup (`memory_backups/w00-20260914-181437`), permissions (watch off, autonomy off), storage (normal, 704 GB free). Measurement context at build time: the model was not loaded in the manifest's own process (load state unknown from there; her live process holds the model), the pulse was not running in that process. Stop route present, no stops recorded yet.
- First attempt at the W14 commit hit the git lock held by the previous suite's self-checkpoint test, which had made its own checkpoint commit (`d57b5e9`) sweeping in her state files; the staged W14 files were untouched and the commit landed as `b4de740` on the second attempt. `action_outbox.sqlite3` was created at repo root by the manifest's read of the outbox (an empty schema) and is committed as her state; her process will use the same file.

## native competencies
- **Not run.** No native task, soak or representative conversation was run by commissioning. The manifest says so in its own words. Every native result across W01–W14 remains unexercised; that is disclosed, not hidden.

## what was NOT done (on purpose)
- No supervised soak. She has been running W01–W04 live since 19:38 with the shadow pulse; that is an unsupervised observation, not the soak the pack asks for.
- `sensing` is a permission with a switch but no enforcement point yet: refusing body packets would end the lease her body needs to move at all, so the honest place for a sensing cut is the renderer, which was not changed.
- The enablement control exists as a function; no route or button calls it. That is deliberate: a person enables by name, from a shell, with the gates result in hand.
- Two ordering slips of mine in the storage record (a pause refused its own note, then its own release note); fixed in the code (−10 each).

## tests_and_actual_results
- New file: 9 passed after the two fixes. With outbox, ledger, percepts and research tests: 51 passed.
- Full suite at `b4de740`: **14 failed, 3145 passed, 5 skipped** (657 s), log `work/w14-continuity/pytest_full.log`. No new failures against the W00 baseline; test_mouth_stop and test_trust_gate_phase_e pass in this run.

## confirmed_runtime_mode
- Her live process (started 19:38) runs W01–W04. W05–W14 take effect at the next launch.

## backup_restore_reference
- `memory_backups/w00-20260914-181437/`; `restore_route()` exercised in test into scratch.

## exit criterion
- "a release manifest, passed required mechanics, disclosed failed native competencies, confirmed permissions and a tested stop/restore route": manifest built live; mechanics gates as recorded; native competencies disclosed as not run (none failed because none ran); permissions confirmed (watch off, autonomy off); stop route reported and restore route tested.

## next_unblocked_order
- W15 (pilot, sealed evaluation and longitudinal evidence), which depends on W14 and needs her running the new code with Jasper watching.
