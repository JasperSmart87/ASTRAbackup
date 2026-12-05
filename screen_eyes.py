"""Screen eyes: watch a window that is already on the display.

She does not own a second browser. She grabs the pixels of a chosen
window (video, game, Chrome) the same way the webcam grabs a face.

Follow is cheap: 64x64 gray, frame-diff, motion centroid, ~12 Hz.
Understanding is sparse: JPEG + vision model only when asked, or on
a slow timer while the picture keeps moving.

Latency rule: never send 30 frames a second to Gemma.
"""
from __future__ import annotations

import ctypes
import sys
import threading
import time
from ctypes import wintypes
from typing import Any, Callable, Dict, List, Optional, Tuple

from eyes import still_mean
from log import get_logger

log = get_logger("WATCH")

try:
    import numpy as np
    HAS_NP = True
except ImportError:
    HAS_NP = False
    np = None  # type: ignore

try:
    from PIL import Image, ImageGrab
    HAS_PIL = True
except ImportError:
    HAS_PIL = False
    Image = None  # type: ignore
    ImageGrab = None  # type: ignore


def _dpi_aware() -> None:
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


_dpi_aware()


def motion_where(prev, cur) -> Tuple[float, float, str]:
    """Centroid of the pixel gap. 0,0 is top-left of the small gray frame."""
    if not HAS_NP:
        return 0.5, 0.5, "centre"
    a = np.asarray(prev, dtype=np.int16)
    b = np.asarray(cur, dtype=np.int16)
    if a.shape != b.shape or a.size == 0:
        return 0.5, 0.5, "centre"
    d = np.abs(a - b)
    if float(d.mean()) < 1.0:
        return 0.5, 0.5, "centre"
    ys, xs = np.indices(d.shape)
    w = d.astype(np.float64) + 1e-6
    total = float(w.sum())
    cy = float((ys * w).sum() / total)
    cx = float((xs * w).sum() / total)
    h, ww = d.shape
    nx = cx / max(1.0, float(ww - 1))
    ny = cy / max(1.0, float(h - 1))
    horiz = "left" if nx < 0.35 else ("right" if nx > 0.65 else "centre")
    vert = "up" if ny < 0.35 else ("down" if ny > 0.65 else "mid")
    if horiz == "centre" and vert == "mid":
        where = "centre"
    elif horiz == "centre":
        where = vert
    elif vert == "mid":
        where = horiz
    else:
        where = vert + " " + horiz
    return nx, ny, where


def encode_jpeg_rgb(rgb, max_edge: int = 768, quality: int = 80) -> Optional[str]:
    if not HAS_PIL or rgb is None:
        return None
    import base64
    import io
    im = Image.fromarray(rgb)
    w, h = im.size
    m = max(w, h)
    if m > max_edge and m > 0:
        s = max_edge / float(m)
        im = im.resize((max(1, int(w * s)), max(1, int(h * s))), Image.BILINEAR)
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=int(quality), optimize=True)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _small_gray_rgb(rgb) -> Any:
    if not HAS_NP:
        return None
    arr = np.asarray(rgb)
    if arr.ndim != 3 or not all(arr.shape) or arr.shape[2] != 3:
        return None
    g = arr.mean(axis=2).astype(np.uint8)
    # nearest 64x64 without cv2
    ys = (np.linspace(0, g.shape[0] - 1, 64)).astype(np.int32)
    xs = (np.linspace(0, g.shape[1] - 1, 64)).astype(np.int32)
    return g[ys][:, xs]


def list_windows() -> List[Dict[str, Any]]:
    """Visible titled windows. Windows only. Empty list elsewhere."""
    if sys.platform != "win32":
        return []
    user32 = ctypes.windll.user32
    out: List[Dict[str, Any]] = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def _cb(hwnd, _lp):  # noqa: ANN001
        if not user32.IsWindowVisible(hwnd):
            return True
        n = user32.GetWindowTextLengthW(hwnd)
        if n <= 0:
            return True
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(hwnd, buf, n + 1)
        title = (buf.value or "").strip()
        if not title:
            return True
        rect = wintypes.RECT()
        user32.GetWindowRect(hwnd, ctypes.byref(rect))
        w = int(rect.right - rect.left)
        h = int(rect.bottom - rect.top)
        if w < 120 or h < 90:
            return True
        low = title.lower()
        if low.startswith("astra") or "vessel" in low:
            return True
        if low in ("program manager", "nvidia geforce overlay"):
            return True
        if "geforce overlay" in low or "windows input experience" in low:
            return True
        out.append({
            "hwnd": int(hwnd),
            "title": title,
            "w": w,
            "h": h,
            "left": int(rect.left),
            "top": int(rect.top),
            "right": int(rect.right),
            "bottom": int(rect.bottom),
        })
        return True

    user32.EnumWindows(_cb, 0)
    out.sort(key=lambda r: r["w"] * r["h"], reverse=True)
    return out


def _youtube_player_title(title: str) -> bool:
    """True for a YouTube watch page, including DuckDuckGo browser.

    Chrome:  'Video - YouTube'
    DDG app: 'Video - YouTube - DuckDuckGo'
    Search:  'YouTube - DuckDuckGo'  (no ' - YouTube' token)
    """
    return " - youtube" in str(title or "").lower()


def _is_search_tab(title: str) -> bool:
    t = str(title or "").lower()
    if _youtube_player_title(t):
        return False
    return "duckduckgo" in t or "google search" in t or t.endswith(" - bing")


def _youtube_player(wins: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    players = [w for w in wins
               if _youtube_player_title(str(w.get("title") or ""))]
    if not players:
        return None
    players.sort(key=lambda r: int(r.get("w") or 0) * int(r.get("h") or 0),
                 reverse=True)
    return players[0]


def pick_window(title: str = "", hwnd: int = 0,
                windows: Optional[List[Dict[str, Any]]] = None) -> Optional[Dict[str, Any]]:
    wins = windows if windows is not None else list_windows()
    if hwnd:
        for w in wins:
            if int(w.get("hwnd") or 0) == int(hwnd):
                return w
        return None
    needle = str(title or "").strip().lower()
    if needle:
        hits = [w for w in wins if needle in str(w.get("title") or "").lower()]
        if hits:
            def _score(w):
                t = str(w.get("title") or "").lower()
                area = int(w.get("w") or 0) * int(w.get("h") or 0)
                if _is_search_tab(t) or "could not find" in t:
                    area = int(area * 0.15)
                if _youtube_player_title(t):
                    area = int(area * 2.5)
                return area
            hits.sort(key=_score, reverse=True)
            return hits[0]
    if not needle and not hwnd:
        player = _youtube_player(wins)
        if player is not None:
            return player
    if sys.platform == "win32" and not needle and not hwnd:
        try:
            fg = int(ctypes.windll.user32.GetForegroundWindow())
            for w in wins:
                if int(w.get("hwnd") or 0) == fg:
                    return w
        except Exception:
            pass
    return None


def _title_of(hwnd: int) -> str:
    if sys.platform != "win32" or not hwnd:
        return ""
    n = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
    if n <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(n + 1)
    ctypes.windll.user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value or ""


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", wintypes.LONG),
        ("biHeight", wintypes.LONG),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", wintypes.LONG),
        ("biYPelsPerMeter", wintypes.LONG),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


def _grab_hwnd(hwnd: int):
    """Ask only the selected window to render into an off-screen bitmap."""
    if not HAS_NP or sys.platform != "win32" or not hwnd:
        return None
    box = _rect_of(hwnd)
    if not box:
        return None
    left, top, right, bottom = box
    w, h = right - left, bottom - top
    if w < 32 or h < 32:
        return None
    user32 = ctypes.windll.user32
    gdi32 = ctypes.windll.gdi32
    # GDI handles are pointer-sized on 64-bit Windows.
    for fn, args, result in (
        (user32.IsWindow, [wintypes.HWND], wintypes.BOOL),
        (user32.IsIconic, [wintypes.HWND], wintypes.BOOL),
        (user32.GetWindowDC, [wintypes.HWND], wintypes.HDC),
        (user32.ReleaseDC, [wintypes.HWND, wintypes.HDC], ctypes.c_int),
        (user32.PrintWindow, [wintypes.HWND, wintypes.HDC, wintypes.UINT], wintypes.BOOL),
        (gdi32.CreateCompatibleDC, [wintypes.HDC], wintypes.HDC),
        (gdi32.CreateCompatibleBitmap, [wintypes.HDC, ctypes.c_int, ctypes.c_int], wintypes.HBITMAP),
        (gdi32.SelectObject, [wintypes.HDC, wintypes.HANDLE], wintypes.HANDLE),
        (gdi32.DeleteObject, [wintypes.HANDLE], wintypes.BOOL),
        (gdi32.DeleteDC, [wintypes.HDC], wintypes.BOOL),
        (gdi32.GetDIBits, [wintypes.HDC, wintypes.HBITMAP, wintypes.UINT,
                           wintypes.UINT, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT], ctypes.c_int),
    ):
        fn.argtypes, fn.restype = args, result
    if not user32.IsWindow(hwnd) or user32.IsIconic(hwnd):
        return None
    hwnd_dc = user32.GetWindowDC(hwnd)
    if not hwnd_dc:
        return None
    mem_dc = bmp = previous = None
    try:
        mem_dc = gdi32.CreateCompatibleDC(hwnd_dc)
        if not mem_dc:
            return None
        bmp = gdi32.CreateCompatibleBitmap(hwnd_dc, w, h)
        if not bmp:
            return None
        previous = gdi32.SelectObject(mem_dc, bmp)
        if not previous or previous == ctypes.c_void_p(-1).value:
            previous = None
            return None
        if not user32.PrintWindow(hwnd, mem_dc, 2):
            return None
        # GetDIBits requires the bitmap to be deselected from its DC.
        gdi32.SelectObject(mem_dc, previous)
        previous = None
        hdr = BITMAPINFOHEADER()
        hdr.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        hdr.biWidth, hdr.biHeight = w, -h
        hdr.biPlanes, hdr.biBitCount = 1, 32
        hdr.biCompression = 0
        buf = ctypes.create_string_buffer(w * h * 4)
        if gdi32.GetDIBits(mem_dc, bmp, 0, h, buf, ctypes.byref(hdr), 0) != h:
            return None
        bgra = np.frombuffer(buf, dtype=np.uint8).reshape((h, w, 4))
        return bgra[:, :, 2::-1].copy()
    finally:
        if previous:
            gdi32.SelectObject(mem_dc, previous)
        if bmp:
            gdi32.DeleteObject(bmp)
        if mem_dc:
            gdi32.DeleteDC(mem_dc)
        user32.ReleaseDC(hwnd, hwnd_dc)


def _rect_of(hwnd: int) -> Optional[Tuple[int, int, int, int]]:
    if sys.platform != "win32" or not hwnd:
        return None
    rect = wintypes.RECT()
    if not ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return None
    return (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))


def _visible_rect(hwnd: int) -> Optional[Tuple[int, int, int, int]]:
    """Visible frame without drop shadow. Matches ImageGrab pixels."""
    if sys.platform != "win32" or not hwnd:
        return None
    rect = wintypes.RECT()
    try:
        hr = ctypes.windll.dwmapi.DwmGetWindowAttribute(
            ctypes.c_void_p(int(hwnd)), 9,
            ctypes.byref(rect), ctypes.sizeof(rect))
        if int(hr) != 0:
            return None
    except Exception:
        return None
    w = int(rect.right) - int(rect.left)
    h = int(rect.bottom) - int(rect.top)
    if w < 32 or h < 32:
        return None
    return (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))


def _mean_center(rgb) -> float:
    if rgb is None or not HAS_NP:
        return -1.0
    arr = np.asarray(rgb)
    if arr.ndim < 2 or arr.size == 0:
        return -1.0
    h, w = arr.shape[:2]
    y0, y1 = int(h * 0.2), max(int(h * 0.2) + 1, int(h * 0.8))
    x0, x1 = int(w * 0.15), max(int(w * 0.15) + 1, int(w * 0.85))
    crop = arr[y0:y1, x0:x1]
    if crop.size == 0:
        return -1.0
    return float(crop.mean())


def _trim_youtube_chrome(rgb, title: str):
    """Drop tabs / address / YouTube search so VL sees the picture."""
    if rgb is None or not HAS_NP or not _youtube_player_title(title):
        return rgb
    arr = np.asarray(rgb)
    if arr.ndim != 3:
        return rgb
    h, w = arr.shape[:2]
    if h < 120 or w < 160:
        return rgb
    top = int(h * 0.18)
    bot = max(top + 32, int(h * 0.90))
    return arr[top:bot, :, :]


def _grab_desktop(hwnd: int):
    """Pixels on the glass, including GPU video. Window must be visible."""
    if not HAS_PIL or not hwnd:
        return None
    box = _visible_rect(hwnd) or _rect_of(hwnd)
    if not box:
        return None
    try:
        im = ImageGrab.grab(bbox=box, all_screens=True)
    except TypeError:
        im = ImageGrab.grab(bbox=box)
    except Exception:
        return None
    if im is None:
        return None
    return np.asarray(im.convert("RGB")) if HAS_NP else None


_SHARED: Optional["ScreenEyes"] = None


def shared() -> "ScreenEyes":
    """One pair of screen eyes. Follow and VL must look at the same window."""
    global _SHARED
    if _SHARED is None:
        _SHARED = ScreenEyes()
    return _SHARED


class ScreenEyes:
    """Pull-based, same contract as AstraEyes.snap_view."""

    def __init__(self, grabber: Optional[Callable] = None):
        from watch_focus import MotionDetail
        self._motion_detail = MotionDetail()
        self._grabber = grabber
        self._capture_lock = threading.RLock()
        self._generation = 0
        self._last_capture_at = None
        self.hwnd = 0
        self.title = ""
        self._last_small = None
        self.last_diff = None
        self.last_changed = True
        self.last_follow: Dict[str, Any] = {
            "x": 0.5, "y": 0.5, "where": "centre", "fps": 0.0,
        }
        self._fps_at = time.time()
        self._fps_n = 0
        self._fps = 0.0
        self._grab_logged = False

    def set_target(self, title: str = "", hwnd: int = 0,
                    windows: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
        with self._capture_lock:
            return self._set_target(title, hwnd, windows)

    def _set_target(self, title, hwnd, windows):
        hit = pick_window(title=title, hwnd=hwnd, windows=windows)
        if not hit:
            return {"ok": False, "why": "no window matched"}
        self.hwnd = int(hit.get("hwnd") or 0)
        self.title = str(hit.get("title") or "")
        self._generation += 1
        self._last_capture_at = None
        self.last_diff, self.last_changed = None, False
        self._fps_at, self._fps_n, self._fps = time.time(), 0, 0.0
        self.last_follow = {"x": None, "y": None, "where": None, "fps": 0.0, "fresh": False}
        self._last_small = None
        self._grab_logged = False
        from watch_focus import MotionDetail
        self._motion_detail = MotionDetail()
        kind = "window"
        if _youtube_player_title(self.title):
            kind = "YouTube player"
        elif _is_search_tab(self.title):
            kind = "search tab"
            log.info("[WATCH] that title is a search tab, not the player. "
                     "Pick the window whose title has ' - YouTube'.")
        log.info("[WATCH] grab hwnd=" + str(self.hwnd)
                 + " " + str(hit.get("w")) + "x" + str(hit.get("h"))
                 + " " + kind + " " + self.title[:80])
        return {"ok": True, "hwnd": self.hwnd, "title": self.title,
                "w": hit.get("w"), "h": hit.get("h")}

    def _tick_fps(self) -> float:
        self._fps_n += 1
        now = time.time()
        span = now - self._fps_at
        if span >= 1.0:
            self._fps = self._fps_n / span
            self._fps_n = 0
            self._fps_at = now
        return self._fps

    def _grab_rgb(self):
        if self._grabber is not None:
            return self._grabber()
        if not self.hwnd:
            return None
        hwnd = self.hwnd
        live = _title_of(hwnd)
        if live and self.hwnd == hwnd:
            self.title = live
        rgb = _grab_hwnd(hwnd)
        if self.hwnd != hwnd:
            return None
        if rgb is not None and not self._grab_logged:
            self._grab_logged = True
            log.info("[WATCH] pixels=selected-window hwnd=" + str(hwnd))
        return rgb

    def snap_view(self, still_mean_bar: float = 4.0,
                   encode: bool = True, detail: bool = True) -> Dict[str, Any]:
        with self._capture_lock:
            return self._snap_view(still_mean_bar, encode, detail)

    def _unavailable(self, why):
        checked = time.time()
        self._last_small = None
        self.last_diff, self.last_changed = None, False
        from watch_focus import MotionDetail
        self._motion_detail = MotionDetail()
        self.last_follow = {"x": None, "y": None, "where": None, "fps": 0.0, "fresh": False}
        return {"ok": False, "why": why, "changed": False, "diff": None, "b64": None,
                "follow": dict(self.last_follow), "title": self.title, "captured_at": None,
                "checked_at": checked, "last_capture_at": self._last_capture_at,
                "capture_age_s": max(0.0, checked - self._last_capture_at) if self._last_capture_at is not None else None,
                "source": {"hwnd": self.hwnd, "title": self.title}}

    def _snap_view(self, still_mean_bar, encode, detail):
        generation, hwnd = self._generation, self.hwnd
        try:
            rgb = self._grab_rgb()
        except Exception:
            return self._unavailable("capture failed")
        if generation != self._generation or hwnd != self.hwnd:
            return self._unavailable("selected window changed during capture")
        captured_at = time.time()
        if rgb is None:
            return self._unavailable("selected window unavailable")
        small = _small_gray_rgb(rgb)
        if small is None:
            return self._unavailable("invalid captured frame")
        fps = self._tick_fps()
        self._last_capture_at = captured_at
        self._motion_detail.update(rgb)
        if self._last_small is None:
            changed, diff = True, None
            nx, ny, where = 0.5, 0.5, "centre"
        else:
            diff = still_mean(self._last_small, small)
            changed = diff > float(still_mean_bar)
            nx, ny, where = motion_where(self._last_small, small)
        self._last_small = small
        self.last_diff = diff
        self.last_changed = changed
        self.last_follow = {
            "x": round(nx, 3), "y": round(ny, 3),
            "where": where, "fps": round(float(fps), 1),
            "fresh": True,
        }
        b64 = None
        detail_b64, detail_box = None, None
        if encode and changed:
            b64 = encode_jpeg_rgb(rgb, max_edge=512, quality=70)
            detail_box = self._motion_detail.box(rgb) if detail else None
            if detail_box:
                x1,y1,x2,y2 = detail_box
                detail_b64 = encode_jpeg_rgb(rgb[y1:y2,x1:x2])
        return {
            "ok": True,
            "changed": bool(changed),
            "diff": diff,
            "b64": b64,
            "follow": dict(self.last_follow),
            "title": self.title,
            "captured_at": captured_at,
            "source": {"hwnd": self.hwnd, "title": self.title},
            "detail_b64": detail_b64,
            "detail_box": detail_box,
        }
