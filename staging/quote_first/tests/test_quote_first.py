"""The two live failures from 17:21-17:29 GMT, on the papers' own text. Switches are process-local."""

from __future__ import annotations

import ast
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(REPO))

from integrate.apply_quote_first import (  # noqa: E402
    ARRIVAL,
    GAPS,
    MEMORY,
    apply,
)
import read_quotes  # noqa: E402

PAGES = json.loads((ROOT / "fixtures" / "pages.json").read_text(encoding="utf-8"))
NUCLEUS = (
    "Is nucleus sampling formally defined in Section 3.2, "
    "and does one sample uniformly from this subset?"
)
LONGFORMER = "How wide is the sliding window, and how many tokens are on each side?"
CLAIM_LINES = (
    "ASTRA_CLAIM_ATTEMPT_MATCH",
    "ASTRA_CLAIM_LOCUS_GROUND",
    "ASTRA_CLAIM_LOCUS_SUPPORT",
    "ASTRA_CLAIM_ALREADY_HAVE",
    "ASTRA_CLAIM_TITLE_MATCH",
    "ASTRA_READ_DETAIL_GROUND",
    "ASTRA_READ_SUFFICIENCY",
    "ASTRA_CLAIM_RECEIPT_MATCH",
)


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _reads(key: str) -> list[dict]:
    return [{
        "success": True,
        "arguments": {"action": "read_document", "path": f"inbox/{key}.pdf", "page": page["page"]},
        "result": {"read": True, "text": page["text"], "page": page["page"], "path": f"inbox/{key}.pdf"},
    } for page in PAGES[key]]


def _joined(key: str) -> str:
    return "\n".join(page["text"] for page in PAGES[key])


class QuoteFirstTests(unittest.TestCase):
    def setUp(self):
        self._env = {key: os.environ.get(key) for key in list(os.environ) if key.startswith("ASTRA_")}
        for key in self._env:
            os.environ.pop(key, None)
        self.out = Path(tempfile.mkdtemp(prefix="qf-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(self.out, ignore_errors=True))
        self.manifest = apply(self.out)
        for name in ("live_gaps", "file_arrival", "log"):
            sys.modules.pop(name, None)
        self.gaps = _load(self.out / "patched" / "live_gaps.py", "live_gaps")
        self.arrival = _load(self.out / "patched" / "file_arrival.py", "file_arrival")
        self._logger = sys.modules["log"].get_logger
        self.lines: list[str] = []

        def capture(_name: str):
            sink = self

            class _Sink:
                def info(self, msg: str) -> None:
                    sink.lines.append(msg)

            return _Sink()

        sys.modules["log"].get_logger = capture

    def tearDown(self):
        if "log" in sys.modules and getattr(self, "_logger", None) is not None:
            sys.modules["log"].get_logger = self._logger
        for key in list(os.environ):
            if key.startswith("ASTRA_"):
                os.environ.pop(key, None)
        for key, value in self._env.items():
            if value is not None:
                os.environ[key] = value

    def test_nucleus_definition_is_quoted_under_the_heading_above_it(self):
        os.environ["ASTRA_READ_QUOTE_FIRST"] = "1"
        receipts = _reads("1904.09751")
        before = [id(row) for row in receipts]
        got = read_quotes.notes(NUCLEUS, receipts)
        self.assertEqual([id(row) for row in receipts], before)
        document = got["documents"][0]
        self.assertEqual(document["document"], "1904.09751")
        self.assertEqual(document["pages_read"], [1, 2, 3, 4, 5])
        self.assertIn("uniformly", document["not_in_this_read"])
        full = _joined("1904.09751")
        definition = next(quote for quote in document["quotes"] if "smallest set" in quote["text"])
        self.assertEqual(definition["section"], "3.1")
        self.assertEqual(definition["page"], 4)
        self.assertTrue(definition["heading"].startswith("3.1"))
        self.assertNotEqual(definition["section"], "3.2")
        self.assertIn(definition["text"], full)
        self._section_is_the_heading_above(full, definition)
        self.assertNotIn("I could not", read_quotes.notes.__doc__ or "")
        self.assertNotIn("research_request", (ROOT / "read_quotes.py").read_text(encoding="utf-8"))

    def test_longformer_window_is_quoted_under_section_3_1(self):
        os.environ["ASTRA_READ_QUOTE_FIRST"] = "1"
        got = read_quotes.notes(LONGFORMER, _reads("2004.05150"))
        document = got["documents"][0]
        self.assertEqual(document["pages_read"], [1, 2, 3])
        full = _joined("2004.05150")
        window = next(quote for quote in document["quotes"] if "each side" in quote["text"])
        self.assertEqual(window["section"], "3.1")
        self.assertEqual(window["page"], 3)
        self.assertIn("1 2 w", window["text"])
        self.assertTrue(all(quote["section"] != "3.2" for quote in document["quotes"]))
        self.assertIn(window["text"], full)
        self._section_is_the_heading_above(full, window)

    def test_a_flagged_revision_does_not_become_empty(self):
        answer = "Each token attends to 1 2 w tokens on each side."
        self.assertEqual(read_quotes.keep_answer(answer, ""), answer)
        self.assertEqual(read_quotes.keep_answer(answer, "   "), answer)
        self.assertEqual(read_quotes.release_text("", answer, True), answer)
        self.assertEqual(read_quotes.release_text("DONE", answer, True), "DONE")
        self.assertEqual(read_quotes.release_text("", answer, False), "")
        conflict = {"reason": "unsupported_action", "checks": ["ASTRA_CLAIM_TITLE_MATCH"]}
        self.assertIn("ASTRA_CLAIM_TITLE_MATCH", read_quotes.blank_log(conflict))
        memory = (self.out / "patched" / "memory_agent.py").read_text(encoding="utf-8")
        ast.parse(memory)
        self.assertIn("ASTRA_NO_BLANK_REPLY", memory)
        self.assertIn("read_quotes.keep_answer", memory)
        self.assertIn("read_quotes.release_text", memory)
        self.assertIn("not evidence.get('read_quotes')", memory)
        self.assertIn("read_quotes.keep_answer(initial, raw)", memory)

    def test_every_claim_decision_is_logged(self):
        receipts = _reads("2004.05150")
        self.arrival.assess("The window is local.", receipts, question=LONGFORMER)
        for name in CLAIM_LINES:
            self.assertTrue(any(line.startswith(f"[{name}] skipped:") for line in self.lines), line_missing(name, self.lines))
        self.lines.clear()
        os.environ["ASTRA_CLAIM_TITLE_MATCH"] = "1"
        os.environ["ASTRA_CLAIM_LOCUS_SUPPORT"] = "1"
        os.environ["ASTRA_READ_DETAIL_GROUND"] = "1"
        draft = "In *Not The Longformer Title* each token attends on each side of Section 3.2."
        self.assertEqual(self.arrival.assess(draft, receipts, question=LONGFORMER), "unsupported")
        self.assertTrue(any(line.startswith("[ASTRA_CLAIM_TITLE_MATCH] fired:") for line in self.lines), self.lines)
        self.assertTrue(any(line.startswith("[ASTRA_CLAIM_LOCUS_SUPPORT] ") for line in self.lines), self.lines)
        self.assertTrue(any(line.startswith("[ASTRA_READ_DETAIL_GROUND] ") for line in self.lines), self.lines)
        self.assertFalse(any("skipped: switch off" in line and "TITLE_MATCH" in line for line in self.lines))
        _initial, conflict, _states = self.arrival.prepare_revision(draft, None, [], receipts, question=LONGFORMER)
        self.assertIn("ASTRA_CLAIM_TITLE_MATCH", conflict["checks"])
        self.assertEqual(conflict["reason"], "unsupported_action")

    def test_switches_off_leave_the_reply_path_alone(self):
        self.assertIsNone(read_quotes.notes(NUCLEUS, _reads("1904.09751")))
        os.environ["ASTRA_READ_QUOTE_FIRST"] = "1"
        self.assertIsNone(read_quotes.notes("thanks", _reads("1904.09751")))
        self.assertIsNone(read_quotes.notes("", _reads("1904.09751")))
        files = self.manifest["files"]
        self.assertEqual(files["file_arrival.py"]["preimage_sha256"], ARRIVAL)
        self.assertEqual(files["memory_agent.py"]["preimage_sha256"], MEMORY)
        self.assertEqual(files["live_gaps.py"]["preimage_sha256"], GAPS)
        self.assertFalse(files["live_gaps.py"]["patched"])
        self.assertNotEqual(files["file_arrival.py"]["target_sha256"], ARRIVAL)
        self.assertNotEqual(files["memory_agent.py"]["target_sha256"], MEMORY)
        arrival = (self.out / "patched" / "file_arrival.py").read_text(encoding="utf-8")
        self.assertNotIn("From the page I just read", arrival)
        self.assertNotIn("smallest set", arrival)
        self.assertIn("log.get_logger", arrival)

    def _section_is_the_heading_above(self, full: str, quote: dict) -> None:
        at = full.find(quote["text"])
        self.assertGreaterEqual(at, 0)
        matches = list(read_quotes._HEADING.finditer(full[:at + len(quote["heading"] or "") + 8]))
        self.assertTrue(matches)
        self.assertEqual(matches[-1].group(1), quote["section"])


def line_missing(name: str, lines: list[str]) -> str:
    return f"{name} missing from {lines}"


if __name__ == "__main__":
    unittest.main()
