"""
test_torchvision_stub.py -- pins the torchvision stub in direct_model.py
(live 2026-07-09 11:45): transformers' image_utils does a MODULE import
`from torchvision.transforms.functional import pil_to_tensor`; the stub only
registered torchvision / .transforms / .io in sys.modules, so the deeper
import raised ModuleNotFoundError, the Qwen2 arch import died, and Layer 2
RepE steering was lost for the whole session.

Pinned: the known-deep import works; ANY-depth torchvision imports are
fabricated by the meta-path finder; InterpolationMode stays a real enum-like;
dunder attribute access still raises (path machinery depends on it); the
finder never hijacks non-torchvision imports and installs itself only once.
"""
from __future__ import annotations
def _repo_root():
    """Repo root, regardless of where this test file lives (suite moved into
    Test/ on 2026-08-03, so dirname(__file__) is no longer the root)."""
    import os as _o
    _d = _o.path.dirname(_o.path.abspath(__file__))
    while not _o.path.exists(_o.path.join(_d, "pytest.ini")) and _o.path.dirname(_d) != _d:
        _d = _o.path.dirname(_d)
    return _d


import importlib
import os
import sys
import unittest

HERE = _repo_root()
# repo-root walk-up (suite moved into Test/ 2026-08-03)
# Paths below are authored relative to the REPO ROOT, which is where this
# file used to live. pytest.ini marks the root and is absent from Test/.
while not os.path.exists(os.path.join(HERE, "pytest.ini")) and os.path.dirname(HERE) != HERE:
    HERE = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import direct_model  # noqa: E402  (no top-level torch dependency)




class TorchvisionStub(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        direct_model._stub_torchvision()

    def test_the_live_failure_import_works(self):
        from torchvision.transforms.functional import pil_to_tensor  # noqa: F401

    def test_arbitrary_depth_imports_are_fabricated(self):
        import torchvision.ops.boxes  # noqa: F401
        mod = importlib.import_module("torchvision.models.detection.rpn")
        self.assertTrue(mod.__name__.startswith("torchvision."))

    def test_interpolation_mode_is_real_enum_like(self):
        from torchvision.transforms import InterpolationMode
        self.assertEqual(InterpolationMode.BICUBIC, 3)
        self.assertEqual(InterpolationMode.NEAREST_EXACT, 8)

    def test_dunder_access_raises_attribute_error(self):
        import torchvision
        with self.assertRaises(AttributeError):
            getattr(torchvision, "__notreal__")

    def test_finder_does_not_hijack_other_imports(self):
        with self.assertRaises(ModuleNotFoundError):
            importlib.import_module("torchvision_not_this_module_xyz")

    def test_finder_installed_exactly_once(self):
        direct_model._stub_torchvision()  # idempotent second call
        n = sum(1 for f in sys.meta_path if type(f).__name__ == "_TVStubFinder")
        self.assertEqual(n, 1)


if __name__ == "__main__":
    unittest.main()
