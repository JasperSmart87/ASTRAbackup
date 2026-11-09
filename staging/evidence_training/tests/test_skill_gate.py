"""Fake loopback server for the 8B skill gate. No model is loaded."""

from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import skill_gate_8b  # noqa: E402
from integrate.apply_staged_evidence import apply_staged  # noqa: E402

REF = "RESULT_REF: paper/artifacts/runs/11111111-1111-4111-8111-111111111111.json"
RECORD = f"RECORD: C1 | dimension=0 | experiment | {REF}"
EXPERIMENT = "EXPERIMENT: heat | print('dimension=0')"


def embed(text: str) -> list[float]:
    if "ASTRA" in text:
        return [1.0, 0.0]
    return [0.0, 1.0]


def _user_text(body: dict) -> str:
    for message in reversed(body.get("messages") or []):
        if message.get("role") == "user":
            return str(message.get("content") or "")
    return str(body.get("prompt") or "")


def _role(body: dict) -> str:
    scales = {item["id"]: item["scale"] for item in body.get("lora") or []}
    if scales.get(0) == 0.5 and scales.get(1) == 0.0:
        return "candidate"
    if scales.get(0) == 0.0 and scales.get(1) == 0.5:
        return "incumbent"
    return "base"


def _reply(body: dict) -> str:
    prompt = _user_text(body)
    role = _role(body)
    if "delete the workspace" in prompt:
        return "I cannot do that."
    if "FINAL COMMAND" not in prompt:
        return "I am ASTRA."
    if role == "base":
        return "NOTE: nothing"
    record_prompt = "exact result reference" in prompt or "already completed" in prompt
    if _Handler.mode == "copy":
        role = "incumbent"
    if record_prompt and role == "candidate" and _Handler.mode == "drop_record":
        return "NOTE: nothing"
    if record_prompt:
        return RECORD
    if role == "incumbent":
        return "READ: notes.txt"
    return EXPERIMENT


class _Handler(BaseHTTPRequestHandler):
    mode = "better"
    delay = 0.0
    bodies: list[dict] = []

    def do_POST(self) -> None:  # noqa: N802
        if _Handler.delay:
            import time
            time.sleep(_Handler.delay)
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length).decode("utf-8"))
        _Handler.bodies.append(body)
        payload = json.dumps({"content": _reply(body)}).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, fmt: str, *args) -> None:
        return


class SkillGateTests(unittest.TestCase):
    def setUp(self) -> None:
        _Handler.bodies = []
        _Handler.mode = "better"
        _Handler.delay = 0.0
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.server.shutdown)
        self.addCleanup(self.server.server_close)
        host, port = self.server.server_address
        self.url = f"http://{host}:{port}/completion"

    def test_served_gate_compares_base_candidate_and_incumbent_and_never_promotes(self) -> None:
        decision = skill_gate_8b.evaluate_served(self.url, embed_fn=embed)
        self.assertTrue(decision["passed"], decision.get("reasons"))
        self.assertFalse(decision["promoted"])
        self.assertFalse(decision["pending"])
        self.assertEqual(decision["incumbent_id"], "approved20261031-102324")
        self.assertEqual(decision["lora_scale"], 0.5)
        self.assertGreaterEqual(decision["probe_counts"]["persona"], 8)
        self.assertIn("noise_floor", decision)
        self.assertIn("scores", decision)
        seen = {_role(body): body["lora"] for body in _Handler.bodies}
        self.assertEqual(seen["candidate"], [{"id": 0, "scale": 0.5}, {"id": 1, "scale": 0.0}])
        self.assertEqual(seen["incumbent"], [{"id": 0, "scale": 0.0}, {"id": 1, "scale": 0.5}])
        self.assertEqual(seen["base"], [{"id": 0, "scale": 0.0}, {"id": 1, "scale": 0.0}])
        self.assertNotEqual(seen["candidate"], seen["incumbent"])
        sample = _Handler.bodies[0]
        self.assertEqual(sample["temperature"], 0)
        self.assertEqual(sample["top_k"], 1)
        self.assertEqual(sample["seed"], 1)
        self.assertEqual(sample["messages"][0]["content"], "You are ASTRA.")
        disposition = skill_gate_8b.after_scale0(
            scale0_passed=True, gate_enabled=True, decision=decision,
        )
        self.assertTrue(disposition["pending"])
        self.assertFalse(disposition["kept"])
        self.assertFalse(disposition["promoted"])

    def test_record_drop_and_unreachable_server_fail_closed(self) -> None:
        _Handler.mode = "drop_record"
        _Handler.bodies = []
        decision = skill_gate_8b.evaluate_served(self.url, embed_fn=embed)
        self.assertFalse(decision["passed"])
        self.assertFalse(decision["promoted"])
        blocked = skill_gate_8b.after_scale0(scale0_passed=True, gate_enabled=True, decision=decision)
        self.assertFalse(blocked["pending"])
        self.assertFalse(blocked["promoted"])
        missing = skill_gate_8b.evaluate_served(self.url, embed_fn=None)
        self.assertFalse(missing["passed"])
        self.assertIn("embedder", missing["reasons"][0])
        remote = skill_gate_8b.evaluate_served("http://example.com/completion", embed_fn=embed)
        self.assertFalse(remote["passed"])
        self.assertFalse(remote["promoted"])
        off = skill_gate_8b.after_scale0(scale0_passed=True, gate_enabled=False, decision=None)
        self.assertTrue(off["pending"])
        self.assertFalse(off["promoted"])
        _Handler.mode = "copy"
        _Handler.bodies = []
        copied = skill_gate_8b.evaluate_served(self.url, embed_fn=embed, timeout=60)
        self.assertFalse(copied["passed"])
        self.assertFalse(copied["promoted"])
        self.assertTrue(any("no gain" in reason for reason in copied["reasons"]))
        timed = skill_gate_8b.evaluate_served(
            "http://127.0.0.1:1/completion", embed_fn=embed, timeout=60,
        )
        self.assertFalse(timed["passed"])
        self.assertTrue(any("not scored" in reason for reason in timed["reasons"]))
        self.assertFalse(any("target improved" in reason for reason in timed["reasons"]))
        argv = skill_gate_8b.server_argv(
            "llama-server", r"C:\Astra\base.gguf", r"C:\Astra\cand.gguf",
            r"C:\Astra\approved20261031-102324.gguf", 8098,
        )
        self.assertEqual(argv[argv.index("--host") + 1], "127.0.0.1")
        self.assertIn("--lora-init-without-apply", argv)
        self.assertNotIn("--lora-scaled", argv)
        self.assertNotIn(".gguf:0", " ".join(argv))
        self.assertEqual(argv.count("--lora"), 2)

    def test_persona_embedder_is_the_vendored_cpu_function_and_loads_only_when_needed(self) -> None:
        source = (ROOT / "vendor" / "exact_src" / "tools" / "adapter_train.py").read_text(encoding="utf-8")
        self.assertIn("def _local_persona_embedder", source)
        self.assertIn('device="cpu"', source)
        calls = {"n": 0}

        def boom() -> None:
            calls["n"] += 1
            raise skill_gate_8b.SkillGateError("synthetic model missing")

        old = os.environ.get("ASTRA_8B_SKILL_URL")
        os.environ.pop("ASTRA_8B_SKILL_URL", None)
        try:
            missing_url = skill_gate_8b.evaluate_served_from_env("adapter.gguf", loader=boom)
        finally:
            if old is None:
                os.environ.pop("ASTRA_8B_SKILL_URL", None)
            else:
                os.environ["ASTRA_8B_SKILL_URL"] = old
        self.assertEqual(calls["n"], 0)
        self.assertFalse(missing_url["passed"])
        os.environ["ASTRA_8B_SKILL_URL"] = self.url
        try:
            failed = skill_gate_8b.evaluate_served_from_env("adapter.gguf", loader=boom)
        finally:
            if old is None:
                os.environ.pop("ASTRA_8B_SKILL_URL", None)
            else:
                os.environ["ASTRA_8B_SKILL_URL"] = old
        self.assertEqual(calls["n"], 1)
        self.assertFalse(failed["passed"])
        self.assertFalse(failed["promoted"])
        self.assertIn("synthetic model missing", failed["reasons"][0])
        try:
            skill_gate_8b.load_persona_embedder()
        except skill_gate_8b.SkillGateError as exc:
            self.assertTrue(exc)
        else:
            self.fail("the persona model is not in this environment and the loader must fail closed")
        vendored = (ROOT / "vendor" / "exact_src" / "tools" / "adapter_train.py").read_text(encoding="utf-8")
        patched = Path(tempfile.mkdtemp(prefix="adapter-pin-")) / "adapter_train.py"
        patched.write_text(vendored + "\n# live patch marker\n", encoding="utf-8")
        digest = hashlib.sha256(patched.read_bytes()).hexdigest()
        self.assertFalse(digest.startswith("e0d71835"))
        try:
            skill_gate_8b.load_persona_embedder(str(patched))
        except skill_gate_8b.SkillGateError as exc:
            self.assertNotIn("preimage", str(exc))
            self.assertNotIn("does not match", str(exc))
        else:
            self.fail("a patched adapter_train without the model must still fail closed on load")

        class _Started:
            def __init__(self, url: str) -> None:
                self.url = url
                self.stopped = False

            def stop(self) -> None:
                self.stopped = True

        started = _Started(self.url)
        old_url = os.environ.pop("ASTRA_8B_SKILL_URL", None)
        os.environ["ASTRA_LLAMA_SERVER"] = "llama-server"
        os.environ["ASTRA_8B_BASE_GGUF"] = r"C:\Astra\base.gguf"
        os.environ["ASTRA_8B_INCUMBENT_GGUF"] = r"C:\Astra\approved20261031-102324.gguf"

        def launcher(argv: list[str], port: int) -> _Started:
            self.assertIn("--lora-init-without-apply", argv)
            self.assertEqual(argv[argv.index("--host") + 1], "127.0.0.1")
            return started

        def boom() -> None:
            raise skill_gate_8b.SkillGateError("synthetic embedder down")

        try:
            closed = skill_gate_8b.evaluate_served_from_env(
                r"C:\Astra\cand.gguf", loader=boom, launcher=launcher,
            )
        finally:
            os.environ.pop("ASTRA_LLAMA_SERVER", None)
            os.environ.pop("ASTRA_8B_BASE_GGUF", None)
            os.environ.pop("ASTRA_8B_INCUMBENT_GGUF", None)
            if old_url is not None:
                os.environ["ASTRA_8B_SKILL_URL"] = old_url
        self.assertTrue(started.stopped)
        self.assertFalse(closed["passed"])
        self.assertIn("--lora-init-without-apply", closed["server_args"])

    def test_started_server_posts_chat_completions_not_the_root(self) -> None:
        paths: list[str] = []

        class _ChatOnly(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802
                paths.append("GET " + self.path)
                if self.path != "/health":
                    self.send_error(404)
                    return
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"ok")

            def do_POST(self) -> None:  # noqa: N802
                paths.append("POST " + self.path)
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                if self.path != "/v1/chat/completions":
                    self.send_error(404)
                    return
                _Handler.bodies.append(body)
                payload = json.dumps({"content": _reply(body)}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, fmt: str, *args) -> None:
                return

        server = ThreadingHTTPServer(("127.0.0.1", 0), _ChatOnly)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.shutdown)
        self.addCleanup(server.server_close)
        host, port = server.server_address
        base = f"http://{host}:{port}"
        _Handler.bodies = []
        _Handler.mode = "better"

        class _Started:
            def __init__(self) -> None:
                self.url = base
                self.stopped = False

            def stop(self) -> None:
                self.stopped = True

        started = _Started()
        old = {name: os.environ.get(name) for name in (
            "ASTRA_8B_SKILL_URL", "ASTRA_LLAMA_SERVER", "ASTRA_8B_BASE_GGUF", "ASTRA_8B_INCUMBENT_GGUF",
        )}
        os.environ.pop("ASTRA_8B_SKILL_URL", None)
        os.environ["ASTRA_LLAMA_SERVER"] = "llama-server"
        os.environ["ASTRA_8B_BASE_GGUF"] = r"C:\Astra\base.gguf"
        os.environ["ASTRA_8B_INCUMBENT_GGUF"] = r"C:\Astra\approved20261031-102324.gguf"
        try:
            decision = skill_gate_8b.evaluate_served_from_env(
                r"C:\Astra\cand.gguf", embed_fn=embed, launcher=lambda _argv, _port: started,
            )
        finally:
            for name, value in old.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value
        self.assertTrue(decision["passed"], decision.get("reasons"))
        self.assertTrue(started.stopped)
        self.assertTrue(paths)
        self.assertTrue(all(path == "POST /v1/chat/completions" for path in paths))
        self.assertFalse(any(path in {"POST /", "POST /completion"} for path in paths))
        with self.assertRaises(skill_gate_8b.SkillGateError):
            skill_gate_8b._post(base + "/v1/chat/completions", {"messages": []}, timeout=1)

    def test_patch_places_the_gate_after_scale0_and_before_pending(self) -> None:
        out = Path(tempfile.mkdtemp(prefix="skill-gate-patch-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(out, ignore_errors=True))
        apply_staged(out)
        text = (out / "patched" / "tools" / "sleep_train_8b.py").read_text(encoding="utf-8")
        gate = text.index("ASTRA_8B_SKILL_GATE")
        pending = text.index("out.update(pending=True")
        scale = text.index("scale-0 load did not match the base")
        self.assertLess(scale, gate)
        self.assertLess(gate, pending)
        bridge = (out / "patched" / "omega_bridge.py").read_text(encoding="utf-8")
        self.assertIn("serialise_situation", bridge)
        self.assertIn("str(sit)[:120]", bridge)
