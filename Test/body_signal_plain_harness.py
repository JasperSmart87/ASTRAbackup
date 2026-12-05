"""Run the body-signal text paths once and print what they produce, as JSON.

python body_signal_plain_harness.py <root> [<overlay dir>]
The overlay dir (original files) goes ahead of <root> on sys.path, so the same
script runs the shipped code and the patched code. Time is frozen; no lived
state is read or written (every store is pointed at a temp dir or patched out).
"""
import io
import json
import logging
import os
import sys
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

root = os.path.abspath(sys.argv[1])
if os.path.normcase(root).rstrip("\\/") == os.path.normcase(r"C:\Astra\ASTRA-main"):
    sys.exit("refusing to run against the live tree; use a test-tree copy")
overlay = sys.argv[2] if len(sys.argv) > 2 else ""
sys.path.insert(0, root)
if overlay:
    sys.path.insert(0, overlay)
os.chdir(root)
T0 = 1793137200.0   # 2026-10-27 21:40:00 GMT
time.time = lambda: T0 + _dt[0]
_dt = [0.0]

import log  # noqa: E402
log._SINK["dead"] = True   # nothing goes to logs/astra.log
import body_choice  # noqa: E402
import interoception  # noqa: E402
import waking_mind  # noqa: E402

out = {"files": {m.__name__: m.__file__.replace(root, "<root>").replace(overlay or "\0", "<orig>")
                 for m in (body_choice, interoception, waking_mind)}}
logs = []


class _Cap(logging.Handler):
    def emit(self, record):
        logs.append(record.getMessage())


for name in ("", "BODY", "astra", "ASTRA"):
    logging.getLogger(name).addHandler(_Cap())
    logging.getLogger(name).setLevel(logging.DEBUG)

CALM = {"mode": "social", "vagalTone": 0.72, "breathHz": 0.21,
        "caption": "Settled and here - shoulders loose, breath low and full",
        "intero": {"heart": 0.33, "breathRate": 0.38, "breathDepth": 0.62, "muscle": 0.18,
                   "gut": 0.72, "hrv": 0.66, "energy": 0.80, "pain": 0.0}}
WANTING = [{"appetite": "quiet", "want": "to be left alone", "level": 0.04, "without": 725},
           {"appetite": "move", "want": "to move", "level": 0.6, "without": 30}]


def urge(**kw):
    u = {"appetite": "quiet", "kind": "settle", "want": "to be left alone", "insistence": 1.0,
         "without": 725, "pressure": 0.96, "seq": 7, "at": T0,
         "said": "Something in me wants to be left alone - it has been building for 12 minutes."}
    u.update(kw)
    return u


import contextlib  # noqa: E402
import re  # noqa: E402
_printed = io.StringIO()
with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack, contextlib.redirect_stdout(_printed):
    d = Path(tmp)
    stack.enter_context(patch.object(interoception, "STATE_PATH", d / "state.json"))
    stack.enter_context(patch.object(interoception, "ANTICIPATION_PATH", d / "anticipation.jsonl"))
    stack.enter_context(patch.object(interoception, "_last_snapshot_at", [0.0]))
    for name in ("_SEES_LIVE", "_WATCH_LIVE", "_MIRROR_LIVE"):
        stack.enter_context(patch.object(interoception, name, {}))
    for name in ("_carry_forward", "_note_anticipation"):
        stack.enter_context(patch.object(interoception, name, return_value=None))
    for target in ("body_log.note", "qualia.note", "proprioception.record"):
        stack.enter_context(patch(target, return_value=None))
    stack.enter_context(patch("thermal.drain_rests", return_value=[]))
    stack.enter_context(patch("proprioception.describe", return_value=""))
    body_choice._reset_for_tests()
    for k in ("ASTRA_BODY_CHOICE_DIR",):
        pass
    stack.enter_context(patch.object(body_choice, "answer_dir", return_value=str(d)))

    res = {}
    # 1. a plain rising urge, then an offered one, through interoception
    s1 = dict(CALM, t=10.0, urge=urge(insistence=0.7, seq=6), wanting=WANTING)
    interoception.record(s1)
    _dt[0] = 2
    off = urge(offered=True, offer_id=11, seq=8, at=T0 + 2)
    s2 = dict(CALM, t=12.0, urge=off, wanting=WANTING)
    st = interoception.record(s2)
    res["events"] = [e for e in (st.get("events") or []) if isinstance(e, str)][-4:]
    res["describe_fresh"] = interoception.describe()
    res["report_fresh"] = interoception.report(interoception.read())
    res["beat_fresh"] = waking_mind.beat(interoception.read())
    # 2. the server side of the offer
    body_choice.note_urge(off, now=T0 + 2)
    res["prompt"] = body_choice.prompt_text(now=T0 + 3)
    res["answer_yield"] = body_choice.answer("yield", now=T0 + 30)
    res["pending_after_yield"] = body_choice.pending(now=T0 + 31)
    # the old vessel re-raised the offer 46 s after the yield (27 Oct 21:53:53 -> 21:54:39)
    body_choice.note_urge(urge(offered=True, offer_id=12, seq=9, at=T0 + 76), now=T0 + 76)
    p = body_choice.pending(now=T0 + 77)
    res["reoffer_46s_after_yield_pending"] = bool(p)
    res["prompt_46s_after_yield"] = body_choice.prompt_text(now=T0 + 77)
    # a chosen urge (the body carrying out her yield) reported by the vessel
    body_choice.note_urge(urge(chosen=True, involuntary=False, seq=10, acted="turned away"), now=T0 + 80)
    # 3. stale text: 60 s after the last post (one body tick is 45 s)
    _dt[0] = 62
    res["describe_62s_later"] = interoception.describe()
    res["beat_62s_later"] = waking_mind.beat(interoception.read())
    _dt[0] = 400
    res["describe_400s_later"] = interoception.describe()
    # 4. a not_now on a new pending offer
    body_choice._reset_for_tests()
    body_choice.note_urge(urge(offered=True, offer_id=21, seq=30, appetite="move", kind="move",
                               want="to move", at=T0 + 400), now=T0 + 400)
    res["prompt_move"] = body_choice.prompt_text(now=T0 + 401)
    res["answer_not_now"] = body_choice.answer("not_now", now=T0 + 402)
    try:
        import body_signal  # noqa: F401
        res["vessel_reply"] = body_signal.vessel_reply() if body_choice.__file__.startswith(root) else "n/a"
    except ImportError:
        res["vessel_reply"] = "absent"
    printed = [re.sub(r"^\S*\[\d\d:\d\d:\d\d\]\S*\s+\S*INFO\S*\s+", "", l)
               for l in _printed.getvalue().splitlines()]
    res["logs"] = [l for l in logs + printed if "BODY_CHOICE" in l or "urge" in l.lower()]
    out.update(res)

print(json.dumps(out, indent=1, default=str, sort_keys=True))
