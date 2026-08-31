"""Glute motion: gravity + hip extension. Shape is not rewritten. Stride is not retuned."""
from __future__ import annotations

import os
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class GluteGait(unittest.TestCase):
    def test_pose_glutes_is_rotation_not_sculpt(self):
        with open(os.path.join(_ROOT, "static", "js", "astra_glutes.mjs"),
                  encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn("export function poseGlutes", src)
        self.assertIn("GLUTE_MOTION", src)
        self.assertIn("gravity", src)
        self.assertIn("extend", src)
        self.assertIn("flexSag", src)
        self.assertIn("press", src)
        self.assertIn("omega", src)
        self.assertIn("zeta", src)
        self.assertIn("_gluteRest", src)
        self.assertIn("SEATED_JIGGLE", src)
        self.assertIn("grounded", src)
        self.assertIn("bone.position.copy(rest)", src)
        self.assertNotIn("bone.position.copy(rest).add(off)", src)
        self.assertIn("bindCoverToOccupant", src)
        self.assertIn("encloseCover", src)
        self.assertIn("isCoverMat", src)
        self.assertIn("markMatVerts", src)
        self.assertIn("MAX_STEP", src)
        self.assertIn("dilate", src)
        self.assertNotIn("needX = bodyAx", src)
        pose = src.split("export function poseGlutes")[1].split(
            "export function")[0]
        self.assertNotIn("sculptSeat", pose)
        self.assertNotIn("setGluteVolume", pose)
        self.assertNotIn("bone.scale", pose)

    def test_gait_calls_pose_glutes_and_does_not_touch_stride(self):
        with open(os.path.join(_ROOT, "static", "js", "astra_vrm_gait.mjs"),
                  encoding="utf-8") as fh:
            gait = fh.read()
        self.assertIn("poseGlutes", gait)
        fin = gait.split("function finalizeVrmFrame")[1]
        self.assertIn("poseGlutes(vrm, clamped", fin)
        self.assertLess(fin.find("poseGlutes(vrm"), fin.find("springBoneManager"))
        self.assertLess(fin.find("poseGlutes(vrm"), fin.find("stepSoftTissue"))
        with open(os.path.join(_ROOT, "static", "js", "astra_soft_tissue.mjs"),
                  encoding="utf-8") as fh:
            soft = fh.read()
        self.assertIn('pressedOnlyBy: ["pointer"]', soft)
        self.assertIn('key: "glute-L"', soft)
        self.assertIn("attachFleshColliders", soft)
        self.assertIn("bindCoverToOccupant", soft)
        self.assertIn("encloseCover", soft)
        with open(os.path.join(_ROOT, "static", "js", "astra_vrm_springs.mjs"),
                  encoding="utf-8") as fh:
            springs = fh.read()
        self.assertIn("function attachFleshColliders", springs)
        self.assertIn("astra-collider-occupant", springs)
        self.assertIn("astra-flesh", springs)
        with open(os.path.join(_ROOT, "static", "js", "astra_rig.mjs"),
                  encoding="utf-8") as fh:
            rig = fh.read()
        self.assertIn("stride: 0.62", rig)

    def test_chest_springs_are_bouncier(self):
        with open(os.path.join(_ROOT, "static", "js", "astra_vrm_springs.mjs"),
                  encoding="utf-8") as fh:
            springs = fh.read()
        bust = springs.split("bust: {")[1].split("hair: {")[0]
        self.assertIn("stiff: 0.32", bust)
        self.assertIn("drag: 0.20", bust)
        self.assertIn("grav: 0.24", bust)
        with open(os.path.join(_ROOT, "static", "js", "astra_soft_tissue.mjs"),
                  encoding="utf-8") as fh:
            soft = fh.read()
        self.assertIn("springVisualDeflect: 0.55", soft)


if __name__ == "__main__":
    unittest.main()
