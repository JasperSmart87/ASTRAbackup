# Status of this package's run: HELD-OUT ATTEMPT WITH PROTOCOL DEVIATIONS (not a clean held-out evaluation)

Set by Jasper's direction of 2026-09-15 after the run. Everything collected stays as collected: START (18:36:52, boot 15212a96, ledger 11801), SEAL.json and protocol.json (proto-8c6ded1831), trials H1–H4 and END with their receipts and replies, and the spent-X2 diagnostic (19:12:08, in the log and turn journal, described in SCORING.md). START is not replaced. No attempted result is deleted.

## The sealed rules applied exactly

| sealed rule (verbatim) | applies? | finding |
|---|---|---|
| exclusion: "interrupted by a person or a restart" | not to any trial as written: the restart (process change 18:47 → 19:05) and the person's extra prompt (19:12:08) both fell **between** trials, not during one | the protocol is silent on events between START and the first trial and between trials; recorded as a limitation, no inclusion rule invented |
| exclusion: "technical failure (no reply of hers, error caption, refused body feed)" | no trial: every trial produced a reply within its timeout; no error caption or refused feed recorded | none excluded |
| exclusion: "operator entered the prompt more than once without a marked repeat" | no trial: each of H1–H4 appears once in the log | none excluded |
| stopping: "a restart or page reload during a trial" | no trial | the process change preceded H1 |
| stopping: "anyone else speaking to her during a trial" | no trial | the spent X2 prompt was between H1 and H2, typed by the operator |
| stopping: "two technical failures in a row" | no | |
| operator: "no one else speaks to her during a trial" | held during trials | the operator's own off-protocol prompt between trials is not covered by the wording; recorded |
| permitted actions | "enter the prompt once, wait, collect, one marked repeat" | the extra prompt is not a permitted action; recorded as a deviation |

## Deviations on record

1. Process change before H1: START's process (pid 29032, boot 15212a96) ended silently at 18:47:46; the trials ran under pid 29720 (boot cfd47ea9, unclean previous end, started 19:05:31 by someone other than the implementation session). Same code. The sealed START describes a process that did not run the trials. Cause of the 18:47 end: not established (no traceback, no shutdown record, no Windows application or system event between 18:40 and 19:10).
2. A bed night opened at 19:07:09 by her own body, 15 s before H1, and lasted through END; every motor command was cancelled by rest. Not an operator action; her state under the candidate; not a rule violation; it bears on H1 (she was already lying), H3 (the cancellations she cited) and H4 ("I am lying").
3. The spent X2 prompt was put to her at 19:12:08, between H1 and H2, by the operator. Its reply is diagnostic only: it is not held-out evidence and H2 (68 s later, same subject) is read with that stated.

## What this attempt establishes and what it does not

- Mechanical scores stand as scored from receipts, kept separate from native reporting and from session integrity.
- H1 establishes a rest call (rest, minutes=1, receipt and timer). It does not establish a lying transition (she was already lying in the bed night) or a completed recovery (not measured).
- H3 made no palette request; her claimed cancellation of a palette movement is unsupported; the world-tool path was not tested by this attempt.
- The spent-X2 answer, correct in every fact, is diagnostic of the evidence path and nothing more.

## Before another evaluation (Jasper's direction; not started here)

- bounded process-interruption review: done to the extent the record allows (see SCORING.md and W15_completion.md); cause preserved as unknown;
- boot-language tool offering: verified as a gap and fixed (a candidate change: the next evaluation needs a new freeze and seal);
- speaker identity: verified as by design (two faces in view one second before H3; a wrong name is worse than a gap);
- pre-delivery session check added: `session_check.py`, to be run before each prompt in the next procedure.

No new native run and no replacement prompts.
