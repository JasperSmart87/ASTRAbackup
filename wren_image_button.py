"""ASTRA_WEB_IMAGE_BUTTON (Wren, 21 Oct 2026; Jasper asked 15:08 BST): an image button in my browser chat.

"A button that when I request, just go straight through, and otherwise leave it for her to decide by herself."

Default 0 = exactly the old app: this module is not imported, no route exists, the page has no button.

On:
  * POST /api/image_request {prompt}: loopback only, from this app's own page (Origin/Referer, the same test as
    /api/react), 1..600 characters (refused, never cut), one request at a time. His text is the image prompt as
    given - it is his image, not my choice. The job runs in the background; the answer is 202 + an id.
  * It goes through wren_comfy_swap with jasper_request=True: ONLY the quiet window and the hourly cap are
    skipped. A Discord voice call, ComfyUI being down, or my shutting down still refuse; an in-flight turn is
    waited for (ASTRA_IMAGE_BUTTON_TURN_WAIT_S, 60) and then refused. /free and the model reload always run.
  * Status ('queued', 'waiting', 'making', 'done', 'refused', 'failed') goes to the page as 'image_request'
    events over the existing /stream.
  * The picture is served by GET /api/image_file/<name>: loopback, a plain file name, only names this module
    made, and only inside my own saved-images folder (realpath checked). That is my copy of the image
    (workspace/images, as for my own images); ComfyUI keeps its original in its output folder too.
  * On my next turn that is not Discord I get one fact, once:
    'In my browser chat (facts; nothing to answer): Jasper asked for an image, "<prompt>", and it was made: <path>.'
My own GENERATE_IMAGE path is unchanged (quiet window + cap).
"""
from __future__ import annotations

import os
import random
import re
import threading
import uuid
from typing import Any, Callable, Dict, Optional

SWITCH = "ASTRA_WEB_IMAGE_BUTTON"
MAX_PROMPT = 600
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}\.(png|webp|jpg|jpeg)$", re.IGNORECASE)
_LOOP = ("127.0.0.1", "::1", "::ffff:127.0.0.1")
_LOCK = threading.Lock()
_BUSY = threading.Lock()
_S: Dict[str, Any] = {"pending": [], "made": {}, "jobs": {}}
_PUSH: Dict[str, Optional[Callable[[str, dict], None]]] = {"fn": None}

try:
    from log import get_logger
    log = get_logger("IMAGE_BUTTON")
except Exception:  # noqa: BLE001
    import logging
    log = logging.getLogger("IMAGE_BUTTON")


def on() -> bool:
    return os.environ.get(SWITCH, "0").strip().lower() in ("1", "on", "yes", "true")


def owner() -> str:
    try:
        import local_owner as _lo  # noqa: PLC0415
        return _lo.owner_name()
    except Exception:  # noqa: BLE001
        names = [n.strip() for n in os.environ.get("ASTRA_OWNER_NAMES", "Jasper,Jaspie").split(",") if n.strip()]
        return names[0] if names else "Jasper"


def set_push(fn: Optional[Callable[[str, dict], None]]) -> None:
    _PUSH["fn"] = fn


def _status(jid: str, state: str, text: str = "", **extra: Any) -> None:
    row = {"id": jid, "state": state, "text": str(text)[:400], **extra}
    with _LOCK:
        _S["jobs"][jid] = row
    log.info(f"[IMAGE_BUTTON] {jid} {state}{': ' + str(text)[:200] if text else ''}")
    fn = _PUSH["fn"]
    if fn:
        try:
            fn("image_request", dict(row))
        except Exception:  # noqa: BLE001
            pass


def fresh_line() -> str:
    """Once each, on my next non-Discord turn. A fact; nothing to answer."""
    if not on():
        return ""
    with _LOCK:
        rows, _S["pending"] = list(_S["pending"]), []
    if not rows:
        return ""
    parts = [f'{r["who"]} asked for an image, "{r["prompt"]}", and it was made: {r["path"]}' for r in rows]
    return "In my browser chat (facts; nothing to answer): " + "; ".join(parts) + "."


def _own_page(value: str, port: int) -> bool:
    from urllib.parse import urlparse  # noqa: PLC0415
    if not value:
        return False
    try:
        u = urlparse(str(value))
        return (u.scheme in ("http", "https") and (u.hostname or "") in ("127.0.0.1", "localhost", "::1")
                and (u.port or (443 if u.scheme == "https" else 80)) == int(port))
    except (ValueError, TypeError):
        return False


def check_prompt(prompt: Any) -> Optional[str]:
    """None when fine, else the reason (a fact)."""
    if not isinstance(prompt, str) or not prompt.strip():
        return "The image description is empty."
    if len(prompt.strip()) > MAX_PROMPT:
        return f"The image description is {len(prompt.strip())} characters; the limit is {MAX_PROMPT}."
    return None


def image_path(name: str) -> Optional[str]:
    """The file for /api/image_file/<name>, or None. Only names this module made, inside their own folder."""
    if not isinstance(name, str) or not _NAME.match(name):
        return None
    with _LOCK:
        root = _S["made"].get(name)
    if not root:
        return None
    try:
        root = os.path.realpath(root)
        path = os.path.realpath(os.path.join(root, name))
        if os.path.commonpath([os.path.normcase(root), os.path.normcase(path)]) != os.path.normcase(root):
            return None
        return path if os.path.isfile(path) else None
    except (OSError, ValueError):
        return None


def run_request(jid: str, prompt: str, tool: Any, who: str = "") -> Dict[str, Any]:
    """The whole job for one request (runs on its own thread from the route; called directly by tests)."""
    import wren_comfy_hookup as _wch  # noqa: PLC0415
    import wren_comfy_swap as _wcs  # noqa: PLC0415
    who = who or owner()
    prompt = prompt.strip()
    try:
        bridge = tool.bridge
        swap = _wcs.enabled()
        if swap:
            try:
                if _wcs._human_active():
                    _status(jid, "waiting", "She is finishing a turn first.")
            except Exception:  # noqa: BLE001
                pass
            kind, why = _wcs.gate(bridge, jasper_request=True)
            if kind == "refuse":
                _status(jid, "refused", why)
                return {"state": "refused", "text": why}
            if kind == "fallback":
                swap = False
        if not swap:
            why = ""
            if _wcs._voice_busy():
                why = "I am in a Discord voice call, so making an image waits until the call ends."
            elif not _wch.reachable(bridge):
                why = _wch.ensure_ready(bridge, status=lambda m: _status(jid, "starting", m)) if _wch.ondemand_on() else "The image generator is not running."
            else:
                why = _wch.vram_gate(bridge) or ""
            if why:
                _status(jid, "refused", why)
                return {"state": "refused", "text": why}
        wf = tool._load_workflow("txt2img")
        if wf is None:
            why = f"The image workflow txt2img is missing from {tool.workflow_dir}."
            _status(jid, "failed", why)
            return {"state": "failed", "text": why}
        model = tool.default_model or tool._pick_model(prompt, wf)
        if not model:
            why = "No image model is available."
            _status(jid, "failed", why)
            return {"state": "failed", "text": why}
        seed = random.randint(0, 2**31 - 1)
        params = {"POSITIVE_PROMPT": prompt, "NEGATIVE_PROMPT": "worst quality, low quality, watermark, text",
                  "MODEL": model, "SEED": str(seed), "WIDTH": "1024", "HEIGHT": "1024", "STEPS": "25",
                  "CFG": "7.0", "SAMPLER": "euler_ancestral", "SCHEDULER": "normal"}
        resolved = _wch.coerce_numbers(bridge.resolve_template(wf, params))

        def job():
            pid, out = bridge.run_workflow(resolved, None, timeout=_wch.timeout())
            if str(pid).startswith("COMFY ERROR") or not out:
                why = _wch.explain_failure(bridge, pid)
                return f"COMFY ERROR: {why or pid or 'ComfyUI returned no image'}", []
            return pid, out

        _status(jid, "making", "Making an image; her model is paused until it is done.")
        if swap:
            pid, images = _wcs.run_swapped(bridge, job, jasper_request=True)
        else:
            try:
                pid, images = job()
            finally:
                _wch.free_after(bridge)
        if not images:
            why = str(pid).replace("COMFY ERROR: ", "", 1)
            _status(jid, "failed", why)
            return {"state": "failed", "text": why}
        saved = tool._save_images(images, "jasper", seed, prompt)
        if not saved:
            why = "ComfyUI made the image but it could not be saved."
            _status(jid, "failed", why)
            return {"state": "failed", "text": why}
        path = saved[0]
        name = os.path.basename(path)
        with _LOCK:
            _S["made"][name] = os.path.dirname(path)
            _S["pending"].append({"who": who, "prompt": " ".join(prompt.split()), "path": path})
        url = "/api/image_file/" + name
        shown = path
        _status(jid, "done", "Made.", url=url, path=shown, prompt=prompt)
        return {"state": "done", "path": shown, "url": url}
    except Exception as e:  # noqa: BLE001
        why = f"{type(e).__name__}: {e}"
        _status(jid, "failed", why)
        return {"state": "failed", "text": why}
    finally:
        if _BUSY.locked():
            try:
                _BUSY.release()
            except RuntimeError:
                pass


def blueprint(port: int = 5000, get_tool: Callable[[], Any] = lambda: None):
    """Registered by app.py only when the switch is on (off: the routes do not exist)."""
    from flask import Blueprint, jsonify, request, send_file  # noqa: PLC0415
    bp = Blueprint("wren_image_button", __name__)

    def _local() -> Optional[tuple]:
        if not on():
            return jsonify({"ok": False, "error": "off"}), 404
        if request.remote_addr not in _LOOP:
            return jsonify({"ok": False, "error": "only from this PC"}), 403
        return None

    @bp.route("/api/image_request", methods=["POST"])
    def api_image_request():
        bad = _local()
        if bad:
            return bad
        origin = request.headers.get("Origin") or ""
        referer = request.headers.get("Referer") or ""
        if not (_own_page(origin, port) or (not origin and _own_page(referer, port))):
            return jsonify({"ok": False, "error": "only from my chat page"}), 403
        data = request.get_json(silent=True) or {}
        prompt = data.get("prompt")
        why = check_prompt(prompt)
        if why:
            return jsonify({"ok": False, "error": why}), 400
        tool = get_tool()
        if tool is None:
            return jsonify({"ok": False, "error": "My image tool is not ready yet."}), 503
        if not _BUSY.acquire(blocking=False):
            return jsonify({"ok": False, "error": "An image is already being made."}), 409
        jid = "i" + uuid.uuid4().hex[:10]
        try:
            _status(jid, "queued", "Queued.")
            threading.Thread(target=run_request, args=(jid, str(prompt), tool), name="astra-image-button",
                             daemon=True).start()
        except Exception as e:  # noqa: BLE001
            _BUSY.release()
            return jsonify({"ok": False, "error": f"could not start: {e}"}), 500
        return jsonify({"ok": True, "id": jid, "state": "queued"}), 202

    @bp.route("/api/image_status", methods=["GET"])
    def api_image_status():
        bad = _local()
        if bad:
            return bad
        return jsonify({"ok": True, "on": True, "busy": _BUSY.locked()})

    @bp.route("/api/image_file/<name>", methods=["GET"])
    def api_image_file(name):
        bad = _local()
        if bad:
            return bad
        path = image_path(name)
        if not path:
            return jsonify({"ok": False, "error": "no such image"}), 404
        ext = name.rsplit(".", 1)[-1].lower()
        mime = {"png": "image/png", "webp": "image/webp"}.get(ext, "image/jpeg")
        return send_file(path, mimetype=mime)

    return bp
