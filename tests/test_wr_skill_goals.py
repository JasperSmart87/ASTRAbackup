"""Offline tests for self-chosen practice goals and the ability split. No Astra start."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import skill_goals as sg  # noqa: E402
import abilities as ab  # noqa: E402


class GoalSwitchTests(unittest.TestCase):
    def test_default_on(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("ASTRA_SKILL_GOALS", None)
            self.assertTrue(sg.on())

    def test_zero_disables(self):
        with mock.patch.dict(os.environ, {"ASTRA_SKILL_GOALS": "0"}):
            self.assertFalse(sg.on())
            self.assertEqual(sg.handle("set | try this"), "Practice goals are off right now.")


class GoalBookTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "skill_goals.json"
        self.patchers = [
            mock.patch.object(sg, "PATH", str(self.path)),
            mock.patch.object(sg, "_note", lambda _what: None),
            mock.patch.dict(os.environ, {"ASTRA_SKILL_GOALS": "1"}),
        ]
        for p in self.patchers:
            p.start()

    def tearDown(self):
        for p in self.patchers:
            p.stop()
        self.tmp.cleanup()

    def test_set_list_change_drop(self):
        out = sg.handle("set | get better at soft washes")
        self.assertIn("soft washes", out)
        self.assertIn("#1", out)
        self.assertIn("Nothing will nudge", out)
        listed = sg.handle("list")
        self.assertIn("soft washes", listed)
        changed = sg.handle("change | 1 | try the image generator for night skies")
        self.assertIn("night skies", changed)
        self.assertNotIn("nudge me about it.", changed.lower() + "x")  # change reply has no requirement to nudge
        dropped = sg.handle("drop | 1")
        self.assertIn("dropped", dropped.lower())
        self.assertIn("no practice goal", sg.handle("list").lower())

    def test_bare_words_set_a_goal(self):
        out = sg.handle("explore moonlit landscapes with the image generator")
        self.assertIn("moonlit landscapes", out)
        self.assertEqual(len(sg.list_goals()), 1)

    def test_no_default_goal(self):
        self.assertEqual(sg.list_goals(), [])
        self.assertIn("no practice goal", sg.handle("list").lower())

    def test_drop_the_only_goal_without_id(self):
        sg.handle("set | a quiet goal")
        out = sg.handle("drop")
        self.assertIn("dropped", out.lower())
        self.assertEqual(sg.list_goals(), [])

    def test_json_roundtrip(self):
        sg.handle("set | keep the two skills distinct in practice")
        data = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(data["goals"][0]["text"], "keep the two skills distinct in practice")
        self.assertFalse(data["goals"][0]["dropped"])

    def test_not_project_goal_verb(self):
        # Documentation / command name must not be the existing project GOAL mode.
        src = (ROOT / "skill_goals.py").read_text(encoding="utf-8")
        self.assertIn("not project GOAL mode", src)
        brain = (ROOT / "brain.py").read_text(encoding="utf-8")
        self.assertIn("SKILL_GOAL", brain)
        self.assertNotRegex(brain, r"\[\[GOAL: set \|")

    def test_no_nudge_hooks(self):
        src = (ROOT / "skill_goals.py").read_text(encoding="utf-8")
        self.assertNotIn("remind(", src)
        self.assertNotIn("drive(", src)
        abilities = (ROOT / "abilities.py").read_text(encoding="utf-8")
        self.assertNotIn("skill_goals.list_goals", abilities)
        self.assertNotIn("My practice goals", abilities)


class AbilitySplitTests(unittest.TestCase):
    def test_split_lines_distinct(self):
        self.assertIn("Brush canvas:", ab._brush_canvas()["line"])
        self.assertIn("not the image generator", ab._brush_canvas()["line"])
        self.assertIn("Image generator:", ab._image_generator()["line"])
        self.assertIn("not painting", ab._image_generator()["line"])
        self.assertNotEqual(ab._brush_canvas()["line"], ab._image_generator()["line"])

    def test_split_switch_controls_probes(self):
        with mock.patch.dict(os.environ, {"ASTRA_ABILITY_SPLIT": "1"}):
            names = [n for n, _ in ab.probe_list()]
        with mock.patch.dict(os.environ, {"ASTRA_ABILITY_SPLIT": "0"}):
            off = [n for n, _ in ab.probe_list()]
        self.assertIn("brush_canvas", names)
        self.assertIn("image_generator", names)
        self.assertNotIn("brush_canvas", off)
        self.assertNotIn("image_generator", off)


if __name__ == "__main__":
    unittest.main()
