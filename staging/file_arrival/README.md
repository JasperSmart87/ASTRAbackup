# File arrival, one read route, and action-claim grounding (staged, not installed)

Jasper approved tracing and staging (t1323u, dashboard follow-up t1324u).
Nothing here was copied onto the live tree, and the installer was not run.

The 07:39 dashboard upload had already saved. She had no file-arrival percept, and
`read_workspace_file` still looked at the project scratch. The 07:22 Discord reply
said she had read a file with no read receipt. This package is those three
general capabilities. It does not write a sentence for her.

## Switches (default off)

Unset, or any value other than exactly `1`, is off. The four file-read switches
are not changed.

| Switch | When it is exactly `1` |
| --- | --- |
| `ASTRA_FILE_ARRIVAL_EVENT` | A save (Discord, dashboard, `fetch_file`, drop) is an unread percept: who, name, type, size, path. It is not their message. A caption stays their words. `/api/file_upload` logs accept and reject (outcome, size, type, path or reason; no file bytes). The File button says Saved or Failed. |
| `ASTRA_FILE_READ_ROUTE` | `read_workspace_file` / `list_workspace_files` can also reach the inbox. A bare name must match one inbox file. `inbox/` paths use `file_tools.resolve_path`. pdf, docx, html, and images go to `read_document`. Text is a bounded window inside that containment. A real read clears unread and records coverage. |
| `ASTRA_ACTION_CLAIM_GROUND` | After tool rounds, a first-person completed claim (read, checked, saved, sent, looked, ran) is compared with this turn's receipts. One unsupported claim gets one revision on the existing receipt finalizer. She rewords, or one read may run first if a read tool is on and a file is unread. No second pass. No canned replacement. |

## What was not edited

Learning-progress files were not touched (`timeline.py`, `learning_progress.py`,
`self_probe.py`, and the others named in the spec).

`project_tools.py` `8221c62130103090f661e3ade37dd0e85deec480bcc084d429ec74e2405b32c5`
was not in this checkout. It is not modified. The route wraps `daily['execute']`
after `project_tools.extend_daily`, so project-scratch paths still go there.
The installer only checks that hash.

## Install (not done)

`install_fa.ps1` checks every pre-image hash, copies the payload to
`C:\Astra\backups\20261110-file-arrival`, verifies the new hashes, then posts
`/api/shutdown` with reason `labelled restart: file-arrival install` and starts
`run_astra.bat` in a fresh console. On failure it restores the backup and starts
her again. The script relaunches itself from `%ProgramData%\fa-20261110`, a path
with no `astra` in it, so the shutdown does not kill the installer. It does not
set the three switches.

`ROLLBACK_fa.ps1` restores that backup, clears only the three new switches, and
relaunches the same way with reason `labelled restart: file-arrival rollback`.

## Tests

```text
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest staging.file_arrival.tests.test_file_arrival
```

They cover a Discord file-only save whose fact is not inbound speech, one
unsupported "I have read" revision and an honest "I have not", a supported claim
left as it is, a dashboard `.txt` by bare name and by `inbox/` path, a foreign
Origin left unsaved, path escape, and the previous file-read tests with every
new switch off.
