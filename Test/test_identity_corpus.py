"""test_identity_corpus.py -- P6: identity pairs are honest+tagged, portrait pairs are
behaviour-grounded, replay-mix keeps command skill, and the trainer formats identity
as plain Q->A (not a command)."""
from __future__ import annotations
import unittest

import identity_corpus as ic
import sys
sys.path.insert(0, "tools")
from tools.adapter_train import format_training_text


class Corpus(unittest.TestCase):
    def test_frame_pairs_all_tagged_identity(self):
        pairs = ic.build_identity_pairs()
        self.assertGreaterEqual(len(pairs), 8)
        self.assertTrue(all(p["kind"] == "identity" for p in pairs))
        self.assertTrue(all(p["prompt"] and p["completion"] for p in pairs))

    def test_portrait_pair_from_settled_trait_only(self):
        portrait = {"traits": {
            "push_forward_when_stalled": {"value": 0.72, "settled": True},
            "unproven_tendency": {"value": 0.9, "settled": False},
        }}
        pairs = ic.build_identity_pairs(portrait)
        texts = " ".join(p["prompt"] + p["completion"] for p in pairs)
        self.assertIn("push forward when stalled", texts)
        self.assertNotIn("unproven tendency", texts)   # unsettled -> never claimed

    def test_replay_mix_keeps_command_skill(self):
        ident = ic.build_identity_pairs()
        cmds = [{"prompt": f"q{i}", "completion": "EXPERIMENT: z"} for i in range(60)]
        mixed = ic.mix_with_replay(ident, cmds, command_ratio=2.0)
        n_id = sum(1 for m in mixed if m["kind"] == "identity")
        n_cmd = sum(1 for m in mixed if m["kind"] == "command")
        self.assertEqual(n_id, len(ident))           # no identity pair dropped
        self.assertGreaterEqual(n_cmd, len(ident))   # command replay present (anti-forget)

    def test_trainer_formats_identity_plain_not_command(self):
        cmd = format_training_text({"prompt": "go", "completion": "EXPERIMENT: x"}, "<e>")
        idn = format_training_text(
            {"prompt": "who are you?", "completion": "A self.", "kind": "identity"}, "<e>")
        self.assertIn("FINAL COMMAND:", cmd)
        self.assertNotIn("FINAL COMMAND:", idn)
        self.assertTrue(idn.startswith("who are you?"))


if __name__ == "__main__":
    unittest.main()
