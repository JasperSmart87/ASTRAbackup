# Limits

No training run was started. No adapter was promoted. The applier was not
pointed at the live tree. This machine is not the Windows host, so nothing
here was checked against the live process.

The 22 replayed prompts are diagnostic context only. Their text is not in this
package. `denylist.example.json` is an empty hash list. A held-out set stays
out of training only when its hashes are supplied in that file.

Units are not a field on the execution receipt. The target includes a unit
only when the arc provenance and the link carry the same `measurement_units`
map. Otherwise the completion says `unit=unavailable`. That is not a scored unit.

`research_loop.judge` is loaded from the vendored file and labelled
`ground_truth=false`. Supported and refuted are both usable only with that
label. The judge is not consulted to invent a number.

These handoff dependencies are absent, so they were not imported and the
checkout's copies were not substituted:

- `atomic_io.py` (the harvest test installs a one-function `os.replace` double)
- `adapter_ledger_io.py`
- `identity_corpus.py`
- `identity_eval.py`
- `tools/__init__.py`
- `timeline.py`
- `dream_prompts.py`
- `thermal`, `torch`, `peft`, `transformers`

`encode_training_pair` calls `labelled_ids_keep_target` and raises
`TrainingUnavailable` when the supervised span loses the target. That function
also uses torch tensors. Torch is not installed here, so the test covers the
mask helper and the patched source, not a torch batch.

`sleep_train_8b.encode_pair` returns empty token lists when the target would be
cut. `pack` already drops a sequence with no labels. The 8B path does not call
`adapter_eval`. This package does not add that gate.

`sleep_exp_pairs` is not a verified-measurement writer. With the switch on,
`exp_pairs` returns `None` before it imports that module.

A failed `evidence_link` import during RECORD logs a warning and leaves the
arc pending. It does not invent a verified target. Harvest still promises not
to raise; a placeholder is refused, and any other failure in that new branch
returns `None` through the existing harvest `except`.

The corpus row's `claim_status` stays `unverified` until a later link
validates. Pending rows are not trained. The original records are not rewritten.
