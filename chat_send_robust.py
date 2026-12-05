"""ASTRA_CHAT_SEND_ROBUST (fix172, Wren for Jasper, 30 Nov 2026; only "1" = on).

Live 30 Nov 2026 00:36:47 and 01:36:59: Jasper's chat page showed "Couldn't reach Astra" while the server was up and
the same browser's body page posted to it every second. His POST /chat never reached the app (no [TEXT IN], no
http.chat timing): the page's one fetch was rejected in the browser, and the message was lost with no record of why.

With the switch on:
  * the chat page ("/") gets /static/js/astra_chat_send_robust.js, which sends each message with a client_id and,
    when the browser rejects the request (a network error, never an HTTP answer), sends the same message again
    after 1, 2, 4, 8 and 15 s. Each rejection is reported to /vessel/page_log (src=chat_page, event=note_error) with
    the browser's error name and message, online and visibility state, so the cause is in astra.log next time;
  * a POST /chat whose client_id already arrived in the last 30 minutes is answered at once with
    {"status": "duplicate"} and does not start a second turn (the first one's reply still arrives on the stream).
Off: app.py never imports this module; the page and /chat are exactly as before.
"""
import collections
import threading
import time

SCRIPT_TAG = '<script defer src="/static/js/astra_chat_send_robust.js?v=172" data-astra-send="1"></script>'
KEEP_S = 1800.0
_seen = collections.OrderedDict()
_lock = threading.Lock()


def seen_before(client_id, now=None):
    """Record client_id; True if it already arrived within KEEP_S."""
    cid = str(client_id or "").strip()[:64]
    if not cid:
        return False
    now = time.time() if now is None else now
    with _lock:
        while _seen:
            k, t = next(iter(_seen.items()))
            if now - t <= KEEP_S:
                break
            _seen.popitem(last=False)
        if cid in _seen:
            return True
        _seen[cid] = now
        return False


def inject(html):
    if 'data-astra-send="1"' in html:
        return html
    low = html.lower()
    i = low.rfind("</body>")
    if i < 0:
        return html + SCRIPT_TAG
    return html[:i] + SCRIPT_TAG + html[i:]


def install(app, log=None):
    from flask import jsonify, request  # noqa: PLC0415

    @app.before_request
    def _astra_chat_dedupe():  # noqa: ANN202
        if request.method != "POST" or request.path != "/chat":
            return None
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return None
        cid = data.get("client_id")
        if not cid:
            return None
        if seen_before(cid):
            if log is not None:
                log.info(f"[CHAT_SEND] resend of a message that already arrived (client_id {str(cid)[:12]}); "
                         f"not run twice, its reply comes from the first request")
            return jsonify({"status": "duplicate", "duplicate": True, "response": ""})
        return None

    @app.after_request
    def _astra_chat_send_script(resp):  # noqa: ANN001, ANN202
        try:
            if (request.path == "/" and resp.status_code == 200 and resp.mimetype == "text/html"
                    and not resp.direct_passthrough and not resp.is_streamed):
                body = resp.get_data(as_text=True)
                new = inject(body)
                if new != body:
                    resp.set_data(new)
        except Exception as e:  # noqa: BLE001 -- the page must still be served
            if log is not None:
                log.warn(f"[CHAT_SEND] script not attached: {type(e).__name__}: {e}")
        return resp

    if log is not None:
        log.info("[CHAT_SEND] on (fix172): chat page resends a browser-rejected message with a client_id; "
                 "duplicates are not run twice")
