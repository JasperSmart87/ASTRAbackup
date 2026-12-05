"""ASTRA_NET_BUDGET (fix173, Wren for Jasper, 30 Nov 2026; only "1" = on).

Live 30 Nov 2026: Jasper's Chrome held all 6 of its connections to 127.0.0.1:5000 (one /stream plus five that were
constantly busy), and twice his chat message failed with "Couldn't reach Astra" while her body page kept posting.
The body page polls /state and /api/life/status every 2.5 s with setInterval and never checks whether the last poll
came back; when /state took 4-10 s, py-spy showed five /state requests running at once. A chat POST then waits for a
free connection behind them.

With the switch on:
  * every Astra page ("/", "/vessel", the Glass Mind and paper pages) gets /static/js/astra_net_budget.js first in
    <head>. It wraps window.fetch: a GET to a URL that is already in flight from that page shares the answer instead
    of opening another connection (skip-if-in-flight for every poller), and all pages in the tab together keep at
    most BG_MAX (3) background requests open; the rest wait their turn in order. POST /chat is never queued or
    shared, so with /stream (1) and the body worker (1) at most 5 of Chrome's 6 are ever taken by background work;
  * the server counts the requests it is answering at the same moment (not /stream) and writes one [NET] line per
    minute with traffic: the most at once and which paths they were; GET /api/net_budget/stats returns the same and
    the pages' own counts (sent by each page once a minute to POST /api/net_budget/client).
Off: app.py never imports this module; pages and requests are exactly as before.
"""
import collections
import re
import threading
import time

SCRIPT_TAG = '<script src="/static/js/astra_net_budget.js?v=173" data-astra-net="1"></script>'
PAGES = ("/", "/vessel", "/omega/glassmind", "/omega/paper.html")
SKIP_PATHS = ("/stream",)
_HEAD = re.compile(r"<head(\s[^>]*)?>", re.I)


def inject(html):
    if 'data-astra-net="1"' in html:
        return html
    m = _HEAD.search(html)
    if not m:
        return SCRIPT_TAG + html
    return html[:m.end()] + SCRIPT_TAG + html[m.end():]


class Counter:
    def __init__(self):
        self.lock = threading.Lock()
        self.inflight = collections.Counter()
        self.now_n = 0
        self.minute = self._fresh()
        self.history = collections.deque(maxlen=30)
        self.clients = collections.deque(maxlen=60)

    @staticmethod
    def _fresh():
        return {"start": time.time(), "max": 0, "at_max": {}, "requests": 0, "paths": collections.Counter()}

    def enter(self, path):
        with self.lock:
            self.inflight[path] += 1
            self.now_n += 1
            m = self.minute
            m["requests"] += 1
            m["paths"][path] += 1
            if self.now_n > m["max"]:
                m["max"] = self.now_n
                m["at_max"] = dict(+self.inflight)

    def leave(self, path):
        with self.lock:
            self.inflight[path] -= 1
            self.now_n -= 1

    def roll(self, now=None):
        """Close the minute if it is over; return the closed summary (or None)."""
        now = time.time() if now is None else now
        with self.lock:
            m = self.minute
            if now - m["start"] < 60.0:
                return None
            self.minute = self._fresh()
            self.minute["max"] = self.now_n
            self.minute["at_max"] = dict(+self.inflight)
            out = {"start": round(m["start"], 1), "max": m["max"], "at_max": m["at_max"],
                   "requests": m["requests"], "top": m["paths"].most_common(6)}
            self.history.append(out)
            return out

    def snapshot(self):
        with self.lock:
            return {"now": self.now_n, "inflight": dict(+self.inflight),
                    "this_minute_max": self.minute["max"], "this_minute_at_max": self.minute["at_max"],
                    "minutes": list(self.history), "pages": list(self.clients)}


class Middleware:
    def __init__(self, wsgi_app, counter, log=None):
        self.wsgi_app, self.counter, self.log = wsgi_app, counter, log

    def __call__(self, environ, start_response):
        path = environ.get("PATH_INFO") or "/"
        if path in SKIP_PATHS:
            return self.wsgi_app(environ, start_response)
        c = self.counter
        c.enter(path)
        closed = c.roll()
        if closed and closed["requests"] and self.log is not None:
            top = ", ".join(f"{p} {n}" for p, n in closed["top"])
            self.log.info(f"[NET] last minute: {closed['requests']} requests, most at once {closed['max']} "
                          f"({closed['at_max']}); busiest: {top}")
        try:
            it = self.wsgi_app(environ, start_response)
        except BaseException:
            c.leave(path)
            raise
        return _Closing(it, lambda: c.leave(path))


class _Closing:
    """Frees the count when the body has been sent OR close() is called, whichever comes first. Werkzeug's dev
    server skips close() when draining the request body raises (a client that went away), which left counts
    behind live on 30 Nov 2026; the end of iteration always runs."""

    def __init__(self, it, on_close):
        self.it, self.on_close, self.done = it, on_close, False

    def _finish(self):
        if not self.done:
            self.done = True
            self.on_close()

    def __iter__(self):
        try:
            for chunk in self.it:
                yield chunk
        finally:
            self._finish()

    def close(self):
        try:
            if hasattr(self.it, "close"):
                self.it.close()
        finally:
            self._finish()


COUNTER = Counter()


def install(app, log=None):
    from flask import jsonify, request  # noqa: PLC0415

    app.wsgi_app = Middleware(app.wsgi_app, COUNTER, log)

    @app.route("/api/net_budget/stats", methods=["GET"])
    def _astra_net_stats():  # noqa: ANN202
        return jsonify(COUNTER.snapshot())

    @app.route("/api/net_budget/client", methods=["POST"])
    def _astra_net_client():  # noqa: ANN202
        d = request.get_json(silent=True) or {}
        keep = {k: d.get(k) for k in ("page", "max_active", "max_queued", "shared", "queued", "sent",
                                      "longest_wait_ms", "priority") if k in d}
        keep["at"] = round(time.time(), 1)
        with COUNTER.lock:
            COUNTER.clients.append(keep)
        return jsonify({"ok": True})

    @app.after_request
    def _astra_net_script(resp):  # noqa: ANN001, ANN202
        try:
            if (request.path in PAGES and resp.status_code == 200 and resp.mimetype == "text/html"
                    and not resp.direct_passthrough and not resp.is_streamed):
                body = resp.get_data(as_text=True)
                new = inject(body)
                if new != body:
                    resp.set_data(new)
        except Exception as e:  # noqa: BLE001 -- the page must still be served
            if log is not None:
                log.warn(f"[NET] budget script not attached: {type(e).__name__}: {e}")
        return resp

    if log is not None:
        log.info("[NET] budget on (fix173): pages share in-flight GETs and keep at most 3 background requests; "
                 "POST /chat is never queued; [NET] lines count requests answered at once")
