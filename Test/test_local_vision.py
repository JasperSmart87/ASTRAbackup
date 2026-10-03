"""test_local_vision.py -- P5.6 local eyes (Gemma-3n) routing + GPU-borrow safety.
Torch/transformers/PIL are lazy inside describe(), so these cover the routing/guard
logic that runs WITHOUT a model present (the live generate path is debugged on the
GPU box, same as the architect)."""
from __future__ import annotations

import os
import tempfile
import unittest

import local_vision


class VisionRouting(unittest.TestCase):
    def setUp(self):
        self._saved = {k: os.environ.get(k) for k in
                       ("ASTRA_VISION_LOCAL", "ASTRA_VISION_MODEL_PATH")}
        self.d = tempfile.mkdtemp()

    def tearDown(self):
        for k, v in self._saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def test_disabled_by_default(self):
        os.environ["ASTRA_VISION_LOCAL"] = "0"
        os.environ["ASTRA_VISION_MODEL_PATH"] = self.d
        self.assertFalse(local_vision.vision_local_enabled())
        self.assertFalse(local_vision.should_route_vision_local())

    def test_needs_both_flag_and_path(self):
        os.environ["ASTRA_VISION_LOCAL"] = "1"
        os.environ.pop("ASTRA_VISION_MODEL_PATH", None)
        self.assertFalse(local_vision.should_route_vision_local())   # no path
        os.environ["ASTRA_VISION_MODEL_PATH"] = self.d
        self.assertTrue(local_vision.should_route_vision_local())    # both set

    def test_describe_none_when_disabled(self):
        os.environ["ASTRA_VISION_LOCAL"] = "0"
        os.environ["ASTRA_VISION_MODEL_PATH"] = self.d
        self.assertIsNone(local_vision.describe("what is this?", "Zm9v"))

    def test_describe_none_on_empty_image(self):
        os.environ["ASTRA_VISION_LOCAL"] = "1"
        os.environ["ASTRA_VISION_MODEL_PATH"] = self.d
        self.assertIsNone(local_vision.describe("what is this?", ""))

    def test_top_level_describe_never_raises(self):
        os.environ["ASTRA_VISION_LOCAL"] = "1"
        os.environ["ASTRA_VISION_MODEL_PATH"] = "/no/such/dir/xyz"
        # bad path -> load fails -> None, never raises
        self.assertIsNone(local_vision.describe("q", "Zm9v"))


if __name__ == "__main__":
    unittest.main()
