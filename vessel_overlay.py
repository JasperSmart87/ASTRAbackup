"""Desktop overlay: Astra as a layer over other windows (YouTube Music, etc).

Needs Flask already running. Frameless, always-on-top, transparent.
F8 toggles click-through so you can use the app behind her.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import sys
import threading
import time
import urllib.request

URL = "http://127.0.0.1:5000/vessel?mode=overlay"
GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
VK_F8 = 0x77
WM_HOTKEY = 0x0312


def wait_for_flask(timeout=20) -> None:
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        try:
            urllib.request.urlopen(URL, timeout=2).read(64)
            return
        except Exception as e:
            last = e
            time.sleep(0.4)
    raise SystemExit(
        "Flask is not up on http://127.0.0.1:5000\n"
        f"Start python app.py first. Last error: {last}"
    )


def _hwnd_of(window) -> int:
    native = getattr(window, "native", None)
    if native is None:
        return 0
    for attr in ("Handle", "handle", "Hwnd", "hwnd"):
        h = getattr(native, attr, None)
        if h:
            return int(h)
    try:
        return int(native)
    except (TypeError, ValueError):
        return 0


def _set_clickthrough(hwnd: int, on: bool) -> None:
    if not hwnd or sys.platform != "win32":
        return
    user32 = ctypes.windll.user32
    style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
    style |= WS_EX_LAYERED
    if on:
        style |= WS_EX_TRANSPARENT
    else:
        style &= ~WS_EX_TRANSPARENT
    user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style)


def main() -> None:
    try:
        import webview
    except ImportError:
        print("Installing pywebview (one-time, overlay window)...")
        import subprocess
        subprocess.check_call([sys.executable, "-m", "pip", "install", "pywebview"])
        import webview

    wait_for_flask()
    state = {"on": False, "hwnd": 0}

    def apply(on: bool) -> None:
        state["on"] = on
        hwnd = state["hwnd"] or _hwnd_of(window)
        state["hwnd"] = hwnd
        _set_clickthrough(hwnd, on)
        print("[overlay] click-through", "ON — F8 to grab her again" if on
              else "OFF — drag her, type, then F8 to click YouTube")

    class Api:
        def toggle_clickthrough(self) -> str:
            apply(not state["on"])
            return "on" if state["on"] else "off"

    window = webview.create_window(
        "Astra overlay",
        URL,
        js_api=Api(),
        width=480,
        height=820,
        frameless=True,
        easy_drag=True,
        on_top=True,
        transparent=True,
        background_color="#000000",
    )

    def hotkeys() -> None:
        if sys.platform != "win32":
            return
        user32 = ctypes.windll.user32
        if not user32.RegisterHotKey(None, 1, 0, VK_F8):
            print("[overlay] F8 hotkey not registered (already in use)")
            return
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
            if msg.message == WM_HOTKEY:
                apply(not state["on"])

    def dock_to_watch() -> None:
        """While a Watch sitting is on, sit in the watched window's
        corner and follow it when it moves. A hand-parked spot is
        respected until the target window itself moves again."""
        import json as _json
        user32 = ctypes.windll.user32

        class RECT(ctypes.Structure):
            _fields_ = [("left", wintypes.LONG), ("top", wintypes.LONG),
                        ("right", wintypes.LONG), ("bottom", wintypes.LONG)]
        last = {"rect": None, "on": False}
        W, H = 480, 820
        while True:
            time.sleep(2.0)
            try:
                with urllib.request.urlopen(
                        "http://127.0.0.1:5000/api/watch", timeout=2) as r:
                    st = _json.loads(r.read().decode("utf-8", "replace"))
            except Exception:
                continue
            on = bool(st.get("on"))
            hw = int(st.get("hwnd") or 0)
            if not on or not hw:
                last["on"] = False
                continue
            rc = RECT()
            if not user32.GetWindowRect(hw, ctypes.byref(rc)):
                continue
            rect = (rc.left, rc.top, rc.right, rc.bottom)
            if last["on"] and rect == last["rect"]:
                continue
            last["on"] = True
            last["rect"] = rect
            oh = state["hwnd"] or _hwnd_of(window)
            state["hwnd"] = oh
            if not oh:
                continue
            x = max(rc.left, rc.right - W - 12)
            y = max(rc.top, rc.bottom - H - 12)
            user32.MoveWindow(oh, x, y, W, H, True)
            print(f"[overlay] docked to the watched window at {x},{y}")

    def after_start() -> None:
        state["hwnd"] = _hwnd_of(window)
        apply(False)
        threading.Thread(target=hotkeys, daemon=True).start()
        threading.Thread(target=dock_to_watch, daemon=True).start()

    webview.start(after_start, gui="edgechromium")


if __name__ == "__main__":
    main()
