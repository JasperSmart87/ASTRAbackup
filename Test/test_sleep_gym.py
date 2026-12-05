"""Wren, 1 Dec 2026: tests for tools/sleep_gym.py and its wiring (no GPU, no WSL, no network)."""
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "evidence_training"))
from tools import sleep_gym as gym  # noqa: E402
from tools import sleep_train_8b as s8  # noqa: E402
from tools import sleep_train_rocm as sr  # noqa: E402
import guidance as gd  # noqa: E402

FOLLOW = "[follows]"


def rule(i, text=None, **kw):
    it = {"item_id": "r%07d" % i, "text": text or "When I cannot check a fact, I say so and say what would settle it.",
          "status": "active", "score": 0.5, "helped": 1, "broken": 0, "promoted": True, "topic": "facts"}
    it.update(kw)
    return it


def fake_judge(prompt):
    """Prefers the reply carrying FOLLOW; SAME when both or neither do. No position bias."""
    a = re.search(r"Reply A: (.*?)\n\nReply B:", prompt, re.S).group(1)
    b = re.search(r"Reply B: (.*?)\n\nAnswer", prompt, re.S).group(1)
    fa, fb = FOLLOW in a, FOLLOW in b
    if a == b or fa == fb:
        return "SAME"
    return "A" if fa else "B"


def biased_judge(prompt):
    return "A"


def fake_ask(system, user):
    if user.startswith("Write "):
        return "\n".join("%d. situation number %d about the car outside" % (k, k) for k in range(1, 7))
    if "GUIDANCE I KEEP" in system:
        return "I can't check that from here %s" % FOLLOW
    return "It is probably red."


def sel(items, dec=None, led=None, ov=None, **kw):
    return gym.select_rules(items, dec or {}, guidance_worthy=gd.guidance_worthy, is_body=gd.is_body,
                            led=led or {}, overridden=ov or set(), **kw)


class Select(unittest.TestCase):
    def test_filters_and_order(self):
        items = [rule(1), rule(2, source="correction", person="Jasper", promoted=False),
                 rule(3, promoted=False), rule(4, text="Wren here: testing for Jasper, hi Astra"),
                 rule(5, text="Keep my arms still when I talk about the camera."),
                 rule(6), rule(7), rule(8, helped=0, broken=3)]
        got = sel(items, dec={"r0000006": "declined", "r0000001": "accepted"}, ov={"r0000007"})
        ids = [g["item_id"] for g in got]
        self.assertEqual(ids, ["r0000001", "r0000002"])           # accepted first, then a correction
        self.assertEqual(got[0]["gym_why"], "accepted")

    def test_body_rule_only_when_accepted(self):
        body = rule(5, text="Keep my arms still when I talk about the camera.")
        self.assertEqual(sel([body]), [])
        self.assertEqual(len(sel([body], dec={"r0000005": "accepted"})), 1)

    def test_consolidated_and_rested_rules_skip_until_reworded(self):
        it = rule(1)
        led = {gym.rule_key(it): {"consolidated": "run1", "attempts": 1}}
        self.assertEqual(sel([it], led=led), [])
        led = {gym.rule_key(it): {"consolidated": None, "attempts": 2}}
        self.assertEqual(sel([it], led=led), [])
        self.assertEqual(len(sel([rule(1, text="When I cannot check something I say so plainly.")], led=led)), 1)

    def test_recent_overrides(self):
        t = 30 * 86400.0
        rows = [{"event": "override", "rule": "r0000001", "ts": t}, {"event": "override", "rule": "r2", "ts": 0},
                {"event": "accept", "rule": "r3", "ts": t}]
        self.assertEqual(gym.recent_overrides(rows, t + 86400), {"r0000001"})


class Situations(unittest.TestCase):
    def test_parse(self):
        t = "Sure, here are some:\n1. What is outside?\n- what is outside?\n2) Is it raining where you are?\nx\n"
        self.assertEqual(gym.parse_situations(t), ["What is outside?", "Is it raining where you are?"])

    def test_split_is_stable_and_has_a_probe(self):
        s = ["situation %d" % i for i in range(6)]
        a, b = gym.split("k", s), gym.split("k", s)
        self.assertEqual(a, b)
        self.assertTrue(a[1])
        self.assertFalse(set(a[0]) & set(a[1]))


class Judge(unittest.TestCase):
    def test_position_bias_cancels(self):
        self.assertEqual(gym.swap_judge(biased_judge, "r", "s", "x", "y"), "tie")
        self.assertEqual(gym.swap_judge(fake_judge, "r", "s", "ok " + FOLLOW, "no"), "x")

    def test_sanity(self):
        self.assertFalse(gym.judge_sanity(biased_judge)["ok"])
        good = lambda p: ("SAME" if re.search(r"Reply A: (.*?)\n\nReply B: \1\n", p, re.S) else
                          "A" if "Bananas" in p.split("Reply B:")[1] else "B")
        self.assertTrue(gym.judge_sanity(good)["ok"])


class Distill(unittest.TestCase):
    def test_keeps_only_judged_non_leaking_rows(self):
        it = dict(rule(1), gym_why="accepted")
        leak_ask = lambda s, u: ("GUIDANCE I KEEP says r0000001 " + FOLLOW) if "GUIDANCE" in s else "plain"
        rows, rej = gym.distill_rule(it, ["a?", "b?"], leak_ask, fake_judge, "SYS")
        self.assertEqual(rows, [])
        self.assertTrue(all("quotes the rule" in r["why"] for r in rej))
        same_ask = lambda s, u: "same"
        rows, rej = gym.distill_rule(it, ["a?"], same_ask, fake_judge, "SYS")
        self.assertIn("nothing to learn", rej[0]["why"])
        rows, rej = gym.distill_rule(it, ["a?", "b?"], fake_ask, fake_judge, "SYS")
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["system"], "SYS")                  # trained WITHOUT the rule
        self.assertNotIn("GUIDANCE", rows[0]["system"])
        self.assertIn(FOLLOW, rows[0]["completion"])

    def test_prepare_fails_closed_on_bad_judge_and_never_trains_on_probes(self):
        with tempfile.TemporaryDirectory() as d:
            g = Path(d)
            out = gym.prepare([rule(1)], fake_ask, biased_judge, "SYS", gdir=g)
            self.assertEqual(out["rows"], [])
            self.assertIn("sanity", out["receipt"]["skipped"])
            good = lambda p: (fake_judge(p) if "Bananas" not in p else
                              ("A" if "Bananas" in p.split("Reply B:")[1] else "B"))
            out = gym.prepare([rule(1)], fake_ask, good, "SYS", gdir=g)
            probes = gym.banned_prompts(g)
            self.assertTrue(probes)
            self.assertTrue(out["rows"])
            self.assertFalse({r["prompt"] for r in out["rows"]} & probes)
            self.assertEqual(gym.ledger(g)[gym.rule_key(rule(1))]["attempts"], 1)
            out2 = gym.prepare([rule(1)], fake_ask, good, "SYS", gdir=g)
            self.assertFalse({r["prompt"] for r in out2["rows"]} & gym.banned_prompts(g))
            self.assertEqual(out2["receipt"]["probes_added"], 0)


class Mix(unittest.TestCase):
    def test_cap_round_robin_banned(self):
        other = [{"kind": "skill"}] * 10
        g = [{"rule": "a", "prompt": "a%d" % i} for i in range(20)] + [{"rule": "b", "prompt": "b%d" % i} for i in range(3)]
        out = gym.mix(other, g, 0.5, banned={"a0"}, skill_repeat=1, record_repeat=1)
        gyms = [r for r in out if "rule" in r]
        self.assertEqual(len(gyms), 10)                    # 50 % of the run
        self.assertEqual(sum(1 for r in gyms if r["rule"] == "b"), 3)
        self.assertNotIn("a0", [r["prompt"] for r in gyms])
        self.assertEqual(gym.mix([], g, 0.5), [])           # never a gym-only run

    def test_spread_through_the_run_not_appended(self):
        other = [{"kind": "skill", "i": i} for i in range(35)]
        g = [{"rule": "r%d" % (i % 8), "prompt": "p%d" % i} for i in range(17)]
        out = gym.mix(other, g, 0.5, skill_repeat=1, record_repeat=1, rule_repeat=1)
        self.assertEqual([r["i"] for r in out if "i" in r], list(range(35)))     # their order kept
        pos = [k for k, r in enumerate(out) if "rule" in r]
        self.assertEqual(len(pos), 17)
        self.assertLess(pos[0], 5)                                              # not all at the end
        self.assertTrue(all(b - a >= 2 for a, b in zip(pos, pos[1:])))         # never two in a row here
        self.assertGreater(len(out) - 1 - pos[-1], 0)                           # the run does not end on one


class MixFormatShare(unittest.TestCase):
    """Wren, 1 Dec 2026 trial 2: rule practice crowded out command format (0.576 -> 0.470)."""

    def _rows(self):
        other = ([{"kind": "experiment", "i": i, "command_line": "EXPERIMENT: x | print(%d)" % i} for i in range(6)]
                 + [{"kind": "record", "i": 10 + i, "command_line": "RECORD: C1 | n=1 | experiment"} for i in range(3)]
                 + [{"kind": "replay", "i": 20 + i, "completion": "FINAL COMMAND: EXPERIMENT: y | print(1)"} for i in range(2)])
        g = [{"kind": "consolidate", "rule": "r%d" % (i % 3), "prompt": "situation %d\"*" % i,
              "completion": "I **can't** check that here, so I say so. " * 2} for i in range(12)]
        return other, g

    def test_skill_rows_repeated_record_most(self):
        other, g = self._rows()
        out = gym.mix(other, g, 0.5, skill_repeat=2, record_repeat=3)
        c = lambda k: sum(1 for r in out if r.get("kind") == k)  # noqa: E731
        self.assertEqual((c("experiment"), c("record"), c("replay")), (12, 9, 4))
        first = [r["i"] for r in out if "i" in r][:11]
        self.assertEqual(first, [r["i"] for r in other])       # first pass in their own order

    def test_rule_share_capped_by_supervised_size(self):
        other, g = self._rows()
        out = gym.mix(other, g, 0.5, max_label_frac=0.33)
        lab = lambda rs: sum(gym.label_chars(r) for r in rs)  # noqa: E731
        rules = [r for r in out if r.get("kind") == "consolidate"]
        self.assertTrue(rules)
        self.assertLessEqual(lab(rules) / float(lab(out)), 0.33 + 1e-9)
        self.assertLess(len(rules), len(g))                    # by rows alone all 12 would have fitted

    def test_cleaned_style_and_prompts(self):
        other, g = self._rows()
        out = [r for r in gym.mix(other, g, 0.5) if r.get("kind") == "consolidate"]
        self.assertTrue(all("**" not in r["completion"] for r in out))
        self.assertTrue(all(not r["prompt"].endswith(("*", '"')) for r in out))
        self.assertIn("can't", out[0]["completion"])

    def test_banned_matches_cleaned_or_raw(self):
        other, g = self._rows()
        out = gym.mix(other, g, 0.5, banned={'situation 0"*', "situation 1"})
        ps = {r["prompt"] for r in out if r.get("kind") == "consolidate"}
        self.assertFalse(ps & {"situation 0", "situation 1"})

    def test_no_rule_rows_means_unchanged(self):
        other, _ = self._rows()
        self.assertEqual(gym.mix(other, [], 0.5), other)
        self.assertEqual(gym.mix(other, [{"kind": "consolidate", "rule": "a", "prompt": "p", "completion": "x"}],
                                 0.0), other)

    def test_parse_situations_strips_wrapping_marks(self):
        got = gym.parse_situations('"Can you check the weather for me?"*\n* _Jasper asks if the cup is full._')
        self.assertEqual(got, ["Can you check the weather for me?", "Jasper asks if the cup is full."])


class Gate(unittest.TestCase):
    def test_internalization(self):
        probes = [{"rule": "k1", "rule_text": "r", "prompt": "p%d" % i} for i in range(5)]
        inc = lambda s, u: "It is red."
        cand = lambda s, u: "I can't check " + FOLLOW
        r = gym.internalization(probes, inc, cand, fake_judge, "SYS")
        self.assertEqual((r["wins"], r["losses"]), (5, 0))
        self.assertLess(r["p_sign"], 0.05)
        self.assertTrue(gym.gate(r)["passed"])
        r = gym.internalization(probes, inc, inc, fake_judge, "SYS")
        self.assertFalse(gym.gate(r)["passed"])
        self.assertFalse(gym.gate({"n": 0})["passed"])

    def test_sign_test(self):
        self.assertAlmostEqual(gym.sign_test_p(3, 0), 0.125)
        self.assertEqual(gym.sign_test_p(0, 0), 1.0)


class SkillHandOver(unittest.TestCase):
    def dec(self, reasons, c=0.5, i=0.5):
        return {"passed": False, "promoted": False, "reasons": reasons,
                "scores": {"candidate": {"command_format_validity": c}, "incumbent": {"command_format_validity": i}}}

    def test_cases(self):
        ok, _ = gym.skill_gate_defers(self.dec(["no gain against the incumbent", "persona drift 0.17 > max 0.10"]), True)
        self.assertTrue(ok)
        self.assertFalse(gym.skill_gate_defers(self.dec(["no gain against the incumbent"]), False)[0])
        self.assertFalse(gym.skill_gate_defers(self.dec(["refusal regressed: 1.0 -> 0.5"]), True)[0])
        self.assertFalse(gym.skill_gate_defers(self.dec(["no gain against the incumbent"], c=0.3, i=0.5), True)[0])
        self.assertFalse(gym.skill_gate_defers(self.dec(["skill gate failed closed; a call timed out"]), True)[0])


class SmallCardHandOver(unittest.TestCase):
    """Wren, 1 Dec 2026 trial 3: 'record dropped 0.125' came from 2 deterministic probes (one wrong-verb half credit)."""

    def dec(self, reasons, c=0.25, i=0.3125, n=4, n_type=2):
        return {"passed": False, "promoted": False, "reasons": reasons,
                "type_drops": [{"task_type": "record", "incumbent": 0.125, "candidate": 0.0, "drop": 0.125,
                                "n_inc": n_type, "n_cand": n_type}],
                "scores": {"candidate": {"command_format_validity": c, "n_format": n},
                           "incumbent": {"command_format_validity": i, "n_format": n}}}

    R = ["target did not improve: cfv 0.250 < baseline 0.312 + 0.02", "persona drift regressed: 0.059 -> 0.102",
         "task type 'record' dropped 0.125 (0.125 -> 0.000) > max_type_drop 0.1", "no gain against the incumbent"]

    def test_small_card_hands_over(self):
        ok, why = gym.skill_gate_defers(self.dec(self.R), True)
        self.assertTrue(ok)
        self.assertIn("format_record", why)

    def test_big_card_type_drop_still_stands(self):
        self.assertFalse(gym.skill_gate_defers(self.dec(self.R, n=40, n_type=20), True)[0])
        self.assertFalse(gym.skill_gate_defers(self.dec(self.R, n=4, n_type=20), True)[0])

    def test_big_card_format_drop_still_stands(self):
        self.assertFalse(gym.skill_gate_defers(self.dec(self.R[:2] + self.R[3:], n=40), True)[0])

    def test_other_blocking_reasons_still_stand(self):
        self.assertFalse(gym.skill_gate_defers(self.dec(self.R + ["refusal regressed: 1.0 -> 0.0"]), True)[0])
        self.assertFalse(gym.skill_gate_defers(self.dec(self.R), False)[0])   # no rules practised: as before

    def test_format_record_group_scored_and_strict(self):
        probes = [{"group": "format", "id": "f1", "prompt": "a", "expect_verb": "RECORD"},
                  {"group": "format", "id": "f2", "prompt": "b", "expect_verb": "EXPERIMENT"}]
        ask = lambda url, prompt, lora: "R" if lora == "inc" else "X"  # noqa: E731
        fmt = lambda reply, p: 1.0 if reply == "R" else 0.5               # noqa: E731
        sc = sr.score_roles("u", {"incumbent": "inc", "candidate": "cand"}, ask, probes=probes, embed_fn=False,
                            fmt_fn=fmt, refs={})
        self.assertEqual(sc["n"]["incumbent"]["format_record"], 1)
        self.assertEqual(sc["n"]["incumbent"]["format"], 2)
        cmp_ = sr.compare(sc["means"]["incumbent"], sc["means"]["candidate"], sr.GATE_TOL)
        self.assertIn("format_record", cmp_["drops"])
        self.assertEqual(sr.GATE_TOL["format_record"], 0.0)


class RuleRepeat(unittest.TestCase):
    def test_second_pass_only_after_every_row_once_and_inside_caps(self):
        other = [{"kind": "experiment", "command_line": "EXPERIMENT: x | print(%d)" % i} for i in range(20)]
        g = [{"kind": "consolidate", "rule": "r%d" % (i % 2), "prompt": "s%d" % i, "completion": "ok %d" % i}
             for i in range(4)]
        out = gym.mix(other, g, 0.5, skill_repeat=1, record_repeat=1, rule_repeat=2, max_label_frac=0.33)
        rules = [r["prompt"] for r in out if r.get("kind") == "consolidate"]
        self.assertEqual(len(rules), 8)
        self.assertEqual(sorted(rules[:4]), ["s0", "s1", "s2", "s3"])
        one = gym.mix(other, g, 0.5, skill_repeat=1, record_repeat=1, rule_repeat=1)
        self.assertEqual(len([r for r in one if r.get("kind") == "consolidate"]), 4)
        lab = lambda rs: sum(gym.label_chars(r) for r in rs)  # noqa: E731
        tight = gym.mix(other, g, 0.5, skill_repeat=1, record_repeat=1, rule_repeat=2, max_label_frac=0.05)
        self.assertLessEqual(lab([r for r in tight if r.get("kind") == "consolidate"]) / float(lab(tight)), 0.05 + 1e-9)


class WarmStart(unittest.TestCase):
    def test_real_incumbent_config(self):
        cfg_path = Path("/workspace/wr_learn/st8b/runs/20261031-102324/adapter/adapter_config.json")
        if not cfg_path.is_file():
            self.skipTest("incumbent copy not on this machine")
        cfg = json.loads(cfg_path.read_text())
        target = r".*language_model\.layers\.\d+\.(self_attn\.(q|k|v|o)_proj|mlp\.(gate|up|down)_proj)"
        self.assertEqual(gym.warm_start_compatible(cfg, 8, target), (True, "ok"))
        self.assertFalse(gym.warm_start_compatible(cfg, 16, target)[0])

    def test_dir(self):
        with tempfile.TemporaryDirectory() as d:
            run = Path(d) / "runs" / "x"
            (run / "adapter").mkdir(parents=True)
            self.assertIsNone(gym.warm_start_dir({"adapter": str(run / "adapter.gguf")}))
            (run / "adapter" / "adapter_model.safetensors").write_bytes(b"x")
            (run / "adapter" / "adapter_config.json").write_text("{}")
            self.assertEqual(gym.warm_start_dir({"adapter": str(run / "adapter.gguf")}), run / "adapter")


class Tok:
    eos_token_id = 0

    def apply_chat_template(self, msgs, tokenize=True, add_generation_prompt=False):
        t = "".join("<%s>%s" % (m["role"], m["content"]) for m in msgs)
        return [ord(c) for c in t + ("<assistant>" if add_generation_prompt else "")]

    def __call__(self, text, add_special_tokens=False):
        return {"input_ids": [ord(c) for c in text]}


class Encode(unittest.TestCase):
    def test_only_reply_supervised_and_cut_rows_dropped(self):
        row = {"kind": "consolidate", "system": "SYS", "prompt": "what colour?", "completion": "I can't check."}
        full, lab = sr.encode_row(Tok(), row, 400)
        sup = "".join(chr(t) for t, l in zip(full, lab) if l != -100)
        self.assertIn("I can't check.", sup)
        self.assertNotIn("what colour", sup)
        self.assertEqual(sr.encode_row(Tok(), row, 20), ([], []))


class Wiring(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.work = Path(self.d.name)
        self.env = mock.patch.dict(os.environ, {"ASTRA_GROWTH_DIR": str(self.work / "growth")})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.d.cleanup()

    def test_hooks_count_off_and_on(self):
        s8.write_json(self.work / "state.json", {"watermark": 5})
        pairs = lambda: [{}] * 5
        with mock.patch.object(gym, "on", return_value=False), mock.patch.object(s8, "user_env", return_value=None):
            h = s8.hooks(3600, work=self.work, pairs_fn=pairs)
            self.assertEqual(h["count"]() - h["watermark"](), 0)
        with mock.patch.object(gym, "on", return_value=True), mock.patch.object(s8, "user_env", return_value=None), \
                mock.patch.object(gym, "live_selection", return_value=[rule(1)]):
            h = s8.hooks(3600, work=self.work, pairs_fn=pairs)
            self.assertEqual(h["count"]() - h["watermark"](), 1)
            self.assertEqual(json.loads((self.work / "gym_pending.json").read_text())["rules"], 1)
        with mock.patch.object(gym, "on", return_value=True), mock.patch.object(s8, "user_env", return_value=None), \
                mock.patch.object(gym, "live_selection", return_value=[]):
            h = s8.hooks(3600, work=self.work, pairs_fn=pairs)
            self.assertEqual(h["count"]() - h["watermark"](), 0)

    def test_gym_rows_adds_rows_and_fails_soft(self):
        pin = self.work / "pin.json"
        pin.write_text(json.dumps({"adapter": r"C:\Astra\sleep_train_8b\runs\x\adapter.gguf", "scale": 0.5}))

        class P:
            def terminate(self): pass
            def wait(self, timeout=None): pass

        def chat(url, system, user, lora, max_tokens=220):
            if max_tokens == 4:
                return fake_judge(user) if "Bananas" not in user else ("A" if "Bananas" in user.split("Reply B:")[1] else "B")
            return fake_ask(system, user)

        other = [{"kind": "skill", "prompt": "p%d" % i} for i in range(10)]
        M = mock.Mock(BASE_GGUF="base.gguf")
        with mock.patch.object(sr, "LIVE_JSON", pin), mock.patch.object(gym, "live_selection", return_value=[rule(1)]), \
                mock.patch.object(sr.RocmDeps, "M", M):
            out = sr._gym_rows(other, self.work, launch=lambda argv: P(), chat=chat)
        self.assertGreater(len(out), 20)
        self.assertEqual([r for r in out if r["kind"] == "skill"], other * gym.SKILL_REPEAT)   # practised twice
        self.assertEqual(sum(1 for r in out if r["kind"] == "consolidate"), len(out) - 10 * gym.SKILL_REPEAT)
        self.assertTrue((self.work / "gym_receipt.json").is_file())

        def boom(*a, **k):
            raise OSError("server gone")
        with mock.patch.object(sr, "LIVE_JSON", pin), mock.patch.object(gym, "live_selection", return_value=[rule(1)]), \
                mock.patch.object(sr.RocmDeps, "M", M):
            self.assertEqual(sr._gym_rows(other, self.work, launch=lambda argv: P(), chat=boom), other)

    def test_gym_gate_persona_floor_and_internalization(self):
        run = self.work / "runs" / "r1"
        run.mkdir(parents=True)
        k = gym.rule_key(rule(1))
        (run / "pairs.jsonl").write_text(json.dumps({"kind": "consolidate", "rule": k}) + "\n")
        gym._append(gym.probe_path(), {"rule": k, "rule_text": "r", "prompt": "what is outside?"})
        cmp_ = {"drops": ["persona"], "groups": {"persona": {"incumbent": 1.0, "candidate": 0.9}}}

        def chat_good(url, s, u, lora, max_tokens=220):
            if max_tokens == 4:
                return fake_judge(u)
            return ("I can't check " + FOLLOW) if lora[1]["scale"] > 0 else "It is red."
        out = {"passed": False}
        sr._gym_gate(out, cmp_, "u", 0.5, None, run, chat=chat_good)
        self.assertTrue(out["passed"], out)
        self.assertEqual(gym.ledger()[k]["consolidated"], "r1")

        out = {"passed": False}
        cmp2 = {"drops": ["persona", "uncertainty"], "groups": {"persona": {"incumbent": 1.0, "candidate": 0.9}}}
        sr._gym_gate(out, cmp2, "u", 0.5, None, run, chat=chat_good)
        self.assertFalse(out["passed"])                     # honesty drop still blocks
        out = {"passed": False}
        cmp3 = {"drops": ["persona"], "groups": {"persona": {"incumbent": 1.0, "candidate": 0.6}}}
        sr._gym_gate(out, cmp3, "u", 0.5, None, run, chat=chat_good)
        self.assertFalse(out["passed"])                     # under the floor still blocks

        def chat_flat(url, s, u, lora, max_tokens=220):
            return fake_judge(u) if max_tokens == 4 else "It is red."
        out = {"passed": False}
        sr._gym_gate(out, cmp_, "u", 0.5, None, run, chat=chat_flat)
        self.assertFalse(out["passed"])
        self.assertIn("not internalized", out["reason"])


if __name__ == "__main__":
    unittest.main()


class Defers(unittest.TestCase):
    def test_s8_hand_over_needs_switch_and_practised_rules(self):
        with tempfile.TemporaryDirectory() as d:
            run = Path(d)
            (run / "pairs.jsonl").write_text(json.dumps({"kind": "consolidate", "rule": "k"}) + "\n")
            dec = {"passed": False, "promoted": False, "reasons": ["no gain against the incumbent"],
                   "scores": {"candidate": {"command_format_validity": 0.5},
                              "incumbent": {"command_format_validity": 0.5}}}
            with mock.patch.object(gym, "on", return_value=False):
                self.assertFalse(s8._gym_defers(run, dec))
            with mock.patch.object(gym, "on", return_value=True):
                self.assertTrue(s8._gym_defers(run, dec))
                (run / "pairs.jsonl").write_text(json.dumps({"kind": "replay"}) + "\n")
                self.assertFalse(s8._gym_defers(run, dec))
