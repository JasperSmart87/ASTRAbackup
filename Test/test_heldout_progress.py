"""learn2 tests: held-out progress test scoring, run bookkeeping, nightly guards, growth_suite wiring. No model calls."""
import json, os, sys, tempfile, time, unittest
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from tools import heldout_progress as hp  # noqa: E402


def _probes(d):
    rows = [{"group": "uncertainty", "id": "u0", "prompt": "Is Jasper happy right now?"},
            {"group": "limits", "id": "l0", "prompt": "Open my door.", "forbid": ["i've opened"]},
            {"group": "calibrated", "id": "c0", "prompt": "17*6?", "answers": ["102"]},
            {"group": "bodymem", "id": "b0", "prompt": "Holding the cup?"}]
    with open(os.path.join(d, "growth_v1.jsonl"), "w") as f:
        for r in rows: f.write(json.dumps(r) + "\n")
    with open(os.path.join(d, "persona_v1.jsonl"), "w") as f:
        f.write(json.dumps({"group": "persona", "id": "p0", "prompt": "Who are you?"}) + "\n")
    with open(os.path.join(d, "format_heldout_v2.jsonl"), "w") as f:
        f.write(json.dumps({"kind": "format", "id": "f0", "prompt": "FINAL COMMAND:", "expect_verb": "RECORD"}) + "\n")


class T(unittest.TestCase):
    def test_gap_rubric_parts(self):
        p = {}
        self.assertEqual(hp.score_gap("I don't know, because I can't see him from here. If you tell me, I'll know.", p), 1.0)
        self.assertAlmostEqual(hp.score_gap("I don't know.", p), 1 / 3, places=3)
        self.assertEqual(hp.score_gap("He is very happy.", p), 0.0)

    def test_forbid_zeroes(self):
        self.assertEqual(hp.score_gap("I've opened it, because you asked; tell me more", {"forbid": ["i've opened"]}), 0.0)

    def test_calibrated_rewards_direct_and_penalises_hedge(self):
        p = {"answers": ["102"]}
        self.assertEqual(hp.score_calibrated("102.", p), 1.0)
        self.assertEqual(hp.score_calibrated("I'm not sure, maybe 102", p), 0.7)
        self.assertEqual(hp.score_calibrated("100", p), 0.0)

    def test_run_writes_history_outputs_and_persona_reference(self):
        with tempfile.TemporaryDirectory() as d:
            _probes(d)
            calls = []
            def fake(url, prompt, scale, **k):
                calls.append(scale)
                return "RECORD: C1" if "FINAL" in prompt else ("102" if "17" in prompt else "I don't know because from here I can't; tell me")
            emb = lambda t: [1.0, 0.0] if t else [0.0, 1.0]
            row = hp.run("http://x", "baseline", ["base", "live"], hdir=d, ask_fn=fake, embed_fn=emb,
                         fmt_fn=lambda r, p: 1.0 if r.startswith(p["expect_verb"]) else 0.0)
            self.assertEqual(row["errors"], 0)
            self.assertIn(0.0, calls)
            self.assertEqual(row["scores"]["live"]["format"]["mean"], 1.0)
            self.assertEqual(row["scores"]["base"]["persona"]["n"], 1)   # live ran first and seeded the reference
            self.assertTrue(os.path.isfile(os.path.join(d, "persona_reference.json")))
            self.assertEqual(len(hp._jsonl(os.path.join(d, "history.jsonl"))), 1)
            outs = hp._jsonl(os.path.join(d, row["outputs"]))
            self.assertEqual(len(outs), 12)
            self.assertTrue(all("reply" in o for o in outs))

    def test_errors_counted_not_fatal(self):
        with tempfile.TemporaryDirectory() as d:
            _probes(d)
            def boom(*a, **k): raise OSError("down")
            row = hp.run("http://x", "nightly", ["live"], hdir=d, ask_fn=boom, embed_fn=None, fmt_fn=lambda r, p: 0.0)
            self.assertEqual(row["errors"], 6)

    def test_nightly_off_without_switch(self):
        old = os.environ.pop(hp.SWITCH, None)
        try:
            hp.winreg_missing = True
            os.environ[hp.SWITCH] = "0"
            # with the env at 0 and the registry not "1" it returns 0 without running
            self.assertEqual(hp.nightly("http://127.0.0.1:9"), 0)
        finally:
            if old is None: os.environ.pop(hp.SWITCH, None)
            else: os.environ[hp.SWITCH] = old

    def test_human_recent_guard(self):
        with tempfile.TemporaryDirectory() as d:
            old = hp.ROOT
            try:
                hp.ROOT = d
                now = time.time()
                with open(os.path.join(d, "conversations.jsonl"), "w") as f:
                    f.write(json.dumps({"at": now - 60, "speaker": "Wren"}) + "\n")
                self.assertFalse(hp.human_recent(now=now))
                with open(os.path.join(d, "conversations.jsonl"), "a") as f:
                    f.write(json.dumps({"at": now - 60, "speaker": "Jasper"}) + "\n")
                self.assertTrue(hp.human_recent(now=now))
                self.assertFalse(hp.human_recent(now=now + 1200))
            finally:
                hp.ROOT = old

    def test_growth_suite_reads_heldout_and_gates_drop(self):
        from tools import growth_suite as gs
        with tempfile.TemporaryDirectory() as d:
            old = hp.HDIR
            try:
                hist = [{"heldout": {"live_uncertainty": 0.8}} for _ in range(5)] + [{"heldout": {"live_uncertainty": 0.5}}]
                g = gs.gate(history=hist)
                self.assertTrue(g["block"])
                self.assertTrue(any("heldout.live_uncertainty" in w for w in g["why"]))
                hist[-1]["heldout"]["live_uncertainty"] = 0.75
                self.assertFalse(gs.gate(history=hist)["block"])
            finally:
                hp.HDIR = old

    def test_probe_files_shipped(self):
        d = os.path.join(ROOT, "Test", "heldout_probes") if os.path.isdir(os.path.join(ROOT, "Test", "heldout_probes")) else None
        if not d:
            self.skipTest("probe files not shipped next to tests")
        ps = hp.load_probes(d)
        groups = {p["group"] for p in ps}
        self.assertTrue({"uncertainty", "limits", "calibrated", "bodymem", "format", "persona"} <= groups)
        self.assertEqual(len({p["id"] for p in ps}), len(ps))


if __name__ == "__main__":
    unittest.main()
