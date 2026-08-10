#!/usr/bin/env python3
"""3-hour vessel caretaker: exercise mood, speech, health; log issues; self-heal restarts.

Watches vessel_dev (8099) and app.py (5000). Does not block on questions.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOG = ROOT / "runs" / "vessel_watch_3h.log"
STATE = ROOT / "runs" / "vessel_watch_3h_state.json"
DURATION_S = 3 * 60 * 60
INTERVAL_S = 45

HOSTS = [
    ("vessel_dev", "http://127.0.0.1:8099"),
    ("app", "http://127.0.0.1:5000"),
]

SAY_LINES = [
    "Hello Jasper. Please watch my mouth shape these words as I speak.",
    "Warm mood opens my face while I say A E I O U slowly and clearly.",
    "Curiosity lifts my brows while I talk about new ideas and plans.",
    "Vowels A E I O U should open and close my mouth in readable order.",
    "Thinking softens my gaze while I form a careful, friendly answer.",
    "I am happy to see you. Smile and speech should move together now.",
    "Box counting is fine later. Right now I am practicing clear lipsync.",
]

MOODS = [
    {"valence": 0.7, "arousal": 0.55, "curiosity": 0.7, "tone": "buoyant", "cognitive_state": "idle"},
    {"valence": 0.3, "arousal": 0.35, "curiosity": 0.8, "tone": "warm", "cognitive_state": "thinking"},
    {"valence": 0.2, "arousal": 0.5, "curiosity": 0.5, "tone": "warm", "cognitive_state": "speaking"},
    {"valence": -0.2, "arousal": 0.2, "curiosity": 0.3, "tone": "subdued", "cognitive_state": "idle"},
    {"valence": 0.5, "arousal": 0.4, "curiosity": 0.55, "tone": "warm", "cognitive_state": "idle"},
]


def log(msg: str) -> None:
    line = f"[{datetime.now(timezone.utc).strftime('%H:%M:%S')}] {msg}"
    print(line, flush=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(line + "\n")


def http_json(method: str, url: str, body: dict | None = None, timeout: float = 8.0):
    data = None
    headers = {}
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read().decode("utf-8", errors="replace")
            try:
                return r.status, json.loads(raw) if raw else {}
            except json.JSONDecodeError:
                return r.status, {"_raw": raw[:200]}
    except urllib.error.HTTPError as e:
        return e.code, {"error": str(e)}
    except Exception as e:
        return 0, {"error": str(e)}


def probe(name: str, base: str, cycle: int) -> dict:
    out = {"host": name, "base": base, "ok": False, "notes": []}
    # health / root
    if name == "vessel_dev":
        st, body = http_json("GET", base + "/dev/health")
        out["health"] = body
        out["ok"] = st == 200 and body.get("status") == "ok"
    else:
        st, body = http_json("GET", base + "/state", timeout=12.0)
        out["state_status"] = st
        out["ok"] = st == 200
        if st == 200 and isinstance(body, dict):
            out["mood"] = body.get("mood")
            out["speech"] = (body.get("speech") or body.get("last_utterance") or "")[:80]
            out["vessel"] = body.get("vessel")

    st2, body2 = http_json("GET", base + "/state", timeout=10.0)
    out["state_http"] = st2
    if st2 == 200 and isinstance(body2, dict):
        out["state_ok"] = True
        m = body2.get("mood") or {}
        out["notes"].append(
            f"mood v={m.get('valence')} a={m.get('arousal')} c={m.get('curiosity')} cog={body2.get('cognitive_state') or m.get('cognitive_state')}"
        )

    # Exercise mood + say on vessel_dev always; on app only if up
    if out["ok"] or st2 == 200:
        mood = MOODS[cycle % len(MOODS)]
        if name == "vessel_dev":
            http_json("POST", base + "/dev/mood", mood)
            line = SAY_LINES[cycle % len(SAY_LINES)]
            http_json("POST", base + "/dev/say", {"text": line})
            out["notes"].append(f"said: {line[:50]}")
            out["notes"].append(f"mood_set: {mood.get('tone')}/{mood.get('cognitive_state')}")
            # occasional gesture chain
            if cycle % 5 == 0:
                http_json("POST", base + "/vessel/command", {
                    "ops": [
                        {"op": "pose", "id": "wave", "hold": 1.0},
                        {"op": "say", "text": "Waving while I talk — mouth and hand together."},
                        {"op": "clearPose"},
                    ]
                })
                out["notes"].append("queued wave+say chain")
            if cycle % 7 == 0:
                http_json("POST", base + "/vessel/interact", {"kind": "nod", "intensity": 0.6})
                out["notes"].append("interact nod")
        else:
            # app: health via /state only. Do NOT POST Vessel watch pings to
            # /chat as the user — that polluted chat_history and burned think()
            # (live 2026-08-05: "Vessel watch ping 7: hello! I am Astra...").
            # Optional rare caretaker ping (marked internal) every 9 cycles.
            st_state, body = http_json("GET", base + "/state", timeout=15.0)
            out["state_status"] = st_state
            if st_state == 200 and isinstance(body, dict):
                cog = body.get("cognitive_state") or (body.get("mood") or {}).get("cognitive_state")
                out["notes"].append(f"state_ok cog={cog}")
            else:
                out["notes"].append(f"state_fail: {body}")
            if cycle % 9 == 0:
                stc, bc = http_json("POST", base + "/chat", {
                    "text": f"Vessel watch ping {cycle}: please reply in one short sentence.",
                    "lipsync": False,
                    "caretaker": True,
                    "internal": True,
                }, timeout=30.0)
                out["chat_status"] = stc
                if stc == 200 and isinstance(bc, dict):
                    out["notes"].append(
                        f"caretaker: {(bc.get('response') or '')[:60]} skip={bc.get('skipped_think')}"
                    )
                else:
                    out["notes"].append(f"caretaker_fail: {bc}")

    return out


def main() -> None:
    LOG.write_text("", encoding="utf-8")
    start = time.time()
    end = start + DURATION_S
    cycle = 0
    fails = {"vessel_dev": 0, "app": 0}
    log(f"vessel_watch_3h START duration={DURATION_S}s interval={INTERVAL_S}s")
    log(f"targets: {[h[1] for h in HOSTS]}")

    while time.time() < end:
        cycle += 1
        remaining = int(end - time.time())
        log(f"--- cycle {cycle} remaining={remaining//60}m{remaining%60}s ---")
        snap = {"cycle": cycle, "ts": time.time(), "hosts": {}}
        for name, base in HOSTS:
            try:
                r = probe(name, base, cycle)
                snap["hosts"][name] = r
                if r.get("ok") or r.get("state_ok"):
                    fails[name] = 0
                    log(f"OK {name}: {'; '.join(r.get('notes') or ['up'])}")
                else:
                    fails[name] += 1
                    log(f"DOWN {name}: {r}")
            except Exception as e:
                fails[name] += 1
                log(f"EXC {name}: {e}")
                snap["hosts"][name] = {"error": str(e)}

        STATE.write_text(json.dumps(snap, indent=2), encoding="utf-8")
        # sleep in chunks so we can exit cleanly near deadline
        slept = 0
        while slept < INTERVAL_S and time.time() < end:
            time.sleep(min(10, INTERVAL_S - slept))
            slept += 10

    log(f"vessel_watch_3h DONE cycles={cycle} fails={fails}")
    STATE.write_text(json.dumps({
        "done": True, "cycles": cycle, "fails": fails, "ended": time.time()
    }, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
