"""Vision payloads are small. A 1080p JPEG must not go to the VL whole."""
from __future__ import annotations

import os
import sys
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)


class CheapVision(unittest.TestCase):
    def test_shrink_cuts_a_large_frame(self):
        import base64
        import io
        from PIL import Image
        import llm as L
        im = Image.new("RGB", (1920, 1080), (40, 80, 40))
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=95)
        raw = base64.b64encode(buf.getvalue()).decode("ascii")
        small = L._shrink_vision_jpeg(raw, max_edge=384, quality=65)
        out = Image.open(io.BytesIO(base64.b64decode(small)))
        self.assertLessEqual(max(out.size), 384)
        self.assertLess(len(small), len(raw))

    def test_vision_does_not_use_text_max_tokens(self):
        with open(os.path.join(_ROOT, "llm.py"), encoding="utf-8") as fh:
            src = fh.read()
        # the vision create must cap, not use cfg.llm.max_tokens
        vis = src.split("def vision")[1].split("def _stream_chat")[0]
        self.assertIn("_cap", vis)
        self.assertNotIn("max_tokens=self.cfg.llm.max_tokens", vis)
        self.assertIn("retry at 1024 tokens", vis)


if __name__ == "__main__":
    unittest.main()
