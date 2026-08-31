"""Lipsync-only-for-TEXT-OUT + watch no-mouth pings."""
from __future__ import annotations

import py_compile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def patch_app() -> None:
    p = ROOT / "app.py"
    t = p.read_text(encoding="utf-8")
    old = '''def _record_utterance(text: str, *, as_chat: bool = False) -> None:
    """Store the latest Astra line and fan it out for vessel lipsync.

    as_chat=True also emits a dashboard chat `message` event (used by /chat).
    Vessel-only speech (command queue) only emits astra-say so the chat log
    is not polluted.
    """
    global _last_utterance, _last_utterance_ts
    if not text:
        return
    with _vessel_lock:
        _last_utterance = str(text)
        _last_utterance_ts = time.time()
    # Enqueue say so the vessel ActionQueue always drives mouth + speak pose.
    try:
        _enqueue_vessel_intent({"op": "say", "text": str(text)})
    except Exception:
        pass
    push_event("astra-say", {"text": str(text)})
    push_event("astra-intent", {"ops": [{"op": "say", "text": str(text)}]})
    if as_chat:
        push_event("message", {"sender": "astra", "text": str(text)})'''

    new = '''def _record_utterance(text: str, *, as_chat: bool = False, lipsync: bool | None = None) -> None:
    """Store Astra lines; mouth only for real user-facing TEXT OUT.

    HOTFIX 2026-08-03: lipsync only for chat replies (as_chat + lipsync),
    not vessel/command say, caretaker pulses, or watch health pings.

    as_chat=True emits dashboard chat message.
    lipsync defaults to as_chat. Pass lipsync=False on /chat for pings.
    """
    global _last_utterance, _last_utterance_ts
    if not text:
        return
    do_lipsync = bool(as_chat if lipsync is None else lipsync)
    raw = str(text)
    if raw.startswith("[CACHED") or raw.startswith("Cognitive error"):
        do_lipsync = False
    with _vessel_lock:
        if do_lipsync or as_chat:
            _last_utterance = raw
            _last_utterance_ts = time.time()
    if do_lipsync:
        try:
            _enqueue_vessel_intent({"op": "say", "text": raw, "lipsync": True})
        except Exception:
            pass
        push_event("astra-say", {"text": raw, "lipsync": True})
        push_event("astra-intent", {"ops": [{"op": "say", "text": raw, "lipsync": True}]})
    if as_chat:
        push_event("message", {"sender": "astra", "text": raw})'''

    if old not in t:
        raise SystemExit("record_utterance block missing")
    t = t.replace(old, new, 1)

    old2 = '''        # Vessel lipsync + dashboard chat message + SSE astra-say.
        _record_utterance(response, as_chat=True)
        last_interaction_time = time.time()

    return jsonify({"status": "success", "response": response})'''
    new2 = '''        # Mouth only for real replies. Client may send lipsync=false for pings.
        want_lipsync = data.get("lipsync")
        if want_lipsync is None:
            want_lipsync = True
        _record_utterance(response, as_chat=True, lipsync=bool(want_lipsync))
        last_interaction_time = time.time()

    return jsonify({"status": "success", "response": response})'''
    if old2 not in t:
        raise SystemExit("chat lipsync call missing")
    t = t.replace(old2, new2, 1)

    old3 = '''        if op.get("op") == "say" and op.get("text"):
            _record_utterance(str(op["text"]))
        stored.append(_enqueue_vessel_intent(op))'''
    new3 = '''        # vessel/command say: queue only — NOT mouth (TEXT OUT owns lipsync).
        if op.get("op") == "say" and op.get("text"):
            op = {**op, "lipsync": False}
        stored.append(_enqueue_vessel_intent(op))'''
    if old3 not in t:
        raise SystemExit("vessel_command say missing")
    t = t.replace(old3, new3, 1)

    # Speaking cognitive_state only when lipsync utterance is fresh
    old4 = '''        if utt and uts and (time.time() - float(uts)) < 12.0:
            cognitive_state = "speaking"'''
    # Keep as-is if still present — utterance only set when as_chat or lipsync now
    p.write_text(t, encoding="utf-8")
    print("OK app.py")


def patch_watch() -> None:
    p = ROOT / "runs" / "vessel_watch_3h.py"
    t = p.read_text(encoding="utf-8")
    old = '''                stc, bc = http_json("POST", base + "/chat", {
                    "text": f"Vessel watch ping {cycle}: please reply in one short sentence."
                }, timeout=120.0)'''
    new = '''                stc, bc = http_json("POST", base + "/chat", {
                    "text": f"Vessel watch ping {cycle}: please reply in one short sentence.",
                    "lipsync": False,
                }, timeout=120.0)'''
    if old not in t:
        raise SystemExit("watch chat block missing")
    p.write_text(t.replace(old, new, 1), encoding="utf-8")
    print("OK watch")


def patch_client_say_gate() -> None:
    """Ignore say ops marked lipsync:false on the vessel page."""
    p = ROOT / "static" / "js" / "astra_vessel_queue.mjs"
    t = p.read_text(encoding="utf-8")
    old = '''    if (op === "say") {
      const text = item.text || "";
      this.lastSpeech = text;
      if (api.say) api.say(text);
      if (api.setPose) api.setPose("speak");
      if (api.lookAtViewer) api.lookAtViewer(2.5);
      return;
    }'''
    new = '''    if (op === "say") {
      const text = item.text || "";
      // Mouth only when lipsync is true or omitted (true). Explicit false = no mouth.
      const doMouth = item.lipsync !== false;
      this.lastSpeech = text;
      if (doMouth && api.say) api.say(text);
      if (doMouth && api.setPose) api.setPose("speak");
      if (api.lookAtViewer) api.lookAtViewer(doMouth ? 2.5 : 1.2);
      // Non-mouth say finishes immediately (no isSpeaking wait).
      if (!doMouth) {
        this.current = null;
      }
      return;
    }'''
    if old not in t:
        raise SystemExit("queue say start missing")
    p.write_text(t.replace(old, new, 1), encoding="utf-8")
    print("OK vessel_queue")


def main() -> None:
    import os
    os.chdir(ROOT)
    patch_app()
    patch_watch()
    patch_client_say_gate()
    py_compile.compile(str(ROOT / "app.py"), doraise=True)
    print("ALL OK")


if __name__ == "__main__":
    main()
