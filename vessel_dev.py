"""vessel_dev.py - standalone dev server for the 3D vessel page.

Serves exactly the surface `templates/vessel.html` + `static/js/*` need
(`/vessel`, `/state`, `/stream`, `/vessel/interact`, `/vessel/command`)
without booting the ASTRA brain, so gait/animation work can be iterated
and measured in seconds instead of minutes.

Run:  python vessel_dev.py [--port 8099]
Then: http://127.0.0.1:8099/vessel?debug=1

Extra dev-only endpoints (not present in app.py, prefixed /dev/):
  POST /dev/mood   {valence,arousal,curiosity,cognitive_state}
  POST /dev/say    {text}
  POST /dev/ops    {ops:[...]}     - same payload shape as /vessel/command
  GET  /dev/health
"""

from __future__ import annotations

import argparse
import json
import queue as queue_module
import threading
import time
from collections import deque

from flask import Flask, Response, jsonify, render_template, request, stream_with_context

app = Flask(__name__)

_lock = threading.Lock()
_mood = {
    "valence": 0.25,
    "arousal": 0.15,
    "curiosity": 0.45,
    "tone": "warm",
    "cognitive_state": "idle",
}
_last_utterance = ""
# Mirrors app.py: the line the MOUTH may speak, kept apart from the line the
# chat DISPLAYS, so scripted vessel speech cannot reach her lips via /state.
_last_lipsync_text = ""
_intent_id = 0
_intents: "deque[dict]" = deque(maxlen=16)
_last_interact: dict = {}
_subscribers: "list[queue_module.Queue]" = []


# Longest utterance the vessel bus will carry. A `say` op is stored, pushed over
# SSE to every connected client, AND returned in every /state poll, so an
# unbounded text is amplified per-client per-poll. Limit-test 2026-08-03 accepted
# a 200,000-character say with a 200. Real speech is a couple of hundred chars.
MAX_UTTERANCE_CHARS = 2000


def _push_event(event_type: str, data: dict) -> None:
    payload = {"type": event_type, "data": data, "ts": time.time()}
    with _lock:
        subs = list(_subscribers)
    for q in subs:
        try:
            q.put_nowait(payload)
        except queue_module.Full:
            pass


def _enqueue_intent(op: dict) -> dict:
    global _intent_id
    with _lock:
        _intent_id += 1
        rec = dict(op)
        rec["id"] = f"dev{_intent_id}"
        rec["ts"] = time.time()
        _intents.append(rec)
    return rec


@app.route("/")
def index():
    return (
        "<h1>vessel_dev</h1>"
        "<p><a href='/vessel?debug=1'>/vessel?debug=1</a></p>"
        "<p><a href='/static/vessel_selftest.html'>/static/vessel_selftest.html</a></p>"
    )


@app.route("/vessel")
def vessel():
    return render_template("vessel.html")


@app.route("/state", methods=["GET"])
def state():
    with _lock:
        mood = dict(_mood)
        speech = _last_utterance
        intents = list(_intents)
        interact = dict(_last_interact)
    return jsonify({
        "mood": mood,
        "cognitive_state": mood.get("cognitive_state", "idle"),
        # gated: only user-facing speech drives the mouth
        "speech": _last_lipsync_text,
        "vessel": {"intents": intents, "interact": interact,
                   "action": mood.get("cognitive_state", "idle")},
    })


@app.route("/stream")
def stream():
    q: "queue_module.Queue" = queue_module.Queue(maxsize=64)
    with _lock:
        _subscribers.append(q)

    @stream_with_context
    def gen():
        try:
            while True:
                try:
                    item = q.get(timeout=10.0)
                except queue_module.Empty:
                    item = {"type": "ping", "ts": time.time()}
                yield f"data: {json.dumps(item)}\n\n"
        finally:
            with _lock:
                if q in _subscribers:
                    _subscribers.remove(q)

    return Response(gen(), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.route("/vessel/interact", methods=["POST"])
def vessel_interact():
    global _last_interact
    data = request.get_json(silent=True) or {}
    kind = str(data.get("kind") or "fist_bump").strip().lower()
    try:
        intensity = float(data.get("intensity", 0.7))
    except (TypeError, ValueError):
        intensity = 0.7
    intensity = max(0.0, min(1.0, intensity))
    rec = {"kind": kind, "intensity": intensity, "ts": time.time()}
    with _lock:
        _last_interact = rec
    _push_event("astra-interact", rec)
    return jsonify({"status": "ok", "interact": rec})


@app.route("/vessel/command", methods=["POST"])
def vessel_command():
    global _last_utterance
    data = request.get_json(silent=True) or {}
    ops = data.get("ops")
    if not ops and data.get("op"):
        ops = [data]
    if not isinstance(ops, list) or not ops:
        return jsonify({"error": "Need ops list or single op"}), 400
    stored = []
    for raw in ops[:8]:
        if not isinstance(raw, dict) or not raw.get("op"):
            continue
        op = dict(raw)
        if op.get("op") == "interact" and not op.get("kind"):
            op["kind"] = "fist_bump"
        if op.get("op") == "say" and op.get("text"):
            # Scripted vessel speech: queued, but NOT user-facing, so no mouth.
            op["lipsync"] = bool(op.get("lipsync"))
            op["text"] = str(op["text"])[:MAX_UTTERANCE_CHARS]
            with _lock:
                _last_utterance = str(op["text"])
        stored.append(_enqueue_intent(op))
    _push_event("astra-intent", {"ops": stored})
    return jsonify({"status": "ok", "intents": stored})


@app.route("/dev/mood", methods=["POST"])
def dev_mood():
    data = request.get_json(silent=True) or {}
    with _lock:
        for k in ("valence", "arousal", "curiosity", "tone", "cognitive_state"):
            if k in data:
                _mood[k] = data[k]
        mood = dict(_mood)
    _push_event("astra-mood", {"mood": mood})
    return jsonify({"status": "ok", "mood": mood})


@app.route("/dev/say", methods=["POST"])
def dev_say():
    global _last_lipsync_text
    global _last_utterance
    data = request.get_json(silent=True) or {}
    text = str(data.get("text") or "").strip()[:MAX_UTTERANCE_CHARS]
    if not text:
        return jsonify({"error": "empty text"}), 400
    with _lock:
        _last_utterance = text
        _last_lipsync_text = text
        # Brief speaking cognitive state so vessel face/posture match talk.
        _mood["cognitive_state"] = "speaking"
        mood = dict(_mood)
    _push_event("astra-mood", {"mood": mood})
    # Mirror app.py's contract: /dev/say stands in for a reply TO THE USER, so
    # it is the one dev path that is allowed to move her mouth.
    _push_event("astra-say", {"text": text, "lipsync": True})
    _enqueue_intent({"op": "say", "text": text, "lipsync": True})
    _push_event("astra-intent", {"ops": [{"op": "say", "text": text, "lipsync": True}]})
    return jsonify({"status": "ok", "text": text, "mood": mood})


@app.route("/dev/ops", methods=["POST"])
def dev_ops():
    return vessel_command()


@app.route("/dev/save", methods=["POST"])
def dev_save():
    """Persist a lab capture: PNG data URL or plain JSON/text probe."""
    import base64
    import json as _json
    import os
    import re

    data = request.get_json(silent=True) or {}
    name = str(data.get("name") or "").strip()
    url = str(data.get("dataUrl") or "")
    text_body = data.get("text")
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", name):
        return jsonify({"error": "bad name"}), 400
    out_dir = os.environ.get("VESSEL_CAPTURE_DIR") or os.path.join(os.getcwd(), "_captures")
    os.makedirs(out_dir, exist_ok=True)
    if text_body is not None:
        path = os.path.join(out_dir, name if "." in name else name + ".json")
        raw = text_body if isinstance(text_body, str) else _json.dumps(text_body)
        with open(path, "w", encoding="utf-8") as f:
            f.write(raw)
        return jsonify({"status": "ok", "path": path, "bytes": len(raw)})
    if not url.startswith("data:image/png;base64,"):
        return jsonify({"error": "expected a base64 PNG data URL or text"}), 400
    raw = base64.b64decode(url.split(",", 1)[1])
    path = os.path.join(out_dir, name if name.endswith(".png") else name + ".png")
    with open(path, "wb") as f:
        f.write(raw)
    return jsonify({"status": "ok", "path": path, "bytes": len(raw)})


@app.route("/dev/health", methods=["GET"])
def dev_health():
    with _lock:
        return jsonify({"status": "ok", "subscribers": len(_subscribers),
                        "intents": len(_intents), "mood": dict(_mood)})


def main() -> None:
    ap = argparse.ArgumentParser(description="Astra vessel dev server")
    ap.add_argument("--port", type=int, default=8099)
    ap.add_argument("--host", default="127.0.0.1")
    args = ap.parse_args()
    print(f"[vessel_dev] http://{args.host}:{args.port}/vessel?debug=1")
    app.run(host=args.host, port=args.port, threaded=True, debug=False, use_reloader=False)


if __name__ == "__main__":
    main()
