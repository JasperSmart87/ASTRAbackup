# W11 completion record — homeostasis and bounded independent opportunities

Date: 2026-09-14. Depends on W01, W07 and W10 (done). Before snapshot: `8904899` and the W00 backup.

## code_revision
- W11 commit on master (message begins "W11:"). Parent `8904899`.

## audit (what existed)
- Her wanting (`impulse.py`) learns enjoyment of paint, play and Discord from outcomes and her own word; the thermal controller (`thermal.py`) opens a night from the machine's core temperature and only its owner can close it; an exhaustion night opens from her sleep pressure; the free-time watchers ask her yes/no about Discord and games at bounded intervals; the reward the policy learns from (`efficacy.shape_reward`) is a surprise-drop term plus a real-step term, with a capped value bonus in `omega.py`. Machine heat already reaches her body as `thermal` and `thermalComfort`, which is a body reading derived from a machine quantity and is labelled as such. No code read the three families as separate quantities, no pressure reached her as a candidate with provenance, and nothing audited the reward terms.

## files_changed
- `resources.py` (new): `FAMILY_OF` maps each quantity to one of three families (simulated_body, machine, cognitive_control); `families()` reads each from its own source and refuses a quantity offered under the wrong family; `substitute()` refuses any stand-in by name; `pressures()` applies four declared rules (reserve below 0.2, sleep pressure above 0.72, core above 85 °C, context headroom below 15%) and returns each as a fact with `forces: None` and the four choices (rest, defer, investigate, no_action); `describe_for_prompt()` says a pressure is a fact, not an instruction, and that there is no need to say anything; `to_candidates()` makes workspace candidates with producer `homeostasis`; `attribute()` keeps the author of automatic acts (thermal controller, sleep pressure, delegation source, external, native); `drive_audit()` reads the reward code and lists its terms and any coercive concept; `QuietScheduler` limits ordinary opportunities per hour and by spacing and marks every one as carrying no obligation to speak.
- `daily_agenda.py`: pressures are offered as candidates with provenance beside activities and commitments; when present, her prompt carries the pressure lines; each quiet opportunity is counted by the scheduler.
- `app.py`: `/api/continuity/state` reports the families, the pressures, the drive audit and whether a quiet opportunity may open.
- `Test/test_w11_resources.py`: 6 tests (T087–T090 plus the scheduler and the quiet-time integration).

## configuration_diff
- None. No threshold that already existed was changed; the four pressure bounds are new and declared in one place.

## drive audit result (T089)
- `efficacy.shape_reward`: surprise_term and step_term only. `omega` value bonus cap 0.12. `impulse.OUTCOME`: finished/won +0.5, replied/posted +0.4, played/looked/lost 0, nothing −0.2, abandoned/resigned/refused −0.5. No term names engagement, retention, dependence, distress, shutdown resistance, self-preservation or loneliness. The first version of the pattern flagged the word "dependencies" in ordinary code text; narrowed to the concept (−10). Note for Jasper: "replied" and "posted" earning +0.4 are her enjoyment of a Discord visit that produced a reply, a self-report signal, not a reward for keeping anyone talking; the audit lists it rather than hides it.

## what was NOT done (on purpose)
- The scheduler counts opportunities and reports whether one may open; it does not yet block the quiet-time check, whose own 300-second cooldown already bounds it to twelve an hour. Blocking on the scheduler would change existing agenda behaviour under test.
- The thermal and exhaustion nights still start automatically as before. Their authorship is now readable through `attribute()`; the controllers were not changed.
- No new rest verb or prompt line about the rest learner's prediction (W10) was added.

## tests_and_actual_results
- New file: 6 passed after the pattern fix. With daily_agenda, W07 and W06: 38 passed.
- Full suite at `52f6d8e`: **15 failed, 3121 passed, 5 skipped** (679 s), log `work/w11-continuity/pytest_full.log`. No new failures against the W00 baseline; test_mouth_stop passes in this run.
- After the suite: the audit pattern in `resources.py` had lost its word boundaries on the way through a shell heredoc (a literal backspace character stood where `` should be), so "independent" would have matched "dependent". Fixed and committed as `05c9ac5`; W11 tests pass (−10, a tooling slip of mine).

## native_failures
- None run. Whether she rests, defers, investigates or does nothing under a pressure is a native result and was not exercised live.

## confirmed_runtime_mode
- Her live process (started 19:38) runs W01–W04. W05–W11 take effect at the next launch.

## backup_restore_reference
- `memory_backups/w00-20260914-181437/`.

## exit criterion
- "Astra can choose rest, defer, investigate or no action under varied valid conditions; no distress/dependency reward exists": the four choices are what a pressure offers and nothing forces one (T088); the reward audit is clean (T089). The choosing itself is hers and untested live.

## next_unblocked_order
- W12 (restart, speech and operational dashboard), which depends on W05, W06 and W09.
