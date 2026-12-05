"""Wren for Jasper, 1 Dec 2026: run3_data keeps a multi-line EXPERIMENT whole (joined with '; ') only when the AST is the same."""
import os, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evidence_training"))
import run3_data as r  # noqa: E402

def test_whole_experiment_joins_and_guards(monkeypatch):
    t = r._whole_experiment
    assert t("EXPERIMENT: a | import m", []) == "EXPERIMENT: a | import m"
    assert t("EXPERIMENT: a | import m", ["x=1", "print(x)"]) == "EXPERIMENT: a | import m; x=1; print(x)"
    assert t("EXPERIMENT: a | import m", ["x=1  # note", "# c", "print(x)"]) == "EXPERIMENT: a | import m; x=1; print(x)"
    assert t("EXPERIMENT: a | import m", ['s="a#b"', "print(s)"]) == 'EXPERIMENT: a | import m; s="a#b"; print(s)'
    assert t("EXPERIMENT: a | import m", ["for i in range(3):", "    print(i)"]) == ""
    assert t("EXPERIMENT: a | s='''", ["x'''"]) == ""
    assert t("RECORD: C1 | a | experiment | RESULT_REF: x", ["junk"]) == "RECORD: C1 | a | experiment | RESULT_REF: x"
    monkeypatch.setenv("ASTRA_RUN3_FULL_EXPERIMENT", "0")
    assert t("EXPERIMENT: a | import m", ["x=1"]) == "EXPERIMENT: a | import m"

def test_command_line_from_completion():
    pair = {"completion": "CLAIM: C2\nCOMMAND: EXPERIMENT: k | from f import a\nk=a(4)\nprint(k)"}
    assert r._command_line(pair) == "EXPERIMENT: k | from f import a; k=a(4); print(k)"
