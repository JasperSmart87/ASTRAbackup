"""ASTRA_VESSEL_AUTORELOAD (Wren, 28 Oct 2026): her page follows her restarts with no human at the keyboard.

OFF unless the environment says exactly "1". app.py imports this module only when it is on, so off is the
old server byte for byte: no route, no hook, no thread, no injected tag.

On:
  * BOOT        a random id made once per process. GET /vessel/boot answers {"boot", "started", ...}, read-only.
  * THE PAGE    every text/html answer for "/" and "/vessel" gets one <script src="/static/js/astra_autoreload.js">
                before </head>. The templates on disk are not edited. The script polls /vessel/boot every 12 s,
                stays quiet while she is down, and when the id changes reloads its own tab once (60 s debounce).
                Inside the dashboard the vessel iframes leave the reload to the top page.
  * AUTO-OPEN   if no browser has asked her for anything AUTOOPEN_S seconds after the dashboard came online
                (about 60 s after CORE READY), the dashboard is opened once in Chrome (default browser if Chrome
                is not found). Any browser request counts, the old tab's polls included, so an open tab is never
                doubled. Once per process, in a background thread, never again.
Nothing here reaches her prompt, her voice or her turns: it is page plumbing and two log lines.
"""
from __future__ import annotations

import os
import threading
import time
import uuid

ENV = "ASTRA_VESSEL_AUTORELOAD"
SCRIPT_TAG = '<script src="/static/js/astra_autoreload.js"></script>'
PAGES = ("/", "/vessel")
AUTOOPEN_S = 40.0   # after "DASHBOARD ONLINE"; that line comes 19-24 s after CORE READY (log, 28 Oct 2026)

BOOT_ID = uuid.uuid4().hex[:16]
STARTED = time.time()
_state = {"last_page": 0.0, "page_hits": 0, "boot_polls": 0, "opened": False, "installed": False}
_lock = threading.Lock()


def on() -> bool:
    return os.environ.get(ENV, "0") == "1"


def inject(html: str) -> str:
    """One tag, once, before </head> (so the top page claims the reload before its iframes load)."""
    if SCRIPT_TAG in html:
        return html
    for anchor in ("</head>", "</body>"):
        i = html.find(anchor)
        if i >= 0:
            return html[:i] + SCRIPT_TAG + "\n" + html[i:]
    return html + "\n" + SCRIPT_TAG


def _is_browser(ua: str) -> bool:
    """A real page: browsers say Mozilla/; PowerShell's Invoke-WebRequest also does, so it is left out."""
    ua = ua or ""
    return "Mozilla/" in ua and "PowerShell" not in ua


def note_request(path: str, ua: str) -> None:
    if _is_browser(ua):
        with _lock:
            _state["last_page"] = time.time()
            _state["page_hits"] += 1
            if path == "/vessel/boot":
                _state["boot_polls"] += 1


def boot_reply(resting=None) -> dict:
    with _lock:
        last = _state["last_page"]
        out = {"boot": BOOT_ID, "started": round(STARTED, 3),
               "boot_polls": _state["boot_polls"], "auto_opened": _state["opened"],
               "last_page_s": round(time.time() - last, 1) if last else None}
    # For RELOAD_PAGE.ps1: which night (if any) is open, by reason only. None = awake.
    out["resting_reason"] = (resting or {}).get("reason") if isinstance(resting, dict) else None
    return out


def install(app, log) -> None:
    """Register the route and the two hooks. Called by app.py only when on()."""
    from flask import jsonify, request  # noqa: PLC0415

    if _state["installed"]:
        return
    _state["installed"] = True

    @app.before_request
    def _vessel_autoreload_seen():  # noqa: ANN202
        try:
            note_request(request.path, request.headers.get("User-Agent", ""))
        except Exception:  # noqa: BLE001
            pass

    @app.after_request
    def _vessel_autoreload_tag(resp):  # noqa: ANN001, ANN202
        try:
            if (request.path in PAGES and resp.status_code == 200 and resp.mimetype == "text/html"
                    and not resp.direct_passthrough and not resp.is_streamed):
                resp.set_data(inject(resp.get_data(as_text=True)))
        except Exception as e:  # noqa: BLE001
            log.debug(f"[AUTORELOAD] tag not added: {e}")
        return resp

    @app.route("/vessel/boot", methods=["GET"])
    def vessel_boot():  # noqa: ANN202
        resting = None
        try:
            import thermal  # noqa: PLC0415
            resting = thermal.resting()
        except Exception:  # noqa: BLE001
            resting = None
        r = jsonify(boot_reply(resting))
        r.headers["Cache-Control"] = "no-store"
        return r

    log.info(f"[AUTORELOAD] on: boot {BOOT_ID}; pages reload themselves when it changes")


def _chrome() -> str | None:
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"), os.environ.get("LOCALAPPDATA")):
        if base:
            p = os.path.join(base, "Google", "Chrome", "Application", "chrome.exe")
            if os.path.isfile(p):
                return p
    return None


def _open(url: str) -> str:
    exe = _chrome()
    if exe:
        import subprocess  # noqa: PLC0415
        subprocess.Popen([exe, url], close_fds=True,  # noqa: S603
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return "Chrome"
    import webbrowser  # noqa: PLC0415
    webbrowser.open(url, new=2)
    return "the default browser"


def decide_open(now: float, online_at: float, delay: float = AUTOOPEN_S) -> bool:
    """Open only if no browser request arrived since the server came online (and never twice)."""
    with _lock:
        if _state["opened"]:
            return False
        if _state["last_page"] >= online_at:
            return False
        _state["opened"] = True
        return True


def start_autoopen(url: str, log, delay: float = AUTOOPEN_S, opener=None) -> threading.Thread:
    online_at = time.time()

    def run():  # noqa: ANN202
        time.sleep(delay)
        try:
            if not decide_open(time.time(), online_at, delay):
                log.info(f"[AUTORELOAD] a page is already open ({_state['page_hits']} browser requests); not opening another")
                return
            how = (opener or _open)(url)
            log.info(f"[AUTORELOAD] no page had called {int(delay)} s after start; opened {url} once in {how}")
        except Exception as e:  # noqa: BLE001
            log.warn(f"[AUTORELOAD] could not open {url}: {type(e).__name__}: {e}")

    t = threading.Thread(target=run, name="vessel-autoopen", daemon=True)
    t.start()
    return t
