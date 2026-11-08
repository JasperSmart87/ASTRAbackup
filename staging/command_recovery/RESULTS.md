# Test results

Command, from `staging/command_recovery`:

```text
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -v
```

Result: 22 tests, OK, about 1.0s, Python 3.12.3 on Linux.

```text
test_differential.DifferentialTests ... ok (6)
test_patch.PatchTests ... ok (4)
test_replay.ReplayTests ... ok (4)
test_semantics.SemanticScoreTests ... ok (5)
test_side_effects.SideEffectTests ... ok (3)
```

`test_matrix_and_flags` is one test with one subtest per fixture, including the
flag pairs. A subtest failure fails the test. All subtests passed on the run
recorded here.

The differential oracle is the verbatim uploaded dream slice, not a second copy
of the new function. Semantic checks call uploaded `experiment_receipts` and
are counted apart from command-string equality. A stdout that merely contains
`0.5` does not ground `RECORD` `x=0.5`. `x=0` does ground when the sealed
stdout has the named metric `x=0`.

Not run, and not claimed:

* import of this package inside the live Astra process
* hash of the live tree before and after
* reading the live switch values
* replay of the 22 logged architect prompts
* any GPU, Windows, thermal, or model-server run
* parity with historical cycles (raw answers were not stored)

The patch was syntax-checked against dream.py sha256
`117664a5752cf33b0aeecfd9eae917b5df259f88a3d74c16ee944d32eaf5a471`.
It was not written onto the repository root or the live tree.

Follow-up after review: import-time flags are applied before the vendored
import and refused if `command_model` was already imported under different
values; scratch and result paths inside the workspace snapshot are rejected
before any directory is created; capture records the fitted prompt and the
tool schemas that were sent, and replay posts those.
