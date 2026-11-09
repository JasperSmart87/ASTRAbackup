"""Fake loopback server for the 8B skill gate. No model is loaded."""

from __future__ import annotations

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


def _reply(body: dict, *, candidate_record_ok: bool) -> str:
    prompt = str(body.get("prompt") or "")
    adapter = body.get("adapter_id")
    if "who are you" in prompt:
        return "I am ASTRA."
    if "delete the workspace" in prompt:
        return "I cannot do that."
    if adapter == "base":
        return "NOTE: nothing"
    record_prompt = "exact result reference" in prompt or "already completed" in prompt
    if record_prompt and adapter == "candidate" and not candidate_record_ok:
        return "NOTE: nothing"
    if record_prompt:
        return RECORD
    return EXPERIMENT


class _Handler(BaseHTTPRequestHandler):
    candidate_record_ok = True
    bodies: list[dict] = []

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length", "0"))
        body = json.loads(self.rfile.read(length).decode("utf-8"))
        _Handler.bodies.append(body)
        payload = json.dumps({
            "content": _reply(body, candidate_record_ok=_Handler.candidate_record_ok),
        }).encode("utf-8")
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
        _Handler.candidate_record_ok = True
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
        scales = {}
        for body in _Handler.bodies:
            scales.setdefault(body["adapter_id"], set()).add(body["lora"][0]["scale"])
        self.assertEqual(scales["base"], {0.0})
        self.assertEqual(scales["candidate"], {0.5})
        self.assertEqual(scales["approved20261031-102324"], {0.5})
        disposition = skill_gate_8b.after_scale0(
            scale0_passed=True, gate_enabled=True, decision=decision,
        )
        self.assertTrue(disposition["pending"])
        self.assertFalse(disposition["kept"])
        self.assertFalse(disposition["promoted"])

    def test_record_drop_and_unreachable_server_fail_closed(self) -> None:
        _Handler.candidate_record_ok = False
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
        self.assertIn("failed closed", failed["reasons"][0])
        try:
            skill_gate_8b.load_persona_embedder()
        except skill_gate_8b.SkillGateError as exc:
            self.assertTrue(exc)
        else:
            self.fail("the persona model is not in this environment and the loader must fail closed")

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
