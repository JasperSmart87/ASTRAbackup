"""The 14:30 findings. Switches are process-local. The os repair has none."""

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

from integrate.apply_live_fixes import apply, patch_text  # noqa: E402

PAGE = "Have a look at this page and tell me what you think of it: https://arxiv.org/abs/2111.00889"
DOWNLOADED = "the paper you downloaded earlier (1303.4883)"


def _load(path: Path, name: str):
    sys.modules.pop(name, None)
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class LiveFixTests(unittest.TestCase):
    def setUp(self) -> None:
        self._env = {key: os.environ.get(key) for key in list(os.environ) if key.startswith("ASTRA_")}
        for key in self._env:
            os.environ.pop(key, None)
        self.out = Path(tempfile.mkdtemp(prefix="lf-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(self.out, ignore_errors=True))
        apply(self.out)
        sys.path.insert(0, str(self.out / "patched"))
        sys.modules.pop("live_gaps", None)
        self.live_gaps = _load(self.out / "patched" / "live_gaps.py", "live_gaps")
        self.workspace = tempfile.mkdtemp(prefix="lf-ws-")
        self.addCleanup(lambda: __import__("shutil").rmtree(self.workspace, ignore_errors=True))

    def tearDown(self) -> None:
        if str(self.out / "patched") in sys.path:
            sys.path.remove(str(self.out / "patched"))
        for key in list(os.environ):
            if key.startswith("ASTRA_"):
                os.environ.pop(key, None)
        for key, value in self._env.items():
            if value is not None:
                os.environ[key] = value

    def _url(self, name: str, result: dict):
        module = _load(self.out / "patched" / "url_tools.py" if name == "fixed" else ROOT / "vendor" / "url_tools_broken.py", "url_tools")
        module._RESULT = result
        return module

    def test_read_url_names_os_only_when_the_page_was_not_read(self) -> None:
        broken = self._url("broken", {"status": "read", "text": "a normal page"})
        self.assertEqual(broken.read_url("https://example.test/notes").get("text"), "a normal page")
        broken._RESULT = {"status": "unsupported_content", "content_type": "application/pdf"}
        with self.assertRaises(NameError):
            broken.read_url("https://arxiv.org/pdf/1303.4883")
        fixed = self._url("fixed", {"status": "read", "text": "a normal page"})
        self.assertEqual(fixed.read_url("https://example.test/notes").get("text"), "a normal page")
        fixed._RESULT = {"status": "unsupported_content", "content_type": "application/pdf"}
        with self.assertRaises(ValueError):
            fixed.read_url("https://arxiv.org/pdf/1303.4883")

    def test_downloaded_and_inbox_id_offer_files(self) -> None:
        os.environ["ASTRA_FILE_FETCH"] = "1"
        os.environ["ASTRA_FILE_READ"] = "1"
        sys.path.insert(0, str(REPO / "staging" / "file_follow"))
        from integrate.apply_file_follow import _patch_tools
        source = (REPO / "staging" / "file_follow" / "vendor" / "file_tools_paged.py").read_text(encoding="utf-8")
        tools_path = self.out / "file_tools.py"
        tools_path.write_text(_patch_tools(source), encoding="utf-8")
        file_tools = _load(tools_path, "file_tools")
        file_tools.workspace_dir = lambda explicit="", brain=None, config_module=None: self.workspace
        self.assertFalse(file_tools.wants_files(DOWNLOADED))
        os.environ["ASTRA_FILE_INTENT_WIDE"] = "1"
        self.assertTrue(file_tools.wants_files(DOWNLOADED))
        self.assertFalse(file_tools.wants_files("please open 1303.4883"))
        folder = Path(self.workspace) / "inbox" / "20261110"
        folder.mkdir(parents=True)
        (folder / "1303.4883.json").write_text(json.dumps({
            "source_url": "https://arxiv.org/pdf/1303.4883",
            "original_name": "1303.4883.pdf",
            "workspace_path": "inbox/20261110/1303.4883.pdf",
        }), encoding="utf-8")
        self.assertTrue(file_tools.wants_files("please open 1303.4883"))
        self.assertEqual(
            self.live_gaps.document_url("https://arxiv.org/abs/2111.00889"),
            "https://arxiv.org/pdf/2111.00889",
        )
        self.assertEqual(
            self.live_gaps.document_url("https://arxiv.org/pdf/1303.4883"),
            "https://arxiv.org/pdf/1303.4883",
        )

    def test_a_document_link_in_a_result_offers_the_files_group(self) -> None:
        os.environ["ASTRA_FILE_RESULT_OFFER"] = "1"
        receipt = {
            "arguments": {"action": "read_url"},
            "success": True,
            "result": {
                "text": "View PDF",
                "links": ["https://arxiv.org/pdf/2111.00889"],
            },
        }
        self.assertTrue(self.live_gaps.result_has_document(receipt))
        self.assertFalse(self.live_gaps.result_has_document({
            "arguments": {"action": "web_search"},
            "result": {"text": "no document here"},
        }))
        schema = [
            {"function": {"name": "web_search"}},
            {"function": {"name": "fetch_file"}},
            {"function": {"name": "read_document"}},
        ]
        active = [schema[0]]
        offer = {"fetch_file", "read_document"}
        have = {item["function"]["name"] for item in active}
        active = active + [item for item in schema if item["function"]["name"] in offer and item["function"]["name"] not in have]
        self.assertEqual({item["function"]["name"] for item in active}, {"web_search", "fetch_file", "read_document"})

    def test_abs_page_keeps_the_pdf_link_in_the_text(self) -> None:
        jurist = _load(self.out / "patched" / "jurist_evidence.py", "jurist_evidence")
        html = (ROOT / "vendor" / "abs_page.html").read_text(encoding="utf-8")
        plain = jurist._PageText()
        plain.feed(html)
        self.assertNotIn("->", plain.text())
        os.environ["ASTRA_FILE_LINK_TEXT"] = "1"
        linked = jurist._PageText()
        linked.feed(html)
        text = linked.text()
        self.assertIn("View PDF -> https://arxiv.org/pdf/2111.00889", text)
        self.assertEqual(
            self.live_gaps.document_url(text),
            "https://arxiv.org/pdf/2111.00889",
        )

    def test_look_at_this_page_is_not_the_camera(self) -> None:
        import re
        see = re.compile(
            r"\blook\s+at\s+(?:me|this|it|that|my|what\s+i'?m)\b",
            re.I,
        )
        explicit = re.compile(
            r"\b(?:look at|see|inspect|describe)\s+(?:my|our|the)\s+(?:face|expression|clothes|shirt|room)\b"
            r"|\b(?:use|check|look through)\s+(?:the |your )?camera\b",
            re.I,
        )

        def wants_camera(text: str) -> bool:
            if explicit.search(text):
                return True
            if self.live_gaps.page_not_camera(text):
                return False
            return bool(see.search(text))

        self.assertTrue(wants_camera(PAGE))
        self.assertTrue(wants_camera("look at this"))
        self.assertTrue(wants_camera("look at my face"))
        os.environ["ASTRA_CAMERA_SKIP_PAGE"] = "1"
        self.assertFalse(wants_camera(PAGE))
        self.assertTrue(wants_camera("look at this"))
        self.assertTrue(wants_camera("look through the camera"))
        memory = self._patched_memory()
        self.assertLess(memory.find("page_not_camera"), memory.find("_SEE_WORDING.search"))
        self.assertIn("ASTRA_FILE_RESULT_OFFER", memory)
        ast.parse(memory)

    def _patched_memory(self) -> str:
        sys.path.insert(0, str(REPO / "staging" / "file_follow"))
        from integrate.apply_file_follow import _patch_memory
        source = (REPO / "staging" / "file_follow" / "vendor" / "memory_agent_arrival.py").read_text(encoding="utf-8")
        live = _patch_memory(source)
        return patch_text("memory_agent.py", live)


if __name__ == "__main__":
    unittest.main()
