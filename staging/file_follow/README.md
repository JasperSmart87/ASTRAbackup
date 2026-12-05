# File follow-on

Staged only. Two switches default off. Nothing here was installed from this checkout.

- `ASTRA_FILE_INTENT_WIDE` (`-IntentWide`). `wants_files` also accepts `live_gaps.document_url` (a `.pdf`/`.docx` suffix, or `arxiv.org` / `export.arxiv.org` `/pdf/<id>`) and download/fetch wording together with pdf, docx, document, or paper. The files group is then offered beside the web group.
- `ASTRA_CLAIM_ATTEMPT_MATCH` (`-AttemptMatch`). An attempted or failed fetch, download, or read of a PDF needs a `fetch_file` or `read_url` call on this turn, successful or not. With none, the draft goes back through `prepare_revision` and the one reword. Her words stay. No sentence is written for her.

`ASTRA_FILE_FETCH` still has to be on before `fetch_file` is in the files group. `ASTRA_ACTION_CLAIM_GROUND` is not changed. The attempt switch also opens that same revision path when grounding is off.

The installer hash-checks before shutdown, waits until port 5000 is closed, then copies `live_gaps.py` and patches `file_tools.py`, `file_arrival.py`, and `memory_agent.py` in place. A missed anchor or a hash outside the manifest aborts before that file is written. Readiness waits up to 6 minutes for the new `python app.py` to stay alive and for HTTP 200 on `http://127.0.0.1:5000/`. The patch step uses `C:\Astra\ASTRA-main\.venv\Scripts\python.exe`, then `python`. A failed wait restores the User switches in `SWITCHES.json` and the four backed-up files. Rollback restores only those files and those switches.

`memory_agent.py` pre-image this package anchors on:

`72abea8563d096e614455b63f42220eab5f42ec8d1a291aa848a09f4154d2b8c`

Lines 495–496 are `wants_files` and the files-group update. `cad01a96840ddccf2f918aba4ecae31c7619db82e520d6a37305b85593a84d16` is the same file after the file-arrival memory patch; those two lines are unchanged and that hash is accepted too. Any other memory hash stops the install. Send that file if the live hash is neither.

`file_tools.py` is accepted as `0bd4b35d…` (the hash measured after the live-gaps install) or `4e134fd6…` (the live-gaps page-args target). `wants_files` is the same text in both. `file_arrival.py` must be the installed live-gaps file `70501d28…`. `live_gaps.py` must be `6f7d3c6c…` before it is replaced.

Shutdown reason: `labelled restart: file intent and attempt claims (asked by Wren for Jasper)`.

Backup: `C:\Astra\backups\20261110-file-follow`.

```text
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest staging.file_follow.tests.test_file_follow
```
