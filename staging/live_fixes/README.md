# Live fixes

Staged only. One installer, one labelled restart. Nothing here was installed from this checkout.

The `url_tools` repair has no switch. `read_url` evaluates `os` only when the fetch status is not `read`, so a normal page still returns and a PDF (or any other non-read result) raised `name 'os' is not defined`. The repair uses `__import__('os')` at that line.

Switches, each default off:

- `ASTRA_FILE_INTENT_WIDE` (`-IntentWide`). `download`/`fetch` also match `downloaded`, `downloading`, `fetched`, and `fetching`, together with a document word. A message that names a saved inbox file, or an arXiv id stored with one, offers the files group.
- `ASTRA_FILE_RESULT_OFFER` (`-ResultOffer`). After `read_url` or `web_search` returns a document URL, `fetch_file` and `read_document` stay in the tool list for the rest of that turn. `select_tools` can still load the files group; this puts those tools on the list without another guess.
- `ASTRA_FILE_LINK_TEXT` (`-LinkText`). A PDF or arXiv link in page text keeps its target, as in `View PDF -> https://arxiv.org/pdf/2111.00889`.
- `ASTRA_CAMERA_SKIP_PAGE` (`-CameraSkipPage`). `look at this` plus a URL, page, document, or file is not the camera. `look at this` alone, and `look through the camera`, still are.

`document_url` maps `arxiv.org/abs/<id>` to `https://arxiv.org/pdf/<id>` on the same host. That is how the other switches recognise an abstract link.

Checked and not written:

- `file_tools.py` `7f244cc28a3038703d64866426d32e6b386e0e56f970354f098e86a55ff5b1bd`
- `file_arrival.py` `336eba8e19138ef5eb2c0011f261bc7014d5d2c989774a7798aaeccd626cdd`

Written, after a hash check:

- `live_gaps.py` from `3a60e7cfa8de98e25b8e8141ab7c68435525c9853add7638f9602224ec367de6`
- `url_tools.py` when the hash starts with `835f2269`. The rest of that hash is not in this checkout. The anchor is the single `os.environ.get('ASTRA_FILE_URL_FETCH'` line.
- `memory_agent.py` `ad912797e09081fcbfbf9a924ac2a29f490505b297e2735fca0e3765a2219185`
- `jurist_evidence.py` `11af5304089b24ea4d0c1595384fb5a1aed00670618b27e9c3d90a3dc90b45e7`. This is the branch copy from the file-read pack. It has not been confirmed on the machine. A mismatch aborts before anything is written.

`activity_review.py` `0db4d5fe1f55d13eaecf680abbb459c08448da79ecc6f42dc493edc79e7da919` and `daily_agenda.py` `8b9431aca6b1f99644e41a1c92e2ca1583c6dbc2fa493ba6efe3b8c69a084785` are not in this checkout. The branch copies are `2a373623…` and `8116bee2…`. They are not patched. Send those two files before the awake-research agenda hook can be retargeted. `research_request.py` `171e2ca7…`, `dream_exec.py` `0480e922…`, and `research_loop.py` `2c49cd8b293bd62447664b0472a4e7e7c13653edd20b0ebe1f1a61d9b02d8c36` match what this checkout already expected.

The installer hash-checks before shutdown, copies after the port closes, relaunches `run_astra.bat` with `explorer.exe`, and waits up to 6 minutes for the new process and HTTP 200. The patch step uses `C:\Astra\ASTRA-main\.venv\Scripts\python.exe`, then `python`. A failed wait restores `SWITCHES.json` and the four backed-up files.

Shutdown reason: `labelled restart: url read, file offer, and page links (asked by Wren for Jasper)`.

Backup: `C:\Astra\backups\20261110-live-fixes`.

```text
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest staging.live_fixes.tests.test_live_fixes
```
