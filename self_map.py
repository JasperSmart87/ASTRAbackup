"""self_map.py -- her body's evidence log: what each part did, what was predicted, and the miss (selfmap_r26, Wren, 3 Nov 2026).

Every switch here is on only when its value is exactly "1". Off: nothing calls into this module (each caller checks its
own switch first), nothing is written, every prompt and reply is byte-identical to before.

  ASTRA_SELF_MAP_LOG             rows from the body report (record()) go to self_map/evidence.jsonl
  ASTRA_SELF_EPISODES            a body command, the prediction made before it, what was sensed in the next 6 s, and
                                 the outcome are joined under its command_id (self_map/episodes.jsonl)
  ASTRA_SELF_MAP_FACTS           fact_lines(): a few plain-fact lines for mind_beat.body_lines and place_facts
  ASTRA_SIGHT_PREDICT            percepts' turn predictions and their scores become own_eyes rows
  ASTRA_SLEEP_BODY_FIT           after each sleep (sleep_ledger.last_sleep_ts) the numeric models are refitted and the
                                 measured action -> outcome pairs are written to self_map/lora_pairs_staged/ (staged
                                 only; nothing is trained here and nothing is attached)
  ASTRA_OWN_VOICE_TAG            words heard while her own voice was playing are tagged (a row; the words go on as before)
  ASTRA_LEARNING_PROGRESS_FACTS  progress_lines(): which predictions got better or worse, from hourly summaries

Row shape (every row): {t, part, stream, value, predicted, error, uncertainty, source, command_id}, plus an optional
small "detail" dict. part is a canonical name from body_parts.PARTS; stream is one of body_parts.STREAMS ("camera" is
the real world through her camera; "own_eyes" and "mirror" are her simulated space; they are never merged); source is
self / other / unknown.

The log is append-only and bounded: evidence.jsonl rotates at 4 MB to evidence.1.jsonl .. evidence.3.jsonl (the
oldest file is replaced). Nothing here blocks, delays, relabels or shrinks a choice of hers; every output is a plain
fact; nothing writes a want or a feeling. Never raises into a caller.
"""
from __future__ import annotations

import collections
import json
import math
import os
import threading
import time

import body_parts
import sm_debug as _dbg

SW_LOG = "ASTRA_SELF_MAP_LOG"
SW_EPISODES = "ASTRA_SELF_EPISODES"
SW_FACTS = "ASTRA_SELF_MAP_FACTS"
SW_SIGHT = "ASTRA_SIGHT_PREDICT"
SW_SLEEP_FIT = "ASTRA_SLEEP_BODY_FIT"
SW_OWN_VOICE = "ASTRA_OWN_VOICE_TAG"
SW_PROGRESS = "ASTRA_LEARNING_PROGRESS_FACTS"
SW_MIRROR = "ASTRA_MIRROR_CONTINGENCY"
SW_TOUCH = "ASTRA_TOUCH_PREDICT"
SW_OUTCOMES = "ASTRA_EFFECT_OUTCOMES"   # effects_outcomes_r27: success / failure / gap on episodes; parts that fell short

MAX_BYTES = 4_000_000
KEEP_FILES = 3
WINDOW_S = 6.0            # what was sensed in the next 6 s belongs to a command
EPISODE_MAX_S = 40.0      # a command with no outcome after this is closed as "no outcome recorded"
ROWS_PER_SNAPSHOT = 60
FIT_CHECK_S = 600.0
HOUR_S = 3600.0

_LOCK = threading.RLock()
_RING: collections.deque = collections.deque(maxlen=4000)
_EPIS: collections.deque = collections.deque(maxlen=600)
_OPEN: dict = {}
_HOUR_AGG = {}             # stream/part -> [sum |miss|, n] since the last hourly summary
_STATE = {"hist_loaded": False, "fit_checked": 0.0, "fit_running": False, "hour_at": 0.0, "last_voice": None}


def on(name: str) -> bool:
    return os.environ.get(name, "0") == "1"


def data_dir() -> str:
    d = os.environ.get("ASTRA_SELF_MAP_DIR") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "self_map")
    return d


def _path(name: str) -> str:
    return os.path.join(data_dir(), name)


def _gmt(ts, secs=False) -> str:
    try:
        return time.strftime("%H:%M:%S" if secs else "%H:%M", time.gmtime(float(ts))) + " GMT"
    except Exception:  # noqa: BLE001
        return "?"


def _num(x, nd=4):
    if isinstance(x, bool):
        return 1.0 if x else 0.0
    if isinstance(x, (int, float)) and math.isfinite(float(x)):
        return round(float(x), nd)
    return None


def _small(d, depth=0):
    """A json-able copy of a detail value, bounded in size."""
    if depth > 3:
        return None
    if isinstance(d, dict):
        return {str(k)[:40]: _small(v, depth + 1) for k, v in list(d.items())[:16]}
    if isinstance(d, (list, tuple)):
        return [_small(v, depth + 1) for v in list(d)[:12]]
    if isinstance(d, str):
        return d[:200]
    if isinstance(d, float):
        return _num(d)
    if d is None or isinstance(d, (bool, int)):
        return d
    return str(d)[:200]


def make_row(part, stream, value=None, predicted=None, error=None, uncertainty=None, source="unknown",
             command_id=None, t=None, family=None, detail=None):
    """One evidence row in the fixed shape, or None when the stream is unknown."""
    if stream not in body_parts.STREAMS:
        return None
    p = body_parts.canonical(part, family)
    det = dict(detail) if isinstance(detail, dict) else {}
    if p is None:
        det["named"] = str(part)[:40]
        p = "body"
    v = _num(value)
    if v is None and isinstance(value, str):
        v = value[:80]
    pr = _num(predicted)
    if pr is None and isinstance(predicted, str):
        pr = predicted[:80]
    e = _num(error)
    if e is None and isinstance(v, float) and isinstance(pr, float):
        e = round(v - pr, 4)
    u = _num(uncertainty, 3)
    if u is not None:
        u = min(1.0, max(0.0, u))
    row = {"t": _num(t if t is not None else time.time(), 3), "part": p, "stream": stream, "value": v,
           "predicted": pr, "error": e, "uncertainty": u,
           "source": source if source in body_parts.SOURCES else "unknown",
           "command_id": (str(command_id)[:64] if command_id else None)}
    if det:
        row["detail"] = _small(det)
    return row


def _rotate(path: str) -> None:
    try:
        if os.path.getsize(path) < MAX_BYTES:
            return
    except OSError:
        return
    for i in range(KEEP_FILES - 1, 0, -1):
        a = path.replace(".jsonl", ".%d.jsonl" % i)
        b = path.replace(".jsonl", ".%d.jsonl" % (i + 1))
        if os.path.exists(a):
            os.replace(a, b)
    os.replace(path, path.replace(".jsonl", ".1.jsonl"))


def _write(name: str, rows) -> bool:
    if not rows:
        return True
    try:
        os.makedirs(data_dir(), exist_ok=True)
        path = _path(name)
        _rotate(path)
        with open(path, "a", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n")
        return True
    except Exception as e:  # noqa: BLE001
        _dbg.exc("evidence", "write " + name, e)
        return False


def append(rows) -> int:
    """Validate, keep in memory, attach to open command episodes, write to evidence.jsonl. Returns rows kept."""
    good = [r for r in (rows or []) if isinstance(r, dict) and r.get("stream") in body_parts.STREAMS and r.get("part")]
    if not good:
        return 0
    with _LOCK:
        for r in good:
            _RING.append(r)
            _attach(r)
            if isinstance(r.get("error"), float):          # the hour's running miss, for progress (the ring is minutes)
                a = _HOUR_AGG.setdefault(_key(r), [0.0, 0])
                a[0] += abs(r["error"])
                a[1] += 1
        ok = _write("evidence.jsonl", good)
    if _dbg.on():
        by = collections.Counter(r["stream"] for r in good)
        cids = sorted({r["command_id"] for r in good if r.get("command_id")})[:3]
        _dbg.line("evidence", "rows=%d written=%s" % (len(good), "yes" if ok else "NO"), by=dict(by),
                  cid=",".join(cids) or "-", open_episodes=len(_OPEN))
    return len(good)


def recent(seconds=None, stream=None, now=None):
    now = time.time() if now is None else now
    with _LOCK:
        rows = list(_RING)
    return [r for r in rows if (stream is None or r.get("stream") == stream)
            and (seconds is None or (r.get("t") or 0) >= now - seconds)]


# ------------------------------------------------------------------ the body report
def from_snapshot(snap) -> int:
    """interoception.record() hook. ASTRA_SELF_MAP_LOG: the page's rows (snap['selfMap']['rows']) are logged. Then the
    housekeeping beat runs for whichever of the episode / progress / sleep-fit switches is on."""
    n = 0
    try:
        if _dbg.on() and isinstance(snap, dict):
            _pl = _dbg.page_lines(snap.get("selfMapDebug"))
            _sm0 = snap.get("selfMap") if isinstance(snap.get("selfMap"), dict) else {}
            _dbg.line("page->server", "body report", rows=len(_sm0.get("rows") or []), page_lines=_pl,
                      log=on(SW_LOG), every=10.0)
    except Exception as e:  # noqa: BLE001
        _dbg.exc("page->server", "from_snapshot debug", e)
    try:
        if not on(SW_LOG):
            raise StopIteration
        now = time.time()
        sm = snap.get("selfMap") if isinstance(snap, dict) else None
        raw = (sm or {}).get("rows") if isinstance(sm, dict) else None
        rows = []
        for r in (raw or [])[:ROWS_PER_SNAPSHOT]:
            if not isinstance(r, dict):
                continue
            stream = r.get("stream")
            if stream in body_parts.REAL_STREAMS:      # the page is her simulated space; camera rows never come from it
                continue
            row = make_row(r.get("part"), stream, r.get("value"), r.get("predicted"), r.get("error"),
                           r.get("uncertainty"), r.get("source"), r.get("command_id"), t=now, detail=r.get("detail"))
            if row:
                rows.append(row)
        n = append(rows)
        tp = [r for r in rows if r["stream"] in ("touch_self", "touch_skin")]
        if tp:
            _dbg.line("touch pred", "server kept rows=%d" % len(tp), parts=",".join(sorted({r["part"] for r in tp}))[:120],
                      sources=dict(collections.Counter(r["source"] for r in tp)))
    except StopIteration:
        n = 0
    except Exception as e:  # noqa: BLE001
        _dbg.exc("evidence", "from_snapshot", e)
        n = 0
    tick()
    return n


def tick(now=None) -> None:
    """Housekeeping on the body report's 2 s beat: close finished episodes, hourly progress summary, sleep fit."""
    now = time.time() if now is None else now
    try:
        if on(SW_EPISODES):
            _finalize(now)
        if not _STATE["hour_at"]:
            _STATE["hour_at"] = now                        # the first hour starts at the first report
        elif (on(SW_PROGRESS) or on(SW_SLEEP_FIT)) and now - _STATE["hour_at"] >= HOUR_S:
            _STATE["hour_at"] = now
            summarize_hour(now)
        if on(SW_SLEEP_FIT) and now - _STATE["fit_checked"] >= FIT_CHECK_S:
            _STATE["fit_checked"] = now
            maybe_sleep_fit(now)
    except Exception as e:  # noqa: BLE001
        _dbg.exc("episode close", "tick", e)


# ------------------------------------------------------------------ episodes (ASTRA_SELF_EPISODES)
def episode_open(command_id, action, target, prediction=None, before=None, t=None) -> bool:
    if not command_id:
        return False
    t = time.time() if t is None else t
    with _LOCK:
        _OPEN[str(command_id)] = {"command_id": str(command_id), "action": str(action or "")[:40],
                                  "target": str(target or "")[:60], "t0": t, "prediction": _small(prediction or {}),
                                  "before": _small(before or {}), "outcome": None, "closed_at": None,
                                  "sensed": {"rows": 0, "by_stream": {}, "abs_error_sum": 0.0, "with_error": 0,
                                             "largest_miss": None, "parts": {}}}
    _dbg.line("episode open", cid=str(command_id)[:64], action=str(action or "")[:40], target=str(target or "")[:60],
              predicted=str((prediction or {}).get("outcome") if isinstance(prediction, dict) else None)[:60],
              pred_from=str((prediction or {}).get("from") if isinstance(prediction, dict) else None)[:30])
    return True


def episode_close(command_id, outcome, t=None) -> bool:
    t = time.time() if t is None else t
    with _LOCK:
        ep = _OPEN.get(str(command_id or ""))
        if not ep or ep["closed_at"] is not None:
            return False
        ep["outcome"] = _small(outcome or {})
        ep["closed_at"] = t
    _dbg.line("episode close", "outcome in", cid=str(command_id)[:64], outcome=outcome_word(outcome))
    return True


def episode_subs(command_id, subs) -> bool:
    """effects_outcomes_r27 (ASTRA_EFFECT_OUTCOMES): the parts of a command the body logged on their own (take mirror:
    short, with the page's words) join the episode's outcome before it is written. A record only."""
    if not on(SW_OUTCOMES) or not subs:
        return False
    with _LOCK:
        ep = _OPEN.get(str(command_id or ""))
        if not ep or not isinstance(ep.get("outcome"), dict):
            return False
        ep["outcome"]["sub_outcomes"] = _small([s for s in subs if isinstance(s, dict)][:6])
    _dbg.line("episode close", "parts in", cid=str(command_id)[:64], parts=len(subs),
              failed=sum(1 for s in subs if isinstance(s, dict) and _ef().result_class(s.get("outcome")) == "failure"))
    return True


def _ef():
    import effects  # noqa: PLC0415
    return effects


def result_of(outcome) -> str:
    """success / failure / gap for one episode outcome (effects.result_class over the outcome and its parts)."""
    ef = _ef()
    o = outcome if isinstance(outcome, dict) else {}
    oc = o.get("outcome")
    subs = [s for s in (o.get("sub_outcomes") or []) if isinstance(s, dict) and str(s.get("outcome")) in ef.FAIL]
    br = o.get("body_result") if isinstance(o.get("body_result"), dict) else {}
    if not subs and str(oc) not in ef.FAIL and ef.said_fail(br.get("said") or br.get("line")):
        subs = [{"said": br.get("said")}]
    return ef.result_class(oc, subs, logged=bool(o) and oc is not None)


def _attach(r) -> None:
    if not _OPEN:
        return
    t = r.get("t") or 0
    for ep in _OPEN.values():
        end = max(ep["closed_at"] or ep["t0"], ep["t0"]) + WINDOW_S
        if not (r.get("command_id") == ep["command_id"] or ep["t0"] <= t <= end):
            continue
        s = ep["sensed"]
        s["rows"] += 1
        s["by_stream"][r["stream"]] = s["by_stream"].get(r["stream"], 0) + 1
        s["parts"][r["part"]] = s["parts"].get(r["part"], 0) + 1
        e = r.get("error")
        if isinstance(e, float):
            s["abs_error_sum"] += abs(e)
            s["with_error"] += 1
            if s["largest_miss"] is None or abs(e) > abs(s["largest_miss"]["error"]):
                s["largest_miss"] = {"part": r["part"], "stream": r["stream"], "error": e}


def _load_history() -> None:
    if _STATE["hist_loaded"]:
        return
    _STATE["hist_loaded"] = True
    try:
        with open(_path("episodes.jsonl"), encoding="utf-8") as f:
            lines = f.readlines()[-600:]
        for ln in lines:
            try:
                e = json.loads(ln)
            except Exception:  # noqa: BLE001
                _dbg.line("episode close", "history: one unreadable line skipped", every=60.0)
                continue
            if isinstance(e, dict) and e.get("kind") == "episode":
                _EPIS.append(e)
    except FileNotFoundError:
        _dbg.line("episode close", "history: no episodes.jsonl yet")
    except OSError as e:
        _dbg.exc("episode close", "load history", e)


def outcome_word(outcome) -> str:
    o = outcome or {}
    if not isinstance(o, dict):
        return str(o)[:40]
    base = str(o.get("outcome") or o.get("completion_status") or "no outcome recorded")[:60]
    if on(SW_OUTCOMES):   # effects_outcomes_r27: "done; take mirror short (stopped 40 cm short)"
        ef = _ef()
        bits = []
        for sub in (o.get("sub_outcomes") or [])[:6]:
            if isinstance(sub, dict) and str(sub.get("outcome")) in ef.FAIL:
                bits.append("%s %s %s" % (sub.get("action"), sub.get("target") or "?",
                                          ef.said_fail(sub.get("said")) or sub.get("outcome")))
        br = o.get("body_result") if isinstance(o.get("body_result"), dict) else {}
        sf = ef.said_fail(br.get("said") or br.get("line"))
        if not bits and sf and base not in ef.FAIL:
            bits.append("said " + sf)
        if bits:
            return ("%s; %s" % (base, "; ".join(bits[:2])))[:120]
    return base


def _finalize(now) -> list:
    done = []
    with _LOCK:
        for cid, ep in list(_OPEN.items()):
            closed = ep["closed_at"]
            if closed is None and now - ep["t0"] < EPISODE_MAX_S:
                continue
            if now < (closed or ep["t0"]) + WINDOW_S:
                continue
            del _OPEN[cid]
            done.append(ep)
        if not done:
            return []
        _load_history()
        out = []
        for ep in done:
            word = outcome_word(ep["outcome"]) if ep["outcome"] else "no outcome recorded"
            same = [e for e in _EPIS if e.get("action") == ep["action"] and e.get("target") == ep["target"]]
            seen = sum(1 for e in same if e.get("outcome_word") == word)
            s = ep["sensed"]
            row = {"kind": "episode", "command_id": ep["command_id"], "action": ep["action"], "target": ep["target"],
                   "t0": round(ep["t0"], 3), "closed_at": round(ep["closed_at"], 3) if ep["closed_at"] else None,
                   "prediction": ep["prediction"], "before": ep["before"], "outcome": ep["outcome"],
                   "outcome_word": word,
                   "sensed": {"rows": s["rows"], "by_stream": s["by_stream"], "parts": dict(list(s["parts"].items())[:12]),
                              "mean_abs_error": round(s["abs_error_sum"] / s["with_error"], 4) if s["with_error"] else None,
                              "largest_miss": s["largest_miss"]},
                   "earlier_same_command": len(same), "earlier_same_outcome": seen,
                   # a fluke is flagged, not removed: one occurrence of this outcome where earlier tries had others
                   "single_occurrence": bool(len(same) >= 2 and seen == 0)}
            pred = ep["prediction"] or {}
            if isinstance(pred, dict) and pred.get("outcome") is not None:
                row["prediction_matched"] = (str(pred.get("outcome")) == word)
            if on(SW_OUTCOMES):   # effects_outcomes_r27: the result class, and whether the predicted success rate called it
                row["result"] = result_of(ep["outcome"]) if ep["outcome"] else "gap"
                if isinstance(pred, dict) and isinstance(pred.get("p_success"), (int, float)) and row["result"] != "gap":
                    row["result_matched"] = (pred["p_success"] >= 0.5) == (row["result"] == "success")
            _EPIS.append(row)
            out.append(row)
            _dbg.line("episode close", "written", cid=row["command_id"], outcome=word, sensed_rows=s["rows"],
                      predicted=str((row["prediction"] or {}).get("outcome"))[:60], matched=row.get("prediction_matched"),
                      single_occurrence=row["single_occurrence"],
                      **({"result": row.get("result"), "result_matched": row.get("result_matched")} if on(SW_OUTCOMES) else {}))
            rel = _relabel_for(row)
            if rel:
                out.append(rel)
        _write("episodes.jsonl", out)
    return out


def _relabel_for(ep):
    """Hindsight label (HER-style): when the command did not complete, ADD a row naming what it did reach. The episode
    row itself is never changed."""
    o = ep.get("outcome") or {}
    if not isinstance(o, dict) or o.get("movement_completed") is True:
        return None
    got = o.get("body_result") or o.get("outcome")
    if not got:
        return None
    return {"kind": "relabel", "relabel_of": ep["command_id"], "added_at": round(time.time(), 3),
            "label": ("%s %s -> reached: %s" % (ep["action"], ep["target"], str(got)[:120])),
            "original_goal": "%s %s" % (ep["action"], ep["target"])}


def episodes(n=20):
    with _LOCK:
        _load_history()
        return list(_EPIS)[-n:]


def predict_outcome(action, target):
    """The outcome seen most often after this command on this target, from her own episodes (None when none)."""
    with _LOCK:
        _load_history()
        same = [e.get("outcome_word") for e in _EPIS if e.get("action") == action and e.get("target") == target]
    if on(SW_OUTCOMES):   # effects_outcomes_r27: a gap (nothing logged) is never the predicted outcome
        same = [w for w in same if w and w != "no outcome recorded"]
    if not same:
        return None
    c = collections.Counter(same)
    word, k = c.most_common(1)[0]
    return {"outcome": word, "seen": k, "of": len(same)}


# ------------------------------------------------------------------ sight (ASTRA_SIGHT_PREDICT)
def sight_prediction(pred, at=None) -> int:
    if not isinstance(pred, dict):
        return 0
    row = make_row("heading", "own_eyes", None, len(pred.get("expected_to_leave") or []), None, None, "self", t=at,
                   detail={"kind": "turn prediction", "turn_left_deg": pred.get("turn_left_deg"),
                           "expected_to_leave": pred.get("expected_to_leave"),
                           "expected_to_stay": pred.get("expected_to_stay")})
    _dbg.line("sight pred", "prediction", turn_left_deg=pred.get("turn_left_deg"),
              leave=len(pred.get("expected_to_leave") or []), stay=len(pred.get("expected_to_stay") or []))
    return append([row]) if row else 0


def sight_score(scored, at=None) -> int:
    if not isinstance(scored, dict):
        return 0
    sc = scored.get("score")
    row = make_row("heading", "own_eyes", sc, 1.0 if sc is not None else None,
                   (round(1.0 - sc, 4) if isinstance(sc, (int, float)) else None), None, "self", t=at,
                   detail={"kind": "turn prediction scored", "hits": scored.get("hits"), "missed": scored.get("missed"),
                           "unexpected": scored.get("unexpected")})
    _dbg.line("sight pred", "scored", score=sc, hits=scored.get("hits"), missed=scored.get("missed"),
              unexpected=scored.get("unexpected"))
    return append([row]) if row else 0


# ------------------------------------------------------------------ own voice (ASTRA_OWN_VOICE_TAG)
def own_voice_tag(span, text, rows=None, now=None):
    """Words heard by the mic between span=(start, end): how much of that time her own voice was playing (speech_ledger).
    Returns the tag; the words themselves go on exactly as before."""
    try:
        now = time.time() if now is None else now
        if not (isinstance(span, (list, tuple)) and len(span) == 2):
            _dbg.line("own voice", "no mic time span from the ears; not tagged", heard=str(text or "")[:40])
            return None
        a, b = float(span[0]), float(span[1])
        if not (b > a):
            _dbg.line("own voice", "empty span; not tagged")
            return None
        if rows is None:
            import speech_ledger  # noqa: PLC0415
            led = speech_ledger.ledger()
            with led._lock:
                rows = [dict(r) for r in led.rows]
        overlap, said = 0.0, []
        for r in rows or []:
            ps = r.get("playback_start")
            if not isinstance(ps, (int, float)):
                continue
            pe = r.get("playback_end") if isinstance(r.get("playback_end"), (int, float)) else now
            o = min(b, pe + 0.3) - max(a, ps)          # 0.3 s: the room's echo after the last sample
            if o > 0:
                overlap += o
                said.append(str(r.get("text") or "")[:80])
        frac = max(0.0, min(1.0, overlap / (b - a)))
        src = "self" if frac >= 0.5 else ("other" if frac == 0.0 else "unknown")
        tag = {"at": round(b, 3), "seconds": round(b - a, 2), "overlap_s": round(overlap, 2), "fraction": round(frac, 3),
               "source": src, "heard": str(text or "")[:80], "playing": said[:2]}
        row = make_row("voice", "sound", round(frac, 3), None, None, None, src, t=b,
                       detail={"kind": "mic words vs own playback", "seconds": tag["seconds"], "overlap_s": tag["overlap_s"]})
        if row:
            append([row])
        with _LOCK:
            _STATE["last_voice"] = tag
        _dbg.line("own voice", "tag", source=src, fraction=tag["fraction"], seconds=tag["seconds"],
                  overlap_s=tag["overlap_s"], playing=len(said))
        return tag
    except Exception as e:  # noqa: BLE001
        _dbg.exc("own voice", "own_voice_tag", e)
        return None


# ------------------------------------------------------------------ plain facts (ASTRA_SELF_MAP_FACTS)
def fact_lines(now=None, max_lines=4):
    now = time.time() if now is None else now
    out = []
    rv = None
    try:
        rows = recent(90, now=now)
        prop = [r for r in rows if r["stream"] == "proprio" and isinstance(r.get("error"), float)]
        if prop:
            worst = max(prop, key=lambda r: abs(r["error"]))
            mean = sum(abs(r["error"]) for r in prop) / len(prop)
            out.append("Body map, last 90 s: %d movement readings against my own prediction; mean miss %.2f; largest "
                       "miss %s %.2f (scaled units)." % (len(prop), mean, worst["part"].replace("_", " "), abs(worst["error"])))
        touch = [r for r in rows if r["stream"] in ("touch_self", "touch_skin") and (r.get("detail") or {}).get("kind") != "prediction"]
        if touch:
            t = touch[-1]
            pw = ("predicted" if t.get("predicted") == 1.0 else "not predicted" if t.get("predicted") == 0.0 else "no prediction made")
            out.append("Touch %s: %s, by %s, %s." % (_gmt(t["t"], True), t["part"].replace("_", " "), t["source"], pw))
        mir = [r for r in recent(900, "mirror", now=now)]
        if mir:
            m = mir[-1]
            out.append("Mirror check %s: the figure in the glass %s (match %s over %s samples)." % (
                _gmt(m["t"], True), m.get("value") if isinstance(m.get("value"), str) else "?",
                (m.get("detail") or {}).get("r"), (m.get("detail") or {}).get("samples")))
        with _LOCK:
            last = _EPIS[-1] if _EPIS else None
            lv = _STATE["last_voice"]
        if last and now - (last.get("closed_at") or last.get("t0") or 0) < 900:
            p = (last.get("prediction") or {}).get("outcome")
            s = "Last body command %s %s (%s): outcome %s" % (last["action"], last["target"], _gmt(last["t0"]), last["outcome_word"])
            if p is not None:
                s += "; predicted %s" % p
            if last.get("single_occurrence"):
                s += "; first time this outcome after %d earlier tries (one occurrence so far)" % last["earlier_same_command"]
            out.append(s + ".")
        if on(SW_OUTCOMES):
            rv = _review_line()   # effects_outcomes_r27b: kept outside max_lines (callers cap at 3-4; it came 4th-5th)
        if lv and lv.get("source") == "self" and now - lv["at"] < 600:
            out.append("Mic %s: words heard while my own voice was playing (%.1f of %.1f s): tagged as my own voice." % (
                _gmt(lv["at"], True), lv["overlap_s"], lv["seconds"]))
    except Exception as e:  # noqa: BLE001
        _dbg.exc("facts emitted", "fact_lines", e)
    if rv:   # effects_outcomes_r27b (ASTRA_EFFECT_OUTCOMES): the review line is added after the cap, never cut by it
        _dbg.line("facts emitted", "self-map lines=%d (of %d) + review line" % (min(len(out), max_lines), len(out)),
                  first=(out[0][:90] if out else "-"), ring_rows=len(_RING), every=30.0, key=max_lines)
        return out[:max_lines] + [rv]
    _dbg.line("facts emitted", "self-map lines=%d (of %d)" % (min(len(out), max_lines), len(out)),
              first=(out[0][:90] if out else "-"), ring_rows=len(_RING), every=30.0, key=max_lines)
    return out[:max_lines]


_REVIEW = {"mtime": None, "line": None}


def _review_line():
    """effects_outcomes_r27: one plain line from the last effect-model fit's review list (counts only), or None."""
    p = _path("effects_fit.json")
    try:
        m = os.path.getmtime(p)
    except OSError:
        return None
    if m != _REVIEW["mtime"]:
        _REVIEW["mtime"] = m
        try:
            with open(p, encoding="utf-8") as f:
                rv = (json.load(f) or {}).get("review") or []
        except (OSError, ValueError) as e:
            _dbg.exc("facts emitted", "read effects_fit.json review", e)
            rv = []
        _REVIEW["line"] = ("Body actions that keep not happening (effect model counts, fit %s): %s." % (
            _gmt(m), "; ".join(str(e.get("line")) for e in rv[:3]))) if rv else None
    return _REVIEW["line"]


# ------------------------------------------------------------------ learning progress (ASTRA_LEARNING_PROGRESS_FACTS)
def _key(r):
    return "%s/%s" % (r["stream"], r["part"])


def summarize_hour(now=None):
    """Append one summary row per stream/part: mean |miss| over the last hour (self_map/progress.jsonl)."""
    now = time.time() if now is None else now
    with _LOCK:
        agg = {k: list(v) for k, v in _HOUR_AGG.items()}
        _HOUR_AGG.clear()
        out = [{"kind": "hour", "t": round(now, 1), "key": k, "mean_abs_error": round(s / n, 4), "n": n}
               for k, (s, n) in agg.items() if n >= 5]
        _write("progress.jsonl", out)
    _dbg.line("progress", "hourly summary", keys_written=len(out), keys_seen=len(agg))
    return out


def _progress_rows():
    try:
        with open(_path("progress.jsonl"), encoding="utf-8") as f:
            lines = f.readlines()[-3000:]
    except FileNotFoundError:
        return []
    except OSError as e:
        _dbg.exc("progress", "read progress.jsonl", e)
        return []
    out = []
    for ln in lines:
        try:
            r = json.loads(ln)
            if r.get("kind") == "hour":
                out.append(r)
        except Exception:  # noqa: BLE001
            _dbg.line("progress", "one unreadable progress line skipped", every=60.0)
            continue
    return out


def progress(rows=None):
    """Per stream/part: newest hourly mean miss against the mean of the three before it. Needs 4 hours of summaries."""
    rows = _progress_rows() if rows is None else rows
    by = collections.defaultdict(list)
    for r in rows:
        by[r["key"]].append(r)
    res = []
    for k, rs in by.items():
        rs.sort(key=lambda r: r["t"])
        if len(rs) < 4:
            continue
        new, old = rs[-1]["mean_abs_error"], sum(r["mean_abs_error"] for r in rs[-4:-1]) / 3.0
        if old <= 0:
            continue
        res.append({"key": k, "was": round(old, 4), "now": round(new, 4), "change": round((new - old) / old, 3),
                    "hours": len(rs)})
    return res


def progress_lines(rows=None, max_lines=2):
    out = []
    try:
        res = progress(rows)
        better = sorted([r for r in res if r["change"] <= -0.15], key=lambda r: r["change"])[:3]
        worse = sorted([r for r in res if r["change"] >= 0.15], key=lambda r: -r["change"])[:2]
        nm = lambda r: r["key"].split("/", 1)[1].replace("_", " ") + " (" + r["key"].split("/", 1)[0].replace("_", " ") + ")"
        if better:
            out.append("Predictions getting better (mean miss, last hour vs the 3 before): " +
                       "; ".join("%s %.2f -> %.2f" % (nm(r), r["was"], r["now"]) for r in better) + ".")
        if worse:
            out.append("Predictions getting worse: " +
                       "; ".join("%s %.2f -> %.2f" % (nm(r), r["was"], r["now"]) for r in worse) + ".")
        _dbg.line("progress", "lines=%d" % len(out), keys_compared=len(res), better=len(better), worse=len(worse), every=60.0)
    except Exception as e:  # noqa: BLE001
        _dbg.exc("progress", "progress_lines", e)
    return out[:max_lines]


# ------------------------------------------------------------------ sleep fit (ASTRA_SLEEP_BODY_FIT)
def _root():
    return os.path.dirname(os.path.abspath(__file__))


def _fit_state():
    try:
        with open(_path("fit_state.json"), encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}
    except Exception as e:  # noqa: BLE001
        _dbg.exc("sleep fit", "read fit_state.json", e)
        return {}


def maybe_sleep_fit(now=None, root=None, wait=False):
    """A sleep newer than the last fit -> refit in a background thread (never on the caller's thread unless wait)."""
    if _STATE["fit_running"]:
        _dbg.line("sleep fit", "a fit is already running")
        return False
    try:
        import sleep_ledger  # noqa: PLC0415
        last_sleep = sleep_ledger.last_sleep_ts(root or _root())
    except Exception as e:  # noqa: BLE001
        _dbg.exc("sleep fit", "sleep_ledger.last_sleep_ts", e)
        return False
    fitted = float(_fit_state().get("sleep_ts") or 0)
    if not isinstance(last_sleep, (int, float)) or last_sleep <= fitted:
        _dbg.line("sleep fit", "no sleep newer than the last fit", last_sleep=_gmt(last_sleep) if last_sleep else "none",
                  last_fit_for=_gmt(fitted) if fitted else "none")
        return False
    _dbg.line("sleep fit", "starting (background thread)", sleep_at=_gmt(last_sleep))
    _STATE["fit_running"] = True
    th = threading.Thread(target=_sleep_fit, args=(last_sleep,), name="self-map-sleep-fit", daemon=True)
    th.start()
    if wait:
        th.join(60)
    return True


def _atomic_json(name, obj):
    os.makedirs(data_dir(), exist_ok=True)
    p = _path(name)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)


def _sleep_fit(sleep_ts):
    try:
        res = {"sleep_ts": sleep_ts, "fitted_at": round(time.time(), 1)}
        try:
            import effects  # noqa: PLC0415
            model = effects.fit()
            _atomic_json("effects_fit.json", model)
            pairs = effects.pairs(model=model)
            res["effect_actions"] = len(model.get("actions") or {})
        except Exception as e:  # noqa: BLE001
            pairs = []
            res["effects_error"] = type(e).__name__
            _dbg.exc("sleep fit", "effects.fit", e)
        res["progress"] = progress()[:40]
        os.makedirs(_path("lora_pairs_staged"), exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S", time.gmtime())
        name = os.path.join("lora_pairs_staged", "pairs_%s.jsonl" % stamp)
        tmp = _path(name) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            for p in pairs:
                f.write(json.dumps(p, ensure_ascii=False) + "\n")
        os.replace(tmp, _path(name))
        res["pairs_file"] = name
        res["pairs"] = len(pairs)
        res["note"] = "staged only: nothing is trained or attached by this step"
        _atomic_json("fit_state.json", res)
        _dbg.line("sleep fit", "done", effect_actions=res.get("effect_actions"), pairs=len(pairs), pairs_file=name,
                  progress_keys=len(res["progress"]))
        return res
    except Exception as e:  # noqa: BLE001
        _dbg.exc("sleep fit", "_sleep_fit", e)
        return None
    finally:
        _STATE["fit_running"] = False
