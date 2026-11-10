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
| `ASTRA_CLAIM_CRITERION` | off | "deviate by less than X from Y" is one `abs_delta_lt` relation. `migrate_claim` and `criterion_fact` run when a research prompt is built. A supported measurement ticks the first open VERIFY step and the protocol line is `SUCCESS: VERIFIED`. |

`ASTRA_CLAIM_CRITERION_MIGRATE` still gates `migrate_claim` inside learning progress. The prompt path calls it when the criterion switch is on; migrate itself still no-ops unless its own switch is on.

## Pre-image risk

- `file_arrival.py` `bae41d39…` and `file_tools.py` `0bd4b35d…` match the files named in the findings.
- `dream_exec.py` `893909ff…` and `daily_tools.py` `c4b3cec6…` are the post file-read copies. The older files at the repository root are not these bytes. `daily_tools.py` is checked and not overwritten.
- `research_loop.py` `16ff800b…` and `learning_progress.py` `532a3cc1…` are the copies on this branch. `research_loop.py` was previously not in the learning-progress pack. The installer aborts if the live hash differs.
- `dialogue_context.py` `c1b9b8aa…` is not in this checkout and is not patched. The Discord file-tools package owns that file.
- `url_tools.py` `3f5f0a54…` is the branch copy.

## Install

`install_lg.ps1` defaults to `C:\Astra\ASTRA-main`, backs up to
`C:\Astra\backups\20261110-live-gaps`, and shuts down with reason
`labelled restart: paging, document fetch, and claim criterion`.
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
