"""One working context, shared by config and the trimmer. Prompt + answer fit."""
from __future__ import annotations

import os
import sys
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import token_account as ta  # noqa: E402


class TokenAccount(unittest.TestCase):
    def test_working_matches_config(self):
        """The trimmer and config must not disagree about the budget.

        They read the same env var and once carried different fallbacks
        (8192 in config.py, 2048 here), so with nothing set the trimmer ran
        at a quarter of the configured context and cut history that did not
        need cutting. Pinning one half could never catch that; the
        agreement is the invariant.
        """
        from config import CONFIG
        self.assertEqual(ta.WORKING, CONFIG.llm.working_context)
        self.assertGreater(ta.WORKING, 0)
        # what she is told must be what is enforced
        self.assertIn(str(ta.WORKING), ta.NOTICE)

    def test_cap_leaves_room_for_answer(self):
        out = ta.cap_output(1800, 8560)
        self.assertLessEqual(1800 + out, ta.WORKING + 16)
        self.assertGreaterEqual(out, ta.RESERVE_MIN)

    def test_fit_drops_history(self):
        msgs = [{"role": "system", "content": "x" * 100}]
        for i in range(20):
            msgs.append({"role": "user", "content": "hello " * 80})
        msgs.append({"role": "user", "content": "now"})
        fitted, n = ta.fit_messages(msgs, reserve=256)
        self.assertLessEqual(n + 256, ta.WORKING + 80)
        self.assertEqual(fitted[0]["role"], "system")
        self.assertEqual(fitted[-1]["content"][:3], "now")

    def test_fit_trims_huge_system_not_the_answer(self):
        sys = "IDENTITY. " + ("memory dump. " * 2000) + " HOW I ANSWER: be brief."
        msgs = [
            {"role": "system", "content": sys},
            {"role": "user", "content": "what is it like there?"},
        ]
        fitted, n = ta.fit_messages(msgs, reserve=ta.RESERVE_MIN)
        self.assertLessEqual(n + ta.RESERVE_MIN, ta.WORKING + 120)
        out = ta.cap_output(n, 512)
        self.assertGreaterEqual(out, ta.RESERVE_MIN)
        body = fitted[0]["content"]
        self.assertIn("IDENTITY", body)
        self.assertIn("HOW I ANSWER", body)
        self.assertIn("trimmed to {}".format(ta.WORKING), body)

    def test_fit_keeps_recent_talk(self):
        sys = "IDENTITY. " + ("dump " * 1500) + " HOW I ANSWER: be brief."
        msgs = [{"role": "system", "content": sys}]
        msgs.append({"role": "user", "content": "body for a day"})
        msgs.append({"role": "assistant", "content": "I would walk."})
        msgs.append({"role": "user", "content": "Carry on from where you stopped, please."})
        fitted, n = ta.fit_messages(msgs, reserve=ta.RESERVE_MIN)
        self.assertLessEqual(n + ta.RESERVE_MIN, ta.WORKING + 120)
        roles = [m["role"] for m in fitted]
        self.assertIn("user", roles)
        joined = " ".join(m["content"] for m in fitted[1:])
        self.assertIn("Carry on", joined)

    def test_llm_and_brain_know_the_budget(self):
        with open(os.path.join(_ROOT, "llm.py"), encoding="utf-8") as fh:
            llm = fh.read()
        self.assertIn("token_account", llm)
        self.assertIn("cap_output", llm)
        self.assertIn("speak-now pass", llm)
        self.assertIn("_looks_json_job", llm)
        self.assertIn('_ptype in ("architect", "generic")', llm)
        self.assertIn("_sentences_from_thought", llm)
        self.assertIn("spoke last finished thought", llm)
        with open(os.path.join(_ROOT, "brain.py"), encoding="utf-8") as fh:
            brain = fh.read()
        self.assertIn("take_breath", brain)
        self.assertIn("_after_breath", brain)
        self.assertIn("clip_with_remainder", brain)
        self.assertNotIn("This spoken turn: at most two short sentences", brain)
        self.assertIn(str(ta.WORKING), ta.NOTICE)
        # And she is actually TOLD, in the prompt she answers from.
        # NOTICE stated a budget for months while being imported by
        # nothing, so the string existing is not evidence she knows it.
        self.assertIn("_budget_line", brain)
        self.assertIn("MY LIMITS", brain)
        self.assertIn("{_budget_line}", brain)
        self.assertIn("640 characters", ta.call_notice(160))
        with open(os.path.join(_ROOT, "config.py"), encoding="utf-8") as fh:
            cfg = fh.read()
        # 512 was the per-model default for an earlier served model.
        # Jasper re-tuned it to 2048/8192 for ministral-3-3b on
        # 2026-08-31 after a measured A/B (config.py:95-113), so the
        # literal rotted. These budgets are per-model by design; what
        # must never drift is that BOTH stay env-overridable knobs with
        # concrete numeric defaults, and that the output cap leaves room
        # to answer inside the working context -- the exact failure the
        # old 2048/512 pair caused (her prompt alone measured ~2391
        # tokens, so the budget sat below it and she replied empty).
        self.assertRegex(cfg, r'ASTRA_MAX_TOKENS",\s*"\d+"')
        self.assertRegex(cfg, r'ASTRA_WORKING_CONTEXT",\s*"\d+"')
        self.assertIn("working_context", cfg)
        from config import CONFIG
        self.assertGreater(CONFIG.llm.max_tokens, 0)
        self.assertLess(CONFIG.llm.max_tokens, CONFIG.llm.working_context)

    def test_lookup_str_caps_at_800(self):
        from lookup import Result
        r = Result("HIT", "book=body", "x" * 2000)
        s = str(r)
        self.assertLessEqual(len(s), 830)
        self.assertIn("[summary truncated]", s)

    def test_lookup_has_body_book(self):
        from lookup import BOOKS, parse
        self.assertIn("body", BOOKS)
        p, err = parse("book=body | limit=2")
        self.assertEqual(err, "")
        self.assertEqual(p["book"], "body")

    def test_breakdown_counts_named_parts(self):
        s = ta.format_breakdown({"identity": "abcd", "dump": "x" * 30})
        self.assertIn("identity=", s)
        self.assertIn("dump=", s)
        self.assertIn("sum=", s)

    def test_synthesis_does_not_dump_books(self):
        with open(os.path.join(_ROOT, "brain.py"), encoding="utf-8") as fh:
            brain = fh.read()
        self.assertIn("CALL look_up", brain)
        self.assertIn("book=body", brain)
        self.assertNotIn("=== MY BODY (measured, right now) ===", brain)
        self.assertNotIn("=== WATCHING WITH JASPER (one sitting) ===", brain)
        self.assertNotIn("=== MY MEMORY ===", brain)
        self.assertIn("WATCH HIT IS A FACT", brain)
        self.assertIn("Answer from SOUNDTRACK", brain)
        with open(os.path.join(_ROOT, "lookup.py"), encoding="utf-8") as fh:
            lk = fh.read()
        self.assertIn('"body"', lk)
        self.assertIn("def _book_body", lk)
        self.assertIn("[summary truncated]", lk)
        with open(os.path.join(_ROOT, "calling.py"), encoding="utf-8") as fh:
            cl = fh.read()
        self.assertIn('f"  {name}({args}) -- {t.what}"', cl)


if __name__ == "__main__":
    unittest.main()
