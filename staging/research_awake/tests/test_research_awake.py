"""Awake free time can spend an open research request. Switches are process-local."""

from __future__ import annotations

import ast
import importlib.util
import logging
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(REPO / "staging" / "file_follow"))
sys.path.insert(0, str(REPO / "staging" / "evidence_training" / "vendor" / "exact_src"))

from integrate.apply_research_awake import apply, patch_text  # noqa: E402

C29 = (
    "The box-counting dimension of the Sierpinski carpet with n_points=2048 "
    "will deviate by less than 0.05 from its theoretical value (~1.59), ..."
)
MEASURED = {"dim": 1.5812, "n_points": 2048, "drift_from_1.59": 0.0088}


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class _Paper:
    def __init__(self) -> None:
        self.claim = {"id": "C29", "text": C29, "status": "hypothesis", "confidence": 0.4}
        self.saved = 0

    def get_claim(self, cid: str):
        return self.claim if str(cid).upper() == "C29" else None

    def resolve_claim(self, cid: str, status: str, confidence=None) -> bool:
        self.claim["status"] = status
        return True

    def save(self) -> None:
        self.saved += 1


class ResearchAwakeTests(unittest.TestCase):
    def setUp(self) -> None:
        self._env = {key: os.environ.get(key) for key in list(os.environ) if key.startswith("ASTRA_")}
        for key in self._env:
            os.environ.pop(key, None)
        self.out = Path(tempfile.mkdtemp(prefix="ra-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(self.out, ignore_errors=True))
        apply(self.out)
        self.state = self.out / "research_request.json"
        request = _load(self.out / "patched" / "research_request.py", "research_request")
        request.STATE_PATH = self.state
        self.request = request
        sys.path.insert(0, str(self.out / "patched"))
        sys.modules.pop("research_awake", None)
        self.awake = _load(self.out / "patched" / "research_awake.py", "research_awake")
        self.logs = []
        self.handler = logging.Handler()
        self.handler.emit = lambda record: self.logs.append(record.getMessage())
        logging.getLogger("research_awake").addHandler(self.handler)
        self.addCleanup(lambda: logging.getLogger("research_awake").removeHandler(self.handler))

    def tearDown(self) -> None:
        if str(self.out / "patched") in sys.path:
            sys.path.remove(str(self.out / "patched"))
        for key in list(os.environ):
            if key.startswith("ASTRA_"):
                os.environ.pop(key, None)
        for key, value in self._env.items():
            if value is not None:
                os.environ[key] = value

    def _project(self) -> dict[str, str]:
        return {"roadmap": "[ ] Step 1: measure\n[ ] Step 2: VERIFY the claim"}

    def test_idle_awake_time_consumes_and_ticks_verify(self) -> None:
        os.environ["ASTRA_RESEARCH_AWAKE"] = "1"
        os.environ["ASTRA_CLAIM_CRITERION_DEVIATE"] = "1"
        self.request.request("C29 box-counting dimension", by="jasper", max_steps=3)
        self.awake.note_free(1_000.0)
        self.awake.note_free(1_060.0)
        state = self.request.read()
        self.assertEqual(state["free_charged"], 60.0)
        self.assertTrue(self.request.is_open())
        fact = self.awake.open_fact()
        self.assertIn("C29 box-counting dimension", fact)
        self.assertNotIn("Please", fact)
        project = self._project()
        paper = _Paper()
        done = self.awake.play_quiet_turn(
            [
                {"success": True, "arguments": {"action": "web_search", "query": "sierpinski carpet dimension"}},
                {"success": True, "arguments": {"action": "record_measurement", "claim": "C29", "measurements": MEASURED, "run_id": "run-1"}},
            ],
            paper=paper,
            project=project,
        )
        self.assertEqual(done["consumed"], 1)
        self.assertEqual(done["verdict"], "supported")
        self.assertIn("SUCCESS: VERIFIED", done["verify_line"])
        self.assertEqual(self.request.read()["remaining"], 2)
        self.assertEqual(paper.claim["status"], "supported")
        self.assertIn("[x]", project["roadmap"].splitlines()[1])
        self.assertTrue(any(line.startswith("[RESEARCH-AWAKE]") for line in self.logs))

    def test_switch_off_conversation_and_expired_do_nothing(self) -> None:
        self.request.request("C29", by="jasper", max_steps=3)
        stale = self.request.read()
        stale["at"] = 0
        self.request._atomic_write(self.request.STATE_PATH, stale)
        self.assertFalse(self.request.is_open())
        self.awake.note_free(5_000.0)
        self.assertNotIn("free_seen", self.request.read())
        self.assertEqual(self.awake.open_fact(), "")
        self.assertEqual(self.awake.play_quiet_turn(
            [{"success": True, "arguments": {"action": "web_search", "query": "x"}}],
            paper=_Paper(), project=self._project(),
        )["consumed"], 0)
        os.environ["ASTRA_RESEARCH_AWAKE"] = "1"
        self.assertTrue(self.request.is_open())
        self.awake.note_free(10_000.0)
        self.awake.note_free(14_000.0)
        self.assertEqual(self.request.read()["free_charged"], 0.0)
        self.assertTrue(any("downtime" in line for line in self.logs))
        before = self.request.read()["remaining"]
        preempted = self.awake.play_quiet_turn(
            [{"success": True, "arguments": {"action": "fetch_file", "url": "https://arxiv.org/pdf/1303.4883"}}],
            interrupted=True, paper=_Paper(), project=self._project(),
        )
        self.assertTrue(preempted["preempted"])
        self.assertEqual(self.request.read()["remaining"], before)
        self.request.clear()
        self.assertEqual(self.awake.play_quiet_turn(
            [{"success": True, "arguments": {"action": "read_url", "url": "https://example.test"}}],
        ).get("reason"), "no request")
        self.request.request("C29", by="jasper", max_steps=1)
        state = self.request.read()
        state["free_charged"] = self.request.TTL_SEC + 5
        state["free_seen"] = 20_000.0
        self.request._atomic_write(self.request.STATE_PATH, state)
        self.assertFalse(self.request.is_open())
        self.assertEqual(self.awake.play_quiet_turn(
            [{"success": True, "arguments": {"action": "run_python"}}],
            paper=_Paper(),
        ).get("reason"), "no request")

    def test_dream_record_uses_the_shared_path(self) -> None:
        dream = (REPO / "staging" / "live_gaps" / "vendor" / "live" / "dream_exec.py").read_text(encoding="utf-8")
        patched = patch_text("dream_exec.py", dream)
        ast.parse(patched)
        self.assertIn("import research_awake as _ra_judge", patched)
        self.assertIn("_ra_judge.judge_measurement", patched)
        self.assertIn("_ra_done.finish_verdict", patched)
        self.assertNotIn("_rl_v.apply_verdict", patched)
        self.assertIn("+ _verify_line)", patched)
        gaps_path = REPO / "staging" / "live_gaps" / "integrate" / "apply_live_gaps.py"
        gaps_spec = importlib.util.spec_from_file_location("apply_live_gaps_for_awake", gaps_path)
        gaps = importlib.util.module_from_spec(gaps_spec)
        gaps_spec.loader.exec_module(gaps)
        descended = patch_text("dream_exec.py", gaps._patch_dream(dream))
        ast.parse(descended)
        self.assertEqual(descended.count("_ra_done.finish_verdict"), 1)
        self.assertNotIn("live_gaps as _lg_v", descended)
        agenda = patch_text("daily_agenda.py", (REPO / "daily_agenda.py").read_text(encoding="utf-8"))
        ast.parse(agenda)
        self.assertIn("open_fact", agenda)
        self.assertIn("play_quiet_turn", agenda)
        self.assertNotIn("Please research", agenda)
        review = patch_text("activity_review.py", (REPO / "activity_review.py").read_text(encoding="utf-8"))
        ast.parse(review)
        self.assertIn("note_free", review)
        with self.assertRaises(SystemExit):
            patch_text("research_request.py", "def is_open():\n    return False\n")
        with self.assertRaises(SystemExit):
            patch_text("dream_exec.py", "def execute(self):\n    return None\n")


    def test_live_agenda_charges_free_time_before_the_step(self) -> None:
        import hashlib
        import types
        live_review = (ROOT / "vendor" / "activity_review.py").read_bytes()
        live_agenda = (ROOT / "vendor" / "daily_agenda.py").read_bytes()
        self.assertEqual(hashlib.sha256(live_review).hexdigest(),
                         "0db4d5fe1f55d13eaecf680abbb459c08448da79ecc6f42dc493edc79e7da919")
        self.assertEqual(hashlib.sha256(live_agenda).hexdigest(),
                         "8b9431aca6b1f99644e41a1c92e2ca1583c6dbc2fa493ba6efe3b8c69a084785")
        patched_agenda = patch_text("daily_agenda.py", live_agenda.decode("utf-8"))
        ast.parse(patched_agenda)
        self.assertIn("open_fact", patched_agenda)
        self.assertIn("_quiet_execute", patched_agenda)
        self.assertIn("play_quiet_turn", patched_agenda)
        self.assertIn("opportunity_withdrawn", patched_agenda)
        self.assertNotIn("Please research", patched_agenda)
        patched_review = patch_text("activity_review.py", live_review.decode("utf-8").replace("\r\n", "\n"))
        ast.parse(patched_review)
        path = self.out / "activity_review_live.py"
        path.write_text(patched_review, encoding="utf-8")
        os.environ["ASTRA_RESEARCH_AWAKE"] = "1"
        calls = []
        saved_modules = {name: sys.modules.get(name) for name in ("daily_agenda", "waking_mind")}

        def _restore_modules() -> None:
            for name, module in saved_modules.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module

        self.addCleanup(_restore_modules)
        agenda = types.ModuleType("daily_agenda")
        agenda.step = lambda *args, **kwargs: calls.append("step") or {"id": "turn"}
        mind = types.ModuleType("waking_mind")

        class _Waits:
            def __enter__(self):
                calls.append("wait")
                return self

            def __exit__(self, *_args):
                return False

        mind.sleep_waits = _Waits
        sys.modules["daily_agenda"] = agenda
        sys.modules["waking_mind"] = mind
        self.awake.note_free = lambda now=None: calls.append("free") or {"counted": False}
        review = _load(path, "activity_review_live")
        lock = type("Lock", (), {"acquire": lambda self, blocking=False: True, "release": lambda self: None})()
        review.run(lock=lock, available=lambda: True, brain=object())
        self.assertEqual(calls, ["free", "wait", "step"])
        calls.clear()
        os.environ["ASTRA_RESEARCH_AWAKE"] = "0"
        review.run(lock=lock, available=lambda: True, brain=object())
        self.assertEqual(calls, ["wait", "step"])


if __name__ == "__main__":
    unittest.main()
