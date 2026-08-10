# -*- coding: utf-8 -*-
"""Gradient B1: pattern_aggregator.propose / --emit-queue."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not (ROOT / "pytest.ini").exists() and ROOT != ROOT.parent:
    ROOT = ROOT.parent
TOOLS = ROOT / "tools"
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(ROOT))


class AggregatorEmitsQueue(unittest.TestCase):
    def test_propose_from_five_importerrors(self):
        import pattern_aggregator as pa
        import failure_locator as fl

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            # first-party target with unique line
            tgt = root / "continuity.py"
            unique = "    sentinel_import_for_b1_test = True  # unique B1 marker\n"
            tgt.write_text(
                '"""mod"""\n\ndef foo():\n' + unique + "    return 1\n",
                encoding="utf-8",
            )
            ws = root / "astra_workspace"
            ws.mkdir()
            tb = (
                "Traceback (most recent call last):\n"
                f'  File "{tgt.as_posix()}", line 4, in foo\n'
                "    import totally_missing_module_xyz\n"
                "ImportError: No module named totally_missing_module_xyz\n"
            )
            journal = (tb + "\n") * 5
            (ws / "cognitive_journal.txt").write_text(journal, encoding="utf-8")

            # Point aggregator paths at temp root
            with mock.patch.object(pa, "PROJECT", root), \
                 mock.patch.object(pa, "JOURNAL_PATH", ws / "cognitive_journal.txt"), \
                 mock.patch.object(pa, "LESSONS_PATH", root / "lessons_learned.txt"), \
                 mock.patch.object(pa, "HISTORY_PATH", root / "tools" / "self_mod_history.json"), \
                 mock.patch.object(pa, "QUEUE_PATH", root / "tools" / "self_improve_queue.json"), \
                 mock.patch.object(pa, "INTROSPECTION_PATH", ws / "introspection_log.jsonl"), \
                 mock.patch.object(fl, "PROJECT", root):
                (root / "tools").mkdir(exist_ok=True)
                props = pa.propose(top_n=3)
                self.assertGreaterEqual(len(props), 1, msg=props)
                item = props[0]
                self.assertEqual(item["author"], "astra")
                self.assertEqual(item["status"], "pending")
                self.assertTrue(item["old_text"])
                self.assertEqual(
                    (root / item["target_file"]).read_text(encoding="utf-8").count(
                        item["old_text"]
                    ),
                    1,
                )
                # emit
                summary = pa.emit_queue(top_n=3)
                self.assertGreaterEqual(summary["appended"], 1)
                q = json.loads(
                    (root / "tools" / "self_improve_queue.json").read_text(
                        encoding="utf-8"
                    )
                )
                self.assertTrue(any(t.get("author") == "astra" for t in q))

    def test_refuse_ambiguous_old_text(self):
        import pattern_aggregator as pa
        import failure_locator as fl

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            tgt = root / "continuity.py"
            # same line twice → not unique
            body = "x = 1\n" * 5
            tgt.write_text(body, encoding="utf-8")
            ws = root / "astra_workspace"
            ws.mkdir()
            tb = (
                "Traceback (most recent call last):\n"
                f'  File "{tgt.as_posix()}", line 2, in <module>\n'
                "    x = 1\n"
                "ValueError: boom\n"
            )
            (ws / "cognitive_journal.txt").write_text(tb * 5, encoding="utf-8")
            with mock.patch.object(pa, "PROJECT", root), \
                 mock.patch.object(pa, "JOURNAL_PATH", ws / "cognitive_journal.txt"), \
                 mock.patch.object(pa, "QUEUE_PATH", root / "tools" / "self_improve_queue.json"), \
                 mock.patch.object(pa, "INTROSPECTION_PATH", ws / "nope.jsonl"), \
                 mock.patch.object(fl, "PROJECT", root):
                (root / "tools").mkdir(exist_ok=True)
                props = pa.propose(top_n=3)
                # ambiguous windows must not produce proposals
                for it in props:
                    self.assertEqual(
                        (root / it["target_file"]).read_text(encoding="utf-8").count(
                            it["old_text"]
                        ),
                        1,
                    )


if __name__ == "__main__":
    unittest.main()
