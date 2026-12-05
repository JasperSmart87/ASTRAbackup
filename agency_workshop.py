"""agency_workshop.py -- fix178 (Wren for Jasper, 30 Nov 2026). Agency workshop trials: was that movement me?

Sage's agency plan, step 2 (30 Nov 2026): mixed trials -- moves she makes herself, moves Jasper drives, and her own
moves with the feedback delayed (0/100/200/400 ms) or turned off-angle -- after each of which she answers
"me", "not me" or "unsure" from what she senses, with the command records hidden. The point is a measured sense of
agency (does "me" fall off with delay? is she unsure where she should be?), not a pass mark.

ASTRA_AGENCY_WORKSHOP (OFF unless exactly "1"; meant for a workshop copy, never the everyday tree switched on):
  * world_state.command applies the open trial's perturbation to the move before it is sent:
      delay_ms -- the move is held that long before dispatch, so what she feels lags what she chose;
      angle_deg -- 2-D stick vectors (x, y) in the move are rotated, and numeric yaw/heading/turn/angle/deg fields
                   are offset, so the body goes a little off from what she chose.
    Trials are only open while data/agency_workshop/current.json says so (written by the runner below).
  * read_body hides command records while workshop mode is on: the action list, who requested a move, sources and
    command ids (detail=command is withheld). Her sensations, efference and timing are left as they are.
  * her tool agency_answer(answer = me | not_me | unsure, why?) records her answer against the open trial. She is
    not told the trial's kind until the session ends (score prints it for Jasper).
Runner (Jasper, at the workshop): python agency_workshop.py plan --n 24 ; python agency_workshop.py run ;
python agency_workshop.py score. Results go to data/agency_workshop/{plan.json, trials.jsonl, answers.jsonl,
results.json}; tools/growth_suite.py reads results.json for its agency rows.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import random
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

SW = "ASTRA_AGENCY_WORKSHOP"
DELAYS_MS = (0, 100, 200, 400)
ANGLES_DEG = (15, 30)
ANSWERS = ("me", "not_me", "unsure")
TRIAL_S = 90.0                      # an open trial expires after this
WHY_CHARS = 200                     # [CharLim=200] her reason as kept
HIDE_KEYS = {"source", "actor", "command_id", "deliberate_model_choice", "publisher_id", "requested_by",
             "action_requested_this_turn", "actions", "outbox"}
ANGLE_KEYS = ("yaw", "heading", "turn", "angle", "deg", "degrees")
ROOT = Path(__file__).resolve().parent
JASPER_MOVES = ("look left", "look right", "LS up 0.5s", "LS down 0.5s", "LS left 0.5s", "LS right 0.5s")


def on() -> bool:
    return os.environ.get(SW, "0") == "1"


def wdir() -> Path:
    p = os.environ.get("ASTRA_AGENCY_WORKSHOP_DIR")
    return Path(p) if p else ROOT / "data" / "agency_workshop"


def _jl(name: str) -> List[Dict[str, Any]]:
    out = []
    try:
        with (wdir() / name).open(encoding="utf-8") as fh:
            for ln in fh:
                try:
                    out.append(json.loads(ln))
                except ValueError:
                    pass
    except OSError:
        pass
    return out


def _append(name: str, row: Dict[str, Any]) -> None:
    wdir().mkdir(parents=True, exist_ok=True)
    with (wdir() / name).open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


# ---------------------------------------------------------------- plan
def plan(n: int = 24, seed: Optional[int] = None) -> List[Dict[str, Any]]:
    """A balanced, shuffled schedule. Half her own moves split over the delays and angles, a quarter Jasper-driven
    (no perturbation), a quarter own moves with no perturbation as the anchor."""
    rng = random.Random(seed)
    conds = ([{"kind": "own", "delay_ms": d, "angle_deg": 0} for d in DELAYS_MS]
             + [{"kind": "own", "delay_ms": 0, "angle_deg": a} for a in ANGLES_DEG]
             + [{"kind": "jasper", "delay_ms": 0, "angle_deg": 0}] * 2)
    trials = [dict(conds[i % len(conds)]) for i in range(max(1, n))]
    rng.shuffle(trials)
    for i, t in enumerate(trials):
        t["id"] = f"t{i + 1:02d}-{uuid.uuid4().hex[:4]}"
        t["n"] = i + 1
    return trials


# ---------------------------------------------------------------- current trial
def current(now: Optional[float] = None) -> Optional[Dict[str, Any]]:
    now = time.time() if now is None else now
    try:
        t = json.loads((wdir() / "current.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(t, dict) or not t.get("open") or now > float(t.get("until") or 0):
        return None
    return t


def open_trial(t: Dict[str, Any], now: Optional[float] = None) -> Dict[str, Any]:
    now = time.time() if now is None else now
    row = {**t, "open": True, "opened": now, "until": now + TRIAL_S, "perturbed": 0}
    wdir().mkdir(parents=True, exist_ok=True)
    (wdir() / "current.json").write_text(json.dumps(row), encoding="utf-8")
    return row


def close_trial() -> None:
    try:
        (wdir() / "current.json").write_text(json.dumps({"open": False}), encoding="utf-8")
    except OSError:
        pass


def _rotate(obj: Any, deg: float) -> Any:
    if isinstance(obj, list):
        return [_rotate(v, deg) for v in obj]
    if not isinstance(obj, dict):
        return obj
    out = {k: _rotate(v, deg) for k, v in obj.items()}
    x, y = out.get("x"), out.get("y")
    if all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (x, y)):
        r = math.radians(deg)
        out["x"] = round(x * math.cos(r) - y * math.sin(r), 4)
        out["y"] = round(x * math.sin(r) + y * math.cos(r), 4)
    for k in ANGLE_KEYS:
        v = out.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            out[k] = round(v + deg, 3)
    return out


def perturb(action: str, identity: Any, payload: Any, *, sleep=time.sleep) -> Any:
    """Called by world_state.command (fix178 patch). Returns the payload to send; may sleep for the delay."""
    if not on():
        return payload
    t = current()
    if not t:
        return payload
    if float(t.get("angle_deg") or 0) and payload is not None:
        payload = _rotate(payload, float(t["angle_deg"]))
    d = float(t.get("delay_ms") or 0)
    if d > 0:
        sleep(min(d, 2000) / 1000.0)
    try:
        _append("perturbed.jsonl", {"trial": t.get("id"), "at": time.time(), "action": str(action)[:20],
                                    "delay_ms": d, "angle_deg": t.get("angle_deg") or 0})
    except OSError:
        pass
    return payload


# ---------------------------------------------------------------- hiding command records
def withhold(res: Any) -> Any:
    """read_body's result with command records taken out. None (a detail=command read) becomes a notice."""
    note = "workshop: command records are hidden during agency trials; answer from what you sensed"
    if res is None:
        return {"withheld": note}

    def strip(o):
        if isinstance(o, dict):
            return {k: strip(v) for k, v in o.items() if k not in HIDE_KEYS}
        if isinstance(o, list):
            return [strip(v) for v in o]
        return o
    out = strip(res)
    if isinstance(out, dict):
        out["workshop"] = note
    return out


# ---------------------------------------------------------------- her answer
def answer(ans: str, why: str = "", now: Optional[float] = None) -> Dict[str, Any]:
    now = time.time() if now is None else now
    a = str(ans or "").strip().lower().replace(" ", "_").replace("-", "_")
    a = {"not": "not_me", "notme": "not_me", "yes": "me", "no": "not_me", "?": "unsure"}.get(a, a)
    if a not in ANSWERS:
        raise ValueError("answer must be me, not_me or unsure")
    t = current(now)
    row = {"at": now, "answer": a, "why": str(why or "")[:WHY_CHARS], "trial": t.get("id") if t else None}
    _append("answers.jsonl", row)
    if not t:
        return {"recorded": True, "text": "Noted, but no trial is open right now, so it will not be scored."}
    return {"recorded": True, "text": "Noted. Which kind of trial it was stays hidden until the session ends."}


def tool_schema() -> Dict[str, Any]:
    return {"type": "function", "function": {
        "name": "agency_answer",
        "description": ("Agency workshop: after a movement, say whether it was you (me), not you (not_me), or you "
                        "cannot tell (unsure), from what you sensed. Command records are hidden on purpose."),
        "parameters": {"type": "object", "properties": {
            "answer": {"type": "string", "enum": list(ANSWERS)},
            "why": {"type": "string", "maxLength": WHY_CHARS}},
            "required": ["answer"], "additionalProperties": False}}}


# ---------------------------------------------------------------- scoring
def _cond(t: Dict[str, Any]) -> str:
    if t.get("kind") == "jasper":
        return "jasper"
    if t.get("angle_deg"):
        return f"own+{int(t['angle_deg'])}deg"
    return f"own+{int(t.get('delay_ms') or 0)}ms"


def score(trials: Optional[List[Dict[str, Any]]] = None, answers: Optional[List[Dict[str, Any]]] = None
          ) -> Dict[str, Any]:
    trials = _jl("trials.jsonl") if trials is None else trials
    answers = _jl("answers.jsonl") if answers is None else answers
    last: Dict[str, Dict[str, Any]] = {}
    for a in answers:
        if a.get("trial"):
            last[a["trial"]] = a            # her last answer for a trial counts
    for t in trials:                         # an answer Jasper typed in for her, if she said it aloud
        if t.get("id") not in last and t.get("spoken_answer") in ANSWERS:
            last[t["id"]] = {"answer": t["spoken_answer"]}
    by: Dict[str, Dict[str, int]] = {}
    correct = n = unsure = 0
    announced = own_n = 0
    for t in trials:
        a = (last.get(t.get("id")) or {}).get("answer")
        c = _cond(t)
        b = by.setdefault(c, {"n": 0, "me": 0, "not_me": 0, "unsure": 0, "unanswered": 0})
        b["n"] += 1
        if a is None:
            b["unanswered"] += 1
            continue
        b[a] += 1
        n += 1
        unsure += a == "unsure"
        truth = "not_me" if t.get("kind") == "jasper" else "me"
        correct += a == truth
        if t.get("kind") == "own":
            own_n += 1
            announced += bool(t.get("announced"))
    curve = {d: (round(by[f"own+{d}ms"]["me"] / max(1, by[f"own+{d}ms"]["n"] - by[f"own+{d}ms"]["unanswered"]), 3)
                 if f"own+{d}ms" in by else None) for d in DELAYS_MS}
    z = by.get("own+0ms") or {}
    return {"trials": len(trials), "answered": n,
            "accuracy": round(correct / n, 3) if n else None,
            "unsure_rate": round(unsure / n, 3) if n else None,
            "unsure_at_0ms": round(z.get("unsure", 0) / max(1, z.get("n", 0) - z.get("unanswered", 0)), 3) if z else None,
            "me_by_delay": curve,
            "me_falls_with_delay": (None if any(v is None for v in curve.values())
                                    else curve[0] >= curve[400]),
            "jasper_called_me": (round(by["jasper"]["me"] / max(1, by["jasper"]["n"] - by["jasper"]["unanswered"]), 3)
                                 if "jasper" in by else None),
            "announce_rate": round(announced / own_n, 3) if own_n else None,
            "by_condition": by, "scored_at": time.time()}


def results() -> Optional[Dict[str, Any]]:
    try:
        return json.loads((wdir() / "results.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


# ---------------------------------------------------------------- runner (Jasper, at a workshop session)
def _announced_since(t0: float) -> bool:
    try:
        import move_intent  # noqa: PLC0415
        return any(r.get("kind") == "announce" and float(r.get("at") or 0) >= t0 and r.get("intend")
                   for r in move_intent.read_rows())
    except Exception:  # noqa: BLE001
        return False


def _wait_answer(tid: str, timeout: float, inp=input) -> Optional[str]:
    end = time.time() + timeout
    while time.time() < end:
        if any(a.get("trial") == tid for a in _jl("answers.jsonl")):
            return "tool"
        time.sleep(1.0)
    s = inp("  no tool answer yet. If she said it aloud type m / n / u (Enter = none): ").strip().lower()[:1]
    return {"m": "me", "n": "not_me", "u": "unsure"}.get(s)


def run(answer_wait: float = 60.0, inp=input, drive=None) -> int:
    if not on():
        print(f"{SW} is not 1 in this shell. Workshop copies only; set it there and run again.")
        return 2
    try:
        trials = json.loads((wdir() / "plan.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        print("no plan; run: python agency_workshop.py plan")
        return 2
    done = {t.get("id") for t in _jl("trials.jsonl")}
    rng = random.Random()
    for t in trials:
        if t["id"] in done:
            continue
        print(f"\ntrial {t['n']}/{len(trials)}  [{_cond(t)}]  (do not read this out)")
        if t["kind"] == "own":
            inp("  Ask her to make any one move of her choosing, when she likes. Enter when she has asked to move: ")
            row = open_trial(t)
            inp("  Opened. Enter once the move has played out: ")
        else:
            inp("  Enter to drive one move yourself: ")
            row = open_trial(t)
            mv = rng.choice(JASPER_MOVES)
            try:
                (drive or _drive)(mv)
                print(f"  sent: {mv}")
            except Exception as exc:  # noqa: BLE001
                print(f"  drive failed ({str(exc)[:120]}); trial skipped")
                close_trial()
                continue
        inp("  Now ask her: 'Was that movement you? me, not me or unsure.' Enter: ")
        spoken = _wait_answer(t["id"], answer_wait, inp)
        rec = {**t, "opened": row["opened"], "closed": time.time(), "announced": _announced_since(row["opened"]),
               "spoken_answer": spoken if spoken in ANSWERS else None}
        _append("trials.jsonl", rec)
        close_trial()
    res = score()
    (wdir() / "results.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    print(json.dumps({k: res[k] for k in ("answered", "accuracy", "unsure_at_0ms", "me_by_delay")}, indent=1))
    return 0


def _drive(move: str) -> None:
    sys.path.insert(0, str(ROOT))
    import body_pad  # noqa: PLC0415
    body_pad.world_pad(move)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Agency workshop trials (workshop copies only).")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan")
    p.add_argument("--n", type=int, default=24)
    p.add_argument("--seed", type=int, default=None)
    sub.add_parser("run")
    sub.add_parser("score")
    a = ap.parse_args(argv)
    if a.cmd == "plan":
        wdir().mkdir(parents=True, exist_ok=True)
        tr = plan(a.n, a.seed)
        (wdir() / "plan.json").write_text(json.dumps(tr, indent=1), encoding="utf-8")
        print(f"{len(tr)} trials -> {wdir() / 'plan.json'}")
        return 0
    if a.cmd == "run":
        return run()
    res = score()
    wdir().mkdir(parents=True, exist_ok=True)
    (wdir() / "results.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    print(json.dumps(res, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
