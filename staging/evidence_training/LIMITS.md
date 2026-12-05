# Limits

No training run was started. No adapter was promoted. The applier was not
pointed at the live tree. This machine is not the Windows host, so nothing
here was checked against the live process.

The 22 replayed prompts are diagnostic context only. Their text is not in this
package. `prompt_sha256` excludes a row only when it is the hash of that exact
training prompt. It does not bind a short corpus context to a full-prompt hash.
A held-out experiment stays out of training when its `run_id`, or its
`claim_id` together with `run_id`, is listed. A different run is not excluded
by that entry.

`ASTRA_8B_SKILL_GATE` defaults off. When it is on, the staged sleep path asks a
loopback llama.cpp server at LoRA scale 0.5 and compares base, candidate, and
incumbent `approved20261031-102324` with the vendored `adapter_eval` thresholds.
It can leave the adapter pending. It never sets kept, attached, or promoted.
No persona embedder is bundled, so the env entrypoint fails closed until the
caller supplies one. This does not load the GGUF and does not replace the
Windows tokenizer or batch check.

`timeline.py` was not in the handoff. `ZEROED_RUNS` is a list of run-id
prefixes. `--zeroed-runs` accepts a JSON list or a `timeline.py` path, which
is parsed and not imported. A prefix shorter than 8 characters, or one that
matches no corpus run, is an error.

A missing `paper/artifacts/runs/<run_id>.json` stays quarantined unless the
corpus receipt has measurements and its `receipt_sha256` matches the receipt's
own canonical bytes. Those joins are `provenance=receipt_only`. Claim, denylist,
and zeroed-run rules are unchanged.

The persona embedder is `_local_persona_embedder` taken from the live
`adapter_train.py` by function name. The whole-file hash is not checked,
because the live file is the patched one (`85dcad91…`), not the old handoff
hash. The function must still pin `SentenceTransformer` to CPU. A missing
function, a missing model, or a failed import fails closed. The gate starts
its own loopback llama-server with `--lora` twice and
`--lora-init-without-apply` (not `--lora-scaled path:scale`, which splits on
a Windows drive letter) and always stops it. `ASTRA_8B_SKILL_URL` is only an
override. Gain is against the incumbent. Persona drift is against the
incumbent's own replies, with a threshold of repeat noise plus 0.05. A call
that times out is a failed evaluation, not a zero score.

Nothing here was applied. No labelled restart is required to keep the current
process as it is. If the patched `omega_bridge.py` were later copied into a
running Astra, that process would need a labelled restart before the situation
fix is live. The 8B gate is read by the sleep-training process the next time
that process starts. The backfill tool is offline.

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
