# Awake research

Staged only. `ASTRA_RESEARCH_AWAKE` (`-ResearchAwake`) defaults off. Nothing here was installed from this checkout.

While she is awake and free, the existing quiet agenda (`games_watcher` every 60 seconds, then `activity_review.run`, then `daily_agenda.step`) can see an open research request. No new loop. The request is a fact on that turn (`open_research_request topic=... steps_remaining=...`). She chooses. She can leave it. A conversation makes `available()` false, and an interrupted turn does not spend a step.

A successful `web_search`, `read_url`, `fetch_file`, or `run_python` spends one step through `research_request.consume`. `record_measurement` is the awake RECORD: her claim id and her numbers go through `judge_measurement` and `finish_verdict`, the same judge, VERIFY tick, and claim settle that dream RECORD now calls. Self-started research still needs an open request. `[RESEARCH-AWAKE]` is the log tag.

TTL, only while the switch is on: free-time ticks charge the request. A gap longer than 120 seconds is downtime, including a restart, and is not charged. Wall-clock expiry during a restart was the loss. With the switch off, `is_open` stays wall-clock.

The installer hash-checks every file below before shutdown and aborts on a mismatch.

Checked and not written:

- `live_gaps.py` `382ddfefec544a8ae1dd859fb54b1f9b7d17dcdc5e0e535262d6a02779a52662` (after live-fixes)
- `memory_agent.py` `1aeedf8ea40bfb5587b18c9956de4485f8f3de3b15b3d1ee66a923a54ce6d706` (after live-fixes)
- `file_tools.py` `7f244cc28a3038703d64866426d32e6b386e0e56f970354f098e86a55ff5b1bd`
- `file_arrival.py` `336eba8e19138ef5eb2c0011f261bc7014d4d5d2c989774a7798aaeccd626cdd`
- `research_loop.py` `2c49cd8b293bd62447664b0472a4e7e7c13653edd20b0ebe1f1a61d9b02d8c36`

Patched:

- `research_request.py` `171e2ca7e7f4f1af7143e20dda5e75ced05e6cd80d90b86d632a027d4336b26e`
- `dream_exec.py` `0480e92214a08a32c4295199159b118b2e2c729ec56a28d0b0781b694e76717f`
- `activity_review.py` `0db4d5fe1f55d13eaecf680abbb459c08448da79ecc6f42dc493edc79e7da919`
- `daily_agenda.py` `8b9431aca6b1f99644e41a1c92e2ca1583c6dbc2fa493ba6efe3b8c69a084785`

The quiet-time tick is inserted inside the live `activity_review.run`, which now waits on `waking_mind.sleep_waits()` before `daily_agenda.step`. The agenda patch keeps that live turn, including `opportunity_withdrawn`, and spends a research step only when the turn was not interrupted.

Copy happens after the port closes. Relaunch is `explorer.exe` on `run_astra.bat`. Readiness waits up to 6 minutes for the new `python app.py` and HTTP 200. The patch step uses `C:\Astra\ASTRA-main\.venv\Scripts\python.exe`, then `python`. A failed wait restores `SWITCHES.json` and the backed-up files, and removes `research_awake.py` if this install added it. Rollback does the same.

Shutdown reason: `labelled restart: awake research in free time (asked by Wren for Jasper)`.

Backup: `C:\Astra\backups\20261110-research-awake`.

```text
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest staging.research_awake.tests.test_research_awake
```
