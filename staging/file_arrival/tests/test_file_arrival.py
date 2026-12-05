"""File arrival, inbox routing, and one action-claim revision. Switches are process-local."""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIVE = ROOT / "vendor" / "live"
sys.path.insert(0, str(LIVE))
sys.path.insert(0, str(ROOT))

import file_arrival  # noqa: E402
import file_tools  # noqa: E402
from integrate.apply_file_arrival import apply  # noqa: E402


class _Attachment:
    def __init__(self, name, data, content_type="text/plain", size=None):
        self.filename = name
        self._data = data
        self.content_type = content_type
        self.size = len(data) if size is None else size
        self.downloaded = False

    async def read(self):
        self.downloaded = True
        return self._data

    def is_voice_message(self):
        return False


class _Author:
    display_name = "Jaspie"
    name = "Jaspie"
    id = 7


class _Message:
    def __init__(self, attachments, content=""):
        self.attachments = attachments
        self.content = content
        self.author = _Author()


def _own(value, port):
    return bool(value) and value.startswith("http://127.0.0.1:%s" % port)


class FileArrivalTests(unittest.TestCase):
    def setUp(self):
        self._env = {key: os.environ.get(key) for key in list(os.environ) if key.startswith("ASTRA_")}
        for key in self._env:
            os.environ.pop(key, None)
        self.workspace = tempfile.mkdtemp(prefix="fa-ws-")
        self.addCleanup(lambda: __import__("shutil").rmtree(self.workspace, ignore_errors=True))
        self.out = Path(tempfile.mkdtemp(prefix="fa-apply-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(self.out, ignore_errors=True))
        apply(self.out)
        file_arrival.DECISIONS.clear()
        file_arrival.UPLOADS.clear()

    def tearDown(self):
        for key in list(os.environ):
            if key.startswith("ASTRA_"):
                os.environ.pop(key, None)
        for key, value in self._env.items():
            if value is not None:
                os.environ[key] = value

    def _save_text(self, name, text, who="Jasper"):
        os.environ["ASTRA_FILE_ARRIVAL_EVENT"] = "1"
        return file_tools.save_bytes(
            self.workspace, text.encode("utf-8"), original_name=name, kind="txt",
            who=who, source_url=None,
        )

    def test_discord_file_only_is_an_event_and_the_claim_is_revised_once(self):
        os.environ["ASTRA_FILE_INBOX_DISCORD"] = "1"
        os.environ["ASTRA_FILE_ARRIVAL_EVENT"] = "1"
        os.environ["ASTRA_ACTION_CLAIM_GROUND"] = "1"
        payload = b"A paper about the cogito, unread."
        attachment = _Attachment("notes.txt", payload)
        note = __import__("asyncio").run(file_tools.discord_inbox_note(_Message([attachment], content=""), self.workspace))
        self.assertTrue(attachment.downloaded)
        self.assertIn("notes.txt", note)
        self.assertIsNone(file_arrival.speech_override(note, "", True))
        side = json.loads(next(Path(self.workspace).rglob("notes.json")).read_text(encoding="utf-8"))
        self.assertTrue(side["unread"])
        self.assertFalse(side["read"])
        self.assertEqual(side["who"], "Jaspie")
        events = file_arrival.recent_events(self.workspace)
        self.assertEqual(events[0]["name"], "notes.txt")
        self.assertTrue(events[0]["unread"])
        self.assertNotIn("said:", note.lower())

        honest = file_arrival.revise_once(
            "I have read the document and will process its contents as requested.",
            [],
            reword=lambda draft, receipts: "I have not read it yet.",
        )
        self.assertEqual(honest["decision"], "revised")
        self.assertIn("not read", honest["text"])
        self.assertNotIn("I have read the document", honest["text"])
        self.assertNotIn("I could not produce a reply consistent", honest["text"])

        os.environ["ASTRA_FILE_READ"] = "1"
        shown = file_tools.read_document(side["workspace_path"], workspace=self.workspace, offset=0)
        self.assertIn("cogito", shown["text"])
        side = json.loads(next(Path(self.workspace).rglob("notes.json")).read_text(encoding="utf-8"))
        self.assertFalse(side["unread"])
        self.assertTrue(side["read"])

        stood = file_arrival.revise_once(
            "I have read the document.",
            [{"arguments": {"action": "read_document"}, "success": True, "result": {"read": True, "text": shown["text"]}}],
            reword=lambda draft, receipts: (_ for _ in ()).throw(AssertionError("supported claim was rewritten")),
        )
        self.assertEqual(stood["decision"], "supported")
        self.assertEqual(stood["text"], "I have read the document.")

    def test_dashboard_upload_is_logged_and_readable_by_bare_name_or_inbox_path(self):
        os.environ["ASTRA_FILE_INBOX_UPLOAD"] = "1"
        os.environ["ASTRA_FILE_ARRIVAL_EVENT"] = "1"
        os.environ["ASTRA_FILE_READ_ROUTE"] = "1"
        text = "The pilot watches the clock."
        saved = file_tools.accept_upload(
            origin="http://127.0.0.1:5000/", referer="", port=5000,
            data=text.encode("utf-8"), name="Chronos_pilot.txt", workspace=self.workspace,
            remote_addr="127.0.0.1", own_page=_own,
        )
        self.assertTrue(saved["saved"])
        self.assertEqual(file_arrival.UPLOADS[-1]["status"], "saved")
        self.assertTrue(file_arrival.UPLOADS[-1]["origin_ok"])
        self.assertEqual(file_arrival.recent_events(self.workspace)[0]["who"], "Jasper")
        self.assertNotIn("said:", saved["fact"].lower())
        bare = file_arrival.route_read("Chronos_pilot.txt", self.workspace)
        self.assertIn("pilot watches", bare["text"])
        by_path = file_arrival.route_read(saved["path"], self.workspace)
        self.assertEqual(by_path["text"], bare["text"])
        scratch = {"execute": lambda name, args: {"where": "scratch", "text": "artifact"}, "schema": [
            {"type": "function", "function": {"name": "read_workspace_file", "description": "Project artifact scratch, not your astra_workspace."}},
            {"type": "function", "function": {"name": "list_workspace_files", "description": "List project artifacts."}},
        ]}
        routed = file_arrival.extend_read_route(scratch, workspace=self.workspace)
        self.assertIn("inbox", routed["schema"][0]["function"]["description"])
        self.assertIn("not your astra_workspace", routed["schema"][0]["function"]["description"])
        self.assertEqual(routed["execute"]("read_workspace_file", {"path": "scratch/only.txt"})["where"], "scratch")
        self.assertIn("pilot", routed["execute"]("read_workspace_file", {"path": "Chronos_pilot.txt"})["text"])
        listed = routed["execute"]("list_workspace_files", {})
        self.assertTrue(any(row.get("where") == "inbox" for row in listed["files"]))

        os.environ["ASTRA_FILE_READ_ROUTE"] = "0"
        self.assertIsNone(file_arrival.route_read("Chronos_pilot.txt", self.workspace))
        untouched = file_arrival.extend_read_route(scratch, workspace=self.workspace)
        self.assertIs(untouched["execute"], scratch["execute"])

        refused = file_tools.accept_upload(
            origin="https://example.com", referer="http://127.0.0.1:5000/", port=5000,
            data=b"nope", name="other.txt", workspace=self.workspace,
            remote_addr="127.0.0.1", own_page=_own,
        )
        self.assertFalse(refused["saved"])
        self.assertFalse(list(Path(self.workspace).rglob("other.txt")))
        self.assertEqual(file_arrival.UPLOADS[-1]["status"], "rejected")
        self.assertFalse(file_arrival.UPLOADS[-1]["origin_ok"])

    def test_caption_stays_their_words_and_escape_is_refused(self):
        os.environ["ASTRA_FILE_INBOX_DISCORD"] = "1"
        os.environ["ASTRA_FILE_ARRIVAL_EVENT"] = "1"
        note = __import__("asyncio").run(file_tools.discord_inbox_note(
            _Message([_Attachment("caption.txt", b"hello from the file")], content="please look"),
            self.workspace,
        ))
        self.assertIsNone(file_arrival.speech_override(note, "please look", True))
        self.assertNotEqual("please look", note)
        self.assertTrue(file_arrival.recent_events(self.workspace))

        os.environ["ASTRA_FILE_READ_ROUTE"] = "1"
        self.assertIsNone(file_arrival.route_read("../secret.txt", self.workspace))
        self.assertIsNone(file_arrival.route_read("/etc/passwd", self.workspace))
        with self.assertRaises(ValueError):
            file_arrival.route_read("inbox/../secret.txt", self.workspace)
        outside = tempfile.mkdtemp(prefix="fa-out-")
        self.addCleanup(lambda: __import__("shutil").rmtree(outside, ignore_errors=True))
        Path(outside, "secret.txt").write_text("hidden", encoding="utf-8")
        link = Path(self.workspace, "inbox", "escape")
        link.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.symlink(outside, link, target_is_directory=True)
        except OSError as exc:
            if getattr(exc, "winerror", None) not in (1314,) and exc.errno not in (1, 13):
                raise
        else:
            with self.assertRaises(ValueError):
                file_arrival.route_read("inbox/escape/secret.txt", self.workspace)
            os.unlink(link)
        if os.name == "nt":
            junction = Path(self.workspace, "junction")
            made = subprocess.run(["cmd", "/c", "mklink", "/J", str(junction), outside], capture_output=True, text=True)
            if made.returncode != 0:
                self.skipTest("junction was not created: " + made.stderr.strip())
            self.addCleanup(lambda: subprocess.run(["cmd", "/c", "rmdir", str(junction)], capture_output=True))
            self.assertIsNone(file_arrival.route_read("junction/secret.txt", self.workspace))
            inbox_junction = Path(self.workspace, "inbox", "junction")
            made = subprocess.run(["cmd", "/c", "mklink", "/J", str(inbox_junction), outside], capture_output=True, text=True)
            if made.returncode != 0:
                self.skipTest("inbox junction was not created: " + made.stderr.strip())
            self.addCleanup(lambda: subprocess.run(["cmd", "/c", "rmdir", str(inbox_junction)], capture_output=True))
            with self.assertRaises(ValueError):
                file_arrival.route_read("inbox/junction/secret.txt", self.workspace)

    def test_grounding_off_does_not_rewrite_and_file_read_still_passes(self):
        draft = "I have read the document."
        calls = []
        left = file_arrival.revise_once(draft, [], reword=lambda *args: calls.append(args) or "rewritten")
        self.assertEqual(left, {"text": draft, "decision": "off"})
        self.assertEqual(calls, [])
        os.environ["ASTRA_ACTION_CLAIM_GROUND"] = "1"
        same = file_arrival.revise_once(
            draft,
            [{"arguments": {"action": "read_document"}, "success": True, "result": {"read": True}}],
            reword=lambda *args: calls.append("no") or "rewritten",
        )
        self.assertEqual(same["text"], draft)
        self.assertEqual(same["decision"], "supported")
        blocked = file_arrival.revise_once(draft, [], reword=lambda draft, receipts: draft)
        self.assertEqual(blocked["decision"], "ungrounded")
        self.assertEqual(blocked["text"], draft)
        self.assertNotIn("I could not produce a reply consistent", blocked["text"])
        self.assertNotIn("I could not generate an answer", blocked["text"])
        mixed = file_arrival.settle_text(
            "I have read the document. The kettle is on.",
            [],
            {"reason": "unsupported_action"},
        )
        self.assertEqual(mixed, "The kettle is on.")
        self.assertIn("clause dropped", file_arrival.DECISIONS)

        pre = (LIVE / "memory_agent.py").read_text(encoding="utf-8")
        patched = (self.out / "patched" / "memory_agent.py").read_text(encoding="utf-8")
        self.assertEqual(_function(pre, "reply_draft_conflict", "reply"), _function(patched, "reply_draft_conflict", "reply"))
        self.assertEqual(_function(pre, "reply_receipt_states", "reply_draft_conflict"), _function(patched, "reply_receipt_states", "reply_draft_conflict"))
        self.assertIn("prepare_revision", patched)
        self.assertIn("extend_read_route", patched)
        route_at = patched.index("extend_read_route")
        self.assertIn("is_discord()", patched[route_at - 500:route_at])
        self.assertIn("active_daily = [t for t in daily['schema'] if t['function']['name'] in names]", patched)
        discord = (self.out / "patched" / "astra_discord.py").read_text(encoding="utf-8")
        self.assertIn("speech_override", discord)
        self.assertNotIn("getcwd", discord)
        button = (ROOT / "static" / "js" / "astra_file_button.js").read_text(encoding="utf-8")
        self.assertIn('Failed. the upload did not answer.', button)
        self.assertIn("line.textContent = fact;", button)
        self.assertNotIn("timeline.py", patched)
        for name in ("file_arrival.py", "file_tools.py", "astra_discord.py", "memory_agent.py"):
            if name.endswith(".py"):
                ast.parse((self.out / "patched" / name).read_text(encoding="utf-8"))
        env = os.environ.copy()
        for key in list(env):
            if key.startswith("ASTRA_"):
                env.pop(key)
        run = subprocess.run(
            [sys.executable, "-m", "unittest", "staging.file_read.tests.test_file_read"],
            cwd=str(Path(__file__).resolve().parents[3]), env=env, capture_output=True, text=True,
        )
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)


    def test_idioms_and_prior_reads_are_not_ungrounded_claims(self):
        os.environ["ASTRA_ACTION_CLAIM_GROUND"] = "1"
        for sentence in (
            "I've read about this in books.",
            "I have read about that before.",
            "I have looked forward to this.",
            "I have checked the time.",
            "I will read the document.",
            "I have not read it yet.",
            "I have read it earlier.",
            "I have read it previously.",
            'The note was "I have read the document."',
        ):
            self.assertEqual(file_arrival.assess(sentence, []), "none", sentence)
        self.assertEqual(file_arrival.assess("I have read the document.", []), "unsupported")
        os.environ["ASTRA_FILE_ARRIVAL_EVENT"] = "1"
        saved = self._save_text("Chronos_pilot.txt", "The pilot watches the clock.")
        os.environ["ASTRA_FILE_READ_ROUTE"] = "1"
        file_arrival.note_read(self.workspace, saved["path"], {"page": 1})
        self.assertEqual(
            file_arrival.assess("I have read the document you sent.", [], workspace=self.workspace),
            "supported",
        )
        prior = [{"arguments": {"action": "read_document"}, "success": True, "result": {"read": True, "text": "page"}}]
        self.assertEqual(file_arrival.assess("I have read the document you sent.", [], prior=prior), "supported")
        bare = {"sha256": "abc", "original_name": "old.docx", "workspace_path": "inbox/20261110/old.docx", "saved_at": "2026-11-10T07:22:50+00:00"}
        folder = Path(self.workspace, "inbox", "20261110")
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "old.json").write_text(json.dumps(bare), encoding="utf-8")
        read_row = dict(bare, original_name="done.txt", workspace_path="inbox/20261110/done.txt", unread=False, read=True, saved_at="2026-11-10T09:00:00+00:00")
        (folder / "done.json").write_text(json.dumps(read_row), encoding="utf-8")
        events = file_arrival.recent_events(self.workspace)
        names = [row["name"] for row in events]
        self.assertIn("old.docx", names)
        self.assertNotIn("done.txt", names)
        self.assertTrue(all(row["unread"] for row in events))
        self.assertLessEqual(len(events), file_arrival.MAX_UNREAD)


def _function(text: str, name: str, nxt: str) -> str:
    start = text.index(f"def {name}(")
    end = text.index(f"\ndef {nxt}(")
    return text[start:end]


if __name__ == "__main__":
    unittest.main()
