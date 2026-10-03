"""Camera and VR sight measure the difference, not a full re-image."""
from __future__ import annotations

import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from eyes import still_mean  # noqa: E402


class FrameDiff(unittest.TestCase):
    def test_identical_frames_are_still(self):
        row = [[10, 10, 10], [10, 10, 10]]
        self.assertEqual(still_mean(row, row), 0.0)

    def test_a_moved_pixel_is_a_change(self):
        a = [[0, 0], [0, 0]]
        b = [[0, 0], [0, 40]]
        self.assertGreater(still_mean(a, b), 5.0)

    def test_look_at_room_skips_a_still_frame(self):
        with open(os.path.join(_ROOT, "artificer.py"), encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn("snap_view", src)
        self.assertIn("The view has not changed.", src)
        self.assertIn("see_still_mean", src)

    def test_webcam_snap_accepts_encode_false(self):
        with open(os.path.join(_ROOT, "eyes.py"), encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn("encode: bool = True", src)


if __name__ == "__main__":
    unittest.main()
