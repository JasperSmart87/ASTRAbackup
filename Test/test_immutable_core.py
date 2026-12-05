# -*- coding: utf-8 -*-
"""Beyond X4: immutable core, blast radius, autonomy price."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not (ROOT / "pytest.ini").exists() and ROOT != ROOT.parent:
    ROOT = ROOT.parent
TOOLS = ROOT / "tools"
sys.path.insert(0, str(TOOLS))
sys.path.insert(0, str(ROOT))


class ImmutableCore(unittest.TestCase):
    def test_manifest_verifies(self):
        import immutable_check as ic
        rep = ic.verify()
        self.assertTrue(rep["ok"], msg=rep)
        self.assertGreaterEqual(rep["checked"], 5)

    def test_mismatch_halts(self):
        import immutable_check as ic
        data = ic.load_manifest()
        pins = list(data.get("pins") or [])
        self.assertTrue(pins)
        # corrupt one hash in a temp sense via mock
        bad = dict(pins[0])
        bad["sha256"] = "0" * 64
        with mock.patch.object(ic, "load_manifest", return_value={"pins": [bad] + pins[1:]}):
            rep = ic.verify()
            self.assertFalse(rep["ok"])
            ok, why = ic.refuse_pre_if_immutable_broken()
            # refuse uses real verify unless we mock both
        with mock.patch.object(ic, "verify", return_value={"ok": False, "mismatches": [{"file": "x", "why": "sha256 mismatch"}], "missing": [], "checked": 1, "halt": True}):
            ok, why = ic.refuse_pre_if_immutable_broken()
            self.assertFalse(ok)
            self.assertIn("IMMUTABLE_CORE_HALT", why)

    def test_kill_switch(self):
        import os
        import kill_switch as ks
        # Her halt flag is "clear only by human": this test used to call ks.clear() on
        # the real tools/.kill_switch first, deleting a flag she or Jasper had set, and
        # then tripped and cleared it. It works on a flag of its own.
        with tempfile.TemporaryDirectory() as td,                 mock.patch.object(ks, "FLAG_FILE", Path(td) / ".kill_switch"),                 mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(ks.ENV_KEY, None)
            self.assertFalse(ks.is_tripped())
            ks.trip("test")
            self.assertTrue(ks.is_tripped())
            self.assertTrue((Path(td) / ".kill_switch").is_file())
            ks.clear()
            self.assertFalse(ks.is_tripped())


class BlastAndAutonomy(unittest.TestCase):
    def test_blast_radius_bounded(self):
        import blast_radius as br
        r = br.score("continuity.py")
        self.assertGreaterEqual(r["blast_radius"], 0.0)
        self.assertLessEqual(r["blast_radius"], 1.0)

    def test_autonomy_price_shape(self):
        import autonomy_price as ap
        p = ap.price("honesty.py")
        self.assertIn("autonomy", p)
        self.assertIn("require_contract", p)
        self.assertIn("components", p)


if __name__ == "__main__":
    unittest.main()
