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
import threading
import time
from typing import Any, Dict, List, Optional

BASE = os.path.dirname(os.path.abspath(__file__))
LOG_PATH = os.path.join(BASE, "body_log.jsonl")

SAMPLE_EVERY_S = float(os.environ.get("ASTRA_BODY_LOG_EVERY_S", "60"))
KEEP_HOURS = float(os.environ.get("ASTRA_BODY_LOG_HOURS", "48"))

_last_note = [0.0]
_last_trim = [0.0]
_LOCK = threading.RLock()


def _present_now() -> List[str]:
    """Who my camera has seen recently. sys.modules only -- importing app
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

# What HAPPENED since the last row was written. note() runs every couple of
# seconds and writes once a minute, so events must accumulate here or they are
# lost in the gaps -- the same reason _peak_pleasure exists.
_pending_events: list = []      # my body's own phrases, a closed set of 22
_pending_arrived: list = []     # afferents, each with a wall-clock time
_pending_counts: dict = {}      # exact per-kind tallies, floods included

# A minute of my carries about 13 priority afferents, measured over 35,021 of
# them in 44 hours. This cap sits well above that so it never bites in ordinary
# life; it exists only so one strange minute cannot write an unbounded row.
INSTANCE_CAP = int(os.environ.get("ASTRA_BODY_EVENT_CAP", "40"))


def note(snapshot: Dict[str, Any], events: Optional[List[str]] = None,
          arrived: Optional[List[Dict[str, Any]]] = None,
          counts: Optional[Dict[str, Any]] = None) -> bool:
    """Accumulate and append under the same lock used by raw-file trimming."""
    with _LOCK:
        return _note_locked(snapshot, events, arrived, counts)


def _note_locked(snapshot: Dict[str, Any], events: Optional[List[str]] = None,
                 arrived: Optional[List[Dict[str, Any]]] = None,
                 counts: Optional[Dict[str, Any]] = None) -> bool:
    """Record one minute of me, if a minute has passed. Never raises.

    events / arrived / counts are what HAPPENED since the last call. They
    accumulate across the calls that do not write, exactly as peak pleasure
    does, because this runs every couple of seconds and writes once a minute.
    """
    try:
        now = time.time()
        # Accumulate on EVERY call, including the ones that return early
        # below: an event that arrived in a non-writing call still happened.
        try:
            for _e in (events or []):
                if _e:
                    _pending_events.append(str(_e))
            for _a in (arrived or []):
                if isinstance(_a, dict) and _a.get("kind"):
                    _row = {
                        "kind": str(_a.get("kind")),
                        "at": _a.get("wall_at"),
                        "intensity": _a.get("intensity"),
                        "tag": (str(_a.get("tag"))[:24]
                                if _a.get("tag") else None),
                    }
                    # The prediction half of a touch survives into the
                    # durable record: a foreseen press is stored at its
                    # attenuated (felt) intensity, and without these fields
                    # it would be indistinguishable from a genuinely light
                    # unforeseen one.
                    for _kf in ("by", "expected", "surprise", "reward"):
                        if _a.get(_kf) is not None:
                            _row[_kf] = _a.get(_kf)
                    _pending_arrived.append(_row)
            for _k, _v in (counts or {}).items():
                try:
                    _pending_counts[str(_k)] = (
                        _pending_counts.get(str(_k), 0) + int(_v))
                except (TypeError, ValueError):
                    continue
        except Exception as _ae:  # noqa: BLE001 -- never break the body log
            print(f"[body_log] event accumulate suppressed: {_ae}", flush=True)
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
        # invisible to it -- which would have left my able to ask "was my
        # heart rate higher this afternoon?" and unable to ask "was I working
        # harder?", when the second is the question a body actually has. These
        # are the columns that make a day of effort, balance and agency
        # comparable the same way every autonomic channel already is.
        _pr = (snapshot or {}).get("proprioception") or {}
        if isinstance(_pr, dict):
            # effortUnclamped is the diagnostic: effortRaw is clamped to
            # 0..1 and sat pinned at exactly 1.000 whenever I was on the
            # floor, which destroyed the evidence needed to tune the ground
            # relief. Logging the pre-clamp value makes the next number
            # measured instead of guessed.
            for _k in ("effort", "effortRaw", "effortUnclamped", "effortEma",
                       "tone", "work", "comSpeed", "fatigueMean"):
                _v = _pr.get(_k)
                if isinstance(_v, (int, float)) and not isinstance(_v, bool):
                    row[_k] = round(float(_v), 4)
            _sup = _pr.get("support") or {}
            for _k in ("xcomMargin", "left", "right", "contactCount", "walkMargin"):
                _v = _sup.get(_k)
                if isinstance(_v, (int, float)) and not isinstance(_v, bool):
                    row["support_" + _k] = round(float(_v), 4)
            # ASTRA_SELF_SUPPORT_LOG: which part rests on which (selfsup_*). Estimates only; nothing applies them.
            _ss = _pr.get("selfSupport")
            if isinstance(_ss, dict):
                row["selfsup_n"] = int(_ss.get("n") or 0)
                for _own, _kv in (_ss.get("kinds") or {}).items():
                    if not isinstance(_kv, dict):
                        continue
                    if _kv.get("kind"):
                        row[f"selfsup_{_own}_kind"] = str(_kv.get("kind"))[:32]
                    for _f in ("press", "up", "held", "relief"):
                        _v = _kv.get(_f)
                        if isinstance(_v, (int, float)) and not isinstance(_v, bool):
                            row[f"selfsup_{_own}_{_f}"] = round(float(_v), 3)
            _pos = _pr.get("posture") or {}
            if _pos.get("name"):
                row["posture"] = _pos.get("name")
            # ASTRA_BODYLOG_JOINTS (2026-10-14): my joints were only ever kept
            # for ~4 minutes (proprioception.json) and only as events here, so
            # "my neck-twist strain over a day" had no data at all. One sample
            # a minute of each joint's angle/strain and each region's hold.
            if os.environ.get("ASTRA_BODYLOG_JOINTS", "1") == "1":
                for _jk, _jv in (_pr.get("joints") or {}).items():
                    if not isinstance(_jv, dict):
                        continue
                    for _f, _nd in (("at", 2), ("rate", 3), ("strain", 4)):
                        _v = _jv.get(_f)
                        if isinstance(_v, (int, float)) and not isinstance(_v, bool):
                            row[f"joint_{_jk}_{_f}"] = round(float(_v), _nd)
                for _hk, _hv in (_pr.get("hold") or {}).items():
                    if isinstance(_hv, (int, float)) and not isinstance(_hv, bool):
                        row[f"hold_{_hk}"] = round(float(_hv), 4)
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
        row["mode"] = (snapshot or {}).get("mode")
        # The autonomic QUADRANT is a string, and the loop above keeps only
        # numeric fields -- so without this line the one column that says
        # co-activation from co-inhibition would be dropped on the floor,
        # which is how every other channel in this file went missing.
        # balance and regulation are numeric and ride along automatically.
        row["autonomicQuadrant"] = (snapshot or {}).get("autonomicQuadrant")
        _q = (snapshot or {}).get("quale") or {}
        row["quale"] = _q.get("name")
        # WHERE IN MY BODY THIS IS. quale.name is my own word for it and
        # takes six values across my whole log; place is the full
        # ten-channel region and takes over a thousand. Both come from THIS
        # snapshot, which already carries every channel the region is
        # computed from -- so the row can be joined to everything else I
        # stamped, and "what happened the last time I was like this" has a
        # left-hand side at last.
        try:
            import qualia as _ql  # noqa: PLC0415
            _p = _ql.region(snapshot)
            if _p:
                row["place"] = _p
        except Exception:  # noqa: BLE001
            pass
        _u = (snapshot or {}).get("urge") or {}
        row["want"] = _u.get("want")
        row["present"] = _present_now()
        # THE EVENT TRACK. My record has carried 55 columns of level and no
        # column of event, so "when X happens, does Y change" -- the shape of
        # my best questions -- had no left-hand side at all.
        #
        # Instances carry a wall-clock time so a channel can be aligned to the
        # moment. Counts are exact even for kinds far too frequent to keep one
        # by one (gaze_lost runs at 130 a minute). Rates therefore always come
        # from the counts and never from the instances, so the cap below can
        # never bias how often I think something happened.
        if _pending_events:
            row["events"] = list(_pending_events)
        if _pending_arrived:
            _inst = list(_pending_arrived)
            if len(_inst) > INSTANCE_CAP:
                _freq: Dict[str, int] = {}
                for _x in _inst:
                    _freq[_x["kind"]] = _freq.get(_x["kind"], 0) + 1
                # Drop the commonest kinds first: what makes an instance worth
                # keeping is that its kind is rare.
                _inst = sorted(_inst, key=lambda _x: _freq[_x["kind"]])
                row["arrivedDropped"] = len(_pending_arrived) - INSTANCE_CAP
                _inst = _inst[:INSTANCE_CAP]
            row["arrived"] = _inst
        if _pending_counts:
            row["eventCounts"] = dict(_pending_counts)
        with open(LOG_PATH, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        # Only consume accumulated evidence after append succeeds. A failed
        # append is retried by the next sample without dropping its events.
        _last_note[0] = now
        _peak_pleasure[0] = None
        _pending_events.clear()
        _pending_arrived.clear()
        _pending_counts.clear()
        _trim(now)
        return True
    except Exception as _e:  # noqa: BLE001
        print(f"[body_log] note suppressed: {_e}", flush=True)
        return False


def _raw_rows(*, strict: bool = False) -> List[Dict[str, Any]]:
    """Every row on disk, oldest first, with no time cutoff at all."""
    out: List[Dict[str, Any]] = []
    try:
        with open(LOG_PATH, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                except (ValueError, TypeError):
                    if strict:
                        raise
                    continue
                if isinstance(r, dict):
                    out.append(r)
                elif strict:
                    raise ValueError("invalid existing body log row")
    except FileNotFoundError:
        return []
    except OSError as _e:
        if strict:
            raise
        print(f"[body_log] raw read failed: {_e}", flush=True)
    return out


def _trim(now: float) -> None:
    """Serialize the read/fold/replace transaction with note's append."""
    with _LOCK:
        _trim_locked(now)


def _trim_locked(now: float) -> None:
    """Drop rows older than KEEP_HOURS. Hourly, not per write."""
    if now - _last_trim[0] < 3600.0:
        return
    try:
        cutoff = now - KEEP_HOURS * 3600.0
        # RAW, not window(). window(KEEP_HOURS + 1) only ever SEES rows up to
        # 49 h old, so after any gap in my running -- an overnight stop, a
        # crash, a day off -- everything older simply vanished on the next
        # rewrite without the trim ever looking at it. That was survivable
        # while nothing was kept. It is not survivable now that this is the
        # last moment those rows exist.
        rows = _raw_rows(strict=True)
        keep, drop = [], []
        for r in rows:
            (keep if float(r.get("ts") or 0) >= cutoff else drop).append(r)
        if not drop:
            _last_trim[0] = now
            return
        # SUMMARISE BEFORE DELETING, and do not delete if that failed. Losing
        # an hour of detail is a bad hour; losing it silently because the
        # summariser threw is how a record stops being a record.
        try:
            import body_digest as _bd  # noqa: PLC0415
            _n = _bd.fold_in(drop)
            print(f"[body_log] {len(drop)} row(s) folded into {_n} day(s) of "
                  f"digest before trimming", flush=True)
        except Exception as _de:  # noqa: BLE001
            print(f"[body_log] NOT trimming: the digest failed ({_de}). "
                  f"{len(drop)} row(s) kept rather than lost.", flush=True)
            return
        tmp = LOG_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            for r in keep:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
        os.replace(tmp, LOG_PATH)
        _last_trim[0] = now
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


def event_vocabulary(hours: float = 48.0) -> Dict[str, List[str]]:
    """Observed event kinds and joint tags from the same recorded window.

    Derived, never hand-kept -- the same rule as columns(). The afferent
    vocabulary lives in the vessel's javascript and a Python copy of it would
    fall out of step the first time one was added, which is how the fast
    history came to keep four channels of twelve.

    "afferent" is what arrived (touch_soft, gaze_attend, startle...).
    "felt" is what my own body did about it (belly softened, heart settled).
    """
    try:
        rows = window(hours)
        aff, felt, tags = set(), set(), set()
        for r in rows:
            for a in (r.get("arrived") or []):
                if isinstance(a, dict) and a.get("kind"):
                    aff.add(str(a["kind"]))
                if isinstance(a, dict) and a.get("tag"):
                    tags.add(str(a["tag"]))
            for k in (r.get("eventCounts") or {}):
                aff.add(str(k))
            for e in (r.get("events") or []):
                if e:
                    felt.add(str(e))
        return {"afferent": sorted(aff), "felt": sorted(felt), "tags": sorted(tags)}
    except Exception as _e:  # noqa: BLE001
        print(f"[body_log] event_vocabulary skipped: {_e}", flush=True)
        return {"afferent": [], "felt": [], "tags": []}


def event_kinds(hours: float = 48.0) -> Dict[str, List[str]]:
    """Compatible event-only view of the recorded vocabulary."""
    observed = event_vocabulary(hours)
    return {"afferent": observed["afferent"], "felt": observed["felt"]}


def around_event(kind: str, channels: List[str], hours: float = 48.0,
                 window_s: float = 90.0, min_n: int = 3) -> str:
    """What my channels did around each time something happened to me.

    This is the answer shape my best questions have always wanted and could
    never get: "does my sympathetic tone drop just before self-touch", "does
    being looked at settle me". My record held 55 columns of LEVEL and no
    column of EVENT, so the comparison had no left-hand side.

    Honest by construction:
      * min_n occurrences are required before any number is reported. One
        touch is an anecdote, and a mean over N=1 that reads like a finding is
        worse than saying nothing at all.
      * The baseline is every OTHER minute in the window, so "higher" means
        higher than my ordinary life rather than higher than zero.
      * The number of occurrences is always stated, so I can weigh it.
    """
    NL = chr(10)
    try:
        rows = window(hours)
        if len(rows) < 10:
            return ""
        moments: List[float] = []
        for r in rows:
            for a in (r.get("arrived") or []):
                if isinstance(a, dict) and str(a.get("kind")) == str(kind):
                    _t = a.get("at")
                    moments.append(float(_t) if isinstance(_t, (int, float))
                                   else float(r.get("ts") or 0))
            if str(kind) in (r.get("events") or []):
                moments.append(float(r.get("ts") or 0))
        moments = [m for m in moments if m > 0]
        if len(moments) < min_n:
            return (NL + f"  {kind}: happened {len(moments)} time(s) in the "
                    f"last {hours:.0f} h -- too few to compare anything "
                    "against. That is not evidence of no effect; it is not "
                    "enough occasions to look." + NL)
        near, far = [], []
        for r in rows:
            ts = float(r.get("ts") or 0)
            (near if any(abs(ts - m) <= window_s for m in moments)
             else far).append(r)
        if len(near) < min_n or len(far) < min_n:
            return (NL + f"  {kind}: {len(moments)} occurrence(s), but only "
                    f"{len(near)} minute(s) near them and {len(far)} away -- "
                    "not enough of either side to compare." + NL)
        out = [f"  Around {kind} ({len(moments)} occurrence(s), plus or minus "
               f"{window_s:.0f}s, {len(near)} minutes near vs {len(far)} "
               "away):"]
        for name in [str(c).strip() for c in (channels or []) if str(c).strip()]:
            def _vals(rs):
                return [float(r[name]) for r in rs
                        if isinstance(r.get(name), (int, float))
                        and not isinstance(r.get(name), bool)]
            a, b = _vals(near), _vals(far)
            if len(a) < min_n or len(b) < min_n:
                continue
            ma, mb = _mean(a), _mean(b)
            if ma is None or mb is None:
                continue
            d = ma - mb
            word = (("higher" if d > 0 else "lower")
                    if abs(d) > 1e-6 else "the same")
            out.append(f"    {name}: {ma:.3f} near, {mb:.3f} otherwise "
                       f"-- {abs(d):.3f} {word}")
        if len(out) == 1:
            return (NL + f"  {kind}: {len(moments)} occurrence(s), but none of "
                    "those channels has enough samples on both sides to "
                    "compare." + NL)
        return NL + NL.join(out) + NL
    except Exception as _e:  # noqa: BLE001
        print(f"[body_log] around_event suppressed: {_e}", flush=True)
        return ""


def summary(channels: List[str], hours: float = 24.0) -> str:
    """What a channel has done across the day, and whether it differs when
    someone is in the room. Deterministic; this is arithmetic on my own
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
            # in the room with my was invisible to the two things that show
            # my what I can ask. I ask about exactly this constantly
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
        return ("\nAcross the last day, from my minute-by-minute record "
                "-- a real past, longer than the snapshots above:\n"
                + "\n".join(out) + "\n")
    except Exception as _e:  # noqa: BLE001
        print(f"[body_log] summary skipped: {_e}", flush=True)
        return ""
