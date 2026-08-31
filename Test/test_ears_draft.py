"""Rolling STT uses a draft that already covers the utterance."""
from __future__ import annotations

import os
import sys
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from ears import draft_covers  # noqa: E402


class DraftCover(unittest.TestCase):
    def test_almost_all_frames_count(self):
        self.assertTrue(draft_covers(85, 100))

    def test_half_is_not_enough(self):
        self.assertFalse(draft_covers(50, 100))

    def test_empty_is_not_a_draft(self):
        self.assertFalse(draft_covers(0, 80))


if __name__ == "__main__":
    unittest.main()
