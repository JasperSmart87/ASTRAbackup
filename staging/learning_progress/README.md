# Learning progress (staged, approved to build, not yet installed)

Jasper rejected the inquiry-choice package. That package stays under
`staging/inquiry_choice` and will not be installed. This package replaces it
with facts about each inquiry. It does not settle a claim, archive a project,
or put a sentence in her prompt that she is expected to copy.

Every new switch is off unless it is exactly `1`. With all of them unset, the
judge, novelty signatures, prompt, and open-claim count stay as they are.
`ASTRA_PROJECT_CLAIM_BIND` and `ASTRA_ARCHIVE_GRACE` are not modified.

## What she would see

With `ASTRA_LEARNING_PROGRESS` and `ASTRA_LEARNING_PROGRESS_RECALL` on, the
research prompt gains facts from her own measurements. For the C29 series in
the fixture:

> C29 dim (8 measurements, 2026-10-24 19:58–2026-11-07 23:45): last 4 were typical given earlier scatter (surprise 0.37); late/early progress ratio 0.8.

> C29 drift (8 measurements, 2026-10-24 19:58–2026-11-07 23:45): latest surprise 2.065; late/early progress ratio 0.74.

Dim has gone quiet. Drift has not. Both are shown. There is no choice menu.

A short series:

> C14 has 10 experiment rows but only one comparable clean_dim value.

> C6 has no comparable measurements yet.

A claim with no criterion of hers, after migration:

> C29 has no settle criterion of hers yet.

She states one only by writing it, for example
`CRITERION: dim abs_delta_lt 1.59 tol 0.04 | the drift stays inside what I wrote`.
If that clause is absent, the status stays `unknown` and nothing is filled in.

## Switches

| Switch | Default | Needs |
| --- | --- | --- |
| `ASTRA_LEARNING_PROGRESS` | off | the parent. Computes the snapshot and may write a `learning_progress` moment under `tl-lp:`. |
| `ASTRA_LEARNING_PROGRESS_RECALL` | off | the parent. Facts in the research prompt, a surprise clause when experiment recall is also on, and one wake line that points at `tl-lp:` without a verdict. |
| `ASTRA_LEARNING_PROGRESS_PROBE` | off | the parent and `ASTRA_SELF_PROBE=1`. Adds Jasper's question `Does this still teach me? What would I have to see to know?` Recording stays her words. |
| `ASTRA_LEARNING_PROGRESS_REAPPRAISE` | off | the parent. A rare third-person fact whose options include `nothing`. |
| `ASTRA_CLAIM_CRITERION` | off | the judge uses a criterion only when she has `status: stated`. |
| `ASTRA_CLAIM_CRITERION_MIGRATE` | off | the parent criterion switch. Sets the 28 open claims to `unknown`. Does not invent a target. |
| `ASTRA_INQUIRY_SCOPE` | off | exhaustion looks at this inquiry's claims. Carried claims stay on the paper. No new archive. |
| `ASTRA_NOVELTY_INFORMATION_GAIN` | off | after three earlier points, a typical result is not a new outcome. It does not tell her to vary point count. |
| `ASTRA_NOVELTY_IG_BLOCK` | off | the same fact, as a block. |
| `ASTRA_INQUIRY_META` | off | an `inquiry_outcome` moment on close or when she settles, states a criterion, or starts a project. Optional one-line sleep note. The words `learning not evaluated` stay. |

## Labelled restart

Installing the files, and turning any of these on, needs a labelled restart: a
fresh console or `run_astra.bat`. `/api/restart` keeps the old process and the
old environment. Use `/api/shutdown` with a reason. Do not write `sleep_ledger`.
With every new switch left off, the loaded code does not change her behaviour.
Each switch above needs that restart before she will see it. `ASTRA_SELF_PROBE`
and `ASTRA_EXPERIMENT_RECALL` are existing switches; the probe and the
experiment clause do nothing until those are on as well.

## Install (not done in this step)

`timeline.py`, `self_probe.py`, and `hippocampus.py` match the pack hashes.
`research_loop.py`, `omega_bridge.py`, and `novelty_reward.py` are **not in
the pack**. Their preimages are the evidence-path `research_loop.py`
(`16ff800b…`), the evidence-path `omega_bridge.py` (`abce12b8…`), and this
checkout's `novelty_reward.py` (`92498910…`, the same file that did not match
`dd73fa32…` last time). Do not copy those three until the live bytes are
checked against `MANIFEST.json`.

```text
python3 staging/learning_progress/integrate/apply_learning_progress.py /path/outside/the/repo
```

That writes `preimage/` and `patched/`. It does not replace live files. Copy
`learning_progress.py` onto her `PYTHONPATH`, then copy a patched file only
after its preimage hash matches. Leave the new switches unset until Jasper
names which ones to turn on. A reasonable order, after he has read the prompt
lines above: progress and recall, then criterion and migrate, then inquiry
scope and information-gain, then meta.

## Rollback

`ROLLBACK.ps1` clears the new user-env names. Restore each patched file from
`preimage/` to the `preimage_sha256` in `MANIFEST.json` and remove
`learning_progress.py`. No watermark or pin change.

## Tests

```text
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest staging.learning_progress.tests.test_learning_progress
```

On this machine: `Ran 8 tests` / `OK`. The estimator matches the synthetic
walks and the C29 and C14 series. The source of the estimator does not use
0.05 as a threshold.
