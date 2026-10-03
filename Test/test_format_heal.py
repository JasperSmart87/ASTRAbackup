"""
test_format_heal.py -- the whitespace-only format healer (Run 54, 2026-07-18).

Live 08:37-09:00: six identical pre-write refusals of the same flattened
Mandelbrot one-liner. The 7B holds correctly-indented code in its monologue
but flattens it at the FINAL COMMAND boundary; teaching text has not fixed
this across many runs. The healer asks the model to re-emit with whitespace
only, under a HARD INVARIANT: whitespace-stripped content must be IDENTICAL
(so the heal provably cannot alter meaning) and the result must ast-parse.
"""
from __future__ import annotations
def _repo_root():
    """Repo root, regardless of where this test file lives (suite moved into
    Test/ on 2026-08-03, so dirname(__file__) is no longer the root)."""
    import os as _o
    _d = _o.path.dirname(_o.path.abspath(__file__))
    while not _o.path.exists(_o.path.join(_d, "pytest.ini")) and _o.path.dirname(_d) != _d:
        _d = _o.path.dirname(_d)
    return _d


import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

HERE = _repo_root()
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not os.path.exists(os.path.join(HERE, "pytest.ini")) and os.path.dirname(HERE) != HERE:
    HERE = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from dream_exec import ChainExecutorMixin  # noqa: E402



FLAT = ("import numpy as np def double(x): return 2 * x "
        "print(double(21))")
GOOD = ("import numpy as np\n"
        "def double(x):\n"
        "    return 2 * x\n"
        "print(double(21))")


def _mixin(llm_response):
    class _T(ChainExecutorMixin):
        pass
    t = _T.__new__(_T)
    t.brain = SimpleNamespace(llm=MagicMock())
    t.brain.llm.query = MagicMock(return_value=llm_response)
    return t


class FormatHeal(unittest.TestCase):
    def tearDown(self):
        os.environ.pop("ASTRA_FORMAT_HEAL", None)

    def test_whitespace_only_reformat_accepted(self):
        t = _mixin(GOOD)
        self.assertEqual(t._heal_flattened_code(FLAT), GOOD)

    def test_fenced_response_stripped_and_accepted(self):
        t = _mixin("```python\n" + GOOD + "\n```")
        self.assertEqual(t._heal_flattened_code(FLAT), GOOD)

    def test_token_change_rejected(self):
        # model "helpfully" renames -- meaning could change: refuse.
        t = _mixin(GOOD.replace("double", "dbl"))
        self.assertIsNone(t._heal_flattened_code(FLAT))

    def test_added_statement_rejected(self):
        t = _mixin(GOOD + "\nprint('extra')")
        self.assertIsNone(t._heal_flattened_code(FLAT))

    def test_still_invalid_python_rejected(self):
        # whitespace-identical but not parseable (bad indentation)
        bad = GOOD.replace("    return", "return")
        t = _mixin(bad)
        self.assertIsNone(t._heal_flattened_code(FLAT))

    def test_multiline_body_not_touched(self):
        t = _mixin(GOOD)
        self.assertIsNone(t._heal_flattened_code(GOOD))   # already has newlines
        t.brain.llm.query.assert_not_called()

    def test_kill_switch(self):
        os.environ["ASTRA_FORMAT_HEAL"] = "0"
        t = _mixin(GOOD)
        self.assertIsNone(t._heal_flattened_code(FLAT))
        t.brain.llm.query.assert_not_called()

    def test_wired_into_experiment_gate(self):
        src = open(os.path.join(HERE, "dream_exec.py"), encoding="utf-8").read()
        i = src.index("syntax_error = self._experiment_syntax_error(body)")
        block = src[i:i + 800]
        self.assertIn("_heal_flattened_code(body)", block)
        self.assertIn("FORMAT HEALED", block)


FLAT_COMMA = ("import numpy as np, matplotlib.pyplot as plt def double(x): "
              "return 2 * x print(double(21))")
GOOD_SPLIT = ("import numpy as np\n"
              "import matplotlib.pyplot as plt\n"
              "def double(x):\n"
              "    return 2 * x\n"
              "print(double(21))")


class FormatHealV2(unittest.TestCase):
    """Live 15:39+15:40 (2026-07-18): the first two heals were correctly
    rejected -- the formatter model splits comma-imports, which violates the
    strict invariant. V2: WE split comma-imports deterministically (provably
    semantics-preserving) and compare against the normalized base; the model
    only has whitespace left. Plus one retry and divergence logging."""

    def tearDown(self):
        os.environ.pop("ASTRA_FORMAT_HEAL", None)

    def test_comma_import_split_now_heals(self):
        t = _mixin(GOOD_SPLIT)
        self.assertEqual(t._heal_flattened_code(FLAT_COMMA), GOOD_SPLIT)

    def test_model_sees_normalized_base(self):
        t = _mixin(GOOD_SPLIT)
        t._heal_flattened_code(FLAT_COMMA)
        sent = t.brain.llm.query.call_args.kwargs["prompt"]
        self.assertIn("import numpy as np\nimport matplotlib.pyplot as plt", sent)

    def test_retry_second_attempt_accepted(self):
        t = _mixin(None)
        t.brain.llm.query = MagicMock(
            side_effect=[GOOD_SPLIT.replace("double", "dbl"), GOOD_SPLIT])
        self.assertEqual(t._heal_flattened_code(FLAT_COMMA), GOOD_SPLIT)
        self.assertEqual(t.brain.llm.query.call_count, 2)

    def test_all_attempts_bad_rejected(self):
        # Run 56: 2 strict attempts + 1 wide (stage 2) = 3 calls; a value
        # change (21 -> 42) fails BOTH invariants, so the heal is refused.
        t = _mixin(GOOD_SPLIT.replace("21", "42"))
        self.assertIsNone(t._heal_flattened_code(FLAT_COMMA))
        self.assertEqual(t.brain.llm.query.call_count, 3)


class FormatHealStage2(unittest.TestCase):
    """Run 56: wide-channel structure repair when whitespace-only fails.
    Invariant: word-token multiset exactly preserved -- punctuation and
    structure repairable, renames/additions/removals impossible."""

    FLAT_BROKEN = ("import numpy as np def f(x): return np.sqrt(x "
                   "print(f(16))")          # missing ) after x
    FIXED = ("import numpy as np\n"
             "def f(x):\n"
             "    return np.sqrt(x)\n"
             "print(f(16))")

    def _mixin2(self, responses):
        t = _mixin(None)
        t.brain.llm.query = MagicMock(side_effect=responses)
        return t

    def test_punctuation_repair_accepted(self):
        # strict attempts fail (missing paren cannot parse as whitespace-only),
        # stage 2 fixes the paren -- word tokens identical -> accepted.
        t = self._mixin2([self.FLAT_BROKEN, self.FLAT_BROKEN, self.FIXED])
        self.assertEqual(t._heal_flattened_code(self.FLAT_BROKEN), self.FIXED)

    def test_stage2_rename_rejected(self):
        bad = self.FIXED.replace("sqrt", "square_root")
        t = self._mixin2([self.FLAT_BROKEN, self.FLAT_BROKEN, bad])
        self.assertIsNone(t._heal_flattened_code(self.FLAT_BROKEN))

    def test_stage2_added_call_rejected(self):
        bad = self.FIXED + "\nprint(f(25))"
        t = self._mixin2([self.FLAT_BROKEN, self.FLAT_BROKEN, bad])
        self.assertIsNone(t._heal_flattened_code(self.FLAT_BROKEN))


class WideChannel(unittest.TestCase):
    """Run 56 (Jasper: "let the model write in its native register"): when a
    body is flat and unhealable, her own model redrafts the full script in a
    free-form completion. Gates still judge it: ast + undefined-name +
    ghost-import; kill-switch honored; single-line responses refused."""

    SPEC = ("import numpy as np def broken(x return np.mean(x "
            "print(broken([1,2,3]))")
    SCRIPT = ("import numpy as np\n"
              "def broken(x):\n"
              "    return np.mean(x)\n"
              "print(broken([1, 2, 3]))")

    def _t(self, response):
        import tempfile
        t = _mixin(response)
        t._root = tempfile.mkdtemp()
        # real gate methods need a workspace-ish root; both gates are
        # mixin methods and tolerate missing dirs.
        return t

    def tearDown(self):
        os.environ.pop("ASTRA_WIDE_CHANNEL", None)

    def test_clean_redraft_accepted(self):
        t = self._t(self.SCRIPT)
        out = t._wide_channel_draft("probe", self.SPEC)
        self.assertEqual(out, self.SCRIPT)

    def test_undefined_toplevel_name_rejected(self):
        # the Run 36 gate checks TOP-LEVEL loads (function bodies exempt);
        # a module-level call to an undefined helper must refuse the draft.
        bad = self.SCRIPT + "\nresult = fetch_real_data()\nprint(result)"
        t = self._t(bad)
        self.assertIsNone(t._wide_channel_draft("probe", self.SPEC))

    def test_single_line_response_rejected(self):
        t = self._t("import numpy as np; print(np.mean([1]))")
        self.assertIsNone(t._wide_channel_draft("probe", self.SPEC))

    def test_kill_switch(self):
        os.environ["ASTRA_WIDE_CHANNEL"] = "0"
        t = self._t(self.SCRIPT)
        self.assertIsNone(t._wide_channel_draft("probe", self.SPEC))
        t.brain.llm.query.assert_not_called()

    def test_wired_after_healer(self):
        src = open(os.path.join(HERE, "dream_exec.py"), encoding="utf-8").read()
        i = src.index("FORMAT HEALED: flattened")
        block = src[i:i + 900]
        self.assertIn("_wide_channel_draft(name, body)", block)


class ForgeHealLadder(unittest.TestCase):
    """Run 58: FORGE'd .py documents get the same heal->wide-channel ladder
    as EXPERIMENT (source pin -- the wiring lives in the FORGE branch)."""

    def test_forge_branch_calls_heal_then_wide(self):
        src = open(os.path.join(HERE, "dream_exec.py"), encoding="utf-8").read()
        i = src.index('elif verb == "FORGE"')
        # Item-1 placeholder rescue added lines above the heal ladder — need a
        # wider window so force=True is the write_document call, not a comment.
        block = src[i:i + 7000]
        self.assertIn("_forge_norm.endswith(\".py\")", block)
        self.assertIn("_heal_flattened_code(body)", block)
        self.assertIn("_wide_channel_draft(filename, body)", block)
        self.assertIn("_try_forge_placeholder_rescue", block)
        # heal must be attempted BEFORE the doc-path write returns
        # (ignore comments that mention write_document earlier in the branch)
        write_pos = block.index("return self.brain.artificer.write_document")
        self.assertLess(block.index("_heal_flattened_code(body)"), write_pos)
        self.assertIn("force=True", block[write_pos:write_pos + 120])


class PatchAllHeal(unittest.TestCase):
    """Run 68 (Jasper: "sort patch out too"): a whole-file PATCH
    (old_text == ALL) with a flattened .py new_text now gets the same heal
    ladder EXPERIMENT/FORGE bodies get, before it is written. Source-pin the
    wiring in the PATCH branch (heal -> wide-channel, ALL + .py only)."""

    def test_patch_all_branch_wired_to_heal_ladder(self):
        src = open(os.path.join(HERE, "dream_exec.py"), encoding="utf-8").read()
        i = src.index("Run 68")
        block = src[i:i + 2000]
        self.assertIn('parts[1].strip().upper() == "ALL"', block)
        self.assertIn("_norm_pt.endswith(\".py\")", block)
        self.assertIn("_heal_flattened_code(_new_body)", block)
        self.assertIn("_wide_channel_draft(_norm_pt, _new_body)", block)
        # heal must run BEFORE the patch_document write call
        self.assertLess(block.index("_heal_flattened_code(_new_body)"),
                        block.index("patch_document("))


if __name__ == "__main__":
    unittest.main()
