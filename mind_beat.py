"""mind_beat.py -- short, frequent body/mind turns between her long turns (Wren, built 29 Oct 2026 for Jasper's go).

ASTRA_MIND_BEAT (only "1" turns it on; unset or 0 = nothing here runs and nothing anywhere changes).
Needs ASTRA_SLOT_PIN=1 (her calls on slot 0): a beat runs ONLY on the helper slot 1 of her own llama-server
(model_server.port(), never LM Studio :1234). Pin off -> the beat stays off and says so once in the log.

One beat = one small model call: a FIXED opening (identical every beat, so the server can keep it cached) and a
short tail of plain facts (place line, nearest things, centre of view, controller goal, body channels, urge
reading, contact, what changed since the last beat, the last beat's own tool and result). The reply is one JSON
object naming one tool: pad / look / touch / say / continue / deeper / other. Tools only: no destination,
object or action is ever suggested; what she does comes from her state.

  pad      -> body_pad.world_pad(inputs)              (the controller, same path as her pad tool)
  look     -> world_pad('look ...') or 'touchpad'     (head and eyes; 'closely' = one own-eyes look)
  touch    -> world_pad('x <what>')
  say      -> said out loud and shown in chat, if it is hers (app._reply_is_hers)
  continue -> nothing changes; counted in one aggregate log row, never in frustration/repeats/avoidance
  deeper   -> ASTRA_BEAT_ESCALATE=1: a solo turn starts now; that ONE turn skips the 1800 s discovery wait
  other    -> her words go, as written, to a full turn (speaker "my body"); kept until a turn can take them

When:  events (controller events, zone/at/view/posture changes) settle 2.5 s, then a beat; while the body moves
or her last beat acted: a heartbeat every ACTIVE_S (12 s, 10-15); after beats of 'continue' with nothing
moving the gap doubles up to SETTLED_S (90 s, 60-120). Never two beats at once; min gap 4 s.
Never while: asleep, dreaming, shutting down, no brain, sitting, mic open, another turn holds her mind
(solo/chat), a person spoke or typed in the last 60 s, a chat is waiting, heat rest / thermal night,
Discord voice call, autonomy paused, her slot 0 or the helper slot 1 busy. A closed gate only waits; nothing
she chose is ever dropped (a chosen action is carried out even if a gate closed meanwhile).

ASTRA_BEAT_SLOT_CACHE ("1"): sends cache_prompt and logs the server's timings (cache_n, prompt_n, predicted_n,
ms) per beat. id_slot 1 is ALWAYS sent (so a beat can never land on her slot 0 and evict her cache).
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Tuple

SWITCH = "ASTRA_MIND_BEAT"
CACHE_SWITCH = "ASTRA_BEAT_SLOT_CACHE"
ESC_SWITCH = "ASTRA_BEAT_ESCALATE"
VIA_SWITCH = "ASTRA_PAD_WAKE_VIA_BEAT"

SETTLE_S = 2.5
MIN_GAP_S = 4.0
RETRY_S = 4.0
MAX_PROMPT_TOKENS = 1600         # slot 1 has 2048 guaranteed tokens (slot_pin.EXTRA_CTX, 12 Nov 2026); decide.py keeps 900
TEMPLATE_MARGIN = 48
MAX_TOKENS = 96
if os.environ.get("ASTRA_BEAT_THOUGHT", "0") == "1":   # ASTRA_BEAT_THOUGHT (12 Nov 2026): room for a short thought first
    MAX_TOKENS = 128
TIMEOUT_S = 25.0
ESC_TTL_S = 600.0
FLUSH_S = 900.0                  # a run of 'continue' beats is written as one row at least every 15 min
MAX_EVENT_LINES = 5
TOOLS = ("pad", "look", "touch", "say", "continue", "deeper", "other")
CHANNELS = ("heart", "breathRate", "breathDepth", "muscle", "gut", "skin", "energy", "pain", "pleasure", "hrv",
            "vestibular")
ROOT = os.path.dirname(os.path.abspath(__file__))
LOG_DIR = os.path.join(ROOT, "logs", "mind_beat")


def on() -> bool:
    return os.environ.get(SWITCH, "0") == "1"


def cache_on() -> bool:
    return os.environ.get(CACHE_SWITCH, "0") == "1"


def escalate_on() -> bool:
    return on() and os.environ.get(ESC_SWITCH, "0") == "1"


def via_beat_on() -> bool:
    return on() and os.environ.get(VIA_SWITCH, "0") == "1"


def _clamp_env(name, default, lo, hi) -> float:
    try:
        v = float(os.environ.get(name, default))
    except (TypeError, ValueError):
        v = float(default)
    return max(lo, min(hi, v))


def active_s() -> float:
    return _clamp_env("ASTRA_MIND_BEAT_ACTIVE_S", 12.0, 10.0, 15.0)


def settled_s() -> float:
    return _clamp_env("ASTRA_MIND_BEAT_SETTLED_S", 90.0, 60.0, 120.0)


def temp() -> float:
    return _clamp_env("ASTRA_MIND_BEAT_TEMP", 0.3, 0.0, 1.0)


# beat_loop_pkg (Wren, 12 Nov 2026, Jasper "build all three"). Seen 12:26-12:36 GMT: "look tree2" 38 times while the
# prompt named that same action up to four times (repeat line, last beat, "Last N beats", her thought), a look at a
# thing she already faced still read as done, and the temperature stayed 0.3 however long the run.
# Repetition in context makes a model more likely to repeat (Xu et al. 2022, https://arxiv.org/abs/2206.02369).
def one_rep_on() -> bool:      # ASTRA_BEAT_ONE_REPEAT: the stuck action is named once, its run said in plain words
    return os.environ.get("ASTRA_BEAT_ONE_REPEAT", "0") == "1"


def done_already_on() -> bool:
    """ASTRA_BEAT_DONE_ALREADY (Wren, 16 Nov 2026): the same beat move again within 3 min of a move that changed
    nothing ("nothing moved: I was already facing ...") is not re-run; she is told it was already done, and when."""
    return os.environ.get("ASTRA_BEAT_DONE_ALREADY", "0").strip() == "1"


def same_look_on() -> bool:
    """ASTRA_BEAT_SAME_LOOK (Astra's design, 16 Nov 2026): a look at the same target within ASTRA_BEAT_SAME_LOOK_S
    (default 120 s) of one that came back done, with no other move since, is not re-sent; she is told the head and
    eyes angle the body itself reported then, the time, and that nothing has shifted. No accuracy score is made up."""
    return os.environ.get("ASTRA_BEAT_SAME_LOOK", "0").strip() == "1"


def same_look_s() -> float:
    try:
        return max(5.0, min(1800.0, float(os.environ.get("ASTRA_BEAT_SAME_LOOK_S", "120"))))
    except ValueError:
        return 120.0


_ANGLE = re.compile(r"head and eyes to [^;.]*", re.I)
_NOT_DONE = re.compile(r"not done|no answer|not responding|not sent|failed|could not|out of view|nothing moved", re.I)


def noop_on() -> bool:         # ASTRA_BEAT_NOOP_SAID: a look that moved nothing is said to have moved nothing
    return os.environ.get("ASTRA_BEAT_NOOP_SAID", "0") == "1"


def habituate_on() -> bool:    # ASTRA_BEAT_HABITUATE: the same action and result again and again -> a little more variety
    return os.environ.get("ASTRA_BEAT_HABITUATE", "0") == "1"


_LAST_REPEATS: Dict[str, int] = {"n": 1}


def beat_temp(repeats: Optional[int] = None) -> float:
    """Base temperature; with ASTRA_BEAT_HABITUATE, +0.1 per same beat after the second, at most 0.9, back to base
    as soon as an action or its result differs."""
    t = temp()
    n = _LAST_REPEATS["n"] if repeats is None else int(repeats)
    if habituate_on() and n > 2:
        t = max(t, min(0.9, t + 0.1 * (n - 2)))
    return round(t, 2)


def _gmt(ts) -> str:
    return time.strftime("%H:%M:%S", time.gmtime(float(ts)))


# ------------------------------------------------------------------ the fixed opening (never changes between beats)
def _limb_hold_help() -> str:
    """ASTRA_REFLEX_STUCK_RELEASE: the named-hold words in her pad line. '' when off."""
    if os.environ.get('ASTRA_REFLEX_STUCK_RELEASE', '0').strip() != '1':
        return ''
    try:
        return ' ' + __import__('body_pad').limb_hold_help() + '.'
    except Exception:  # noqa: BLE001
        return ''


_PLACEHOLDER_CHOICES = {
    "look": "Pick one: two numbers (sideways, up/down), left or right and degrees, one thing's name, or closely.",
    "touch": "Name one thing in the room or one of my own body parts.",
}


def system_text(escalate: Optional[bool] = None) -> str:
    esc = escalate_on() if escalate is None else escalate
    tools = [
        '- pad: {"tool":"pad","inputs":"<controller inputs>"} the controller, the same inputs as the pad tool: '
        'go <thing or place> [reason] [and pick|touch|sit|open it], ls x y [for N s | until near <thing>], '
        'rs left|right N degrees, look x y, x <thing or own body part> (touch), r1 <thing> (grab), '
        'release r1, sq <thing> (use), tri (hop), o (stop), hold l1 (crouch), l3 (sit), start (stand), '
        'd-pad wave|nod|point|bow, put_down; comma-separated, up to 12 inputs and 10 s.' + _limb_hold_help(),
        '- look: {"tool":"look","how":"<x y | left N degrees | right N degrees | closely>"} head and eyes only; '
        'closely sends one own-eyes picture to my vision model.',
        '- touch: {"tool":"touch","what":"<thing or own body part>"} the same as pad x <what>.',
        '- say: {"tool":"say","text":"<words>"} said out loud in my room and shown in the chat.',
        '- continue: {"tool":"continue"} nothing changes; whatever the body is doing goes on.',
    ]
    if rest_offer_on():   # ASTRA_REST_OFFER: lying and sleeping are goal arrival actions too; say so
        tools[0] = tools[0].replace("[and pick|touch|sit|open it]", "[and pick|touch|sit|lie|sleep|open it]")
    if esc:
        tools.append('- deeper: {"tool":"deeper"} a full solo turn starts now, with all my tools.')
        if reach_on():   # beat_reach: say what deeper reaches, as it is
            tools[-1] = ('- deeper: {"tool":"deeper"} a full solo turn starts now, with all my tools: thinking, '
                         'reading, searching, writing, my notes and my research. What is on my mind can be '
                         'worked on there; the other tools here reach only the body and the room.')
    if os.environ.get('ASTRA_PAD_LOOK_AT', '0') == '1':   # pad_words_pkg: look <thing> turns the body to face it
        tools[1] = tools[1].replace('| closely>"} head and eyes only;',
                                    '| <thing> | closely>"} head and eyes; a thing name turns the body to face it;')
    if os.environ.get('ASTRA_PAD_SLOT_NAMES', '0') == '1':   # repeat_fix_r17: slots name what they hold; no example values
        import pad_slots  # noqa: PLC0415
        tools[0] = pad_slots.rewrite(tools[0]) + ' ' + pad_slots.SLOT_LINE
        tools[1] = pad_slots.rewrite(tools[1])
    tools.append('- other: {"tool":"other","text":"<anything else>"} my words go, as written, to a full turn '
                 'with all my tools.')
    if os.environ.get('ASTRA_BEAT_OTHER_OWN', '0') == '1':   # round 10: where 'other' goes, said as it is
        tools[-1] = ('- other: {"tool":"other","text":"<anything else>"} my words go, as written, to my own next '
                     'solo turn (a full turn with all my tools; not a chat, nothing is said out loud).')
    src = ("my body report, my own eyes in my simulated room (not the camera) and my own records of what is on "
           "my mind" if reach_on() else "my body report and my own eyes in my simulated room (not the camera)")
    return ("Body beat: a few seconds of my own awake time between longer turns. The facts after this come from "
            + src + ". They are facts, not requests; "
            "nobody is waiting for an answer.\n"
            + ("The whole reply is one JSON object and nothing else, with one tool:\n" if not thought_on() else "The whole reply is one JSON object and nothing else: first \"thought\" (up to " + str(THOUGHT_CHARS) + " characters), a few words of my own about what I notice and what I want right now, then one tool, as in {\"thought\":\"...\",\"tool\":...}:\n") + "\n".join(tools) + "\n"
            "Beats come by themselves: sooner while the body moves or something changes, later when nothing "
            "does. Each beat's tool and its result are in the next beat's facts. Times are GMT.")


def schema(escalate: Optional[bool] = None) -> Dict[str, Any]:
    esc = escalate_on() if escalate is None else escalate
    names = [t for t in TOOLS if esc or t != "deeper"]
    s = {"type": "string", "maxLength": 200}
    return {"type": "object", "properties": {"tool": {"type": "string", "enum": names}, "inputs": s,
                                             "how": s, "what": s, "text": s},
            "required": ["tool"], "additionalProperties": False} if not thought_on() else _thought_schema(names)


# ------------------------------------------------------------------ reading her reply
def parse(text: Any, escalate: Optional[bool] = None) -> Optional[Dict[str, str]]:
    """{'tool': name, 'arg': str} or None when no tool can be read. Never raises."""
    esc = escalate_on() if escalate is None else escalate
    raw = str(text or "").strip()
    obj = None
    m = re.search(r"\{.*\}", raw, re.S)
    if m:
        try:
            obj = json.loads(m.group(0))
        except (ValueError, TypeError):
            obj = None
    if not isinstance(obj, dict):
        m = re.search(r'"tool"\s*:\s*"([a-z]+)"', raw)
        if not m:
            return None
        obj = {"tool": m.group(1)}
        a = re.search(r'"(inputs|how|what|text)"\s*:\s*"((?:[^"\\]|\\.)*)', raw)
        if a:
            obj[a.group(1)] = a.group(2)
        obj["_cut"] = True
    tool = str(obj.get("tool") or "").strip().lower()
    if tool not in TOOLS or (tool == "deeper" and not esc):
        return None
    arg = ""
    for key in ("inputs", "how", "what", "text"):
        if isinstance(obj.get(key), str) and obj[key].strip():
            arg = " ".join(obj[key].split())[:200]
            break
    out = {"tool": tool, "arg": arg}
    th = obj.get("thought")   # ASTRA_BEAT_THOUGHT
    if isinstance(th, str) and th.strip():
        out["thought"] = " ".join(th.split())[:THOUGHT_CHARS]
    if obj.get("_cut"):
        out["cut"] = "1"
    return out


# ------------------------------------------------------------------ escalation (one solo turn skips the waits)
_ESC: Dict[str, float] = {"at": 0.0}
_ESC_LOCK = threading.Lock()


def request_escalation(now: Optional[float] = None) -> None:
    with _ESC_LOCK:
        _ESC["at"] = time.time() if now is None else float(now)


def escalation_pending(now: Optional[float] = None) -> bool:
    now = time.time() if now is None else now
    with _ESC_LOCK:
        return bool(_ESC["at"]) and 0 <= now - _ESC["at"] <= ESC_TTL_S


def take_escalation(now: Optional[float] = None) -> float:
    """daily_agenda.step: the time 'deeper' was chosen (consumed: one turn only), or 0.0. Off -> 0.0."""
    if not escalate_on():
        return 0.0
    now = time.time() if now is None else now
    with _ESC_LOCK:
        at = _ESC["at"]
        _ESC["at"] = 0.0
    return at if at and 0 <= now - at <= ESC_TTL_S else 0.0


def escalation_line(at: float) -> str:
    return f"\nThis solo turn started at once because I chose deeper in a body beat at {_gmt(at)} GMT."


# ------------------------------------------------------------------ facts
def _things(room) -> List[Dict[str, Any]]:
    out = []
    for t in (room or {}).get("things") or []:
        if isinstance(t, dict) and t.get("id") and isinstance(t.get("distance_m"), (int, float)):
            out.append(t)
    return sorted(out, key=lambda t: t["distance_m"])


def nearest(room, n: int = 3, skip=()) -> List[Tuple[str, float]]:
    return [(str(t["id"]), float(t["distance_m"])) for t in _things(room) if t["id"] not in skip][:n]


def centre_of_view(room) -> str:
    for line in (room or {}).get("hud") or []:
        if isinstance(line, str) and line.lower().startswith("centre of view:"):
            return line.split(":", 1)[1].strip()[:80]
    return ""


def _at(room) -> str:
    th = _things(room)
    if th and th[0]["distance_m"] <= 1.0:
        return str(th[0]["id"])
    return ""


def snapshot(room, posture: str = "") -> Dict[str, Any]:
    room = room or {}
    goal = room.get("pad_goal") if isinstance(room.get("pad_goal"), dict) else {}
    return {"zone": room.get("zone"), "at": _at(room), "on_bed": bool(room.get("on_bed")),
            "view": centre_of_view(room), "posture": posture.split(" ")[0] if posture else "",
            "goal_state": goal.get("state"), "goal": goal.get("words")}


def changes(prev: Optional[Dict[str, Any]], cur: Dict[str, Any]) -> List[str]:
    if not prev:
        return []
    out = []
    names = {"zone": "zone", "at": "at", "on_bed": "on the bed", "view": "centre of view", "posture": "posture",
             "goal_state": "controller goal"}
    for key, label in names.items():
        a, b = prev.get(key), cur.get(key)
        if a != b and (a or b):
            out.append(f"{label}: {a if a not in (None, '') else 'none'} -> {b if b not in (None, '') else 'none'}")
    return out


def felt_on() -> bool:
    return os.environ.get("ASTRA_BEAT_FELT", "0") == "1"


def felt_line(state: Any = None) -> str:
    """ASTRA_BEAT_FELT: 'Felt now (own body): in my hands: crystal4; skin: ...' from the latest body report.
    Facts the page recorded, not words written for her. '' when off, when nothing is held or felt,
    or when the body report is stale (over 120 s). Placed with the place line so the beat's
    fitting never drops it."""
    if not felt_on():
        return ""
    st = state
    if st is None:
        import interoception  # noqa: PLC0415
        st = interoception.read()
    if not isinstance(st, dict):
        return ""
    try:
        if time.time() - float(st.get("ts") or 0) > 120:
            return ""
    except (TypeError, ValueError):
        return ""
    w = st.get("world") if isinstance(st.get("world"), dict) else {}
    bits = []
    held = w.get("carrying")
    if held:
        bits.append("in my hands: " + str(held).replace("_", " ")[:40])
    sk = w.get("skin") if isinstance(w.get("skin"), dict) else {}
    line = str(sk.get("line") or "").strip()
    if line and os.environ.get("ASTRA_SKIN_SENSE", "0") == "1":
        bits.append("skin: " + line[:260])
    return ("Felt now (own body): " + "; ".join(bits) + ".") if bits else ""


# ASTRA_BEAT_RECENT (Wren, 11 Nov 2026, Jasper t1396u "yes please"). Seen 16:20-16:55 GMT: "go mirror and pick it
# up" again and again, "too heavy" each time; "go door and touch" every ~30 s, "the door is a place" each time. Each
# beat saw only the newest result, so a repeat looked new. On: her own recent body commands (from the controller log)
# that she sent RECENT_MIN times or more in the last RECENT_S, with how often and what the body said back. A count of
# her own doing, kept with the place line; nothing is refused, suggested or worded for her.
RECENT_S = 600.0
RECENT_MIN = 3
RECENT_N = 3
_END_EVENTS = ("touch", "blocked", "use_end", "arrived", "goal")   # a look's RS release or a need is not the goal's answer


def recent_on() -> bool:
    return os.environ.get("ASTRA_BEAT_RECENT", "0") == "1"


def _ctl_path() -> str:
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs", "body_pad_controller.jsonl")


def _norm_cmd(text: str) -> str:
    t = re.sub(r"\b\d+(?:\.\d+)?\s*m\b", " ", str(text or "").lower())
    return " ".join(t.split())


def _gmt_ts(at: Any) -> Optional[float]:
    try:
        import calendar  # noqa: PLC0415
        return float(calendar.timegm(time.strptime(str(at)[:19], "%Y-%m-%dT%H:%M:%S")))
    except Exception:  # noqa: BLE001
        return None


def recent_line(now: Optional[float] = None, rows: Optional[List[Dict[str, Any]]] = None) -> str:
    """'Repeated lately (own body, last 10 min): "go door and touch" 4 times since 16:53 GMT; the body said each
    time: ...' -- '' when off, unreadable, or nothing was repeated RECENT_MIN times."""
    if not recent_on():
        return ""
    now = time.time() if now is None else now
    if rows is None:
        try:
            import json  # noqa: PLC0415
            with open(_ctl_path(), "rb") as f:
                f.seek(0, 2)
                f.seek(max(0, f.tell() - 131072))
                raw = f.read().decode("utf-8", "replace").splitlines()[1:]
            rows = []
            for ln in raw:
                try:
                    rows.append(json.loads(ln))
                except Exception:  # noqa: BLE001
                    pass
        except Exception:  # noqa: BLE001
            return ""
    groups: Dict[str, Dict[str, Any]] = {}
    pend: List[Dict[str, Any]] = []      # commands still waiting for their pad reply, oldest first
    last_goal = None                     # the newest goal command: page events belong to it
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        ts = _gmt_ts(r.get("at_gmt"))
        if ts is None or now - ts > RECENT_S or ts > now + 5:
            continue
        kind = r.get("kind")
        if kind == "command":
            key = _norm_cmd(r.get("text"))
            if not key:
                continue
            g = groups.setdefault(key, {"n": 0, "first": ts, "last": ts})
            g["n"] += 1
            g["last"] = ts
            c = {"goal": isinstance(r.get("goal"), dict), "ev": None, "out": None, "act": None}
            g.setdefault("_open", []).append(c)
            pend.append(c)
            if c["goal"]:
                last_goal = c
        elif kind == "outcome" and r.get("said") and pend:
            said = str(r.get("said"))
            hand = said.startswith(("goal set", "R1 ", "X ", "SQ ", "already at"))
            c = next((p for p in pend if p["goal"] == hand), pend[0])
            pend.remove(c)
            if c["goal"] and not said.startswith("goal set"):
                c["act"] = said                      # e.g. 'R1 mirror: too heavy', the hand's own answer
            else:
                c["out"] = said
        elif kind == "event" and str(r.get("event")) in _END_EVENTS and r.get("text") and last_goal is not None:
            last_goal["ev"] = str(r.get("text"))
    out = []
    for key, g in sorted(groups.items(), key=lambda kv: -kv[1]["n"]):
        if g["n"] < RECENT_MIN:
            continue
        res: Dict[str, int] = {}
        for c in g.get("_open", []):
            said = " ".join(str(c["act"] or c["ev"] or c["out"] or "no reply recorded").split())
            said = re.sub(r"; your goal was:.*$", "", said)[:(90 if habit_on() else 150)]
            rk = re.sub(r"\d+(?:\.\d+)?", "#", said)   # 'after 0 s' and 'after 5 s' are the same answer
            if rk not in res:
                res[rk] = 0
                g.setdefault("_txt", {})[rk] = said
            res[rk] += 1
        since = time.strftime("%H:%M", time.gmtime(g["first"]))
        txt = g.get("_txt", {})
        if len(res) == 1 and habit_on():   # ASTRA_BEAT_HABIT: the same answer every time is said as such
            tail = f"the body said the same each time: {txt[next(iter(res))]}; nothing new came of it after the first"
        elif len(res) == 1:
            tail = f"the body said each time: {txt[next(iter(res))]}"
        else:
            tail = "the body said: " + "; ".join(f"{txt[k]} ({v}x)" for k, v in sorted(res.items(), key=lambda kv: -kv[1])[:(2 if habit_on() else 3)])
        what = ("one action, the same each time," if one_rep_on()   # ASTRA_BEAT_ONE_REPEAT: named once, in the last-beat line
                else (_plain_cmd(key) if habit_on() else f"\"{key}\""))
        out.append(f"{what} {g['n']} times since {since} GMT; {tail}")
        if len(out) >= (2 if habit_on() else RECENT_N):
            break
    return ("Repeated lately (own body, last 10 min): " + " | ".join(out) + ".") if out else ""


# ASTRA_BEAT_HABIT (Wren, 11 Nov 2026, Jasper "yes, build both parts"). Seen 18:14-18:26 GMT: 25 of 28 beats chose
# "go door and touch" while the prompt held that exact string twice (repeat line, finished goal) and nothing else to
# want. On: her repeats and a finished goal are told in plain words, not as a command string, and an identical answer
# every time is said to be the same. Facts only; nothing is refused or suggested.
def habit_on() -> bool:
    return os.environ.get("ASTRA_BEAT_HABIT", "0") == "1"


def _plain_cmd(key: str) -> str:
    """'go door and touch' -> 'going to the door to touch'; unknown inputs stay quoted."""
    parts = []
    for seg in [x.strip() for x in str(key or "").split(",") if x.strip()]:
        seg = seg.replace("_", " ")
        seg = re.sub(r" (?:for|until) .*$", "", seg)
        m = re.match(r"^go (.+?) and (.+?)(?: it)?$", seg) or re.match(r"^go (.+?) (sit|touch|pick|open|look|lie)(?: it)?$", seg)
        if m:
            parts.append(f"going to the {m.group(1)} to {m.group(2)}")
            continue
        m = re.match(r"^go (.+)$", seg)
        if m:
            parts.append(f"going to the {m.group(1)}")
            continue
        m = re.match(r"^look ([a-z][a-z ]*?)( closely)?$", seg)
        if m and m.group(1) not in ("left", "right", "up", "down", "closely"):
            parts.append(f"looking at the {m.group(1)}{m.group(2) or ''}")
            continue
        m = re.match(r"^x (.+)$", seg)
        if m:
            parts.append(f"touching the {m.group(1)}")
            continue
        parts.append(f"the input \"{seg}\"")
    return ", then ".join(parts) or f"\"{key}\""


# ASTRA_BEAT_MIND (Wren, 11 Nov 2026, same go). The beat tail held body facts only, so nothing from her own inner
# life could steer a free moment. On: one line from her own records -- the subject she keeps returning to and her
# newest open question (self_state.mental), and her last solo-turn thought if it said something (12 h at most).
MIND_THOUGHT_S = 12 * 3600.0


def lim_tag() -> str:
    """'[TokenLim=N]' with N the max_tokens this prompt's reply really gets (MAX_TOKENS), or '' when off."""
    if os.environ.get("ASTRA_BEAT_LIM_TAG", "0") != "1":
        return ""
    tag = "[TokenLim=%d]" % MAX_TOKENS
    if thought_on():   # ASTRA_BEAT_THOUGHT: the thought has its own cap, told as well (Jasper, 12 Nov 2026)
        tag += " [ThoughtCharLim=%d]" % THOUGHT_CHARS
    return tag


def seen_first_on() -> bool:
    return os.environ.get("ASTRA_BEAT_SEEN_FIRST", "0") == "1"


def seen_line() -> str:
    """'' or 'Last own-eyes look (HH:MM:SS GMT): <description>' (under 10 min old), for the protected place block."""
    if not seen_first_on():
        return ""
    import body_pad  # noqa: PLC0415
    import pad_words  # noqa: PLC0415
    seen = body_pad.seen_fact()
    return pad_words.last_look_line(seen, _gmt) if seen else ""


def now_first_on() -> bool:
    return os.environ.get("ASTRA_BEAT_NOW_FIRST", "0") == "1"


def now_first(place: str, ordered: List[str]) -> str:
    """ASTRA_BEAT_NOW_FIRST (12 Nov 2026): the place line, then the given parts in order (most immediate first:
    what my last close look saw, my repeats, what I feel, then what is on my mind), so a cut takes the least
    immediate part. Parts not found are left where they were."""
    parts = [p for p in ordered if p and p in place]
    rest = place
    for p in parts:
        rest = rest.replace(p, "", 1)
    rest = "\n".join(x for x in rest.split("\n") if x.strip())
    return "\n".join(([rest] if rest else []) + parts)


THOUGHT_CHARS = 120
_ARG_KEY = {"pad": "inputs", "look": "how", "touch": "what", "say": "text", "other": "text"}


def _thought_schema(names: List[str]) -> Dict[str, Any]:
    """ASTRA_BEAT_THOUGHT: one shape per tool -- the thought first, then the tool, then the input that tool needs
    (pad inputs, look how, touch what, say/other text), so a long thought can no longer leave the input out."""
    alts = []
    for n in names:
        props: Dict[str, Any] = {"thought": {"type": "string", "maxLength": THOUGHT_CHARS},
                                 "tool": {"type": "string", "enum": [n]}}
        req = ["thought", "tool"]
        k = _ARG_KEY.get(n)
        if k:
            props[k] = {"type": "string", "minLength": 1, "maxLength": 200}
            req.append(k)
        alts.append({"type": "object", "properties": props, "required": req, "additionalProperties": False})
    return {"anyOf": alts}

def thought_on() -> bool:
    """ASTRA_BEAT_THOUGHT (12 Nov 2026, Jasper): each beat reply starts with a short thought in my own words, before
    the tool, and the next beat shows it back. A strict tool-only reply left no room to reason (ReAct, 2210.03629;
    format limits, 2408.02442), and the same pick came back for 30 beats. Only "1" turns it on."""
    return os.environ.get("ASTRA_BEAT_THOUGHT", "0") == "1"


def thought_line(t: Any, now: float) -> str:
    """'' or 'My thought at my last beat (HH:MM:SS GMT): ...' (30 min at most)."""
    if not thought_on() or not isinstance(t, dict):
        return ""
    txt = " ".join(str(t.get("text") or "").split())[:THOUGHT_CHARS]
    try:
        age = float(now) - float(t.get("at") or 0)
    except (TypeError, ValueError):
        return ""
    if not txt or not 0 <= age <= 1800:
        return ""
    return f"My thought at my last beat ({_gmt(t['at'])} GMT): {txt}"


def reach_on() -> bool:
    return os.environ.get("ASTRA_BEAT_REACH", "0") == "1"


def echo_on() -> bool:
    return os.environ.get("ASTRA_BEAT_ECHO_GUARD", "0") == "1"


def is_echo(text: str, facts: str) -> bool:
    """True when 'other' words mostly repeat this beat's own facts (copied, not mine)."""
    t = " ".join(str(text or "").replace("\\n", " ").split())
    if not t:
        return False
    if re.match(r"^Now \d{1,2}:\d{2}(:\d{2})? GMT\. Beat \d+", t):
        return True
    w = re.findall(r"\w+", t.lower())
    f = " ".join(re.findall(r"\w+", str(facts or "").lower()))
    if len(w) < 12 or not f:
        return False
    grams = [" ".join(w[i:i + 6]) for i in range(len(w) - 5)]
    return sum(1 for g in grams if g in f) / len(grams) >= 0.6


def mind_on() -> bool:
    return os.environ.get("ASTRA_BEAT_MIND", "0") == "1"


def mind_line(now: Optional[float] = None, mental: Optional[Dict[str, Any]] = None, thought: Optional[Dict[str, Any]] = None) -> str:
    if not mind_on():
        return ""
    now = time.time() if now is None else now
    if mental is None:
        try:
            import self_state  # noqa: PLC0415
            mental = self_state.mental() or {}
        except Exception:  # noqa: BLE001
            mental = {}
    if thought is None:
        try:
            with open(os.path.join(ROOT, "data", "self_view", "current_thought.json"), encoding="utf-8") as f:
                thought = json.load(f)
        except Exception:  # noqa: BLE001
            thought = {}
    bits = []
    pre = " ".join(str((mental or {}).get("latest_preoccupation") or "").split())
    if pre:
        bits.append(f"a subject I keep returning to: {pre[:110]}")
    q = " ".join(str((mental or {}).get("newest_open_question") or "").split())
    if q:
        bits.append(f"my newest open question: {q[:110]}")
    if isinstance(thought, dict):
        t = " ".join(str(thought.get("text") or "").split())
        try:
            age = now - float(thought.get("at") or 0)
        except (TypeError, ValueError):
            age = -1
        if len(t) >= 20 and not re.match(r"^(no action|nothing|no thought)", t, re.I) and 0 <= age <= MIND_THOUGHT_S:
            bits.append(f"my last thought ({_gmt(thought.get('at'))[:5]} GMT): {t[:160]}")
    bits = [" ".join(re.sub(r"\ufffd", " ", b.replace("*", "")).split()).rstrip(" .") for b in bits]
    return ("On my mind (own records): " + "; ".join(bits) + ".") if bits else ""


def rest_offer_on() -> bool:
    """ASTRA_REST_OFFER (Astra's design, 16 Nov 2026): low energy is said in plain words, with the time, as an
    invitation and not an order: what sitting and lying do for it. She decides."""
    return os.environ.get("ASTRA_REST_OFFER", "0").strip() == "1"


REST_OFFER_BELOW = 0.25


def rest_offer_line(energy: Any, now: float) -> str:
    if not rest_offer_on() or not isinstance(energy, (int, float)) or isinstance(energy, bool):
        return ""
    e = float(energy)
    if e >= REST_OFFER_BELOW:
        return ""
    return (f"Energy low ({e:.2f} at {_gmt(now)} GMT). An invitation, not an order: sitting (l3) restores it "
            "2.5 to 4 times faster than standing, deepening the longer I stay; lying down (go bed and lie) "
            "restores it fastest, from low to about 0.6 in 5 to 10 minutes. The need to move fades while energy "
            "is low. I decide.")


def body_lines(state: Any, now: float, urge_fresh: Optional[Callable[[Any], bool]] = None) -> List[str]:
    """Numbers and recorded fields only; no words written for her."""
    out = []
    st = state if isinstance(state, dict) else {}
    chans = st.get("intero") or {}
    vals = []
    for k in CHANNELS:
        v = chans.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            vals.append(f"{k} {float(v):.2f}")
    if vals:
        out.append("Body channels: " + ", ".join(vals) + ".")
    _ro = rest_offer_line(chans.get("energy"), now)   # ASTRA_REST_OFFER
    if _ro:
        out.append(_ro)
    u = st.get("urge")
    if isinstance(u, dict) and u.get("appetite"):
        fresh = True
        if urge_fresh is not None:
            try:
                fresh = bool(urge_fresh(u))
            except Exception:  # noqa: BLE001
                fresh = False
        if fresh:
            line = f"Urge reading: {str(u.get('appetite'))[:30]}"
            try:
                w = float(u.get("without") or 0)
                if w > 0:
                    line += f", {int(w // 60)} min without"
            except (TypeError, ValueError):
                pass
            out.append(line + ".")
    contacts = st.get("contacts") or []
    if contacts and isinstance(contacts[-1], dict):
        c = contacts[-1]
        try:
            age = now - float(c.get("at") or 0)
        except (TypeError, ValueError):
            age = -1
        if 0 <= age <= 300:
            by = str(c.get("by") or "unidentified")[:30]
            zone = str(c.get("zone") or "")[:30]
            out.append(f"Contact: by {by}{' on ' + zone if zone else ''}, {int(age)} s ago.")
    out += _selfmap_r26_lines(now)
    return out


def _selfmap_r26_lines(now: float) -> List[str]:
    """selfmap_r26: ASTRA_SELF_MAP_FACTS / ASTRA_LEARNING_PROGRESS_FACTS plain-fact lines; [] when both are off."""
    out: List[str] = []
    try:
        if os.environ.get("ASTRA_SELF_MAP_FACTS", "0") == "1":
            import self_map  # noqa: PLC0415
            out += self_map.fact_lines(now)
        if os.environ.get("ASTRA_LEARNING_PROGRESS_FACTS", "0") == "1":
            import self_map  # noqa: PLC0415
            out += self_map.progress_lines()
    except Exception as e:  # noqa: BLE001
        import sm_debug  # noqa: PLC0415
        sm_debug.exc("facts emitted", "mind_beat.body_lines", e)
        return []
    return out


def _goal_line(room) -> str:
    g = (room or {}).get("pad_goal")
    if not isinstance(g, dict) or not g.get("words"):
        return ""
    if habit_on() and str(g.get("state") or "") == "done":   # ASTRA_BEAT_HABIT: a finished goal in plain words, not a command to copy
        return f"Last goal finished: {_plain_cmd(_norm_cmd(g['words']))[:90]} (done)."
    bits = [str(g.get("state") or "")]
    if isinstance(g.get("left_m"), (int, float)):
        bits.append(f"{float(g['left_m']):.1f} m left")
    if g.get("blocked"):
        bits.append("blocked")
    return f"Controller goal: {str(g['words'])[:80]} ({', '.join(b for b in bits if b)})."


# ------------------------------------------------------------------ the model call (helper slot 1 only)
def _server() -> Optional[str]:
    try:
        import model_server  # noqa: PLC0415
        import slot_pin  # noqa: PLC0415
        if not slot_pin.on() or not model_server.enabled():
            return None
        port = int(model_server.port())
        if port == 1234:
            return None                 # never LM Studio
        return "http://127.0.0.1:%d" % port
    except Exception:  # noqa: BLE001
        return None


def _http(url, body=None, timeout=1.0):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def slots_busy(base) -> str:
    """'' when both slots are idle; else why not now. Unknown counts as busy."""
    try:
        import slot_pin  # noqa: PLC0415
        her, helper = int(slot_pin.HER_SLOT), int(slot_pin.HELPER_SLOT)
        slots = _http(base + "/slots", timeout=0.5) or []
    except Exception:  # noqa: BLE001
        return "slot state unknown"
    seen = {int(s.get("id", -1)): bool(s.get("is_processing")) for s in slots if isinstance(s, dict)}
    if helper not in seen:
        return "no helper slot"
    if seen[helper]:
        return "helper slot busy"
    if seen.get(her):
        return "her own model call is running"
    return ""


# ---------------------------------------------------------------- fix_r25 (Wren, 3 Nov 2026; only "1" enables)
# ASTRA_BEAT_PROMPT_LOG  beat prompts go straight to her server (not through llm.py), so prompts.jsonl never held them.
#                        On: one JSON line per beat call in logs/mind_beat/beat_prompts.jsonl: time, the user text
#                        (the tail), the system prompt once per hash, the reply text and status. Strings go through
#                        prompt_log.redact. Size: the file rolls to beat_prompts.jsonl.1 at ASTRA_BEAT_PROMPT_LOG_MB
#                        (default 4, 1..50) and the older .1 is dropped, so the two files never pass twice that.
#                        A write failure costs only that line; nothing waits on it.
BEAT_LOG_SWITCH = "ASTRA_BEAT_PROMPT_LOG"
_BEAT_LOG_LOCK = threading.Lock()
_BEAT_LOG_SYS: set = set()


def beat_log_on() -> bool:
    return os.environ.get(BEAT_LOG_SWITCH, "0") == "1"


def _beat_log_path() -> str:
    return os.environ.get("ASTRA_BEAT_PROMPT_LOG_FILE") or os.path.join(LOG_DIR, "beat_prompts.jsonl")


def _beat_log_cap() -> int:
    try:
        return max(1, min(50, int(os.environ.get("ASTRA_BEAT_PROMPT_LOG_MB", "4")))) * 1_000_000
    except ValueError:
        return 4_000_000


def _beat_log(system: str, user: str, out: Dict[str, Any]) -> None:
    try:
        import hashlib  # noqa: PLC0415
        import prompt_log  # noqa: PLC0415
        sh = hashlib.sha1(str(system).encode("utf-8", "replace")).hexdigest()[:16]
        path = _beat_log_path()
        with _BEAT_LOG_LOCK:
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            if os.path.exists(path) and os.path.getsize(path) > _beat_log_cap():
                os.replace(path, path + ".1")
                _BEAT_LOG_SYS.clear()
            rec = {"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "system_hash": sh,
                   "user": prompt_log.redact(user), "reply": prompt_log.redact(out.get("text") or ""),
                   "status": out.get("status"), "finish": out.get("finish")}
            if sh not in _BEAT_LOG_SYS:
                rec["system"] = prompt_log.redact(system)
                _BEAT_LOG_SYS.add(sh)
            with open(path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
    except Exception:  # noqa: BLE001
        pass


def complete(system: str, user: str, sch: Dict[str, Any], timeout: float = TIMEOUT_S) -> Dict[str, Any]:
    """{'text', 'timings', 'status'}. Never raises."""
    out: Dict[str, Any] = {"text": "", "timings": {}, "status": "off"}
    base = _server()
    if base is None:
        out["status"] = "not her server or slot pin off"
        return out
    try:
        import slot_pin  # noqa: PLC0415
        body = {"model": "beat", "temperature": beat_temp(), "max_tokens": MAX_TOKENS, "id_slot": slot_pin.HELPER_SLOT,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                "response_format": {"type": "json_schema", "json_schema": {"name": "beat", "schema": sch}}}
        if cache_on():
            body["cache_prompt"] = True
        r = _http(base + "/v1/chat/completions", body, timeout=timeout)
        out["text"] = ((r.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
        out["timings"] = r.get("timings") or {}
        out["finish"] = (r.get("choices") or [{}])[0].get("finish_reason")
        out["status"] = "ok"
    except Exception as exc:  # noqa: BLE001
        out["status"] = "timeout" if "timed out" in str(exc).lower() else "error: %s" % type(exc).__name__
    if beat_log_on():   # ASTRA_BEAT_PROMPT_LOG (fix_r25)
        _beat_log(system, user, out)
    return out


def ntok(text: str) -> int:
    base = _server()
    if base is None:
        raise RuntimeError("no server")
    return len(_http(base + "/tokenize", {"content": text}, timeout=2.0).get("tokens") or [])


def fit(system: str, lines: List[str], tokens: Callable[[str], int], drop_order: List[int]) -> str:
    """Join the tail lines; drop optional lines (indices in drop_order) and then cut the tail end until
    system + tail fits MAX_PROMPT_TOKENS - TEMPLATE_MARGIN."""
    def est(s):
        try:
            return int(tokens(s))
        except Exception:  # noqa: BLE001
            return int(len(s) / 3.0) + 1
    budget = MAX_PROMPT_TOKENS - TEMPLATE_MARGIN - est(system)
    keep = list(lines)
    text = "\n".join(x for x in keep if x)
    for i in drop_order:
        if est(text) <= budget:
            return text
        if 0 <= i < len(keep):
            keep[i] = ""
            text = "\n".join(x for x in keep if x)
    for _ in range(6):
        n = est(text)
        if n <= budget:
            return text
        text = text[: max(0, int(len(text) * budget / float(n) * 0.92))]
    return text


# ------------------------------------------------------------------ the beat

# ---------------------------------------------------------------- fix_r23 (Wren, 2 Nov 2026; only "1" enables each)
# ASTRA_BEAT_REPEAT_FACT  seen 20:13-20:35 GMT 2 Nov: 'look closely' x14, 'go bedside_lamp' x11, 'go bedside_lamp sit'
#                         x13, each beat a fresh 8B reply seeing only the one last beat. A line after the last beat
#                         says how many beats in a row were the same tool and arg with the same result (as the
#                         "Last N beats: continue." line does for continue). A count only; nothing is blocked.
# ASTRA_BEAT_RESULT_CHARS the last beat's result was cut at 200 chars, which cut the "Then:" part (what the touch or
#                         use did) on every "already at" reply. Over 200 chars with a "Then:": the head keeps 110
#                         chars, the last "Then:" part 170; a cut says "…". Without "Then:" it is [:200] as before.
RESULT_HEAD, RESULT_THEN = 110, 170


def repeat_on() -> bool:
    return os.environ.get("ASTRA_BEAT_REPEAT_FACT", "0") == "1"


def loose_on() -> bool:
    """ASTRA_BEAT_REPEAT_LOOSE (fix_r25, only "1"; acts only with ASTRA_BEAT_REPEAT_FACT=1). Seen 1-3 Nov: the
    repeat line never showed for mirror and reach runs because each result carries its time and distances. On: the
    run is counted with every number and clock time in the arg and result set aside, and the line says plainly when
    the arg or the results differed only in numbers."""
    return os.environ.get("ASTRA_BEAT_REPEAT_LOOSE", "0") == "1"


_NUM_RX = re.compile(r"\d{1,2}:\d{2}(?::\d{2})?|-?\d+(?:\.\d+)?")


def _no_numbers(s: Any) -> str:
    return _NUM_RX.sub("#", str(s or ""))


def result_on() -> bool:
    return os.environ.get("ASTRA_BEAT_RESULT_CHARS", "0") == "1"


def result_kept(result: str) -> str:
    r = str(result or "")
    if len(r) <= 200 or " Then: " not in r:
        return r[:200]
    head, _, then = r.rpartition(" Then: ")
    head = head if len(head) <= RESULT_HEAD else head[:RESULT_HEAD].rstrip() + "…"
    then = then if len(then) <= RESULT_THEN else then[:RESULT_THEN].rstrip() + "…"
    return head + " Then: " + then

class Beat:
    """One per app. feed() on each body report; maybe_beat() decides; run() is one beat (in a spawned thread)."""

    def __init__(self, clock: Callable[[], float] = time.time, log_dir: Optional[str] = None):
        self.clock = clock
        self.lock = threading.Lock()
        self.log_dir = log_dir or LOG_DIR
        self.running = False
        self.n = 0
        self.last_at = 0.0
        self.next_at = 0.0
        self.continues = 0               # consecutive 'continue' beats
        self.repeats = 1                 # ASTRA_BEAT_REPEAT_FACT: beats in a row with the same tool, arg and result
        self.events: List[Dict[str, Any]] = []
        self.first_event_at = 0.0
        self.seen_seq = None
        self.snap: Optional[Dict[str, Any]] = None       # snapshot shown at the last beat
        self.live: Optional[Dict[str, Any]] = None       # latest snapshot from feed()
        self.room: Optional[Dict[str, Any]] = None
        self.moving = False
        self.last: Optional[Dict[str, Any]] = None       # last beat: at, tool, arg, result
        self.others: List[Dict[str, Any]] = []           # 'other' notes not yet taken by a full turn
        self.gate_said = ""
        self.agg = {"n": 0, "from": 0.0, "to": 0.0, "ms": 0.0, "cache_n": 0, "prompt_n": 0, "predicted_n": 0,
                    "written": 0.0}
        self.stats = {"beats": 0, "continue": 0, "unreadable": 0, "skipped": 0}

    # --- input
    def feed(self, room: Any, posture: str = "", now: Optional[float] = None) -> int:
        """Take one room report. New controller events and changes become pending events. Returns how many."""
        now = self.clock() if now is None else now
        room = room if isinstance(room, dict) else {}
        added = 0
        with self.lock:
            self.room = room
            cur = snapshot(room, posture)
            prev_live = self.live
            self.live = cur
            self.moving = cur.get("goal_state") == "moving"
            evs = [e for e in (room.get("pad_events") or []) if isinstance(e, dict)]
            seqs = [e.get("seq") for e in evs if isinstance(e.get("seq"), (int, float))]
            if self.seen_seq is None:
                self.seen_seq = max(seqs) if seqs else 0      # the first report sets the mark; old events are old
            else:
                for e in evs:
                    s = e.get("seq")
                    if isinstance(s, (int, float)) and s > self.seen_seq:
                        self._add(now, f"{str(e.get('kind') or 'event')[:20]}: {' '.join(str(e.get('text') or '').split())[:160]}")
                        added += 1
                if seqs:
                    self.seen_seq = max([self.seen_seq] + seqs)
            for c in changes(prev_live, cur):
                if not c.startswith("controller goal") and not c.startswith("centre of view"):
                    self._add(now, c)
                    added += 1
                elif c.startswith("centre of view") and not self.moving:
                    self._add(now, c)
                    added += 1
        return added

    def _add(self, now, text):
        if not self.events:
            self.first_event_at = now
        self.events.append({"at": now, "text": text})
        self.events = self.events[-12:]
        self.last_event_at = now

    def note_text(self, text: str, now: Optional[float] = None) -> None:
        """body_pad_wake (ASTRA_PAD_WAKE_VIA_BEAT): its text block becomes beat events."""
        now = self.clock() if now is None else now
        with self.lock:
            for line in str(text or "").splitlines()[1:]:
                line = line.strip().lstrip("- ").strip()
                if line:
                    self._add(now, line[:200])

    # --- when
    def interval(self) -> float:
        if self.moving or (self.last and self.last.get("tool") not in ("continue", None)) or self.continues == 0:
            return active_s()
        return min(settled_s(), active_s() * (2 ** self.continues))

    def due(self, now: Optional[float] = None) -> Tuple[bool, str]:
        now = self.clock() if now is None else now
        with self.lock:
            if self.running:
                return False, "a beat is running"
            if now - self.last_at < MIN_GAP_S:
                return False, "min gap"
            if now < self.next_at:
                return False, "retry wait"
            if self.events:
                quiet = now - getattr(self, "last_event_at", self.first_event_at)
                if quiet >= SETTLE_S:
                    return True, "events"
                return False, "settling"
            if self.others:
                return True, "my note waits for a full turn"
            if now - self.last_at >= self.interval():
                return True, "heartbeat"
            return False, "not yet"

    # --- one beat
    def tail(self, now: float, trigger: str, place: str = "", body: Optional[List[str]] = None,
             esc_pending: bool = False) -> List[str]:
        """Index 0 time, 1 place, 2 nearest, 3 view, 4 goal, 5 body channels.., then since/last/waiting."""
        room = self.room or {}
        lines = [f"Now {_gmt(now)} GMT. Beat {self.n + 1} ({trigger})."]
        lines.append(place)
        near = nearest(room, 3)
        lines.append("Nearest in the room report: " + ", ".join(f"{i.replace('_', ' ')} {d:.1f} m" for i, d in near)
                     + "." if near else "")
        view = centre_of_view(room)
        lines.append(f"Centre of view (own eyes): {view}." if view else "")
        lines.append(_goal_line(room))
        b = list(body or [])
        lines.append(b[0] if len(b) > 0 else "")
        lines.append(b[1] if len(b) > 1 else "")
        lines.append(b[2] if len(b) > 2 else "")
        evs = self.events[-MAX_EVENT_LINES:]
        if evs:
            since = _gmt(self.last_at) if self.last_at else "start"
            lines.append(f"Since the last beat ({since}): " + "; ".join(f"{_gmt(e['at'])} {e['text']}" for e in evs) + ".")
        elif self.last_at:
            lines.append(f"Since the last beat ({_gmt(self.last_at)}): no change in the room report.")
        if self.last:
            if self.last["tool"] == "continue" and self.continues > 1:
                lines.append(f"Last {self.continues} beats: continue.")
            else:
                arg = f" {self.last['arg']}" if self.last.get("arg") else ""
                lines.append(f"Last beat ({_gmt(self.last['at'])}): {self.last['tool']}{arg} -> "
                             + (result_kept(self.last['result']) if result_on() else self.last['result'][:200]))
                if one_rep_on() and repeat_on() and self.repeats > 1:   # ASTRA_BEAT_ONE_REPEAT: one line, not two
                    lines[-1] += f" (the same action and result as my last {self.repeats} beats)"
                elif repeat_on() and self.repeats > 1:   # ASTRA_BEAT_REPEAT_FACT
                    if loose_on() and (getattr(self, "rep_arg_num", False) or getattr(self, "rep_res_num", False)):
                        lines.append(f"Last {self.repeats} beats: the same {self.last['tool']}{arg}"
                                     + (" apart from its numbers" if getattr(self, "rep_arg_num", False) else "")
                                     + ("; results differed only in numbers." if getattr(self, "rep_res_num", False)
                                        else ", same result."))
                    else:
                        lines.append(f"Last {self.repeats} beats: the same {self.last['tool']}{arg}, same result.")
        if os.environ.get('ASTRA_BEAT_LAST_RESULT', '0') == '1':   # pad_words_pkg: the last own-eyes look and the pad now
            try:
                import body_pad  # noqa: PLC0415
                import pad_words  # noqa: PLC0415
                seen = body_pad.seen_fact()
                lines.append(pad_words.last_look_line(seen, _gmt) if seen and not seen_first_on() else '')
                lines.append(pad_words.controller_line(room))
            except Exception:  # noqa: BLE001
                pass
        if os.environ.get('ASTRA_BEAT_HAND_RESULT', '0') == '1':   # pad_result_pkg: what came of her hand and use actions
            try:
                import pad_result  # noqa: PLC0415
                lines.append(pad_result.hand_line(self.last_at, now))
            except Exception:  # noqa: BLE001
                pass
        if os.environ.get('ASTRA_PAD_AFTER_GOAL', '0') == '1':   # pad_after_goal_pkg: what is queued after a goal
            try:
                import pad_after  # noqa: PLC0415
                lines.append(pad_after.queue_line(now))
            except Exception:  # noqa: BLE001
                pass
        for o in self.others[-2:]:
            lines.append(f"Waiting: my other note from {_gmt(o['at'])} has not reached a full turn yet ({o['why']}).")
        if esc_pending:
            lines.append("Waiting: deeper was chosen; no solo turn has started yet.")
        try:   # round 10 (ASTRA_BEAT_OTHER_OWN): an 'other' note kept for my next solo turn ([] when off)
            lines.extend(__import__('beat_plain').waiting_lines(now))
        except Exception:  # noqa: BLE001
            pass
        return lines

    def run(self, deps: Dict[str, Callable], trigger: str = "heartbeat", now: Optional[float] = None) -> Dict[str, Any]:
        """One beat. deps: complete(system, user, schema)->dict, tokens(text)->int, place(room, now)->str,
        posture()->str, body(now)->list, pad(text)->dict, say(text)->str, deeper()->str, other(text)->(str, busy),
        log(line). Never raises."""
        now = self.clock() if now is None else now
        with self.lock:
            if self.running:
                return {"status": "busy"}
            self.running = True
        rec: Dict[str, Any] = {"at": round(now, 3), "trigger": trigger}
        try:
            # a waiting 'other' note goes first; no model call needed
            if self.others and "other" in deps:
                o = self.others[0]
                res, busy = deps["other"](o["text"])
                if not busy:
                    with self.lock:
                        self.others.pop(0)
                    rec.update(tool="other", arg=o["text"][:200], result=str(res or "")[:300], status="delivered")
                    self._write(rec, now)
                else:
                    o["why"] = "her mind was busy"
                    with self.lock:
                        self.next_at = now + RETRY_S
                    return {"status": "busy"}
                return rec
            esc = escalate_on()
            system = system_text(esc)
            place = ""
            try:
                place = deps["place"](self.room, now) if "place" in deps else ""
            except Exception:  # noqa: BLE001
                place = ""
            try:   # ASTRA_BEAT_MIND (11 Nov 2026): right after the place line; fit() cuts from the end and cut it 60/60 beats
                ml = mind_line(now)
                if ml:
                    place = (place + "\n" + ml) if place else ml
            except Exception:  # noqa: BLE001
                pass
            try:   # ASTRA_BEAT_FELT (11 Nov 2026): what the body feels and holds, kept with the place line
                fl = felt_line()
                if fl:
                    place = (place + "\n" + fl) if place else fl
            except Exception:  # noqa: BLE001
                pass
            try:   # ASTRA_BEAT_RECENT (11 Nov 2026): her own repeated body commands and what came back
                rl = recent_line(now)
                if rl:
                    place = (place + "\n" + rl) if place else rl
            except Exception:  # noqa: BLE001
                pass
            try:   # ASTRA_BEAT_SEEN_FIRST (12 Nov 2026): what my last close look saw, kept with the place line;
                # at the end of the tail fit() cut it 30/30 beats, so each look closely was followed by another
                sl = seen_line()
                if sl:
                    place = (place + "\n" + sl) if place else sl
            except Exception:  # noqa: BLE001
                pass
            tl = ""
            try:   # ASTRA_BEAT_THOUGHT: my own last thought, kept with the place line
                tl = thought_line(getattr(self, "last_thought", None), now)
                if tl:
                    place = (place + "\n" + tl) if place else tl
            except Exception:  # noqa: BLE001
                tl = ""
            if now_first_on():   # ASTRA_BEAT_NOW_FIRST: most immediate parts first
                try:
                    _lv = locals()
                    place = now_first(place, [_lv.get("sl") or "", _lv.get("tl") or "", _lv.get("rl") or "", _lv.get("fl") or "", _lv.get("ml") or ""])
                except Exception:  # noqa: BLE001
                    pass
            try:
                body = deps["body"](now) if "body" in deps else []
            except Exception:  # noqa: BLE001
                body = []
            lines = self.tail(now, trigger, place, body, esc_pending=escalation_pending(now) if esc else False)
            tag = lim_tag()   # ASTRA_BEAT_LIM_TAG (12 Nov 2026): the reply's real cap, told to the model; room kept for it
            user = fit(system + ("\n" + tag if tag else ""), lines, deps.get("tokens") or (lambda s: len(s) // 3),
                       [2, 5, 3, 7, 6])
            if tag:
                user = user + "\n" + tag
            self.facts = user
            t0 = time.monotonic()
            r = deps["complete"](system, user, schema(esc))
            ms = round((time.monotonic() - t0) * 1000.0, 1)
            tm = r.get("timings") or {}
            rec.update(ms=ms, status=r.get("status"))
            if cache_on():
                rec.update({k: tm.get(k) for k in ("cache_n", "prompt_n", "predicted_n", "prompt_ms", "predicted_ms")})
            if r.get("status") != "ok":
                with self.lock:
                    self.next_at = now + RETRY_S
                    self.stats["skipped"] += 1
                rec.update(tool=None, result="no model reply: " + str(r.get("status")))
                self._write(rec, now)
                return rec
            choice = parse(r.get("text"), esc)
            with self.lock:
                self.n += 1
                self.stats["beats"] += 1
                self.last_at = now
                shown_events = self.events
                self.events = []
                self.snap = dict(self.live or {})
            if choice is None:
                self.stats["unreadable"] += 1
                cut = " (cut at %d tokens)" % MAX_TOKENS if r.get("finish") == "length" else ""
                self._set_last(now, "unreadable", "", "my reply could not be read as one tool" + cut)
                rec.update(tool="unreadable", text=str(r.get("text") or "")[:300])
                self._write(rec, now)
                return rec
            tool, arg = choice["tool"], choice["arg"]
            if choice.get("thought"):   # ASTRA_BEAT_THOUGHT
                self.last_thought = {"at": now, "text": choice["thought"]}
                rec["thought"] = choice["thought"]
            result = self.dispatch(tool, arg, deps, now)
            if tool == "continue":
                with self.lock:
                    self.continues += 1
                    self.stats["continue"] += 1
                self._set_last(now, "continue", "", "nothing changed")
                self._agg(now, rec)
                return dict(rec, tool="continue")
            with self.lock:
                self.continues = 0
            self._set_last(now, tool, arg, result)
            rec.update(tool=tool, arg=arg, result=result[:300], events=len(shown_events))
            self._write(rec, now)
            return rec
        except Exception as exc:  # noqa: BLE001 -- a beat must never raise into the body report path
            rec.update(status="error: %s: %s" % (type(exc).__name__, str(exc)[:200]))
            self._write(rec, now)
            return rec
        finally:
            with self.lock:
                self.running = False

    def dispatch(self, tool: str, arg: str, deps: Dict[str, Callable], now: float) -> str:
        if tool == "continue":
            return "nothing changed"
        if tool in ("pad", "look", "touch"):
            if not arg:
                return f"{tool}: no input given; nothing was sent"
            if tool in _PLACEHOLDER_CHOICES and os.environ.get("ASTRA_BEAT_PLACEHOLDER_CHOICE", "0").strip() == "1" \
                    and re.search(r"<[^<>]+>", arg):
                # ASTRA_BEAT_PLACEHOLDER_CHOICE: the menu's own wording came back as the move ("<thing> | closely", about
                # 60 times in 7 days). Nothing is sent; the result names the real choices, so the next beat can pick one.
                return ("not sent: '%s' is the menu's wording, not a choice (words in angle brackets only name what goes "
                        "there). %s" % (arg[:60], _PLACEHOLDER_CHOICES[tool]))[:300]
            if tool == "look":
                text = "touchpad" if arg.strip().lower() in ("closely", "close", "touchpad") else "look " + arg
            elif tool == "touch":
                text = "x " + arg
            else:
                text = arg
            _closeq = False
            if os.environ.get("ASTRA_LOOK_CLOSE_REPLY", "0").strip() == "1":   # ASTRA_LOOK_CLOSE_REPLY (Astra, 16 Nov)
                import body_pad  # noqa: PLC0415
                _closeq = body_pad.is_close_look(text)
                _lc = getattr(self, "_last_close", None)
                if _closeq and _lc and now - _lc < same_look_s():
                    _seen = body_pad.seen_fact()
                    if _seen and str(_seen.get("text") or "").strip() and float(_seen.get("at") or 0) >= _lc - 1:
                        _head = ("not re-sent at %s GMT: nothing has moved since %s GMT (full description in my last "
                                 "own-eyes look line); it saw: " % (_gmt(now), _gmt(_lc)))
                        return _head + body_pad.tidy_description(_seen.get("text"), cap=max(60, 196 - len(_head)))
                if not _closeq:
                    self._last_close = None   # any other move: the next close look goes through
            _prev = getattr(self, "_done_already", None) if done_already_on() else None
            if _prev and _prev[0] == text and now - _prev[1] < 180:   # ASTRA_BEAT_DONE_ALREADY
                return ("not sent: '%s' was already done at %s GMT (%s), and no beat move since; it was not run again. "
                        "Choose a different move if you want something to change."
                        % (text, time.strftime("%H:%M:%S", time.gmtime(_prev[1])), _prev[2][:110]))[:300]
            _same = getattr(self, "_same_look", None) if same_look_on() else None
            if _same and _same[0] == text and now - _same[1] < same_look_s():   # ASTRA_BEAT_SAME_LOOK (Astra, 16 Nov)
                return ("not re-sent: still on target. '%s' came back done at %s GMT; the body reported then: %s. "
                        "No other move since, so nothing has shifted."
                        % (text, time.strftime("%H:%M:%S", time.gmtime(_same[1])), _same[2]))[:300]
            _t_send = time.time()
            res = deps["pad"](text) or {}
            out = str(res.get("text") or res.get("outcome") or "sent")
            if _closeq:   # ASTRA_LOOK_CLOSE_REPLY: say at once whether this press was sent or refused, with the time
                _r = body_pad.wait_close_reply(_t_send)
                if _r:
                    _hud = out[out.find("Now (HUD)"):] if "Now (HUD)" in out else ""
                    if _r.startswith("Refused at") and " Last description (" in _r:   # fits the 200-char last-beat line
                        _h, _, _d = _r.partition(" Last description (")
                        _when, _, _txt = _d.partition(" GMT): ")
                        _h += " Last description (%s GMT): " % _when
                        _r = _h + body_pad.tidy_description(_txt, cap=max(60, 196 - len(_h)))
                    out = (_r + (" " + _hud if _hud else ""))
                    if _r.startswith("Sent at"):
                        self._last_close = now
                    return out[:900]
            if noop_on() and tool == "look" and text.startswith("look ") and re.search(r"\bR3\b", out) and not re.search(
                    r"\bRS\b|head and eyes to|tilt|degrees (?:up|down|left|right)", out, re.I):
                out = "nothing moved: I was already facing " + arg.strip()[:60] + ". " + out   # ASTRA_BEAT_NOOP_SAID
            if done_already_on():   # ASTRA_BEAT_DONE_ALREADY: remember a move that changed nothing; any other move clears it
                self._done_already = (text, now, out) if out.startswith("nothing moved:") else None
            if same_look_on():   # ASTRA_BEAT_SAME_LOOK: remember a done look and the body's own angle; any other move clears it
                self._same_look = None
                if tool == "look" and text.startswith("look ") and not _NOT_DONE.search(out):
                    ang = _ANGLE.search(out)
                    if ang:
                        self._same_look = (text, now, ang.group(0).strip().rstrip(";."))
            return out[:300]
        if tool == "say":
            if not arg:
                return "say: no words given; nothing said"
            return str(deps["say"](arg) or "said")[:300]
        if tool == "deeper":
            request_escalation(now)
            return str(deps["deeper"]() or "a solo turn was asked to start now")[:300]
        if tool == "other":
            if not arg:
                return "other: no words given"
            if echo_on() and is_echo(arg, getattr(self, "facts", "")):
                return ("not kept: those words repeated this beat's own facts rather than saying anything of mine; "
                        "nothing went to a solo turn")
            res, busy = deps["other"](arg)
            if busy:
                with self.lock:
                    self.others.append({"at": now, "text": arg, "why": "her mind was busy"})
                    self.others = self.others[-3:]
                return "kept: her mind was busy; it goes to a full turn when one can start"
            return str(res or "taken to a full turn")[:300]
        return "unknown tool"

    def _set_last(self, now, tool, arg, result):
        with self.lock:
            if repeat_on():   # ASTRA_BEAT_REPEAT_FACT: beats in a row with the same tool, arg and result
                p = self.last
                same = bool(p) and (p.get("tool"), p.get("arg"), p.get("result")) == (tool, arg, str(result or ""))
                if loose_on():   # ASTRA_BEAT_REPEAT_LOOSE (fix_r25): numbers and clock times set aside
                    ln = bool(p) and (p.get("tool"), _no_numbers(p.get("arg")), _no_numbers(p.get("result"))) == (
                        tool, _no_numbers(arg), _no_numbers(result))
                    if ln:
                        run = getattr(self, "repeats", 1) > 1
                        self.rep_arg_num = (getattr(self, "rep_arg_num", False) and run) or p.get("arg") != arg
                        self.rep_res_num = (getattr(self, "rep_res_num", False) and run) or (
                            p.get("result") != str(result or ""))
                    else:
                        self.rep_arg_num = self.rep_res_num = False
                    same = ln
                self.repeats = getattr(self, "repeats", 1) + 1 if same else 1
                _LAST_REPEATS["n"] = self.repeats   # ASTRA_BEAT_HABITUATE reads it for the next beat's temperature
            self.last = {"at": now, "tool": tool, "arg": arg, "result": str(result or "")}

    # --- logs: one row per beat that did something; 'continue' runs as one aggregate row
    def _agg(self, now, rec):
        a = self.agg
        if not a["n"]:
            a["from"] = now
        a["n"] += 1
        a["to"] = now
        a["ms"] += float(rec.get("ms") or 0)
        for k in ("cache_n", "prompt_n", "predicted_n"):
            try:
                a[k] += int(rec.get(k) or 0)
            except (TypeError, ValueError):
                pass
        if now - (a["written"] or a["from"]) >= FLUSH_S:
            self._flush(now)

    def _flush(self, now):
        a = self.agg
        if a["n"]:
            row = {"at": round(now, 3), "kind": "continue_run", "n": a["n"], "from": round(a["from"], 3),
                   "to": round(a["to"], 3), "ms_mean": round(a["ms"] / a["n"], 1)}
            if cache_on():
                row.update(cache_n=a["cache_n"], prompt_n=a["prompt_n"], predicted_n=a["predicted_n"])
            self._append(row, now)
        self.agg = {"n": 0, "from": 0.0, "to": 0.0, "ms": 0.0, "cache_n": 0, "prompt_n": 0, "predicted_n": 0,
                    "written": now}

    def _write(self, rec, now):
        self._flush(now)
        self._append(dict(rec, kind="beat"), now)

    def _append(self, row, now):
        try:
            os.makedirs(self.log_dir, exist_ok=True)
            path = os.path.join(self.log_dir, "beat-%s.jsonl" % time.strftime("%Y%m%d", time.gmtime(now)))
            with open(path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
        except Exception:  # noqa: BLE001
            pass

    # --- the tick from the body report path
    def maybe_beat(self, gates: Callable[[], Dict[str, bool]], deps: Dict[str, Callable],
                   log: Optional[Callable[[str], None]] = None, now: Optional[float] = None,
                   spawn: Optional[Callable[[Callable], Any]] = None) -> str:
        now = self.clock() if now is None else now
        ok, why = self.due(now)
        if not ok:
            return why
        try:
            closed = [k for k, v in (gates() or {}).items() if v]
        except Exception as exc:  # noqa: BLE001
            closed = ["gates unreadable: %s" % type(exc).__name__]
        if closed:
            said = ", ".join(closed)
            if said != self.gate_said and log:
                log(f"[MIND_BEAT] waiting: {said}")
            self.gate_said = said
            with self.lock:
                self.next_at = now + RETRY_S
            return "gated: " + said
        if self.gate_said and log:
            log("[MIND_BEAT] gates open")
        self.gate_said = ""
        trigger = why

        def _go():
            rec = self.run(deps, trigger)
            if log and rec.get("tool") not in (None, "continue") and rec.get("status") != "busy":
                log(f"[MIND_BEAT] {rec.get('tool')} {str(rec.get('arg') or '')[:80]} -> "
                    f"{str(rec.get('result') or '')[:120]} ({rec.get('ms')} ms)")
        if spawn is None:
            threading.Thread(target=_go, name="mind-beat", daemon=True).start()
        else:
            spawn(_go)
        return "beat: " + why


_BEAT: List[Optional[Beat]] = [None]


def get() -> Beat:
    if _BEAT[0] is None:
        _BEAT[0] = Beat()
    return _BEAT[0]


def since_line(now: Optional[float] = None) -> str:
    """daily_agenda.step: beats since the last full turn, as counts (facts). '' when off or none."""
    if not on() or _BEAT[0] is None:
        return ""
    b = _BEAT[0]
    s = dict(b.stats)
    if not s.get("beats"):
        return ""
    last = b.last
    line = f"\nBody beats so far this session: {s['beats']} ({s['continue']} continue)"
    if last and last.get("tool") not in ("continue", None):
        line += f"; last beat {_gmt(last['at'])} GMT: {last['tool']} {last.get('arg', '')[:60]}".rstrip()
    try:   # round 10 (ASTRA_BEAT_OTHER_OWN): my own 'other' words, kept for this solo turn ('' when off)
        return line + "." + __import__('beat_plain').own_lines(now)
    except Exception:  # noqa: BLE001
        return line + "."
