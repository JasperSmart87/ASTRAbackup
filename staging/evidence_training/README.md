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
- The bridge stores `situation_text` instead of the 120-character object repr.
  The old line remains the `else` branch.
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

## Held-out prompts

`denylist.example.json` is empty. Put sha256 values in `prompt_sha256` or
`run_id` for the 22 already-replayed prompts, and in the `heldout_*` lists for
a fresh held-out set. Do not put prompt text in the file. Point
`ASTRA_EVIDENCE_DENYLIST` at that file. Both lists are excluded from training.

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
