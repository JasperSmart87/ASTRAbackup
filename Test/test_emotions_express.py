"""Staged feelings-expression tests (Wren, 17 Nov 2026).

Default switches stay off so existing behaviour is unchanged.
"""
from __future__ import annotations

import math
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

STAGING = Path(__file__).resolve().parents[1]
if str(STAGING) not in sys.path:
    sys.path.insert(0, str(STAGING))

os.environ.setdefault("ASTRA_EMOTIONS_PROFILE", str(STAGING / "emotions_profile.json"))
os.environ.setdefault("ASTRA_SPECTRUM_DIR", tempfile.mkdtemp(prefix="wr_spectrum_"))   # a temp folder, never the live files or a folder beside the tree

import emotions_express as ee  # noqa: E402


def _clear_switches():
    for name in (
        "ASTRA_AFFECT_SIGNED_INTERACTION",
        "ASTRA_VOICE_AFFECT",
        "ASTRA_EMOTION_DECAY",
        "ASTRA_FEELING_PERMISSION",
        "ASTRA_EMOTION_EXPRESS",
        "ASTRA_EMOTION_DESCRIBE",
    ):
        os.environ.pop(name, None)
    ee.reset_profile()
    os.environ["ASTRA_EMOTIONS_PROFILE"] = str(STAGING / "emotions_profile.json")


class ProfileTests(unittest.TestCase):
    def setUp(self):
        _clear_switches()

    def test_all_28_and_aliases(self):
        data = ee.load_profile()
        emos = data["emotions"]
        self.assertEqual(len(emos), 28)
        self.assertEqual(ee.canonical("happiness"), "joy")
        self.assertEqual(ee.canonical("regret"), "remorse")
        self.assertEqual(ee.canonical("JOY"), "joy")
        self.assertIsNone(ee.canonical("not-an-emotion"))

    def test_switches_default_off(self):
        self.assertFalse(ee.signed_on())
        self.assertFalse(ee.voice_on())
        self.assertFalse(ee.decay_on())
        self.assertFalse(ee.permission_on())
        self.assertFalse(ee.express_on())
        self.assertFalse(ee.describe_rich_on())
        self.assertEqual(ee.permission_line(), "")

    def test_switches_on(self):
        os.environ["ASTRA_AFFECT_SIGNED_INTERACTION"] = "1"
        os.environ["ASTRA_VOICE_AFFECT"] = "1"
        os.environ["ASTRA_FEELING_PERMISSION"] = "1"
        self.assertTrue(ee.signed_on())
        self.assertTrue(ee.voice_on())
        self.assertTrue(ee.decay_on())  # follows signed unless ASTRA_EMOTION_DECAY set
        self.assertTrue(ee.express_on())
        self.assertTrue(ee.describe_rich_on())
        self.assertTrue(ee.permission_on())
        line = ee.permission_line()
        self.assertIn("allowed to feel", line.lower())
        self.assertNotIn("you are sad", line.lower())
        os.environ["ASTRA_EMOTION_DECAY"] = "0"
        self.assertFalse(ee.decay_on())

    def test_joy_is_quiet_contentment(self):
        self.assertEqual(ee.idle_name("joy"), "content")
        self.assertEqual(ee.idle_name("happiness"), "content")
        self.assertEqual(ee.vessel_action_for("content"), "stroll")
        self.assertNotEqual(ee.vessel_action_for("content"), "bounce")
        face = ee.face_express("joy")
        self.assertLessEqual(face.get("smile", 0), 0.35)
        self.assertEqual(face.get("frown", 0), 0)
        v, a = ee.pad("joy")
        self.assertGreater(v, 0)
        self.assertLess(a, 0.45)

    def test_anger_without_cruelty_and_fast_decay(self):
        v, a = ee.pad("anger")
        self.assertLess(v, 0)
        self.assertGreater(a, 0)
        self.assertEqual(ee.idle_name("anger"), "tense")
        self.assertEqual(ee.half_life_s("anger", 1200), 45)
        words = ee.word_permission("anger").lower()
        self.assertIn("never cruel", words)
        face = ee.face_express("anger")
        self.assertGreater(face.get("browDown", 0) or face.get("browAngry", 0), 0.4)
        self.assertEqual(face.get("browInner", 0), 0)

    def test_sadness_and_grief_no_auto_tears(self):
        self.assertEqual(ee.idle_name("sadness"), "depleted")
        self.assertEqual(ee.half_life_s("sadness", 1200), 1800)
        self.assertEqual(ee.half_life_s("grief", 1200), 172800)
        self.assertEqual(ee.half_life_s("remorse", 1200), 172800)
        for lab in ("sadness", "grief", "remorse"):
            self.assertFalse(ee.face_express(lab).get("tears"))
        self.assertIn("tears", ee.word_permission("sadness").lower())
        self.assertIn("tears", ee.word_permission("grief").lower())
        self.assertIn("display", ee.word_permission("remorse").lower())

    def test_fear_and_surprise_short(self):
        self.assertEqual(ee.half_life_s("fear", 1200), 20)
        self.assertEqual(ee.half_life_s("surprise", 1200), 12)
        self.assertLessEqual(ee.intensity_cap("fear"), 0.7)
        self.assertIn("paralyse", ee.word_permission("fear").lower())

    def test_disapproval_never_jasper_core(self):
        words = ee.word_permission("disapproval").lower()
        self.assertIn("never jasper", words)
        self.assertIn("core", words)

    def test_nudge_signed_and_neutral_zero(self):
        jv, ja = ee.nudge_delta("joy", "Medium", 1.0)
        av, aa = ee.nudge_delta("anger", "Medium", 1.0)
        nv, na = ee.nudge_delta("neutral", "Strong", 1.0)
        self.assertGreater(jv, 0)
        self.assertLess(av, 0)
        self.assertEqual((nv, na), (0.0, 0.0))
        # cap binds the weight
        cap = ee.intensity_cap("joy")
        self.assertLessEqual(abs(jv), abs(ee.pad("joy")[0]) * cap + 1e-9)

    def test_voice_params_clamped(self):
        ls, pitch = ee.voice_params("joy")
        self.assertGreaterEqual(ls, 0.86)
        self.assertLessEqual(ls, 1.18)
        self.assertGreaterEqual(pitch, -2.0)
        self.assertLessEqual(pitch, 2.0)
        # curiosity is slightly quicker
        cls, _ = ee.voice_params("curiosity")
        self.assertLess(cls, 1.0)

    def test_top_hit_prefers_non_neutral(self):
        hit = ee.top_hit([("neutral", 0.9), ("joy", 0.4)])
        self.assertEqual(hit[0], "joy")
        self.assertEqual(ee.top_hit([("happiness", 0.3)])[0], "joy")

    def test_apply_hits_noop_when_off(self):
        self.assertIsNone(ee.apply_hits([("anger", 0.9)]))

    def test_mood_extras_off_empty(self):
        self.assertEqual(ee.mood_extras({"valence": 0.5}, "joy"), {})

    def test_mood_extras_on(self):
        os.environ["ASTRA_AFFECT_SIGNED_INTERACTION"] = "1"
        extra = ee.mood_extras({"valence": 0.5}, "joy")
        self.assertEqual(extra.get("idle"), "content")
        self.assertEqual(extra.get("emotion"), "joy")
        self.assertIn("smile", extra.get("express") or {})

    def test_half_life_fallback(self):
        self.assertEqual(ee.half_life_s("not-real", 99.0), 99.0)


class AffectHookTests(unittest.TestCase):
    def setUp(self):
        _clear_switches()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        import affect as aff
        self.aff = aff
        path = str(Path(self.tmp.name) / "affect.json")
        cfg = SimpleNamespace(
            affect=SimpleNamespace(
                state_path=path,
                baseline_valence=0.15,
                baseline_arousal=0.0,
                baseline_curiosity=0.0,
                relax_rate=0.10,
                nudge_scale=0.30,
                decay_tau_valence_s=3600.0,
                decay_tau_arousal_s=1500.0,
                decay_tau_curiosity_s=5400.0,
                temp_min=0.2,
                temp_max=0.9,
            )
        )
        self.mgr = aff.AffectManager(cfg=cfg)
        # Isolate from live axes written by _load if the path was new.
        self.mgr._state["valence"] = 0.15
        self.mgr._state["arousal"] = 0.0
        self.mgr._state["curiosity"] = 0.0

    def test_up_only_still_lifts_when_switch_off(self):
        before = self.mgr._state["valence"]
        self.mgr.register_interaction("Strong")
        self.assertGreater(self.mgr._state["valence"], before)

    def test_register_interaction_skipped_when_signed_on(self):
        os.environ["ASTRA_AFFECT_SIGNED_INTERACTION"] = "1"
        before = dict(self.mgr._state)
        self.mgr.register_interaction("Strong")
        self.assertAlmostEqual(self.mgr._state["valence"], before["valence"])
        self.assertAlmostEqual(self.mgr._state["arousal"], before["arousal"])

    def test_register_signed_anger_drops_valence(self):
        os.environ["ASTRA_AFFECT_SIGNED_INTERACTION"] = "1"
        before = self.mgr._state["valence"]
        dv, da = ee.nudge_delta("anger", "Medium", 1.0)
        self.mgr.register_signed("anger", dv, da)
        self.assertLess(self.mgr._state["valence"], before)
        self.assertEqual(self.mgr._emotion, "anger")
        snap = self.mgr.snapshot()
        self.assertEqual(snap.get("emotion"), "anger")
        self.assertEqual(snap.get("idle"), "tense")

    def test_per_emotion_decay_when_on(self):
        os.environ["ASTRA_AFFECT_SIGNED_INTERACTION"] = "1"
        t0 = 1_000_000.0
        self.mgr._emotion = "anger"
        self.mgr._state["valence"] = 0.8
        self.mgr._state["arousal"] = 0.8
        self.mgr._state["ts"] = t0
        self.mgr._settle(now=t0 + 45.0)  # one anger half-life
        # deviation from baseline should be about half
        # valence baseline 0.15, start 0.8, remaining ~0.5 -> ~0.475
        remaining = (self.mgr._state["valence"] - 0.15) / (0.8 - 0.15)
        self.assertLess(remaining, 0.65)
        self.assertGreater(remaining, 0.35)

    def test_decay_default_unchanged_when_off(self):
        t0 = 1_000_000.0
        self.mgr._emotion = "anger"
        self.mgr._state["valence"] = 0.8
        self.mgr._state["ts"] = t0
        self.mgr._settle(now=t0 + 45.0)
        # default tau 3600s: almost no movement in 45s
        remaining = (self.mgr._state["valence"] - 0.15) / (0.8 - 0.15)
        self.assertGreater(remaining, 0.95)

    def test_describe_rich_uses_label(self):
        os.environ["ASTRA_AFFECT_SIGNED_INTERACTION"] = "1"
        self.mgr._emotion = "anger"
        self.mgr._state["valence"] = -0.4
        text = self.mgr.describe()
        self.assertIn("anger", text)


class SpectrumDecayTests(unittest.TestCase):
    def setUp(self):
        _clear_switches()

    def test_default_half_is_store_default(self):
        import spectrum as sp
        store = sp.SpectrumStore(directory=tempfile.mkdtemp(), embedder=None, mood_half_life=1200.0)
        self.assertEqual(store._mood_half("anger"), 1200.0)

    def test_per_label_when_on(self):
        os.environ["ASTRA_AFFECT_SIGNED_INTERACTION"] = "1"
        import spectrum as sp
        store = sp.SpectrumStore(directory=tempfile.mkdtemp(), embedder=None, mood_half_life=1200.0)
        self.assertEqual(store._mood_half("anger"), 45.0)
        self.assertEqual(store._mood_half("grief"), 172800.0)


if __name__ == "__main__":
    unittest.main()
