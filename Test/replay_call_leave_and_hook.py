"""Replay of the 20 Oct 2026 00:31 voice call (Wren, 20 Oct 00:45, call-leave-and-hook package).

No model, no network, nothing live is written: her own side, people book and model are stubs, and the leave guard
reads a COPY of that night's call log written into a temp folder. Uses Test/fixtures/voice_call_20261020_0031.json
(her real composed drafts from the turn journal, the spoken lines and heard lines from the bridge call log, and the
two leave offers from voice-choice.sqlite3). Also scans the 19 Oct 17:27 / 22:16 fixtures for false positives.

    python Test/replay_call_leave_and_hook.py --root . --mode new --out replay_new.json
    --mode live : the voice switches live on 20 Oct 00:12 (this package's switches unset)
    --mode new  : live + ASTRA_VOICE_LEAVE_GUARD, TOPIC_STEER, REPEAT_FULL, NO_FAKE_ACTION, DROP_NAME_OPENER
"""
import argparse
import inspect
import json
import logging
import os
import sys
import tempfile
import types
from collections import deque
from pathlib import Path

LIVE = {"ASTRA_GROUP_HISTORY_NAMES": "1", "ASTRA_GROUP_ROSTER": "1", "ASTRA_VOICE_ABOUT_ME": "1",
        "ASTRA_VOICE_ADDRESS_SENTENCES": "1", "ASTRA_VOICE_CALL_LINES": "12", "ASTRA_VOICE_CALL_RESET": "1",
        "ASTRA_VOICE_CAP_CLEAN": "1", "ASTRA_VOICE_INVITE_PLAIN": "1", "ASTRA_VOICE_INVITE_SELF_STATE": "1",
        "ASTRA_VOICE_OWN_SIDE_DRIVE": "1", "ASTRA_VOICE_PLAIN_LINES": "1", "ASTRA_VOICE_PLAYBACK_RECEIPT": "1",
        "ASTRA_VOICE_REPAIR": "1", "ASTRA_VOICE_REPEAT_SHAPE": "1", "ASTRA_VOICE_REPEAT_SPOKEN": "1",
        "ASTRA_VOICE_ROSTER_RENAME": "1", "ASTRA_VOICE_SPEAK_ANSWER": "1", "ASTRA_VOICE_SPOKEN_CAP_CHARS": "320",
        "ASTRA_VOICE_STALE_CARRY": "1"}
PKG = {"ASTRA_VOICE_LEAVE_GUARD": "1", "ASTRA_VOICE_TOPIC_STEER": "1", "ASTRA_VOICE_REPEAT_FULL": "1",
       "ASTRA_VOICE_NO_FAKE_ACTION": "1", "ASTRA_VOICE_DROP_NAME_OPENER": "1"}
NEW = dict(LIVE, **PKG)
OWN = ("On my mind lately: rhythmic simulations in my workspace. What I am doing: layered pattern tests.")


class _Rec(logging.Handler):
    def __init__(self):
        super().__init__()
        self.lines = []

    def emit(self, record):
        self.lines.append(record.getMessage())


def _stubs():
    for name, attrs in (("memory_agent", {"runtime_identity_context": lambda: ""}),
                        ("given_names", {"called": lambda n: n}),
                        ("people", {"resolve": lambda n: n})):
        sys.modules[name] = types.SimpleNamespace(**attrs)


class _Model:
    def __init__(self):
        self.calls, self.systems = 0, []

    def query(self, *a, **k):
        self.calls += 1
        self.systems.append(k.get("system", ""))
        return ""          # a needed rewrite is MARKED (logged), never invented


def _calls(voice_lean, cap_chars, cap_reply, turns, session, rec):
    lines, out = deque(maxlen=voice_lean.call_lines_max()), []
    for r in turns:
        lines.append({"who": "him", "name": "Jaspie", "text": r["heard"]})
        rec.lines.clear()
        v = voice_lean.payload(list(lines))
        v["previous"] = voice_lean.recent(session) if voice_lean.no_repeat_on() else []
        v["speaker"], v["speaker_display"] = "Jaspie", "Jaspie"
        if voice_lean.group_roster_on():
            v["roster"], v["said_reason"] = ["Jaspie"], "they said my name"
        if voice_lean.repair_on():
            voice_lean.repair(v, session, r["heard"])
        model = _Model()
        receipts = [] if not r.get("tool_receipts") else [{"success": True}] * int(r["tool_receipts"])
        with voice_lean.use(v):
            prompt = voice_lean.prompt_block()
            if "receipts" in inspect.signature(voice_lean.check_and_rewrite).parameters:
                reply = voice_lean.check_and_rewrite(model, r["heard"], r["composed"], receipts=receipts)
            else:                                  # the original file (switches-off identity check)
                reply = voice_lean.check_and_rewrite(model, r["heard"], r["composed"])
            directive = voice_lean.reply_directive(v)
        spoken = cap_chars(cap_reply(str(reply or "").strip()))
        if voice_lean.no_repeat_on():
            voice_lean.remember(session, spoken)
        if voice_lean.repair_on():
            voice_lean.note_reply(session, reply, spoken)
        lines.append({"who": "her", "name": "Astra", "text": spoken})
        out.append({"turn": r.get("turn"), "heard": r["heard"], "spoken_that_night": r.get("spoken", ""),
                    "spoken": spoken, "rewrite_asked": model.calls, "prompt": prompt, "directive": directive, "steer": [list(s) for s in v.get("steer") or []],
                    "steer_in_prompt": "I keep coming back to" in prompt,
                    "no_fake_line_in_prompt": "WHAT I SAY I AM DOING" in prompt,
                    "log": [l for l in rec.lines if any(t in l for t in ("NO_REPEAT", "TOPIC_STEER", "NO_FAKE", "REWRITE"))]})
    return out


def _leave(root_fx, offers):
    try:
        import voice_leave_guard  # noqa: PLC0415
    except ImportError:
        return [{"choice_id": o["choice_id"][:8], "presented_at": o.get("presented_at"), "status_that_night": o.get("status"),
                 "blocked": "n/a (no voice_leave_guard.py)", "prompt_facts": "", "blocked_if_quiet_120s": "n/a",
                 "blocked_if_nobody_there": "n/a"} for o in offers]
    out = []
    with tempfile.TemporaryDirectory(prefix="wren_leave_") as tmp:
        calls = Path(tmp) / "astra_workspace" / "discord" / "voice" / "calls"
        calls.mkdir(parents=True)
        for o in offers:
            at = o.get("presented_at") or o["created_at"]
            rows = [r for r in root_fx["call_log"] if float(r.get("t", 0)) <= at]
            (calls / (root_fx["call_id"] + ".jsonl")).write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
            out.append({"choice_id": o["choice_id"][:8], "presented_at": at, "status_that_night": o.get("status"),
                        "blocked": voice_leave_guard.blocks_leave(o, now=at, root=tmp),
                        "prompt_facts": voice_leave_guard.room_facts(o, now=at, root=tmp),
                        "blocked_if_quiet_120s": voice_leave_guard.blocks_leave(o, now=at + 120, root=tmp),
                        "blocked_if_nobody_there": voice_leave_guard.blocks_leave(dict(o, humans=[]), now=at, root=tmp)})
    return out


def replay(root, mode):
    for k in list(os.environ):
        if k.startswith("ASTRA_VOICE_") or k.startswith("ASTRA_GROUP_"):
            del os.environ[k]
    os.environ["ASTRA_LOG_BRIDGE"] = "0"
    os.environ.update({"live": LIVE, "new": NEW}[mode])
    sys.path.insert(0, str(root))
    _stubs()
    import voice_lean  # noqa: PLC0415
    from discord_voice_text import cap_chars, cap_reply  # noqa: PLC0415
    voice_lean.own_side = lambda: OWN
    rec = _Rec()
    for name in ("VOICE_LEAN", "VOICE_LEAVE_GUARD"):
        lg = logging.getLogger(name)
        lg.addHandler(rec)
        lg.setLevel(logging.INFO)
        lg.propagate = False
    fx_dir = Path(root) / "Test" / "fixtures"
    tonight = json.loads((fx_dir / "voice_call_20261020_0031.json").read_text(encoding="utf-8"))
    out = {"mode": mode, "tonight": _calls(voice_lean, cap_chars, cap_reply, tonight["turns"], "c-2026-10-20-0031", rec),
           "leave_offers": _leave(tonight, tonight["leave_offers"]), "other_calls": {}}
    for name in ("voice_call_20261019_1727.json", "voice_call_20261019_2216.json"):
        p = fx_dir / name
        if not p.exists():
            continue
        rows = json.loads(p.read_text(encoding="utf-8"))
        turns = [{"turn": r.get("turn"), "heard": r.get("request") or r["heard"], "composed": r["composed"],
                  "spoken": r.get("spoken", "")} for r in rows]
        res = _calls(voice_lean, cap_chars, cap_reply, turns, p.stem, rec)
        out["other_calls"][p.stem] = {"turns": len(res),
                                      "same_point": [t["turn"] for t in res if any("same point" in l for l in t["log"])],
                                      "fake_action": [t["turn"] for t in res if any("NO_FAKE" in l for l in t["log"])],
                                      "steered_turns": sum(1 for t in res if t["steer"])}
    return out


def summary(out):
    t = out["tonight"]
    lines = ["mode %s" % out["mode"]]
    for o in out["leave_offers"]:
        lines.append("leave offer %s presented %s (that night: %s): blocked=%r; quiet+120s blocked=%r; nobody there blocked=%r"
                     % (o["choice_id"], o["presented_at"], o["status_that_night"], o["blocked"],
                        o["blocked_if_quiet_120s"], o["blocked_if_nobody_there"]))
        lines.append("   prompt facts: " + (o["prompt_facts"] or "(none: old line 'no human is speaking')"))
    for r in t:
        flags = []
        if r["steer"]:
            flags.append("STEER " + "; ".join('"%s" %d/%d' % tuple(s) for s in r["steer"]))
        flags += r["log"]
        lines.append("turn %2s: %s" % (r["turn"], r["spoken"][:90]))
        for f in flags:
            lines.append("          " + f[:200])
    lines.append("openers 'Jasper,' spoken: %d of %d" % (sum(1 for r in t if r["spoken"].lower().startswith(("jasper,", "jaspie,"))), len(t)))
    for k, v in out["other_calls"].items():
        lines.append("%s: %d turns; same-point rewrites at turns %s; fake-action rewrites at turns %s; steered turns %d"
                     % (k, v["turns"], v["same_point"], v["fake_action"], v["steered_turns"]))
    return "\n".join(lines)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=".")
    ap.add_argument("--mode", choices=("live", "new"), default="new")
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    res = replay(Path(a.root).resolve(), a.mode)
    if a.out:
        Path(a.out).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print(summary(res))
