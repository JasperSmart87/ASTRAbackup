"""The 1303.4883 locus miss and the 2204.07706 abstract-only answer. Switches are process-local."""

from __future__ import annotations

import ast
import importlib.util
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from integrate.apply_read_ground import (  # noqa: E402
    ACTIVITY_REVIEW,
    DAILY_AGENDA,
    DREAM_EXEC,
    FILE_ARRIVAL,
    FILE_TOOLS,
    LIVE_GAPS,
    MEMORY,
    RESEARCH_AWAKE,
    RESEARCH_REQUEST,
    apply,
)

DRAFT_A = (
    "the sufficient conditions for total disconnectedness are laid out in Section 2, "
    "specifically around Proposition 2.5 and its proof sketch."
)
DRAFT_A_RIGHT = "The sufficient conditions are Theorem 1 in Section 5."
QUESTION_C = "Have a look at this page and state the theorem: https://arxiv.org/abs/2204.07706"
DRAFT_C = (
    "It suffices to check finitely many Hata graphs. "
    "Would you like me to inspect the PDF?"
)
QUESTION_SUMMARY = "What does the abstract say about this paper?"
DRAFT_SUMMARY = "It suffices to check finitely many Hata graphs."


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _reads():
    return [
        {
            "success": True,
            "arguments": {"action": "read_document", "path": "inbox/1303.4883.pdf", "page": 1},
            "result": {"read": True, "text": "Introduction. The construction starts from a square grid."},
        },
        {
            "success": True,
            "arguments": {"action": "read_document", "path": "inbox/1303.4883.pdf", "page": 14},
            "result": {
                "read": True,
                "text": "Theorem 1 in Section 5. If there exist two distinct types of patterns, T1 and T2.",
            },
        },
    ]


def _abs_page():
    return {
        "success": True,
        "arguments": {"action": "read_url", "url": "https://arxiv.org/abs/2204.07706"},
        "result": {
            "status": "read",
            "text": (
                "On the existence of cut points of connected generalized Sierpinski carpets. "
                "It suffices to check finitely many Hata graphs. "
                "View PDF -> /pdf/2204.07706"
            ),
            "links": ["https://arxiv.org/pdf/2204.07706"],
        },
    }


class _BudgetError(Exception):
    pass


class ReadGroundTests(unittest.TestCase):
    def setUp(self):
        self._env = {key: os.environ.get(key) for key in list(os.environ) if key.startswith("ASTRA_")}
        for key in self._env:
            os.environ.pop(key, None)
        self.out = Path(tempfile.mkdtemp(prefix="rg-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(self.out, ignore_errors=True))
        self.manifest = apply(self.out)
        for name in ("live_gaps", "file_arrival", "memory_agent", "research_awake"):
            sys.modules.pop(name, None)
        self.live_gaps = _load(self.out / "patched" / "live_gaps.py", "live_gaps")
        self.arrival = _load(self.out / "patched" / "file_arrival.py", "file_arrival")

    def tearDown(self):
        for key in list(os.environ):
            if key.startswith("ASTRA_"):
                os.environ.pop(key, None)
        for key, value in self._env.items():
            if value is not None:
                os.environ[key] = value

    def test_preimages_are_the_live_files(self):
        files = self.manifest["files"]
        self.assertEqual(files["memory_agent.py"]["preimage_sha256"], MEMORY)
        self.assertEqual(files["live_gaps.py"]["preimage_sha256"], LIVE_GAPS)
        self.assertEqual(files["file_arrival.py"]["preimage_sha256"], FILE_ARRIVAL)
        self.assertEqual(files["file_tools.py"]["preimage_sha256"], FILE_TOOLS)
        self.assertEqual(files["research_request.py"]["preimage_sha256"], RESEARCH_REQUEST)
        self.assertEqual(files["daily_agenda.py"]["preimage_sha256"], DAILY_AGENDA)
        self.assertEqual(files["dream_exec.py"]["preimage_sha256"], DREAM_EXEC)
        self.assertEqual(files["research_awake.py"]["preimage_sha256"], RESEARCH_AWAKE)
        self.assertEqual(files["activity_review.py"]["preimage_sha256"], ACTIVITY_REVIEW)
        self.assertTrue(files["activity_review.py"]["normalize_newlines"])
        self.assertFalse(files["live_gaps.py"]["patched"])
        self.assertFalse(files["file_tools.py"]["patched"])
        awake = json.loads(
            (ROOT.parents[1] / "staging" / "research_awake" / "MANIFEST.json").read_text(encoding="utf-8")
        )
        self.assertEqual(awake["files"]["activity_review.py"]["target_sha256"], ACTIVITY_REVIEW)

    def test_wrong_locus_on_1303_is_unsupported_and_the_right_one_is_not(self):
        os.environ["ASTRA_CLAIM_LOCUS_GROUND"] = "1"
        reads = _reads()
        self.assertEqual(self.arrival.assess(DRAFT_A, reads), "unsupported")
        initial, conflict, _states = self.arrival.prepare_revision(DRAFT_A, None, [], reads)
        self.assertEqual(conflict["reason"], "unsupported_action")
        self.assertEqual(conflict["document"], "")
        again, conflict2, _states = self.arrival.prepare_revision(DRAFT_A, conflict, [], reads)
        self.assertEqual(conflict2, conflict)
        self.assertEqual(again, DRAFT_A)
        self.assertNotEqual(self.arrival.assess(DRAFT_A_RIGHT, reads), "unsupported")
        calls = []

        def reword(draft, receipts):
            calls.append(draft)
            return draft

        self.arrival.revise_once(DRAFT_A, reads, reword=reword)
        self.assertEqual(len(calls), 1)

    def test_abs_page_permission_is_one_revision_with_fetch_offered(self):
        os.environ["ASTRA_READ_SUFFICIENCY"] = "1"
        receipt = _abs_page()
        self.assertEqual(
            self.live_gaps.document_url(json.dumps(receipt["result"])),
            "https://arxiv.org/pdf/2204.07706",
        )
        self.assertEqual(self.arrival.assess(DRAFT_C, [receipt], question=QUESTION_C), "unsupported")
        self.assertEqual(self.arrival.unread_document([receipt]), "https://arxiv.org/pdf/2204.07706")
        _initial, conflict, _states = self.arrival.prepare_revision(
            DRAFT_C, None, [], [receipt], question=QUESTION_C,
        )
        self.assertEqual(conflict["reason"], "unsupported_action")
        self.assertEqual(conflict["tool"], "fetch_file")
        self.assertEqual(conflict["document"], "https://arxiv.org/pdf/2204.07706")
        _again, conflict2, _states = self.arrival.prepare_revision(
            DRAFT_C, conflict, [], [receipt], question=QUESTION_C,
        )
        self.assertEqual(conflict2, conflict)
        fetched = {
            "success": True,
            "arguments": {"action": "fetch_file", "url": "https://arxiv.org/pdf/2204.07706"},
            "result": {"saved": True, "path": "inbox/2204.07706.pdf"},
        }
        kept, skipped, _states = self.arrival.prepare_revision(
            DRAFT_C, None, [], [receipt, fetched], question=QUESTION_C,
        )
        self.assertEqual(kept, DRAFT_C)
        self.assertIsNone(skipped)
        fetched = {
            "success": True,
            "arguments": {"action": "read_document", "path": "inbox/2204.07706.pdf"},
            "result": {"read": True, "text": "Theorem 1. The carpet has a cut point."},
        }
        self.assertEqual(self.arrival.unread_document([receipt, fetched]), "")
        self.assertNotEqual(
            self.arrival.assess(DRAFT_SUMMARY, [receipt], question=QUESTION_SUMMARY),
            "unsupported",
        )
        self.assertNotEqual(
            self.arrival.assess(
                DRAFT_SUMMARY + " Would you like me to inspect the PDF?",
                [receipt],
                question=QUESTION_SUMMARY,
            ),
            "unsupported",
        )

    def test_switches_off_match_the_unpatched_decisions(self):
        self.assertEqual(self.arrival.assess(DRAFT_A, _reads()), "none")
        self.assertEqual(self.arrival.assess(DRAFT_C, [_abs_page()], question=QUESTION_C), "none")
        initial, conflict, _states = self.arrival.prepare_revision(DRAFT_A, None, [], _reads())
        self.assertEqual(initial, DRAFT_A)
        self.assertIsNone(conflict)
        memory = (self.out / "patched" / "memory_agent.py").read_text(encoding="utf-8")
        ast.parse(memory)
        self.assertEqual(memory.count("_sufficiency_offered = True"), 1)
        self.assertNotIn("read_sufficiency_offer", memory)
        self.assertLess(memory.index("attempt('dialogue-trimmed')"), memory.index("attempt('results')"))
        self.assertIn("ASTRA_REPLY_FRESH_READ_FIRST", memory)

    def test_fresh_read_is_kept_ahead_of_the_old_proposition(self):
        os.environ["ASTRA_REPLY_FRESH_READ_FIRST"] = "1"
        agent = self._budget_module()
        receipt = {
            "success": True,
            "arguments": {"action": "read_document", "path": "inbox/1303.4883.pdf"},
            "result": {
                "read": True,
                "text": "Section 2 opens the construction. " + ("x" * 4000) + " Theorem 1 in Section 5.",
            },
        }
        dialogue = [{
            "astra_replied": "Section 2, Proposition 2.5 of 1303.4883 says the removed squares stay disjoint.",
        }]
        seen = []

        def fit_messages(messages, reserve=0):
            text = messages[0]["content"]
            seen.append(text)
            if "Theorem 1" in text and "Proposition 2.5" not in text:
                return None
            raise _BudgetError()

        self._install_budget(agent, fit_messages)
        evidence = {"recent_dialogue": dialogue, "tool_results": [receipt]}
        blob = json.dumps(evidence)
        _q, system, honest = agent._reply_budget_deep("inst\n" + blob, "inst\n" + blob, "state the section", 192, evidence, blob, [receipt])
        self.assertIsNone(honest)
        self.assertIn("Theorem 1", system)
        self.assertNotIn("Proposition 2.5", system)
        self.assertTrue(seen)
        os.environ["ASTRA_REPLY_FRESH_READ_FIRST"] = "0"
        evidence = {"recent_dialogue": dialogue, "tool_results": [receipt]}
        blob = json.dumps(evidence)
        _q, system, honest = agent._reply_budget_deep("inst\n" + blob, "inst\n" + blob, "state the section", 192, evidence, blob, [receipt])
        self.assertIsNotNone(honest)
        self.assertTrue(any("Proposition 2.5" in text and "Theorem 1" not in text for text in seen))
        os.environ["ASTRA_REPLY_FRESH_READ_FIRST"] = "1"
        kept = agent._cap_receipt(receipt, 300, floor=len(receipt["result"]["text"]))
        self.assertIn("Theorem 1", json.dumps(kept))
        os.environ["ASTRA_REPLY_FRESH_READ_FIRST"] = "0"
        cut = agent._cap_receipt(receipt, 300, floor=len(receipt["result"]["text"]))
        self.assertNotIn("Theorem 1", json.dumps(cut))

    def test_revision_fetch_is_one_step_on_the_same_receipts(self):
        os.environ["ASTRA_CLAIM_LOCUS_GROUND"] = "1"
        os.environ["ASTRA_READ_SUFFICIENCY"] = "1"
        os.environ["ASTRA_REPLY_FRESH_READ_FIRST"] = "1"
        os.environ["ASTRA_RESEARCH_AWAKE"] = "1"
        abstract = _abs_page()
        fetched = {
            "success": True,
            "arguments": {"action": "fetch_file", "url": "https://arxiv.org/pdf/2204.07706"},
            "result": {"saved": True, "path": "inbox/2204.07706.pdf"},
        }
        read = {
            "success": True,
            "arguments": {"action": "read_document", "path": "inbox/2204.07706.pdf"},
            "result": {"read": True, "text": "Opening. " + ("x" * 4000) + " Theorem 1 in Section 5."},
        }
        receipts = [abstract, fetched, read]
        seen = self.arrival.turn_reads(receipts)
        self.assertEqual([id(row) for row in seen], [id(row) for row in receipts])
        self.assertEqual(
            {self.arrival.document_key(row) for row in seen},
            {"2204.07706"},
        )
        self.assertEqual(self.arrival.assess(DRAFT_A, receipts), "unsupported")
        self.assertNotEqual(self.arrival.assess(DRAFT_A_RIGHT, receipts), "unsupported")
        self.assertEqual(self.arrival.unread_document(receipts), "")
        self.assertNotEqual(
            self.arrival.assess(DRAFT_C, receipts, question=QUESTION_C),
            "unsupported",
        )
        dialogue = [{"astra_replied": "Section 2, Proposition 2.5 of 2204.07706 is the whole result."}]
        evidence = {"recent_dialogue": dialogue, "tool_results": [read]}
        blob = json.dumps(evidence)
        agent = self._budget_module()

        def fit_messages(messages, reserve=0):
            text = messages[0]["content"]
            if "Theorem 1" in text and "Proposition 2.5" not in text:
                return None
            raise _BudgetError()

        self._install_budget(agent, fit_messages)
        _q, system, honest = agent._reply_budget_deep(
            "inst\n" + blob, "inst\n" + blob, QUESTION_C, 192, evidence, blob, receipts,
        )
        self.assertIsNone(honest)
        self.assertIn("Theorem 1", system)
        self.assertNotIn("Proposition 2.5", system)
        steps = []
        request = types.ModuleType("research_request")
        request.is_open = lambda: True
        request.consume = lambda query="", summary="", tags=None, force_close=False: steps.append(query) or True
        saved = sys.modules.get("research_request")
        sys.modules["research_request"] = request
        self.addCleanup(lambda: sys.modules.__setitem__("research_request", saved) if saved is not None else sys.modules.pop("research_request", None))
        awake = _load(self.out / "patched" / "research_awake.py", "research_awake_one_step")
        done = awake.play_quiet_turn(receipts)
        self.assertLessEqual(done["consumed"], 1)
        self.assertEqual(done["consumed"], 1)
        self.assertEqual(len(steps), 1)

    def test_second_c29_request_leaves_one_open_chain(self) -> None:
        os.environ["ASTRA_RESEARCH_AWAKE"] = "1"
        saved = {name: sys.modules.get(name) for name in ("research_request", "research_awake")}
        rr = _load(self.out / "patched" / "research_request.py", "research_request")
        rr.STATE_PATH = self.out / "one-request.json"
        awake = _load(self.out / "patched" / "research_awake.py", "research_awake")

        def _restore() -> None:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module

        self.addCleanup(_restore)
        first = rr.request("C29 the carpet dimension", by="jasper", max_steps=3)
        self.assertTrue(rr.consume(query="dream read of C29", summary="dream"))
        awake_turn = awake.play_quiet_turn([{
            "success": True,
            "arguments": {"action": "web_search", "query": "awake C29"},
            "result": "awake finding",
        }])
        self.assertEqual(awake_turn["consumed"], 1)
        shared = rr.read()
        self.assertEqual(len(shared["chain"]), 2)
        self.assertEqual(shared["chain"][0]["query"], "dream read of C29")
        self.assertEqual(shared["chain"][1]["query"], "awake C29")
        self.assertEqual(shared["remaining"], 1)
        again = rr.request("Keep going on C29", by="astra", max_steps=3)
        self.assertEqual(again["chain"], shared["chain"])
        self.assertEqual(again["remaining"], 1)
        self.assertEqual(again["at"], first["at"])
        self.assertEqual(again["topic"], first["topic"])
        self.assertTrue(again["open"])
        on_disk = json.loads(rr.STATE_PATH.read_text(encoding="utf-8"))
        self.assertIsInstance(on_disk, dict)
        self.assertTrue(on_disk["open"])
        self.assertNotIn("requests", on_disk)
        extended = rr.request("C29 with a longer chain", max_steps=5)
        self.assertEqual(extended["max_steps"], 5)
        self.assertEqual(extended["remaining"], 3)
        self.assertEqual(len(extended["chain"]), 2)
        self.assertEqual(json.loads(rr.STATE_PATH.read_text(encoding="utf-8"))["open"], True)

    def test_research_awake_log_reaches_the_file_logger(self):
        import log as astra_log

        path = self.out / "astra.log"
        os.environ["ASTRA_LOG_FILE"] = str(path)
        sink = astra_log._SINK
        handle = sink.get("fh")
        if handle is not None and not handle.closed:
            handle.close()
        sink.update(ready=False, fh=None, path=None, size=0, dead=False, max=0, keep=0)

        def _restore_sink():
            current = sink.get("fh")
            if current is not None and not current.closed:
                current.close()
            sink.update(ready=False, fh=None, path=None, size=0, dead=False, max=0, keep=0)

        self.addCleanup(_restore_sink)
        module = _load(self.out / "patched" / "research_awake.py", "research_awake_logged")
        module.log.info("[RESEARCH-AWAKE] free tick charged %.0fs (total %.0fs)", 60, 120)
        text = path.read_text(encoding="utf-8")
        self.assertIn("[RESEARCH-AWAKE] free tick charged 60s (total 120s)", text)
        self.assertIn("[RESEARCH_AWAKE]", text)

    def _budget_module(self):
        source = (self.out / "patched" / "memory_agent.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        wanted = {
            "_receipt_json", "_cut_mark", "_shrink_value", "_fresh_read_first", "_fresh_flat",
            "_fresh_success", "_fresh_ids", "_fresh_competes", "_read_floor", "_cap_receipt",
            "_tool_name", "_deep_tail", "_deep_collapse", "_budget_honest_reply", "_reply_budget_deep",
            "REPLY_RECEIPT_CHARS", "REPLY_SUMMARY_CHARS", "_DEEP_DROP", "_DEEP_PRESENT_KEEP",
            "_DEEP_SILENT_TOOLS", "_FRESH", "_FRESH_LOCUS", "_FRESH_ID",
        }
        parts = []
        for node in tree.body:
            names = set()
            if isinstance(node, ast.FunctionDef):
                names.add(node.name)
            elif isinstance(node, ast.Assign):
                for target in node.targets:
                    names |= self._assigned(target)
            if names & wanted:
                parts.append(ast.get_source_segment(source, node))
        her_way = types.ModuleType("her_way")
        her_way.on = lambda name: False
        sys.modules["her_way"] = her_way
        namespace = {"os": os, "re": __import__("re"), "json": json}
        exec("\n\n".join(parts), namespace)
        return types.SimpleNamespace(**namespace)

    def _assigned(self, node):
        if isinstance(node, ast.Name):
            return {node.id}
        if isinstance(node, (ast.Tuple, ast.List)):
            found = set()
            for item in node.elts:
                found |= self._assigned(item)
            return found
        return set()

    def _install_budget(self, agent, fit_messages):
        token_account = types.ModuleType("token_account")
        token_account.TokenBudgetError = _BudgetError
        token_account.RESERVE_MIN = 32
        token_account.fit_messages = fit_messages
        sys.modules["token_account"] = token_account


if __name__ == "__main__":
    unittest.main()
