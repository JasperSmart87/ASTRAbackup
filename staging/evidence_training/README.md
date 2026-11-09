# Staged evidence-to-training join

This directory is a separate staged package on the same branch as command
recovery. It does not change the resolver. It does not modify Astra's root
tree, and it does not train, score, or promote an adapter.

The authoritative sources are the twelve files in the handoff
`42c1f6efb79645ba269db9d6e7a3e5f7acb727f2f49e06bad929e528cda60cdf`.
Their sha256 values are `vendor/HASHES.json`. This GitHub checkout is older.
Do not copy these files over the repository root.

## What is wrong, and what this changes

`corpus.harvest_arc` writes the execution receipt before any RECORD verdict.
`omega_bridge` stores `str(situation)[:120]`, which is an object placeholder
for a live handle. `paper.attach_evidence` keeps `result[:60]`, so the precise
artifact path is not what the paper row stores. `adapter_train.load_corpus`
and `sleep_train_8b` supervise `prompt` and `completion` only. A sidecar field
never reaches the loss.

With `ASTRA_EVIDENCE_TRAIN` exactly `1`:

- Harvest refuses a placeholder context and does not store a placeholder situation.
- The bridge calls `serialise_situation`. A `Situation` becomes its four
  fields. An object repr is omitted. The old `str(sit)[:120]` line remains the
  `else` branch. An existing row whose `state.situation` is still that repr is
  not treated as a stale context when `context` itself is usable.
- RECORD appends a link to `ASTRA_EVIDENCE_LINKS`. It does not rewrite the corpus row.
- The paper ref prefers the full artifact path. The 60-character cut remains the fallback.
- `load_corpus` returns pairs whose completion contains the claim, run, result
  reference, and measurement. `curated_pairs` drops a pair whose completion does
  not contain those markers. Both answer-only masks refuse a pair whose
  supervised span lost them.
- `exp_pairs` returns `None`, so failure-to-fix rows are not mixed in as verified measurements.

Unset, or any value other than `1`, the patched functions keep the previous
body. The advantage floor is an execution-policy filter. The evidence path
does not apply it, so a validated measurement of zero is still a measurement.

## Join rules

A training pair is emitted only when one corpus arc and one link name the same
run, the receipt validates, and the claim and measurement name and value agree.
An unbound harvest receipt is bound to the link's claim on a copy. A receipt
already bound to a different claim is quarantined. Units are included only when
the arc's `measurement_units` and the link's `units` are the same map. The
receipt schema has no unit field, so a missing unit stays `unit=unavailable`.

`research_loop.judge` may add `JUDGEMENT: supported` or `refuted` with
`ground_truth=false`. It is not a verified label. A caller verdict that
disagrees is stored beside it and is also not ground truth. A refutation is
kept. An error, empty output, or a REVISE hold is quarantined. A nonnumeric
observation is an explicit `NONNUMERIC` target and is not called false.

Pending arcs, ambiguous run ids, duplicate conflicting links, stale placeholder
context, a context hash that does not match, and a truncated target are
quarantined. The corpus file is not rewritten. Writing the same link again is
a no-op. A second different link for the same run and claim quarantines both.

## Held-out experiments

`denylist.example.json` is empty. `prompt_sha256` matches only the exact
training prompt string. A hash of the full architect prompt does not match the
short corpus context, so it does not exclude that experiment. Exclude a
replayed or held-out experiment by `run_id`, or by `claim_run` (`claim_id` and
`run_id` together). The same run is excluded however the context is formatted.
A different run is kept, including when it carries the same claim id or a
similar short context. Do not put prompt text in the file. Point
`ASTRA_EVIDENCE_DENYLIST` at that file. Both `load_corpus` and
`curated_pairs` apply it. `encode_pair` does not.

A link whose caller verdict is `pending` or `unknown` is quarantined after the
receipt checks. The judge label stays `ground_truth=false`.

## Dry run (no training)

```text
python3 staging/evidence_training/evidence_link.py dry-run \
  --corpus scratch/corpus.jsonl \
  --links scratch/links.jsonl \
  --denylist scratch/denylist.json
```

This prints accepted and quarantined counts and the reason totals. It does not
write the corpus, the links, the denylist, a quarantine file, the environment,
or a model. It does not import torch.

## Backfill

```text
python3 staging/evidence_training/backfill_links.py \
  --corpus scratch/corpus.jsonl \
  --claims scratch/paper/claims.json \
  --runs scratch/paper/artifacts/runs \
  --zeroed-runs scratch/zeroed.json \
  --denylist scratch/denylist.json \
  --dry-run
```

`--out` writes a new links file and refuses an existing path or any input
path. Joins require one claim id whose text hash matches, or one evidence row
whose stored claim hash matches, and equal measurement values. A row with no
judge verdict is `train_as=measurement` and is not trained as supported or
refuted. `timeline.ZEROED_RUNS` is run-id prefixes. `--zeroed-runs` takes a JSON list
or a `timeline.py` path, parsed and not imported. A prefix under 8 characters,
or one that matches nothing, is an error. A missing run file can still join
when the corpus receipt's `receipt_sha256` matches that receipt and
measurements are present; the link is `provenance=receipt_only`. Other join
rules are unchanged.

## 8B skill gate

`ASTRA_8B_SKILL_GATE` defaults off. On, after the scale-0 load and before
pending, the sleep path asks a loopback llama.cpp server. Candidate and
incumbent `approved20261031-102324` are requested at LoRA scale 0.5. The
vendored `adapter_eval.gate` uses min_gain 0.02, regress_eps 0.02, drift_max
0.15, and max_type_drop 0.10. A failure does not mark the adapter pending. A
pass still does not attach or promote it. When no embedder is injected, the
gate loads `adapter_train._local_persona_embedder` on CPU
(`ASTRA_ADAPTER_EVAL_EMBED_MODEL` or `models/nomic-embed-text-v1.5`). That load
happens only while the gate is on. A missing model or a failed import fails
closed. The locked held-out
cases are `probes/skill_heldout.jsonl`. `ASTRA_PROBES_PATH` adds
`probes/behavioral_probes.jsonl` from the live tree when that path is set and
the file is present.

## Phased installation (not done)

1. Hash the live copies of `corpus.py`, `omega_bridge.py`, `dream_exec.py`,
   `tools/adapter_train.py`, and `tools/sleep_train_8b.py`. Stop if they are
   not the hashes in `vendor/HASHES.json`.
2. On a machine outside this repository:

```text
python3 integrate/apply_staged_evidence.py apply /path/outside/the/repo
```

The applier refuses a destination inside `/workspace` or this package. It
writes `preimage/` and `patched/`. It does not replace the live files.
3. Put `staging/evidence_training` on `PYTHONPATH` so `import evidence_link`
   loads this module and its vendored receipt and judge sources.
4. Set `ASTRA_EVIDENCE_LINKS` to a new jsonl path. Leave `ASTRA_EVIDENCE_TRAIN`
   unset until the copy has been reviewed.
5. Only then copy `patched/` over the live files, and only then set
   `ASTRA_EVIDENCE_TRAIN=1`.

## Rollback

Turn `ASTRA_EVIDENCE_TRAIN` off. The patched functions return to the previous
body. For a copy made by the applier:

```text
python3 integrate/apply_staged_evidence.py rollback /path/outside/the/repo
```

Rollback restores `patched/` from `preimage/` only when both still match
`APPLIED.json`. It refuses a destination inside the workspace. Neither command
was run against a live tree.

## Tests

From the repository root:

```text
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s staging/evidence_training/tests
```

Fixtures are synthetic. See `RESULTS.md` and `LIMITS.md`.
