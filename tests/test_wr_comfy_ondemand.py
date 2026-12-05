"""Offline tests for on-demand image-generator start and Image Generator vs Brush Canvas wording.

Does not launch ComfyUI, talk to a GPU, or start Astra.
"""
from __future__ import annotations

import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import wren_comfy_hookup as hook  # noqa: E402
import tool_words as tw  # noqa: E402

_REAL_SLEEP = time.sleep


class _Bridge:
    base_url = "http://127.0.0.1:8188"


class OndemandSwitchTests(unittest.TestCase):
    def test_default_on(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("ASTRA_COMFY_ONDEMAND", None)
            self.assertTrue(hook.ondemand_on())

    def test_zero_disables(self):
        with mock.patch.dict(os.environ, {"ASTRA_COMFY_ONDEMAND": "0"}):
            self.assertFalse(hook.ondemand_on())


class EnsureReadyTests(unittest.TestCase):
    def setUp(self):
        hook._state["was_reachable"] = None

    def test_already_up_does_not_launch(self):
        launches = []
        with mock.patch.object(hook, "reachable", return_value=True), \
             mock.patch.object(hook, "_launch_detached", side_effect=lambda: launches.append(1)):
            self.assertIsNone(hook.ensure_ready(_Bridge()))
        self.assertEqual(launches, [])

    def test_disabled_does_not_launch(self):
        launches = []
        with mock.patch.dict(os.environ, {"ASTRA_COMFY_ONDEMAND": "0"}), \
             mock.patch.object(hook, "reachable", return_value=False), \
             mock.patch.object(hook, "_launch_detached", side_effect=lambda: launches.append(1)):
            why = hook.ensure_ready(_Bridge())
        self.assertEqual(why, "The image generator is not running.")
        self.assertEqual(launches, [])
        self.assertNotIn("ComfyUI", why)

    def test_starts_and_waits_for_ready(self):
        launches = []
        seen = []
        hits = {"n": 0}

        def stats(_bridge):
            hits["n"] += 1
            return {"devices": []} if hits["n"] >= 2 else None

        with mock.patch.object(hook, "reachable", return_value=False), \
             mock.patch.object(hook, "system_stats", side_effect=stats), \
             mock.patch.object(hook, "_launch_detached", side_effect=lambda: launches.append(1)), \
             mock.patch.object(hook, "ondemand_on", return_value=True), \
             mock.patch.object(hook.time, "sleep", lambda _s: None):
            why = hook.ensure_ready(_Bridge(), status=seen.append, timeout=90)
        self.assertIsNone(why)
        self.assertEqual(launches, [1])
        self.assertEqual(seen[0], "image generator starting (about 30 s)")
        self.assertEqual(seen[-1], "image generator ready")
        self.assertTrue(all("ComfyUI" not in s for s in seen))

    def test_timeout_message(self):
        with mock.patch.object(hook, "reachable", return_value=False), \
             mock.patch.object(hook, "system_stats", return_value=None), \
             mock.patch.object(hook, "_launch_detached"), \
             mock.patch.object(hook, "ondemand_on", return_value=True), \
             mock.patch.object(hook.time, "sleep", lambda _s: None), \
             mock.patch.object(hook.time, "time", side_effect=[0, 0, 91, 91]):
            # First time() is deadline start; loop sees 91 >= 90.
            why = hook.ensure_ready(_Bridge(), timeout=90)
        self.assertIsNotNone(why)
        self.assertIn("did not become ready", why)
        self.assertNotIn("ComfyUI", why)

    def test_lock_prevents_duplicate_launch(self):
        launches = []
        started = threading.Event()
        release = threading.Event()
        up = {"v": False}

        def slow_launch():
            launches.append(1)
            started.set()
            release.wait(2)

        def is_up(_bridge):
            return up["v"]

        def stats(_bridge):
            if release.is_set():
                up["v"] = True
                return {"ok": True}
            return None

        with mock.patch.object(hook, "reachable", side_effect=is_up), \
             mock.patch.object(hook, "system_stats", side_effect=stats), \
             mock.patch.object(hook, "_launch_detached", side_effect=slow_launch), \
             mock.patch.object(hook, "ondemand_on", return_value=True), \
             mock.patch.object(hook.time, "sleep", lambda _s: _REAL_SLEEP(0.01)):
            results = []

            def run():
                results.append(hook.ensure_ready(_Bridge(), timeout=5))

            t1 = threading.Thread(target=run, daemon=True)
            t2 = threading.Thread(target=run, daemon=True)
            t1.start()
            self.assertTrue(started.wait(1))
            t2.start()
            _REAL_SLEEP(0.05)
            release.set()
            t1.join(3)
            t2.join(3)
            self.assertFalse(t1.is_alive())
            self.assertFalse(t2.is_alive())
        self.assertEqual(launches, [1])
        self.assertEqual(results, [None, None])

    def test_boot_path_does_not_call_ensure_ready(self):
        src = (ROOT / "comfy_tool.py").read_text(encoding="utf-8")
        # build_comfy_tool must stay lazy; ensure_ready belongs in generate() only.
        build = src.split("def build_comfy_tool", 1)[1].split("\ndef ", 1)[0]
        self.assertNotIn("ensure_ready", build)
        gen = src.split("def generate(", 1)[1].split("\n    def ", 1)[0]
        self.assertIn("ensure_ready", gen)


class ModelKindTests(unittest.TestCase):
    def test_unet_workflow(self):
        wf = {"1": {"class_type": "UNETLoader", "inputs": {"unet_name": "{{MODEL}}"}}}
        self.assertEqual(hook.workflow_model_kind(wf), "unet")

    def test_checkpoint_workflow(self):
        wf = {"1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "{{MODEL}}"}}}
        self.assertEqual(hook.workflow_model_kind(wf), "checkpoint")

    def test_list_models_unet_skips_3d_checkpoint(self):
        with tempfile.TemporaryDirectory() as td:
            ck = Path(td) / "models" / "checkpoints"
            un = Path(td) / "models" / "diffusion_models"
            ck.mkdir(parents=True)
            un.mkdir(parents=True)
            (ck / "hunyuan3d-dit-v2_fp16.safetensors").write_bytes(b"x")
            (un / "moss_image_sft_int8_convrot.safetensors").write_bytes(b"x")
            with mock.patch.object(hook, "comfy_dir", return_value=td), \
                 mock.patch.object(hook, "_get", side_effect=RuntimeError("down")):
                unet = hook.list_models(_Bridge(), kind="unet")
                ckpt = hook.list_models(_Bridge(), kind="checkpoint")
            self.assertEqual(unet, ["moss_image_sft_int8_convrot.safetensors"])
            self.assertEqual(ckpt, ["hunyuan3d-dit-v2_fp16.safetensors"])
            self.assertNotIn("hunyuan3d-dit-v2_fp16.safetensors", unet)


class WordingTests(unittest.TestCase):
    def test_making_images(self):
        self.assertTrue(tw.making_images("generate an image of a harbour at dusk"))
        self.assertTrue(tw.making_images("please use the image generator"))
        self.assertTrue(tw.making_images("GENERATE_IMAGE: a red bowl"))
        self.assertFalse(tw.making_images("paint a wash on the canvas"))
        self.assertFalse(tw.making_images("look at my painting"))

    def test_generate_picture_does_not_offer_paint_words(self):
        out = tw.mention_free("generate a picture of a red bowl", canvas_open=False)
        self.assertNotIn("picture", out.lower())
        self.assertNotRegex(out, r"\bpaint")

    def test_paint_request_still_offers_paint(self):
        out = tw.mention_free("please paint a wash on the canvas", canvas_open=False)
        self.assertIn("paint", out.lower())
        self.assertIn("canvas", out.lower())

    def test_requested_tool_names_split(self):
        import memory_agent as ma
        paint = ma.requested_tool_names("please paint a wash on the canvas", include_body=False)
        gen = ma.requested_tool_names("generate an image of a red bowl", include_body=False)
        self.assertIn("paint", str(paint).lower() or str(paint))
        # TOOL_GROUPS['paint'] values should be in the paint offer and not the image-gen offer
        group = ma.TOOL_GROUPS.get("paint") or set()
        self.assertTrue(set(paint) & set(group) or "paint" in paint or any("paint" in str(n) for n in paint))
        self.assertFalse(set(gen) & set(group))

    def test_prompt_wording_keeps_skills_distinct(self):
        brain = (ROOT / "brain.py").read_text(encoding="utf-8")
        self.assertIn("IMAGE GENERATOR (not painting", brain)
        self.assertIn("not EXECUTE_TOOL: brush.py", brain)
        abilities = (ROOT / "abilities.py").read_text(encoding="utf-8")
        self.assertIn("Brush canvas:", abilities)
        self.assertIn("Image generator:", abilities)
        self.assertIn("not the image generator", abilities)
        self.assertIn("not painting, and not my brush or canvas", abilities)


if __name__ == "__main__":
    unittest.main()
