"""Unit tests for the whisper.cpp Vulkan STT backend (no GPU, no mic)."""
from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
# Allow importing the package file when tests are copied next to it or under Test/
for candidate in (HERE, HERE.parent, Path(__file__).resolve().parents[1]):
    if (candidate / "stt_whispercpp.py").exists() and str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

import stt_whispercpp as stt


SAMPLE_VULKANINFO = """
GPU0:
	apiVersion         = 1.4.315
	deviceType         = PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU
	deviceName         = AMD Radeon(TM) Graphics
GPU1:
	apiVersion         = 1.4.359
	deviceType         = PHYSICAL_DEVICE_TYPE_DISCRETE_GPU
	deviceName         = AMD Radeon AI PRO R9700
"""


class DevicePickTests(unittest.TestCase):
    def test_parse_two_amd_devices(self):
        devs = stt.parse_vulkaninfo_devices(SAMPLE_VULKANINFO)
        self.assertEqual([d["index"] for d in devs], [0, 1])
        self.assertTrue(stt.is_integrated(devs[0]))
        self.assertTrue(stt.is_discrete(devs[1]))

    def test_auto_skips_igpu_picks_r9700(self):
        devs = stt.parse_vulkaninfo_devices(SAMPLE_VULKANINFO)
        chosen = stt.pick_stt_device(devs, "auto")
        self.assertEqual(chosen["index"], 1)
        self.assertIn("R9700", chosen["name"])

    def test_explicit_igpu_refused(self):
        devs = stt.parse_vulkaninfo_devices(SAMPLE_VULKANINFO)
        with self.assertRaises(RuntimeError):
            stt.pick_stt_device(devs, "0")

    def test_explicit_device_one(self):
        devs = stt.parse_vulkaninfo_devices(SAMPLE_VULKANINFO)
        chosen = stt.pick_stt_device(devs, "1")
        self.assertEqual(chosen["index"], 1)

    def test_no_discrete_refused(self):
        only_igpu = stt.parse_vulkaninfo_devices(
            "GPU0:\n\tdeviceType = PHYSICAL_DEVICE_TYPE_INTEGRATED_GPU\n\tdeviceName = AMD Radeon(TM) Graphics\n"
        )
        with self.assertRaises(RuntimeError):
            stt.pick_stt_device(only_igpu, "auto")


class ParseInferenceTests(unittest.TestCase):
    def test_verbose_json_roundtrip(self):
        obj = {
            "language": "english",
            "detected_language_probability": 0.99,
            "duration": 3.3,
            "text": " Hey Astra, can you hear me clearly?\n",
            "segments": [{
                "text": " Hey Astra, can you hear me clearly?",
                "start": 0.0,
                "end": 2.7,
                "avg_logprob": -0.1,
                "no_speech_prob": 0.0,
                "words": [
                    {"word": " Hey", "start": 0.23, "end": 0.27, "probability": 0.87},
                    {"word": " Astra", "start": 0.27, "end": 0.73, "probability": 0.47},
                ],
            }],
        }
        segs, info = stt.parse_inference_json(obj)
        self.assertEqual(info.language, "en")
        self.assertAlmostEqual(info.language_probability, 0.99)
        self.assertEqual(len(segs), 1)
        self.assertIn("Astra", segs[0].text)
        self.assertEqual(segs[0].words[1].word, " Astra")

    def test_text_only_json(self):
        segs, info = stt.parse_inference_json({"text": "Hello there.", "language": "en"})
        self.assertEqual(info.language, "en")
        self.assertEqual(len(segs), 1)
        self.assertIn("Hello there", segs[0].text)


class MultipartAndWavTests(unittest.TestCase):
    def test_build_inference_body_contains_fields(self):
        body, boundary = stt.build_inference_body(b"FAKEWAV", language="en")
        self.assertIn(b"utterance.wav", body)
        self.assertIn(b"verbose_json", body)
        self.assertIn(b"name=\"language\"", body)
        self.assertTrue(body.endswith(("--%s--\r\n" % boundary).encode("ascii")))

    def test_pcm_wav_header(self):
        import numpy as np
        x = np.zeros(1600, dtype=np.float32)
        x[10:200] = 0.1
        blob = stt._pcm16_wav_bytes(x, 16000)
        self.assertTrue(blob.startswith(b"RIFF"))
        self.assertIn(b"WAVE", blob[:16])


class FallbackAndAssertTests(unittest.TestCase):
    def test_vulkan_requested_reads_env(self):
        with mock.patch.dict(os.environ, {"ASTRA_STT_BACKEND": "whispercpp_vulkan"}):
            self.assertTrue(stt.vulkan_requested())
        with mock.patch.dict(os.environ, {"ASTRA_STT_BACKEND": "faster_whisper"}, clear=False):
            # may still be set from previous if not isolated — set explicitly
            pass
        with mock.patch.dict(os.environ, {"ASTRA_STT_BACKEND": "faster_whisper"}):
            self.assertFalse(stt.vulkan_requested())

    def test_assert_log_rejects_igpu(self):
        log = (
            "ggml_vulkan: 0 = AMD Radeon(TM) Graphics (AMD proprietary driver) | uma: 1\n"
            "ggml_vulkan: 1 = AMD Radeon AI PRO R9700 (AMD proprietary driver) | uma: 0\n"
            "whisper_backend_init_gpu: using Vulkan0 backend\n"
        )
        with tempfile.NamedTemporaryFile("w", suffix=".log", delete=False, encoding="utf-8") as f:
            f.write(log)
            path = f.name
        try:
            client = stt.WhisperCppServer("exe", "model", device=0, device_name="AMD Radeon(TM) Graphics", log_path=path)
            with self.assertRaises(RuntimeError):
                client._assert_device_from_log()
        finally:
            os.unlink(path)

    def test_assert_log_accepts_r9700(self):
        log = (
            "ggml_vulkan: 0 = AMD Radeon(TM) Graphics (AMD proprietary driver) | uma: 1\n"
            "ggml_vulkan: 1 = AMD Radeon AI PRO R9700 (AMD proprietary driver) | uma: 0\n"
            "whisper_backend_init_gpu: using Vulkan1 backend\n"
        )
        with tempfile.NamedTemporaryFile("w", suffix=".log", delete=False, encoding="utf-8") as f:
            f.write(log)
            path = f.name
        try:
            client = stt.WhisperCppServer("exe", "model", device=1, device_name="AMD Radeon AI PRO R9700", log_path=path)
            client._assert_device_from_log()
        finally:
            os.unlink(path)

    def test_assert_log_wrong_index(self):
        log = "whisper_backend_init_gpu: using Vulkan0 backend\n"
        with tempfile.NamedTemporaryFile("w", suffix=".log", delete=False, encoding="utf-8") as f:
            f.write(log)
            path = f.name
        try:
            client = stt.WhisperCppServer("exe", "model", device=1, device_name="R9700", log_path=path)
            with self.assertRaises(RuntimeError):
                client._assert_device_from_log()
        finally:
            os.unlink(path)


if __name__ == "__main__":
    unittest.main()
