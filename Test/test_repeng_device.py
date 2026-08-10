"""test_repeng_device.py -- ASTRA_REPENG_DEVICE lets the 1.5B steerer be pinned
off the GPU so the 4-bit local architect keeps its VRAM on an 8GB laptop (P5.5)."""
from __future__ import annotations
import os
import unittest
from direct_model import _resolve_repeng_device as r


class RepengDevice(unittest.TestCase):
    def setUp(self):
        self._saved = {
            k: os.environ.get(k)
            for k in ("ASTRA_ARCHITECT_LOCAL", "ASTRA_LLM_LOCAL_ONLY", "ASTRA_REPENG_DEVICE")
        }
        os.environ.pop("ASTRA_ARCHITECT_LOCAL", None)
        os.environ.pop("ASTRA_LLM_LOCAL_ONLY", None)

    def tearDown(self):
        for k, v in self._saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def test_cpu_override_pins_cpu_even_with_gpu(self):
        self.assertEqual(r("cpu", True), "cpu")
        self.assertEqual(r("CPU", True), "cpu")

    def test_cuda_override_uses_gpu_when_present(self):
        self.assertEqual(r("cuda", True), "cuda")

    def test_cuda_override_falls_back_when_no_gpu(self):
        self.assertEqual(r("cuda", False), "cpu")

    def test_auto_no_local_arch_uses_gpu(self):
        # no local architect env -> auto may use cuda
        self.assertEqual(r("auto", True), "cuda")
        self.assertEqual(r("auto", False), "cpu")

    def test_auto_local_architect_pins_cpu(self):
        os.environ["ASTRA_ARCHITECT_LOCAL"] = "1"
        # mem_get_info may return high free if no models loaded; force by
        # also setting LOCAL_ONLY and monkeypatch if needed.
        # If free VRAM is high in this test machine, auto can still return cuda.
        # Pin expectation: when mem_get_info fails OR free low -> cpu.
        # Safest unit check: with LOCAL set, mock free low via patch.
        import direct_model as dm
        real_resolve = dm._resolve_repeng_device

        class _FakeTorch:
            class cuda:
                @staticmethod
                def mem_get_info():
                    return (1.0e9, 8.0e9)  # 1G free < 3.5G

        import sys
        sys.modules.setdefault("torch", _FakeTorch())
        # re-import path uses import torch inside function - inject
        import types
        fake = types.ModuleType("torch")
        class _Cuda:
            @staticmethod
            def mem_get_info():
                return (1.0e9, 8.0e9)
        fake.cuda = _Cuda()
        old = sys.modules.get("torch")
        sys.modules["torch"] = fake
        try:
            self.assertEqual(r("auto", True), "cpu")
        finally:
            if old is None:
                sys.modules.pop("torch", None)
            else:
                sys.modules["torch"] = old

    def test_blank_or_garbage_is_auto(self):
        self.assertEqual(r("", True), "cuda")
        self.assertEqual(r("  ", False), "cpu")
        self.assertEqual(r("nonsense", True), "cuda")


if __name__ == "__main__":
    unittest.main()
