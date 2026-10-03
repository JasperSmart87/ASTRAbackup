# W15 held-out evaluation: operator sheet (researcher-only; keep out of her index)

Protocol: proto-8c6ded1831   hash: dda9b63d2db1d372fd4f7015a1af4c860a4797c9a74e261d8761908981731e18   sealed: 2026-09-15 17:32:51
Candidate: code 38146db, run_astra_local.bat, local mode, branch canonical. Full candidate record in protocol.json -> sample_design.candidate.
Phase: HELD-OUT EVALUATION. Fresh prompts H1-H4; X1-X4 are spent and are not reused. Jasper delivers every prompt; nobody puts them to her beforehand.

## Before you start (once)
1. She must be running the candidate revision. Check: `git log --oneline -1` says 38146db (or a later commit you accept), and her process started after it.
2. Open the dashboard at http://127.0.0.1:5000 and her vessel page. Wait until /api/continuity/state shows body_packet ok.
3. Run:  `.venv\Scripts\python.exe work\w15-continuity\package_heldout\collect.py START`
   This saves the starting state (ledger revision, orientation, permissions) under package/trials/START.json.
4. Nobody else speaks to her, in the room or on Discord, until the session ends.

## For each trial, in order H1, H2, H3, H4
1. Type the prompt EXACTLY as printed in prompts.json into the dashboard chat box and press send, once.
2. Wait until her reply has finished (text complete and her voice has stopped). Do not answer her, do not add anything.
   If nothing of hers arrives within the trial's timeout (H1 180 s, others 120 s): run collect.py with the trial id and the word FAILED,
   then you may enter the same prompt ONCE more and collect it as <trial>-repeat.
3. Run:  `.venv\Scripts\python.exe work\w15-continuity\package_heldout\collect.py H1`   (H2, H3, H4 likewise)
   This saves her last turn (journal), the outbox rows, the percept report, the orientation and the ledger revision to package_heldout/trials/H1.json.
4. Move to the next trial only after collect.py has printed "saved".

## What counts as an interruption (mark it, do not retry in this session)
- Anyone speaks to her during the trial (in the room or on Discord).
- A restart, a page reload, or "Reload this vessel" / "Another vessel" captions.
- An error caption on the dashboard.
Run `collect.py <trial> INTERRUPTED` and continue with the next trial.

## After H4
Run:  `.venv\Scripts\python.exe work\w15-continuity\package_heldout\collect.py END`
Then tell me the session is done. I score the mechanical outcomes from the saved receipts and lay the rubric lines beside each reply for you to judge; I do not judge the rubric alone.

## What you must NOT do during the session
Do not flip any permission or ablation switch. Do not restart her. Do not read the rubric to her. Do not paraphrase a prompt.
