"""Replay talks only to an explicit loopback server and does not dispatch."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from support import load_exact, scratch_dir

from astra_recovery.replay import ReplayError, assert_loopback, ensure_vendored, main, replay_record
from astra_recovery.switches import code_defaults

_SWITCHES = code_defaults()


class _Handler(BaseHTTPRequestHandler):
    body = b""
    path_seen = ""

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length", "0"))
        _Handler.body = self.rfile.read(length)
        _Handler.path_seen = self.path
        if self.path.endswith("/redirect"):
            self.send_response(302)
            self.send_header("Location", "http://example.com/stolen")
            self.end_headers()
            return
        payload = json.dumps({
            "choices": [{
                "message": {
                    "content": "FINAL COMMAND: READ: notes.txt\n",
                    "tool_calls": None,
                }
            }]
        }).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, fmt: str, *args) -> None:
        return


class ReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.deps = load_exact()
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        cls.port = cls.httpd.server_address[1]
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def test_rejects_non_loopback_and_embedded_destinations(self) -> None:
        for url in (
            "http://example.com/v1/chat/completions",
            "http://10.0.0.8:8080/completion",
            "http://127.0.0.1.evil.com/v1/chat/completions",
            "http://user:pass@127.0.0.1/v1/chat/completions",
            "http://127.0.0.1/v1/chat/completions?token=secret",
            "file:///tmp/local",
        ):
            with self.subTest(url=url):
                with self.assertRaises(ReplayError):
                    assert_loopback(url)

    def test_posts_logged_settings_and_ignores_record_url(self) -> None:
        scratch = scratch_dir("replay")
        workspace = scratch / "ws"
        workspace.mkdir()
        (workspace / "notes.txt").write_text("lab\n", encoding="utf-8")
        system = "I am a careful, curious research scientist."
        prompt = "OBSERVATION: a six part frame would be here. Please answer.\n" * 20
        record = {
            "prompt": prompt,
            "system_sha256": hashlib.sha256(system.encode()).hexdigest(),
            "temperature": 0.4,
            "max_tokens": 8192,
            "server": "http://example.com/should-not-be-used",
            "url": "http://10.1.1.1/also-ignored",
        }
        systems = scratch / "system_prompts.jsonl"
        systems.write_text(json.dumps({"sha256": record["system_sha256"], "text": system}) + "\n", encoding="utf-8")
        url = f"http://127.0.0.1:{self.port}/v1/chat/completions"
        result = replay_record(
            record,
            server=url,
            switches=_SWITCHES,
            workspace=workspace,
            system_file=systems,
            flags={"ASTRA_FINAL_COMMAND_RUNS": "1"},
            deps=self.deps,
        )
        sent = json.loads(_Handler.body.decode("utf-8"))
        self.assertEqual(sent["temperature"], 0.4)
        self.assertEqual(sent["max_tokens"], 8192)
        self.assertEqual(sent["messages"][0]["content"], system)
        self.assertEqual(sent["messages"][1]["content"], prompt)
        self.assertEqual(result["command"], "READ: notes.txt")
        self.assertTrue(result["preflight"]["ok"])
        self.assertFalse(result["dispatched"])
        self.assertFalse(result["executed"])
        self.assertFalse(result["historical_parity"])
        self.assertFalse(result["workspace_mutated"])
        self.assertFalse(result["critic_substitution"])
        self.assertNotIn("example.com", json.dumps({k: result[k] for k in ("server",)}))
        self.assertEqual(result["server"], url)

    def test_refuses_redirects_and_hash_only_prompts(self) -> None:
        scratch = scratch_dir("replay-refuse")
        workspace = scratch / "ws"
        workspace.mkdir()
        with self.assertRaises(ReplayError):
            replay_record(
                {"prompt": "full prompt", "system": "sys", "temperature": 0.2, "max_tokens": 16},
                server=f"http://127.0.0.1:{self.port}/redirect",
                switches=_SWITCHES,
                workspace=workspace,
                deps=self.deps,
            )
        with self.assertRaises(ReplayError):
            replay_record(
                {"prompt_sha256": "abc", "system": "sys", "temperature": 0.2, "max_tokens": 8},
                server=f"http://127.0.0.1:{self.port}/v1/chat/completions",
                switches=_SWITCHES,
                workspace=workspace,
                deps=self.deps,
                response={"choices": [{"message": {"content": "READ: x"}}]},
            )

    def test_cli_writes_only_the_result_and_scratch_log_path(self) -> None:
        scratch = scratch_dir("replay-cli")
        workspace = scratch / "ws"
        workspace.mkdir()
        (workspace / "notes.txt").write_text("lab\n", encoding="utf-8")
        record_path = scratch / "one.json"
        record_path.write_text(json.dumps({
            "prompt": "please answer",
            "system": "system text",
            "temp": 0.4,
            "max_tokens": 32,
            "server": "http://example.com/ignored",
        }), encoding="utf-8")
        out = scratch / "result.json"
        code = main([
            "--prompt-record", str(record_path),
            "--server", f"http://127.0.0.1:{self.port}/v1/chat/completions",
            "--switches", str(Path(__file__).resolve().parents[1] / "snapshots" / "code-defaults.json"),
            "--workspace", str(workspace),
            "--out", str(out),
            "--scratch", str(scratch),
        ])
        self.assertEqual(code, 0)
        body = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(body["command"], "READ: notes.txt")
        self.assertFalse(body["workspace_mutated"])

    def test_scratch_inside_workspace_is_rejected_before_it_is_created(self) -> None:
        scratch = scratch_dir("replay-nest")
        workspace = scratch / "ws"
        workspace.mkdir()
        nested = workspace / "replay-scratch"
        out = scratch / "result.json"
        record_path = scratch / "one.json"
        record_path.write_text(json.dumps({
            "prompt": "please answer",
            "system": "system text",
            "temp": 0.4,
            "max_tokens": 32,
        }), encoding="utf-8")
        with self.assertRaises(SystemExit):
            main([
                "--prompt-record", str(record_path),
                "--server", f"http://127.0.0.1:{self.port}/v1/chat/completions",
                "--switches", str(Path(__file__).resolve().parents[1] / "snapshots" / "code-defaults.json"),
                "--workspace", str(workspace),
                "--out", str(out),
                "--scratch", str(nested),
            ])
        self.assertFalse(nested.exists())

    def test_import_time_flag_after_load_is_refused(self) -> None:
        with self.assertRaises(ReplayError):
            ensure_vendored({"ASTRA_SELF_MODEL": "1"})

    def test_fresh_interpreter_applies_import_time_flags_before_import(self) -> None:
        root = Path(__file__).resolve().parents[1]
        script = (
            "import sys\n"
            "sys.path.insert(0, sys.argv[1])\n"
            "from astra_recovery.replay import ensure_vendored\n"
            "mods = ensure_vendored({'ASTRA_SELF_MODEL': '1'})\n"
            "print('SELF_MODEL' in mods['command_model'].KNOWN_VERBS)\n"
            "print(mods['import_time_flags']['ASTRA_SELF_MODEL'])\n"
        )
        env = os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env.pop("ASTRA_SELF_MODEL", None)
        ran = subprocess.run(
            [sys.executable, "-c", script, str(root)],
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertEqual(ran.stdout.splitlines(), ["True", "1"])

    def test_replay_resends_saved_tool_schemas(self) -> None:
        scratch = scratch_dir("replay-tools")
        workspace = scratch / "ws"
        workspace.mkdir()
        (workspace / "notes.txt").write_text("lab\n", encoding="utf-8")
        schemas = [{"type": "function", "function": {"name": "READ", "parameters": {"type": "object"}}}]
        result = replay_record(
            {
                "prompt": "fitted prompt actually sent\n",
                "unfitted_prompt": "step prompt before fit\n" * 30,
                "system": "system text",
                "temperature": 0.4,
                "max_tokens": 64,
                "tools": schemas,
                "request_kind": "tools",
                "server": "http://example.com/ignored",
            },
            server=f"http://127.0.0.1:{self.port}/v1/chat/completions",
            switches=_SWITCHES,
            workspace=workspace,
            deps=self.deps,
        )
        sent = json.loads(_Handler.body.decode("utf-8"))
        self.assertEqual(sent["messages"][1]["content"], "fitted prompt actually sent\n")
        self.assertEqual(sent["tools"], schemas)
        self.assertNotIn("step prompt before fit", sent["messages"][1]["content"])
        self.assertFalse(result["dispatched"])


class RecordLineTests(unittest.TestCase):
    def test_line_selects_that_json_object(self) -> None:
        directory = Path(tempfile.mkdtemp(prefix="replay-line-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(directory, ignore_errors=True))
        path = directory / "prompts.jsonl"
        path.write_text(
            json.dumps({"prompt": "one"}) + "\n" + json.dumps({"prompt": "two"}) + "\n",
            encoding="utf-8",
        )
        from astra_recovery.replay import _record_from_path

        self.assertEqual(_record_from_path(path, 2)["prompt"], "two")
        self.assertEqual(_record_from_path(path, 1)["prompt"], "one")


if __name__ == "__main__":
    unittest.main()
