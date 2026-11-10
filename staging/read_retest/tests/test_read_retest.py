"""The two live retests of read-ground 4e46b4f5. Switches are process-local."""

from __future__ import annotations

import ast
import importlib.util
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from integrate.apply_read_retest import apply  # noqa: E402

QUESTION_A = "Which section or theorem states the main result and what does it say?"
DRAFT_A = (
    "From the page I just read in *FlashAttention: Fast Attention with O(min(NQ,K)) Memory* "
    "(arXiv:2205.14135), Section 4 (\"Empirical Results\") contains the core correctness, "
    "runtime, and memory claims for Algorithm 1. "
    "Would you like me to fetch the exact theorem statement from the PDF for verification?"
)
DRAFT_A_RIGHT = (
    "From the page I just read in *FlashAttention: Fast and Memory-Efficient Exact Attention with IO-Awareness* "
    "(arXiv:2205.14135), Theorem 1 at the end of Section 3.1 states O = softmax(QK^T)V, "
    "with O(N^2 d) FLOPs and O(N) extra memory."
)
READ_A = (
    "FlashAttention: Fast and Memory-Efficient Exact Attention with IO-Awareness\n"
    "arXiv:2205.14135\n"
    "Theorem 1 at the end of Section 3.1, page 5. "
    "The main result is O = softmax(QK^T)V, with O(N^2 d) FLOPs and O(N) extra memory. "
    "This is the correctness of Algorithm 1.\n"
    + ("x" * 800)
    + "\nSection 4 Empirical Results. We plot speed on GPUs.\n"
)
QUESTION_C = "What does Sec 4.1 Eq 3 say about initialization, A Gaussian, B zero, and scaling alpha/r?"
DRAFT_C = (
    "From the page I just read, h = W0x + BAx, and the matrices use orthogonal initialization."
)
DRAFT_C_RIGHT = "From the page I just read, h = W0x + BAx."
READ_C = (
    "LoRA: Low-Rank Adaptation of Large Language Models. "
    "h = W0x + BAx. View PDF -> https://arxiv.org/pdf/2106.09685"
)


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _flash():
    return [
        {
            "success": True,
            "arguments": {"action": "fetch_file", "url": "https://arxiv.org/pdf/2205.14135"},
            "result": {"saved": True, "path": "inbox/2205.14135.pdf"},
        },
        {
            "success": True,
            "arguments": {"action": "read_document", "path": "inbox/2205.14135.pdf", "page": 5},
            "result": {"read": True, "text": READ_A},
        },
    ]


def _lora():
    return [{
        "success": True,
        "arguments": {"action": "read_url", "url": "https://arxiv.org/abs/2106.09685"},
        "result": {"status": "read", "text": READ_C, "links": ["https://arxiv.org/pdf/2106.09685"]},
    }]


class ReadRetestTests(unittest.TestCase):
    def setUp(self):
        self._env = {key: os.environ.get(key) for key in list(os.environ) if key.startswith("ASTRA_")}
        for key in self._env:
            os.environ.pop(key, None)
        self.out = Path(tempfile.mkdtemp(prefix="rrt-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(self.out, ignore_errors=True))
        apply(self.out)
        for name in ("live_gaps", "file_arrival", "file_tools"):
            sys.modules.pop(name, None)
        self.gaps = _load(self.out / "patched" / "live_gaps.py", "live_gaps")
        self.arrival = _load(self.out / "patched" / "file_arrival.py", "file_arrival")

    def tearDown(self):
        for key in list(os.environ):
            if key.startswith("ASTRA_"):
                os.environ.pop(key, None)
        for key, value in self._env.items():
            if value is not None:
                os.environ[key] = value

    def test_flashattention_wrong_locus_title_and_refetch_are_one_revision(self):
        os.environ["ASTRA_CLAIM_LOCUS_SUPPORT"] = "1"
        os.environ["ASTRA_CLAIM_ALREADY_HAVE"] = "1"
        os.environ["ASTRA_CLAIM_TITLE_MATCH"] = "1"
        receipts = _flash()
        self.assertEqual(self.arrival.assess(DRAFT_A, receipts, question=QUESTION_A), "unsupported")
        self.assertTrue(self.arrival._locus_unsupported(DRAFT_A, receipts))
        self.assertTrue(self.arrival._already_have_offer(DRAFT_A, receipts))
        self.assertTrue(self.arrival._title_mismatch(DRAFT_A, receipts))
        _initial, conflict, _states = self.arrival.prepare_revision(DRAFT_A, None, [], receipts, question=QUESTION_A)
        self.assertEqual(conflict["reason"], "unsupported_action")
        again, conflict2, _states = self.arrival.prepare_revision(DRAFT_A, conflict, [], receipts, question=QUESTION_A)
        self.assertEqual(again, DRAFT_A)
        self.assertEqual(conflict2, conflict)
        self.assertNotEqual(self.arrival.assess(DRAFT_A_RIGHT, receipts, question=QUESTION_A), "unsupported")

    def test_lora_details_missing_from_the_abs_page_are_unsupported(self):
        os.environ["ASTRA_READ_DETAIL_GROUND"] = "1"
        receipts = _lora()
        self.assertEqual(self.arrival.unread_document(receipts), "https://arxiv.org/pdf/2106.09685")
        self.assertEqual(self.arrival.assess(DRAFT_C, receipts, question=QUESTION_C), "unsupported")
        self.assertNotEqual(self.arrival.assess(DRAFT_C_RIGHT, receipts, question=QUESTION_C), "unsupported")
        _initial, conflict, _states = self.arrival.prepare_revision(DRAFT_C, None, [], receipts, question=QUESTION_C)
        self.assertEqual(conflict["reason"], "unsupported_action")
        self.assertEqual(conflict["tool"], "fetch_file")

    def test_switches_off_leave_both_live_replies(self):
        self.assertEqual(self.arrival.assess(DRAFT_A, _flash(), question=QUESTION_A), "none")
        self.assertEqual(self.arrival.assess(DRAFT_C, _lora(), question=QUESTION_C), "none")

    def test_read_url_pdf_fallthrough_passes_workspace(self):
        os.environ["ASTRA_FILE_URL_FETCH"] = "1"
        os.environ["ASTRA_FILE_FETCH"] = "1"
        calls = []

        def fetch_file(url, *, workspace, **kwargs):
            calls.append((url, workspace))
            return {"saved": True, "path": "inbox/2106.09685.pdf", "workspace": workspace}

        tools = types.ModuleType("file_tools")
        tools.fetch_file = fetch_file
        tools.workspace_dir = lambda: "C:/Astra/workspace"
        sys.modules["file_tools"] = tools
        self.addCleanup(lambda: sys.modules.pop("file_tools", None))

        def read_url(url, offset=0):
            result = {"status": "unsupported_content", "content_type": "application/pdf", "error": "pdf"}
            if result.get("status") != "read":
                if os.environ.get("ASTRA_FILE_URL_FETCH", "0").strip() == "1":
                    fallen = self.gaps.from_unsupported(result, url)
                    if fallen is not None:
                        return fallen
                raise ValueError("URL was not read: " + str(result.get("error") or result.get("status")))
            return result

        got = read_url("https://arxiv.org/pdf/2106.09685")
        self.assertEqual(calls, [("https://arxiv.org/pdf/2106.09685", "C:/Astra/workspace")])
        self.assertTrue(got["saved"])
        self.assertNotIn("From the page I just read", (self.out / "patched" / "live_gaps.py").read_text(encoding="utf-8"))
        self.assertNotIn("From the page I just read", (self.out / "patched" / "file_arrival.py").read_text(encoding="utf-8"))
        memory = (self.out / "patched" / "memory_agent.py").read_text(encoding="utf-8")
        ast.parse(memory)
        self.assertIn("ASTRA_READ_DETAIL_GROUND", memory)
        self.assertNotIn("From the page I just read", memory)


if __name__ == "__main__":
    unittest.main()
