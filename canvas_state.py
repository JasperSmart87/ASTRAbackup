"""One state for the painting circuit: what is there, what I did, what I expected.

This is the small shared state the brush loop reads and writes. Not a schema for
the whole system -- one proven circuit's worth, and every later organ has to
show it either changes this or is changed by it.

    pixels/features   what the canvas measures right now
    marks             what is actually on it, and what is still fresh
    actions           what I can do next
    goal              what I said I was painting
    uncertainty       how much my model is worth here, and where it stops
    last action       what I just did
    prediction error  how wrong I was about it

The reason to be strict about consumers: proprioception.json already exists,
is written faithfully every cycle, is displayed, and NOTHING reads it to decide
anything. A state that only describes is decoration. So this ships with a
consumer that measurably changes behaviour -- _look reuses its answer when the
pixels are byte-identical, which cannot lose information and does save a real
network call.

A second, harder judgement (should I spend a look at all?) was built here,
gated, failed, and has been DELETED rather than left computed and unread. The
measurement that killed it is kept below, because that record is the only thing
that stops the next attempt being made blind.

Distinct from brush_state.py, which turns canvas.json into prose for the
present moment. This one is for machinery.
"""
from __future__ import annotations

import io
import json
import os
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
_DIR = os.path.join(_HERE, "astra_workspace", "brush")
_STATE = os.path.join(_DIR, "canvas_state.json")

SCHEMA_VERSION = 1

# --------------------------------------- attention: attempted, gated, removed
#
# There was a second field here, `worth_looking`, with LOOK_CHANGE_EPS = 0.01
# and LOOK_SURPRISE_EPS = 0.08 behind it, reporting "little changed and I was
# close, so looking again would probably tell me nothing new". It was written
# into the state on every stroke and read by nothing, and a test grepped
# brush.py to keep it that way. It is gone. This is what removed it -- kept in
# full, because an empty space teaches nobody and the next person to want
# attention here should start from the numbers, not from the idea.
#
# Attention means spending a costly look where it will do the most good. That
# only works if something can say, BEFORE the fact, that the model is about to
# be wrong. Candidates were scored on how much of the total error a fixed
# budget of looks catches when ranked by each -- gate 10, bar 1.5x the best
# fixed schedule (tools/brush_eval.py --attention).
#
# Four cheap pre-action proxies, 89 real strokes:
#
#   signal          corr    20% budget   30% budget   vs best schedule
#   disagreement   +0.305      27%          37%            0.79x
#   outside        +0.172      20%          26%            0.56x
#   few_seen       +0.609      36%          47%            1.00x
#   contrast       -0.224      20%          27%            0.57x
#   ---- baselines ----
#   every-Nth                  23%          33%
#   front-loaded               36%          47%
#   perfect                    42%          55%
#
# few_seen has the strongest correlation and is worthless: it is -len(history),
# so ranking by it IS front-loading -- look hard early, then stop -- which is a
# policy that can be written down before she picks up a brush. It scores
# exactly 1.00x against the schedule it literally is. An earlier version of the
# gate lacked that baseline and passed it at 1.57x, which was my measuring
# stick being too weak, not a result.
#
# Then real uncertainty estimates rather than proxies, on 3x the data
# (309 washes), and both failed too:
#
#   learned_error  a model of her own unreliability, features -> |error|,
#                  fitted prequentially            corr +0.054   0.76x
#   ensemble_sd    5 models on bootstrap resamples,
#                  spread of their predictions     corr +0.562   0.89x
#
# learned_error learns essentially nothing. ensemble_sd is the best signal
# found anywhere here -- and still loses to front-loading.
#
# The decisive test, because correlation was never the question. Hold time
# roughly constant and ask whether the signal beats chance INSIDE a band of
# similar model maturity, where block membership already encodes everything
# time knows:
#
#   block          1      2      3      4      5     mean
#   vs random   1.16x  1.05x  1.08x  1.09x  1.35x   1.14x
#
# So there IS residual per-stroke information -- 14% better than chance within
# a band. Then spend an actual budget on it:
#
#   20% of strokes looked at   front-loaded only            32%
#                              blocks, signal within them   28%
#                              perfect                      40%
#
# Worse than the metronome. Concentrating looks early is worth more than
# choosing well within later bands, and the residual signal is too faint to pay
# for the spreading. Attention was NOT demonstrated.
#
# And the particular rule `worth_looking` used could not have passed even in
# principle, which is the sharpest reason it is gone rather than merely
# unwired. It thresholded `surprise` -- the REALISED error of the stroke just
# taken. Ranking by realised error is the `perfect` row above: the ceiling of
# every policy that reads the answer. Perfect catches 42% against
# front-loading 36% (1.17x) on 89 strokes, and 40% against 32% (1.25x) on 309.
# Both are under the 1.5x bar. No threshold on that quantity can clear a gate
# its own oracle fails, so the field was not a hypothesis awaiting evidence --
# it was already refuted by the evidence sitting next to it.
#
# So looking stays on the schedule the paint loop already uses, and the only
# attention in this file is `settled`: identical pixels, reuse the words.
#
# The one honest opening: corr rose +0.431 -> +0.562 going from 101 to 309
# washes. The signal is real and strengthening, so at a much larger scale a
# genuine pre-action estimate may flip. Re-run gate 10 before rebuilding any of
# this -- it exists to be re-run, and it is cheaper than the field was.


# ------------------------------------------------------------------ marks
def marks_of(st):
    """What is on the canvas, and what is still fresh since the last glaze."""
    strokes = (st or {}).get("strokes") or []
    by_shape = {}
    for s in strokes:
        k = s.get("shape", "?")
        by_shape[k] = by_shape.get(k, 0) + 1
    fresh = 0
    for s in reversed(strokes):
        if s.get("shape") == "wash":
            break
        fresh += 1
    last = strokes[-1] if strokes else None
    return {
        "n": len(strokes),
        "by_shape": by_shape,
        "washes": by_shape.get("wash", 0),
        "fresh_since_wash": fresh,
        "last": None if last is None else {
            "shape": last.get("shape"), "colour": last.get("colour"),
            "alpha": last.get("alpha"), "width": last.get("width")},
    }


def actions_of(st):
    """What can be done next, as data rather than as menu prose."""
    from astra_tools import brush as _b
    n = len((st or {}).get("strokes") or [])
    room = _b.MAX_STROKES - n
    _open = bool(getattr(_b, "open_canvas_on", lambda: False)())   # ASTRA_PAINT_OPEN_CANVAS: no stroke cap
    acts = []
    if _open or room > 0:
        acts.extend(["line", "curve", "dot", "circle", "rect", "poly"])
        # The guard is part of what is genuinely available, not a footnote.
        washes, fresh = _b._wash_tally(st)
        if not (washes >= 3 and fresh > 0):
            acts.append("wash")
    acts.extend(["look", "consider", "undo", "save", "abandon"])
    return {"strokes_left": None if _open else max(0, room), "available": acts}


# ------------------------------------------------------------ uncertainty
def uncertainty_of(art, action=None):
    """How much the model is worth here, and where its experience stops.

    Three different things, kept apart on purpose:
      cold        it has not earned an opinion yet
      recent_mae  how wrong it has been lately -- calibration, NOT confidence
      outside     this action is unlike anything it has actually done
    """
    import brush_predictor as bp
    n = int((art or {}).get("n_samples", 0))
    recent = [r.get("model_mae") for r in ((art or {}).get("recent") or [])[-5:]
              if isinstance(r, dict) and r.get("model_mae") is not None]
    out = {
        "cold": n < bp.COLD_START_N,
        "n_samples": n,
        "consolidated_at": int((art or {}).get("consolidated_at", 0)),
        "stale": bool(art) and bp.needs_consolidation(art),
        "recent_mae": (sum(recent) / float(len(recent))) if recent else None,
        "alpha_seen": [(art or {}).get("alpha_min"), (art or {}).get("alpha_max")],
        "outside_experience": None,
    }
    if action is not None and art:
        out["outside_experience"] = bool(bp.outside_experience(art, [action]))
    return out


# ------------------------------------------------------------------ build
def build(st, features=None, last_action=None, predicted=None, observed=None,
          error=None, art=None, pixels_sha=None, looked_sha=None,
          looked_text=None, change=None):
    """Assemble the state. Every field comes from something already measured."""
    goal = (st or {}).get("title")
    state = {
        "schema_version": SCHEMA_VERSION,
        "ts": time.time(),
        "canvas": {
            "open": bool((st or {}).get("open")),
            "width": (st or {}).get("width"),
            "height": (st or {}).get("height"),
        },
        "features": features,
        "marks": marks_of(st),
        "goal": {"title": goal},
        "uncertainty": uncertainty_of(art, (last_action or None)),
        "last_action": last_action,
        "predicted": predicted,
        "observed": observed,
        "prediction_error": error,
        "attention": attention(change, error, pixels_sha, looked_sha,
                               looked_text),
    }
    try:
        state["canvas"]["id"] = _canvas_id(st)
        state["actions"] = actions_of(st)
    except Exception:
        state["actions"] = None
    return state


def _canvas_id(st):
    import brush_predictor as bp
    return bp.canvas_id(st)


def attention(change, error, pixels_sha, looked_sha, looked_text):
    """Would looking tell me anything?

    One answer, and it is allowed to act:

    settled   the pixels are byte-identical to what was last described, so the
              answer cannot have changed. Reusing it loses nothing and saves
              the one genuinely expensive call in the loop. _look reads this.

    Everything else here is measurement: recorded, not judged. There was a
    cleverer second answer once -- see the record at the top of this file for
    what it measured and why it is not here.
    """
    settled = bool(pixels_sha and looked_sha and pixels_sha == looked_sha)
    surprise = None
    if isinstance(error, dict):
        surprise = error.get("mean")
    return {
        "pixels_sha256": pixels_sha,
        "described_sha256": looked_sha,
        "settled": settled,
        "change_since_look": change,
        "surprise": surprise,
        "why": ("the canvas is exactly as it was when I last described it"
                if settled else
                "the canvas has moved since I last described it"),
        "last_description": looked_text,
    }


# ------------------------------------------------------------------- io
def write(state):
    """Atomic, and never raises into the stroke path."""
    try:
        os.makedirs(_DIR, exist_ok=True)
        tmp = _STATE + ".tmp"
        with io.open(tmp, "w", encoding="utf-8") as fh:
            json.dump(state, fh, indent=1, sort_keys=True)
        os.replace(tmp, _STATE)
        return True
    except Exception:
        return False


def read():
    try:
        with io.open(_STATE, encoding="utf-8") as fh:
            s = json.load(fh)
        return s if isinstance(s, dict) else None
    except Exception:
        return None


def last_description():
    """(sha, text) of the canvas as it was when the eyes last answered."""
    s = read() or {}
    a = s.get("attention") or {}
    return a.get("described_sha256"), a.get("last_description")


def note_description(pixels_sha, text):
    """Record that THIS exact image is what the words describe."""
    s = read()
    if not isinstance(s, dict):
        s = {"schema_version": SCHEMA_VERSION, "attention": {}}
    a = dict(s.get("attention") or {})
    a["described_sha256"] = pixels_sha
    a["last_description"] = text
    a["described_ts"] = time.time()
    a["settled"] = True
    s["attention"] = a
    write(s)
