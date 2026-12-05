"""ASTRA_BIND_RELEVANT and ASTRA_OBLIGATION_REMINDER_ONLY (Wren, 25 Oct 2026).

A run binds to a claim only when it measures a quantity the claim states; an open obligation never skips her
hobby roll. Switches 0 = as before.
"""
import collections
import json
import os
import random

import continuity as C
import dream as D

CLAIMS = [
    {"id": "C28", "status": "hypothesis", "text": "Persistent homology of a noisy circle keeps one long H1 bar."},
    {"id": "C29", "status": "hypothesis",
     "text": "The box-counting dimension of the Sierpinski carpet with n_points=2048 deviates by less than 0.05."},
]
OPEN = ["C28", "C29"]


def _run(tmp_path, script):
    (tmp_path / "paper" / "artifacts" / "runs").mkdir(parents=True)
    (tmp_path / "paper" / "experiments").mkdir(parents=True)
    (tmp_path / "paper" / "experiments" / "exp_x.py").write_text(script, encoding="utf-8")
    (tmp_path / "paper" / "artifacts" / "runs" / "r.json").write_text(
        json.dumps({"name": "x", "status": "success", "script_path": "paper/experiments/exp_x.py"}), encoding="utf-8")
    return "paper/artifacts/runs/r.json"


def test_unrelated_run_binds_to_no_claim(tmp_path):
    ref = _run(tmp_path, "import numpy as np\nprint('Rounded:', [round(x, 3) for x in np.array([0.5, 1.234])])\n")
    assert C.relevant_open_claim("test_numpy_round", ref, CLAIMS, OPEN, str(tmp_path), was="C29") == ""


def test_related_run_binds_to_the_claim_stating_its_quantity(tmp_path):
    ref = _run(tmp_path, "from astra_tools.fractals import sierpinski, box_count_dimension\n"
                         "print('dim=', box_count_dimension(sierpinski(2048)))\n")
    assert C.relevant_open_claim("carpet_dim", ref, CLAIMS, OPEN, str(tmp_path)) == "C29"


def test_switches_default_off(monkeypatch):
    monkeypatch.delenv("ASTRA_BIND_RELEVANT", raising=False)
    monkeypatch.delenv("ASTRA_OBLIGATION_REMINDER_ONLY", raising=False)
    assert not C.bind_relevant_on() and not C.obligation_reminder_only_on()


class _Paper:
    _data = {"claims": CLAIMS}


def _gate(monkeypatch, tmp_path, on, si=None, n=200):
    monkeypatch.setenv("ASTRA_OBLIGATION_REMINDER_ONLY", "1" if on else "0")
    monkeypatch.setattr(D, "take_free_breath", lambda: False)
    monkeypatch.setattr(C.ContinuityLedger, "update_from_project",
                        lambda self, p, claims=None, persist=True: {"mode": "record_experiment", "claim_id": "C29",
                                                                    "experiment": "test_numpy_round"})
    S = D.Subconscious.__new__(D.Subconscious)
    S.brain = type("B", (), {})()
    S.brain.vessel = type("V", (), {"get_by_status": lambda self, s: {}})()
    S.brain.state = type("S", (), {"load_project": lambda self: {"title": "Sierpinski carpet box dimension",
                                                                 "origin": "directive", "history": []}})()
    S.brain.artificer = type("A", (), {"workspace": str(tmp_path)})()
    S._open_paper = lambda: _Paper()
    S._dream_batch_directive_outranks_inert = lambda p: D._EXTRACTED_FALL_THROUGH
    S._directive_waiting = lambda: ""
    S._pursue_hobby = lambda: "HOBBY"
    S._advance_project = lambda: "PROJECT"
    S._si_queue_head = lambda: si
    S._hobby_probability = lambda lo=0.1, hi=0.6: 0.25
    random.seed(3)
    return collections.Counter(S._dream_batch() for _ in range(n))


def test_obligation_skips_hobby_when_off(monkeypatch, tmp_path):
    assert _gate(monkeypatch, tmp_path, on=False) == {"PROJECT": 200}


def test_obligation_never_skips_hobby_when_on(monkeypatch, tmp_path):
    got = _gate(monkeypatch, tmp_path, on=True)
    assert got["HOBBY"] > 20 and got["PROJECT"] > 100
    got_si = _gate(monkeypatch, tmp_path, on=True, si={"task": "t"})
    assert got_si["HOBBY"] > 20
