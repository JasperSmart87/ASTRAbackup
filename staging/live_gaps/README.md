# Live gaps from 10 Nov (staged, not installed)

Three failures from the live tests, each behind a switch that defaults off.
Nothing here writes a sentence for her. The installer was not run.

## Switches

| Switch | Default | When it is exactly `1` |
| --- | --- | --- |
| `ASTRA_FILE_PAGE_ARGS` | off | `start` or `chars` is the window start. The result says `next_start`, `remaining`, and `eof`. `inbox/<file>` finds that file under `inbox/YYYYMMDD/`. |
| `ASTRA_CLAIM_RECEIPT_MATCH` | off | "fetched/read the PDF" needs a `fetch_file` receipt for a pdf. "remaining portion" needs a coverage offset past 0. A `read_url` receipt does not count as a fetch. |
| `ASTRA_FILE_URL_FETCH` | off | `read_url` on `unsupported_content` for a pdf or docx calls `fetch_file`, then `read_document` when `ASTRA_FILE_READ` is on. `ASTRA_FILE_FETCH` must also be on. |
| `ASTRA_FILE_RESEARCH_FETCH` | off | A SEARCH or RESEARCH command whose text is a document URL uses that same fetch. `ASTRA_FILE_FETCH` must also be on. |
| `ASTRA_CLAIM_CRITERION_DEVIATE` | off | New. "deviate by less than X from Y" is one `abs_delta_lt` relation, including "from its theoretical value (~1.59)". A `drift_from_X` measurement is the delta, not a raw value. The research prompt gains a fact line and does not rewrite the claim. A supported measurement ticks the first open VERIFY step, and the RECORD result gains a `SUCCESS: VERIFIED` line. `ASTRA_CLAIM_CRITERION` is already on live and is not changed. |

`research_loop.auto_cite` also calls the document fetch when `ASTRA_FILE_RESEARCH_FETCH` is on, so a document URL is not only handled in dream's SEARCH and RESEARCH commands. `auto_cite` still records hits that are already in the result text.

## Pre-image risk

- `file_arrival.py` `bae41d39…` and `file_tools.py` `0bd4b35d…` match the files named in the findings.
- `dream_exec.py` `893909ff…` and `daily_tools.py` `c4b3cec6…` are the post file-read copies. The older files at the repository root are not these bytes. `daily_tools.py` is checked and not overwritten.
- `url_tools.py` `5351dfbbf70ae1c138bf757d22b133ed3e6d84d2fb5f67af1bba8cf3b38ec5f1` and `research_loop.py` `d8a65ac6180e016e4ce1d42ca8ee27a80ee7a58c1371ae9979c2da336d963225` are patched on the machine. The live files are not in this checkout. The patch anchors are the `status != 'read'` hook and `def judge(claim_text, measurements, criterion=None)`. If either anchor is missing or not unique, the installer stops before it writes that file.
- `learning_progress.py` `532a3cc1…` is the branch copy.
- `dialogue_context.py` `c1b9b8aa…` is not in this checkout and is not patched.

## Install

`install_lg.ps1` defaults to `C:\Astra\ASTRA-main`, backs up to
`C:\Astra\backups\20261110-live-gaps`, and shuts down with reason
`labelled restart: paging, document fetch, and claim criterion (asked by Wren for Jasper)`.
Files are copied only after the port has closed. Rollback restores only the files this install replaced, and only the switches this install turned on. `ASTRA_CLAIM_CRITERION` is left as it was.
`$stopped` is set only after the port closes. Relaunch is `explorer.exe` on
`run_astra.bat`. Readiness waits up to 6 minutes for the new process to stay
alive and for HTTP 200 on `http://127.0.0.1:5000/`. Rollback stops that
process before restoring files. The detached path is
`%ProgramData%\lg-20261110`. No `sleep_ledger` writes.

Parameters: `-PageArgs`, `-ReceiptMatch`, `-UrlFetch`, `-ResearchFetch`,
`-ClaimCriterion`.

## Tests

```text
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest staging.live_gaps.tests.test_live_gaps
```

They replay a 6808-character docx at start 0 and 6000, `inbox/long.docx`, an
arXiv PDF `unsupported_content` fallthrough, a fetch claim with only a
`read_url` receipt, and the C29 sentence with 0.05, 1.59, and 2048.
