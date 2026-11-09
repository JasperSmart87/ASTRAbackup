# Test results

From the repository root, Python 3.12.3:

```text
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s staging/evidence_training/tests
```

```text
Ran 23 tests in 2.025s
OK
```

The new tests cover:

- an object-repr `state.situation` ignored when `context` is usable, and a
  `Situation` serialised as `stuck|momentum|error_freq|regime` rather than
  `str(sit)`
- exact backfill joins, a unique evidence join labelled `measurement`, a judged
  join labelled `ground_truth=false`, zeroed-run exclusion, denylist exclusion,
  ambiguous runs, unequal artifact measurements, refusal to overwrite inputs,
  and a dry-run that writes nothing
- a fake loopback server: base scale 0, candidate and incumbent
  `approved20261031-102324` at scale 0.5, a RECORD-skill drop that fails closed,
  a non-loopback URL that fails closed, and the sleep patch ordering the gate
  after scale-0 and before `pending=True`

Format scores in that fake-server run were 0.5 where the vendored preflight did
not give full credit. The gate decision still used min_gain 0.02, regress_eps
0.02, drift_max 0.15, and max_type_drop 0.10. No GGUF was loaded and no adapter
was promoted.

The previous Windows check (13 evidence tests, 33 recovery tests, 5 patched
files parsed, 12 preimages exact) was the earlier package. This tree is 23
evidence tests and needs that recheck. No live apply, training, or restart was
done here.
