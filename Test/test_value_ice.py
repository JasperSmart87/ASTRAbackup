"""
test_value_ice.py — the value-ice cooldown (2026-07-13, Jasper's "ice, don't kill").

When a research theme is abandoned, its emergent value can be benched for a spell so
newer, quieter values get room to steer project synthesis. This is REST, not removal:
the value is parked in the archive fully intact, refuses to re-emerge while iced, and
returns at FULL strength when the spell ends (it was resting, not failing). Because ice
is rest and never removal, even a CORE value can be benched for a spell -- it thaws back
at full strength AND still CORE. (Gated at the call site by ASTRA_VALUE_ICE.)
"""
from __future__ import annotations

import os
import tempfile
import unittest

from values import ValueEmergenceEngine


def _mk(td, **kw):
    return ValueEmergenceEngine(state_path=os.path.join(td, "v.json"), **kw)


class ValueIce(unittest.TestCase):
    def test_benched_value_keeps_full_strength_and_will_not_reemerge_while_iced(self):
        with tempfile.TemporaryDirectory() as td:
            e = _mk(td, ice_cycles=12)
            # build a strong value on a theme
            for _ in range(8):
                e.reinforce("metaphorical language in mathematics education", 1.0)
            key = "metaphorical language in mathematics"  # _key_of keeps first 6 tokens
            benched = e.ice("metaphorical language in mathematics education")
            self.assertIsNotNone(benched)
            # parked in archive at its FULL strength (no dissolution penalty)
            self.assertIn(benched.key, e._archived)
            self.assertGreater(e._archived[benched.key].strength, 1.0)
            self.assertNotIn(benched.key, e._values)
            # while iced, a rewarded cycle on the same theme must NOT resurrect it
            e.reinforce("metaphorical language in mathematics education", 1.0)
            self.assertNotIn(benched.key, e._values,
                             "iced value re-emerged — the cooldown failed")

    def test_thaws_after_spell_and_returns_at_full_strength(self):
        with tempfile.TemporaryDirectory() as td:
            e = _mk(td, ice_cycles=3)
            for _ in range(8):
                e.reinforce("semantic entropy in neural networks", 1.0)
            benched = e.ice("semantic entropy in neural networks")
            full = e._archived[benched.key].strength
            # 3 cycles pass
            for _ in range(3):
                e.tick_ice()
            self.assertNotIn(benched.key, e._iced)
            # now a rewarded cycle re-emerges it — at full strength, no halving
            e.reinforce("semantic entropy in neural networks", 0.6)
            self.assertIn(benched.key, e._values)
            self.assertGreaterEqual(e._values[benched.key].strength, full,
                                    "thawed value should return at full strength")

    def test_core_value_can_be_rested_and_thaws_back_core(self):
        # Was "never benched"; flipped 2026-07-14 once we saw the real attractor was a
        # CORE value. Ice is non-destructive rest, so CORE may be benched for a spell and
        # MUST return intact and still CORE -- rest, not a demotion.
        with tempfile.TemporaryDirectory() as td:
            e = _mk(td, ice_cycles=2)
            v = e.reinforce("care for jasper", 1.0)
            v.promoted_core = True
            e._values[v.key].promoted_core = True
            benched = e.ice("care for jasper")
            self.assertIsNotNone(benched, "a CORE value should now be rest-able")
            self.assertNotIn(v.key, e._values, "iced CORE value leaves the active set")
            self.assertIn(v.key, e._iced)
            self.assertTrue(e._archived[v.key].promoted_core,
                            "CORE flag must ride along in the archive")
            # thaw after the spell, then a rewarded cycle re-emerges it -- still CORE
            for _ in range(2):
                e.tick_ice()
            e.reinforce("care for jasper", 0.6)
            self.assertIn(v.key, e._values)
            self.assertTrue(e._values[v.key].promoted_core,
                            "a rested CORE value must thaw back as CORE, not demoted")

    def test_ice_survives_reload_and_is_human_readable_json(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "v.json")
            e = ValueEmergenceEngine(state_path=path, ice_cycles=5)
            for _ in range(4):
                e.reinforce("topological data analysis of embeddings", 1.0)
            b = e.ice("topological data analysis of embeddings")
            # reload from disk: the ice state persists
            e2 = ValueEmergenceEngine(state_path=path)
            self.assertIn(b.key, e2._iced)
            import json
            with open(path, encoding="utf-8") as f:
                blob = json.load(f)
            self.assertIn("iced", blob)  # inspectable + editable by a human

    def test_tick_is_cheap_noop_when_nothing_iced(self):
        with tempfile.TemporaryDirectory() as td:
            e = _mk(td)
            e.tick_ice()  # must not raise
            self.assertEqual(e._iced, {})


if __name__ == "__main__":
    unittest.main()
