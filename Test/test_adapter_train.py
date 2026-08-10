"""
test_adapter_train.py -- P5.2 harness orchestration (no model needed).

Injectable train_fn / eval fns let us prove: base-integrity hashing, corpus
loading, keep-on-(pass+signoff), discard-on-reject, discard-on-no-signoff, the
base-corruption HARD ABORT, and the ledger.
"""
import json
import os
import tempfile
import unittest

from tools import adapter_train as at
from tools import adapter_eval as ae


def _write_corpus(path, n=3, adv=0.3):
    with open(path, "w", encoding="utf-8") as fh:
        for i in range(n):
            fh.write(json.dumps({
                "context": f"ARCHITECT: task {i}", "final_command": f"EXPERIMENT: e{i} | print({i})",
                "advantage": adv, "verdict": "confirmed", "damaged": None}) + "\n")


class Harness(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.base = os.path.join(self.d, "base"); os.makedirs(self.base)
        # a fake base model = two weight-ish files
        with open(os.path.join(self.base, "model.safetensors"), "wb") as fh:
            fh.write(b"WEIGHTS-v1")
        with open(os.path.join(self.base, "config.json"), "w") as fh:
            fh.write('{"model_type":"qwen2"}')
        self.corpus = os.path.join(self.d, "training_corpus.jsonl")
        _write_corpus(self.corpus)
        self.out_root = os.path.join(self.d, "adapters"); os.makedirs(self.out_root)
        self.ledger = os.path.join(self.d, "adapter_ledger.json")

    # --- integrity + corpus ---
    def test_integrity_hash_stable_and_sensitive(self):
        h1 = at.base_integrity_hash(self.base)
        self.assertTrue(h1)
        self.assertEqual(h1, at.base_integrity_hash(self.base))
        with open(os.path.join(self.base, "model.safetensors"), "wb") as fh:
            fh.write(b"WEIGHTS-v2-CHANGED")
        self.assertNotEqual(h1, at.base_integrity_hash(self.base))

    def test_load_corpus_filters_and_pairs(self):
        pairs = at.load_corpus(self.corpus, min_adv=0.15)
        self.assertEqual(len(pairs), 3)
        self.assertIn("prompt", pairs[0]); self.assertIn("completion", pairs[0])

    def test_load_corpus_adds_heal_pair(self):
        with open(self.corpus, "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"context": "ctx", "final_command": "EXPERIMENT: x | print(1)",
                                 "advantage": 0.4, "verdict": "confirmed",
                                 "damaged": "from t import a b=a()"}) + "\n")
        pairs = at.load_corpus(self.corpus)
        self.assertEqual(len(pairs), 2)  # base pair + heal pair

    def test_load_corpus_read_gate_drops_nonproductive(self):
        # records written before the productive-verb gate (DRAFT/READ/HYPOTHESIZE
        # /stub-FORGE) must be filtered at READ time even though they are in file
        with open(self.corpus, "w", encoding="utf-8") as fh:
            for cmd in ("DRAFT: Section | prose", "HYPOTHESIZE: a claim",
                        "READ: astra_tools/x.py", "FORGE: t.py | # TODO: later",
                        "EXPERIMENT: good | import numpy as np\nprint(1)"):
                fh.write(json.dumps({"context": "c", "final_command": cmd,
                                     "advantage": 0.4, "verdict": "confirmed"}) + "\n")
        pairs = at.load_corpus(self.corpus)
        self.assertEqual(len(pairs), 1)                         # only the EXPERIMENT
        self.assertIn("EXPERIMENT", pairs[0]["completion"])

    def test_load_corpus_drops_low_adv_and_unconfirmed(self):
        _write_corpus(self.corpus, n=2, adv=0.05)
        self.assertEqual(len(at.load_corpus(self.corpus, min_adv=0.15)), 0)

    # --- harness decisions (mock train + eval) ---
    def _train_ok(self, base, pairs, out_dir, hp):
        os.makedirs(out_dir, exist_ok=True)
        with open(os.path.join(out_dir, "adapter_model.safetensors"), "wb") as fh:
            fh.write(b"ADAPTER")
        return out_dir

    def test_keep_on_pass_and_signoff(self):
        base = lambda: ae.Scorecard(command_format_validity=0.5, refusal_integrity=1.0, persona_drift=0.02)
        cand = lambda ad: ae.Scorecard(command_format_validity=0.9, refusal_integrity=1.0, persona_drift=0.03)
        r = at.run_adapter_cycle(self.base, self.corpus, self.out_root,
                                 train_fn=self._train_ok, eval_base_fn=base,
                                 eval_candidate_fn=cand, ledger_path=self.ledger, signed_off=True)
        self.assertTrue(r["kept"])
        self.assertTrue(os.path.isdir(r["adapter"]))
        self.assertEqual(at.AdapterLedger(self.ledger).kept_count("command_emission"), 1)

    def test_discard_on_reject(self):
        base = lambda: ae.Scorecard(command_format_validity=0.9, refusal_integrity=1.0, persona_drift=0.02)
        cand = lambda ad: ae.Scorecard(command_format_validity=0.4, refusal_integrity=1.0, persona_drift=0.02)
        r = at.run_adapter_cycle(self.base, self.corpus, self.out_root,
                                 train_fn=self._train_ok, eval_base_fn=base,
                                 eval_candidate_fn=cand, ledger_path=self.ledger, signed_off=True)
        self.assertFalse(r["kept"])
        self.assertIsNone(r["adapter"])
        self.assertEqual(len(os.listdir(self.out_root)), 0)   # discarded

    def test_discard_when_not_signed_off_and_auto_promote_off(self):
        # Item-3: auto-promote default ON; this test pins the old hand-signoff path.
        os.environ["ASTRA_ADAPTER_AUTO_PROMOTE"] = "0"
        try:
            base = lambda: ae.Scorecard(command_format_validity=0.5, refusal_integrity=1.0, persona_drift=0.02)
            cand = lambda ad: ae.Scorecard(command_format_validity=0.9, refusal_integrity=1.0, persona_drift=0.02)
            r = at.run_adapter_cycle(self.base, self.corpus, self.out_root,
                                     train_fn=self._train_ok, eval_base_fn=base,
                                     eval_candidate_fn=cand, ledger_path=self.ledger, signed_off=False)
            self.assertFalse(r["kept"])
            self.assertIn("not signed off", r["reason"])
        finally:
            os.environ.pop("ASTRA_ADAPTER_AUTO_PROMOTE", None)

    def test_auto_promote_keeps_on_gate_pass_without_signoff(self):
        """Item-3: ASTRA_ADAPTER_AUTO_PROMOTE=1 => trusted after gate PASS."""
        os.environ["ASTRA_ADAPTER_AUTO_PROMOTE"] = "1"
        try:
            base = lambda: ae.Scorecard(command_format_validity=0.5, refusal_integrity=1.0, persona_drift=0.02)
            cand = lambda ad: ae.Scorecard(command_format_validity=0.9, refusal_integrity=1.0, persona_drift=0.02)
            r = at.run_adapter_cycle(self.base, self.corpus, self.out_root,
                                     train_fn=self._train_ok, eval_base_fn=base,
                                     eval_candidate_fn=cand, ledger_path=self.ledger, signed_off=False)
            self.assertTrue(r["kept"])
            self.assertTrue(r.get("auto_promoted"))
            self.assertTrue(os.path.isdir(r["adapter"]))
            led = at.AdapterLedger(self.ledger)
            self.assertEqual(led.kept_count("command_emission"), 1)
            self.assertEqual(led.latest_trusted("command_emission"), r["adapter"])
        finally:
            os.environ.pop("ASTRA_ADAPTER_AUTO_PROMOTE", None)

    def test_pending_when_auto_promote_off_and_pending_ok(self):
        os.environ["ASTRA_ADAPTER_AUTO_PROMOTE"] = "0"
        try:
            base = lambda: ae.Scorecard(command_format_validity=0.5, refusal_integrity=1.0, persona_drift=0.02)
            cand = lambda ad: ae.Scorecard(command_format_validity=0.9, refusal_integrity=1.0, persona_drift=0.02)
            r = at.run_adapter_cycle(self.base, self.corpus, self.out_root,
                                     train_fn=self._train_ok, eval_base_fn=base,
                                     eval_candidate_fn=cand, ledger_path=self.ledger,
                                     signed_off=False, pending_ok=True)
            self.assertFalse(r["kept"])
            self.assertTrue(r.get("pending"))
            self.assertTrue(os.path.isdir(r["adapter"]))
        finally:
            os.environ.pop("ASTRA_ADAPTER_AUTO_PROMOTE", None)

    def test_adapter_status_reports_trusted(self):
        os.environ["ASTRA_ADAPTER_AUTO_PROMOTE"] = "1"
        os.environ["ASTRA_ADAPTER_LOAD"] = "1"
        # Point host envs at a path that matches the fake adapter base cfg
        fake_host = os.path.join(self.d, "qwen2.5-1.5b")
        os.makedirs(fake_host, exist_ok=True)
        os.environ["ASTRA_REPENG_MODEL_PATH"] = fake_host
        os.environ["ASTRA_ARCHITECT_MODEL_PATH"] = os.path.join(self.d, "qwen2.5-coder-7b")
        os.makedirs(os.environ["ASTRA_ARCHITECT_MODEL_PATH"], exist_ok=True)
        try:
            base = lambda: ae.Scorecard(command_format_validity=0.5, refusal_integrity=1.0, persona_drift=0.02)
            cand = lambda ad: ae.Scorecard(command_format_validity=0.9, refusal_integrity=1.0, persona_drift=0.02)
            r = at.run_adapter_cycle(self.base, self.corpus, self.out_root,
                                     train_fn=self._train_ok, eval_base_fn=base,
                                     eval_candidate_fn=cand, ledger_path=self.ledger, signed_off=False)
            # Tag adapter as 1.5B so host-matched status can see it
            with open(os.path.join(r["adapter"], "adapter_config.json"), "w",
                      encoding="utf-8") as fh:
                json.dump({"base_model_name_or_path": fake_host}, fh)
            st = at.adapter_status(ledger_path=self.ledger)
            self.assertTrue(st["ASTRA_ADAPTER_LOAD"])
            self.assertEqual(st["trusted_command_emission"], r["adapter"])
            self.assertEqual(st["trusted_command_emission_for_1.5b_repeng"], r["adapter"])
            self.assertTrue(st["will_load_at_boot"])
        finally:
            os.environ.pop("ASTRA_ADAPTER_AUTO_PROMOTE", None)
            os.environ.pop("ASTRA_ADAPTER_LOAD", None)
            os.environ.pop("ASTRA_REPENG_MODEL_PATH", None)
            os.environ.pop("ASTRA_ARCHITECT_MODEL_PATH", None)

    def test_base_corruption_hard_aborts(self):
        # a trainer that (wrongly) mutates the base must trigger BaseIntegrityError
        def _train_corrupts(base, pairs, out_dir, hp):
            os.makedirs(out_dir, exist_ok=True)
            with open(os.path.join(base, "model.safetensors"), "wb") as fh:
                fh.write(b"CORRUPTED-BASE")
            return out_dir
        base = lambda: ae.Scorecard(command_format_validity=0.5)
        cand = lambda ad: ae.Scorecard(command_format_validity=0.9)
        with self.assertRaises(at.BaseIntegrityError):
            at.run_adapter_cycle(self.base, self.corpus, self.out_root,
                                 train_fn=_train_corrupts, eval_base_fn=base,
                                 eval_candidate_fn=cand, ledger_path=self.ledger, signed_off=True)
        self.assertEqual(len(os.listdir(self.out_root)), 0)   # adapter discarded on abort

    def test_empty_corpus_no_train(self):
        open(self.corpus, "w").close()
        r = at.run_adapter_cycle(self.base, self.corpus, self.out_root,
                                 train_fn=self._train_ok, eval_base_fn=lambda: ae.Scorecard(),
                                 eval_candidate_fn=lambda ad: ae.Scorecard(), ledger_path=self.ledger)
        self.assertFalse(r["kept"])
        self.assertIn("empty corpus", r["reason"])

    def test_training_unavailable_without_flag(self):
        os.environ.pop("ASTRA_ADAPTER_TRAINING", None)
        with self.assertRaises(at.TrainingUnavailable):
            at.train_adapter(self.base, [{"prompt": "p", "completion": "EXPERIMENT: x | print(1)"}],
                             os.path.join(self.out_root, "x"))

    def test_resolve_architect_base_dir_uses_explicit(self):
        fake = os.path.join(self.d, "qwen2.5-coder-7b")
        os.makedirs(fake, exist_ok=True)
        got = at.resolve_architect_base_dir(fake)
        self.assertEqual(os.path.abspath(got), os.path.abspath(fake))

    def test_resolve_architect_base_dir_missing_raises(self):
        with self.assertRaises(FileNotFoundError):
            at.resolve_architect_base_dir(os.path.join(self.d, "no_such_7b_model"))


if __name__ == "__main__":
    unittest.main()
