"""The SI queue may not claim her free time.

Live 2026-08-11 02:55, one cycle, three lines that cannot coexist:

    [TETHER]  no project, and none asked for - her time is her own.
    [ARBITER] blocked EXPERIMENT; mode=self_improve
    [CRITIC]  resolve EXPERIMENT: expected=0.24 actual=0.00 ADVANTAGE=-0.24

The mode came from _si_from_queue: an open queue task (GOLDEN-1, itself
a ghost -- a test fixture had erased her completed work and re-opened
it) elevated mode=self_improve on a tether-released cycle. Free-time
cycles run no architect command, so the claim could never resolve; it
only blocked her question-tied computations, cycle after cycle.

These tests pin the gate: the queue yields when project.json says no
project is running; it claims as before under a real project, in
hermetic workspaces with no project.json, and under the env opt-out.
Health claims (_active_self_improve, in-flight snapshot) are not gated.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from continuity import _si_from_queue, _si_queue_yields_to_her_time  # noqa: E402


def _rig(tmp: Path, title=None) -> str:
    """A root with an open, executable queue task; returns the workspace."""
    (tmp / "tools").mkdir(parents=True, exist_ok=True)
    target = tmp / "tools" / "toy.py"
    target.write_text("LEVEL = 0", encoding="utf-8")
    (tmp / "tools" / "self_improve_queue.json").write_text(json.dumps([{
        "id": "T-1", "title": "flip the toy level",
        "target_file": "tools/toy.py", "old_text": "LEVEL = 0",
        "status": "open", "done": None,
    }]), encoding="utf-8")
    if title is not None:
        (tmp / "project.json").write_text(
            json.dumps({"title": title, "step": 0, "history": []}),
            encoding="utf-8")
    ws = tmp / "astra_workspace"          # _project_root maps this to tmp
    ws.mkdir(exist_ok=True)
    return str(ws)


class TheQueueYieldsToHerTime(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.tmp = Path(self._td.name)
        self.addCleanup(self._td.cleanup)
        os.environ.pop("ASTRA_SI_QUEUE_CLAIMS_FREE_TIME", None)

    def test_free_time_is_hers(self):
        """Placeholder title == the tether released the cycle: no claim."""
        ws = _rig(self.tmp, title="None")
        self.assertIsNone(_si_from_queue(ws))

    def test_every_placeholder_spelling_counts(self):
        for t in ("", "None", "none", "Unnamed_Project", "Untitled"):
            ws = _rig(self.tmp, title=t)
            self.assertIsNone(_si_from_queue(ws), f"title={t!r}")

    def test_a_real_project_still_gets_the_claim(self):
        ws = _rig(self.tmp, title="chart the reef")
        ob = _si_from_queue(ws)
        self.assertIsNotNone(ob)
        self.assertEqual(ob["mode"], "self_improve")
        self.assertIn("T-1", ob["error_type"])

    def test_no_project_file_means_old_behavior(self):
        """Hermetic workspaces (every existing queue test) are untouched."""
        ws = _rig(self.tmp, title=None)
        self.assertIsNotNone(_si_from_queue(ws))

    def test_the_env_opt_out_restores_the_claim(self):
        ws = _rig(self.tmp, title="None")
        os.environ["ASTRA_SI_QUEUE_CLAIMS_FREE_TIME"] = "1"
        try:
            self.assertIsNotNone(_si_from_queue(ws))
        finally:
            os.environ.pop("ASTRA_SI_QUEUE_CLAIMS_FREE_TIME", None)

    def test_unreadable_project_file_means_old_behavior(self):
        ws = _rig(self.tmp, title=None)
        (self.tmp / "project.json").write_text("{not json", encoding="utf-8")
        self.assertIsNotNone(_si_from_queue(ws))


class TheTwoTethersAgree(unittest.TestCase):
    """The gate is the same tether dream.py holds, spelled the same way."""

    def test_placeholder_sets_match(self):
        dream_src = open(os.path.join(_ROOT, "dream.py"), encoding="utf-8").read()
        i = dream_src.index("_placeholder_titles = (")
        seg = dream_src[i:i + 220]
        Q = chr(34)
        for t in ("None", "none", "Unnamed_Project", "Untitled", "untitled"):
            self.assertIn(Q + t + Q, seg)
        for t in ("", "None", "none", "Unnamed_Project", "Untitled", "untitled"):
            with tempfile.TemporaryDirectory() as td:
                p = Path(td)
                (p / "project.json").write_text(json.dumps({"title": t}),
                                                encoding="utf-8")
                self.assertTrue(_si_queue_yields_to_her_time(str(p)), t)

    def test_health_claims_are_not_gated(self):
        """Only the queue leg yields. A broken pipeline or half-finished
        self-mod is injury, not work: those legs carry no free-time gate."""
        src = open(os.path.join(_ROOT, "continuity.py"), encoding="utf-8").read()
        i_q = src.index("def _si_from_queue")
        i_q_end = src.index("def _si_from_patterns")
        self.assertIn("_si_queue_yields_to_her_time", src[i_q:i_q_end])
        # Discovery yields too (live 2026-08-11: with the queue gated, the
        # patterns leg claimed her whole free night instead).
        i_p = src.index("def _si_from_patterns")
        i_p_end = src.index("def _si_from_inflight_snapshot")
        self.assertIn("_si_queue_yields_to_her_time", src[i_p:i_p_end])
        i_a = src.index("def _active_self_improve")
        self.assertNotIn("_si_queue_yields_to_her_time", src[i_a:i_a + 4000])
        i_s = src.index("def _si_from_inflight_snapshot")
        i_s_end = src.index("def ", i_s + 10)
        self.assertNotIn("_si_queue_yields_to_her_time", src[i_s:i_s_end])


if __name__ == "__main__":
    unittest.main()
