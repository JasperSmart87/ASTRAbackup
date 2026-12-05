"""Chat on the vessel is a HUD layer, not a second page."""
from __future__ import annotations

import os
import re
import unittest

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(rel: str) -> str:
    with open(os.path.join(_ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


class VesselChatOverlay(unittest.TestCase):
    def test_the_page_has_the_layer(self):
        html = _read(os.path.join("templates", "vessel.html"))
        self.assertIn('id="vessel-chat"', html)
        self.assertIn('id="vessel-chat-input"', html)
        self.assertIn("astra_vessel_chat.mjs", html)
        self.assertIn('id="vessel-caption"', html)
        self.assertNotIn("body.mode-rail #vessel-chat { display: none", html)

    def test_the_layer_uses_existing_chat_doors(self):
        js = _read(os.path.join("static", "js", "astra_vessel_chat.mjs"))
        self.assertIn('fetch("/chat"', js)
        self.assertIn('EventSource("/stream")', js)
        self.assertIn('fetch("/state")', js)
        self.assertNotIn("look_at_room", js)

    def test_model_pose_strips_are_lab_only(self):
        html = _read(os.path.join("templates", "vessel.html"))
        self.assertIn("body.lab-on #model-panel { display: flex; }", html)
        self.assertIn('classList.add("lab-on")', html)
        self.assertRegex(
            html,
            re.compile(r"#model-panel\s*\{[^}]*display:\s*none", re.S),
        )

    def test_chat_defaults_collapsed(self):
        html = _read(os.path.join("templates", "vessel.html"))
        self.assertIn('id="vessel-chat" data-open="0"', html)
        js = _read(os.path.join("static", "js", "astra_vessel_chat.mjs"))
        self.assertIn('setOpen(saved === "1")', js)
        self.assertNotIn('setOpen(saved !== "0")', js)

    def test_thought_is_debug_only(self):
        html = _read(os.path.join("templates", "vessel.html"))
        self.assertIn("body.debug-on #vessel-thought { display: block; }", html)
        self.assertIn('id="vessel-thought"', html)

    def test_overlay_is_her_and_caption(self):
        html = _read(os.path.join("templates", "vessel.html"))
        # 2026-08-24 (Jasper): the overlay now carries a slim reply
        # pill -- type to her over the video, no layout shift. The
        # LOG stays hidden; the chat panel itself does not.
        self.assertNotIn("body.mode-overlay #vessel-chat,", html)
        self.assertIn("body.mode-overlay #vessel-chat.slim", html)
        self.assertIn("#vessel-chat.slim #vessel-chat-log", html)
        self.assertIn("body.mode-overlay #vessel-sees,", html)
        self.assertIn("body.mode-overlay #vessel-body-line,", html)
        self.assertIn("body.mode-overlay #vessel-thought { display: none !important; }", html)
        self.assertNotIn(
            "body.mode-overlay #vessel-chat {\n      top: auto",
            html,
        )

    def test_felt_and_idle_stay_out_of_chat(self):
        js = _read(os.path.join("static", "js", "astra_vessel_chat.mjs"))
        self.assertIn("isHudLine", js)
        self.assertIn('[felt]', js)
        dash = _read(os.path.join("templates", "index.html"))
        self.assertNotIn("appendMessage('astra','[felt] '", dash)
        app = _read("app.py")
        if "def _maybe_idle_speak" in app:
            idle = app.split("def _maybe_idle_speak", 1)[1].split("\ndef ", 1)[0]
            self.assertNotIn("append_chat(", idle)
            # 20261020-2000: idle body lines are no longer spoken at all (logged as "automatic status (not
            # spoken)"), which keeps them out of chat more strictly than the old speak(..., as_chat=False).
            if "as_chat=False" not in idle:
                self.assertNotIn("mouth.speak(", idle)
                self.assertIn("(not spoken)", idle)


if __name__ == "__main__":
    unittest.main()
