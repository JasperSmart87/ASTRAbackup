#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
rate_metrics.py — Beyond X3: optimise the *rate*, not only the level.

Metrics (PLAN_BEYOND):
  cap_rate   — Δ capability_score per wall-clock hour
  cap_accel  — Δ cap_rate over successive windows (compounding?)
  cycle_cost — median seconds per SI arc (pre → post)
  yield      — fraction of opened SI sessions with positive --post delta
  regret     — best candidate delta − chosen (from multi_shadow / edit ledger)

cap_accel only becomes decision-relevant after ≥ min_window arcs.
It must NEVER gate safety (immutable / kill / contracts).

Usage:
  python tools/rate_metrics.py --report
  python tools/rate_metrics.py --json
"""
from __future__ import annotations

import json
import os
import statistics
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_TOOLS = Path(__file__).resolve().parent
PROJECT = _TOOLS.parent
# ASTRA_RATE_METRICS_DIR: a run that must not touch her measurements (the test suite: conftest.py sets it for the whole session, and
# test_golden_path's self_checkpoint.py subprocesses inherit it, which a module-attribute swap cannot reach) points these at another folder.
_STATE_DIR = Path(os.environ.get("ASTRA_RATE_METRICS_DIR", "").strip() or _TOOLS)
LOG_PATH = _STATE_DIR / "rate_metrics.jsonl"
STATE_PATH = _STATE_DIR / "rate_metrics_state.json"

# Plan: ≥50 arcs before cap_accel gates anything (we only report until then)
MIN_WINDOW_ARCS = int(os.environ.get("ASTRA_RATE_MIN_ARCS", "50"))
WINDOW_SIZE = int(os.environ.get("ASTRA_RATE_WINDOW", "100"))


def _append(event: str, **fields: Any) -> dict:
    row = {
        "event": event,
        "ts": time.time(),
        "iso": time.strftime("%Y-%m-%dT%H:%M:%S"),
        **fields,
    }
    try:
        with LOG_PATH.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError as _e:
        print(f"[rate_metrics.py] suppressed: {_e}", flush=True)
    return row


def load_events(limit: int = 5000) -> List[Dict[str, Any]]:
    if not LOG_PATH.is_file():
        return []
    out: List[Dict[str, Any]] = []
    try:
        lines = LOG_PATH.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    for line in lines[-limit:]:
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(row, dict):
            out.append(row)
    return out


def record_arc_open(
    *,
    target_file: str = "",
    description: str = "",
    pre_score: float | None = None,
    autonomy: float | None = None,
) -> dict:
    """Call at successful --pre."""
    return _append(
        "arc_open",
        target_file=str(target_file or ""),
        description=str(description or "")[:200],
        pre_score=pre_score,
        autonomy=autonomy,
    )


def record_arc_close(
    *,
    target_file: str = "",
    accepted: bool,
    delta: float | None = None,
    pre_score: float | None = None,
    post_score: float | None = None,
    duration_sec: float | None = None,
    status: str = "",
    author: str = "",
) -> dict:
    """Call at --post terminal (success, rollback, noop, contract fail, …)."""
    return _append(
        "arc_close",
        target_file=str(target_file or ""),
        accepted=bool(accepted),
        delta=delta,
        pre_score=pre_score,
        post_score=post_score,
        duration_sec=duration_sec,
        status=str(status or ""),
        author=str(author or ""),
        positive=bool(
            accepted
            and isinstance(delta, (int, float))
            and float(delta) > 0.001
        ),
    )


def record_capability_sample(score: float, *, source: str = "capability_bench") -> dict:
    """Call when capability_score is written/refreshed."""
    return _append(
        "capability_sample",
        capability_score=float(score),
        source=source,
    )


def _pair_arcs(events: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Match arc_open → next arc_close (best-effort sequential)."""
    opens: List[Dict[str, Any]] = []
    pairs: List[Dict[str, Any]] = []
    for e in events:
        ev = e.get("event")
        if ev == "arc_open":
            opens.append(e)
        elif ev == "arc_close":
            op = opens.pop(0) if opens else {}
            t0 = float(op.get("ts") or e.get("ts") or 0)
            t1 = float(e.get("ts") or t0)
            dur = e.get("duration_sec")
            if dur is None and t1 >= t0:
                dur = t1 - t0
            pairs.append({
                "open": op,
                "close": e,
                "duration_sec": dur,
                "accepted": bool(e.get("accepted")),
                "positive": bool(e.get("positive")),
                "delta": e.get("delta"),
                "ts": t1,
            })
    return pairs


def _capability_series(events: List[Dict[str, Any]]) -> List[Tuple[float, float]]:
    """(ts, score) samples."""
    series = []
    for e in events:
        if e.get("event") != "capability_sample":
            continue
        try:
            series.append((float(e["ts"]), float(e["capability_score"])))
        except (KeyError, TypeError, ValueError):
            continue
    # also seed from capability_score.json if no samples
    if not series:
        p = Path(os.environ.get("ASTRA_CAPABILITY_SCORE_DIR", "").strip() or _TOOLS) / "capability_score.json"      # where the overlay is written
        if p.is_file():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                sc = data.get("score") or data.get("capability_score")
                if sc is not None:
                    series.append((time.time(), float(sc)))
            except Exception as _e:
                print(f"[rate_metrics.py] suppressed: {_e}", flush=True)
    return series


def _cap_rate(series: List[Tuple[float, float]], *, window_hours: float = 24.0) -> Optional[float]:
    """Δscore / hours over the last window_hours of samples (or full span)."""
    if len(series) < 2:
        return None
    series = sorted(series)
    t_end = series[-1][0]
    t_start_min = t_end - window_hours * 3600.0
    window = [(t, s) for t, s in series if t >= t_start_min]
    if len(window) < 2:
        window = series[-min(len(series), 10):]
    if len(window) < 2:
        return None
    t0, s0 = window[0]
    t1, s1 = window[-1]
    hours = max((t1 - t0) / 3600.0, 1e-6)
    return (s1 - s0) / hours


def _cap_accel(
    series: List[Tuple[float, float]],
    *,
    half_hours: float = 12.0,
) -> Optional[float]:
    """cap_rate(recent half) − cap_rate(prior half)."""
    if len(series) < 4:
        return None
    series = sorted(series)
    mid_t = (series[0][0] + series[-1][0]) / 2.0
    early = [(t, s) for t, s in series if t <= mid_t]
    late = [(t, s) for t, s in series if t >= mid_t]
    r0 = _cap_rate(early, window_hours=half_hours * 10) if len(early) >= 2 else None
    r1 = _cap_rate(late, window_hours=half_hours * 10) if len(late) >= 2 else None
    if r0 is None or r1 is None:
        return None
    return r1 - r0


def _regret_from_ledger() -> Optional[float]:
    """Mean (best − chosen) over multi_shadow races if present."""
    ledger = _TOOLS / "edit_ledger.jsonl"
    if not ledger.is_file():
        return None
    regrets = []
    try:
        for line in ledger.read_text(encoding="utf-8", errors="replace").splitlines()[-200:]:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not isinstance(row, dict):
                continue
            # multi_shadow rows may carry candidates
            best = row.get("best_delta")
            chosen = row.get("chosen_delta") or row.get("delta")
            if best is None and isinstance(row.get("candidates"), list):
                scores = []
                for c in row["candidates"]:
                    if isinstance(c, dict) and c.get("delta") is not None:
                        try:
                            scores.append(float(c["delta"]))
                        except (TypeError, ValueError) as _e:
                            print(f"[rate_metrics.py] suppressed: {_e}", flush=True)
                    elif isinstance(c, dict) and c.get("score") is not None:
                        try:
                            scores.append(float(c["score"]))
                        except (TypeError, ValueError) as _e:
                            print(f"[rate_metrics.py] suppressed: {_e}", flush=True)
                if scores:
                    best = max(scores)
            if best is None or chosen is None:
                # race record shape from record_multi_shadow_race
                if row.get("kind") == "multi_shadow" or row.get("edit_kind") == "multi_shadow":
                    try:
                        best = float(row.get("best_score") or row.get("winner_score") or 0)
                        chosen = float(row.get("chosen_score") or row.get("score") or 0)
                    except (TypeError, ValueError):
                        continue
                else:
                    continue
            try:
                regrets.append(float(best) - float(chosen))
            except (TypeError, ValueError):
                continue
    except OSError:
        return None
    if not regrets:
        return None
    return statistics.mean(regrets)


def compute(min_window: int = MIN_WINDOW_ARCS) -> Dict[str, Any]:
    events = load_events()
    pairs = _pair_arcs(events)
    n_arcs = len(pairs)
    # yield: positive closes / all closes (opened sessions that reached post)
    n_pos = sum(1 for p in pairs if p.get("positive"))
    n_acc = sum(1 for p in pairs if p.get("accepted"))
    yield_rate = (n_pos / n_arcs) if n_arcs else None

    durs = [
        float(p["duration_sec"])
        for p in pairs
        if isinstance(p.get("duration_sec"), (int, float)) and p["duration_sec"] >= 0
    ]
    cycle_cost = statistics.median(durs) if durs else None

    series = _capability_series(events)
    cap_rate = _cap_rate(series)
    cap_accel = _cap_accel(series)
    regret = _regret_from_ledger()

    ready = n_arcs >= min_window
    # Never claim compounding without enough data
    compounding = None
    if ready and cap_accel is not None:
        compounding = cap_accel > 0

    report = {
        "n_arcs": n_arcs,
        "n_positive": n_pos,
        "n_accepted": n_acc,
        "min_window": min_window,
        "ready": ready,
        "cap_rate": None if cap_rate is None else round(cap_rate, 6),
        "cap_accel": None if cap_accel is None else round(cap_accel, 6),
        "cycle_cost_sec": None if cycle_cost is None else round(cycle_cost, 3),
        "yield": None if yield_rate is None else round(yield_rate, 4),
        "regret": None if regret is None else round(regret, 6),
        "compounding": compounding,
        "capability_samples": len(series),
        "note": (
            "cap_accel is informational until n_arcs >= min_window; "
            "never gates safety."
        ),
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    try:
        STATE_PATH.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    except OSError as _e:
        print(f"[rate_metrics.py] suppressed: {_e}", flush=True)
    return report


def duration_from_snap(snap: dict) -> Optional[float]:
    """Seconds since snap timestamp if parseable."""
    ts = str(snap.get("timestamp") or snap.get("pre_ts") or "")
    if not ts:
        # arc_open_ts stored as float
        t0 = snap.get("arc_open_ts")
        if isinstance(t0, (int, float)):
            return max(0.0, time.time() - float(t0))
        return None
    try:
        # "%Y-%m-%dT%H:%M:%S"
        import datetime as _dt
        t0 = _dt.datetime.strptime(ts[:19], "%Y-%m-%dT%H:%M:%S").timestamp()
        return max(0.0, time.time() - t0)
    except Exception:
        t0 = snap.get("arc_open_ts")
        if isinstance(t0, (int, float)):
            return max(0.0, time.time() - float(t0))
        return None



def format_prompt_block(*, max_chars: int = 900) -> str:
    """Compact X3 block for the Architect ACTIVE CONSTRAINTS section."""
    try:
        rep = compute()
    except Exception:
        return ""
    n = int(rep.get("n_arcs") or 0)
    if n <= 0 and not rep.get("capability_samples"):
        return (
            "SELF-IMPROVE RATE (X3): no SI arcs logged yet. "
            "After --pre/--post cycles, yield and cycle_cost appear here. "
            "You may spend an SI arc on loop speed (faster eval, sharper "
            "locator) — that is legal and valuable even when capability is flat."
        )
    y = rep.get("yield")
    cc = rep.get("cycle_cost_sec")
    cr = rep.get("cap_rate")
    ca = rep.get("cap_accel")
    rg = rep.get("regret")
    ready = rep.get("ready")
    lines = [
        "SELF-IMPROVE RATE (X3 — optimise rate, not only level):",
        f"  arcs={n} positive={rep.get('n_positive')} "
        f"yield={y if y is not None else 'n/a'} "
        f"cycle_cost_s={cc if cc is not None else 'n/a'}",
        f"  cap_rate={cr if cr is not None else 'n/a'} "
        f"cap_accel={ca if ca is not None else 'n/a'} "
        f"regret={rg if rg is not None else 'n/a'} "
        f"ready={ready}",
    ]
    if not ready:
        lines.append(
            f"  cap_accel is informational until arcs>={rep.get('min_window', 50)}"
            + ("." if __import__("choice_runs").on("ASTRA_PLAIN_FACT_TEXT")  # her-choice-runs item 7
               else "; never use it to skip safety.")
        )
    elif rep.get("compounding") is True:
        lines.append("  compounding signal: cap_accel > 0 over sampled windows.")
    elif rep.get("compounding") is False:
        lines.append(
            "  not compounding yet (cap_accel <= 0). Consider SI on cycle_cost / yield."
        )
    lines.append(
        "  Legal reinvestment: SELF_IMPROVE a harness bottleneck "
        "(eval speed, failure_locator, rate_metrics consumers). "
        "Tag description with 'rate-improve:' when the goal is loop speed."
    )
    text = "\n".join(lines)
    if len(text) > max_chars:
        text = text[: max_chars - 3] + "..."
    return text



def main() -> int:
    import argparse
    ap = argparse.ArgumentParser(description="ASTRA X3 rate metrics")
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--sample-cap", type=float, default=None,
                    help="Append a capability_sample with this score")
    args = ap.parse_args()
    if args.sample_cap is not None:
        record_capability_sample(args.sample_cap)
    rep = compute()
    if args.json or not args.report:
        print(json.dumps(rep, indent=2))
    else:
        print("=== ASTRA rate metrics (X3) ===")
        for k in (
            "n_arcs", "yield", "cycle_cost_sec", "cap_rate", "cap_accel",
            "regret", "ready", "compounding",
        ):
            print(f"  {k}: {rep.get(k)}")
        print(f"  note: {rep.get('note')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
