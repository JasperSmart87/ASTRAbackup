# Test results

From the repository root, Python 3.12.3:

```text
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s staging/evidence_training/tests
```

```text
Ran 38 tests in 5.805s
OK
```

The run-3 fixture (not the live 185-row file, which is not in this checkout)
drops 59 normalised duplicates, caps C29, and adds one RECORD row per kept
link. Before: C29 174, C1 3, C2 2, C10 2, C14 2, C18 2 (185). After dedupe:
C29 115 plus those other claims (126). After the cap and the RECORD rows:
C29 14, C1 6, C2 4, C10 4, C14 4, C18 4 (36). A replay file that can fill the
band adds 12 rows, 48 final, 25%.

Windows had already passed 23/23 on package `1be037d0` and then run the real
8B server. This tree is the delta for the five defects that run found. The
same 26 tests cover the earlier join rules plus:

- a patched `adapter_train.py` whose hash is not `e0d71835` still reaches the
  embedder function and fails closed on the missing model, not on the file hash
- server argv is `--host 127.0.0.1`, `--lora` twice, `--lora-init-without-apply`,
  and never `path:scale`
- the fake server receives three different `lora` arrays
- chat bodies use her system line, temperature 0, top_k 1, and a fixed seed
- a copy of the incumbent fails with `no gain`
- a refused connection is `not scored`, not a zero that can pass
- the server handle is stopped when the embedder fails after start

A later run, 20261109-104410, froze pairs without `evidence_markers` and the
gate refused her already-imported `experiment_receipts`. This tree keeps every
pair field when `ASTRA_EVIDENCE_TRAIN=1`, and loads private copies of the
handoff scorer without replacing her modules. 29 tests, OK.

The sleep file's pre-image is the live patched file. Its post-image is the
freeze change. `adapter_train.py` is unchanged. `skill_gate_8b.py` no longer
requires the public module names to be the handoff paths.

Previous note, still true for the files that were not edited then:

- `corpus.py` `e3f9cd3ebf7a403c7208ac8042ba1d5def5fe74ea2f7cf901822794e9fd788db`
- `omega_bridge.py` `abce12b8f762dded77e1ada0f43c3eda70d1779bcc6c383c13140df3bfe8e8c1`
- `dream_exec.py` `8afe42418e03b5cc73b00a31a1797c6eca9abdcb77f3fa398ac5a34134dd4bc0`
- `tools/adapter_train.py` `85dcad91f2a670c5f977874107d653715e74fef9fff26367d591f43759ecd79b`
- `tools/sleep_train_8b.py` `009c1662cbd6d01bc453a7e00c80e37622a2bc48fa60cdf5815e2f2b54e5c380`

The gate runs only inside sleep training when `ASTRA_8B_SKILL_GATE=1`. Her
main process does not need a labelled restart. The next sleep-training process
picks up `skill_gate_8b.py`.
