# Test results

From the repository root, Python 3.12.3:

```text
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s staging/evidence_training/tests
```

```text
Ran 13 tests in 0.235s
OK
```

`test_rejection_matrix` covers wrong run, wrong claim, wrong value, wrong name,
wrong unit, empty output, a non-zero return code, a REVISE hold, and a
placeholder situation. The other tests cover a validated zero with its unit,
an unbound harvest receipt joined to a later claim, a labelled refutation,
an explicit nonnumeric observation, pending and late verdicts, duplicate and
conflicting links, idempotence, denylist and held-out hashes, a stale context
hash, missing ids, answer-only labels, truncation, a sidecar the sleep reader
drops, the legacy switch-off pair, the hash-guarded applier, and the patched
`harvest_arc` writer.

No real corpus row was read. Every fixture is marked synthetic.
