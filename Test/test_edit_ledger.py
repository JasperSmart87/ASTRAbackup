# -*- coding: utf-8 -*-
"""U2 causal edit ledger — PLAN_BEYOND_AASI_2026-07-30.

Acceptance (plan): ledger accumulates accepted + rejected rows; rejects are
the more valuable half. multi_shadow records every candidate; self_checkpoint
records commit / regress outcomes.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not (ROOT / "pytest.ini").exists() and ROOT != ROOT.parent:
    ROOT = ROOT.parent
TOOLS = ROOT / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import edit_ledger as el  # noqa: E402
import pytest

@pytest.fixture(autouse=True)
def _fix175_gate_off(monkeypatch):
    """fix175: this file tests the legacy write path itself; the self-edit gate (ASTRA_SELF_EDIT_GATE,
    default on) holds these writes for Jasper and is covered by tests/test_fix175.py."""
    monkeypatch.setenv("ASTRA_SELF_EDIT_GATE", "0")



class EditLedgerCore(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.mkdtemp()
        self.path = Path(self.td) / "edit_ledger.jsonl"

    def test_build_row_derives_fields(self):
        row = el.build_row(
            target_file="continuity.py",
            description="add defensive guard for ImportError",
            old_text="x = 1\n",
            new_text="x = 1\nif x:\n    pass\n",
            actual_delta=0.0,
            accepted=False,
            author="test",
            source="unit",
        )
        self.assertEqual(row["module_class"], "obligation")
        self.assertEqual(row["edit_kind"], "guard_added")
        self.assertGreaterEqual(row["lines_changed"], 1)
        self.assertGreaterEqual(row["blast_radius"], 0.0)
        self.assertLessEqual(row["blast_radius"], 1.0)
        self.assertFalse(row["accepted"])
        self.assertIsNone(row["predicted_delta"])

    def test_append_and_load(self):
        el.append_row(
            path=self.path,
            target_file="outcome.py",
            description="tighten score clamp",
            old_text="return s",
            new_text="return max(0.0, min(1.0, s))",
            actual_delta=0.0,
            accepted=True,
            author="test",
            source="unit",
            status="committed",
            pre_score=1.0,
            post_score=1.0,
        )
        el.append_row(
            path=self.path,
            target_file="outcome.py",
            description="bad patch",
            old_text="a",
            new_text="b",
            actual_delta=-0.01,
            accepted=False,
            author="test",
            source="unit",
            status="regressed",
            pre_score=1.0,
            post_score=0.99,
        )
        rows = el.load_rows(self.path)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["module_class"], "scoring")
        s = el.summary(self.path)
        self.assertEqual(s["n"], 2)
        self.assertEqual(s["n_accepted"], 1)
        self.assertEqual(s["n_rejected"], 1)
        self.assertEqual(s["rejected_fraction"], 0.5)

    def test_multi_shadow_race_records_rejects_and_winner(self):
        report = {
            "baseline": 1.0,
            "promoted": True,
            "winner": "cand_good.json",
            "candidates": [
                {
                    "file": "cand_good.json",
                    "target": "outcome.py",
                    "description": "add guard",
                    "status": "evaluated",
                    "score": 1.0,
                    "delta": 0.002,
                    "old_text": "return s",
                    "new_text": "return max(0.0, s)",
                },
                {
                    "file": "cand_bad.json",
                    "target": "outcome.py",
                    "description": "docstring tweak",
                    "status": "evaluated",
                    "score": 1.0,
                    "delta": 0.0,
                    "old_text": '"""x"""',
                    "new_text": '"""y"""',
                },
                {
                    "file": "cand_skip.json",
                    "target": "missing.py",
                    "description": "no match",
                    "status": "skip",
                    "reason": "old_text not found",
                    "old_text": "nope",
                    "new_text": "yep",
                },
            ],
        }
        written = el.record_multi_shadow_race(report, path=self.path)
        self.assertEqual(len(written), 3)
        accepted = [r for r in written if r.get("accepted")]
        rejected = [r for r in written if not r.get("accepted")]
        self.assertEqual(len(accepted), 1)
        self.assertEqual(accepted[0]["status"], "promoted")
        self.assertEqual(len(rejected), 2)
        # Rejects must dominate when N>1 race loses most candidates
        self.assertGreaterEqual(len(rejected), len(accepted))
        s = el.summary(self.path)
        self.assertEqual(s["n"], 3)
        self.assertGreaterEqual(s["rejected_fraction"], 0.5)

    def test_checkpoint_outcome_accepted_and_rejected(self):
        el.record_checkpoint_outcome(
            path=self.path,
            target_file="continuity.py",
            description="fix loop",
            pre_score=1.0,
            post_score=1.0,
            accepted=True,
            status="committed",
        )
        el.record_checkpoint_outcome(
            path=self.path,
            target_file="continuity.py",
            description="broke suite",
            pre_score=1.0,
            post_score=0.9,
            accepted=False,
            status="regressed",
        )
        rows = el.load_rows(self.path)
        self.assertEqual(len(rows), 2)
        self.assertTrue(rows[0]["accepted"])
        self.assertFalse(rows[1]["accepted"])
        self.assertAlmostEqual(rows[1]["actual_delta"], -0.1)

    def test_classify_edit_kinds(self):
        self.assertEqual(
            el.classify_edit_kind("add defensive guard", "a", "b"),
            "guard_added",
        )
        self.assertEqual(
            el.classify_edit_kind("update docstring note", "a", "b"),
            "docstring",
        )
        self.assertEqual(el.classify_edit_kind("x", "", "new body"), "addition")
        self.assertEqual(el.classify_edit_kind("x", "old body", ""), "deletion")


class MultiShadowIntegration(unittest.TestCase):
    """Ensure multi_shadow.race calls the ledger (monkeypatched eval)."""

    def test_race_writes_ledger_rows(self):
        import multi_shadow as ms

        td = tempfile.mkdtemp()
        cand_dir = Path(td) / "cands"
        cand_dir.mkdir()
        # Use a real tiny target under tools/ that exists in project
        target_rel = "tools/_ms_selftest_target.py"
        target_path = ROOT / target_rel
        # Remember whether WE made it: the finally below restored its
        # contents but never removed the file, so a run that created it
        # left it in the working tree for good.
        _we_created_it = not target_path.is_file()
        if _we_created_it:
            target_path.write_text("# u2 selftest target\nVALUE = 1\n", encoding="utf-8")
        original = target_path.read_text(encoding="utf-8")
        old = "VALUE = 1"
        if old not in original:
            # make a known anchor
            original = original.rstrip() + "\nVALUE = 1\n"
            target_path.write_text(original, encoding="utf-8")

        # Two candidates: one no-op-ish, one same (won't beat margin) — still logged
        (cand_dir / "a.json").write_text(json.dumps({
            "target_file": target_rel,
            "old_text": "VALUE = 1",
            "new_text": "VALUE = 1",
            "description": "noop candidate",
        }), encoding="utf-8")
        (cand_dir / "b.json").write_text(json.dumps({
            "target_file": target_rel,
            "old_text": "VALUE = 1",
            "new_text": "VALUE = 2",
            "description": "change value",
        }), encoding="utf-8")

        ledger = Path(td) / "ledger.jsonl"
        # Point edit_ledger at temp path
        real_path = el.LEDGER_PATH
        real_record = el.record_multi_shadow_race

        def _record(report, **kw):
            # Drop any path the caller passed. multi_shadow forwards
            # ASTRA_EDIT_LEDGER_PATH when it is set -- which conftest now does
            # for the whole session -- and this stub exists precisely to send
            # the rows to ITS ledger, so it wins that argument rather than
            # colliding with it.
            kw.pop("path", None)
            return real_record(report, path=ledger, **kw)

        # Stub eval to constant so race is fast
        def _fake_eval():
            return {"score": 1.0, "passed": 10, "total": 10}

        old_eval = ms._run_eval
        old_report = ms.REPORT_FILE
        try:
            ms._run_eval = _fake_eval  # type: ignore
            ms.REPORT_FILE = Path(td) / "report.json"
            # Patch import path used inside race
            import edit_ledger as el_mod
            el_mod.record_multi_shadow_race = _record  # type: ignore
            # Also ensure multi_shadow's delayed import picks our patched fn
            sys.modules["edit_ledger"] = el_mod
            report = ms.race(str(cand_dir), dry_run=True)
            self.assertIn(report.get("status"), {"no_winner", "winner_found"})
            rows = el.load_rows(ledger)
            # At least the evaluated candidates should be present
            self.assertGreaterEqual(len(rows), 1)
            # All dry-run → none accepted (promoted false)
            self.assertTrue(all(not r.get("accepted") for r in rows))
        finally:
            ms._run_eval = old_eval  # type: ignore
            ms.REPORT_FILE = old_report
            el_mod.record_multi_shadow_race = real_record  # type: ignore
            # Put the target back exactly as we found it -- including not
            # at all, if it did not exist before this test ran.
            try:
                if _we_created_it:
                    target_path.unlink()
                else:
                    target_path.write_text(original, encoding="utf-8")
            except OSError:
                pass


if __name__ == "__main__":
    unittest.main()
