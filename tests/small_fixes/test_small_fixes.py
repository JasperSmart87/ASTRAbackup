"""Small-fixes batch (16 Oct 2026). Temp only: synthetic rows for the experiments
book, temp copies / in-memory arrays for the fractals. Nothing here writes to
her ledger, log, timeline, outbox, notes, Discord or webhook."""
import ast
import difflib
import os
import time

import numpy as np
import pytest

from conftest import B, ORIG, STAGED, load

DAY = 86400.0


# ------------------------------------------------------------------ helpers

def _tl_pair():
    return (load(os.path.join(ORIG, "timeline.py"), "sf_tl_orig"),
            load(os.path.join(STAGED, "timeline.py"), "sf_tl_staged"))


def _row(i, name, numbers, age_days, *, title="koch vs sierp", uses=("fractals.koch_curve",)):
    at = time.time() - age_days * DAY
    return {"id": f"m{i:04d}" + "0" * 28, "kind": "result", "name": name, "at": at,
            "numbers": list(numbers), "measurements": {}, "outcome": "success",
            "what": f"EXPERIMENT {name} ran: " + " | ".join(numbers[:4]),
            "project": {"title": title}, "refs": {"uses": list(uses)}}


def _her_koch_rows():
    """Shaped on her real koch results (14-15 Oct), oldest first, plus unrelated runs."""
    rows = [
        _row(1, "koch_vs_sierp", ["koch_dim=1.2699 sierp_dim=1.5637 delta=0.2939"], 1.5),
        _row(2, "koch_dim_test_n4", ["koch_dim_n4=1.2699 deviation_from_1.26=0.0099"], 1.2),
        _row(3, "koch_segment_test", [f"order={o} has_zero_len=False" for o in range(3, 9)], 0.9),
        _row(4, "validate_koch_dim", ["n=5 min_segment=2.0000 max_segment=2.0000",
                                      "box_dim=1.3130 drift_from_1.26=0.0530"], 0.88),
        _row(5, "koch_segment_test_high", ["order=9 has_zero_len=False"], 0.75),
    ]
    rows += [_row(10 + k, f"helix_betti_{k}", [f"b0={k} b1=0"], 0.5, title="helix noise",
                  uses=("fractals.helix",))
             for k in range(6)]
    return rows


def _book(mod, rows, monkeypatch, about="koch", limit=3):
    monkeypatch.setattr(mod, "moments", lambda *a, **k: list(rows))
    got_rows, lines, total = mod.experiments_book(about, limit)
    return [m["name"] for m in got_rows], lines, total


# ------------------------------------------------------------------ 1. experiments ranking

def test_exp_rank_off_is_exactly_old(monkeypatch):
    old, new = _tl_pair()
    rows = _her_koch_rows()
    for about, limit in (("koch", 3), ("koch", 5), ("helix", 2), ("", 3), ("sierp dimension", 4)):
        for val in (None, "0", "", "yes"):
            if val is None:
                monkeypatch.delenv("ASTRA_TIMELINE_EXP_RANK", raising=False)
            else:
                monkeypatch.setenv("ASTRA_TIMELINE_EXP_RANK", val)
            assert _book(new, rows, monkeypatch, about, limit) == _book(old, rows, monkeypatch, about, limit)


def test_exp_rank_old_buries_her_koch_numbers(monkeypatch):
    """The live failure, reproduced: limit 3 shows the newer runs without measurements."""
    old, _new = _tl_pair()
    names, lines, _ = _book(old, _her_koch_rows(), monkeypatch)
    assert "koch_vs_sierp" not in names
    assert not any("1.5637" in ln for ln in lines)


def test_exp_rank_on_puts_measured_results_first(monkeypatch):
    _old, new = _tl_pair()
    monkeypatch.setenv("ASTRA_TIMELINE_EXP_RANK", "1")
    names, lines, total = _book(new, _her_koch_rows(), monkeypatch)
    assert total == 11
    assert set(names) == {"koch_vs_sierp", "koch_dim_test_n4", "validate_koch_dim"}
    body = "\n".join(lines)
    assert "1.2699" in body and "1.5637" in body and "1.3130" in body
    assert "has_zero_len" not in body
    # with room, the settings/check-only runs follow the measured ones, still relevant only
    names5, _l, _t = _book(new, _her_koch_rows(), monkeypatch, limit=5)
    assert names5[:3] == names and set(names5[3:]) == {"koch_segment_test", "koch_segment_test_high"}
    assert not any(n.startswith("helix") for n in names5)


def test_exp_rank_dedupes_near_identical_keeping_newest(monkeypatch):
    _old, new = _tl_pair()
    monkeypatch.setenv("ASTRA_TIMELINE_EXP_RANK", "1")
    rows = _her_koch_rows()
    rows.append(_row(30, "koch_dim_test_n4", ["koch_dim_n4=1.2699 deviation_from_1.26=0.0099"], 0.2))
    rows.append(_row(31, "koch_vs_sierp_rerun", ["koch_dim=1.2699 sierp_dim=1.5637 delta=0.2939"], 0.1))
    monkeypatch.setattr(new, "moments", lambda *a, **k: list(rows))
    picked, lines, _ = new.experiments_book("koch", 4)
    ids = [m["id"][:5] for m in picked]
    names = [m["name"] for m in picked]
    assert names.count("koch_dim_test_n4") == 1 and "m0030" in ids and "m0002" not in ids
    assert sum(1 for n in names if n.startswith("koch_vs_sierp")) == 1 and "m0031" in ids
    assert "validate_koch_dim" in names


def test_exp_rank_labels_and_settings_are_not_measurements():
    _old, new = _tl_pair()
    mv = new._measured_values
    assert mv({"numbers": ["box_dim=1.3130 drift_from_1.26=0.0530"]}) == [1.313, 0.053]
    assert mv({"numbers": ["order=9 has_zero_len=False"]}) == []
    assert mv({"numbers": ["order=3 seed=0 n_points=10000"]}) == []
    assert mv({"numbers": ["koch_dim=1.2699 sierp_dim=1.5637 delta=0.2939"]}) == [1.2699, 1.5637, 0.2939]
    assert mv({"numbers": ["order=9 has_zero_len=False"], "measurements": {"elapsed_s": 1.43}}) == []
    assert mv({"numbers": ["v=nan inf"]}) == []


def test_exp_rank_fills_with_unmeasured_and_never_more_than_limit(monkeypatch):
    _old, new = _tl_pair()
    monkeypatch.setenv("ASTRA_TIMELINE_EXP_RANK", "1")
    rows = [_row(1, "koch_a", ["order=4 ok=True"], 1), _row(2, "koch_b", ["order=5 ok=True"], 0.5),
            _row(3, "koch_c", ["koch_dim=1.27"], 2)]
    names, _l, _t = _book(new, rows, monkeypatch, limit=2)
    assert names[0] == "koch_c" and len(names) == 2
    assert _book(new, rows, monkeypatch, about="nothing_matches_this", limit=2)[0] == []


def test_timeline_change_is_guarded_additions_only():
    o = open(os.path.join(ORIG, "timeline.py"), encoding="utf-8").read().splitlines()
    s = open(os.path.join(STAGED, "timeline.py"), encoding="utf-8").read().splitlines()
    removed = [ln[1:] for ln in difflib.unified_diff(o, s, lineterm="", n=0)
               if ln.startswith("-") and not ln.startswith("---")]
    assert removed == ["    if about:"]            # became: if about and opt_in(...) / elif about:
    src = "\n".join(s)
    assert 'SW_EXP_RANK = "ASTRA_TIMELINE_EXP_RANK"' in src
    assert "    if about and opt_in(SW_EXP_RANK):" in src and "    elif about:" in src


# ------------------------------------------------------------------ 2. menger_sponge

def _fr_pair():
    return (load(os.path.join(ORIG, "astra_tools", "fractals.py"), "sf_fr_orig"),
            load(os.path.join(STAGED, "astra_tools", "fractals.py"), "sf_fr_staged"))


def test_menger_old_crash_reproduced_and_kept_when_off(monkeypatch):
    old, new = _fr_pair()
    for mod in (old, new):
        with pytest.raises(AttributeError, match="'list' object has no attribute 'shape'"):
            mod.menger_sponge(order=3, noise_scales=[0.05, 0.2])
    monkeypatch.setenv("ASTRA_TOOLS_MENGER_FIX", "0")
    with pytest.raises(AttributeError, match="shape"):
        new.menger_sponge(order=3, noise_scales=[0.05, 0.2])
    for order in range(4):                         # off: same output as the old body
        a, b = old.menger_sponge(order=order), new.menger_sponge(order=order)
        assert np.array_equal(np.asarray(a), np.asarray(b))
    # the old body ignores order beyond 1 (documented root cause)
    assert len(old.menger_sponge(order=1)) == len(old.menger_sponge(order=3)) == 208


def test_menger_fixed_geometry(monkeypatch):
    _old, new = _fr_pair()
    monkeypatch.setenv("ASTRA_TOOLS_MENGER_FIX", "1")
    counts = {o: new.menger_sponge(order=o).shape for o in range(4)}
    assert counts == {0: (8, 3), 1: (64, 3), 2: (896, 3), 3: (15616, 3)}
    p2 = new.menger_sponge(order=2)
    assert p2.min() == 0.0 and p2.max() == 1.0
    # the centre and the face-centre sub-cubes are empty: no corner strictly inside them
    third = np.all((p2 > 1 / 3 + 1e-9) & (p2 < 2 / 3 - 1e-9), axis=1)
    assert not third.any()
    # points strictly inside a level-1 cube exist for the 20 kept cubes only
    s3 = p2 * 3
    inner = p2[np.all(np.abs(s3 - np.round(s3)) > 1e-6, axis=1)]
    cells = {tuple(c) for c in np.floor(inner * 3).astype(int)}
    assert len(cells) == 20
    assert all(sum(1 for x in c if x == 1) <= 1 for c in cells)


def test_menger_noise_scales_work_and_are_reproducible(monkeypatch):
    _old, new = _fr_pair()
    monkeypatch.setenv("ASTRA_TOOLS_MENGER_FIX", "1")
    clean = new.menger_sponge(order=2)
    np.random.seed(7)
    a = new.menger_sponge(order=2, noise_scales=[0.05, 0.2])
    np.random.seed(7)
    b = new.menger_sponge(order=2, noise_scales=[0.05, 0.2])
    assert a.shape == clean.shape and np.array_equal(a, b) and np.isfinite(a).all()
    spread = float(np.std(a - clean))
    assert 0.15 < spread < 0.26                     # sqrt(0.05**2 + 0.2**2) = 0.206
    np.random.seed(1)
    s = new.menger_sponge(order=1, noise_scales=0.1)
    assert s.shape == (64, 3) and not np.array_equal(s, new.menger_sponge(order=1))
    assert np.array_equal(new.menger_sponge(order=1, noise_scales=[]), new.menger_sponge(order=1))
    assert np.array_equal(new.menger_sponge(order=1, noise_scales=[0.0]), new.menger_sponge(order=1))


def test_menger_bad_input_raises_clearly_never_swallowed(monkeypatch):
    _old, new = _fr_pair()
    monkeypatch.setenv("ASTRA_TOOLS_MENGER_FIX", "1")
    cases = [((5, None), ValueError, "20\\*\\*5"), ((-1, None), ValueError, ">= 0"),
             ((2.5, None), TypeError, "order must be an int"), ((True, None), TypeError, "order"),
             ((2, [-0.1]), ValueError, ">= 0"), ((2, [float("nan")]), ValueError, "finite"),
             ((2, "x"), TypeError, "noise scale"), ((2, [0.1, "a"]), TypeError, "noise scale"),
             ((2, object()), TypeError, "noise_scales must be")]
    for args, exc, msg in cases:
        with pytest.raises(exc, match=msg):
            new.menger_sponge(*args)


def test_fractals_change_is_one_new_function_and_a_guard():
    o_src = open(os.path.join(ORIG, "astra_tools", "fractals.py"), encoding="utf-8").read()
    s_src = open(os.path.join(STAGED, "astra_tools", "fractals.py"), encoding="utf-8").read()
    o_defs = {n.name: ast.dump(n) for n in ast.parse(o_src).body if isinstance(n, ast.FunctionDef)}
    s_tree = ast.parse(s_src)
    s_defs = {n.name: n for n in s_tree.body if isinstance(n, ast.FunctionDef)}
    assert set(s_defs) - set(o_defs) == {"_menger_sponge_fixed"}
    for name, dump in o_defs.items():
        if name != "menger_sponge":
            assert ast.dump(s_defs[name]) == dump, name
    # menger_sponge: same signature and docstring, the old body after a two-statement guard
    s_m = s_defs["menger_sponge"]
    o_m = next(n for n in ast.parse(o_src).body if isinstance(n, ast.FunctionDef) and n.name == "menger_sponge")
    assert ast.dump(s_m.args) == ast.dump(o_m.args) and ast.dump(s_m.body[0]) == ast.dump(o_m.body[0])
    assert [ast.dump(x) for x in s_m.body[3:]] == [ast.dump(x) for x in o_m.body[1:]]
    guard = ast.unparse(ast.Module(body=s_m.body[1:3], type_ignores=[]))
    assert "ASTRA_TOOLS_MENGER_FIX" in guard and "== '1'" in guard


# ------------------------------------------------------------------ files

def test_staged_files_keep_line_endings_no_bom_and_compile():
    for rel in ("timeline.py", os.path.join("astra_tools", "fractals.py")):
        o = open(os.path.join(ORIG, rel), "rb").read()
        s = open(os.path.join(STAGED, rel), "rb").read()
        assert not s.startswith(b"\xef\xbb\xbf"), rel
        o_crlf, s_crlf = o.count(b"\r\n"), s.count(b"\r\n")
        o_lf, s_lf = o.count(b"\n") - o_crlf, s.count(b"\n") - s_crlf
        assert (o_crlf == 0) == (s_crlf == 0) and (o_lf == 0) == (s_lf == 0), rel
        compile(s, rel, "exec")
