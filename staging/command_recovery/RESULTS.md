# Test results

Commands, from `staging/command_recovery`:

```text
PYTHONDONTWRITEBYTECODE=1 python -m pytest tests
PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -s tests
```

This machine: Python 3.12.3, pytest 9.2.0 with pytest-subtests.

Clean shell, before the `--line` test:

```text
32 passed, 51 subtests passed
```

After the `--line` fix, from `staging/command_recovery`:

```text
python3 -m pytest tests --override-ini addopts=
python3 -m unittest discover -s tests
```

```text
33 passed
Ran 33 tests
OK
```

`RecordLineTests` reads row 2 of a two-row JSONL file. The selected row is
parsed, so `data` is assigned. The 51 subtests inside the earlier 32 functions
were not recounted.

## What "7 failed, 21 passed" was

Reproduced here before the isolation fix, with only these inherited values:

```text
ASTRA_SELF_MODEL=1
ASTRA_EXP_NAME_ONLY_OWN_CODE=1
ASTRA_EXP_TRUE_FACTS=1
ASTRA_RECORD_PARSE_SOFT=1
```

pytest-subtests printed:

```text
7 failed, 21 passed, 49 subtests passed
```

That is not a second test count. The 26 functions were 5 failed and 21 passed.
The 5 were `test_matrix_and_flags` plus four replay tests. Inside the matrix,
2 of 51 subtests failed (`name_only_off`, `record_missing_raises`) and 49
passed. pytest-subtests adds those 2 `SUBFAILED` lines to the "failed" tally
and also fails the parent function, so the headline is 5 + 2 = 7. 49 + 2 = 51
subtests. 21 + 5 = 26 functions.

`ASTRA_EXP_NAME_ONLY_OWN_CODE=1` attached candidate code in `name_only_off`.
`ASTRA_RECORD_PARSE_SOFT=1` turned the missing-field `RECORD` into a preflight
result instead of `ReceiptError`. `ASTRA_SELF_MODEL=1` was already imported
into `KNOWN_VERBS`, so replay's expectation of an unset import-time flag
failed. `ASTRA_EXP_TRUE_FACTS=1` changed both the old slice and the resolver
the same way, so it did not by itself fail a parity subtest.

The same polluted command after this change:

```text
32 passed, 51 subtests passed
```

The suite drops inherited `ASTRA_*` names before `command_model` is imported.
Each differential case then sets an explicit call-time baseline instead of
leaving leftover switches in force. A fresh interpreter also runs the
jaspie-observed snapshot: `ASTRA_SELF_MODEL`, `ASTRA_EXP_NAME_ONLY_OWN_CODE`,
and `ASTRA_EXP_TRUE_FACTS` are `"1"`; `ASTRA_RESOLVE_FINAL_COMMAND`,
`ASTRA_CAPTURE_RAW_ANSWERS`, `ASTRA_JSON_CMD_SHAPES`, and
`ASTRA_ARCH_PROSE_FIRST` are unset. Unset prose-first stays on because that is
`her_way`'s default. Unset `ASTRA_RECORD_PARSE_SOFT` still raises. That run is
not a claim of full live parity: the critic and the gates between recovery and
preflight are still absent, and no historical raw answers exist.

Not run, and not claimed:

* import of this package inside the live Astra process
* hash of the live tree before and after
* replay of the 22 logged architect prompts
* any GPU, Windows, thermal, or model-server run from this environment
* parity with historical cycles

Windows recheck of this package is the command above, with the user
environment left as it is, and without applying the dream patch.

The patch was syntax-checked against dream.py sha256
`117664a5752cf33b0aeecfd9eae917b5df259f88a3d74c16ee944d32eaf5a471`.
It was not written onto the repository root or the live tree.
