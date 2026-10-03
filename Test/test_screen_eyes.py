"""Screen watch is frame-diff follow, not 30 Hz vision."""
from __future__ import annotations

import os
import sys
import unittest
from unittest.mock import patch

import numpy as np

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from screen_eyes import (  # noqa: E402
    ScreenEyes, encode_jpeg_rgb, motion_where, pick_window,
)


class MotionFollow(unittest.TestCase):
    def test_identical_frames_stay_centre(self):
        a = np.zeros((64, 64), dtype=np.uint8)
        x, y, where = motion_where(a, a)
        self.assertEqual(where, "centre")
        self.assertAlmostEqual(x, 0.5, delta=0.05)

    def test_a_bright_corner_pulls_gaze(self):
        a = np.zeros((64, 64), dtype=np.uint8)
        b = np.zeros((64, 64), dtype=np.uint8)
        b[0:8, 56:64] = 200
        _x, _y, where = motion_where(a, b)
        self.assertIn("right", where)


class PickWindow(unittest.TestCase):
    def test_title_match_picks_the_largest(self):
        wins = [
            {"hwnd": 1, "title": "YouTube - Chrome", "w": 800, "h": 600},
            {"hwnd": 2, "title": "YouTube - Chrome", "w": 1920, "h": 1080},
            {"hwnd": 3, "title": "Notes", "w": 400, "h": 300},
        ]
        hit = pick_window(title="youtube", windows=wins)
        self.assertIsNotNone(hit)
        self.assertEqual(hit["hwnd"], 2)

    def test_ddg_browser_youtube_is_the_player(self):
        wins = [
            {"hwnd": 1, "title": "(1) GROK Heavy - YouTube - DuckDuckGo",
             "w": 2582, "h": 1550},
            {"hwnd": 2, "title": "Notes", "w": 400, "h": 300},
        ]
        hit = pick_window(title="youtube", windows=wins)
        self.assertEqual(hit["hwnd"], 1)
        hit2 = pick_window(hwnd=1, windows=wins)
        self.assertEqual(hit2["hwnd"], 1)

    def test_ddg_search_for_youtube_loses_to_player(self):
        wins = [
            {"hwnd": 1, "title": "YouTube - DuckDuckGo", "w": 1920, "h": 1080},
            {"hwnd": 2, "title": "GROK - YouTube - DuckDuckGo", "w": 1280, "h": 720},
        ]
        hit = pick_window(title="youtube", windows=wins)
        self.assertEqual(hit["hwnd"], 2)
        hit2 = pick_window(hwnd=1, windows=wins)
        self.assertEqual(hit2["hwnd"], 1)  # An explicit choice must stay exact.

    def test_hwnd_of_ddg_youtube_player_is_kept(self):
        wins = [
            {"hwnd": 1, "title": "GROK - YouTube - DuckDuckGo", "w": 1920, "h": 1080},
            {"hwnd": 2, "title": "GROK - YouTube", "w": 900, "h": 600},
        ]
        hit = pick_window(hwnd=1, windows=wins)
        self.assertEqual(hit["hwnd"], 1)

    def test_empty_pick_prefers_youtube_player(self):
        wins = [
            {"hwnd": 3, "title": "Dashboard", "w": 800, "h": 600},
            {"hwnd": 1, "title": "(1) GROK - YouTube - DuckDuckGo",
             "w": 2582, "h": 1550},
        ]
        hit = pick_window(windows=wins)
        self.assertEqual(hit["hwnd"], 1)

    def test_hwnd_wins(self):
        wins = [
            {"hwnd": 9, "title": "Game", "w": 100, "h": 100},
            {"hwnd": 8, "title": "Game", "w": 900, "h": 900},
        ]
        hit = pick_window(hwnd=9, windows=wins)
        self.assertEqual(hit["hwnd"], 9)


class SnapView(unittest.TestCase):
    def test_selected_window_pixels_win_over_covering_desktop(self):
        eyes = ScreenEyes()
        eyes.hwnd = 99
        selected = np.full((64, 64, 3), 12, dtype=np.uint8)
        with patch('screen_eyes._title_of', return_value='Selected - YouTube'), patch('screen_eyes._grab_hwnd', return_value=selected) as window, patch('screen_eyes._grab_desktop') as desktop, patch('screen_eyes.ImageGrab.grab') as grab:
            np.testing.assert_array_equal(eyes._grab_rgb(), selected)
            window.assert_called_once_with(99)
            desktop.assert_not_called()
            grab.assert_not_called()

    def test_failed_window_capture_does_not_use_visible_desktop(self):
        eyes = ScreenEyes()
        eyes.hwnd = 99
        with patch('screen_eyes._title_of', return_value='Selected'), patch('screen_eyes._grab_hwnd', return_value=None), patch('screen_eyes._grab_desktop', return_value=np.ones((64,64,3))) as desktop, patch('screen_eyes.ImageGrab.grab') as grab:
            self.assertFalse(eyes.snap_view()['ok'])
            desktop.assert_not_called()
            grab.assert_not_called()

    def test_lost_target_never_captures_desktop(self):
        eyes = ScreenEyes()
        eyes.hwnd = 99
        with patch('screen_eyes._title_of', return_value=''), patch('screen_eyes._grab_desktop', return_value=None), patch('screen_eyes._grab_hwnd', return_value=None), patch('screen_eyes._rect_of', return_value=None), patch('screen_eyes.ImageGrab.grab') as grab:
            self.assertFalse(eyes.snap_view()['ok'])
            grab.assert_not_called()

    def test_missing_explicit_window_does_not_switch_by_title(self):
        eyes = ScreenEyes()
        eyes.hwnd, eyes.title = 7, 'Original'
        hit = eyes.set_target(hwnd=99, title='Game', windows=[{'hwnd':8,'title':'Game'}])
        self.assertFalse(hit['ok'])
        self.assertEqual(eyes.hwnd, 7)

    def test_still_frame_skips_encode(self):
        frame = np.zeros((120, 160, 3), dtype=np.uint8)
        frame[:, :] = (20, 40, 60)
        eyes = ScreenEyes(grabber=lambda: frame)
        first = eyes.snap_view(still_mean_bar=4.0, encode=True)
        self.assertTrue(first["ok"])
        self.assertTrue(first["changed"])
        self.assertIsNotNone(first["b64"])
        second = eyes.snap_view(still_mean_bar=4.0, encode=True)
        self.assertTrue(second["ok"])
        self.assertFalse(second["changed"])
        self.assertIsNone(second["b64"])

    def test_jpeg_is_capped(self):
        big = np.zeros((1080, 1920, 3), dtype=np.uint8)
        big[:, :] = (10, 80, 10)
        b64 = encode_jpeg_rgb(big, max_edge=384, quality=65)
        self.assertIsNotNone(b64)
        self.assertLess(len(b64), 80_000)


class WatchCopy(unittest.TestCase):
    def test_artificer_has_a_screen_look(self):
        with open(os.path.join(_ROOT, "artificer.py"), encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn("def look_at_screen", src)
        self.assertIn("_se.shared()", src)
        self.assertIn("max_tokens=768", src)
        self.assertIn("view=None", src)
        self.assertIn("Do not say okay", src)
        self.assertIn("HARD LIMIT: 220 characters", src)
        self.assertIn("moving picture", src)
        self.assertIn("search bar", src)

    def test_app_has_a_watch_door(self):
        with open(os.path.join(_ROOT, "app.py"), encoding="utf-8") as fh:
            src = fh.read()
        self.assertIn("/api/watch", src)
        self.assertIn("watch_watcher", src)
        watch = src.split("def watch_watcher")[1].split("\ndef waking_watcher")[0]
        self.assertNotIn('append_chat("astra"', watch)
        self.assertIn('getattr(brain, "artificer"', watch)
        self.assertNotIn("if due and artificer is not None", watch)
        self.assertIn("vision blank; backing off", src)
        self.assertIn("def _watch_vl_job", src)
        self.assertIn('watch_status().get("on")', src)
        self.assertNotIn('log.info("[WATCH] on: %s"', src)
        self.assertIn('log.info("[WATCH] heard: " + raw[:80])', src)
        self.assertIn("def _watch_heard_talk", src)
        self.assertIn("_se._youtube_player_title", src)
        self.assertNotIn("desc[:80]", src)
        self.assertIn("_se.shared()", src)

    def test_dashboard_shows_watch_status(self):
        with open(os.path.join(_ROOT, "templates", "index.html"),
                  encoding="utf-8") as fh:
            html = fh.read()
        self.assertIn('id="watch-picker"', html)
        self.assertIn("function paintWatch", html)
        self.assertIn("function askWatch", html)
        self.assertIn("do not need a video file", html)
        self.assertIn(" - youtube", html)
        self.assertNotIn("window.prompt(", html.split("function askWatch")[1].split("function askResearch")[0])
        self.assertNotIn(".catch(()=>{});", html.split("function askWatch")[1].split("function askResearch")[0])


if __name__ == "__main__":
    unittest.main()
