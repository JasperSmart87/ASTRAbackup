# Staged final-command recovery

This directory is a staged package. It does not modify Astra's root tree, does not
start or stop her, and does not train or change a model. The integration patch
is syntax-checked against the uploaded `dream.py` bytes and is not applied here.

The authoritative source is the Windows working tree captured on 8 Nov 2026
(sha256 list in `vendor/HASHES.json`). This GitHub checkout is older. Its
`dream.py` is `35d597bd7a82324f97e13dd10f542f5209c26bb9f0b3b226cd3fe81cc712059a`
(487962 bytes). The uploaded file is
`117664a5752cf33b0aeecfd9eae917b5df259f88a3d74c16ee944d32eaf5a471`
(589762 bytes). Do not copy the uploaded sources over the repository root, and
do not treat this checkout as the live tree.

No historical parity is claimed. The logs that exist stored final commands, not
the raw architect answers, so a replay cannot be checked against those cycles.

Windows and GPU integration were not run.

## What the resolver is

Dream recovers a command in two places, and the adaptation gates sit between them.

1. `dream.py` 10198–10333. Parse the thought frame, let a native tool call
   override the prose command, take the last legal command, read a JSON command
   before bare-verb lift when `ASTRA_JSON_CMD_SHAPES` is on, lift a bare verb,
   read JSON again, convert a `{"name","code"}` experiment, then call
   `_actor_select_command`. If nothing usable remains, the cycle returns. A tool
   refusal or a parse failure would save project state and append the journal.
   Those writes are returned as an `EarlyExit` and are not performed here.
2. After the gates, `dream.py` 10622–10649. If `ASTRA_EXP_NAME_ONLY_OWN_CODE`
   is exactly `1`, attach the same-named candidate's code, then preflight,
   including the second pass when preflight rewrites the command.

`recover_final_command` is step 1. `preflight_recovered_command` is step 2.
`resolve_final_command` runs them back to back for offline replay only. The live
cycle must keep the gates between the two calls. Replay does not run those
gates, does not make a second model call, and does not dispatch.

The prescribed one-shot signature
`resolve_final_command(raw, *, workspace, history, flags, log) -> (command, notes)`
does not match the code:

* Tool calls are a second input. A native call replaces the prose command.
* The actor reads `brain.artificer.workspace`, `brain.state.load_project()`
  history, the critic, and `random.gauss`. Those are not the cycle `workspace`
  or the cycle `history` passed to preflight. A test where the artificer
  workspace is missing `notes.txt` and the cycle workspace has it drops a
  phantom `PATCH` even though cycle preflight could read the file.
* `exp_true_facts.note_candidates` runs inside `_actor_select_command` when
  `ASTRA_EXP_TRUE_FACTS` is exactly `1`. It stores names on that module. The
  resolver does not skip the method to look pure.
* Early exits carry the history line, journal text, and return string the
  caller still has to write. The resolver does not call `save_project` or
  `append_journal`.

Leaf parsers are the original modules, injected. Tests load them from
`vendor/exact_src` by path. `log.py` is not vendored and is not imported;
importing it opens a log file. Its authoritative hash is recorded in
`vendor/HASHES.json`.

`flags`, when passed, are applied for the call and the previous environment is
restored. The live patch passes `flags=None`, so the process environment stays
the source of truth, as it is today. Keys read at `command_model` import
(`ASTRA_TIMELINE_NOTEBOOK`, `ASTRA_TIMELINE_ASK`, `ASTRA_OPEN_TOOLS`,
`ASTRA_SELF_JUDGMENT`, `ASTRA_SELF_MODEL`) do not change `KNOWN_VERBS` until a
fresh interpreter imports the module. `ensure_vendored` sets those keys before
that import. If this process already imported `command_model` under different
values, replay raises instead of treating the new flag as if it had taken
effect. See `astra_recovery/switches.py`.

## Switches

| Switch | Default | Effect |
|---|---|---|
| `ASTRA_RESOLVE_FINAL_COMMAND` | unset, not `1` | `1` calls the shared resolver. Anything else keeps the inline recovery. |
| `ASTRA_CAPTURE_RAW_ANSWERS` | unset, not `1` | `1` appends a replayable raw-answer record. Also requires `ASTRA_RAW_ANSWER_PATH`. No default path is chosen. |

Import failure of the package, with the resolve switch on, logs a warning and
keeps the inline path. Other exceptions are not swallowed into that fallback.

## Replay

```text
python tools/replay_architect.py \
  --prompt-record one.json \
  --system-prompts system_prompts.jsonl \
  --switches snapshots/jaspie-observed-2026-11-08.json \
  --server http://127.0.0.1:PORT/v1/chat/completions \
  --workspace /path/to/readonly-snapshot \
  --out /path/to/result.json \
  --scratch /path/to/scratch
```

`--switches` is required. It is a versioned allowlist: every recovery switch is
either an explicit string or `null` (unset). The shell is not treated as the
historical process. If an allowlisted variable in this process differs from
the snapshot, replay stops and names the keys. `--replace-inherited-switches`
applies the snapshot anyway and records that it did; an import-time mismatch
with an already-imported `command_model` still stops, because `KNOWN_VERBS`
cannot be rebuilt. The result stores the snapshot name, the raw values, the
enabled/default reading, and `effective_sha256`.

The record must contain the full prompt and the system text (inline, or a hash
that selects text from the local jsonl file). A hash alone is refused. `server`,
`url`, and `endpoint` fields inside the record are ignored. The POST goes only
to the URL on the command line, and only when its host is `127.0.0.1`,
`localhost`, or `::1`, with no userinfo, query, or redirect. `--api completion`
sends llama.cpp's `n_predict` body instead of the chat body. The chat body is
what this checkout's `llm.py` client sends; that file was not in the uploaded
bundle, so the wire shape is selectable and was not confirmed on the live host.

`ASTRA_LOG_FILE` is set to `scratch/replay-astra.log` before the run. `--scratch`
and `--out` are refused when they sit inside the workspace snapshot, and that
directory is not created. The tool does not import `log.py`. It hashes the
workspace files and directories before and after and exits non-zero if either
changed. It does not start a server and does not execute the recovered command.

`--line N` reads the Nth non-empty JSONL row. That row is parsed before the
single-record check, so a multi-record file does not fall through with `data`
unassigned.

Replay binds the original `_actor_select_command` to an instance with no critic
and an empty project history. `actor_critic` in the result is `absent`. A critic
substitution is not replayed unless a later caller injects one. Record the live
flag values on the host before any real replay; they were not in `run_astra.bat`.

## Phased installation (not done)

1. On the host, hash `dream.py`. Stop if it is not
   `117664a5752cf33b0aeecfd9eae917b5df259f88a3d74c16ee944d32eaf5a471`.
2. Put `staging/command_recovery` on `PYTHONPATH` (the directory that contains
   `astra_recovery/`). Do not copy these modules over the root `*.py` files.
3. Syntax-check only:

   ```text
   python integrate/apply_staged_dream_patch.py --dream C:\Astra\ASTRA-main\dream.py
   ```

   That reads the file and compiles a copy in a temp directory. It does not
   write next to the input. `--write-copy SOMEWHERE-ELSE\dream.py` writes a new
   file and refuses to overwrite the input. `--write-diff` writes a unified
   diff; applying that diff with a generic patch tool skips the hash guard.
   Use the script.
4. Read the copy. The legacy branch is the previous lines, indented. The new
   branch calls `recover_final_command` and, later, `preflight_recovered_command`.
5. Only with a separate approval: install the copy and the package. Leave both
   switches unset. The next cycles run the inline recovery. Two extra
   environment reads are the only added work while the switches are off.
6. Record the live values of the flags in `astra_recovery/flags.py` before
   enabling anything.
7. `ASTRA_RESOLVE_FINAL_COMMAND=1` uses the shared resolver on the next cycle.
   `ASTRA_CAPTURE_RAW_ANSWERS=1` together with an explicit
   `ASTRA_RAW_ANSWER_PATH` stores the fitted user text that was sent, the tool
   schemas when the call was a native tool call, the pre-fit step prompt, the
   system text, and the raw answer. Replay resends the fitted prompt and those
   schemas. The hash fields are labels. The text is what replay needs.

## Rollback

Set `ASTRA_RESOLVE_FINAL_COMMAND` to `0` or unset it. The next cycle uses the
inline recovery without removing the patch. Set `ASTRA_CAPTURE_RAW_ANSWERS` to
anything other than `1` to stop capture. To remove the patch, restore `dream.py`
bytes whose sha256 is the preimage above. This package does not do that restore.

## Tests

From `staging/command_recovery`, including when the shell already contains `ASTRA_*` variables:

```text
PYTHONDONTWRITEBYTECODE=1 python -m pytest tests
PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -s tests
```

On this machine both report 32 tests. Pytest also reports 51 subtests. With
`ASTRA_SELF_MODEL`, `ASTRA_EXP_NAME_ONLY_OWN_CODE`, `ASTRA_EXP_TRUE_FACTS`, and
`ASTRA_RECORD_PARSE_SOFT` inherited, pytest-subtests used to print
`7 failed, 21 passed, 49 subtests passed`. That is 5 failed test functions
plus 2 failed subtests counted again, and 49 of the 51 subtests. It is not 28
tests. The isolated suite now passes under that same pollution. See `RESULTS.md`.

The differential tests exec the verbatim dream slices (10198–10333 and
10622–10649) and `_actor_select_command` (2614–2950) from the uploaded file,
with the vendored modules and stubs for imports that are not in the bundle or
that write logs. They are not a second copy of the new orchestration. A second
fresh interpreter runs the same comparison under
`snapshots/jaspie-observed-2026-11-08.json`. See `COVERAGE.md`.

## Windows recheck

Do not set `ASTRA_RESOLVE_FINAL_COMMAND` or `ASTRA_CAPTURE_RAW_ANSWERS`. Leave
the rest of the user environment as it is.

```text
cd staging\command_recovery
set PYTHONDONTWRITEBYTECODE=1
python -m pytest tests
python -m unittest discover -s tests
```

Expect 32 tests passed. Pytest with pytest-subtests also reports 51 subtests
passed. That must hold with the inherited `ASTRA_*` variables still set.
Confirm the archive sha256 printed with this package. Do not apply the dream
patch and do not start a model.

## Layout

```text
astra_recovery/          resolver, replay, capture, exact-source loader
vendor/exact_src/        authoritative bytes used by the tests
vendor/HASHES.json       those hashes, plus log.py which is not copied
integrate/               hash-guarded patch builder and unified diff
snapshots/               code-defaults and jaspie-observed-2026-11-08
tools/replay_architect.py
tests/
```
