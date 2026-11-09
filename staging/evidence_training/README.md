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

## Run-3 data rebuild (staged, not installed)

`ASTRA_EVIDENCE_TRAIN=1` now rebuilds the frozen rows before training. Off, the
previous encode and the previous two-field freeze stay as they were.
`tools/adapter_train.py` is not edited. The watermark and `sleep_ledger` are
not edited. Nothing here was installed or trained.

With the switch on:

- The evidence header is appended to the user prompt and labelled `-100`.
- The supervised text is one line, `FINAL COMMAND: <VERB>: ...`. A multi-line
  command keeps the first line only.
- One RECORD row is added per kept link, in the four-field form
  `RECORD: C<n> | <measurements> | experiment | RESULT_REF: paper/artifacts/runs/<run-id>.json`.
  The no-pipe form is not trained.
- A later command is dropped when its normalised body matches an earlier kept
  body, or its 5-shingle Jaccard is at least 0.8. UUIDs, `(curio|debug|verify|exp)_*`
  names, and numbers are placeholders. Sharing claim C29 is not a reason to drop.
- C29 is then capped at the smaller of 40% of the skill rows and three times
  the next-largest claim. Other claims stay.
- `ASTRA_EVIDENCE_REPLAY` may point at a pre-collected jsonl
  (`prompt`, `completion`, `incumbent_id`, `sha`). Those rows are 20–30% of the
  final count. Their prompts must be disjoint from the locked persona probes
  and from `probes/format_heldout_v2.jsonl`. The package does not call the GPU.
- The gate writes `runs/<id>/skill_gate_probes.json` (role, id, prompt, full
  reply, format score or refusal, and per persona prompt the two incumbent
  replies, the candidate reply, noise, and drift). Replies are not cut below
  2k characters. `ASTRA_PROBES_PATH` merges the 99-row format file. Do not copy
  that file onto jaspie until an install is approved.

The live frozen pairs are not in this checkout. The staged fixture has the
spec's shape (185 rows, 174 C29, 59 later near-duplicates). On that fixture,
dedupe keeps 126, the cap keeps 18 skill commands, and the RECORD rows make
36. Histogram before: C29 174, C1 3, C2 2, C10 2, C14 2, C18 2. After the cap
and the RECORD rows: C29 14, C1 6, C2 4, C10 4, C14 4, C18 4. A replay file
that can fill the band adds 12 rows (48 final, 25%). Point the report at her
real file when it is available. It only prints counts:

```text
python3 staging/evidence_training/run3_data.py report --pairs PATH [--replay PATH]
```

Recipe for a later run, not applied here: rank 8, lr 5e-5, 1 epoch, serve and
gate at LoRA scale 0.5, steps = packed labelled tokens / 1024.
`ASTRA_8B_SKILL_GATE=1` and `ASTRA_8B_SKILL_URL` unset only when she approves
the run. `ASTRA_PROBES_PATH` points at the v2 file only after that install.

### Install (not done)

Stop if the live bytes are not these preimages:

- `tools/sleep_train_8b.py` `76864c3b4e363c0bfb5d87b6c4b10e32f226236f6dc8c61f79d7117a17600ddf`
- `skill_gate_8b.py` `8d441f2d3552f2ae9d2ef77f59d754abdf0cd1f1b1854851b0c11ac87d0d819b`
- `tools/adapter_train.py` `85dcad91f2a670c5f977874107d653715e74fef9fff26367d591f43759ecd79b` (do not replace it)
- the installed `evidence_link.py` `a38681e3a262610abf9c2d020a600e6f23101f5327e6a6fbd85b8cad62a3b06d`

The applier builds the new sleep file from the handoff, not by patching the
live file in place. Copy these targets only after the check:

- `patched/tools/sleep_train_8b.py` `7ff979837437802074b55354dcafbd44d2ae44e792403586d6343f397be1f16a`
- `skill_gate_8b.py` `ce4c59e2c03b869b9148b3c943387b404b409ed22da693565fcb94cc4e6b5c4b`
- `evidence_link.py` `8d0ffaf73d6835dccaff46c8478525f819a45a862d37db4887921b058003931f`
- `run3_data.py` `1d31043dc3487ac2372ff8a19c675f8b6dd351e82e64cce046f317db5cb677eb` (new; same directory as `evidence_link.py`)

Leave both switches off. Do not change the 454 watermark. A rebuilt count
below that watermark will not start a run until she changes it herself.

### Rollback

Set `ASTRA_EVIDENCE_TRAIN` and `ASTRA_8B_SKILL_GATE` to `0` or unset them.
Restore the three preimage files above and remove `run3_data.py`.

## Tests

From the repository root:

```text
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s staging/evidence_training/tests
```

Fixtures are synthetic. See `RESULTS.md` and `LIMITS.md`.
