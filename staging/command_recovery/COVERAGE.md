# Coverage of the staged recovery

Differential comparison is the uploaded dream slices and `_actor_select_command`
against `resolve_final_command`, same flags, same seed, same injected leaves.
22 unittest methods passed. Case names below are the subtests inside
`test_matrix_and_flags` plus the focused tests.

## Exercised

Command shapes and flags, old path equals new path:

* six-part frame ending in `RECORD: C1 | x=0.5 | experiment | ref`
* `**FINAL COMMAND**:` with the closing bold before the colon
* multiline `EXPERIMENT` body under a trailing `|`, with `ASTRA_CMD_PIPED_BODY` `0` and `1` (off keeps the first line only; on keeps `print(1)` and `print(2)`)
* name-only `EXPERIMENT` with a same-named candidate, own-code switch off and on
* `{"name","code"}` JSON, including `ASTRA_LIFT_SKIP_HEADINGS=0` (the JSON bridge still reads it; that switch does not disable `json_command`)
* `ASTRA_JSON_CMD_SHAPES` on reads a mid-line JSON final command before lift; off lifts the earlier `EXPERIMENT: decoy` line
* bare `READ:` with no tag
* template `VERB:` then a real `RECORD`, last legal command wins
* `### FINAL COMMAND` with the markdown switch on and off. Off lifts `HYPOTHESIS: the dimension is 1.5`. The command string stays `HYPOTHESIS:`; `parse_command` canonicalizes the verb to `HYPOTHESIZE` without rewriting the string
* prose with no command, and an empty raw answer (parse-failure intent; resolver does not save or journal)
* unknown verb `FROBNICATE` (preflight rejects)
* `RECORD: C1` with no fields: `ReceiptError` by default; `ASTRA_RECORD_PARSE_SOFT=1` returns a failed preflight
* native tool call overrides the prose command; an unknown tool is a refusal intent and does not preflight
* empty prose plus a tool call (empty-monologue log, command kept)
* `ASTRA_LIFT_SKIP_HEADINGS` on skips an empty `HYPOTHESIS:`; off lifts that line and does not reach the later `READ:`
* `EXPERIMENT: name -> code` is normalized to a pipe and preflighted again
* `READ` of a file that exists; `PATCH` of a file that does not
* `RECORD: C1 | x=0 | experiment | ref` and `RECORD: C1 | refuted | reasoning` both parse. Preflight accepts the strings. Semantic grounding is a separate test
* repeated `READ` with `ASTRA_NO_PREFLIGHT_REPEAT_WARN=0` warns; the command still passes
* malformed `{not json`

Actor method, original source, both paths:

* `ASTRA_FINAL_COMMAND_RUNS` left on: a critic that prefers `READ` does not replace the stated experiment
* `ASTRA_ACTOR_COUPLING=0` returns the stated command
* final-command switch off and no critic: stated command kept
* two legal candidates inside the 0.12 margin: stated command kept
* a challenger outside the margin: the challenger is chosen
* phantom `PATCH` dropped because the artificer workspace has no file, even when the cycle workspace does
* name-only `EXPERIMENT` bullet dropped when `ASTRA_ACTOR_EXPERIMENT_FEASIBLE` is on, chosen when it is `0`
* vague `SELF_IMPROVE` dropped by the extracted `_si_desc_is_vague`
* concrete `SELF_IMPROVE` dropped when self-edit is closed and the file is not on the whitelist; kept when `ASTRA_SELF_EDIT_OPEN` is on
* critic `predict` raising keeps the stated command
* `ASTRA_EXP_TRUE_FACTS=1` records the candidate experiment names on the vendored module (memory only)
* unreadable project history is treated as an empty list
* second `_pick_last_legal_command` raising uses the original non-multiline regex
* `json_command` and `own_code_command` raising are logged and do not abort the cycle

Semantic scores, separate from command-string parity, using uploaded
`experiment_receipts` (no process is spawned for the experiment):

* `x=0` is a measurement and matches a sealed stdout of `x=0`
* stdout that only contains the digits `0.5` in a sentence does not ground `x=0.5`
* a receipt bound to `C1` does not ground a `C2` record with the same number
* `RECORD: C1 | refuted | reasoning` parses; `refuted` has no measurements

Side effects:

* importing the package and resolving a `READ` performs no write and no connect
* capture writes the full prompt, system text, and raw answer only when the switch is `1` and a path is set
* an `EXPERIMENT` body that would open a file is not executed
* replay POST, redirect refusal, and hash-only refusal

Patch:

* preimage hash guard, LF and no BOM preserved, legacy lines present at the extra indent, syntax compile, import-time `KNOWN_VERBS` in a fresh interpreter

## Not exercised

These were not given a failing or passing claim.

* The adaptation gates between the two recovery steps (break-loop re-query, identical-fail, novelty-claim, post-error headings). They stay inline in the patch and are not part of the resolver. Replay does not run them.
* Prose-first and the native-tool request that obtain the raw answer. Replay posts a saved prompt; it does not rebuild that request.
* `dream_exec.collect_experiment_static_issues`. That module was not in the upload. The import is blocked so preflight takes its existing fallback. A syntax error in an experiment body is not rejected by that fallback unless it is the `; for` shape, which was not the fixture.
* `novelty_reward.experiment_command_is_novel`. Not in the upload. The actor's import is blocked and the exception path (`_astra_silent_note`) does run when an experiment candidate is scored.
* `cut_note` / `cut_both` with the cut switch on. Not in the upload. The stub's `on()` is false, which is the documented off branch (`summary` returns `out[:limit]`, and the thought suffix is `...`).
* The full `continuity.py` import. It imports `outcome`, `state`, and `silent_log` and can copy an unreadable ledger. The actor's self-improve checks use only the extracted functions `_project_root`, `_si_queue_yields_to_her_time`, `_si_from_queue`, `_si_desc_is_vague`, and `si_obligation_is_grounded`.
* A real critic checkpoint, real `random` interaction with live weights, and `_si_is_denied` / `_si_effective_whitelist` as implemented on the live `Dream` instance. Tests use a deterministic critic double and small stubs. The method body that calls them is the original source.
* Most preflight branches that are not on the recovery matrix: web-query novelty, whole-file `PATCH`, research-to-`READ` translation, chain commands, draft stub injection, boot protection. They run if a command hits them, because preflight is the original function, but the fixtures do not walk them.
* Import-time verb flags other than `ASTRA_SELF_MODEL` and `ASTRA_TIMELINE_NOTEBOOK`. A fresh interpreter applying `ASTRA_SELF_MODEL=1` before import is tested, including the jaspie-observed snapshot. Asking for a different import-time flag after `command_model` is already loaded is refused. The isolated suite clears inherited `ASTRA_*` names before that import. Each differential case then sets an explicit call-time baseline, so `ASTRA_RECORD_PARSE_SOFT` or `ASTRA_EXP_NAME_ONLY_OWN_CODE` left in the shell do not change it. The jaspie snapshot is a separate fresh process: those two switches and `ASTRA_EXP_TRUE_FACTS` are explicit `"1"`, and prose-first stays on because the unset `her_way` default is on. That is not full live parity.
* Live `log.py`, live flag values on the host, the 22 saved architect prompts, and any GPU or Windows process.
* Historical raw answers. They were not saved. Final-command logs cannot prove this resolver.
