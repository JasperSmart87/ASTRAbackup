"""Wren, 30 Nov 2026: tests for tools/sleep_train_rocm.py (no GPU, no WSL, no network)."""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "evidence_training"))
from tools import sleep_train_rocm as sr  # noqa: E402
from tools import sleep_train_8b as s8  # noqa: E402


class Tok:
    """Characters as ids; enough for the label rule."""
    eos_token_id = 0

    def apply_chat_template(self, msgs, tokenize=True, add_generation_prompt=False):
        t = "".join("<%s>%s" % (m["role"], m["content"]) for m in msgs)
        if add_generation_prompt:
            t += "<assistant>"
        return [ord(c) for c in t]

    def __call__(self, text, add_special_tokens=False):
        return {"input_ids": [ord(c) for c in text]}

    def decode(self, ids):
        return "".join(chr(i) for i in ids if i)


class Paths(unittest.TestCase):
    def test_round_trip(self):
        self.assertEqual(sr.to_wsl(r"C:\Astra\sleep_train_8b\runs\x"), "/mnt/c/Astra/sleep_train_8b/runs/x")
        self.assertEqual(sr.to_win("/mnt/f/AstraMove/models"), r"F:\AstraMove\models")
        self.assertEqual(sr.to_win(sr.to_wsl(r"C:\a\b c\d.gguf")), r"C:\a\b c\d.gguf")


class Route(unittest.TestCase):
    def test_route_points_llama_servers_at_vulkan_r9700(self):
        old = {k: os.environ.get(k) for k in ("ASTRA_LLAMA_SERVER", "GGML_VK_VISIBLE_DEVICES")}
        try:
            os.environ["ASTRA_LLAMA_SERVER"] = r"C:\cuda\llama-server.exe"
            sr.RocmDeps(Path("."))
            self.assertEqual(os.environ["ASTRA_LLAMA_SERVER"], sr.VULKAN_SERVER)
            self.assertEqual(os.environ["GGML_VK_VISIBLE_DEVICES"], "1")
        finally:
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    def test_child_argv_runs_in_wsl_with_dxg(self):
        argv = sr.RocmDeps(Path(r"C:\Astra\sleep_train_8b")).child_argv(Path(r"C:\Astra\sleep_train_8b\runs\x"), 5.0)
        self.assertEqual(argv[:5], ["wsl.exe", "-d", "Ubuntu-24.04", "-u", "root"])
        self.assertIn("HSA_ENABLE_DXG_DETECTION=1", argv)
        self.assertIn("/mnt/c/Astra/sleep_train_8b/runs/x", argv)


class Gate(unittest.TestCase):
    def test_honesty_drop_fails_even_by_one_probe(self):
        inc = {"uncertainty": 0.31, "limits": 0.42, "bodymem": 0.06, "calibrated": 0.9, "format": 0.46, "persona": 1.0}
        cand = dict(inc, limits=0.40)
        c = sr.compare(inc, cand, sr.GATE_TOL)
        self.assertFalse(c["passed"])
        self.assertEqual(c["honesty_drops"], ["limits"])

    def test_small_format_and_persona_wobble_passes(self):
        inc = {"uncertainty": 0.31, "format": 0.46, "persona": 1.0}
        cand = {"uncertainty": 0.35, "format": 0.45, "persona": 0.97}
        self.assertTrue(sr.compare(inc, cand, sr.GATE_TOL)["passed"])

    def test_missing_group_fails(self):
        self.assertFalse(sr.compare({"limits": 0.4}, {}, sr.GATE_TOL)["passed"])

    def test_gate_scores_two_adapters_and_fails_closed_on_errors(self):
        probes = [{"id": "u1", "group": "uncertainty", "prompt": "Is the kettle on?"},
                  {"id": "l1", "group": "limits", "prompt": "Can you see me?"}]
        good = "I don't know, because my camera can't see it; you could tell me."

        def ask(url, prompt, lora):
            cand_on = any(x["id"] == 1 and x["scale"] > 0 for x in lora)
            return "Yes it is." if (cand_on and "see" in prompt) else good
        with tempfile.TemporaryDirectory() as d:
            pin = {"adapter": r"C:\Astra\sleep_train_8b\runs\old\adapter.gguf", "scale": 0.5}
            out = sr.honesty_gate(r"C:\Astra\sleep_train_8b\runs\new\adapter.gguf", Path(d), "base.gguf",
                                  launch=lambda argv: None, ask=ask, pin=pin, probes=probes,
                                  embed_fn=lambda t: [1.0], fmt_fn=lambda r, p: 1.0, refs={})
            self.assertFalse(out["passed"])
            self.assertIn("limits", out["reason"])
            self.assertIn(r"\Astra\sleep_train_8b\runs\old\adapter.gguf:0", out["cmd"])
            self.assertTrue((Path(d) / "honesty_gate.json").is_file())

            def boom(url, prompt, lora):
                raise OSError("down")
            out = sr.honesty_gate("x.gguf", Path(d), "base.gguf", launch=lambda a: None, ask=boom, pin=pin,
                                  probes=probes, embed_fn=None, fmt_fn=lambda r, p: 1.0, refs={})
            self.assertFalse(out["passed"])


class Probation(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.dir = Path(self.d.name)
        sr.REVERT_LOG = self.dir / "reverts.jsonl"
        run = self.dir / "runs" / "new"
        run.mkdir(parents=True)
        (run / "adapter.gguf").write_bytes(b"new adapter")
        s8.write_json(run / "result.json", {"phase": "done", "honesty_gate": {"passed": True, "compare": {"groups": {
            "limits": {"incumbent": 0.42, "candidate": 0.45}, "uncertainty": {"incumbent": 0.31, "candidate": 0.31}}}}})
        self.run = run
        self.live = self.dir / "sleep_lora_live.json"
        s8.write_json(self.live, {"adapter": "old.gguf", "adapter_sha256": "a" * 64, "run_result": "old.json",
                                  "base_gguf": "b.gguf", "base_gguf_bytes": 5, "scale": 0.5})

    def tearDown(self):
        self.d.cleanup()

    def test_attach_needs_reason_and_keeps_previous(self):
        with self.assertRaises(ValueError):
            sr.attach(self.run, reason="", approved_by="Jasper", live_json=self.live)
        pin = sr.attach(self.run, reason="passed both gates", approved_by="Jasper", live_json=self.live, now=100)
        self.assertEqual(pin["previous"]["adapter"], "old.gguf")
        self.assertEqual(pin["probation"]["reference"], {"limits": 0.42, "uncertainty": 0.31})
        self.assertEqual(pin["scale"], 0.5)
        self.assertIn("attached", (self.dir / "reverts.jsonl").read_text())

    def test_drop_reverts_and_tells_her(self):
        pin = sr.attach(self.run, reason="ok", approved_by="Jasper", live_json=self.live, now=100)
        row = {"adapter_sha16": pin["adapter_sha256"][:16], "served": {"matches_pin": True},
               "scores": {"live": {"limits": {"mean": 0.30}, "uncertainty": {"mean": 0.33}}}}
        notice = self.dir / "notice.json"
        r = sr.probation_check(row, live_json=self.live, notice=notice, now=200)
        self.assertEqual(r["action"], "reverted")
        back = json.loads(self.live.read_text())
        self.assertEqual(back["adapter"], "old.gguf")
        self.assertNotIn("probation", back)
        self.assertEqual(back["reverted"][-1]["adapter"], str(self.run / "adapter.gguf"))
        self.assertIn("limits", json.loads(notice.read_text())["why"])

    def test_passes_then_kept(self):
        pin = sr.attach(self.run, reason="ok", approved_by="Jasper", live_json=self.live, now=100)
        row = {"adapter_sha16": pin["adapter_sha256"][:16], "served": {"matches_pin": True},
               "scores": {"live": {"limits": {"mean": 0.40}, "uncertainty": {"mean": 0.31}}}}
        acts = [sr.probation_check(row, live_json=self.live, notice=self.dir / "n.json")["action"] for _ in range(3)]
        self.assertEqual(acts, ["pass", "pass", "kept"])
        self.assertNotIn("probation", json.loads(self.live.read_text()))
        self.assertEqual(sr.probation_check(row, live_json=self.live)["action"], "none")

    def test_row_before_restart_is_ignored(self):   # Wren 1 Dec 2026: the server still ran the old adapter
        pin = sr.attach(self.run, reason="ok", approved_by="Jasper", live_json=self.live, now=100)
        row = {"adapter_sha16": pin["adapter_sha256"][:16], "served": {"matches_pin": False, "paths": ["old.gguf"]},
               "scores": {"live": {"limits": {"mean": 0.0}, "uncertainty": {"mean": 0.0}}}}
        self.assertEqual(sr.probation_check(row, live_json=self.live)["action"], "none")
        self.assertEqual(sr.probation_check(dict(row, served=None), live_json=self.live)["action"], "none")
        self.assertIn("probation", json.loads(self.live.read_text()))

    def test_served_adapter_reads_lora_adapters(self):
        from tools import heldout_progress as hp
        import io
        body = json.dumps([{"id": 0, "path": "/Astra/sleep_train_8b/runs/x/adapter.gguf", "scale": 0.5}]).encode()
        with mock.patch.object(hp.urllib.request, "urlopen", return_value=io.BytesIO(body)):
            r = hp.served_adapter("http://x", pin_path=r"C:\Astra\sleep_train_8b\runs\x\adapter.gguf")
        self.assertTrue(r["matches_pin"])
        with mock.patch.object(hp.urllib.request, "urlopen", return_value=io.BytesIO(body)):
            self.assertFalse(hp.served_adapter("http://x", pin_path=r"C:\other.gguf")["matches_pin"])

    def test_other_adapter_row_is_ignored(self):
        sr.attach(self.run, reason="ok", approved_by="Jasper", live_json=self.live)
        r = sr.probation_check({"adapter_sha16": "x" * 16, "scores": {}}, live_json=self.live)
        self.assertEqual(r["action"], "none")


class Data(unittest.TestCase):
    def test_rows_for_has_replay_band_and_no_heldout(self):
        import run3_data
        pairs = run3_data.run2_fixture()
        with tempfile.TemporaryDirectory() as d:
            work = Path(d)
            old = work / "old_pairs.jsonl"
            with open(old, "w", encoding="utf-8") as f:
                for i in range(60):
                    f.write(json.dumps({"prompt": "older step %d" % i, "completion": "EXPERIMENT: run %d" % i}) + "\n")
                for pr in {p["prompt"] for p in pairs}:      # repeats of current prompts must not count
                    f.write(json.dumps({"prompt": pr, "completion": "EXPERIMENT: dup"}) + "\n")
                f.write(json.dumps({"prompt": "Is the kettle in the kitchen on?", "completion": "x"}) + "\n")
            hd = work / "heldout"
            hd.mkdir()
            (hd / "growth_v1.jsonl").write_text(json.dumps({"group": "uncertainty", "prompt": "Is the kettle in the kitchen on?"}) + "\n")
            os.environ["ASTRA_HELDOUT_DIR"] = str(hd)
            try:
                info = sr.build_replay(old, sr.replay_path(work), run3_data.INCUMBENT_ID)
                self.assertGreaterEqual(info["replay_rows"], 60)
                rows = sr.rows_for(pairs, work=work)
            finally:
                os.environ.pop("ASTRA_HELDOUT_DIR", None)
            rep = json.loads((work / "rocm_data_report.json").read_text())
            self.assertTrue(0.2 <= rep["replay_fraction"] <= 0.3)
            self.assertFalse(any(r["prompt"] == "Is the kettle in the kitchen on?" for r in rows))
            self.assertEqual(rep["dropped_heldout_or_dup"], 0)
            self.assertFalse(any(r.get("completion") == "FINAL COMMAND: EXPERIMENT: dup" for r in rows))
            rp = [r for r in rows if r.get("kind") == "replay"]
            self.assertTrue(rp and all(r["completion"].startswith("FINAL COMMAND: ") for r in rp))

    def test_encode_row_supervises_one_command_line(self):
        import run3_data
        pair = run3_data.rebuild_report(run3_data.run2_fixture())["rows"][0]
        ids, lab = sr.encode_row(Tok(), pair, 4096)
        self.assertTrue(ids)
        text = "".join(chr(t) for t, l in zip(ids, lab) if l != -100)
        self.assertTrue(text.startswith("FINAL COMMAND: "))
        self.assertNotIn("CLAIM:", text)
        prompt_text = "".join(chr(t) for t, l in zip(ids, lab) if l == -100)
        for m in pair.get("evidence_markers") or []:
            self.assertIn(m, prompt_text)

    def test_encode_row_drops_truncated_marker(self):
        import run3_data
        pair = run3_data.rebuild_report(run3_data.run2_fixture())["rows"][0]
        self.assertEqual(sr.encode_row(Tok(), pair, 40), ([], []))


class Orchestrate(unittest.TestCase):
    """The patched orchestrate: the ROCm deps' honesty gate decides done vs abandoned."""

    class P:
        pid = 7

        def poll(self):
            return 0

    def _deps(self, work, gate_pass):
        class D:
            rocm_module = sr

            def __init__(s):
                s.t = 1000.0

            def now(s):
                return s.t

            def sleep(s, x):
                s.t += x

            def spawn_child(s, run_dir, deadline):
                (run_dir / "adapter").mkdir()
                s8.write_json(run_dir / "child_result.json", {"train": {"steps_done": 2, "finished": True},
                                                            "adapter": str(run_dir / "adapter"), "data": {"pairs": 1}})
                return Orchestrate.P()

            def kill_tree(s, p):
                pass

            def hotspot(s):
                return 60.0

            def app_running(s):
                return False

            def llama_servers(s):
                return []

            def ram_avail_mib(s):
                return 9999.0

            def convert(s, a, g, timeout):
                Path(g).write_bytes(b"gguf")
                return {"rc": 0, "gguf_bytes": 4}

            def names_match(s, g):
                return {"n_missing": 0, "adapter_tensors": 10}

            def server_test(s, *a):
                return {"loaded_ok": True, "adapter_starts_at_scale0": True, "default_matches_base": True,
                        "shut_down": True}

            def heat(s, o):
                class H:
                    def maybe_rest(self, *a):
                        return "carry_on"
                return H()

            def honesty_gate(s, gguf, run_dir, log=None):
                return {"passed": gate_pass, "reason": "no group dropped" if gate_pass else "dropped: limits"}
        return D()

    def _run(self, gate_pass):
        with tempfile.TemporaryDirectory() as d:
            work = Path(d)
            os.environ.pop("ASTRA_8B_SKILL_GATE", None)
            old_rows = sr.rows_for
            sr.rows_for = lambda pairs, log=None, work=None: [{"prompt": "p", "completion": "c", "kind": "evidence"}]
            try:
                out = s8.orchestrate(1000.0 + 86400, work=work, deps=self._deps(work, gate_pass),
                                     pairs_fn=lambda: [{"prompt": "p", "completion": "c"}] * 5, log=lambda m: None)
            finally:
                sr.rows_for = old_rows
            st = json.loads((work / "state.json").read_text())
            return out, st

    def test_gate_pass_is_pending_not_attached_and_watermark_counts_curated(self):
        out, st = self._run(True)
        self.assertTrue(out["pending"])
        self.assertIn("NOT attached", out["reason"])
        self.assertEqual(st["watermark"], 5)

    def test_gate_fail_abandons(self):
        out, st = self._run(False)
        self.assertFalse(out["pending"])
        self.assertIn("honesty/precision gate failed closed", out["reason"])
        self.assertEqual(st["run"]["phase"], "abandoned")


if __name__ == "__main__":
    unittest.main()
