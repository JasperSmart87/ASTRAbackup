"""
test_adapter_ledger_io.py -- P5.4 trust ledger + sleep-triggered proposal.

Proves the ONLY-load-what-is-trusted invariant that guards autonomous weight
motion into her live mind: latest_trusted returns a dir only when it is
kept+signed_off (never merely pending), respects revoke, and picks the newest;
the pending proposal path keeps the adapter on disk without loading it; promote
is the human sign-off that flips pending -> trusted; and the sleep request only
fires when enough NEW curated experience has accumulated. No model needed.
"""
import json
import os
import tempfile
import unittest

import adapter_ledger_io as lio
from tools import adapter_train as at
from tools import adapter_eval as ae


def _mkdir(root, name):
    d = os.path.join(root, name)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "adapter_model.safetensors"), "wb") as fh:
        fh.write(b"A")
    return d


class Ledger(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.ledger = os.path.join(self.d, "adapter_ledger.json")
        self.led = lio.AdapterLedger(self.ledger)

    def test_empty_has_no_trusted_or_pending(self):
        self.assertIsNone(self.led.latest_trusted("command_emission"))
        self.assertIsNone(self.led.latest_pending("command_emission"))

    def test_pending_is_not_trusted(self):
        a = _mkdir(self.d, "cand1")
        self.led.record_pending(a, category="command_emission", n_pairs=10)
        # a merely-proposed adapter must NEVER be loadable
        self.assertIsNone(self.led.latest_trusted("command_emission"))
        self.assertEqual(self.led.latest_pending("command_emission"), a)

    def test_promote_makes_trusted(self):
        a = _mkdir(self.d, "cand1")
        self.led.record_pending(a, category="command_emission")
        self.led.promote(a, category="command_emission")
        self.assertEqual(self.led.latest_trusted("command_emission"), a)
        # once promoted it is no longer "pending"
        self.assertIsNone(self.led.latest_pending("command_emission"))

    def test_signed_off_record_is_trusted(self):
        a = _mkdir(self.d, "cand1")
        self.led.record({"kept": True, "signed_off": True,
                         "category": "command_emission", "adapter": a})
        self.assertEqual(self.led.latest_trusted("command_emission"), a)

    def test_revoke_untrusts(self):
        a = _mkdir(self.d, "cand1")
        self.led.promote(a, category="command_emission")
        self.assertEqual(self.led.latest_trusted("command_emission"), a)
        self.led.revoke(a, category="command_emission", reason="regressed")
        self.assertIsNone(self.led.latest_trusted("command_emission"))

    def test_latest_of_multiple_trusted(self):
        a = _mkdir(self.d, "old"); b = _mkdir(self.d, "new")
        self.led.record({"kept": True, "signed_off": True, "ts": 100,
                         "category": "command_emission", "adapter": a})
        self.led.record({"kept": True, "signed_off": True, "ts": 200,
                         "category": "command_emission", "adapter": b})
        self.assertEqual(self.led.latest_trusted("command_emission"), b)

    def test_trusted_dir_must_exist(self):
        # ledger names a trusted adapter whose dir was deleted -> not returned
        self.led.record({"kept": True, "signed_off": True,
                         "category": "command_emission",
                         "adapter": os.path.join(self.d, "ghost")})
        self.assertIsNone(self.led.latest_trusted("command_emission"))

    def test_category_isolation(self):
        a = _mkdir(self.d, "cmd"); b = _mkdir(self.d, "other")
        self.led.promote(a, category="command_emission")
        self.led.promote(b, category="style")
        self.assertEqual(self.led.latest_trusted("command_emission"), a)
        self.assertEqual(self.led.latest_trusted("style"), b)

    def _write_adapter_cfg(self, adapter_dir, base_name):
        with open(os.path.join(adapter_dir, "adapter_config.json"), "w",
                  encoding="utf-8") as fh:
            json.dump({"base_model_name_or_path": base_name, "r": 16}, fh)

    def test_latest_trusted_for_base_picks_matching_host(self):
        """7B newest overall must not hide an older 1.5B trusted adapter."""
        a15 = _mkdir(self.d, "cmd_1.5b")
        a7 = _mkdir(self.d, "cmd_7b")
        self._write_adapter_cfg(a15, os.path.join(self.d, "qwen2.5-1.5b"))
        self._write_adapter_cfg(a7, os.path.join(self.d, "qwen2.5-coder-7b"))
        self.led.record({"kept": True, "signed_off": True, "ts": 100,
                         "category": "command_emission", "adapter": a15})
        self.led.record({"kept": True, "signed_off": True, "ts": 200,
                         "category": "command_emission", "adapter": a7})
        # Newest overall is 7B
        self.assertEqual(self.led.latest_trusted("command_emission"), a7)
        # Each host gets its own match
        self.assertEqual(
            self.led.latest_trusted_for_base(
                os.path.join(self.d, "qwen2.5-1.5b"), "command_emission"),
            a15,
        )
        self.assertEqual(
            self.led.latest_trusted_for_base(
                os.path.join(self.d, "qwen2.5-coder-7b"), "command_emission"),
            a7,
        )
        self.assertIsNone(
            self.led.latest_trusted_for_base(
                os.path.join(self.d, "qwen2.5-3b"), "command_emission")
        )


class PendingCycle(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.base = os.path.join(self.d, "base"); os.makedirs(self.base)
        with open(os.path.join(self.base, "model.safetensors"), "wb") as fh:
            fh.write(b"W")
        with open(os.path.join(self.base, "config.json"), "w") as fh:
            fh.write('{"model_type":"qwen2"}')
        self.corpus = os.path.join(self.d, "corpus.jsonl")
        with open(self.corpus, "w", encoding="utf-8") as fh:
            for i in range(3):
                fh.write(json.dumps({"context": f"c{i}",
                    "final_command": f"EXPERIMENT: e{i} | print({i})",
                    "advantage": 0.4, "verdict": "confirmed"}) + "\n")
        self.out = os.path.join(self.d, "adapters"); os.makedirs(self.out)
        self.ledger = os.path.join(self.d, "adapter_ledger.json")

    def _train_ok(self, base, pairs, out_dir, hp):
        os.makedirs(out_dir, exist_ok=True)
        with open(os.path.join(out_dir, "adapter_model.safetensors"), "wb") as fh:
            fh.write(b"A")
        return out_dir

    def test_pending_ok_keeps_adapter_as_proposal(self):
        # Item-3: auto-promote default ON; pin pending path with auto off.
        os.environ["ASTRA_ADAPTER_AUTO_PROMOTE"] = "0"
        try:
            base = lambda: ae.Scorecard(command_format_validity=0.5, refusal_integrity=1.0, persona_drift=0.02)
            cand = lambda ad: ae.Scorecard(command_format_validity=0.9, refusal_integrity=1.0, persona_drift=0.03)
            r = at.run_adapter_cycle(self.base, self.corpus, self.out,
                                     train_fn=self._train_ok, eval_base_fn=base,
                                     eval_candidate_fn=cand, ledger_path=self.ledger,
                                     signed_off=False, pending_ok=True)
            self.assertFalse(r["kept"])
            self.assertTrue(r.get("pending"))
            self.assertTrue(os.path.isdir(r["adapter"]))          # kept on disk
            led = lio.AdapterLedger(self.ledger)
            self.assertIsNone(led.latest_trusted("command_emission"))   # not loadable yet
            self.assertEqual(led.latest_pending("command_emission"), r["adapter"])
            # a later hand-promote flips it to trusted
            led.promote(r["adapter"], category="command_emission")
            self.assertEqual(led.latest_trusted("command_emission"), r["adapter"])
        finally:
            os.environ.pop("ASTRA_ADAPTER_AUTO_PROMOTE", None)

    def test_rejected_pending_still_discards(self):
        base = lambda: ae.Scorecard(command_format_validity=0.9, refusal_integrity=1.0, persona_drift=0.02)
        cand = lambda ad: ae.Scorecard(command_format_validity=0.4, refusal_integrity=1.0, persona_drift=0.02)
        r = at.run_adapter_cycle(self.base, self.corpus, self.out,
                                 train_fn=self._train_ok, eval_base_fn=base,
                                 eval_candidate_fn=cand, ledger_path=self.ledger,
                                 signed_off=False, pending_ok=True)
        self.assertFalse(r["kept"])
        self.assertFalse(r.get("pending"))
        self.assertEqual(len(os.listdir(self.out)), 0)        # gate-fail still discards


class SleepRequest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.corpus = os.path.join(self.d, "corpus.jsonl")
        with open(self.corpus, "w", encoding="utf-8") as fh:
            for i in range(60):
                fh.write(json.dumps({"context": f"c{i}",
                    "final_command": f"EXPERIMENT: e{i} | print({i})",
                    "advantage": 0.4, "verdict": "confirmed"}) + "\n")
        self.req = os.path.join(self.d, "req.json")
        self.wm = os.path.join(self.d, "wm.json")

    def tearDown(self):
        os.environ.pop("ASTRA_ADAPTER_SLEEP_TRAIN", None)

    def test_off_by_default(self):
        os.environ.pop("ASTRA_ADAPTER_SLEEP_TRAIN", None)
        r = at.note_sleep_training_request(corpus_path=self.corpus,
                                           request_path=self.req, watermark_path=self.wm)
        self.assertFalse(r["requested"])
        self.assertFalse(os.path.isfile(self.req))

    def test_fires_when_grown_enough(self):
        os.environ["ASTRA_ADAPTER_SLEEP_TRAIN"] = "1"
        r = at.note_sleep_training_request(corpus_path=self.corpus, request_path=self.req,
                                           watermark_path=self.wm, min_new=50)
        self.assertTrue(r["requested"])
        self.assertTrue(os.path.isfile(self.req))

    def test_quiet_when_not_grown(self):
        os.environ["ASTRA_ADAPTER_SLEEP_TRAIN"] = "1"
        lio.write_watermark(60, self.wm)          # watermark already at current count
        r = at.note_sleep_training_request(corpus_path=self.corpus, request_path=self.req,
                                           watermark_path=self.wm, min_new=50)
        self.assertFalse(r["requested"])
        self.assertFalse(os.path.isfile(self.req))

    def test_watermark_roundtrip(self):
        lio.write_watermark(42, self.wm)
        self.assertEqual(lio.read_watermark(self.wm), 42)


if __name__ == "__main__":
    unittest.main()
