"""Replays the 10 Nov failures. Switches are process-local."""

from __future__ import annotations

import importlib
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

import live_gaps  # noqa: E402
from integrate.apply_live_gaps import apply  # noqa: E402

C29 = (
    "C29 the measured dimension should deviate by less than 0.05 from ~1.59 "
    "at n_points=2048, and an older note also said less than 0.05."
)


class _Response:
    def __init__(self, body, content_type="application/pdf"):
        self._body = body
        self.status_code = 200
        self.is_redirect = False
        self.headers = {"Content-Type": content_type}

    def iter_content(self, _size):
        yield self._body

    def close(self):
        return None


class _Session:
    def __init__(self, routes):
        self.routes = routes

    def get(self, url, timeout=0, stream=False, allow_redirects=True, headers=None):
        return self.routes[url]

    def close(self):
        return None


def _bounded(fetch, url, timeout):
    return fetch(url, timeout=timeout)


class LiveGapTests(unittest.TestCase):
    def setUp(self):
        self._env = {key: os.environ.get(key) for key in list(os.environ) if key.startswith("ASTRA_")}
        for key in self._env:
            os.environ.pop(key, None)
        self.out = Path(tempfile.mkdtemp(prefix="lg-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(self.out, ignore_errors=True))
        apply(self.out)
        self.workspace = tempfile.mkdtemp(prefix="lg-ws-")
        self.addCleanup(lambda: __import__("shutil").rmtree(self.workspace, ignore_errors=True))
        sys.path.insert(0, str(self.out / "patched"))
        for name in ("file_tools", "file_arrival", "research_loop", "learning_progress", "url_tools"):
            sys.modules.pop(name, None)
        self.file_tools = importlib.import_module("file_tools")
        self.file_arrival = importlib.import_module("file_arrival")
        self.research_loop = importlib.import_module("research_loop")
        self.learning_progress = importlib.import_module("learning_progress")

    def tearDown(self):
        sys.path.remove(str(self.out / "patched"))
        for key in list(os.environ):
            if key.startswith("ASTRA_"):
                os.environ.pop(key, None)
        for key, value in self._env.items():
            if value is not None:
                os.environ[key] = value

    def _docx(self, text: str) -> str:
        from docx import Document
        path = Path(self.workspace, "src.docx")
        document = Document()
        document.add_paragraph(text)
        document.save(path)
        return str(path)

    def test_docx_second_window_and_inbox_basename(self):
        body = "A" * 6000 + "B" * 808
        self.assertEqual(len(body), 6808)
        os.environ["ASTRA_FILE_READ"] = "1"
        os.environ["ASTRA_FILE_READ_ROUTE"] = "1"
        os.environ["ASTRA_FILE_PAGE_ARGS"] = "1"
        os.environ["ASTRA_FILE_ARRIVAL_EVENT"] = "1"
        saved = self.file_tools.save_bytes(
            self.workspace, Path(self._docx(body)).read_bytes(),
            original_name="long.docx", kind="docx", who="dashboard", source_url=None,
        )
        scratch = {"execute": lambda name, args: {"where": "scratch"}, "schema": []}
        routed = self.file_arrival.extend_read_route(scratch, workspace=self.workspace)
        os.environ["ASTRA_CLAIM_RECEIPT_MATCH"] = "1"
        os.environ["ASTRA_ACTION_CLAIM_GROUND"] = "1"
        routed["execute"]("read_workspace_file", {"path": saved["path"], "start": 0})
        self.assertEqual(
            self.file_arrival.assess("I have read the remaining portion.", [], workspace=self.workspace),
            "unsupported",
        )
        os.environ.pop("ASTRA_CLAIM_RECEIPT_MATCH", None)
        os.environ.pop("ASTRA_ACTION_CLAIM_GROUND", None)
        first = routed["execute"]("read_workspace_file", {"path": "inbox/long.docx", "start": 0})
        self.assertEqual(len(first["text"]), 6000)
        self.assertTrue(first["text"].startswith("A"))
        self.assertEqual(first["next_start"], 6000)
        self.assertTrue(first["remaining"])
        self.assertFalse(first["eof"])
        second = routed["execute"]("read_workspace_file", {"path": saved["path"], "start": 6000})
        self.assertEqual(second["text"], "B" * 808)
        self.assertTrue(second["eof"])
        self.assertFalse(second["remaining"])
        self.assertEqual(second["total_chars"], 6808)
        os.environ["ASTRA_CLAIM_RECEIPT_MATCH"] = "1"
        os.environ["ASTRA_ACTION_CLAIM_GROUND"] = "1"
        self.assertNotEqual(
            self.file_arrival.assess("I have read the remaining portion.", [], workspace=self.workspace),
            "unsupported",
        )

    def test_arxiv_pdf_falls_through_and_research_can_fetch(self):
        url = "https://arxiv.org/pdf/1303.4883.pdf"
        pdf = b"%PDF-1.4\n" + b"paper " * 20
        session = _Session({url: _Response(pdf)})
        os.environ["ASTRA_FILE_FETCH"] = "1"
        os.environ["ASTRA_FILE_READ"] = "1"
        self.assertIsNone(live_gaps.research_fetch(url, workspace=self.workspace, session=session, public_url=lambda item: item, bounded_fetch=_bounded))
        os.environ["ASTRA_FILE_URL_FETCH"] = "1"
        os.environ["ASTRA_FILE_RESEARCH_FETCH"] = "1"
        fallen = live_gaps.from_unsupported(
            {"status": "unsupported_content", "content_type": "application/pdf"},
            url, workspace=self.workspace, session=session, public_url=lambda item: item, bounded_fetch=_bounded,
        )
        self.assertTrue(fallen["saved"])
        self.assertEqual(fallen["type"], "pdf")
        self.assertIn("read", fallen)
        fetched = live_gaps.research_fetch(
            url, workspace=self.workspace, session=session, public_url=lambda item: item, bounded_fetch=_bounded,
        )
        self.assertTrue(fetched["saved"])
        os.environ["ASTRA_CLAIM_RECEIPT_MATCH"] = "1"
        os.environ["ASTRA_ACTION_CLAIM_GROUND"] = "1"
        draft = "I've already fetched and read the PDF."
        blocked = self.file_arrival.assess(draft, [{"arguments": {"action": "read_url"}, "success": True, "result": {"status": "read"}}], workspace=self.workspace)
        self.assertEqual(blocked, "unsupported")
        allowed = self.file_arrival.assess(draft, [{"arguments": {"action": "fetch_file"}, "success": True, "result": {"saved": True, "type": "pdf"}}], workspace=self.workspace)
        self.assertNotEqual(allowed, "unsupported")

    def test_c29_one_relation_judges_and_ticks_verify(self):
        os.environ["ASTRA_CLAIM_CRITERION"] = "1"
        os.environ["ASTRA_CLAIM_CRITERION_MIGRATE"] = "1"
        parsed = self.learning_progress.parse_criterion(C29)
        self.assertEqual(parsed["relation"], "abs_delta_lt")
        self.assertEqual(parsed["target"], 1.59)
        self.assertEqual(parsed["tolerance"], 0.05)
        self.assertIsNone(self.research_loop.stated_relation(C29))
        self.assertEqual(self.research_loop.judge(C29, {"dimension": 1.5988, "n_points": 2048}), "supported")
        self.assertEqual(self.research_loop.judge(C29, {"dimension": 2.4, "n_points": 2048}), "refuted")
        claim = {"id": "C29", "text": C29, "status": "hypothesis"}
        prompt = self.research_loop.roadmap_grounding(str(self.workspace), claim)
        self.assertIn("abs_delta_lt", prompt)
        self.assertIn("target=1.59", prompt)
        lines = ["[ ] Step 1: EXPERIMENT measure", "[ ] Step 2: VERIFY the claim"]
        ticked = live_gaps.tick_lines(lines, "supported")
        self.assertIn("[x]", ticked[1])
        self.assertEqual(live_gaps.verify_protocol("supported"), "SUCCESS: VERIFIED")
        self.assertEqual(live_gaps.verify_protocol("refuted"), "")

    def test_switches_off_do_not_change_the_old_answers(self):
        self.assertEqual(live_gaps.window_start({"start": 6000}), 0)
        self.assertIsNone(live_gaps.deviate_criterion(C29))
        self.assertIsNone(live_gaps.judge_claim(C29, {"dimension": 1.5988}))
        self.assertFalse(live_gaps.claim_blocked("I've already fetched and read the PDF.", []))
        dream = (self.out / "patched" / "dream_exec.py").read_text(encoding="utf-8")
        self.assertIn("ASTRA_FILE_RESEARCH_FETCH", dream)
        self.assertIn("tick_project", dream)


if __name__ == "__main__":
    unittest.main()
