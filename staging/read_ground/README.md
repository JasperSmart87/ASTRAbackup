# Read ground

Staged only. Nothing here was installed.

Three switches, each default off. She writes every word herself. No sentence is supplied for her.

- `ASTRA_REPLY_FRESH_READ_FIRST` — in `memory_agent._reply_budget_deep` and `_cap_receipt`, a this-turn successful `read_document` or `read_url` is not cut below a prior `recent_dialogue` claim about the same document. Dialogue is trimmed or tailed first.
- `ASTRA_CLAIM_LOCUS_GROUND` — `file_arrival.assess` flags a draft locus (Section, Proposition, Theorem, Lemma, Equation, page) when this turn's read lacks it and contains a different one. `prepare_revision` sends that draft back once.
- `ASTRA_READ_SUFFICIENCY` — the same function. If the question asks for a locus or detail the read does not cover, and `live_gaps.document_url` finds an unread document link in this turn's `read_url` or `web_search`, an answer that stays on the summary or asks permission to fetch is unsupported. One revision pass, with `fetch_file` offered.

`research_awake` log lines still say `[RESEARCH-AWAKE]`. They go through `log.get_logger`, which is what the other tags write to `astra.log`.

The three checks and the awake step read one list: the receipts `read_document`, `read_url`, and `fetch_file` already append, which the turn journal checkpoints. A revision-pass fetch is that same `fetch_file` receipt. Its reads stay on the list. Those receipts share one document id and one research step.

`research_request.request` keeps the open request when the new topic names a claim id already on it, such as C29. The chain, the remaining steps, and the timestamp stay. A larger `max_steps` extends that budget. Dream `RESEARCH` and awake free time both call `consume` on that same request. A claim with no open request is unchanged.

The installer checks these pre-images and aborts before shutdown. `activity_review.py` is CRLF on disk; the check is the LF-normalized hash.

- `memory_agent.py` `1aeedf8ea40bfb5587b18c9956de4485f8f3de3b15b3d1ee66a923a54ce6d706` (patched)
- `file_arrival.py` `336eba8e19138ef5eb2c0011f261bc7014d4d5d2c989774a7798aaeccd626cdd` (patched)
- `research_awake.py` `3cd87bfc615fc5968e5ca9cea0f967a1f5a474436b5796e6f500ab20405d4788` (logger only)
- `live_gaps.py` `382ddfefec544a8ae1dd859fb54b1f9b7d17dcdc5e0e535262d6a02779a52662`
- `file_tools.py` `7f244cc28a3038703d64866426d32e6b386e0e56f970354f098e86a55ff5b1bd`
- `research_request.py` `fcd54d081ac8aeb6f97049a0211888cf1d9e41303f7d500821ff955d216e4137` (patched: one open request per claim)
- `daily_agenda.py` `10876fd64cf432fcb629ef39be21a55355d0b1ed4d4b1a1745dfa93ccb010c61`
- `dream_exec.py` `1e1ed174dfef4fe7ec0a203c8dbf33f78369c8e22685dc53cebbccf80f840a54`
- `activity_review.py` `d02d9dee78f10835e65b514fafd33d116e9bfebde816738cd9b89c1f374a9e58` (LF-normalized; CRLF on disk)

`install_rg.ps1` was not run. It shuts down immediately after the hash check, with reason `labelled restart: fresh read, locus, and sufficiency (asked by Wren for Jasper)`, copies only after the port closes, relaunches `run_astra.bat` through `explorer.exe`, waits up to 6 minutes for the new `python app.py` and HTTP 200 on `http://127.0.0.1:5000/`, and turns the three switches on. Rollback is `ROLLBACK_rg.ps1`.

```text
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest staging.read_ground.tests.test_read_ground
```
