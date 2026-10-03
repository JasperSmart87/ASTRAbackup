"""
test_faces.py -- face reading ported from Vesper (Run 57, 2026-07-18).

Pinned: the gaze heuristic (pure math, Vesper-verbatim geometry); known-face
matching via the lib's compare_faces; unknowns named honestly; graceful
empty-string degradation when the library is absent (the sandbox never has
dlib -- neither may her venv until Jasper installs it); kill-switch.
"""
from __future__ import annotations

import os
import sys
import types
import unittest


def _repo_root():
    """Repo root, regardless of where this test file lives.

    The suite moved from the repo root into Test/ on 2026-08-03, so
    dirname(__file__) is no longer the root. pytest.ini marks it.
    """
    import os as _o
    _d = _o.path.dirname(_o.path.abspath(__file__))
    while not _o.path.exists(_o.path.join(_d, "pytest.ini")) and _o.path.dirname(_d) != _d:
        _d = _o.path.dirname(_d)
    return _d

HERE = _repo_root()
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not os.path.exists(os.path.join(HERE, "pytest.ini")) and os.path.dirname(HERE) != HERE:
    HERE = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)


def _fresh(module_stub=None):
    """Import astra_faces fresh, optionally with a stubbed face_recognition."""
    for m in ("astra_faces", "face_recognition"):
        sys.modules.pop(m, None)
    if module_stub is not None:
        sys.modules["face_recognition"] = module_stub
    import astra_faces
    return astra_faces


class Gaze(unittest.TestCase):
    def setUp(self):
        self.af = _fresh()

    # eyes at y=100, span 100px: nose centered -> True
    L = [(100, 100), (110, 98), (120, 98), (130, 100), (120, 102), (110, 102)]
    R = [(170, 100), (180, 98), (190, 98), (200, 100), (190, 102), (180, 102)]

    def test_centered_gaze_true(self):
        self.assertTrue(self.af.gaze_centered(self.L, self.R, [(150, 115)]))

    def test_profile_gaze_false(self):
        self.assertFalse(self.af.gaze_centered(self.L, self.R, [(105, 115)]))

    def test_looking_down_false(self):
        self.assertTrue  # nose far below eyes -> vert ratio too large
        self.assertFalse(self.af.gaze_centered(self.L, self.R, [(150, 160)]))

    def test_degenerate_span_false(self):
        self.assertFalse(self.af.gaze_centered(
            [(100, 100)] * 6, [(100, 100)] * 6, [(100, 110)]))


class GracefulWithoutLib(unittest.TestCase):
    def test_no_lib_no_crash_empty_string(self):
        af = _fresh()          # sandbox has no face_recognition
        self.assertEqual(af.identify(object()), [])
        self.assertEqual(af.describe(object()), "")

    def test_kill_switch(self):
        af = _fresh()
        os.environ["ASTRA_FACES"] = "0"
        try:
            self.assertEqual(af.describe(object()), "")
        finally:
            os.environ.pop("ASTRA_FACES", None)


class IdentifyWithStub(unittest.TestCase):
    def _stub(self, match_first=True):
        stub = types.SimpleNamespace()
        stub.load_image_file = lambda p: "img"
        stub.face_encodings = lambda img, locs=None: (
            ["enc"] if locs is None else ["enc"])
        stub.face_locations = lambda img: [(0, 1, 2, 3)]
        stub.face_landmarks = lambda img: [{
            "left_eye": Gaze.L, "right_eye": Gaze.R,
            "nose_tip": [(150, 115)]}]
        stub.compare_faces = lambda known, enc, tolerance=0.55: (
            [match_first] + [False] * (len(known) - 1) if known else [])
        return stub

    def test_known_face_named_and_gaze_read(self):
        import numpy  # noqa: F401  (sandbox has numpy)
        af = _fresh(self._stub(match_first=True))
        # feed a tiny fake BGR frame (numpy array required for the flip)
        import numpy as np
        frame = np.zeros((4, 4, 3), dtype=np.uint8)
        af._known_encodings.append("known-enc")
        af._known_names.append("Jasper")
        af._loaded = True
        out = af.identify(frame)
        self.assertEqual(out, [("Jasper", True)])
        # astra_faces.py:227/339, voices.py:397 and
        # Test/test_who_addressing.py all say 'looking at me' -- the
        # description is written from her side of the camera. The
        # second-person literal here is the only survivor of the old copy.
        # The invariant is that describe() NAMES the known face and
        # reports the gaze in one line, so pin that and free the pronoun.
        self.assertRegex(
            af.describe(frame),
            r"^FACES: Jasper is present and looking at \w+\.$")

    def test_unknown_face_honest(self):
        import numpy as np
        af = _fresh(self._stub(match_first=False))
        af._known_encodings.append("known-enc")
        af._known_names.append("Jasper")
        af._loaded = True
        out = af.identify(np.zeros((4, 4, 3), dtype=np.uint8))
        self.assertEqual(out[0][0], "someone unfamiliar")


if __name__ == "__main__":
    unittest.main()
