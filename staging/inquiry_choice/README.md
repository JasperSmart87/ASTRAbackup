# Inquiry choice (staged, superseded, not installed)

Jasper rejected this package on 9 Nov 2026 (t1309u). It stays on disk and will
not be installed. The learning-progress package supersedes it. Do not port the
choice block or the family-retune sentence.

# Inquiry choice (staged, not installed)

This package offers Astra a choice when one claim's experiments have stopped
moving. It does not resolve C29, it does not leave C29, and it does not wall
off EXPERIMENT. She keeps the choice. Nothing here was installed, and no
switch was turned on.

The design follows the same idea as learning-progress curiosity (Oudeyer,
Kaplan, and Hafner, IEEE TAMD 2007, https://doi.org/10.1109/TAMD.2007.901656),
novelty search (Lehman and Stanley, Evolutionary Computation 2011,
https://doi.org/10.1162/EVCO_a_00025), and Voyager's curriculum
(https://arxiv.org/abs/2305.16291): when the measurement has settled, say so
and offer a next task. It does not train. Hope / Sleep
(https://arxiv.org/abs/2606.03979) stays a separate gate.

## Switches (default off in code)

A switch is on only when it is exactly `1` (`os.environ.get(NAME, "0")`).

| Switch | Default | What it does |
| --- | --- | --- |
| `ASTRA_INQUIRY_CHOICE` | off | Show the choice block when the last K experiment rows agree. `K` defaults to 3, `T` to 0.05, snooze to 20 cycles (`ASTRA_INQUIRY_CHOICE_K`, `_T`, `_SNOOZE`). |
| `ASTRA_FAMILY_RETUNE` | off | A visible note when only the sampling budget changed. It does not block. |
| `ASTRA_FAMILY_RETUNE_BLOCK` | off | The same note, as a hard block. |
| `ASTRA_EVIDENCE_PENDING` | off | After a bound EXPERIMENT, append a `pending_record` row. It is not a training pair. |
| `ASTRA_BIND_PROMPT` | off | If several claims are open and she did not write `@C#`, one line asks her to name one. It does not invent a binding. |
| `ASTRA_JUDGE_COMPOUND` | off | Parse "deviate by less than X from ~Y" as one relation. Off, `stated_relation` is unchanged. |
| `ASTRA_INQUIRY_PER_PROJECT` | off | Exhaustion can follow her switch choice. A snooze or a keep does not rotate the project. |

`ASTRA_PROJECT_CLAIM_BIND` and `ASTRA_ARCHIVE_GRACE` are not modified. They
still default on. Turning either off needs Jasper's explicit go and a labelled
restart. This package does not do that.

`ASTRA_EVIDENCE_TRAIN` is not given a new default. `note_from_record` is the
existing function.

## Replay of her C29 history

The live pairs file is not required. The fixture is her claim, the open claims,
`claim_stuck`, and the history extract. CONCEIVE_NEW at history index 13 is
not an offer. The first successful `verify_n2048` is index 1206, and its drift
is 0.180154, which is outside 0.05.

The claim's experiment rows whose drift parses under 0.05 begin:

1. 24 Oct 2026 19:58 GMT, drift 0.00877 (JSON result, run `769bdaaa`, history index 1260)
2. 24 Oct 2026 20:41 GMT, drift 0.015979, n_points=2048 (index 1290)
3. 26 Oct 2026 18:34 GMT, drift 0.0125 (index 2101)

The 19:58 row parses, so the third consistent row is 26 Oct 18:34, history
index 2101. That is inside the window 20:41 / 18:34 / 16:05, and it is not
index 13. With the snooze at 20 history-extract rows, the choice would have
been shown 62 times from that index through index 4052, and not in between.

The text at the first offer:

> C29 has 3 consistent experiment results: drift 0.00877; n_points=2048 drift 0.015979; drift 0.0125. The measured drift from 1.59 stayed under 0.05 (latest: 0.0125). Confidence is already 0.9675. The automatic judge cannot parse this claim because it states three numbers, so RECORD has not been able to settle it; VERIFY would settle from that confidence. Resolve it (VERIFY C29), keep measuring, or switch to C16 (the oldest open claim a real tool can test that is not a near-duplicate of C29 and is not parked in claim_stuck)?

C16 is the Menger-sponge question. Parked Koch and Sierpinski claims are skipped.
After index 2101, `verify_n_4096` and `verify_n_8192` are the same family as
`verify_n_2048` with a different point count. With `ASTRA_FAMILY_RETUNE=1` she
would see the budget note. They stay allowed unless `ASTRA_FAMILY_RETUNE_BLOCK=1`.

VERIFY on a scratch copy of this claim returns `supported` through
`paper.settle` (confidence stays above 0.6). The inquiry module does not call
settle.

## Install (not done)

Stop if a live file is not the preimage in `MANIFEST.json`.

- `dream_exec.py`, `omega_bridge.py`, `research_loop.py`, and `continuity.py` match the spec hashes.
- `novelty_reward.py` in this checkout is `9249891004d370751e8ca7ba2a09d8459e2fae781946ce0e1ba2692094b3d5fa`. The spec listed `dd73fa32…`, which is not in this tree. Do not copy that file onto jaspie until the live bytes are confirmed or the patch is rebased.
- `evidence_link.py` is not patched. The spec hash `a38681e3…` is the copy from before the run-3 label change. The current package file is `8d0ffaf7…`. `note_from_record` is the same function.
- `paper.py` matches `482e83f3…` and is not patched.

```text
python3 staging/inquiry_choice/integrate/apply_inquiry_choice.py /path/outside/the/repo
```

That writes `preimage/` and `patched/`. It does not replace live files.
Copy `inquiry_choice.py` onto the `PYTHONPATH` she already uses, next to the
other modules, and copy a patched file over the live file only after the hash
check. Leave every new switch unset.

## Restart

Loading the new code needs a labelled restart: a fresh console or
`run_astra.bat`. `/api/restart` keeps the old process and the old environment.
With every new switch left off, the loaded code does not change her behaviour.
Turning a switch on later also needs a labelled restart, because a user-env
value is inherited only by a new console.

## Rollback

`ROLLBACK.ps1` clears the new user-env names. Restore each patched file from
`preimage/` to the `preimage_sha256` in `MANIFEST.json`, and remove
`inquiry_choice.py`. No watermark or pin change. `ASTRA_PROJECT_CLAIM_BIND`
and `ASTRA_ARCHIVE_GRACE` stay as they are.

## Tests

```text
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest staging.inquiry_choice.tests.test_inquiry_choice
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest Test.test_novelty_reward Test.test_claims_and_roadmap
```

On this machine: inquiry choice `Ran 11 tests` / `OK`. Existing novelty and
claims tests `Ran 17 tests` / `OK`.
