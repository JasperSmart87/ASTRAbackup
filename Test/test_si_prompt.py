"""The SI-cycle prompt: SI-claimed cycles reason in the engineer's room.

Pins the 2026-08-07 reshape (Jasper's directive). The chronic failure it
ends: on self_improve cycles the single research-scientist template pushed
EXPERIMENT in its identity, cheat-sheet, OUTPUT FORMAT and CLAIM FRONTIER
while the arbiter blocked it -- loom logged verb_mismatch:EXPERIMENT->PATCH
for weeks -- and the workspace manifest declared repo files (where every SI
target lives) nonexistent.
"""
from __future__ import annotations

import os
import re
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from dream_prompts import build_si_architect_prompt  # noqa: E402


def _render(**over):
    base = dict(
        ego="I am Astra.",
        last_action_result="GROUND-TRUTH VERDICT: SELF_MOD_STATUS (success)",
        si_task_block="whitelist:\n  coping.py\nCurrent target: coping.py -- exists on disk.",
        meta_cognitive_block="Last 3 self-mods: GOLDEN-1 committed.",
        continuity_block="ACTIVE OBLIGATION: SELF_IMPROVE ...",
        relevant_lessons="- re-READ exact bytes first.",
        history_block="Step 3 ...",
        legal_moves_constraint=">>> HARD CONSTRAINT [mode=self_improve]\n",
    )
    base.update(over)
    return build_si_architect_prompt(**base)


class SiPromptShape(unittest.TestCase):
    def test_parsers_get_the_same_section_keys(self):
        # thought_frame / actor / critic parse these six keys; the SI room
        # must speak the exact same scaffold as the science room.
        p = _render()
        for key in ("OBSERVATION:", "HYPOTHESIS:", "BLOCKER:",
                    "CANDIDATE ACTIONS:", "EXPECTED OUTCOME:",
                    "FINAL COMMAND:"):
            self.assertIn(key, p)

    def test_no_science_pushes(self):
        # Mentions that DEMOTE science ("the fractals can wait") are the
        # point; pushes toward it must be gone.
        p = _render()
        for push in ("falsifying EXPERIMENT", "CLAIM FRONTIER", "Betti",
                     "box_count_dimension", "prefer a frontier"):
            self.assertNotIn(push, p)
        self.assertIn("Do not output EXPERIMENT.", p)
        self.assertIn("fractals can wait", p)

    def test_engineer_identity_and_arc_grammar(self):
        p = _render()
        # her prompts speak in HER person (955e104 family)
        self.assertIn("engineer of my own mind", p)
        self.assertIn("SELF_IMPROVE: --post", p)
        self.assertIn("PATCH: <same_file>", p)
        self.assertIn("--rollback", p)

    def test_caps_fire_with_markers(self):
        p = _render(ego="x" * 9000)
        self.assertIn("[... ego truncated ...]", p)
        self.assertLess(len(p), 20000)

    def test_legal_moves_slot_is_uncapped_passthrough(self):
        marker = ">>> HARD CONSTRAINT [unique-pin-9137]"
        self.assertIn(marker, _render(legal_moves_constraint=marker + "\n"))


class SiBranchWiring(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src = open(os.path.join(_ROOT, "dream.py"), encoding="utf-8").read()

    def test_branch_regex_matches_only_the_si_head(self):
        # Same regex the branch uses; the arbiter's self_improve head must
        # match, science modes and free must not.
        rx = re.compile(r"ACTIVE OBLIGATION:\s*SELF_IMPROVE", re.IGNORECASE)
        self.assertTrue(rx.search(
            "ACTIVE OBLIGATION: SELF_IMPROVE — recurring code-level bug"))
        self.assertFalse(rx.search("ACTIVE OBLIGATION: VERIFY claim C12"))
        self.assertFalse(rx.search("No active obligation."))

    def test_dream_branches_at_the_render_call(self):
        self.assertIn("[SI-PROMPT] self_improve cycle", self.src)
        self.assertIn("build_si_architect_prompt(", self.src)
        # the science call survives verbatim, exactly once
        self.assertEqual(self.src.count(
            "Prefer CLAIM FRONTIER falsifying EXPERIMENT over re-derivation."), 1)
        # both rooms carry the composite banner slot (trust + SI + research
        # chain + constraint) -- the chain block joined 2026-08-10
        self.assertEqual(self.src.count(
            "self._si_inflight_banner() + self._research_chain_block() "
            "+ self._preoccupation_block() + _legal_moves_constraint"), 2)

    def test_system_string_matches_the_room(self):
        self.assertIn("engineer repairing my own mind", self.src)
        self.assertIn("careful, curious research scientist", self.src)

    def test_config_flag_defaults_on(self):
        from config import CONFIG
        self.assertTrue(getattr(CONFIG.project, "si_prompt_reshape"))


if __name__ == "__main__":
    unittest.main()
