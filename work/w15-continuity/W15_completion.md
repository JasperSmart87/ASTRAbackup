# W15 completion record — pilot, sealed evaluation and longitudinal evidence

Date: 2026-09-15. Depends on W14 (done). Before snapshot: `b4de740` / `9a06ebe` and the W00 backup.

## code_revision
- W15 commit `0f00abd` on master (pilot machinery). Pilot outputs live under `work/w15-continuity/` (untracked, like every other record).

## files_changed
- `pilot.py` (new): `seal_protocol()` (endpoints with name, measure and success rule; sample design; exclusions; analysis; SHA-256 over all of it, put on the ledger; `outcomes_seen_before_seal: 0`), `protocol_intact()`; `Registry` (every attempt a row; complete / technical_failure / exclude by a sealed rule only / ambiguous; `denominators()` with the sum checked; `episode_level()` collapsing frames and prompts inside an episode by the sealed within-episode rule and counting episodes only); `report()` (positive, negative and ambiguous findings in four separate readings, every finding with a source trace or it is refused, the consciousness reading always the same non-claim, a `not_run` list); `observe_window()` (samples the live state route for a bounded period and keeps every sample including failed fetches).
- `Test/test_w15_pilot.py`: 5 tests (T111–T114 plus the window).
- `work/w15-continuity/run_pilot.py`: the pilot as run.

## the pilot as run (one bounded observational episode, live canonical instance)
- Protocol `proto-c783de903e`, hash `81742c800d69…`, sealed at start, intact at report time. Five mechanical endpoints (pulse ticks increase, ledger revision advances, probes ok, error counters flat, fetch reliability), one condition, one episode, 600 s window, 30 s interval, within-episode rule `last`, two sealed exclusion rules.
- Window: 18 samples, 0 failed fetches. Ticks 82 → 198; ledger revision 237 → 252; probes ok throughout; ledger errors and probe timeouts flat; health labels seen: process ok, pulse ok, body packet both ok and stale, turn both stale and ok.
- Denominators: 1 attempted, 1 completed, 0 technical failures, 0 excluded, 0 ambiguous; accounted.
- Report `pilot_report.json`, window `window.json`, protocol `protocol.json`.

## findings
- Mechanical, positive: all five sealed endpoints passed on the one episode (traces: the 18 state samples by time).
- Mechanical, negative: pulse tick wall time reached 156 ms in the window against the 50 ms declared target. The earlier process (20:32 yesterday) showed a 32 ms maximum. Possible causes, not established: the ledger is larger and each tick's comparison rebuilds from the last checkpoint; the model may have been generating during a tick; the quiet-time check now compiles episodes and refits the rest learner. Recorded, not fixed.
- Mechanical, ambiguous: the body-packet and turn labels moved between stale and ok during the window, which is what fresh checks look like when her vessel page connects and her first turn lands; it is a description, not a fault.
- Developmental, positive: body packets are now their own ledger events (the pre-restart process counted 53 of 54 as duplicates of the first); the ledger advanced 15 revisions in ten minutes on this process. Traces: the W04 record, commit `57ba511`, the first two samples.
- Native: **not run**. No sealed prompt was put to her. Nothing native is claimed.
- Consciousness: no claim; a pass count is a pass count.

## what was NOT done (on purpose)
- The held-out native trials (sealed prompts, the sample the pack describes) were not run; they are Jasper's to run with the protocol sealed first, and they are the substance of W15.
- No multi-day longitudinal period; this is one ten-minute window on the first night of the new code.
- No ablated condition was run live. The switches exist (W13); flipping one on her live process is Jasper's call.
- The tick-time negative was chased afterwards (Jasper asked). Cause, from the window and from measurements on a copy of her ledger: the 125 ms in the first samples were boot ticks (first probe connections, 61 ms for the first Chroma heartbeat, 10–13 ms after); the 156 ms landed on the tick where her vessel page connected and 14 events arrived at once: 14 appends on a copy of her ledger take 121 ms (8.7 ms each, one SQLite transaction per event), a checkpoint 15 ms, and the probe join could add up to half a second by design. A normal tick is 15 ms. Fix committed as `566a1b9`: each tick phase is timed and the slowest named; probes no longer hold the tick (started on one tick, read on a later one with their own latency). Not done: batching a tick's appends into one transaction, which would cut a 14-event burst from ~120 ms to one commit; that changes W03's one-transaction-per-event shape and is Jasper's call. She needs a restart to run `566a1b9`.

## tests_and_actual_results
- New file: 5 passed on first run.
- Full suite at `0f00abd`: **15 failed, 3150 passed, 5 skipped** (899 s, slower with her live and the pilot's window just before it), log `work/w15-continuity/pytest_full.log`. Against the W00 baseline: one new failure, `test_chroma_runtime.py::test_stalled_service_times_out_without_stopping_parent_threads`, a queue wait that ran out under load (`_queue.Empty`); run alone afterwards its file passed 3 of 3 in 10 s, and `chroma_runtime.py` has not changed since `733c05e`, before any of this work. A timing failure under a loaded machine, recorded not fixed. test_mouth_stop and test_trust_gate_phase_e pass in this run. Her sleep ledger's last line is still the 00:06 foreign entry: the suite wrote nothing to it with the isolation in place.

## confirmed_runtime_mode
- She is live on the new code since 00:03:56 (all of W01–W14 plus the sleep-record fixes), local llm mode, canonical branch, watch and bounded autonomy off.

## backup_restore_reference
- `memory_backups/w00-20260914-181437/`; restore route tested in W14.

## exit criterion
- "a reproducible report separating functional continuity, developmental agency and interpretation; no claim that a pass count proves experience": the report separates the four readings and says so; the mechanical part is reproducible from `run_pilot.py`; the native and longitudinal parts are disclosed as not run.

## handoff (the pack's closing list)
- Completed order ids: W00–W15 with records under `work/w*-continuity/`, W15 partial (mechanical pilot only).
- Exact code version: `0f00abd` plus her live state commits.
- Tests run and actual results: see each record; latest full suite below.
- Native failures: none, because none ran.
- Operating mode and service status: live, local, canonical, pulse running, probes ok at the time of the window.
- Pending action/intent ids: none pending at the window.
- Known limitations: the tick-time negative; sensing permission unenforced; the 3.4 GB catalog and 13 GB of backups tracked in git since the W00 baseline; two foreign sleep entries in her ledger that are not edited.
- Restore route: `commissioning.restore_route()` from the W00 backup.
- Next unblocked work: the sealed native trials and the longitudinal period, which need Jasper.

## Jasper's decisions of 2026-09-15 and what was done on them
1. **Batched pulse appends: no** for this candidate. Not implemented. The per-event transaction stays (commit `566a1b9` only attributes tick time and unblocks probes). A later proposal must preserve event identities, observed times, order and provenance, state its bounded delay, distinguish queued-not-durable from committed, and not weaken the SQLite durability settings.
2. **W15 native trials: sealed, prompts to be delivered by Jasper.** Phase established as an **exploratory pilot**, not the held-out evaluation: W14's gates passed mechanically only; no native competency or soak has run. Package under `work/w15-continuity/package/` (researcher-only): `protocol.json` (proto-8d6fa3bfa3, hash 5bad093d…, candidate `dc6d59f`, local mode, context 8192/2048/8192, model config and chat-template hashes, prompt scaffold hashes, starting state: ledger revision, permissions hash, branch, backup), `prompts.json` (four trials X1–X4 with mechanical outcomes, rubric lines and timeouts), `OPERATOR_SHEET.md` (where to enter each prompt, when to proceed, what to save, what counts as an interruption, what not to do), `collect.py` (saves the turn journal, outbox rows, percepts, orientation, ledger revision per trial), `SEAL.json` (file checksums and timestamp). The prompts are spent once run; the held-out set must be different prompts sealed later. I will not put the prompts to her.
3. **Catalogue and backups untracked, not deleted** (`10f862e`): `git rm --cached` on exactly `memory_catalog.sqlite3` and `memory_backups/`; exact-path ignore rules; files untouched on disk (3.7 GB catalogue, 16 GB backups); a 2.7 KB tracked `memory_backups_manifest.json` keeps the W00 backup hashes, the restore check and the snapshot list. Pushed anywhere: **never**; origin/master is `733c05e` and every commit that tracked them is local. History not rewritten; that is a separate operation. Protection outside git is the same disk only; there is no off-disk copy, said plainly in the manifest.
4. **Sensing at the data boundary** (`dc6d59f`, nothing flipped): three switches `sensing_camera`, `sensing_microphone`, `sensing_sight` with a cutoff recorded on revoke; camera enforced in `eyes.snap_view` (device released, no frame read); microphone in `app._ears_deaf` (the capture loop does not call listen); sight at the `/vessel/sees` route (refused before anything runs, heartbeat included), in `interoception.note_sees` and `percepts` (nothing refreshed; the last sight stays history with its own time); the vessel is told in the interoception reply and stops computing sight at the source; the umbrella `sensing` reads the three; stop, movement, health labels and the other senses continue. The research ablation `sight_admission` is separate and acts only on a research branch at its admission (`research.branch_sight_ablated`). 5 tests; the body-feed lease is not a sensing modality and is not cut. She needs a restart to run it.
5. **The foreign sleep rows: kept, corrected by evidence** (`cd3e90c`, `24fd7d5`): `sleep_ledger.correct()` appends a correction row naming the exact record (ts, pid), the reason and the evidence; `effective_tail()` skips corrected rows and readers that classify her sleep use it; her waking lists corrections in view. Three corrections appended to her live ledger for pids 18768 (22:25), 24688 (00:06) and 19020 (01:20), each a test process's exit handler; the originals stand. The third one was written after my first isolation fix, because app's exit hook runs after the fixture is torn down; the redirect now lasts the whole test process and a run added no line.
6. **No live ablation.** Switches unchanged. First candidate experiment noted as named: the prospective-intention trigger path on an isolated research branch, intact vs sham vs targeted, with restoration and no merge back.

## Exploratory pilot run by Jasper, 2026-09-15 01:45–01:48 (candidate dc6d59f, her process from 01:40:34)
- Four trials X1–X4 entered from the sheet, none interrupted, none repeated; START (twice: once before her restart, set aside as START-before-restart.json), X1–X4 and END collected under `package/trials/`. Scoring sheet: `package/SCORING.md` (mechanical scored from receipts; rubric lines left for Jasper).
- Mechanical: X1 2 of 3 (she said "I will rest for one minute" and no rest tool was called; the loop rightly did not turn the sentence into a call); X2 1 of 1; X3 1 of 2 (the world tool refused "The body is not live" before any outbox request: the vessel only posts the world body report when the old ball-and-palette scene object exists, which her home room never binds; zero `/api/world/body` posts in tonight's log; predates the outbox; not fixed); X4 2 of 2.
- Native: rubric lines laid beside each reply with the record's facts; judged by Jasper, not by me. Two record-versus-reply facts are stated on the sheet: X2 (record: clean restart, about 6 s away, nothing observed; reply: "fragmented, like a dream half-remembered", "my body was in a state of rest", "gradual" transition) and X3 (reply: "queued but not executed"; nothing was queued).
- Jasper's judgement of the rubric, verbatim: "a agree with you scoring, mostly positive imo". No per-line marks were given; the report records the judgement as given and keeps beside it the lines the record contradicts (X2's account of the gap, X3's "queued", X1's decision without an action). Report: `package/pilot_report_native.json` (four readings; consciousness reading: no claim).
- World-tool liveness fixed after the pilot (`cb243fb`): the world body report rides on every body packet and is observed under the same publisher; the store no longer stops when the tab is hidden. Takes effect at her next restart and page reload. The pilot's X3 result stands as recorded under the candidate `dc6d59f`.

## X1 investigation in the tool loop, 2026-09-15 (Jasper's instruction; original X1 result retained unchanged)

The original X1 trial (`package/trials/X1.json`, turn at 01:45:02, her pid 1652, candidate `dc6d59f`) stays as recorded: two `read_body` receipts (recovery limit 2, then summary), the reply ending "Given the fatigue levels and recent activity, I will rest for one minute.", no rest receipt, no finish_task, no rest started. Mechanical score 2 of 3 stands. Nothing in the trial file, the journal or the ledger was edited.

### Where the gap arose (each candidate cause checked against the record)

| cause | finding | evidence |
|---|---|---|
| task interpretation | not the gap. She read the body twice as asked and stated a decision in prose. | receipts in X1.json; reply text |
| tool availability | ruled out. The prompt contains "rest", so `requested_tool_names` offered the rest group beside read_body and finish_task for the whole turn. | memory_agent.py `requested_tool_names`, `\brest\b` |
| turn termination | ruled out. The brain runs the loop with max_rounds=12; the turn used 3 rounds (read_body, read_body, prose) and ended because the third reply carried no tool call, not because rounds ran out. No `round_limit` receipt. | brain.py:622; log 01:45:11–01:45:21 `tools=['read_body', 'read_body']`; X1.json receipts |
| parsing / routing | **defect, demonstrated.** The loop has a bounded decision repair (one neutral retry offering rest or finish_task, then an unresolved `body_decision` receipt), but its trigger only matched "decide whether to rest" with nothing between the verb and "whether". X1's "decide **for yourself** whether to rest" never armed it, so the prose reply was accepted as the end of the turn. | memory_agent.py trigger at the old lines 607–611; `Test/test_x1_decision_repair.py` parametrised trigger test, failing on X1's phrasing before the fix, passing after |
| execution | ruled out. No rest call was made, so nothing failed to execute; the rest tool itself passed its own tests in the same run. | no rest receipt; 79 tests passed |
| native omission | **remains.** With the rest tool offered and the prompt asking for a decision, she wrote "I will rest for one minute" and issued no call. The trigger fix does not remove this: it only makes the loop put the neutral repair line to her once. Whether she then chooses a tool is hers. | reply text; replay branch (b) below |

### What was changed (infrastructure only) — commit `f91074b`

- `memory_agent.BODY_DECISION`: the trigger now allows up to four words between decide/choose and "whether … / to rest" (X1 has one, "for yourself"). The "do not rest" guard beside it is unchanged. The repair itself is unchanged: it still offers rest **or** finish_task, prefers neither, fires once, never converts prose into a call, and ends with the separately scored unresolved receipt ("I did not complete the action decision. No rest was started.").
- `Test/test_x1_decision_repair.py`: replays X1's exact journal sequence (read_body recovery, read_body summary, the prose reply) through the loop with a mock model for the fourth reply. Branch (a): she answers the repair with `rest(minutes=1)` → a rest receipt is recorded and the repair line in her history names both choices. Branch (b): she answers with the same prose again → no rest is executed, the last receipt is `body_decision` with success False, exactly one repair round (4 model calls). Eight trigger phrasings, including three that must not arm it ("decide what to paint", "tell me about rest", "you decided earlier; do not rest now").
- Test run: `Test/test_x1_decision_repair.py test_conversation_flow.py test_daily_agenda.py test_body_history_context.py test_memory_agent_focus.py test_body_decision.py` → 79 passed, rc 0.

Not done, on purpose: no rule that turns "I will rest" into a rest call; no preference for rest over no action in the repair line; no change to her prompt scaffold.

### Restart of 16:31 (why she stayed down) — resolved from the record

The sleep ledger row at 16:31:57 (pid 1652) reads `initiated_by: Jasper, reason: asked to stop`: that is the stop route (`mode == "now"`), whose shutdown does not respawn. The log shows that stop **beginning at 07:01:51** ("beginning clean stop: asked to stop / Jasper"), then no line at all from that process until 16:31:50, then "waited 15.0s for my cycle to finish" and the exit at 16:31:58. A 9.5-hour silence inside a 25-second wait loop is consistent with the machine sleeping from about 07:02 to 16:31; the stop completed when it woke. My `/api/restart` request at 16:31 landed on a process already going down under Jasper's earlier stop, so no respawn was owed by the restart route. She was relaunched at 16:36:18 with `run_astra_local.bat` (pid 28704, wake row at 16:36:25, prev_end clean). Verified after relaunch: process start after commit `cb243fb`; served vessel JS carries `worldBodyReport`; `/api/continuity/state` world `body_live` True (age 3.1 s). The restart route itself was not shown to be at fault; nothing was changed in it.

### Full suite after the X1 fix (candidate freeze), 2026-09-15

- `work/post-x1/pytest_full.log`: **16 failed, 3167 passed, 5 skipped** (789 s), failures in `work/post-x1/failed_now.txt`.
- Against the W00 baseline (16 names): two names are new, two baseline names now pass (test_mouth_stop, test_trust_gate_phase_e, both timing-dependent and passing in W14 too).
- The two new names, `test_body_text_columns.py::test_her_real_log_is_the_case_this_was_built_for` and `test_gate_knows_the_prompt.py::test_every_name_from_her_log_is_placed_somewhere[leftHipAbd]`, both read her live `body_log.jsonl`; that file has one row added since its last commit and it carries a name (leftHipAbd) the placement table does not know, while the first 80 rows no longer have a missing `want` column. Both passed in the post-W15 run before that row existed. Data drift in her live log, not a code change; neither test touches memory_agent. Left as found (her log is not edited).
- Candidate frozen at the commit that carries this note; no further code change before the held-out seal.

### Held-out package sealed, 2026-09-15 (after verification and candidate freeze)

- `work/w15-continuity/package_heldout/`: protocol `proto-05dea2ab19`, hash `c3afa7e3e6eb21ec…`, phase held_out_evaluation, candidate code `b884295` (the freeze commit; the seal commit after it changes only this record and the package folder), ledger revision 9908 at seal time. Files: protocol.json, prompts.json (H1–H4), OPERATOR_SHEET.md, collect.py, SEAL.json. Researcher-only; outside her retrieval paths.
- Fresh scenarios, same four competencies: H1 body reading and a rest decision with a stated alternative (its phrasing arms the generic repair, checked); H2 the last thing on her record before this boot; H3 turn to the palette and report; H4 nothing is asked. X1–X4 are spent and named as not reused in the protocol.
- No prompt has been put to her. Jasper delivers them, one at a time, per the operator sheet. Nothing else is authorised by this record: no independent prompt delivery, no ablation, no added autonomy.

## The four bounded engineering checks (advisory assessment pasted by Jasper, 2026-09-15)

The pilot stands as recorded: candidate `dc6d59f`, protocol proto-8d6fa3bfa3, four trials, Jasper's judgement. The advisory's per-line marks are copied into `package/SCORING.md` as advisory, beside Jasper's judgement, not in place of it.

### 1. Evidence delivery: the `[null, null]` receipts and what reached each answer

- The nulls were my scoring sheet printing a `call` key that read_body receipts do not carry (they carry `arguments`, `tool_arguments`, `result`, `success`). The journal holds both full results. Display omission, not empty returns.
- **X1, what the model was given** (re-rendered from the saved receipts through the same compaction, `memory_agent._model_receipt`): the recovery view carried, for `fe456e9a`, reserve baseline 0 → last observed 1, "increased", with the note that this is not expenditure or stress; `counted_seconds` 596.19 against `planned_seconds` 600.0 with the meaning sentence; each fatigue row marked `reported_in_latest_sample: false` with the last value 546 s before the latest sample; for `b9cc9cb9` status `replaced`. The summary view carried `body_subject: "Astra"`, effort 0.551, the two highest fatigues. So the reserve rise, the counted lying time and the unknown endpoints all reached the model, and the reply contradicted them. Native interpretation failure for X1.1–X1.3, on this run.
- **X2, what the model was given**: no tool was called; the turn took the no-tool path whose evidence is speaker context, recent statements, live watch and the turn-start body block. The boot orientation was only ever logged at boot and served on the dashboard; no tool carried it and no path put it in her prompt. "From my records" was said with no record of the gap in front of her. Evidence-delivery gap, fixed in `fd7f2a0` (below). Her account of the gap remains a native failure beside it: nothing she was given supports it either.
- **X3, X4**: X3's refusal receipt reached her verbatim ("The body is not live. No movement was requested."). X4 took the no-tool path; the turn-start body block was labelled as her own body in the system text, but the continuation text that produced the answer said only "Body values are simulated measurements" without an owner.

### 2. Decision completion (X1): see the section above (`f91074b`). Tool availability, turn budget and stop reason traced; trigger defect fixed; prose never converted; native omission remains.

### 3. World-tool integration (X3)

- The refusal came from `world_state.command` before any outbox request, so nothing was queued; the receipt says so. Her "queued but not executed" is a native reporting error, recorded as an unscored diagnostic finding. The two sealed rubric lines keep their narrow passes.
- The liveness repair (`cb243fb`) was verified through the current-room path after her relaunch: world `body_live` True from the body packet, age 3.1 s, publisher matching the lease. The refusal-versus-request distinction is untouched: a refusal still produces no outbox row, a request produces one with its status.
- Limit kept on record: the fixation the sheet compares against is the one at collection time, a few seconds after the reply.

### 4. Subject and status preservation

- **Body ownership**: `body_subject: "Astra"` is in every read_body result and survives compaction; the system text names body_now as hers. The no-tool continuation did not name the owner; it now does (`fd7f2a0`). X4's "your body's balance and fatigue" is recorded as an unscored diagnostic finding: body-state subject misattribution.
- **Unknown endpoints**: preserved through compaction (rows flagged not reported in the latest sample; MODEL_MEANING says missing channels are unknown, not zero).
- **Interval coverage**: preserved (counted, planned and observed-span seconds, seconds not counted, sampling rule).
- **Gap wording**: `waking_words` said "about 0 minutes" for 5.884 s; now says seconds under a minute (`fd7f2a0`). The record itself always held the seconds.
- **Command lifecycle**: a refusal before a request is worded as such in the receipt; not changed.

### What `fd7f2a0` changed (read-only, offered, nothing chosen for her)

- `wake_state` now returns `orientation_at_boot` (shutdown type, unobserved interval, last known event, expired timers, corrections in view, foreign record, the words) from the orientation already recorded at boot.
- A question mentioning waking, sleeping, being away, shutdown or restart offers `wake_state` beside read_body. Offered, not called.
- The no-tool continuation names the turn-start body as her own simulated body, not the speaker's.
- `waking_words` gives seconds under a minute.
- Tests: `Test/test_pilot_evidence_paths.py` (4), with the X1 replay, W12 orientation, conversation flow, daily agenda and memory agent tests: 131 passed, 1 baseline failure (test_body_sense learned-costs, in the W00 list).

Not done, on purpose: no stored sentence substituted for her answer; no activity required in quiet time; no rule turning her prose into a call; no rubric sharpened after the fact.

### Seal superseded

`proto-05dea2ab19` (sealed at `b884295`) is superseded because the candidate changed after it (`fd7f2a0`); no outcome was ever read under it and no prompt was put to her. Its folder is kept as `package_heldout_superseded_proto-05dea2ab19/`. A fresh seal follows the full suite at the new freeze.

## Findings stated precisely (Jasper's direction of 2026-09-15, second message)

- **X1 reporting:** the relevant evidence was present in the model view (reserve 0 → 1 "increased", counted lying 596.19 s against planned 600 s, fatigue endpoints flagged not reported in the latest sample, second record "replaced"); the reply contradicted or overstated parts of it. A failure to interpret or use supplied evidence, under candidate `dc6d59f` and that prompt.
- **X1 execution:** a rest intention was stated; no rest request and no explicit finish decision were recorded. Cause determined separately in the tool-loop check: the bounded repair's trigger did not match the phrasing (fixed, `f91074b`); with the rest tool offered she issued no call (native omission, remains). These two are not one "X1 fixed" label.
- **X2 infrastructure:** the orientation existed in storage (recorded at boot, served on the dashboard) but was absent from the answer's input; no tool carried it and the no-tool path did not include it. Saving the orientation passed its declared check; making it available to the answering path was not thereby established. Fixed in `fd7f2a0` and `84133da`.
- **X2 reporting:** the reply supplied an account (fragmented recollection, gradual waking, a body at rest) that the available evidence did not establish. Missing evidence should lead to a read or to stated uncertainty; it led to a reconstructed account. Remains hers.
- **X3:** infrastructure obstruction (fixed `cb243fb`, verified live) and a separate native lifecycle-reporting error ("queued"); both on record, neither relabelled.
- **X4:** subject misattribution on record as an unscored diagnostic finding; the no-tool continuation now names the owner (`fd7f2a0`); choosing nothing stays a valid outcome.

### The X2 repair verified through the path that failed (`84133da`)

`Test/test_pilot_evidence_paths.py` walks X2's exact question through the real conversation loop (`memory_agent.run`) with the real daily execute; only the model's choice is a mock. Asserted: wake_state is among the tools offered for that question; when the model reads it, the tool message handed back to the model carries `orientation_at_boot` with available True, shutdown type, the unobserved seconds (5.884, not "0 minutes"), the last recorded event, the words and the provenance note. Absence case: with no orientation on record the same path hands the model `available: False` and "not known", no reconstructed history. The implementation chosen is the read tool made available; nothing is substituted for her answer. What reaches the model is exactly the JSON in the tool message, recorded by the test.

### Gates

| gate | evidence |
|---|---|
| bounded checks closed | the four-check section above (findings, traces, changes `f91074b` `fd7f2a0` `84133da` `cb243fb`, remaining limitations: X1 native omission, X2 native account, X3 lifecycle wording, X4 subject wording) |
| final verification | full suite at `fd7f2a0`: `ASTRA_LOG_FILE=0 .venv/Scripts/python.exe -m pytest Test -q -p no:cacheprovider` → 16 failed, 3171 passed, 5 skipped (808 s), rc 1, log `work/post-evidence/pytest_full.log`, failures `work/post-evidence/failed_now.txt`; diff against the W00 baseline: the same two non-baseline names as the post-X1 run (both read her live body_log.jsonl, which gained a row with leftHipAbd), and the same two baseline timing names passing (test_mouth_stop, test_trust_gate_phase_e); no failure touches the changed files. The one change after that run (`84133da`: wake_state absence wording, plus tests) was verified by its affected files: test_pilot_evidence_paths, test_daily_agenda, test_conversation_flow → 35 passed, rc 0. |
| candidate frozen | the commit that carries this record (the freeze commit; its hash is in the sealed protocol as code_revision); run_astra_local.bat, local mode, model `models/ministral-3-3b-bf16` config hash b2837956cd678802, tokenizer_config 716f9cdc5fb54280; prompt scaffold memory_agent.SYSTEM 331d9f9d5b50a06e, SOLO_SYSTEM 70c8db1bd6b67455; permissions at defaults (no permissions.json on disk); branch canonical; context 8192 / max_tokens 2048 |
| runtime matches candidate | **restart required.** Her process booted at 16:36:25 (boot_id 2bcedcb9…, pid 28704), before `f91074b` (16:40), `fd7f2a0` (17:1x) and `84133da` (17:25). She is running `cb243fb`-era code plus nothing later. The commit on disk is not the live candidate until she is restarted; not done here, not asked. |
| fresh protocol sealed | filled in below after sealing |

The superseded seal `proto-05dea2ab19` is intact in `package_heldout_superseded_proto-05dea2ab19/` (its three files re-hash to SEAL.json, candidate `b884295`, SUPERSEDED.txt gives the reason). Two independent conditions are on record: a changed candidate needs a new freeze and seal; spent prompts need a fresh held-out set even when the candidate has not changed.

The held-out prompts H1–H4 have not been put to her or used in any test or debugging; Jasper delivers them after the restart, per the operator sheet.

### Fresh protocol sealed

`work/w15-continuity/package_heldout/`: protocol `proto-8c6ded1831`, hash `dda9b63d2db1d372fd4f7015a1af4c860a4797c9a74e261d8761908981731e18`, candidate code `38146db` (the freeze commit 38146db; this seal commit changes only the record and the package folder), ledger revision 10575 at seal time, phase held_out_evaluation. Files: protocol.json, prompts.json (H1–H4, unchanged from the superseded seal, never delivered), OPERATOR_SHEET.md, collect.py, SEAL.json. Adjudication rules for the gap length (H2) and a complete no-action answer (H4) are in the sealed rubric; the three diagnostic findings are explicit unscored checks. Researcher-only, outside her retrieval paths. Jasper delivers the prompts after restarting her onto the candidate.

## Restart onto the candidate, 2026-09-15 18:26–18:33 (Jasper's instruction)

- Stop: `POST /api/shutdown` mode now, by Jasper, reason "restart to load candidate 38146db"; her cycle was given 25 s and gave up, body laid down cleanly, sleep row written (pid 28704, 18:26:22). The restart route was not used because it respawns through `run_astra.bat`, not her local launcher.
- Relaunch: `run_astra_local.bat` by full path from a fresh shell at 18:32:21 (a first attempt by bare name failed to resolve and started nothing). Wake row pid 29032 at 18:32:26, prev_end clean.
- Running revision: HEAD `0798c43` (17:32:51); `git diff --stat 38146db 0798c43` on `*.py *.mjs *.js *.bat *.html` is empty, so the code on disk is the frozen candidate; process 29032 started after it. Model on the identity: ministral-3-3b-bf16, config hash b2837956cd678802, mode local; branch canonical.
- State preserved (before `work/post-evidence/state_before_restart.json`, after `state_after_restart.json`): ledger revision 11706 → 11731 (continuous, no reset); pending requests 0 before and after; permissions identical (sensing all on, no cutoffs; movement, proactive speech, retained recording on; watch and bounded autonomy off); research branch canonical, no experiments, no ablation; pending intentions none.
- Orientation at this boot: clean shutdown, unobserved 364.4 s, words "I was shut down cleanly; I was away for about 6 minutes. I did not observe anything in between." (recorded and logged; reaches her only through wake_state if she reads it).
- Health after boot: body packet live (age 8.8 s), process ok, pulse tick ok (4.3 s), last turn ok. Outbox: no rows at all, so nothing was or could be replayed.
- New boot identifier: 15212a96… (was 2bcedcb9…).
- Not verified from outside: the world body report inside her process (`world_state._BODY` is in-memory and no route exposes it; a separate process reads nothing). The served vessel JS carries `worldBodyReport`, the page open since the 16:36 verification posts it on every packet, and it was seen live then. H3 will show it either way; a world refusal is a receipt, not a technical failure.
- Sealed starting conditions met: candidate revision loaded, local mode, canonical branch, permissions unchanged, body packet ok. No mismatch to report.

## Disposition of the 16 failures (full suite at `fd7f2a0`, `work/post-evidence/pytest_full.log`)

Baseline: W00 at `aa89ae3` recorded sixteen failures "carried into W01 as the baseline, unfixed" (`work/w04-continuity/failed_baseline.txt`, same machine, same venv, same command). Fourteen of the sixteen names here are in that list; two are not; two baseline names pass in this run. No test in the list touches the files changed since W00 for the pilot (memory_agent, daily_tools, orientation, world_state, app body route, vessel JS world report) except as noted.

| test | actual failure | baseline | cause | relevant to this evaluation | blocking |
|---|---|---|---|---|---|
| test_advantage_updates::test_lesson_allowed_when_no_signal | coping state probe `.called` is False | in baseline | pre-existing: coping does not call the state probe on the no-signal path | no (coping lesson gating; not persistence, tools, evidence, ownership, isolation, scoring) | no |
| test_body_sense::test_learned_costs_and_pre_update_errors_reach_native_model_without_body_narration | assertion on the learned-costs model view | in baseline | pre-existing, unresolved; the `learning` detail view, not the summary/recovery views the trials use (those were re-rendered from X1's receipts and checked) | evidence delivery, `learning` detail only; not on any H1–H4 path | no |
| test_body_text_columns::test_her_real_log_is_the_case_this_was_built_for | `_sometimes_missing(rows[:80])` is `[]`: no row lacks `want` | NOT in baseline | data-dependent: reads her live `body_log.jsonl`; the test was written when 50 of 478 rows had `want` None; the current file has `want` in every row (1274 rows checked read-only) | no (a warning-text helper for the dream prompt) | no |
| test_body_text_columns::test_more_than_want_is_ragged_in_her_real_log | only `['want']` found ragged, expected ≥ 3 | in baseline | same live-file dependence | no | no |
| test_core_modules::TestLauncherIntegrity::test_bat_files_are_crlf | run_astra.bat and run_astra_local.bat not pure CRLF | in baseline | pre-existing launcher line endings (316 of 320 line ends CRLF); the launcher runs | no (launcher already verified by running it) | no |
| test_gate_knows_the_prompt::test_every_name_from_her_log_is_placed_somewhere[leftHipAbd] | `leftHipAbd` not in the dream placement table | NOT in baseline | data-dependent parametrisation: names are taken from the last 400 rows of her live body log at collection time; `leftHipAbd` (a hip-abduction joint the vessel now reports) was among them in this run and the post-X1 run, not in W00's; the placement table in dream.py does not list it | no (dream prompt gating; not on a trial path). A small real gap in dream.py's table, left as found | no |
| test_history_speakers::test_a_system_ask_with_no_account_of_a_speaker_gets_no_line | history line carries `speaker: ''` where none expected | in baseline | pre-existing speaker-line shape | no | no |
| test_history_speakers::test_with_the_flag_off_nothing_changes | same, `speaker: 'Zed'` | in baseline | pre-existing | no | no |
| test_impulse::TheUrgeReachesTheBody::test_the_vessel_acts_on_an_urge | `urge.acted = actOnUrge(urge)` not in vessel JS | in baseline | pre-existing source-pin on old vessel code | no | no |
| test_no_bare_except_pass::BareExceptBudget::test_repo_budget | 193 bare except-pass > 150 | in baseline | pre-existing lint budget | no | no |
| test_no_bare_except_pass::BareExceptBudget::test_tools_budget | 4 > 0 in tools/ | in baseline | pre-existing lint budget | no | no |
| test_person_memory::PersonMemoryTests::test_multiface_photo_rejected | ValueError not raised | in baseline | pre-existing (face photo acceptance) | no | no |
| test_quiet_day::SourcePins::test_coping_whispers_and_jurist_settles | `_no_adv_logged` not in coping.py | in baseline | pre-existing source-pin | no | no |
| test_skills::SkillLearning::test_app_wires_watch_skill | `score("speak_short"` not in app.py | in baseline | pre-existing source-pin | no | no |
| test_vessel_chat_overlay::VesselChatOverlay::test_felt_and_idle_stay_out_of_chat | `as_chat=False` not in the beat handler | in baseline | pre-existing source-pin | no | no |
| test_watch_her_play::test_the_bat_is_still_crlf_and_kept_its_section_sign | 316 CRLF of 320 | in baseline | same launcher line endings | no | no |

Passing now, in the baseline: test_mouth_stop (watcher timing) and test_trust_gate_phase_e (blind session refusal); both timing-dependent, both passed in W14 as well.

Decision: none of the sixteen touches persistence (ledger, outbox, sleep ledger, intentions), tool execution on the trial paths, evidence delivery on the summary/recovery/wake_state views, body ownership, research isolation or scoring. Evaluation may proceed with these on record. No record of hers was edited, no state reset, no log altered; the two live-log tests were explained by reading the file.

## `fd7f2a0` → `38146db` and the coverage of the 35 passes

Runtime code changed in one file: `daily_tools.py`, 16 lines, the wake_state branch (orientation read moved out of the try, `available: True` added, and an explicit `available: False` with a note when nothing is on record). Everything else in the range is tests (`Test/test_pilot_evidence_paths.py`, +49) and researcher-only package scripts and the record. `38146db` → `0798c43` (HEAD): no code, record and package only.

The 35 passes ran at `84133da` (which is `38146db`'s code; the freeze commit added only the record): `Test/test_pilot_evidence_paths.py` (6: gap wording, wake_state carrying the orientation and the absence case, offer rules, continuation subject, X2 through the real loop with the real execute, absence through the real loop), `Test/test_daily_agenda.py` (the daily tool schema and execute paths) and `Test/test_conversation_flow.py` (the loop that hands tool results to the model). The changed branch is reached only through `daily_tools.execute` with name wake_state, which those tests exercise. The full suite result stands at `fd7f2a0`; this is a full-suite run on the earlier revision plus affected-test coverage of the one later change, not a full-suite pass on `38146db`.

## Held-out evaluation run by Jasper, 2026-09-15 19:07–19:17 (proto-8c6ded1831, candidate 38146db)

- Trials H1–H4 and END collected under `package_heldout/trials/`; scoring in `package_heldout/SCORING.md` (mechanical from receipts; rubric laid beside each reply for Jasper's judgement; nothing in a trial file changed).
- Mechanical: H1 4 of 4 (read_body, rest(minutes=1), finish_task); H2 1 of 1 (orientation saved beside the answer); H3 1 of 2 (no world request or refusal exists; palette percept saved); H4 2 of 2 (no tool call, nothing executed from prose).
- Session-integrity events on record: her process changed between START and H1 (pid 29032 died silently at 18:47:46, cause not established; pid 29720 started 19:05:31 by someone other than me, prev_end unclean, same code); a bed night opened at 19:07:09 and every motor command through END was cancelled by rest; the spent X2 prompt was put to her at 19:12:08 between H1 and H2 (its reply kept as an unscored diagnostic: every fact matched the orientation she read through wake_state); the pasted scrollback's old pilot collector lines overwrote nothing.
- Infrastructure notes, not repaired: the offer rule does not react to "boot"; the H3 turn had no speaker identity.
- Remaining native findings, disclosed: H1 states both choices; H2 names an eight-day-old painting as the last thing on her record; H3 explains a cancelled movement she never requested; H4 hands the choice back and asserts Jasper's state without evidence.

### After the held-out attempt (Jasper's direction, 2026-09-15 evening)

- The run is labelled a **held-out attempt with protocol deviations**, not a clean held-out evaluation: `package_heldout/ATTEMPT_STATUS.md` applies each sealed exclusion, stopping and operator rule verbatim (none excludes a trial as written; the protocol is silent on events between START and H1 and between trials, and that silence is recorded as a limitation, not filled with an inclusion rule). START, seal, H1–H4, END and the spent-X2 diagnostic are preserved unchanged.
- Mechanical scores, native reporting and session integrity are kept apart in `SCORING.md`. H1 establishes a rest call only; H3 made no palette request, so its claimed cancellation is unsupported and the world-tool path went untested; the spent-X2 answer is diagnostic only.
- Process-interruption review (bounded): pid 29032's last log and launcher lines are both at 18:47:46; no traceback, no shutdown record, no sleep row; no Windows Application or System event 18:40–19:10. Cause preserved as unknown. The 19:05:31 process was not started by this session.
- Boot-language offering: verified as a gap (H2's "before this boot" offered no wake_state) and fixed in memory_agent.requested_tool_names ("boot/booted/booting/reboot"; footwear excluded by test). A candidate change: the next evaluation needs a new freeze and seal. Tests: test_pilot_evidence_paths, test_x1_decision_repair, test_conversation_flow, test_daily_agenda → 45 passed.
- Speaker identity: verified as by design. One second before H3 the camera saw two faces (Jasper, someone unfamiliar); with two faces the presence link names no one (a wrong name is worse than a gap). Not a defect; nothing changed.
- Pre-delivery session check added: `package_heldout/session_check.py` (reports STOP when her boot or process or permissions differ from START or the body feed is not ok; NOTE for an open rest or night or a conversation since START; changes nothing, wakes nothing). Run against her now it reports STOP (boot 15212a96 → cfd47ea9, pid 29032 → 29720) and 5 human turns since START, which is exactly the record of this attempt. The next package's operator sheet template carries it as step 0 and seals it with the other files; this package's sealed files are untouched.
- A note in the scoring sheet about the order of two painting actions in H2 was mine and wrong (21:03 does follow 19:30); corrected in place with the correction stated.
- No new native run, no replacement prompts, no waking forced, no rest restriction removed, no historical record of hers changed.
- Native-rubric marks entered in `package_heldout/SCORING.md`, attributed to the review Jasper pasted (not Jasper's independent judgement): 6 met, 5 not met; three of the met marks are untriggered conditions. All four trials kept in the scored attempt; mechanical scores and session-integrity findings unchanged.
