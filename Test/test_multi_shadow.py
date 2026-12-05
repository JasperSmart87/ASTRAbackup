"""
D3 foundation: lock down tools/multi_shadow.race() — the deterministic core of
competitive ("distributed") self-improvement. It races N candidate patches
against the baseline and promotes the best by eval delta.

These tests exercise the REAL apply/compile/restore + winner-selection logic on a
throwaway target file, with the eval scripted (monkeypatched) so they're fast and
deterministic and never run the heavy suite or touch a real module. dry_run=True
everywhere, so nothing is ever promoted or written to history.
"""
from __future__ import annotations

import atexit
import importlib.util
import os
import sys

import pytest

@pytest.fixture(autouse=True)
def _fix175_gate_off(monkeypatch):
    """fix175: this file tests the legacy write path itself; the self-edit gate (ASTRA_SELF_EDIT_GATE,
    default on) holds these writes for Jasper and is covered by tests/test_fix175.py."""
    monkeypatch.setenv("ASTRA_SELF_EDIT_GATE", "0")



def _repo_root():
    """Repo root, regardless of where this test file lives.

    The suite moved from the repo root into Test/ on 2026-08-03, so
    dirname(__file__) is no longer the root. pytest.ini marks it.
    """
    import os as _o
    _d = _o.path.dirname(_o.path.abspath(__file__))
    while not _o.path.exists(_o.path.join(_d, "pytest.ini")) and _o.path.dirname(_d) != _d:
        _d = _o.path.dirname(_d)
    return _d

HERE = _repo_root()
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not os.path.exists(os.path.join(HERE, "pytest.ini")) and os.path.dirname(HERE) != HERE:
    HERE = os.path.dirname(HERE)
def _pick_target_rel():
    """Throwaway target, created/removed per test. The canonical fixed name is
    preferred, but this mount can grow ghost dentries (stat succeeds, open
    raises ENOENT -- observed live 2026-07-09 on the sandbox mount); if the
    fixed name is unopenable we fall back to a pid-unique name so a broken
    cache entry can never fail the gate. (E-P3-19 environment hardening.)"""
    base = "tools/_ms_selftest_target.py"
    probe = os.path.join(HERE, base)
    try:
        with open(probe, "w", encoding="utf-8") as _f:
            _f.write("")
    except OSError:
        return f"tools/_ms_selftest_target_{os.getpid()}.py"
    # The probe only had to prove the name is openable. Leaving it behind meant
    # an empty tools/_ms_selftest_target.py appeared in `git status` after every
    # eval run -- import-time debris, which no test teardown ever reached
    # because it was created before any test ran. _mk_target recreates it when a
    # test actually needs it.
    try:
        os.remove(probe)
    except OSError:
        pass
    return base


_TARGET_REL = _pick_target_rel()


# Backstop: a test that fails before its own _cleanup must not leak the target
# into the working tree either.
@atexit.register
def _drop_target_at_exit():
    try:
        os.remove(os.path.join(HERE, _TARGET_REL))
    except OSError:
        pass


def _load_multi_shadow():
    p = os.path.join(HERE, "tools", "multi_shadow.py")
    spec = importlib.util.spec_from_file_location("multi_shadow_under_test", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    # Hermetic report: never write the real tools/multi_shadow_report.json
    # from tests (and the real path can carry a ghost dentry on this mount --
    # see _pick_target_rel docstring).
    import pathlib, tempfile
    m.REPORT_FILE = pathlib.Path(tempfile.gettempdir()) / (
        f"_ms_selftest_report_{os.getpid()}.json")
    return m


def _mk_target(content="x = 1\n"):
    path = os.path.join(HERE, _TARGET_REL)
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)
    return path


def _cleanup(ms):
    for p in (os.path.join(HERE, _TARGET_REL), str(ms.REPORT_FILE)):
        try:
            os.remove(p)
        except OSError:
            pass


def _scripted_eval(scores):
    """Return a _run_eval stand-in that yields the next score on each call."""
    it = iter(scores)
    def _fake():
        return {"score": next(it), "passed": 0, "total": 0}
    return _fake


def test_race_promotes_best_delta_candidate():
    ms = _load_multi_shadow()
    _mk_target("x = 1\n")
    try:
        cands = [
            {"target_file": _TARGET_REL, "old_text": "x = 1", "new_text": "x = 2",
             "description": "improver", "_source": "c_improve.json"},
            {"target_file": _TARGET_REL, "old_text": "x = 1", "new_text": "x = 0",
             "description": "regressor", "_source": "c_regress.json"},
            {"target_file": _TARGET_REL, "old_text": "x = 1", "new_text": "x = (",
             "description": "broken", "_source": "c_broken.json"},
        ]
        ms._load_candidates = lambda _d: cands
        # baseline 0.90, improver 1.00 (+0.10), regressor 0.80 (-0.10); broken never eval'd
        ms._run_eval = _scripted_eval([0.90, 1.00, 0.80])
        report = ms.race("ignored", dry_run=True)

        assert report["status"] == "winner_found"
        assert report["winner"] == "c_improve.json"
        assert report["promoted"] is False          # dry-run never mutates
        statuses = {c.get("file"): c.get("status") for c in report["candidates"]}
        assert statuses["c_broken.json"] == "compile_fail"
        # target file restored to original after the race
        assert open(os.path.join(HERE, _TARGET_REL), encoding="utf-8").read() == "x = 1\n"
    finally:
        _cleanup(ms)


def test_race_no_winner_when_all_regress():
    ms = _load_multi_shadow()
    _mk_target("x = 1\n")
    try:
        cands = [
            {"target_file": _TARGET_REL, "old_text": "x = 1", "new_text": "x = 2",
             "description": "regress-a", "_source": "a.json"},
            {"target_file": _TARGET_REL, "old_text": "x = 1", "new_text": "x = 3",
             "description": "regress-b", "_source": "b.json"},
        ]
        ms._load_candidates = lambda _d: cands
        ms._run_eval = _scripted_eval([0.95, 0.90, 0.50])   # both below baseline
        report = ms.race("ignored", dry_run=True)
        assert report["status"] == "no_winner"
        assert report["winner"] is None
        assert report["promoted"] is False
    finally:
        _cleanup(ms)


def test_race_errors_on_empty_candidate_set():
    ms = _load_multi_shadow()
    ms._load_candidates = lambda _d: []
    report = ms.race("ignored", dry_run=True)
    assert report["status"] == "error"
