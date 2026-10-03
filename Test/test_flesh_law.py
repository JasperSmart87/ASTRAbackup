"""Cloth collides with occupying flesh, not the carrier."""
from __future__ import annotations

import os
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class FleshLaw(unittest.TestCase):
    def _read(self, *parts):
        with open(os.path.join(_ROOT, *parts), encoding="utf-8") as fh:
            return fh.read()

    def test_law_is_written(self):
        src = self._read("static", "js", "flesh_law.mjs")
        self.assertIn("Occupied space is every volume", src)
        self.assertIn("sit fold", src)
        self.assertIn("ORIGIN stays put", src)
        self.assertIn("Cover verts that sit in the occupancy", src)
        self.assertIn("smooth field", src.lower())
        self.assertIn("spikes", src.lower())
        self.assertIn("COVER_EXTRA", src)
        self.assertIn("SEATED_JIGGLE", src)
        self.assertIn("OCCUPANTS", src)
        self.assertIn("UpperLeg", src)
        self.assertIn("Glute", src)

    def test_colliders_are_on_flesh_not_only_hips(self):
        springs = self._read("static", "js", "astra_vrm_springs.mjs")
        self.assertIn("function attachFleshColliders", springs)
        self.assertIn("occupantSpec", springs)
        self.assertIn("astra-flesh", springs)
        self.assertIn("capsule", springs)
        self.assertIn("skinBoundRadius", springs)
        self.assertIn("COVER_EXTRA", springs)
        att = springs.split("function attachFleshColliders")[1].split(
            "function attachGluteColliders")[0]
        self.assertNotIn("J_Bip_C_Hips", att)

    def test_frame_order_is_flesh_then_cloth(self):
        gait = self._read("static", "js", "astra_vrm_gait.mjs")
        fin = gait.split("function finalizeVrmFrame")[1]
        self.assertIn("flesh_law", fin)
        self.assertLess(fin.find("poseGlutes(vrm"), fin.find("springBoneManager"))

    def test_stride_untouched(self):
        rig = self._read("static", "js", "astra_rig.mjs")
        self.assertIn("stride: 0.62", rig)


if __name__ == "__main__":
    unittest.main()
