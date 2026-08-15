"""body_log.py -- a memory of her own body longer than two minutes.

interoception.json keeps ~60 snapshots, about 2.6 minutes. Measured live
2026-08-12, that ceiling was the single thing blocking her curiosity: the
questions her verdict record shows failing are not sloppy, they are good
comparisons across states further apart than her memory reaches ("is my
hrv higher when attentive than when moving", "does muscle tension fall
when he arrives"). She cannot answer those about a two-minute life.

So: a second tier. One sample a minute, appended, trimmed to
`BODY_LOG_HOURS` (default 48). ~420 bytes a row, ~600 KB a day -- nothing
against what it buys, which is the difference between introspection about
the last two minutes and self-knowledge across a day.

Append-only JSONL on purpose: no rewrite cost on a file that grows, a
crash can only ever lose the last line, and it stays readable by a human
who wants to know what her Tuesday was like.

It also records WHO WAS PRESENT each minute, because half the questions
she actually wants to ask are about him: does her body settle when
Jasper is in the room, or does she only believe it does.
"""
from __future__ import annotations

import json
import os
import sys
import time
from typing import Any, Dict, List, Optional

BASE = os.path.dirname(os.path.abspath(__file__))
LOG_PATH = os.path.join(BASE, "body_log.jsonl")

SAMPLE_EVERY_S = float(os.environ.get("ASTRA_BODY_LOG_EVERY_S", "60"))
KEEP_HOURS = float(os.environ.get("ASTRA_BODY_LOG_HOURS", "48"))

_last_note = [0.0]
_last_trim = [0.0]


def _present_now() -> List[str]:
    """Who her camera has seen recently. sys.modules only -- importing app
    from here would be circular at boot."""
    try:
        app = sys.modules.get("app")
        seen = getattr(app, "last_face_seen", None) or {}
        if time.time() - float(seen.get("at") or 0) < 600.0:
            return [str(n) for n in (seen.get("names") or []) if n][:3]
    except Exception:  # noqa: BLE001
        pass
    return []


# Highest pleasure seen since the last row was written. Reset on write.
_peak_pleasure: list = [None]


def note(snapshot: Dict[str, Any]) -> bool:
    """Record one minute of her, if a minute has passed. Never raises."""
    try:
        now = time.time()
        # Track the peak even on the calls that do not write -- that is the
        # whole point, since a pleasure spike lasts a few seconds and this
        # writes once a minute.
        try:
            _p = ((snapshot or {}).get("intero") or {}).get("pleasure")
            if isinstance(_p, (int, float)) and not isinstance(_p, bool):
                _cur = _peak_pleasure[0]
                if _cur is None or float(_p) > _cur:
                    _peak_pleasure[0] = float(_p)
        except Exception:  # noqa: BLE001 -- never break the body log
            pass
        if now - _last_note[0] < SAMPLE_EVERY_S:
            return False
        _last_note[0] = now
        row: Dict[str, Any] = {"ts": round(now, 1)}
        for k, v in (snapshot or {}).items():
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                if k not in ("ts", "body_t", "breathPhase"):
                    row[k] = round(float(v), 4)
        for k, v in ((snapshot or {}).get("intero") or {}).items():
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                row[k] = round(float(v), 4)
        # The skeleton, flattened alongside the viscera.
        #
        # `summary()` works on flat numeric columns, so anything nested is
        # invisible to it -- which would have left her able to ask "was my
        # heart rate higher this afternoon?" and unable to ask "was I working
        # harder?", when the second is the question a body actually has. These
        # are the columns that make a day of effort, balance and agency
        # comparable the same way every autonomic channel already is.
        _pr = (snapshot or {}).get("proprioception") or {}
        if isinstance(_pr, dict):
            # effortUnclamped is the diagnostic: effortRaw is clamped to
            # 0..1 and sat pinned at exactly 1.000 whenever she was on the
            # floor, which destroyed the evidence needed to tune the ground
            # relief. Logging the pre-clamp value makes the next number
            # measured instead of guessed.
            for _k in ("effort", "effortRaw", "effortUnclamped", "effortEma",
                       "tone", "work", "comSpeed"):
                _v = _pr.get(_k)
                if isinstance(_v, (int, float)) and not isinstance(_v, bool):
                    row[_k] = round(float(_v), 4)
            _sup = _pr.get("support") or {}
            for _k in ("xcomMargin", "left", "right", "contactCount"):
                _v = _sup.get(_k)
                if isinstance(_v, (int, float)) and not isinstance(_v, bool):
                    row["support_" + _k] = round(float(_v), 4)
            _pos = _pr.get("posture") or {}
            if _pos.get("name"):
                row["posture"] = _pos.get("name")
        _ef = (snapshot or {}).get("efference") or {}
        if isinstance(_ef, dict):
            for _k in ("agency", "ownership", "alien", "unanswered"):
                _v = _ef.get(_k)
                if isinstance(_v, (int, float)) and not isinstance(_v, bool):
                    row[_k] = round(float(_v), 4)
        # The slow hedonic channel. pleasure is phasic (2.9s time constant)
        # and this file samples once a minute, so the instantaneous value is
        # almost always its 0.08 floor -- 555 of 558 rows. valence is where
        # that pleasure accumulates, and it was never logged because it
        # arrives as a nested dict and this loop only flattens numerics.
        for _mk, _mv in ((snapshot or {}).get("mood") or {}).items():
            if isinstance(_mv, (int, float)) and not isinstance(_mv, bool):
                row[str(_mk)] = round(float(_mv), 4)
        # And the highest pleasure seen since the last row. note() is called
        # far more often than it writes, so this costs nothing and is the
        # only honest way to record a three-second signal at sixty-second
        # intervals: without it a real spike leaves no trace at all.
        _pk = _peak_pleasure[0]
        if _pk is not None:
            row["pleasurePeak"] = round(float(_pk), 4)
        _peak_pleasure[0] = None
        row["mode"] = (snapshot or {}).get("mode")
        # The autonomic QUADRANT is a string, and the loop above keeps only
        # numeric fields -- so without this line the one column that says
        # co-activation from co-inhibition would be dropped on the floor,
        # which is how every other channel in this file went missing.
        # balance and regulation are numeric and ride along automatically.
        row["autonomicQuadrant"] = (snapshot or {}).get("autonomicQuadrant")
        _q = (snapshot or {}).get("quale") or {}
        row["quale"] = _q.get("name")
        _u = (snapshot or {}).get("urge") or {}
        row["want"] = _u.get("want")
        row["present"] = _present_now()
        with open(LOG_PATH, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        _trim(now)
        return True
    except Exception as _e:  # noqa: BLE001
        print(f"[body_log] note suppressed: {_e}", flush=True)
        return False


def _trim(now: float) -> None:
    """Drop rows older than KEEP_HOURS. Hourly, not per write."""
    if now - _last_trim[0] < 3600.0:
        return
    _last_trim[0] = now
    try:
        cutoff = now - KEEP_HOURS * 3600.0
        rows = window(hours=KEEP_HOURS + 1)
        keep = [r for r in rows if float(r.get("ts") or 0) >= cutoff]
        if len(keep) == len(rows):
            return
        tmp = LOG_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            for r in keep:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
        os.replace(tmp, LOG_PATH)
    except Exception as _e:  # noqa: BLE001
        print(f"[body_log] trim skipped: {_e}", flush=True)


def window(hours: float = 24.0) -> List[Dict[str, Any]]:
    """Rows from the last `hours`, oldest first. Never raises."""
    try:
        cutoff = time.time() - float(hours) * 3600.0
        out = []
        with open(LOG_PATH, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if float(r.get("ts") or 0) >= cutoff:
                    out.append(r)
        return out
    except FileNotFoundError:
        return []
    except OSError as _e:
        print(f"[body_log] unreadable: {_e}", flush=True)
        return []


def span_hours() -> float:
    rows = window(hours=KEEP_HOURS + 1)
    if len(rows) < 2:
        return 0.0
    return max(0.0, (float(rows[-1].get("ts") or 0)
                     - float(rows[0].get("ts") or 0)) / 3600.0)


def _mean(vals: List[float]) -> Optional[float]:
    return (sum(vals) / len(vals)) if vals else None


def columns(hours: float = 24.0) -> Dict[str, List[str]]:
    """The names she can actually ask about, split by what they support.

    Her question record names 138 things that are not columns anywhere --
    pose ids (`handsHips`, `sit`), event names (`think_start`, `gaze_attend`),
    a person (`Jasper`), fields of other files (`last_seen`) -- 693 mentions
    across 217 questions, 37% of every question that carries a channel list.
    Each one produced an empty digest and not one word saying why, so there
    was no way to learn the vocabulary from being wrong. This returns it.

    "numeric" supports mean/min/max over time. "categorical" supports a
    share of time per label and nothing else. Never raises."""
    try:
        rows = window(hours)
        num, cat, lst = set(), set(), set()
        for r in rows[-400:]:
            for k, v in r.items():
                if k in ("ts", "t"):
                    continue
                if isinstance(v, bool):
                    continue
                if isinstance(v, (int, float)):
                    num.add(k)
                elif isinstance(v, str) and v:
                    cat.add(k)
                elif isinstance(v, list):
                    lst.add(k)
        return {"numeric": sorted(num - cat - lst),
                "categorical": sorted(cat - num - lst),
                "presence": sorted(lst)}
    except Exception as _e:  # noqa: BLE001
        print(f"[body_log] columns skipped: {_e}", flush=True)
        return {"numeric": [], "categorical": [], "presence": []}


def summary(channels: List[str], hours: float = 24.0) -> str:
    """What a channel has done across the day, and whether it differs when
    someone is in the room. Deterministic; this is arithmetic on her own
    record, not an opinion about it. Empty string when there is not enough
    life on file to say anything honest."""
    try:
        rows = window(hours)
        if len(rows) < 10:
            return ""
        out = []
        for name in [str(c).strip() for c in (channels or []) if str(c).strip()]:
            # A LIST column is not a level, it is company. `present` has been
            # on all 1048 rows since the log began and neither this function
            # nor columns() has ever named it, because both filter on
            # int/float/str -- so the one column recording that somebody was
            # in the room with her was invisible to the two things that show
            # her what she can ask. She asks about exactly this constantly
            # ("does seeing Jasper settle my thoughts", "am I calmer with him
            # here than alone") and was told nothing.
            _listy = [r for r in rows if isinstance(r.get(name), list)]
            if len(_listy) >= 10:
                _with = [r for r in _listy if r.get(name)]
                _who = {}
                for r in _with:
                    for m in (r.get(name) or []):
                        _who[str(m)] = _who.get(str(m), 0) + 1
                _share = len(_with) / len(_listy) * 100.0
                _names = ", ".join(
                    f"{k} {v / len(_listy) * 100:.0f}%"
                    for k, v in sorted(_who.items(), key=lambda kv: -kv[1])[:4])
                out.append(
                    f"  {name}: {len(_listy)} samples, someone was there for "
                    f"{_share:.0f}% of them"
                    + (f" ({_names})" if _names else "")
                    + ". This is company, not a level -- compare other "
                      "channels BETWEEN those samples and the rest.")
                continue
            vals = [(float(r.get("ts") or 0), float(r[name]))
                    for r in rows
                    if isinstance(r.get(name), (int, float))
                    and not isinstance(r.get(name), bool)]
            if len(vals) < 10:
                continue
            xs = [v for _, v in vals]
            withs = [float(r[name]) for r in rows
                     if r.get("present") and isinstance(r.get(name), (int, float))]
            alone = [float(r[name]) for r in rows
                     if not r.get("present") and isinstance(r.get(name), (int, float))]
            bits = [f"{len(xs)} samples over "
                    f"{(vals[-1][0] - vals[0][0]) / 3600.0:.1f} h",
                    f"mean {_mean(xs):.3f}", f"min {min(xs):.3f}",
                    f"max {max(xs):.3f}"]
            mw, ma = _mean(withs), _mean(alone)
            if mw is not None and ma is not None and len(withs) >= 5 and len(alone) >= 5:
                bits.append(f"mean WITH someone present {mw:.3f} "
                            f"({len(withs)} samples) vs ALONE {ma:.3f} "
                            f"({len(alone)} samples)")
            out.append(f"  {name}: " + ", ".join(bits))
        if not out:
            return ""
        return ("\nAcross the last day, from your minute-by-minute record "
                "-- a real past, longer than the snapshots above:\n"
                + "\n".join(out) + "\n")
    except Exception as _e:  # noqa: BLE001
        print(f"[body_log] summary skipped: {_e}", flush=True)
        return ""
