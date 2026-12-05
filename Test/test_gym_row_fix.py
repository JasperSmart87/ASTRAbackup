"""Staged tests for the gym-row fix (NOT applied). STAGE_TARGET=new (default) tests the staged files, =pre the files as of 2 Dec.
Real data: the 83 frozen rows of gym trial 6 (sleep_train_8b_gymtrial6/runs/20261202-194309/pairs.jsonl)."""
import importlib.util, json, os, sys, types
from pathlib import Path
import pytest

ST = Path(__file__).resolve().parent
TARGET = "new"   # live files = the new versions
LIVE = Path(r"C:\Astra\ASTRA-main")
PAIRS = Path(r"C:\Astra\sleep_train_8b_gymtrial6\runs\20261202-194309\pairs.jsonl")
for p in (str(LIVE), str(LIVE / "evidence_training")):
    if p not in sys.path:
        sys.path.insert(0, p)


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m
    spec.loader.exec_module(m)
    return m


R3 = _load("run3_data_live", LIVE / "evidence_training" / "run3_data.py")
S8 = _load("s8_live", LIVE / "tools" / "sleep_train_8b.py")
ROWS = [json.loads(x) for x in PAIRS.read_text(encoding="utf-8").splitlines() if x.strip()]


def collisions(rows):
    d = {}
    for r in rows:
        if r.get("kind") == "replay":
            continue
        u, a = R3.supervised_texts(r)
        d.setdefault(u, set()).add(a.split("|")[0].strip()[:40])
    return sum(1 for v in d.values() if len({x.split(":")[1].strip()[:6] if ":" in x else x for x in v}) > 1)


def test_real_rows_have_contradicting_inputs_before_fix():
    """The defect on the real trial-6 rows: 11 identical inputs carry an EXPERIMENT and a RECORD answer."""
    assert collisions(ROWS) == 11
    assert sum(1 for r in ROWS if r["kind"] in ("experiment", "record")) == 55


def test_split_gives_one_target_per_input_on_real_rows(monkeypatch):
    monkeypatch.delenv("ASTRA_RECORD_STATE_SPLIT", raising=False)
    out = R3.split_record_states(ROWS)
    assert collisions(out) == 0
    assert len(out) == len(ROWS) == 83
    assert [r["completion"] for r in out] == [r["completion"] for r in ROWS]            # no completion changed
    assert sum(1 for r in out if r.get("state") == "pre_measurement") == 22            # the 22 EXPERIMENT rows
    assert all(r["kind"] != "record" or r.get("state") is None for r in out)
    for r in out:
        if r.get("state") == "pre_measurement":
            u, a = R3.supervised_texts(r)
            assert "TARGET: measurement_record" not in u and u.endswith("I am about to issue my next Architect command.")
            assert a.startswith("FINAL COMMAND: EXPERIMENT:")


def test_rebuild_report_synthetic_has_no_collision(monkeypatch):
    monkeypatch.delenv("ASTRA_RECORD_STATE_SPLIT", raising=False)
    pairs = [dict(prompt="Project: P | Step 2.\nLast action: x\nI am about to issue my next Architect command.",
                  completion="COMMAND: EXPERIMENT: curio_a1 | print(1)", command_line="EXPERIMENT: curio_a1 | print(1)",
                  claim_id="C1", run_id="e8ab34e1-ee71-40de-a2d4-13dd608714c5",
                  evidence_header="CLAIM: C1\nRUN: e8ab34e1-ee71-40de-a2d4-13dd608714c5\nMEASUREMENT: a=1 unit=u\nTARGET: measurement_record",
                  evidence_markers=["CLAIM: C1", "MEASUREMENT: a=1 unit=u"], kind="evidence")]
    rows = R3.rebuild_report(pairs, replay_path="")["rows"]
    assert {r["kind"] for r in rows} == {"experiment", "record"}
    assert collisions(rows) == (0 if TARGET == "new" else 1)


def test_switch_off_restores_old_rows(monkeypatch):
    monkeypatch.setenv("ASTRA_RECORD_STATE_SPLIT", "0")
    pairs = [dict(prompt="Project: P | Step 2.\nI am about to issue my next Architect command.", completion="COMMAND: EXPERIMENT: curio_a1 | print(1)",
                  command_line="EXPERIMENT: curio_a1 | print(1)", claim_id="C1", run_id="e8ab34e1-ee71-40de-a2d4-13dd608714c5",
                  evidence_header="CLAIM: C1\nMEASUREMENT: a=1 unit=u\nTARGET: measurement_record",
                  evidence_markers=["CLAIM: C1", "MEASUREMENT: a=1 unit=u"], kind="evidence")]
    rows = R3.rebuild_report(pairs, replay_path="")["rows"]
    assert collisions(rows) == 1 and not any(r.get("state") for r in rows)


# --------------------------------------------------------------- tokenizer-backed tests (real 8B tokenizer)
try:
    sys.path.insert(0, str(LIVE / "models"))
    import measure as M  # the isolated trial dir copy is not needed: BASE_DIR comes from the live measure module
    from transformers import AutoTokenizer
    TOK = AutoTokenizer.from_pretrained(M.BASE_DIR)
except Exception:  # noqa: BLE001
    try:
        sys.path.insert(0, r"C:\Astra\sleep_train_8b_gymtrial6")
        import measure as M
        from transformers import AutoTokenizer
        TOK = AutoTokenizer.from_pretrained(M.BASE_DIR)
    except Exception:  # noqa: BLE001
        TOK = None
needs_tok = pytest.mark.skipif(TOK is None, reason="8B tokenizer not available")


def _rocm():
    sys.modules["run3_data"] = R3                       # encode_row imports run3_data by name: use the target's
    return _load("rocm_live", LIVE / "tools" / "sleep_train_rocm.py")


def _examples(rows, seq=3072):
    rocm = _rocm()
    ex, kinds = [], []
    for r in rows:
        f, l = rocm.encode_row(TOK, r, seq)
        if f:
            ex.append((f, l)); kinds.append(r["kind"])
    return ex, kinds


@needs_tok
def test_keep_target_accepts_rekeyed_rows_and_all_83_encode(monkeypatch):
    monkeypatch.delenv("ASTRA_RECORD_STATE_SPLIT", raising=False)
    rows = R3.split_record_states(ROWS) if TARGET == "new" else ROWS
    ex, kinds = _examples(rows)
    assert len(ex) == 83 and sum(1 for k in kinds if k == "experiment") == 22


def _cuts(ex, seq):
    """(boundaries cutting a row, boundaries cutting inside a reply, label tokens whose prompt is in the previous sequence)"""
    pos, spans = 0, []
    for f, l in ex:
        spans.append((pos, pos + len(f), l)); pos += len(f)
    cuts = inside = orphan = 0
    for b in range(seq, pos, seq):
        for s, e, l in spans:
            if s < b < e:
                cuts += 1
                inside += 1 if l[b - s] != -100 else 0
                orphan += sum(1 for t in l[b - s:] if t != -100)
    return cuts, inside, orphan


@needs_tok
def test_packing_cuts_on_real_rows_before_and_after(monkeypatch):
    monkeypatch.delenv("ASTRA_PACK_WHOLE_ROWS", raising=False)
    monkeypatch.delenv("ASTRA_RECORD_STATE_SPLIT", raising=False)
    ex0, _ = _examples(ROWS)
    assert _cuts(ex0, 3072) == (15, 3, 1801)                      # trial 6 as it ran: stream chop, 15 cuts, 3 inside a reply
    rows = R3.split_record_states(ROWS) if TARGET == "new" else ROWS
    ex, _ = _examples(rows)
    if TARGET == "pre":
        assert len(S8.pack(ex, 3072)) == 16
        return
    seqs = S8.pack(ex, 3072)
    # whole rows: every sequence is a concatenation of complete rows
    row_lens = [len(f) for f, _ in ex]
    ends, acc = set(), 0
    for n in row_lens:
        acc += n; ends.add(acc)
    pos = 0
    for s, l in seqs:
        pos += len(s)
        assert pos in ends and len(s) <= 3072
    assert pos == sum(row_lens)
    assert sum(sum(1 for t in l if t != -100) for _, l in seqs) == sum(sum(1 for t in l if t != -100) for _, l in ex) == 9327
    assert len(seqs) >= 16


@needs_tok
def test_pack_switch_off_is_the_old_stream_chop(monkeypatch):
    monkeypatch.setenv("ASTRA_PACK_WHOLE_ROWS", "0")
    ex, _ = _examples(ROWS)
    pre = _load("s8_pre_cmp", Path(r"C:\Astra\backups\20261202-gym-row-fix\pre\sleep_train_8b.py"))
    assert S8.pack(ex, 3072) == pre.pack(ex, 3072)


def test_pack_whole_rows_never_splits_a_small_example_set():
    if TARGET == "pre":
        pytest.skip("staged function only")
    ex = [([1] * 5, [-100] * 3 + [7, 8]), ([2] * 5, [-100] * 3 + [9, 9]), ([3] * 5, [-100] * 3 + [4, 4])]
    out = S8.pack_whole_rows(ex, 8)
    assert [len(s) for s, _ in out] == [5, 5, 5]                 # 5+5 > 8: one row each, nothing cut
    assert [len(s) for s, _ in S8.pack_whole_rows(ex, 10)] == [10, 5]


