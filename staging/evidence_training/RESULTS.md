# Test results

From the repository root, Python 3.12.3:

```text
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s staging/evidence_training/tests
```

```text
Ran 26 tests in 2.577s
OK
```

Windows checked `b28cccac` at 23/23, inherited and isolated, with matching
preimages. This tree is 26 tests.

New coverage:

- a zeroed prefix of at least 8 characters matches a full run id; a shorter
  prefix is an error; a prefix that matches no corpus run is named and the
  run is refused
- `timeline.py` is parsed with `ast` and not imported; a file that would exit
  on import still yields `ZEROED_RUNS`
- a missing run file with a self-consistent `receipt_sha256` and measurements
  becomes one `receipt_only` link; a broken hash stays `missing_artifact`.
  The summary checks `missing_artifact_before_receipt_only == missing_artifact + receipt_only`
- the persona loader is the vendored `_local_persona_embedder` (`device="cpu"`).
  It is not called when the skill URL is unset. A missing model fails closed.
  No GGUF was loaded and no adapter was promoted.

No live preimage hash changed. The handoff bytes under `vendor/exact_src/` are
the same. The staged sleep patch now passes the live `adapter_train.py` path
into the embedder, and uses it only when that file matches
`e0d718351b109222e5b393a1fdbe381e295faaee043488d3257496bb0a14247b`.
