# W08 completion record — perception and attention feedback

Date: 2026-09-14. Depends on W02 and W07 (done). Before snapshot: `8d6912e` and the W00 backup.

## code_revision
- W08 commit on master (message begins "W08:"). Parent `8d6912e`.

## audit (what existed)
- The vessel's sight (`astra_sight.mjs`) already reports in her terms: bearing in degrees off her axis, pitch, metres away, moving, whether a thing could look back, counts of things occluded and outside the field; the mind phrases that into "what I can see" (`interoception.py`). Fixation for the two world objects already required visibility and a measured gaze error ≤ 10° (`world_state.snapshot`). No perceptual estimate carried uncertainty; an edge-of-field shape was reported like a sharp one; nothing compared a predicted view change with the actual one; the sight rows did not carry their detail band.

## files_changed
- `percepts.py` (new): `admit_thing()` keeps only egocentric fields and refuses room coordinates by name; `estimate()` gives identity (identified / likely / uncertain) and range with an error that grows with distance and eccentricity (edge: unmeasured); `refine()` narrows with a later look and keeps the prior beside it, never overwriting a better range with a worse one; `merge_by_bearing()` turns two edge shapes at one bearing into one open question with two hypotheses; `decision()` (look_first / approach / within_reach) is downstream of the estimate; `single_pass_vs_refined()` compares the first-look answer with the refined one and names the confounds (observations, span, movement, bearing change, time); `predict_view_after_turn()` and `score_prediction()` model attention as a prediction scored against what the eyes reported; `fixation()` separates a selected target from a measured fixation; `PerceptStore` keeps the live estimates, marks vanished things out of view rather than forgetting them, scores the pending prediction when a change report arrives.
- `interoception.py` `note_sees`: the same report feeds the store (try-wrapped; a fault changes nothing above).
- `static/js/astra_vessel_glb.mjs`: each sight row now carries `detail` (sharp / motion / edge) from the sight module. One field; no threshold or animation constant changed. Not executed here (node is not on the path); the mind side falls back to the eccentricity bands when the field is absent, as it is in her live page until reload.
- `app.py`: `/api/continuity/state` reports the percept store.
- `Test/test_w08_percepts.py`: 7 tests (T069–T074 plus the live feed).

## configuration_diff
- None.

## what was NOT done (on purpose)
- Her prompt does not yet read the estimates; "what I can see" still comes from the raw report. Feeding the refined estimates and the look_first suggestion into her sentences is a prompt change and is left for W12 or Jasper's say.
- No caller calls `predict_turn()` live yet; the prediction path is tested and exposed but no turn command registers its prediction. That hook belongs with the outbox dispatch of a look or approach.
- Range comes from the engine's distance, as it did before. It is reported as her measurement with an error, not as a room coordinate; a true optical range estimate is not attempted.

## tests_and_actual_results
- New file: 7 passed after two fixes. First, my sharp-look range error (10% + 0.1 m) made a 1 m look ambiguous about reach; tightened to 5% + 0.05 m and the test numbers corrected (−10, the first numbers were a guess). Second, a repeated identical sharp look was marked as having resolved an open question when none was open; fixed in `refine()`, a real wrinkle the test found. With sees_overlay, waking_mind and ambient_recall: all passed.
- Full suite at `bca6c1d`: **14 failed, 3102 passed, 5 skipped** (649 s), log `work/w08-continuity/pytest_full.log`. No new failures against the W00 baseline (the self-checkpoint timing failure from the W07 run did not recur); test_mouth_stop and test_trust_gate_phase_e pass in this run.

## native_failures
- None run. W08 is deterministic; no live look was commanded.

## confirmed_runtime_mode
- Her live process (started 19:38) runs W01–W04. W05–W08 take effect at the next launch; the vessel's detail field arrives at her next page load.

## backup_restore_reference
- `memory_backups/w00-20260914-181437/`.

## exit criterion
- "controlled uncertainty is reduced through new evidence and affects action; single-pass control is measured": T071 (a sharp look changes range error and the decision from look_first to approach), T072 (the same looks measured single-pass and refined, differences and confounds retained).

## next_unblocked_order
- W09 (episodes, beliefs and consolidation boundaries), which depends on W03, W06 and W07.
