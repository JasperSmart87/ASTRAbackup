# -*- coding: utf-8 -*-
"""Gradient A1: optimizer must not own the grader."""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import MagicMock

HERE = Path(__file__).resolve().parent
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not (HERE / "pytest.ini").exists() and HERE != HERE.parent:
    HERE = HERE.parent


def _load_dream_exec_mixin():
    # Import ChainExecutorMixin without full dream cycle
    sys.path.insert(0, str(HERE))
    from dream_exec import ChainExecutorMixin
    return ChainExecutorMixin


class GraderImmutable(unittest.TestCase):
    def setUp(self):
        Mixin = _load_dream_exec_mixin()
        self.ex = Mixin.__new__(Mixin)
        self.ex._root = str(HERE)
        self.ex.brain = MagicMock()

    def test_deny_list_contains_grader_files(self):
        denied = self.ex._SI_DENY_TARGETS
        for f in (
            "tools/self_eval.py",
            "tools/self_checkpoint.py",
            "tools/self_eval_baseline.json",
            "tools/self_eval_astra_ext.json",
        ):
            self.assertIn(f, denied)

    def test_is_denied_self_eval(self):
        self.assertTrue(self.ex._si_is_denied("tools/self_eval.py"))
        self.assertTrue(self.ex._si_is_denied("./tools/self_eval.py"))
        self.assertTrue(self.ex._si_is_denied("tools/self_checkpoint.py"))
        self.assertFalse(self.ex._si_is_denied("continuity.py"))
        self.assertFalse(self.ex._si_is_denied("coping.py"))

    def test_effective_whitelist_never_includes_denied(self):
        wl = self.ex._si_effective_whitelist()
        for f in wl:
            self.assertFalse(
                self.ex._si_is_denied(f),
                msg=f"{f} must not appear in effective whitelist",
            )
        self.assertNotIn("tools/self_eval.py", wl)
        self.assertNotIn("tools/self_checkpoint.py", wl)

    def test_approved_whitelist_has_no_self_eval(self):
        path = HERE / "tools" / "approved_whitelist.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        names = [
            (e.get("file") if isinstance(e, dict) else str(e))
            for e in data
        ]
        self.assertFalse(any("self_eval.py" in n for n in names))

    def test_whitelist_entries_marked_revalidate(self):
        path = HERE / "tools" / "approved_whitelist.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        for e in data:
            if isinstance(e, dict):
                self.assertTrue(e.get("revalidate"), msg=e)


class TrustZeroDelta(unittest.TestCase):
    def test_zero_delta_does_not_count_toward_trust(self):
        p = HERE / "tools" / "self_checkpoint.py"
        spec = importlib.util.spec_from_file_location("sc_a3", p)
        sc = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sc)
        with tempfile.TemporaryDirectory() as td:
            hist = Path(td) / "h.json"
            # 11 zero-delta mods (the live pathology) + 2 positive
            recs = [{"delta": 0.0, "description": f"noop{i}"} for i in range(11)]
            # B3: only author=astra counts; zero-delta still neutral
            recs += [{"delta": 0.01, "description": "real1", "author": "astra"},
                     {"delta": 0.02, "description": "real2", "author": "astra"},
                     {"delta": 0.05, "description": "human", "author": "human"}]
            hist.write_text(json.dumps(recs), encoding="utf-8")
            sc.HISTORY_FILE = hist
            level, successful = sc._compute_trust_level()
            self.assertEqual(len(successful), 2)
            thr = sc.TRUST_EXPANSION_THRESHOLD
            self.assertEqual(level, 2 // thr)  # 0 if thr=3


class NoopPatch(unittest.TestCase):
    def test_docstring_only_is_noop(self):
        p = HERE / "tools" / "self_checkpoint.py"
        spec = importlib.util.spec_from_file_location("sc_a4", p)
        sc = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sc)
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "mod.py"
            old = '"""old doc"""\n\ndef f():\n    return 1\n'
            new = '"""new doc only"""\n\ndef f():\n    return 1\n'
            f.write_text(new, encoding="utf-8")
            # mock git show
            sc._git_available = lambda: True  # type: ignore
            sc._git = lambda *a: (0, old)  # type: ignore
            snap = {
                "target_file": str(f),
                "pre_commit": "abc",
                "use_git": True,
            }
            is_noop, why = sc._is_noop_patch(snap)
            self.assertTrue(is_noop, msg=why)

    def test_logic_change_not_noop(self):
        p = HERE / "tools" / "self_checkpoint.py"
        spec = importlib.util.spec_from_file_location("sc_a4b", p)
        sc = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(sc)
        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "mod.py"
            old = "def f():\n    return 1\n"
            new = "def f():\n    return 2\n"
            f.write_text(new, encoding="utf-8")
            sc._git_available = lambda: True  # type: ignore
            sc._git = lambda *a: (0, old)  # type: ignore
            snap = {
                "target_file": str(f),
                "pre_commit": "abc",
                "use_git": True,
            }
            is_noop, why = sc._is_noop_patch(snap)
            self.assertFalse(is_noop, msg=why)


if __name__ == "__main__":
    unittest.main()


class GradedAstraSplit(unittest.TestCase):
    def test_astra_owned_groups_defined(self):
        p = HERE / "tools" / "self_eval.py"
        spec = importlib.util.spec_from_file_location("se_a1", p)
        se = importlib.util.module_from_spec(spec)
        # Avoid full load side effects: read symbols via exec of constants only
        text = p.read_text(encoding="utf-8")
        self.assertIn("ASTRA_OWNED_GROUPS", text)
        self.assertIn("HUMAN_FAST_GROUPS", text)
        self.assertIn("astra_score", text)

    def test_human_fast_excludes_aasi(self):
        p = HERE / "tools" / "self_eval.py"
        # Load module carefully
        import sys
        tools = str(HERE / "tools")
        if tools not in sys.path:
            sys.path.insert(0, tools)
        if str(HERE) not in sys.path:
            sys.path.insert(0, str(HERE))
        # Import by path
        spec = importlib.util.spec_from_file_location("self_eval_a1", p)
        se = importlib.util.module_from_spec(spec)
        # Skip exec if heavy — just parse ASTRA_OWNED from source
        ns = {}
        # Safer: exec only the constant lines
        for line in p.read_text(encoding="utf-8").splitlines():
            if line.startswith("ASTRA_OWNED_GROUPS") or line.startswith("FAST_GROUPS"):
                # FAST_GROUPS is huge; skip full exec
                pass
        text = p.read_text(encoding="utf-8")
        self.assertIn('frozenset({"aasi_detect", "aasi_ghost"})', text)
        self.assertIn("if g not in ASTRA_OWNED_GROUPS", text)


class QueueDedupe(unittest.TestCase):
    def test_mark_done_sets_status(self):
        Mixin = _load_dream_exec_mixin()
        ex = Mixin.__new__(Mixin)
        with tempfile.TemporaryDirectory() as td:
            tools = Path(td) / "tools"
            tools.mkdir()
            q = tools / "self_improve_queue.json"
            q.write_text(json.dumps([{
                "id": "T1",
                "title": "t",
                "target_file": "coping.py",
                "old_text": "x",
                "status": "pending",
            }]), encoding="utf-8")
            ex._root = td
            ok = ex._si_queue_mark_done("T1")
            self.assertTrue(ok)
            data = json.loads(q.read_text(encoding="utf-8"))
            self.assertEqual(data[0]["status"], "done")
            self.assertTrue(data[0]["done"])

    def test_head_skips_status_done(self):
        Mixin = _load_dream_exec_mixin()
        ex = Mixin.__new__(Mixin)
        with tempfile.TemporaryDirectory() as td:
            tools = Path(td) / "tools"
            tools.mkdir()
            # create fake target so head does not mark stale
            (Path(td) / "coping.py").write_text("hello old bytes here\n", encoding="utf-8")
            q = tools / "self_improve_queue.json"
            q.write_text(json.dumps([{
                "id": "T1",
                "title": "t",
                "target_file": "coping.py",
                "old_text": "old bytes",
                "status": "done",
                "done": "2026-07-26T20:29:08",
            }]), encoding="utf-8")
            ex._root = td
            self.assertIsNone(ex._si_queue_head())

    def test_head_heals_pending_with_done_stamp(self):
        Mixin = _load_dream_exec_mixin()
        ex = Mixin.__new__(Mixin)
        with tempfile.TemporaryDirectory() as td:
            tools = Path(td) / "tools"
            tools.mkdir()
            (Path(td) / "coping.py").write_text("hello old bytes here\n", encoding="utf-8")
            q = tools / "self_improve_queue.json"
            q.write_text(json.dumps([{
                "id": "P4-1",
                "title": "t",
                "target_file": "coping.py",
                "old_text": "old bytes",
                "status": "pending",
                "done": "2026-07-26T20:29:08",
            }]), encoding="utf-8")
            ex._root = td
            self.assertIsNone(ex._si_queue_head())
            data = json.loads(q.read_text(encoding="utf-8"))
            self.assertEqual(data[0]["status"], "done")
