# Test results

From the repository root, Python 3.12.3:

```text
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s staging/evidence_training/tests
```

```text
Ran 16 tests in 0.423s
OK
```

The previous package, 13 tests, was checked on Windows together with the 33
recovery tests. Five scratch patched files parsed, and the twelve preimage
hashes matched. Nothing was applied or trained. This tree adds the identity
exclusion and the dry-run, so the Windows count to recheck is 16.

`test_identity_exclusion_binds_context_shapes_and_not_another_run` uses a
synthetic full-prompt hash and shows it does not exclude the short corpus
context. The same claim and run is excluded from a short context and from a
wrapped context. A different run that reuses the short context and the same
claim id is kept, with its own measurement. `load_corpus` and
`receive_sleep_pairs` both apply that exclusion.

`test_dry_run_counts_without_writing_or_training` counts accepted and
quarantined rows, including a pending arc, and checks that the corpus, the
links, the denylist, and a quarantine path are unchanged. The command prints
`training: false` and does not import torch.

`test_pending_and_unknown_are_not_targets` quarantines those caller verdicts.
The rejection matrix and the labelled-refutation test are unchanged. Fixtures
are synthetic.
