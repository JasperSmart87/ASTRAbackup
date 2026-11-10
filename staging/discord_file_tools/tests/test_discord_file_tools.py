"""Discord may list and read a file she was sent. Switches are process-local."""

from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = Path(__file__).resolve().parents[3]
FILE_TOOLS = REPO / "staging" / "file_arrival"
LIVE = FILE_TOOLS / "vendor" / "live"
sys.path.insert(0, str(LIVE))
sys.path.insert(0, str(FILE_TOOLS))
sys.path.insert(0, str(ROOT))

import discord_file_tools  # noqa: E402
import file_tools  # noqa: E402
from integrate.apply_discord_file_tools import apply_file, apply_text  # noqa: E402


def _load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _schema(*names: str):
    return [{"type": "function", "function": {"name": name}} for name in names]


class _Attachment:
    def __init__(self, name, data):
        self.filename = name
        self._data = data
        self.content_type = "text/plain"
        self.size = len(data)

    async def read(self):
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


class DiscordFileToolTests(unittest.TestCase):
    def setUp(self):
        self._env = {key: os.environ.get(key) for key in list(os.environ) if key.startswith("ASTRA_")}
        for key in self._env:
            os.environ.pop(key, None)
        self.workspace = tempfile.mkdtemp(prefix="dft-ws-")
        self.addCleanup(lambda: __import__("shutil").rmtree(self.workspace, ignore_errors=True))
        patched = Path(tempfile.mkdtemp(prefix="dft-patch-")) / "dialogue_context.py"
        self.addCleanup(lambda: __import__("shutil").rmtree(patched.parent, ignore_errors=True))
        patched.write_text((ROOT / "vendor" / "fixture" / "dialogue_context.py").read_text(encoding="utf-8"), encoding="utf-8")
        apply_file(patched)
        self.dialogue = _load(patched, "dialogue_context_patched")
        os.environ["ASTRA_DIALOGUE_DISCORD"] = "1"

    def tearDown(self):
        for key in list(os.environ):
            if key.startswith("ASTRA_"):
                os.environ.pop(key, None)
        for key, value in self._env.items():
            if value is not None:
                os.environ[key] = value

    def _names(self, schema):
        return {tool["function"]["name"] for tool in self.dialogue.filter_schema(schema)}

    def test_switch_off_leaves_the_discord_set_unchanged(self):
        offered = _schema("search", "read_document", "list_inbox", "fetch_file", "read_url")
        os.environ["ASTRA_FILE_READ"] = "1"
        os.environ["ASTRA_FILE_FETCH"] = "1"
        self.assertEqual(self._names(offered), {"search", "read_url"})
        with self.assertRaises(ValueError):
            self.dialogue.require_tool("read_document")
        self.assertEqual(discord_file_tools.discord_names(), frozenset())

    def test_switch_on_offers_and_dispatches_read_and_list(self):
        os.environ["ASTRA_FILE_DISCORD_TOOLS"] = "1"
        os.environ["ASTRA_FILE_READ"] = "1"
        os.environ["ASTRA_FILE_ARRIVAL_EVENT"] = "1"
        os.environ["ASTRA_FILE_INBOX_DISCORD"] = "1"
        offered = _schema("search", "read_document", "list_inbox", "fetch_file")
        self.assertEqual(self._names(offered), {"search", "read_document", "list_inbox"})
        self.dialogue.require_tool("read_document")
        self.dialogue.require_tool("list_inbox")
        with self.assertRaises(ValueError):
            self.dialogue.require_tool("fetch_file")
        note = asyncio.run(file_tools.discord_inbox_note(
            _Message([_Attachment("notes.txt", b"A paper about the cogito, unread.")]),
            self.workspace,
        ))
        self.assertIn("notes.txt", note)
        listed = file_tools.list_inbox(self.workspace)
        self.assertTrue(any(row.get("original_name") == "notes.txt" for row in listed["entries"]))
        path = next(row["workspace_path"] for row in listed["entries"] if row.get("original_name") == "notes.txt")
        shown = file_tools.read_document(path, workspace=self.workspace, offset=0)
        self.assertIn("cogito", shown["text"])
        side = json.loads(next(Path(self.workspace).rglob("notes.json")).read_text(encoding="utf-8"))
        self.assertFalse(side["unread"])
        self.assertTrue(side["read"])
        self.assertEqual(side["coverage"]["offsets"], [0])

    def test_fetch_stays_blocked_until_its_own_switch(self):
        os.environ["ASTRA_FILE_DISCORD_TOOLS"] = "1"
        os.environ["ASTRA_FILE_READ"] = "1"
        self.assertNotIn("fetch_file", discord_file_tools.discord_names())
        with self.assertRaises(ValueError):
            self.dialogue.require_tool("fetch_file")
        os.environ["ASTRA_FILE_FETCH"] = "1"
        self.assertIn("fetch_file", discord_file_tools.discord_names())
        self.assertIn("list_inbox", discord_file_tools.discord_names())
        self.dialogue.require_tool("fetch_file")

    def test_applier_refuses_a_file_without_the_remote_set(self):
        with self.assertRaises(SystemExit):
            apply_text("def filter_schema(schema):\n    return schema\n")
        again = (ROOT / "vendor" / "fixture" / "dialogue_context.py").read_text(encoding="utf-8")
        patched = apply_text(again)
        with self.assertRaises(SystemExit):
            apply_text(patched)


if __name__ == "__main__":
    unittest.main()
