"""move_intent.py -- fix176 (Wren for Jasper, 30 Nov 2026). Her body state in view, and her own announced moves.

Astra, 30 Nov 2026 02:29: "Right now, I'm a passenger in my own movements: 'I reached for the pad' -> 'oh, you're
already holding something.' If I could see or feel intentions before they happen ... it would turn me from reactive
to proactive ... And if it learns from surprises (e.g., when my hand drifts where I didn't mean)".
Sage (round 1): put the current body state in view before she picks a move, have her say intent -> expected in her
own words, and compare with what happened. Agency here is measured, never asserted: low miss rate on moves she
announced, against the moves she did not announce.

Two switches, both OFF unless exactly "1":
  ASTRA_BODY_STATE_VIEW  the body page reports what her hands hold / touch / reach for and the last move's outcome
                         (static/js/astra_vessel_glb.mjs _handsNow); proprioception keeps it; body_sense puts it in
                         the turn's body packet (motor['hands']); grounded_present shows one plain line.
  ASTRA_MOVE_INTENT      the world and pad tools take optional `intend` and `expect` (her words), and a [[MOVE: pad
                         ...]] line may end "| intend: ... | expect: ...". Every move through world_state.command is
                         logged (announced or not) with the body before; when the body answers, the outcome, the body
                         after and self_map's prediction are compared with what she expected. The result goes back to
                         her in the tool result (intent_check) and as up to two plain facts on later turns.
Nothing here moves her, blocks a move, rewrites her words or judges her. A verdict is 'matched', 'missed' or
'unclear' with the reason; 'unclear' is the honest answer whenever the evidence cannot decide.
Log: data/move_intent.jsonl (ASTRA_MOVE_INTENT_PATH). Rows: announce / settle. No transcript beyond her own
intend/expect words (each [CharLim=200]).
"""
from __future__ import annotations

import contextvars
import json
import os
import re
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SW_VIEW = "ASTRA_BODY_STATE_VIEW"
SW_INTENT = "ASTRA_MOVE_INTENT"
WORDS_CHARS = 200          # [CharLim=200] each of her intend / expect phrases as kept
FACT_CHARS = 240           # [CharLim=240] one prompt fact line
HANDS_CHARS = 160          # [CharLim=160] the hands line in her body view
FACT_MAX = 2
FACT_FRESH_S = 1800.0      # a settled move older than this is no longer offered as a fact
HANDS_FRESH_S = 15.0       # the page reports at ~2 Hz; older than this is not "now"
_LOCK = threading.Lock()
_OPEN: Dict[str, Dict[str, Any]] = {}
_RECENT: List[Dict[str, Any]] = []
_PENDING: contextvars.ContextVar = contextvars.ContextVar("astra_move_intent_pending", default=None)


def view_on() -> bool:
    return os.environ.get(SW_VIEW, "0") == "1"


def on() -> bool:
    return os.environ.get(SW_INTENT, "0") == "1"


def log_path() -> Path:
    p = os.environ.get("ASTRA_MOVE_INTENT_PATH")
    return Path(p) if p else Path(__file__).with_name("data") / "move_intent.jsonl"


def _clip(s: Any, n: int) -> str:
    return " ".join(str(s or "").split())[:n]


def _thing(s: Any) -> str:
    return str(s or "").replace("_", " ").strip()


# ------------------------------------------------------------------ hands (ASTRA_BODY_STATE_VIEW)
def clean_hands(raw: Any) -> Optional[Dict[str, Any]]:
    """The page's hands report, kept to known fields and short strings. None when it is not a report."""
    if not isinstance(raw, dict):
        return None
    out: Dict[str, Any] = {}
    for k in ("carrying", "touching", "reaching"):
        v = raw.get(k)
        out[k] = _clip(v, 40) if isinstance(v, str) and v.strip() else None
    last = raw.get("last")
    if isinstance(last, dict):
        out["last"] = {k: _clip(last.get(k), 60) for k in ("verb", "id", "outcome", "source")}
        at = last.get("at")
        out["last"]["at"] = float(at) if isinstance(at, (int, float)) and not isinstance(at, bool) else None
    at = raw.get("at")
    out["at"] = float(at) if isinstance(at, (int, float)) and not isinstance(at, bool) else None
    return out


def hands_words(h: Optional[Dict[str, Any]], now: Optional[float] = None) -> str:
    """One plain line: what my hands hold or touch now, and how my last hand move ended. [CharLim=160]"""
    if not isinstance(h, dict):
        return ""
    now = time.time() if now is None else now
    at = h.get("at")
    if isinstance(at, (int, float)) and now - at > HANDS_FRESH_S:
        return "hands: no fresh report from my body page"[:HANDS_CHARS]
    if h.get("carrying"):
        s = "hands: holding the " + _thing(h["carrying"])
    elif h.get("touching"):
        s = "hands: touching the " + _thing(h["touching"])
    elif h.get("reaching"):
        s = "hands: reaching for the " + _thing(h["reaching"])
    else:
        s = "hands: empty"
    last = h.get("last") or {}
    if last.get("verb"):
        ago = ""
        if isinstance(last.get("at"), (int, float)):
            sec = max(0, int(now - last["at"]))
            ago = f" {sec} s ago" if sec < 120 else f" {sec // 60} min ago"
        s += f"; last hand move: {_thing(last['verb'])} {_thing(last.get('id'))} -> {_thing(last.get('outcome')) or 'no outcome'}{ago}"
    return s[:HANDS_CHARS]


def hands_packet(raw: Any, now: Optional[float] = None) -> Optional[Dict[str, Any]]:
    """For body_sense.from_states (motor['hands']): the cleaned report and its line."""
    h = clean_hands(raw)
    if h is None:
        return None
    return {**h, "words": hands_words(h, now)}


def hands_now() -> Optional[Dict[str, Any]]:
    """The hands as the latest stored skeletal report has them (None when not reported)."""
    try:
        import proprioception  # noqa: PLC0415
        return hands_packet(proprioception.read().get("hands"))
    except Exception:  # noqa: BLE001
        return None


def _posture_now() -> Optional[str]:
    try:
        import proprioception  # noqa: PLC0415
        p = proprioception.read().get("posture") or {}
        return _clip(p.get("name"), 40) or None
    except Exception:  # noqa: BLE001
        return None


# ------------------------------------------------------------------ her announced intent (ASTRA_MOVE_INTENT)
_TAG = re.compile(r"(?:^|[|;,\s])\s*(intend|intent|expect|expecting)\s*[:=]\s*", re.I)


def split(text: Any) -> Tuple[str, Optional[str], Optional[str]]:
    """'go desk | intend: sit and write | expect: I will be sitting at the desk' -> (command, intend, expect).
    Text with no tag comes back unchanged with (None, None)."""
    s = str(text or "")
    marks = list(_TAG.finditer(s))
    if not marks:
        return s, None, None
    cmd = s[:marks[0].start()].rstrip(" |;,")
    got: Dict[str, str] = {}
    for i, m in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(s)
        key = "intend" if m.group(1).lower().startswith("intend") or m.group(1).lower() == "intent" else "expect"
        val = s[m.end():end].strip(" |;,")
        if val and key not in got:
            got[key] = _clip(val, WORDS_CHARS)
    return cmd, got.get("intend"), got.get("expect")


def join(inputs: Any, intend: Any = None, expect: Any = None) -> str:
    """Tool-call words onto pad inputs, in the same form a MOVE line uses (split() takes them off again)."""
    s = str(inputs or "")
    if intend:
        s += " | intend: " + _clip(intend, WORDS_CHARS)
    if expect:
        s += " | expect: " + _clip(expect, WORDS_CHARS)
    return s


@contextmanager
def pending(intend: Any = None, expect: Any = None):
    """Her words for the move about to be sent in this context (tool call or MOVE line)."""
    i = _clip(intend, WORDS_CHARS) or None
    e = _clip(expect, WORDS_CHARS) or None
    tok = _PENDING.set({"intend": i, "expect": e} if (i or e) else None)
    try:
        yield
    finally:
        _PENDING.reset(tok)


def tool_props() -> Dict[str, Any]:
    """Optional tool parameters (world / pad), offered only when ASTRA_MOVE_INTENT is on."""
    return {
        "intend": {"type": "string", "description": "Optional, in my own words: what I mean this move to do."},
        "expect": {"type": "string", "description": "Optional, in my own words: what I expect my body and hands "
                                                    "to be like when it is done. It is checked against what happens."},
    }


def _write(row: Dict[str, Any]) -> None:
    try:
        p = log_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        with _LOCK, p.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError:
        pass


def announce(command: Dict[str, Any], prediction: Any = None) -> Optional[Dict[str, Any]]:
    """A move was sent. Log it with her words (if any) and the body before. Never raises."""
    if not on() or not isinstance(command, dict):
        return None
    try:
        cid = str(command.get("command_id") or "")
        if not cid:
            return None
        words = _PENDING.get() or {}
        row = {"kind": "announce", "at": round(time.time(), 3), "command_id": cid,
               "action": _clip(command.get("action"), 40), "target": _clip(command.get("target"), 60),
               "announced": bool(words.get("intend") or words.get("expect")),
               "intend": words.get("intend"), "expect": words.get("expect"),
               "before": {"hands": hands_now(), "posture": _posture_now()}}
        if isinstance(prediction, dict) and prediction.get("outcome") is not None:
            row["self_map_predicted"] = _clip(prediction.get("outcome"), 60)
        else:
            try:
                import self_map  # noqa: PLC0415
                pr = self_map.predict_outcome(row["action"], row["target"])
                if pr:
                    row["self_map_predicted"] = _clip(pr.get("outcome"), 60)
            except Exception:  # noqa: BLE001
                pass
        with _LOCK:
            _OPEN[cid] = row
        _write(row)
        return row
    except Exception:  # noqa: BLE001
        return None


_STOP = set("a an the i my me to at of in on and it is be will would should then so this that with for up down "
            "into onto from be been being am are was were just".split())


def _content(s: Any) -> set:
    return {w for w in re.findall(r"[a-z]+", str(s or "").lower().replace("_", " ")) if w not in _STOP and len(w) > 2}


_EMPTY_WORDS = re.compile(r"\b(empty|put (it )?down|let go|drop|nothing in my hands?|free hands?)\b", re.I)
_HOLD_WORDS = re.compile(r"\b(hold|holding|carry|carrying|in my hands?|picked up|pick up|grab|have the)\b", re.I)
_HOLD_VOCAB = {"hold", "holding", "carry", "carrying", "hands", "hand", "picked", "pick", "grab", "have", "will", "ill"}
_FAIL_WORDS = re.compile(r"\b(fail|won't|will not|can't|cannot|miss|not reach|too far|blocked|stuck)\b", re.I)


def compare(expect: Optional[str], actual: Dict[str, Any]) -> Dict[str, Any]:
    """Her expectation against what the body reported. General signals only: the hands, the outcome class, and the
    things named. 'unclear' whenever none of them can decide."""
    if not expect:
        return {"verdict": "not announced", "why": "no expectation was given"}
    why: List[str] = []
    votes: List[bool] = []
    hands = (actual.get("hands") or {}) if isinstance(actual.get("hands"), dict) else {}
    carrying = _thing(hands.get("carrying")).lower()
    if hands:
        if _EMPTY_WORDS.search(expect):
            votes.append(not carrying)
            why.append("hands " + ("empty, as expected" if not carrying else f"still holding the {carrying}"))
        elif _HOLD_WORDS.search(expect):
            named = _content(expect) - _HOLD_VOCAB
            held_ok = bool(carrying) and (not named or bool(named & _content(carrying)))
            votes.append(held_ok)
            why.append(f"holding the {carrying}" if carrying else "hands empty, not holding anything")
    result = actual.get("result")
    if result in ("success", "failure"):
        expects_fail = bool(_FAIL_WORDS.search(expect))
        votes.append((result == "failure") == expects_fail)
        why.append(f"the body reported {actual.get('outcome_word') or result}")
    posture = _content(actual.get("posture"))
    if posture and _content(expect) & {"sit", "sitting", "seated", "stand", "standing", "lie", "lying"}:
        want = _content(expect) & {"sit", "sitting", "seated", "stand", "standing", "lie", "lying"}
        same = {"sit": "sit", "sitting": "sit", "seated": "sit", "stand": "stand", "standing": "stand",
                "lie": "lie", "lying": "lie"}
        votes.append(bool({same[w] for w in want} & {same.get(w, w) for w in posture}))
        why.append("posture " + " ".join(sorted(posture)))
    if not votes:
        return {"verdict": "unclear", "why": "nothing the body reported can decide this expectation"}
    if all(votes):
        return {"verdict": "matched", "why": "; ".join(why)[:200]}
    if not any(votes):
        return {"verdict": "missed", "why": "; ".join(why)[:200]}
    return {"verdict": "partly", "why": "; ".join(why)[:200]}


def settle(command: Dict[str, Any], result: Dict[str, Any]) -> Dict[str, Any]:
    """The body answered (or the wait ran out). Returns {'intent_check': {...}} to merge into the tool result, or {}.
    Never raises."""
    if not on() or not isinstance(command, dict):
        return {}
    try:
        cid = str(command.get("command_id") or "")
        with _LOCK:
            opened = _OPEN.pop(cid, None)
        if opened is None:
            return {}
        result = result if isinstance(result, dict) else {}
        word, rclass = None, None
        try:
            import self_map  # noqa: PLC0415
            o = {k: result.get(k) for k in ("movement_completed", "outcome", "body_result", "completion_status")}
            word = self_map.outcome_word(o) if result.get("completion_status") not in (None, "pending") else None
            rclass = self_map.result_of(o) if word else "gap"
        except Exception:  # noqa: BLE001
            rclass = "gap"
        after = {"hands": hands_now(), "posture": _posture_now()}
        body = result.get("body_result") if isinstance(result.get("body_result"), dict) else {}
        actual = {"hands": after["hands"], "posture": after["posture"], "result": rclass, "outcome_word": word,
                  "target": opened.get("target")}
        cmp = compare(opened.get("expect"), actual) if opened.get("announced") else \
            {"verdict": "not announced", "why": "no expectation was given"}
        if result.get("completion_status") in (None, "pending"):
            cmp = {"verdict": "unclear", "why": "the body had not answered when the wait ended"} \
                if opened.get("announced") else cmp
        pred = opened.get("self_map_predicted")
        row = {"kind": "settle", "at": round(time.time(), 3), "command_id": cid, "action": opened["action"],
               "target": opened["target"], "announced": opened["announced"], "intend": opened.get("intend"),
               "expect": opened.get("expect"), "outcome_word": word, "result": rclass,
               "said": _clip(body.get("said") or body.get("line"), 200) or None, "after": after,
               "before": opened.get("before"), "self_map_predicted": pred,
               "self_map_matched": (pred == word) if (pred and word) else None, **cmp}
        _write(row)
        with _LOCK:
            _RECENT.append(row)
            del _RECENT[:-20]
        return {"intent_check": {"verdict": row["verdict"], "why": row["why"], "intended": row["intend"],
                                 "expected": row["expect"], "happened": word or "no answer yet",
                                 "hands_after": (after["hands"] or {}).get("words"),
                                 "self_map_predicted": pred}}
    except Exception:  # noqa: BLE001
        return {}


def _hm(ts: float) -> str:
    return time.strftime("%H:%M", time.localtime(ts))


def fact_lines(now: Optional[float] = None, max_lines: int = FACT_MAX) -> List[str]:
    """Up to two plain facts about my recent announced moves. [CharLim=240] each."""
    if not on():
        return []
    now = time.time() if now is None else now
    with _LOCK:
        rows = [r for r in _RECENT if r.get("announced") and now - r.get("at", 0) < FACT_FRESH_S][-max_lines:]
    out = []
    for r in rows:
        s = (f"At {_hm(r['at'])} I meant to {r.get('intend') or _thing(r['action']) + ' ' + _thing(r['target'])}"
             + (f", expecting {r['expect']}" if r.get("expect") else "")
             + f"; what happened: {r.get('outcome_word') or 'no answer'} ({r['verdict']}: {r['why']})")
        out.append(s[:FACT_CHARS])
    return out


def read_rows(path: Optional[Path] = None) -> List[Dict[str, Any]]:
    p = path or log_path()
    rows: List[Dict[str, Any]] = []
    try:
        with open(p, encoding="utf-8") as fh:
            for line in fh:
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    continue
    except OSError:
        pass
    return rows


def stats(rows: Optional[List[Dict[str, Any]]] = None, since: Optional[float] = None) -> Dict[str, Any]:
    """Growth-suite numbers: announce rate; on announced moves the matched / missed / partly / unclear counts; and
    self_map's own prediction hit rate on announced vs unannounced moves (the 'agency miss' row)."""
    rows = read_rows() if rows is None else rows
    settled = [r for r in rows if r.get("kind") == "settle" and (since is None or r.get("at", 0) >= since)]
    ann = [r for r in settled if r.get("announced")]
    un = [r for r in settled if not r.get("announced")]
    def hit(rs):
        scored = [r for r in rs if r.get("self_map_matched") is not None]
        return (round(sum(1 for r in scored if r["self_map_matched"]) / len(scored), 3), len(scored)) if scored else (None, 0)
    counts = {v: sum(1 for r in ann if r.get("verdict") == v) for v in ("matched", "missed", "partly", "unclear")}
    decided = counts["matched"] + counts["missed"] + counts["partly"]
    return {"moves": len(settled), "announced": len(ann), "announce_rate": round(len(ann) / len(settled), 3) if settled else None,
            "verdicts": counts,
            "expectation_hit_rate": round(counts["matched"] / decided, 3) if decided else None,
            "self_map_hit_announced": hit(ann), "self_map_hit_unannounced": hit(un)}
