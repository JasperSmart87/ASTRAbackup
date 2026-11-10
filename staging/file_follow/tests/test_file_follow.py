"""The two gaps found after live-gaps f5dda3c4. Switches are process-local."""

from __future__ import annotations

import ast
import importlib.util
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from integrate.apply_file_follow import apply, patch_text  # noqa: E402

ARXIV_MESSAGE = (
    "Please download and read this short public arXiv PDF: https://arxiv.org/pdf/1303.4883"
)
ATTEMPT_SENTENCE = (
    "I've tried twice now to fetch that PDF directly from arXiv, but both attempts failed"
)
WEB = {"web_search", "read_url", "inspect_url_image", "verify_claim"}
FILES_ANCHOR = (
    "    if 'files' in TOOL_GROUPS and __import__('file_tools').wants_files(text):\n"
    "        names.update(TOOL_GROUPS['files'])\n"
)


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _offered(text: str) -> set[str]:
    """The live requested_tool_names lines that add web, then files."""
    names: set[str] = set()
    if re.search(r"https?://|\b(?:jurist|verify|fact.check|website|webpage)\b", text, re.I):
        names.update(WEB)
    groups: dict[str, set[str]] = {}
    if os.environ.get("ASTRA_FILE_FETCH", "0").strip() == "1":
        groups["files"] = {"fetch_file", "list_inbox"}
    if "files" in groups and __import__("file_tools").wants_files(text):
        names.update(groups["files"])
    return names


class FileFollowTests(unittest.TestCase):
    def setUp(self):
        self._env = {key: os.environ.get(key) for key in list(os.environ) if key.startswith("ASTRA_")}
        for key in self._env:
            os.environ.pop(key, None)
        self.out = Path(tempfile.mkdtemp(prefix="ff-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(self.out, ignore_errors=True))
        apply(self.out)
        sys.path.insert(0, str(self.out / "patched"))
        for name in ("live_gaps", "file_tools", "file_arrival"):
            sys.modules.pop(name, None)
        self.live_gaps = _load(self.out / "patched" / "live_gaps.py", "live_gaps")
        self.file_tools = _load(self.out / "patched" / "file_tools.py", "file_tools")
        self.file_arrival = _load(self.out / "patched" / "file_arrival.py", "file_arrival")

    def tearDown(self):
        sys.path.remove(str(self.out / "patched"))
        for key in list(os.environ):
            if key.startswith("ASTRA_"):
                os.environ.pop(key, None)
        for key, value in self._env.items():
            if value is not None:
                os.environ[key] = value

    def test_arxiv_message_adds_the_files_group_beside_web(self):
        os.environ["ASTRA_FILE_FETCH"] = "1"
        self.assertFalse(self.file_tools.wants_files(ARXIV_MESSAGE))
        self.assertTrue(WEB <= _offered(ARXIV_MESSAGE))
        self.assertFalse({"fetch_file", "list_inbox"} & _offered(ARXIV_MESSAGE))
        os.environ["ASTRA_FILE_INTENT_WIDE"] = "1"
        self.assertTrue(self.file_tools.wants_files(ARXIV_MESSAGE))
        self.assertEqual(self.live_gaps.document_url(ARXIV_MESSAGE), "https://arxiv.org/pdf/1303.4883")
        offered = _offered(ARXIV_MESSAGE)
        self.assertTrue(WEB <= offered)
        self.assertTrue({"fetch_file", "list_inbox"} <= offered)
        self.assertTrue(self.file_tools.wants_files("Please download this paper"))
        self.assertFalse(self.file_tools.wants_files("Please read this paper"))
        self.assertTrue(self.file_tools.wants_files("please fetch https://example.com/a.pdf"))
        paged = (self.out / "patched" / "file_tools_paged.py").read_text(encoding="utf-8")
        self.assertIn("wide_file_intent", paged)
        self.assertIn("ASTRA_FILE_PAGE_ARGS", paged)

    def test_failed_fetch_claim_goes_back_without_a_canned_sentence(self):
        os.environ["ASTRA_CLAIM_ATTEMPT_MATCH"] = "1"
        self.assertEqual(self.file_arrival.assess(ATTEMPT_SENTENCE, []), "unsupported")
        self.assertTrue(self.file_arrival.unsupported(ATTEMPT_SENTENCE, []))
        initial, conflict, _states = self.file_arrival.prepare_revision(ATTEMPT_SENTENCE, None, [], [])
        self.assertEqual(initial, ATTEMPT_SENTENCE)
        self.assertEqual(conflict["reason"], "unsupported_action")
        self.assertNotIn("could not produce", str(conflict))
        called = []

        def reword(draft, receipts):
            called.append((draft, list(receipts)))
            return draft

        revised = self.file_arrival.revise_once(ATTEMPT_SENTENCE, [], reword=reword)
        self.assertEqual(called, [(ATTEMPT_SENTENCE, [])])
        self.assertEqual(revised["text"], ATTEMPT_SENTENCE)
        self.assertNotIn("could not produce", revised["text"])
        settled = self.file_arrival.settle_text(ATTEMPT_SENTENCE, [], conflict)
        self.assertEqual(settled, ATTEMPT_SENTENCE)
        failed = {"arguments": {"action": "fetch_file"}, "success": False, "error": "timed out"}
        read = {"call": {"name": "read_url"}, "success": False, "result": {"status": "unsupported_content"}}
        self.assertEqual(self.file_arrival.assess(ATTEMPT_SENTENCE, [failed]), "none")
        self.assertEqual(self.file_arrival.assess(ATTEMPT_SENTENCE, [read]), "none")
        self.assertEqual(
            self.file_arrival.assess(ATTEMPT_SENTENCE, [{"arguments": {"action": "read_document"}, "success": True}]),
            "unsupported",
        )
        kept, again, _states = self.file_arrival.prepare_revision(ATTEMPT_SENTENCE, None, [], [failed])
        self.assertIsNone(again)
        self.assertEqual(kept, ATTEMPT_SENTENCE)

    def test_switches_off_and_anchors(self):
        os.environ["ASTRA_FILE_FETCH"] = "1"
        self.assertFalse(self.file_tools.wants_files(ARXIV_MESSAGE))
        self.assertTrue(self.file_tools.wants_files("read this pdf"))
        self.assertFalse(self.live_gaps.attempt_blocked(ATTEMPT_SENTENCE, []))
        self.assertEqual(self.file_arrival.assess(ATTEMPT_SENTENCE, []), "none")
        self.assertEqual(self.file_arrival.revise_once(ATTEMPT_SENTENCE, [], reword=lambda draft, receipts: "rewritten")["decision"], "off")
        for name in ("memory_agent.py", "memory_agent_arrival.py"):
            source = (ROOT / "vendor" / name).read_text(encoding="utf-8")
            lines = source.splitlines()
            self.assertEqual(
                lines[494],
                "    if 'files' in TOOL_GROUPS and __import__('file_tools').wants_files(text):",
            )
            self.assertEqual(lines[495], "        names.update(TOOL_GROUPS['files'])")
            patched = patch_text("memory_agent.py", source)
            ast.parse(patched)
            self.assertEqual(patched.count(FILES_ANCHOR), 1)
            self.assertEqual(patched.count("ASTRA_CLAIM_ATTEMPT_MATCH"), 5)
            self.assertIn("prepare_revision", patched)
        with self.assertRaises(SystemExit):
            patch_text("file_tools.py", "def wants_files(text):\n    return False\n")
        with self.assertRaises(SystemExit):
            patch_text("file_arrival.py", "def assess(draft, receipts):\n    return 'none'\n")
        with self.assertRaises(SystemExit):
            patch_text("memory_agent.py", "def requested_tool_names(text):\n    return set()\n")


if __name__ == "__main__":
    unittest.main()
