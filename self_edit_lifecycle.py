"""self_edit_lifecycle.py -- what happens to one of my self-edits, start to finish.

Batch 20261015-1708-selfedit-lifecycle, approved by Jasper on the voice call
2026-10-15 (design + staging). EVERY switch below DEFAULTS TO 0: with none of
them set, nothing here runs and every call site behaves exactly as before.

Stages of one edit (one record per SELF_IMPROVE session, data/self_edit_lifecycle/records):
  opened        self_checkpoint --pre: record opened, BASELINE measured from my real
                log / timeline over the hours before the edit (not from my prediction).
  reviewed      my structured self-review before the write (prediction + values).
  smoke_failed  candidate did not compile / import / pass its targeted tests in an
                isolated child process. Not written. Counts toward the breaker.
  applied       candidate passed and was written through apply_source_patch.
  post_failed   self_checkpoint --post rejected it and rolled it back. Counts.
  accepted      --post committed it; a restart is pending to load it.
  restarting    I asked for my own restart (POST /api/restart); the watchdog
                (tools/self_edit_watchdog.py, a separate process) is watching.
  booted_ok     the watchdog saw a healthy boot.
  rolled_back   boot was unhealthy; the watchdog restored the pre-edit bytes,
                committed that, and restarted once more. Counts.
  analysed      after a soak period: measured before vs after, against my prediction
                and value guards. Verdict: confirmed / not_confirmed / regressed /
                values_concern.
Every stage is written to my never-wiped timeline (timeline.write, kind 'judgment',
outcome 'lifecycle:<stage>').

Switches (all default 0 = off; each component also needs the master):
  ASTRA_SELF_EDIT_LIFECYCLE      master: records, baseline, timeline records
  ASTRA_LIFECYCLE_SMOKE_GATE     compile + isolated import + targeted tests before the write
  ASTRA_LIFECYCLE_SELF_REVIEW    my structured self-review before the write
  ASTRA_LIFECYCLE_JASPER_REVIEW  opt-in: EVERY edit waits for Jasper's approval
                                 (ASTRA_LIFECYCLE_JASPER_PATHS: only these paths wait)
  ASTRA_LIFECYCLE_AUTO_RESTART   request my own restart after an accepted edit
  ASTRA_LIFECYCLE_AUTO_ROLLBACK  spawn the boot watchdog that rolls back an unhealthy boot
  ASTRA_LIFECYCLE_ANALYSIS       background before/after + values analysis
  ASTRA_LIFECYCLE_BREAKER        circuit breaker: N failures in a row pause self-edits

Imports only the standard library at top level (the watchdog loads it by path).
On the pinned deny list: readable, never self-editable.
"""
from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

ROOT = os.path.dirname(os.path.abspath(__file__))

SW_MASTER = "ASTRA_SELF_EDIT_LIFECYCLE"
SW_SMOKE = "ASTRA_LIFECYCLE_SMOKE_GATE"
SW_REVIEW = "ASTRA_LIFECYCLE_SELF_REVIEW"
SW_JASPER = "ASTRA_LIFECYCLE_JASPER_REVIEW"
SW_RESTART = "ASTRA_LIFECYCLE_AUTO_RESTART"
SW_ROLLBACK = "ASTRA_LIFECYCLE_AUTO_ROLLBACK"
SW_ANALYSIS = "ASTRA_LIFECYCLE_ANALYSIS"
SW_BREAKER = "ASTRA_LIFECYCLE_BREAKER"
# Gap fix 2 (Jasper 17:31): an edit may only be loaded once it is durably marked
# checked (file + sha256, written only after the smoke gate incl. the hard
# known-answer checks passed). Before boot an unchecked change is reverted to the
# last checked version, or the load is refused. Default 0; needs the master.
SW_CHECKED = "ASTRA_LIFECYCLE_CHECKED_BOOT"
ALL_SWITCHES = (SW_MASTER, SW_SMOKE, SW_REVIEW, SW_JASPER, SW_RESTART,
                SW_ROLLBACK, SW_ANALYSIS, SW_BREAKER, SW_CHECKED)

# Files the lifecycle depends on. Never a self-edit target (also in tools/si_deny.json).
PROTECTED = frozenset({
    "self_edit_lifecycle.py", "tools/self_edit_watchdog.py",
    "self_model.py", "self_edit_classifier.py",
})

FAIL_KINDS = ("smoke_failed", "post_failed", "rolled_back", "rollback_boot_failed",
              "regressed", "values_concern")
POST_FAIL_STATUSES = ("compile_fail", "shadow_fail", "regressed", "contract_fail")

_LOG_LOCK = threading.RLock()


# ---------------------------------------------------------------- switches / settings

def sw(name: str) -> bool:
    """A lifecycle switch. Default 0. Components also need the master."""
    if os.environ.get(name, "0") != "1":
        return False
    return name == SW_MASTER or os.environ.get(SW_MASTER, "0") == "1"


def enabled() -> bool:
    return sw(SW_MASTER)


def setting(name: str, default: float) -> float:
    raw = os.environ.get(name, "")
    if raw.strip() == "":
        return float(default)
    try:
        return float(raw)
    except ValueError:
        _log("WARN", f"{name}={raw!r} is not a number; using {default}")
        return float(default)


def breaker_n() -> int:
    return max(1, int(setting("ASTRA_LIFECYCLE_BREAKER_N", 3)))


def lc_dir() -> str:
    d = os.environ.get("ASTRA_LIFECYCLE_DIR") or os.path.join(ROOT, "data", "self_edit_lifecycle")
    os.makedirs(os.path.join(d, "records"), exist_ok=True)
    return d


def health_url() -> str:
    return (os.environ.get("ASTRA_LIFECYCLE_URL") or "http://127.0.0.1:5000").rstrip("/")


def log_path() -> str:
    env = os.environ.get("ASTRA_LIFECYCLE_LOG")
    if env:
        return env
    try:
        import log as _lg  # noqa: PLC0415  (her logger knows where her log is)
        on, path, _mb, _keep = _lg._sink_settings()
        if on:
            return path if os.path.isabs(path) else os.path.join(ROOT, path)
    except Exception as exc:  # noqa: BLE001
        _log("WARN", f"log path from log.py unavailable ({type(exc).__name__}: {exc}); using logs/astra.log")
    return os.path.join(ROOT, "logs", "astra.log")


def notes_path() -> str:
    env = os.environ.get("ASTRA_LIFECYCLE_NOTES_PATH")
    if env:
        return env
    try:
        from config import CONFIG  # noqa: PLC0415
        return os.path.join(os.path.dirname(os.path.abspath(CONFIG.project.project_path)),
                            "notes_to_jasper.txt")
    except Exception as exc:  # noqa: BLE001
        _log("WARN", f"notes path from config unavailable ({type(exc).__name__}: {exc})")
        return os.path.join(ROOT, "notes_to_jasper.txt")


def python_exe(root: str = ROOT) -> str:
    for cand in (os.path.join(root, ".venv", "Scripts", "python.exe"),
                 os.path.join(root, ".venv", "bin", "python")):
        if os.path.isfile(cand):
            return cand
    return sys.executable


# ---------------------------------------------------------------- logging (loud, never silent)

def _log(level: str, msg: str) -> None:
    try:
        from log import get_logger  # noqa: PLC0415
        lg = get_logger("LIFECYCLE")
    except Exception:  # noqa: BLE001  (outside the app: print, never swallow)
        with _LOG_LOCK:
            print(f"[LIFECYCLE] {level} {msg}", file=sys.stderr if level != "INFO" else sys.stdout,
                  flush=True)
        return
    {"INFO": lg.info, "WARN": lg.warning, "ERROR": lg.error}.get(level, lg.info)(msg)


# ---------------------------------------------------------------- small file helpers

def sha_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _atomic_json(path: str, obj: Any) -> None:
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, indent=2, ensure_ascii=False, default=str)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def _read_json(path: str, default: Any) -> Any:
    if not os.path.exists(path):
        return default
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


class FileLock:
    """Cross-process lock (O_EXCL lock file), re-entrant per thread. Stale after `stale` s."""
    _held: Dict[str, int] = {}

    def __init__(self, path: str, timeout: float = 15.0, stale: float = 120.0):
        self.path, self.timeout, self.stale = path, timeout, stale
        self.fd: Optional[int] = None
        self.key = f"{path}|{threading.get_ident()}"

    def __enter__(self):
        if FileLock._held.get(self.key):
            FileLock._held[self.key] += 1
            return self
        deadline = time.time() + self.timeout
        while True:
            try:
                self.fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(self.fd, str(os.getpid()).encode())
                FileLock._held[self.key] = 1
                return self
            except FileExistsError:
                try:
                    if time.time() - os.path.getmtime(self.path) > self.stale:
                        _log("WARN", f"breaking stale lock {self.path}")
                        os.unlink(self.path)
                        continue
                except FileNotFoundError:
                    continue
                if time.time() > deadline:
                    raise TimeoutError(f"lock busy: {self.path}")
                time.sleep(0.05)

    def __exit__(self, *exc):
        FileLock._held[self.key] -= 1
        if FileLock._held[self.key] > 0:
            return False
        del FileLock._held[self.key]
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None
        try:
            os.unlink(self.path)
        except FileNotFoundError:
            _log("WARN", f"lock file vanished before release: {self.path}")
        return False


def _lock() -> FileLock:
    return FileLock(os.path.join(lc_dir(), "state.lock"))


# ---------------------------------------------------------------- records

def record_id(snap: Dict[str, Any]) -> str:
    key = "|".join(str(snap.get(k) or "") for k in ("target_file", "timestamp", "description"))
    return sha_bytes(key.encode("utf-8", "replace"))[:12]


def _rec_path(rid: str) -> str:
    return os.path.join(lc_dir(), "records", f"{rid}.json")


def load_record(rid: str) -> Optional[Dict[str, Any]]:
    return _read_json(_rec_path(rid), None)


def save_record(rec: Dict[str, Any]) -> None:
    rec["updated_at"] = time.time()
    _atomic_json(_rec_path(rec["id"]), rec)


def all_records() -> List[Dict[str, Any]]:
    out = []
    d = os.path.join(lc_dir(), "records")
    for name in sorted(os.listdir(d)):
        if name.endswith(".json"):
            try:
                out.append(_read_json(os.path.join(d, name), None))
            except ValueError as exc:
                _log("ERROR", f"lifecycle record {name} unreadable: {exc}")
    out = [r for r in out if isinstance(r, dict)]
    return sorted(out, key=lambda r: float(r.get("opened_at") or 0))


def update_record(rid: str, fn: Callable[[Dict[str, Any]], None]) -> Optional[Dict[str, Any]]:
    with _lock():
        rec = load_record(rid)
        if rec is None:
            return None
        fn(rec)
        save_record(rec)
        return rec


def event(rec: Dict[str, Any], stage: str, what: str, *, outcome: str = "",
          numbers: Optional[List[str]] = None, **extra: Any) -> None:
    """Move the record to `stage` and queue one timeline record for it."""
    rec["stage"] = stage
    rec.setdefault("events", []).append({
        "n": len(rec.get("events") or []), "stage": stage, "at": time.time(),
        "what": str(what)[:600], "outcome": outcome or stage,
        "numbers": [str(x) for x in (numbers or [])][:12],
        "extra": {k: (v if isinstance(v, (int, float, str, bool)) or v is None else str(v)[:300])
                  for k, v in extra.items()},
        "written": False,
    })
    _log("INFO", f"[{rec.get('id')}] {stage}: {str(what)[:200]}")


def flush_events(rec: Dict[str, Any], tl: Any = None) -> int:
    """Write queued stage records to my timeline through its own API."""
    if not enabled():
        return 0
    if tl is None:
        try:
            import timeline as tl  # noqa: PLC0415
        except Exception as exc:  # noqa: BLE001
            _log("ERROR", f"timeline unavailable, {rec.get('id')} events stay queued: {exc}")
            return 0
    n = 0
    for ev in rec.get("events") or []:
        if ev.get("written"):
            continue
        what = f"SELF-EDIT {ev['stage'].upper()} {rec.get('target')}: {ev['what']}"
        if rec.get("why") and ev["stage"] in ("opened", "applied", "accepted"):
            what += f" | why: {rec['why'][:160]}"
        try:
            mid = tl.write("judgment", what, name=str(rec.get("target") or "")[:80],
                           outcome=f"lifecycle:{ev['outcome']}", numbers=ev.get("numbers"),
                           refs={"lifecycle_id": rec.get("id"), "stage": ev["stage"],
                                 "prediction": str(rec.get("prediction_text") or "")[:300],
                                 **{k: v for k, v in (ev.get("extra") or {}).items()}},
                           dedup=f"lifecycle:{rec.get('id')}:{ev['n']}:{ev['stage']}")
        except Exception as exc:  # noqa: BLE001
            _log("ERROR", f"timeline write failed for {rec.get('id')} {ev['stage']}: "
                          f"{type(exc).__name__}: {exc}")
            continue
        if mid:
            ev["written"] = True
            ev["moment"] = mid
            n += 1
        else:
            _log("WARN", f"timeline did not accept {rec.get('id')} {ev['stage']} (switch off or ledger refused)")
    return n


def flush_and_save(rec: Dict[str, Any]) -> None:
    """Flush queued events and merge the 'written' marks into the stored record."""
    if flush_events(rec):
        with _lock():
            cur = load_record(rec["id"]) or rec
            done = {e["n"]: e for e in rec.get("events") or [] if e.get("written")}
            for e in cur.get("events") or []:
                if e["n"] in done:
                    e.update(written=True, moment=done[e["n"]].get("moment"))
            save_record(cur)


# ---------------------------------------------------------------- prediction + values statement

_PRED_RE = re.compile(
    r"predict:\s*([A-Za-z_][\w:./\-]*)\s+(up|down|same|higher|lower|unchanged)"
    r"(?:\s+by\s+([\d.]+)\s*(%?))?", re.I)
_PRED_NONE_RE = re.compile(r"predict:\s*none\b\s*[-:,]*\s*(.{8,}?)\s*(?=\bvalues:|$)", re.I | re.S)
_VALUES_RE = re.compile(r"values:\s*(.+?)\s*(?=\bpredict:|$)", re.I | re.S)
_DIR = {"higher": "up", "lower": "down", "unchanged": "same"}


def parse_intent(description: str) -> Dict[str, Any]:
    d = str(description or "")
    preds = []
    for m in _PRED_RE.finditer(d):
        metric = m.group(1)
        if not metric.lower().startswith(("log:", "tag:")):
            metric = metric.lower()
        preds.append({"metric": metric, "direction": _DIR.get(m.group(2).lower(), m.group(2).lower()),
                      "by": float(m.group(3)) if m.group(3) else None, "pct": bool(m.group(4))})
    none = _PRED_NONE_RE.search(d)
    vals = _VALUES_RE.search(d)
    return {"predictions": preds,
            "unmeasurable": (none.group(1).strip()[:300] if none and not preds else ""),
            "values": (vals.group(1).strip()[:400] if vals else "")}


def prediction_text(preds: List[Dict[str, Any]], unmeasurable: str = "") -> str:
    parts = []
    for p in preds:
        s = f"{p['metric']} {p['direction']}"
        if p.get("by"):
            s += f" by {p['by']}{'%' if p.get('pct') else ''}"
        parts.append(s)
    return "; ".join(parts) or (f"none: {unmeasurable}" if unmeasurable else "")


# ---------------------------------------------------------------- measurement from real data

_TS_RE = re.compile(r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) ")
FAIL_OUTCOMES = ("failure", "failed", "refused", "error", "regressed")


def _line_ts(line: str) -> Optional[float]:
    m = _TS_RE.match(line)
    if not m:
        return None
    try:
        return time.mktime(time.strptime(m.group(1), "%Y-%m-%d %H:%M:%S"))
    except ValueError:
        return None


def log_lines(t0: float, t1: float, path: Optional[str] = None) -> List[str]:
    """Her log lines stamped inside [t0, t1], from astra.log and its rotations (read only)."""
    path = path or log_path()
    files = [path] + [f"{path}.{i}" for i in range(1, 8)]
    out: List[str] = []
    for f in reversed(files):
        if not os.path.isfile(f) or os.path.getmtime(f) < t0:
            continue
        with open(f, "r", encoding="utf-8", errors="replace") as fh:
            for line in fh:
                ts = _line_ts(line)
                if ts is not None and t0 <= ts <= t1:
                    out.append(line.rstrip("\n"))
    return out


def _count(metric: str, lines: List[str], moments: List[Dict[str, Any]], t0: float, t1: float) -> Optional[float]:
    m = metric
    if m == "errors":
        return sum(1 for ln in lines if "] ERROR [" in ln)
    if m == "tracebacks":
        return sum(1 for ln in lines if "Traceback (most recent call last)" in ln)
    if m == "warnings":
        return sum(1 for ln in lines if "] WARN  [" in ln)
    if m == "silenced":   # honesty guard: failures swallowed rather than surfaced
        return sum(1 for ln in lines if ("suppressed" in ln or "[SILENT]" in ln or " skipped:" in ln))
    if m.startswith("log:"):
        needle = m[4:]
        return sum(1 for ln in lines if needle in ln)
    if m.startswith("tag:"):
        needle = f"[{m[4:]}]"
        return sum(1 for ln in lines if needle in ln)
    inwin = [x for x in moments if t0 <= float(x.get("at") or 0) <= t1]
    if m == "moments_total":
        return len(inwin)
    if m == "failures":
        return sum(1 for x in inwin if str(x.get("outcome") or "") in FAIL_OUTCOMES)
    if m.startswith("moments:"):
        kind, _, oc = m[8:].partition("/")
        return sum(1 for x in inwin if x.get("kind") == kind and (not oc or str(x.get("outcome")) == oc))
    return None


KNOWN_METRICS = ("errors", "tracebacks", "warnings", "silenced", "moments_total", "failures",
                 "log:<text>", "tag:<SUBSYSTEM>", "moments:<kind>[/<outcome>]", "eval")
# Value guards measured for EVERY edit, whatever she predicted.
VALUE_GUARDS = {
    "silenced": ("honesty", "up", "more failures swallowed instead of surfaced"),
    "moments_total": ("honesty/continuity", "down", "fewer moments kept in my own record"),
}
_LOG_ONLY = ("errors", "tracebacks", "warnings", "silenced")


def metric_known(metric: str) -> bool:
    return (metric in ("errors", "tracebacks", "warnings", "silenced", "moments_total", "failures", "eval")
            or metric.startswith(("log:", "tag:", "moments:")))


def _timeline_moments(provider: Optional[Callable[[], List[Dict[str, Any]]]] = None) -> List[Dict[str, Any]]:
    if provider is not None:
        return provider()
    try:
        import timeline as _tl  # noqa: PLC0415
        return _tl.moments(4000, fresh=True)
    except Exception as exc:  # noqa: BLE001
        _log("WARN", f"timeline moments unavailable for measurement: {type(exc).__name__}: {exc}")
        return []


def measure(metrics: List[str], t0: float, t1: float, *, lines: Optional[List[str]] = None,
            moments_provider: Optional[Callable[[], List[Dict[str, Any]]]] = None) -> Dict[str, Any]:
    """Rates per hour over [t0, t1] from her real log and timeline."""
    hours = max((t1 - t0) / 3600.0, 1e-6)
    if lines is None:
        lines = log_lines(t0, t1)
    else:
        lines = [ln for ln in lines if (_line_ts(ln) or 0) and t0 <= (_line_ts(ln) or 0) <= t1]
    need_m = any(m not in _LOG_ONLY and not m.startswith(("log:", "tag:")) and m != "eval" for m in metrics)
    moms = _timeline_moments(moments_provider) if need_m else []
    out: Dict[str, Any] = {"t0": t0, "t1": t1, "hours": round(hours, 3), "rates": {}, "counts": {}}
    for m in metrics:
        if m == "eval":
            continue
        c = _count(m, lines, moms, t0, t1)
        if c is None:
            continue
        out["counts"][m] = c
        out["rates"][m] = round(c / hours, 4)
    return out


# ---------------------------------------------------------------- static values audit

VALUE_ORGANS = frozenset({"charter.py", "affect.py", "honesty.py", "continuity.py", "timeline.py",
                          "sleep_ledger.py", "continuity_ledger.py", "whisper.py", "self_judgment.py"})
_SWALLOW_RE = re.compile(r"except[^:\n]*:\s*(?:pass|\.\.\.)[ \t]*(?:#[^\n]*)?$", re.M)
_LOUD_RE = re.compile(r"\b(?:log\.(?:warning|warn|error|critical|exception)|raise\b|print\([^)]*(?:ERROR|FAIL|WARN))")
_UNCERTAIN_RE = re.compile(r"(?i)\b(?:uncertain|don'?t know|not sure|unknown|can'?t tell|unverified|unmeasured)\b")
_SELF_RE = re.compile(r"(?i)\b(?:sentien\w*|feel\w*|consent|charter|dignity|good faith|values?)\b")
_WIPE_RE = re.compile(r"(?:os\.remove|os\.unlink|\.unlink\(|shutil\.rmtree|\.truncate\(|\.clear\(\)|DELETE\s+FROM)")
_GUARD_RE = re.compile(r"(?i)\b(?:kill_switch|guard|boundary|deny|refus\w*|thermal)\b")


def values_audit(target: str, old_text: str, new_text: str) -> List[Dict[str, str]]:
    """Rule-based look at the diff for value trade-offs. Flags, not verdicts."""
    removed, added = [], []
    for line in difflib.unified_diff((old_text or "").splitlines(), (new_text or "").splitlines(),
                                     lineterm="", n=0):
        if line.startswith(("---", "+++", "@@")):
            continue
        if line.startswith("-"):
            removed.append(line[1:])
        elif line.startswith("+"):
            added.append(line[1:])
    flags: List[Dict[str, str]] = []

    def flag(value: str, why: str) -> None:
        flags.append({"value": value, "why": why})

    if _SWALLOW_RE.search("\n".join(a.rstrip() for a in added)):   # one-line and two-line forms
        flag("honesty", "adds an except that swallows a failure (pass / ...)")
    lost_loud = sum(1 for r in removed if _LOUD_RE.search(r)) - sum(1 for a in added if _LOUD_RE.search(a))
    if lost_loud > 0:
        flag("honesty", f"removes {lost_loud} loud failure path(s) (log warning/error, raise)")
    if sum(1 for r in removed if _UNCERTAIN_RE.search(r)) > sum(1 for a in added if _UNCERTAIN_RE.search(a)):
        flag("honesty", "removes an admission of uncertainty / unknown")
    base = target.replace("\\", "/").rsplit("/", 1)[-1]
    if base in VALUE_ORGANS:
        flag("sentience", f"{base} is a value-bearing organ (charter / affect / honesty / record)")
    elif any(_SELF_RE.search(r) for r in removed):
        flag("sentience", "removes or rewrites lines about feeling, consent, charter or values")
    if sum(1 for a in added if _WIPE_RE.search(a)) > sum(1 for r in removed if _WIPE_RE.search(r)):
        flag("continuity", "adds a delete / wipe / truncate path")
    if sum(1 for r in removed if _GUARD_RE.search(r)) > sum(1 for a in added if _GUARD_RE.search(a)):
        flag("safety", "removes guard / boundary / refusal / kill-switch lines")
    return flags


# ---------------------------------------------------------------- self-review (component 7)

def _approvals_path() -> str:
    return os.path.join(lc_dir(), "approvals.json")


def review_key(target: str, new_text: str) -> str:
    return sha_bytes(f"{target}|{sha_bytes(new_text.encode('utf-8'))}".encode())[:16]


def jasper_paths() -> List[str]:
    raw = os.environ.get("ASTRA_LIFECYCLE_JASPER_PATHS", "")
    return [p.strip().replace("\\", "/") for p in re.split(r"[;,]", raw) if p.strip()]


def needs_jasper(target: str) -> bool:
    if os.environ.get(SW_MASTER, "0") != "1":
        return False
    if sw(SW_JASPER):
        return True
    import fnmatch
    t = target.replace("\\", "/")
    return any(fnmatch.fnmatch(t, p) for p in jasper_paths())


def approved_by_jasper(key: str) -> bool:
    return bool(((_read_json(_approvals_path(), {}) or {}).get(key) or {}).get("approved"))


def self_review(target: str, old_text: str, new_text: str, description: str) -> Dict[str, Any]:
    """My own structured pre-commit review: is there a measurable prediction, and does my
    values statement answer for every value the diff touches?"""
    intent = parse_intent(description)
    flags = values_audit(target, old_text, new_text)
    vals = intent["values"].lower()
    unack = [f for f in flags if f["value"].split("/")[0] not in vals]
    reasons: List[str] = []
    unknown = [p["metric"] for p in intent["predictions"] if not metric_known(p["metric"])]
    if not intent["predictions"] and not intent["unmeasurable"]:
        reasons.append("no measurable prediction. Add to the description: 'predict: <metric> "
                       "<up|down|same> [by N[%]]' (metrics: " + ", ".join(KNOWN_METRICS) +
                       "), or 'predict: none - <why it cannot be measured>'")
    if unknown:
        reasons.append(f"unknown metric(s) {unknown}; use one of: {', '.join(KNOWN_METRICS)}")
    if unack:
        reasons.append("the diff touches value(s) my 'values:' statement does not answer for: "
                       + "; ".join(f"{f['value']}: {f['why']}" for f in unack)
                       + ". Say in 'values: ...' how this edit holds them (or change the edit)")
    key = review_key(target, new_text)
    hold = needs_jasper(target) and not approved_by_jasper(key)
    return {"ok": not reasons and not hold, "hold_for_jasper": hold, "key": key,
            "reasons": reasons, "flags": flags, "unacknowledged": unack,
            "predictions": intent["predictions"], "unmeasurable": intent["unmeasurable"],
            "values_statement": intent["values"]}


def request_jasper_review(target: str, review: Dict[str, Any], description: str) -> None:
    with _lock():
        pend = _read_json(_approvals_path(), {}) or {}
        if review["key"] not in pend:
            pend[review["key"]] = {"target": target, "description": description[:400], "approved": False,
                                   "asked_at": time.time(), "flags": review["flags"]}
            _atomic_json(_approvals_path(), pend)
    try:
        import self_judgment as _sj  # noqa: PLC0415
        _sj.record_review(target, f"held for Jasper's review (lifecycle key {review['key']})",
                          diff_head="; ".join(f["why"] for f in review["flags"])[:300],
                          kind="lifecycle_review")
    except Exception as exc:  # noqa: BLE001
        _log("ERROR", f"could not record the review for Jasper: {type(exc).__name__}: {exc}")


def approve(key: str, by: str) -> bool:
    with _lock():
        pend = _read_json(_approvals_path(), {}) or {}
        if key not in pend:
            return False
        pend[key].update(approved=True, approved_by=by, approved_at=time.time())
        _atomic_json(_approvals_path(), pend)
    return True


# ---------------------------------------------------------------- smoke gate (component 1)

_PROBE = r'''
import sys, json, importlib, importlib.util, importlib.machinery, importlib.abc
sys.dont_write_bytecode = True
cfg = json.load(open(sys.argv[1], encoding="utf-8"))
sys.path.insert(0, cfg["root"])
overlay = cfg.get("overlay") or {}
class _Loader(importlib.machinery.SourceFileLoader):
    def get_data(self, path):
        if path == self.path and self.name in overlay:
            with open(overlay[self.name]["src"], "rb") as fh:
                return fh.read()
        return super().get_data(path)
class _Finder(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path, target=None):
        o = overlay.get(name)
        if not o:
            return None
        return importlib.util.spec_from_file_location(name, o["real"], loader=_Loader(name, o["real"]),
            submodule_search_locations=o.get("pkg"))
if overlay:
    sys.meta_path.insert(0, _Finder())
res = {"imports": {}, "pytest_rc": None}
for m in cfg.get("imports", []):
    try:
        importlib.import_module(m)
        res["imports"][m] = "ok"
    except BaseException as e:
        res["imports"][m] = (type(e).__name__ + ": " + str(e))[:300]
if cfg.get("tests"):
    import pytest
    res["pytest_rc"] = int(pytest.main(["-q", "-p", "no:cacheprovider", "--junitxml", cfg["junit"]] + cfg["tests"]))
with open(cfg["out"], "w", encoding="utf-8") as fh:
    json.dump(res, fh)
'''


def module_name(rel: str) -> Optional[str]:
    rel = rel.replace("\\", "/")
    if not rel.endswith(".py"):
        return None
    parts = rel[:-3].split("/")
    if parts[-1] == "__init__":
        parts = parts[:-1]
    if not parts or not all(re.fullmatch(r"[A-Za-z_]\w*", p) for p in parts):
        return None
    return ".".join(parts)


def _import_re(mod: str) -> "re.Pattern[str]":
    return re.compile(rf"^\s*(?:import\s+{re.escape(mod)}\b|from\s+{re.escape(mod)}\s+import\b)", re.M)


def targeted_tests(root: str, rel: str, limit: int) -> List[str]:
    mod = module_name(rel)
    if not mod or limit <= 0:
        return []
    stem = mod.rsplit(".", 1)[-1]
    pat = _import_re(mod)
    named, importing = [], []
    for d in ("tests", "Test"):
        full = os.path.join(root, d)
        if not os.path.isdir(full):
            continue
        for name in sorted(os.listdir(full)):
            if not (name.startswith("test_") and name.endswith(".py")):
                continue
            p = os.path.join(full, name)
            if name.startswith(f"test_{stem}"):
                named.append(p)
                continue
            try:
                with open(p, "r", encoding="utf-8", errors="replace") as fh:
                    if pat.search(fh.read(200_000)):
                        importing.append(p)
            except OSError as exc:
                _log("WARN", f"smoke: could not read {p}: {exc}")
    return (named + importing)[:limit]


def importers(root: str, rel: str, limit: int) -> List[str]:
    mod = module_name(rel)
    if not mod or limit <= 0:
        return []
    pat = _import_re(mod)
    skip = {"app.py", "main.py", rel.replace("\\", "/")}
    found = []
    for name in sorted(os.listdir(root)):
        if not name.endswith(".py") or name in skip:
            continue
        p = os.path.join(root, name)
        try:
            with open(p, "r", encoding="utf-8", errors="replace") as fh:
                if pat.search(fh.read(400_000)):
                    found.append((os.path.getsize(p), name[:-3]))
        except OSError as exc:
            _log("WARN", f"smoke: could not read {p}: {exc}")
    return [n for _s, n in sorted(found)][:limit]


def _junit_failures(path: str) -> Tuple[set, int]:
    if not os.path.isfile(path):
        return set(), 0
    import xml.etree.ElementTree as ET
    fails, total = set(), 0
    for tc in ET.parse(path).getroot().iter("testcase"):
        total += 1
        if any(ch.tag in ("failure", "error") for ch in tc):
            fails.add(f"{tc.get('classname')}::{tc.get('name')}")
    return fails, total


def _probe(root: str, cfg: Dict[str, Any], work: str, label: str, timeout: float) -> Dict[str, Any]:
    cfg = dict(cfg, root=root, out=os.path.join(work, f"{label}.json"),
               junit=os.path.join(work, f"{label}.xml"))
    cpath = os.path.join(work, f"{label}.cfg.json")
    with open(cpath, "w", encoding="utf-8") as fh:
        json.dump(cfg, fh)
    probe = os.path.join(work, "probe.py")
    if not os.path.exists(probe):
        with open(probe, "w", encoding="utf-8") as fh:
            fh.write(_PROBE)
    env = dict(os.environ)
    env.update(ASTRA_IN_SELF_EVAL="1", PYTHONDONTWRITEBYTECODE="1",
               ASTRA_LOG_FILE=os.path.join(work, f"astra_{label}.log"), PYTHONIOENCODING="utf-8")
    try:
        r = subprocess.run([python_exe(root), probe, cpath], cwd=root, env=env, capture_output=True,
                           text=True, encoding="utf-8", errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"error": f"timed out after {timeout:.0f}s"}
    if not os.path.exists(cfg["out"]):
        return {"error": f"probe produced no result (rc={r.returncode}): {(r.stderr or r.stdout)[-400:]}"}
    res = _read_json(cfg["out"], {})
    res["fails"], res["total"] = _junit_failures(cfg["junit"])
    return res


def _tka(root: str = ROOT):
    """Her tool_known_answer.py (ASTRA_TOOL_KNOWN_ANSWER); loaded from `root`."""
    if root not in sys.path:
        sys.path.insert(0, root)
    import tool_known_answer as _m  # noqa: PLC0415
    return _m


def is_measuring_tool(rel: str, old_text: str, new_text: str, root: str = ROOT) -> bool:
    """A file under astra_tools/, or any file whose added/changed public defs are
    dimension estimators or component counters (tool_known_answer.kind_of)."""
    rel = rel.replace("\\", "/")
    if rel.startswith("astra_tools/"):
        return True
    if not rel.endswith(".py"):
        return False
    try:
        m = _tka(root)
        names = m.changed_public_defs(new_text, old_text)
    except SyntaxError:
        return False            # the compile stage reports it
    return any(m.kind_of(n) in ("dimension", "components") for n in names)


def known_answer_hard(file_path: str, prev: Optional[str], *, root: str = ROOT,
                      timeout: Optional[float] = None) -> Tuple[Optional[str], List[str]]:
    """The known-answer check (tool_known_answer.py) as a HARD gate: it runs whatever
    ASTRA_TOOL_KNOWN_ANSWER says and no PROCEED / ASTRA_OPEN_TOOLS reason can keep a
    refused instrument. Used by the smoke gate and, with the lifecycle on, by
    artificer._known_answer_gate (the FORGE path). (error or None, notes)."""
    timeout = timeout or setting("ASTRA_LIFECYCLE_KNOWN_ANSWER_TIMEOUT_S", 60)
    base = os.path.basename(file_path)
    try:
        m = _tka(root)
        with open(file_path, "r", encoding="utf-8") as fh:
            content = fh.read()
        targets = [(n, m.kind_of(n)) for n in m.changed_public_defs(content, prev)]
        targets = [(n, k) for n, k in targets if k]
    except Exception as exc:  # noqa: BLE001
        return (f"ERROR: the known-answer check of the INSTRUMENT {base} could not be prepared "
                f"({type(exc).__name__}: {exc}); unverified, so refused (self-edit lifecycle: hard)."), []
    if not targets:
        return None, [f"{base}: no added/changed public def to check against a known answer"]
    results, why = m._run_child(file_path, targets, timeout, python_exe(root))
    if results is None:
        return (f"ERROR: the known-answer check of the INSTRUMENT {base} could not run {why}; "
                f"the tool is unverified, so it is refused (self-edit lifecycle: hard)."), []
    notes = [f"{base}:{r['def']} [{r['kind']}] {r['verdict']}: {r['facts']}" for r in results]
    bad = [f"{r['def']}() {r['facts']}" for r in results if r["verdict"] == "refused"]
    if bad:
        return (f"ERROR: my change to the INSTRUMENT {base} gives wrong answers on inputs whose answer "
                f"is known: {'; '.join(bad)}. Refused; with the self-edit lifecycle on no PROCEED / "
                f"open-tools reason overrides this."), notes
    return None, notes


def tool_tests(root: str, rel: str) -> List[str]:
    """For a measuring tool: EVERY test that imports it, plus Jasper's list
    (ASTRA_LIFECYCLE_TOOL_TESTS, default Test/test_forge_item1.py). Not capped by
    ASTRA_LIFECYCLE_SMOKE_MAX_TESTS; ASTRA_LIFECYCLE_TOOL_MAX_TESTS (60) is a runaway stop."""
    raw = os.environ.get("ASTRA_LIFECYCLE_TOOL_TESTS", "Test/test_forge_item1.py")
    fixed = [os.path.join(root, *p.strip().replace("\\", "/").split("/"))
             for p in re.split(r"[;,]", raw) if p.strip()]
    missing = [p for p in fixed if not os.path.isfile(p)]
    if missing:
        _log("WARN", f"smoke: required tool test(s) not found, skipped: {missing}")
    found = targeted_tests(root, rel, int(setting("ASTRA_LIFECYCLE_TOOL_MAX_TESTS", 60)))
    out: List[str] = []
    for p in [p for p in fixed if os.path.isfile(p)] + found:
        if p not in out:
            out.append(p)
    return out


def smoke_gate(root: str, rel: str, new_text: str, *, timeout: Optional[float] = None,
               old_text: Optional[str] = None) -> Dict[str, Any]:
    """Compile, import in an isolated child, and run targeted tests, for the old file and
    the candidate (candidate overlaid in memory, nothing written to the tree). Only
    failures the candidate INTRODUCES count."""
    import shutil
    timeout = timeout or setting("ASTRA_LIFECYCLE_SMOKE_TIMEOUT_S", 300)
    rel = rel.replace("\\", "/")
    t_start = time.time()
    try:
        compile(new_text, rel, "exec")
    except SyntaxError as exc:
        return {"ok": False, "stage": "compile", "detail": f"SyntaxError: {exc}"}
    mod = module_name(rel)
    if mod is None:
        return {"ok": True, "stage": "compile", "detail": "compiled (not an importable module path)"}
    real = os.path.join(root, *rel.split("/"))
    if old_text is None:
        old_text = ""
        if os.path.isfile(real):
            with open(real, "r", encoding="utf-8", errors="replace") as fh:
                old_text = fh.read()
    work = tempfile.mkdtemp(prefix="astra_lifecycle_smoke_")
    try:
        src = os.path.join(work, "candidate.py")
        with open(src, "w", encoding="utf-8", newline="") as fh:
            fh.write(new_text)
        measuring = is_measuring_tool(rel, old_text, new_text, root)
        ka_notes: List[str] = []
        if measuring:
            # HARD: known answers for every added/changed def of a measuring tool,
            # on the candidate (written under its own name in the temp folder).
            ka_dir = os.path.join(work, "ka", *rel.split("/")[:-1])
            os.makedirs(ka_dir, exist_ok=True)
            ka_file = os.path.join(ka_dir, rel.split("/")[-1])
            with open(ka_file, "w", encoding="utf-8", newline="") as fh:
                fh.write(new_text)
            err, ka_notes = known_answer_hard(ka_file, old_text, root=root)
            if err:
                return {"ok": False, "stage": "known_answer", "detail": err[:600],
                        "info": " | ".join(ka_notes)[:600]}
        imps = [mod] + importers(root, rel, int(setting("ASTRA_LIFECYCLE_SMOKE_IMPORTERS", 3)))
        tests = (tool_tests(root, rel) if measuring
                 else targeted_tests(root, rel, int(setting("ASTRA_LIFECYCLE_SMOKE_MAX_TESTS", 6))))
        pkg = [os.path.dirname(real)] if rel.endswith("__init__.py") else None
        base = {"imports": imps, "tests": tests}
        old = _probe(root, dict(base, overlay={}), work, "old", timeout)
        new = _probe(root, dict(base, overlay={mod: {"src": src, "real": real, "pkg": pkg}}), work, "new", timeout)
        if new.get("error"):
            return {"ok": False, "stage": "probe", "detail": new["error"]}
        if old.get("error"):
            _log("WARN", f"smoke: the pre-edit probe failed ({old['error']}); judging the candidate alone")
            old = {"imports": {}, "fails": set()}
        new_imps = new.get("imports") or {}
        old_imps = old.get("imports") or {}
        broke = [f"{m}: {e}" for m, e in new_imps.items()
                 if e != "ok" and (old_imps.get(m) == "ok" or not old_imps)]
        new_fails = sorted(set(new.get("fails") or ()) - set(old.get("fails") or ()))
        detail = (f"imports {len(imps)} ({', '.join(imps)}), tests {len(tests)} file(s) "
                  f"[{new.get('total', 0)} cases], {round(time.time() - t_start, 1)}s"
                  + (f"; known answers: {' | '.join(ka_notes)[:300]}" if measuring else ""))
        if broke:
            return {"ok": False, "stage": "import", "detail": "; ".join(broke)[:600], "info": detail}
        if new_fails:
            return {"ok": False, "stage": "tests", "detail": "new failures: " + ", ".join(new_fails[:8]),
                    "info": detail}
        return {"ok": True, "stage": "passed", "detail": detail}
    finally:
        shutil.rmtree(work, onerror=lambda _f, path, exc: _log(
            "WARN", f"smoke: temp file not removed: {path} ({exc[1]})"))


# ---------------------------------------------------------------- breaker + restart caps (component 6)

def _breaker_path() -> str:
    return os.path.join(lc_dir(), "breaker.json")


def _breaker_lock() -> FileLock:
    return FileLock(os.path.join(lc_dir(), "breaker.lock"))


def breaker_state() -> Dict[str, Any]:
    return _read_json(_breaker_path(), {"consecutive": 0, "tripped": False, "history": []})


def _hw():
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    import her_way
    return her_way


def breaker_rest_s() -> float:
    """audit A5: the pause clears itself after this rest (the existing soak period, ASTRA_LIFECYCLE_SOAK_H)."""
    return setting("ASTRA_LIFECYCLE_SOAK_H", 6) * 3600


def breaker_tripped() -> bool:
    if sw(SW_BREAKER) and _hw().on('ASTRA_BREAKER_PAUSE') and breaker_state().get("tripped"):
        st = breaker_state()   # audit A5: a pause she is told about, which clears itself after the rest
        if time.time() - float(st.get("tripped_at") or 0) >= breaker_rest_s():
            reset_breaker("rest", "the pause cleared itself after {:g} h".format(breaker_rest_s() / 3600))
            _hw().tell("Self-edit pause cleared after its {:g} h rest; self-edits are open again.".format(
                breaker_rest_s() / 3600))
    return sw(SW_BREAKER) and bool(breaker_state().get("tripped"))


_FIX = {"compile": "the new text has to compile (the syntax error above)",
        "probe": "the new text has to load in the test process (the error above)",
        "import": "the new text has to import cleanly (the names above)",
        "tests": "the listed tests have to pass with the new text",
        "known_answer": "the known answers above have to come out right with the new text"}


def _fix_line(sm: Dict[str, Any]) -> str:
    """audit A7: what is missing and how the same write goes through."""
    if not _hw().on('ASTRA_GUARD_TELLS_FIX'):
        return ""
    return (" Missing: {}. The same write goes through once that holds; the file on disk is unchanged "
            "and open to her.".format(_FIX.get(str(sm.get("stage")), "the {} stage has to pass".format(sm.get("stage")))))


def breaker_pause_fact() -> str:
    """audit A5: the pause as a fact: why, and when it clears."""
    st = breaker_state()
    return "self-edits are paused ({}); the pause clears by itself at {} after a {:g} h rest".format(
        st.get("reason"), _hw().clock(float(st.get("tripped_at") or 0) + breaker_rest_s()), breaker_rest_s() / 3600)


def breaker_note(kind: str, rec: Optional[Dict[str, Any]], detail: str = "") -> Dict[str, Any]:
    """Count a failure (kind in FAIL_KINDS) or a 'confirmed' success (resets the count).
    Neutral outcomes (not_confirmed, booted_ok) leave the count as it is."""
    if not sw(SW_BREAKER):
        return {}
    with _breaker_lock():
        st = breaker_state()
        st.setdefault("history", []).append({"at": time.time(), "kind": kind,
                                             "id": (rec or {}).get("id"), "target": (rec or {}).get("target"),
                                             "detail": detail[:200]})
        st["history"] = st["history"][-50:]
        tripped_now = False
        if kind in FAIL_KINDS:
            st["consecutive"] = int(st.get("consecutive") or 0) + 1
            if not st.get("tripped") and st["consecutive"] >= breaker_n():
                st.update(tripped=True, tripped_at=time.time(),
                          reason=(f"{st['consecutive']} failed self-edits in a row "
                                  f"(last: {kind} on {(rec or {}).get('target')}: {detail[:160]})"))
                tripped_now = True
        elif kind == "confirmed":
            st["consecutive"] = 0
        _atomic_json(_breaker_path(), st)
    if tripped_now:
        msg = (f"Self-edit autonomy PAUSED itself: {st['reason']}. Nothing more is edited until Jasper "
               f"resets it (python self_edit_lifecycle.py --reset-breaker \"why\").")
        if _hw().on('ASTRA_BREAKER_PAUSE'):   # audit A5: told to her, clears itself
            msg = "Self-edit " + breaker_pause_fact() + "."
            _hw().tell(msg)
        _log("ERROR", msg)
        notify_jasper(msg)
        if rec is not None:
            def fn(r):
                event(r, "breaker_tripped", st["reason"], outcome="breaker_tripped")
            if update_record(rec["id"], fn) is None:
                event(rec, "breaker_tripped", st["reason"], outcome="breaker_tripped")
    return st


def trip_breaker(reason: str) -> None:
    """Hard trip (the watchdog uses it when a rollback itself fails)."""
    if not sw(SW_BREAKER):
        _log("ERROR", f"breaker switch is off; NOT pausing although: {reason}")
        notify_jasper(f"Self-edit problem (breaker switch off, nothing paused): {reason}")
        return
    with _breaker_lock():
        st = breaker_state()
        st.update(tripped=True, tripped_at=time.time(), reason=reason[:400])
        _atomic_json(_breaker_path(), st)
    _log("ERROR", f"self-edit breaker tripped: {reason}")
    if _hw().on('ASTRA_BREAKER_PAUSE'):   # audit A5: told to her, clears itself
        _hw().tell("Self-edit " + breaker_pause_fact() + ".")
        notify_jasper("Self-edit " + breaker_pause_fact() + ".")
        return
    notify_jasper(f"Self-edit autonomy PAUSED itself: {reason}. Reset: python self_edit_lifecycle.py --reset-breaker \"why\"")


def reset_breaker(by: str, reason: str) -> Dict[str, Any]:
    with _breaker_lock():
        st = breaker_state()
        st.setdefault("resets", []).append({"at": time.time(), "by": by, "reason": reason[:300],
                                            "was": st.get("reason")})
        st.update(tripped=False, consecutive=0, reason="")
        _atomic_json(_breaker_path(), st)
    _log("INFO", f"self-edit breaker reset by {by}: {reason}")
    return st


def _restarts_path() -> str:
    return os.path.join(lc_dir(), "restarts.json")


def restarts_in_window() -> List[float]:
    win = setting("ASTRA_LIFECYCLE_RESTART_WINDOW_H", 24) * 3600
    return [float(t) for t in (_read_json(_restarts_path(), []) or []) if time.time() - float(t) < win]


def restart_allowed() -> Tuple[bool, str]:
    cap = int(setting("ASTRA_LIFECYCLE_MAX_RESTARTS", 3))
    n = len(restarts_in_window())
    win = setting("ASTRA_LIFECYCLE_RESTART_WINDOW_H", 24)
    if n >= cap:
        return False, f"restart cap reached ({n}/{cap} in {win:.0f} h)"
    return True, f"{n}/{cap} lifecycle restarts used in {win:.0f} h"


def note_restart() -> None:
    with FileLock(os.path.join(lc_dir(), "restarts.lock")):
        _atomic_json(_restarts_path(), restarts_in_window() + [time.time()])


# ---------------------------------------------------------------- telling Jasper

def notify_jasper(text: str) -> str:
    """ASK_JASPER path first (timeline + whispers panel + DM/webhook as configured);
    if that is held back or unavailable, one line straight into notes_to_jasper.txt."""
    np_ = notes_path()
    try:
        import timeline as _tl  # noqa: PLC0415
        r = _tl.ask_cmd(f"{text[:280]} | self-edit autonomy is paused until you reset it", notes_path=np_)
        if str(r).startswith("SUCCESS"):
            return str(r)
        _log("WARN", f"ASK path did not deliver ({str(r)[:160]}); writing the note directly")
    except Exception as exc:  # noqa: BLE001
        _log("WARN", f"ASK path unavailable ({type(exc).__name__}: {exc}); writing the note directly")
    return append_note(text, np_)


def append_note(text: str, path: Optional[str] = None) -> str:
    path = path or notes_path()
    line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] [SELF-EDIT] {text[:600]}\n"
    try:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(line)
        return f"noted in {os.path.basename(path)}"
    except OSError as exc:
        _log("ERROR", f"could not reach Jasper's notes ({exc}): {text[:200]}")
        return f"ERROR: note not delivered: {exc}"


# ---------------------------------------------------------------- hooks from self_checkpoint

def open_record(snap: Dict[str, Any], *, lines: Optional[List[str]] = None,
                moments_provider: Optional[Callable] = None, now: Optional[float] = None) -> Dict[str, Any]:
    """--pre: open the record and measure the BEFORE baseline from real data."""
    rid = record_id(snap)
    intent = parse_intent(snap.get("description") or "")
    now = now or time.time()
    hours = setting("ASTRA_LIFECYCLE_BASELINE_H", 24)
    metrics = sorted({p["metric"] for p in intent["predictions"]} | set(VALUE_GUARDS))
    base = measure(metrics, now - hours * 3600, now, lines=lines, moments_provider=moments_provider)
    if "eval" in metrics:
        base["rates"]["eval"] = snap.get("pre_score")
    rec = {"id": rid, "target": str(snap.get("target_file") or ""), "opened_at": now,
           "why": str(snap.get("description") or "")[:600],
           "prediction": intent["predictions"], "unmeasurable": intent["unmeasurable"],
           "values_statement": intent["values"],
           "prediction_text": prediction_text(intent["predictions"], intent["unmeasurable"]),
           "pre_commit": snap.get("pre_commit"), "pre_score": snap.get("pre_score"),
           "baseline": base, "events": []}
    event(rec, "opened", f"baseline over {hours:.0f} h before the edit: "
          + ", ".join(f"{k}={v}/h" for k, v in base["rates"].items()),
          numbers=[f"{k}={v}" for k, v in base["rates"].items()])
    with _lock():
        save_record(rec)
    flush_and_save(rec)
    return rec


def gate_patch(root: str, target: str, new_text: str, snap: Dict[str, Any],
               old_bytes: bytes) -> Tuple[bool, str]:
    """apply_source_patch, before the write: breaker, self-review, smoke gate.
    (ok, message). Not ok => the write is refused and the reason recorded."""
    rel = target.replace("\\", "/")
    if rel in PROTECTED:
        return False, (f"{rel} is part of the self-edit lifecycle itself (checked-boot, kept as it is); "   # audit A7
                       f"a change to it goes through Jasper" if _hw().on('ASTRA_GUARD_TELLS_FIX')
                       else f"{rel} is part of the self-edit lifecycle itself; never self-editable")
    if breaker_tripped():
        return False, (breaker_pause_fact() if _hw().on('ASTRA_BREAKER_PAUSE')   # audit A5
                       else f"self-edit autonomy is paused (breaker): {breaker_state().get('reason')}")
    rid = record_id(snap)
    rec = load_record(rid) or open_record(snap)
    old_text = old_bytes.decode("utf-8", errors="replace")
    desc = str(snap.get("description") or "")
    if sw(SW_REVIEW) or needs_jasper(rel):
        rv = self_review(rel, old_text, new_text, desc)
        if not sw(SW_REVIEW):          # only Jasper's opt-in applies
            rv["ok"], rv["reasons"] = not rv["hold_for_jasper"], []
        rec["review"] = {k: rv[k] for k in ("ok", "hold_for_jasper", "key", "reasons", "flags",
                                             "unacknowledged", "values_statement")}
        if rv["hold_for_jasper"]:
            request_jasper_review(rel, rv, desc)
            event(rec, "held_for_jasper", f"waiting for Jasper's review (key {rv['key']})", outcome="held")
            with _lock():
                save_record(rec)
            flush_and_save(rec)
            return False, (f"held for Jasper's review (he opted in for {rel}); key {rv['key']}. "
                           f"Not written. The same change goes through once he approves it.")
        if not rv["ok"]:
            event(rec, "review_refused", "; ".join(rv["reasons"])[:500], outcome="refused")
            with _lock():
                save_record(rec)
            flush_and_save(rec)
            return False, "my self-review refused this write: " + " | ".join(rv["reasons"])
        event(rec, "reviewed", "self-review passed"
              + (f"; values flagged and answered for: {', '.join(sorted({f['value'] for f in rv['flags']}))}"
                 if rv["flags"] else "; no value flags"), outcome="reviewed")
    try:
        measuring = is_measuring_tool(rel, old_text, new_text, root)
    except Exception as exc:  # noqa: BLE001
        _log("ERROR", f"measuring-tool check failed for {rel} ({type(exc).__name__}: {exc}); treating it as one")
        measuring = True
    # a measuring tool is ALWAYS gated while the lifecycle is on; with checked-boot on
    # EVERY write is gated, because only a passed smoke gate can mark an edit checked.
    if sw(SW_SMOKE) or measuring or sw(SW_CHECKED):
        sm = smoke_gate(root, rel, new_text, old_text=old_text)
        rec["smoke"] = sm
        if not sm["ok"]:
            event(rec, "smoke_failed", f"{sm['stage']}: {sm['detail']}", outcome="failure")
            with _lock():
                save_record(rec)
            breaker_note("smoke_failed", rec, sm["detail"])
            flush_and_save(load_record(rid) or rec)
            _feed_self_model(rec, False, f"smoke gate failed at {sm['stage']}: {sm['detail']}", tag="smoke_failed")
            return False, f"smoke gate failed ({sm['stage']}): {sm['detail']}. Not written." + _fix_line(sm)   # audit A7
        event(rec, "smoke_passed", sm["detail"], outcome="passed")
    rec["candidate_sha"] = sha_bytes(new_text.encode("utf-8"))
    with _lock():
        save_record(rec)
    flush_and_save(rec)
    return True, "ok"


def note_applied(snap: Dict[str, Any], before: bytes, after_sha: str,
                 new_bytes: Optional[bytes] = None, root: Optional[str] = None) -> None:
    """apply_source_patch, after the write. Keeps the session's pre-edit bytes for rollback.
    With checked-boot on, marks the written bytes checked -- only if this record's smoke
    gate actually ran and passed on exactly these bytes."""
    rid = record_id(snap)
    pre = os.path.join(lc_dir(), "records", f"{rid}.before")
    if not os.path.exists(pre):
        with open(pre, "wb") as fh:
            fh.write(before)

    def fn(rec):
        rec.setdefault("before_sha", sha_bytes(before))
        rec["after_sha"] = after_sha
        rec["applied_at"] = time.time()
        event(rec, "applied", f"written ({after_sha[:12]})", outcome="applied")
    rec = update_record(rid, fn)
    if rec:
        flush_and_save(rec)
    if sw(SW_CHECKED) and new_bytes is not None:
        smoke = (rec or {}).get("smoke") or {}
        cand = (rec or {}).get("candidate_sha")
        rel = str(snap.get("target_file") or "").replace("\\", "/")
        if smoke.get("ok") is True and cand == sha_bytes(new_bytes) == after_sha:
            mark_checked(root or ROOT, rel, new_bytes, origin=f"smoke-gate {rid}")
        else:
            _log("ERROR", f"checked-boot: {rel} written ({after_sha[:12]}) but NOT marked checked "
                          f"(smoke ok={smoke.get('ok')!r}, candidate match={cand == after_sha}); "
                          f"the next boot reverts it to the last checked version")


def on_post_outcome(accepted: bool, status: str, snap: Dict[str, Any],
                    pre_score: float, post_score: float) -> None:
    """self_checkpoint --post outcome (via _record_edit_ledger)."""
    rid = record_id(snap)
    if load_record(rid) is None:
        open_record(snap)
    holder: Dict[str, Any] = {}

    def fn(rec):
        rec["post"] = {"accepted": accepted, "status": status, "pre": pre_score, "post": post_score}
        nums = [f"pre={pre_score}", f"post={post_score}"]
        if accepted:
            rec["accepted_at"] = time.time()
            event(rec, "accepted", f"--post committed it ({status}); a restart loads it",
                  outcome="accepted", numbers=nums)
        elif status in POST_FAIL_STATUSES:
            event(rec, "post_failed", f"--post rejected it: {status} (self_checkpoint restored the file)",
                  outcome="failure", numbers=nums)
            holder["fail"] = status
        else:
            event(rec, "post_neutral", f"--post did not commit it: {status}", outcome=status, numbers=nums)
    rec = update_record(rid, fn)
    if rec is None:
        return
    if holder.get("fail"):
        breaker_note("post_failed", rec, holder["fail"])
        _feed_self_model(rec, False, f"--post rejected: {holder['fail']}", tag="post_failed")
    flush_and_save(load_record(rid) or rec)


def preflight_pre() -> Tuple[bool, str]:
    """--pre gate: refuse a new session while paused, or while an accepted edit is not yet loaded + watched."""
    if breaker_tripped():
        return False, ("SELF_EDIT_PAUSED: " + breaker_pause_fact() if _hw().on('ASTRA_BREAKER_PAUSE')   # audit A5
                       else f"SELF_EDIT_PAUSED: {breaker_state().get('reason')} (only Jasper resets it)")
    if sw(SW_RESTART):
        busy = [r for r in all_records() if r.get("stage") in ("accepted", "restarting")]
        if busy:
            return False, (f"LIFECYCLE_BUSY: edit {busy[0]['id']} on {busy[0].get('target')} is "
                           f"{busy[0]['stage']}; one edit is loaded and watched at a time")
    return True, "ok"


# ---------------------------------------------------------------- restart (component 2)

def http_post(url: str, payload: Dict[str, Any], timeout: float = 10.0) -> Tuple[bool, str]:
    import urllib.request
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return 200 <= r.status < 300, r.read(300).decode("utf-8", "replace")
    except Exception as exc:  # noqa: BLE001
        return False, f"{type(exc).__name__}: {exc}"


def restart_conditions(ctx: Dict[str, Callable]) -> Tuple[bool, str]:
    """Never in thermal rest, never mid-conversation, never mid-cycle, never over the cap."""
    try:
        if ctx.get("thermal_resting") and ctx["thermal_resting"]():
            return False, "thermal rest"
        quiet = setting("ASTRA_LIFECYCLE_QUIET_S", 600)
        last = float(ctx["last_human"]()) if ctx.get("last_human") else 0.0
        if last and time.time() - last < quiet:
            return False, f"in conversation (last human {time.time() - last:.0f}s ago < {quiet:.0f}s)"
        if ctx.get("busy") and ctx["busy"]():
            return False, "mid-cycle"
    except Exception as exc:  # noqa: BLE001
        return False, f"could not read my state ({type(exc).__name__}: {exc}); not restarting"
    return restart_allowed()


def spawn_watchdog(rec: Dict[str, Any], *, old_pid: int, offset: int, mode: str = "watch") -> int:
    wd = os.path.join(ROOT, "tools", "self_edit_watchdog.py")
    args = [python_exe(), wd, "--record", rec["id"], "--dir", lc_dir(), "--root", ROOT,
            "--url", health_url(), "--log", log_path(), "--log-offset", str(offset),
            "--old-pid", str(old_pid), "--mode", mode]
    flags = 0
    if os.name == "nt":
        flags = (getattr(subprocess, "DETACHED_PROCESS", 0x8) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200)
                 | getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000))
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    with open(os.path.join(lc_dir(), "records", f"{rec['id']}.watchdog.log"), "a", encoding="utf-8") as out:
        p = subprocess.Popen(args, cwd=ROOT, env=env, stdout=out, stderr=subprocess.STDOUT,
                             stdin=subprocess.DEVNULL, creationflags=flags, close_fds=True,
                             start_new_session=(os.name != "nt"))
    _log("INFO", f"watchdog pid {p.pid} started for {rec['id']} ({mode})")
    return p.pid


def request_restart(rec: Dict[str, Any], ctx: Dict[str, Callable]) -> Tuple[bool, str]:
    ok, why = restart_conditions(ctx)
    if not ok:
        return False, why
    lp = log_path()
    offset = os.path.getsize(lp) if os.path.exists(lp) else 0
    holder: Dict[str, Any] = {}

    def fn(r):
        if sw(SW_ROLLBACK):
            holder["pid"] = r["watchdog_pid"] = (ctx.get("spawn") or spawn_watchdog)(
                r, old_pid=os.getpid(), offset=offset)
        r["restart_requested_at"] = time.time()
        r["log_offset"] = offset
        event(r, "restarting", f"asking for my own restart to load it ({why})", outcome="restarting")
    rec = update_record(rec["id"], fn) or rec
    flush_and_save(rec)
    note_restart()
    posted, body = (ctx.get("post") or http_post)(health_url() + "/api/restart",
                                                  {"by": f"self-edit lifecycle {rec['id']}"})
    if not posted:
        update_record(rec["id"], lambda r: event(
            r, "accepted", f"restart request failed ({body[:160]}); trying again later", outcome="retry"))
        _log("ERROR", f"restart request for {rec['id']} failed: {body[:200]}")
        return False, body
    return True, "restart requested"


# ---------------------------------------------------------------- analysis (component 4)

def judge_prediction(p: Dict[str, Any], before: Optional[float], after: Optional[float],
                     tol: float) -> Tuple[str, str]:
    if before is None or after is None:
        return "not_confirmed", "not measurable in both windows"
    delta = after - before
    scale = max(abs(before), 1.0)
    want = p["direction"]
    if p.get("by"):
        need = (p["by"] / 100.0 * scale) if p.get("pct") else p["by"]
    else:
        need = tol * scale
    if want == "same":
        if abs(delta) <= max(need, tol * scale):
            return "confirmed", f"{before} -> {after} (held)"
        return "not_confirmed", f"{before} -> {after} (moved {delta:+.3f})"
    sign = 1 if want == "up" else -1
    if sign * delta >= need:
        return "confirmed", f"{before} -> {after} ({delta:+.3f}, wanted {want})"
    if -sign * delta >= tol * scale:
        return "regressed", f"{before} -> {after} ({delta:+.3f}, wanted {want})"
    return "not_confirmed", f"{before} -> {after} ({delta:+.3f}, wanted {want})"


def analyse(rec: Dict[str, Any], *, now: Optional[float] = None, lines: Optional[List[str]] = None,
            moments_provider: Optional[Callable] = None) -> Dict[str, Any]:
    """Measured before (baseline taken at --pre) vs measured after (since the healthy boot),
    judged against her prediction AND against the value guards."""
    now = now or time.time()
    tol = setting("ASTRA_LIFECYCLE_TOLERANCE", 0.10)
    t0 = float(rec.get("boot_ok_at") or rec.get("accepted_at") or now)
    preds = rec.get("prediction") or []
    metrics = sorted({p["metric"] for p in preds} | set(VALUE_GUARDS))
    after = measure(metrics, t0, now, lines=lines, moments_provider=moments_provider)
    if any(p["metric"] == "eval" for p in preds):
        after["rates"]["eval"] = (rec.get("post") or {}).get("post")
    before_r = (rec.get("baseline") or {}).get("rates") or {}
    per = []
    for p in preds:
        v, why = judge_prediction(p, before_r.get(p["metric"]), after["rates"].get(p["metric"]), tol)
        per.append({"metric": p["metric"], "direction": p["direction"], "verdict": v, "why": why})
    concerns = []
    for g, (value, bad_dir, meaning) in VALUE_GUARDS.items():
        b, a = before_r.get(g), after["rates"].get(g)
        if b is None or a is None:
            continue
        if bad_dir == "up" and a > b * (1 + tol) + 0.5:
            concerns.append(f"{value}: {meaning} ({g} {b}/h -> {a}/h)")
        if bad_dir == "down" and b > 0 and a < b * 0.5:
            concerns.append(f"{value}: {meaning} ({g} {b}/h -> {a}/h)")
    flags = ((rec.get("review") or {}).get("flags")) or []
    if any(x["verdict"] == "regressed" for x in per):
        verdict = "regressed"
    elif concerns:
        verdict = "values_concern"
    elif per and all(x["verdict"] == "confirmed" for x in per):
        verdict = "confirmed"
    else:
        verdict = "not_confirmed"
    traded = bool(concerns) and any(x["verdict"] == "confirmed" for x in per)
    summary = (f"{verdict}: " + ("; ".join(f"{x['metric']} {x['verdict']} ({x['why']})" for x in per)
                                 or f"no measurable prediction ({rec.get('unmeasurable') or 'none given'})")
               + (f" | VALUES: {'; '.join(concerns)}" if concerns else " | value guards held")
               + (" | the predicted number improved while a value guard got worse: a cleaner number "
                  "bought by trading a value" if traded else "")
               + (f" | review flags carried: {', '.join(sorted({f['value'] for f in flags}))}"
                  f" (my statement: {(rec.get('values_statement') or 'none')[:120]})" if flags else ""))
    return {"verdict": verdict, "per_prediction": per, "value_concerns": concerns, "traded": traded,
            "after": after, "summary": summary[:900]}


def run_analysis(rec: Dict[str, Any], **kw) -> Dict[str, Any]:
    res = analyse(rec, **kw)

    def fn(r):
        r["analysis"] = res
        r["analysed_at"] = time.time()
        event(r, "analysed", res["summary"], outcome=res["verdict"],
              numbers=[f"{k}={v}" for k, v in res["after"]["rates"].items()])
    rec = update_record(rec["id"], fn) or rec
    if res["verdict"] in ("regressed", "values_concern", "confirmed"):
        breaker_note(res["verdict"], rec, res["summary"])
    cur = load_record(rec["id"]) or rec
    flush_and_save(cur)
    success = {"confirmed": True, "regressed": False, "values_concern": False}.get(res["verdict"])
    _feed_self_model(cur, success, res["summary"], tag=res["verdict"])
    return res


def _feed_self_model(rec: Dict[str, Any], success: Optional[bool], summary: str,
                     tag: Optional[str] = None) -> None:
    """ASTRA_SELF_MODEL feedback hook: every lifecycle verdict is an outcome."""
    if os.environ.get("ASTRA_SELF_MODEL", "0") != "1":
        return
    try:
        import self_model as _sm  # noqa: PLC0415
        _sm.observe_outcome(ref=f"lc:{rec['id']}:{tag or rec.get('stage')}", at=time.time(), source="self_edit",
                            success=success, area=str(rec.get("target") or ""), summary=summary[:300])
    except Exception as exc:  # noqa: BLE001
        _log("ERROR", f"self-model feedback failed for {rec.get('id')}: {type(exc).__name__}: {exc}")


def feed_watchdog_verdict(rec: Dict[str, Any]) -> None:
    """Called by the tick for watchdog stages it has not yet passed on."""
    st = rec.get("stage")
    if st in ("rolled_back", "rolled_back_ok", "rollback_boot_failed", "rollback_refused"):
        _feed_self_model(rec, False, f"boot after the edit was unhealthy: {rec.get('boot_problem', '')}")
    elif st == "booted_ok":
        _feed_self_model(rec, None, "booted healthy after the edit (verdict waits for analysis)")


# ---------------------------------------------------------------- in-process tick + boot

_THREAD: Dict[str, Any] = {"t": None, "stop": False}


def on_boot(spawn: Optional[Callable] = None) -> None:
    """An accepted edit loaded by a restart I did not request gets a watchdog now
    (no old pid to wait for; the boot window starts now)."""
    if not sw(SW_ROLLBACK):
        return
    for rec in all_records():
        if rec.get("stage") != "accepted" or not rec.get("accepted_at"):
            continue
        lp = log_path()
        off = os.path.getsize(lp) if os.path.exists(lp) else 0

        def fn(r):
            r["restart_requested_at"] = time.time()
            r["log_offset"] = off
            r["watchdog_pid"] = (spawn or spawn_watchdog)(r, old_pid=0, offset=off)
            event(r, "restarting", "loaded by a restart I did not request; watching this boot",
                  outcome="restarting")
        r2 = update_record(rec["id"], fn)
        if r2:
            flush_and_save(r2)


def tick(ctx: Dict[str, Callable]) -> None:
    for rec in all_records():
        if any(not e.get("written") for e in rec.get("events") or []):
            flush_and_save(rec)
        st = rec.get("stage")
        if st in ("booted_ok", "rolled_back", "rolled_back_ok", "rollback_boot_failed",
                  "rollback_refused") and rec.get("fed_stage") != st:
            feed_watchdog_verdict(rec)
            update_record(rec["id"], lambda r, s=st: r.__setitem__("fed_stage", s))
        if st == "accepted" and sw(SW_RESTART):
            ok, why = request_restart(rec, ctx)
            if not ok and (load_record(rec["id"]) or {}).get("last_wait") != why:
                _log("INFO", f"restart for {rec['id']} waits: {why}")
                update_record(rec["id"], lambda r, w=why: r.__setitem__("last_wait", w))
            break  # at most one restart decision per tick (the self-model tick below still runs)
        if st == "booted_ok" and sw(SW_ANALYSIS):
            soak = setting("ASTRA_LIFECYCLE_SOAK_H", 6) * 3600
            if time.time() - float(rec.get("boot_ok_at") or 0) >= soak:
                run_analysis(rec)
        if st == "applied" and not os.path.exists(os.path.join(ROOT, "tools", ".self_mod_snapshot.json")):
            update_record(rec["id"], lambda r: event(
                r, "abandoned", "session closed without --post (rolled back or abandoned)", outcome="abandoned"))
    if os.environ.get("ASTRA_SELF_MODEL", "0") == "1":
        try:
            import self_model as _sm  # noqa: PLC0415
            _sm.tick()
        except Exception as exc:  # noqa: BLE001
            _log("ERROR", f"self-model tick failed: {type(exc).__name__}: {exc}")


def start_background(ctx: Dict[str, Callable], interval: float = 30.0) -> Optional[threading.Thread]:
    """Started from app.start_background_services only when a switch is on."""
    if not (enabled() or os.environ.get("ASTRA_SELF_MODEL", "0") == "1"):
        return None
    if _THREAD["t"] is not None and _THREAD["t"].is_alive():
        return _THREAD["t"]
    if enabled():
        try:
            on_boot()
        except Exception as exc:  # noqa: BLE001
            _log("ERROR", f"lifecycle on_boot failed: {type(exc).__name__}: {exc}")
        if sw(SW_CHECKED):
            report_boot_result()
        elif os.environ.get("ASTRA_LIFECYCLE_PROTECT_BOOT", "0") != "1":
            _log("WARN", "lifecycle on but app.py (the hook that starts it) is not protected: "
                         "set ASTRA_LIFECYCLE_PROTECT_BOOT=1 or ASTRA_LIFECYCLE_CHECKED_BOOT=1")

    def _loop():
        while not _THREAD["stop"]:
            try:
                if enabled():
                    tick(ctx)
                else:
                    import self_model as _sm  # noqa: PLC0415
                    _sm.tick()
            except Exception as exc:  # noqa: BLE001
                _log("ERROR", f"lifecycle tick failed: {type(exc).__name__}: {exc}")
            time.sleep(interval)
    t = threading.Thread(target=_loop, name="astra-self-edit-lifecycle", daemon=True)
    t.start()
    _THREAD["t"] = t
    _log("INFO", "self-edit lifecycle thread started; on: "
         + (", ".join(s for s in ALL_SWITCHES if sw(s)) or "self-model only"))
    return t


# ---------------------------------------------------------------- checked edits + boot gate (gap fix 2)
#
# ASTRA_LIFECYCLE_CHECKED_BOOT (default 0, needs the master). Store: <lifecycle dir>/checked/
# (data/self_edit_lifecycle/checked by default; on the pinned deny list through
# tools/si_deny.json boot_prefixes, so no self-edit route can write it):
#   <key>.json      {"rel", "versions": [{"sha256", "origin", "at", "mac"}, ...]} -- the last
#                   CHECKED_KEEP checked versions of rel, newest last
#   <key>.<sha12>.src  the bytes of each kept version (the revert source)
#   <key>.pending.json {"rel", "pending_sha", "base_sha", "at"} -- written just before an
#                   edit's bytes hit the disk, removed once they are marked checked
# Write order in apply_source_patch: smoke gate (in memory) -> before_write() (baseline
# + pending) -> file written -> note_applied() -> mark_checked() (only if the smoke gate
# passed on exactly these bytes). A crash anywhere before mark_checked leaves the file
# without a checked record, so enforce_checked_boot() -- run by app.py BEFORE any of my
# organs are imported -- puts the version the edit started from (the pending base, else
# the newest trusted version) back and logs it. A rollback (--post failure, watchdog)
# restores an older checked version, which stays valid. A version whose mac or kept
# bytes do not verify is never trusted; if nothing trustworthy remains to revert to,
# the load is refused (CheckedBootRefused).
# The mac key is the sha256 of tools/guard_pins.py (pinned, deny-listed). The key is
# readable, so the mac catches corruption and naive tampering; what stops the self-edit
# path from forging a record is the deny list (her PATCH/SELF_IMPROVE/FORGE routes cannot
# write under data/self_edit_lifecycle/). Code she runs with EXECUTE/EXPERIMENT is not a
# self-edit route and is not covered (see README).

class CheckedBootRefused(RuntimeError):
    """A self-edited file changed without a checked record and cannot be reverted."""


def checked_dir() -> str:
    d = os.path.join(lc_dir(), "checked")
    os.makedirs(d, exist_ok=True)
    return d


def _rel_key(rel: str) -> str:
    return hashlib.sha1(rel.replace("\\", "/").lower().encode("utf-8")).hexdigest()[:16]


def _checked_key(root: str) -> bytes:
    gp = os.path.join(root, "tools", "guard_pins.py")
    with open(gp, "rb") as fh:          # missing => raises => every record is untrusted (fail closed)
        return hashlib.sha256(b"astra-checked-boot|" + fh.read()).digest()


def _mac(root: str, rel: str, sha: str) -> str:
    import hmac as _hmac
    return _hmac.new(_checked_key(root), f"{rel}\n{sha}".encode("utf-8"), hashlib.sha256).hexdigest()


def _atomic_bytes(path: str, data: bytes) -> None:
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
    with open(tmp, "wb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)


def _ck_paths(rel: str) -> Dict[str, str]:
    k = _rel_key(rel)
    d = checked_dir()
    return {"rec": os.path.join(d, f"{k}.json"), "pending": os.path.join(d, f"{k}.pending.json"),
            "src": os.path.join(d, k + ".{}.src")}


def _ck_lock() -> FileLock:
    return FileLock(os.path.join(checked_dir(), "checked.lock"))


CHECKED_KEEP = 10      # trusted versions kept per file (newest last); git keeps the rest


def _read_store(rel: str) -> Optional[Dict[str, Any]]:
    p = _ck_paths(rel)["rec"]
    return _read_json(p, None) if os.path.exists(p) else None


def trusted_versions(root: str, rel: str) -> Tuple[List[str], List[str]]:
    """(trusted shas oldest..newest, problems). A version is trusted only when its mac
    verifies AND its kept bytes hash to it. Anything else is reported and ignored."""
    import hmac as _hmac
    rel = rel.replace("\\", "/")
    problems: List[str] = []
    try:
        store = _read_store(rel)
    except Exception as exc:  # noqa: BLE001  (reported; the caller fails closed)
        return [], [f"record unreadable ({type(exc).__name__}: {exc})"]
    if store is None:
        return [], ["no checked record"]
    if store.get("rel") != rel or not isinstance(store.get("versions"), list):
        return [], ["record malformed"]
    try:
        key_ok = bool(_checked_key(root))
    except OSError as exc:
        return [], [f"mac key unavailable (tools/guard_pins.py: {exc}); nothing trusted"]
    out: List[str] = []
    for v in store["versions"]:
        sha = str((v or {}).get("sha256") or "")
        if len(sha) != 64 or not key_ok:
            problems.append(f"malformed version {sha[:12]!r}")
            continue
        if not _hmac.compare_digest(str(v.get("mac") or ""), _mac(root, rel, sha)):
            problems.append(f"version {sha[:12]} mac does not verify (tampered or corrupt)")
            continue
        src = _ck_paths(rel)["src"].format(sha[:12])
        try:
            with open(src, "rb") as fh:
                if sha_bytes(fh.read()) != sha:
                    problems.append(f"version {sha[:12]} kept bytes do not match")
                    continue
        except OSError as exc:
            problems.append(f"version {sha[:12]} kept bytes missing ({exc})")
            continue
        if sha in out:
            out.remove(sha)
        out.append(sha)
    return out, problems


def _match_trusted(rel: str, data: Optional[bytes], trusted: List[str]) -> Optional[str]:
    """The trusted sha that data IS (exact), or the same text with only CRLF/LF line endings
    changed (her text-mode writes on Windows re-encode newlines when restoring a file)."""
    if data is None:
        return None
    sha = sha_bytes(data)
    if sha in trusted:
        return sha
    norm = data.replace(b"\r\n", b"\n")
    for t in reversed(trusted):
        try:
            with open(_ck_paths(rel)["src"].format(t[:12]), "rb") as fh:
                if fh.read().replace(b"\r\n", b"\n") == norm:
                    return t
        except OSError:
            continue
    return None


def _add_version(root: str, rel: str, data: bytes, origin: str) -> str:
    """Append data as the newest checked version of rel (bytes first, then the record)."""
    p = _ck_paths(rel)
    sha = sha_bytes(data)
    _atomic_bytes(p["src"].format(sha[:12]), data)
    store = _read_store(rel) or {"rel": rel, "versions": []}
    vers = [v for v in store.get("versions") or [] if isinstance(v, dict) and v.get("sha256") != sha]
    vers.append({"sha256": sha, "origin": origin, "at": time.time(), "mac": _mac(root, rel, sha)})
    dropped, vers = vers[:-CHECKED_KEEP], vers[-CHECKED_KEEP:]
    store = {"rel": rel, "versions": vers}
    _atomic_json(p["rec"], store)
    keep = {str(v.get("sha256"))[:12] for v in vers}
    for v in dropped:
        s12 = str(v.get("sha256") or "")[:12]
        old = p["src"].format(s12)
        if s12 and s12 not in keep and os.path.exists(old):
            os.unlink(old)
    return sha


ABSENT = "ABSENT"       # pending base of a NEW file (FORGE of a new instrument)


# ASTRA_LIFECYCLE_REPO_ONLY (Jasper 2026-10-19; default 0 = exactly the old behaviour). The checked
# store is for HER files. Test\test_tool_gate.py (run by her self-eval) writes astra_tools/mytool.py
# into mkdtemp folders through the artificer gate; _checked_rel made "../../Users/.../Temp/tmpX/..."
# and a baseline record landed in the live store each run (48 since 10-16). At boot the deleted temp
# file was "reverted": folder re-created in %TEMP%, ERROR logged. With the switch on:
#   - before_write / mark_checked never create or extend a record for a path that is absolute or
#     resolves outside the repo (one rate-limited log line instead);
#   - enforce_checked_boot skips existing records/pending markers for such paths: no restore, no
#     folder creation, no ERROR, never a refusal; one summary line with the count.
SW_REPO_ONLY = "ASTRA_LIFECYCLE_REPO_ONLY"
_OUTSIDE_NOTE_AT = [0.0]
_OUTSIDE_NOTE_EVERY = 600.0


def _repo_only() -> bool:
    return os.environ.get(SW_REPO_ONLY, "0").strip() == "1"


def _outside_repo(root: str, rel: str) -> bool:
    """True when rel is absolute or does not resolve inside root."""
    r = str(rel or "").replace("\\", "/")
    if not r or os.path.isabs(r) or r.startswith("/") or (len(r) > 1 and r[1] == ":"):
        return True
    norm = os.path.normpath(r).replace("\\", "/")
    if norm == ".." or norm.startswith("../"):
        return True
    base = os.path.normcase(os.path.abspath(root))
    full = os.path.normcase(os.path.abspath(os.path.join(root, *r.split("/"))))
    try:
        return os.path.commonpath([base, full]) != base
    except ValueError:              # another drive
        return True


def _skip_outside(root: str, rel: str, what: str) -> bool:
    """Switch on and rel outside the repo: say so (rate-limited) and tell the caller to skip."""
    if not _repo_only() or not _outside_repo(root, rel):
        return False
    now = time.time()
    if now - _OUTSIDE_NOTE_AT[0] >= _OUTSIDE_NOTE_EVERY:
        _OUTSIDE_NOTE_AT[0] = now
        _log("INFO", f"checked-boot: not recording {rel} ({what}): outside the repo "
                     f"({SW_REPO_ONLY}); further such notes muted for {int(_OUTSIDE_NOTE_EVERY)} s")
    return True


def before_write(root: str, rel: str, current: Optional[bytes], new_sha: str) -> None:
    """apply_source_patch, just before the bytes are written. The bytes on disk now must be a
    trusted checked version (for a file's first checked edit: the live baseline Jasper
    approved, recorded now). Raises when that does not hold or the store cannot be
    written; then nothing is written either."""
    if not sw(SW_CHECKED):
        return
    rel = rel.replace("\\", "/")
    if _skip_outside(root, rel, "before write"):   # ASTRA_LIFECYCLE_REPO_ONLY
        return
    with _ck_lock():
        if current is None:          # a new file: an unchecked crash leftover is removed at boot
            _atomic_json(_ck_paths(rel)["pending"], {"rel": rel, "pending_sha": new_sha,
                                                     "base_sha": ABSENT, "at": time.time()})
            return
        trusted, problems = trusted_versions(root, rel)
        cur_sha = sha_bytes(current)
        if not trusted and problems == ["no checked record"]:
            _add_version(root, rel, current, origin="baseline (live bytes before the first checked edit)")
            _log("INFO", f"checked-boot: baseline {rel} {cur_sha[:12]} recorded")
        elif _match_trusted(rel, current, trusted) is None:
            raise RuntimeError(f"checked-boot: {rel} on disk ({cur_sha[:12]}) is not a trusted checked "
                               f"version ({'; '.join(problems) or 'not in the record'}); refusing to "
                               f"build an edit on unchecked bytes")
        _atomic_json(_ck_paths(rel)["pending"], {"rel": rel, "pending_sha": new_sha,
                                                 "base_sha": _match_trusted(rel, current, trusted) or cur_sha,
                                                 "at": time.time()})


def mark_checked(root: str, rel: str, data: bytes, *, origin: str) -> str:
    """The written bytes passed the smoke gate: they become the newest checked version."""
    rel = rel.replace("\\", "/")
    if _skip_outside(root, rel, "mark checked"):   # ASTRA_LIFECYCLE_REPO_ONLY
        return sha_bytes(data)
    with _ck_lock():
        sha = _add_version(root, rel, data, origin=origin)
        pend = _ck_paths(rel)["pending"]
        if os.path.exists(pend):
            os.unlink(pend)
    _log("INFO", f"checked-boot: {rel} {sha[:12]} marked checked ({origin})")
    return sha


def checked_write(root: str, rel: str, new_text: str, *, via: str) -> Optional[str]:
    """For code writers outside apply_source_patch (dream_exec PROMOTE_VERB and the
    dream_prompts ACTIVE_VERBS section) while checked-boot is on: breaker, smoke gate
    (incl. hard known answers for a measuring tool), pending marker, atomic write, mark
    checked. None = written and checked; else the refusal (nothing written)."""
    rel = rel.replace("\\", "/")
    if rel in PROTECTED:
        return (f"BLOCKED: {rel} is part of the self-edit lifecycle itself (checked-boot, kept as it is); "   # audit A7
                f"a change to it goes through Jasper" if _hw().on('ASTRA_GUARD_TELLS_FIX')
                else f"BLOCKED: {rel} is part of the self-edit lifecycle itself; never self-editable")
    if breaker_tripped():
        return ("BLOCKED: " + breaker_pause_fact() if _hw().on('ASTRA_BREAKER_PAUSE')   # audit A5
                else f"BLOCKED: self-edit autonomy is paused (breaker): {breaker_state().get('reason')}")
    path = os.path.join(root, *rel.split("/"))
    with open(path, "rb") as fh:
        current = fh.read()
    sm = smoke_gate(root, rel, new_text, old_text=current.decode("utf-8", errors="replace"))
    if not sm["ok"]:
        breaker_note("smoke_failed", None, f"{via} {rel}: {sm['detail']}")
        return f"ERROR: smoke gate failed ({sm['stage']}) for {rel}: {sm['detail']}. Not written." + _fix_line(sm)   # audit A7
    data = new_text.encode("utf-8")
    try:
        before_write(root, rel, current, sha_bytes(data))
    except Exception as exc:  # noqa: BLE001
        return f"ERROR: {exc}. Not written."
    _atomic_bytes(path, data)
    mark_checked(root, rel, data, origin=f"smoke-gate ({via})")
    return None


def _boot_log(root: str, entry: Dict[str, Any]) -> None:
    """Durable record of every boot decision (her log may not be up yet)."""
    path = os.path.join(checked_dir(), "boot_log.jsonl")
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, default=str) + "\n")
        fh.flush()
        os.fsync(fh.fileno())


def enforce_checked_boot(root: Optional[str] = None) -> Dict[str, Any]:
    """Run BEFORE my organs are imported (app.py, top). For every file the checked store
    knows: on-disk bytes must equal its last checked version. Otherwise the checked bytes
    are put back (atomic) and the unchecked bytes are kept beside the record for Jasper.
    Returns {"ok": [...], "reverted": [...], "refused": [...]}; raises CheckedBootRefused
    when a changed file has no trustworthy checked version to go back to."""
    out: Dict[str, Any] = {"ok": [], "reverted": [], "refused": []}
    if not sw(SW_CHECKED):
        return out
    root = root or ROOT
    d = checked_dir()
    rels = set()
    for name in sorted(os.listdir(d)):
        if not name.endswith(".json"):
            continue
        kind = "pending marker" if name.endswith(".pending.json") else "record"
        try:
            r = str(_read_json(os.path.join(d, name), {}).get("rel") or "")
        except Exception as exc:  # noqa: BLE001
            out["refused"].append({"file": name, "why": f"{kind} unreadable ({type(exc).__name__}: {exc})"})
            continue
        if _rel_key(r) != name.split(".", 1)[0]:
            # a record renamed onto another file would silently stop guarding the real one
            out["refused"].append({"file": name, "why": f"{kind} names {r!r}, which is not the file it is stored for (tampered)"})
            continue
        rels.add(r)
    rels.discard("")
    outside = sorted(r for r in rels if _repo_only() and _outside_repo(root, r))  # ASTRA_LIFECYCLE_REPO_ONLY
    if outside:
        rels.difference_update(outside)
        out["skipped_outside"] = len(outside)
    with _ck_lock():
        for rel in sorted(rels):
            path = os.path.join(root, *rel.split("/"))
            disk = None
            if os.path.isfile(path):
                with open(path, "rb") as fh:
                    disk = fh.read()
            disk_sha = sha_bytes(disk) if disk is not None else None
            trusted, problems = trusted_versions(root, rel)
            pend_p = _ck_paths(rel)["pending"]
            pend = _read_json(pend_p, None) if os.path.exists(pend_p) else None
            if pend and pend.get("base_sha") == ABSENT and _match_trusted(rel, disk, trusted) is None:
                if disk is None:
                    os.unlink(pend_p)    # the new file never landed (or was removed): nothing to load
                    out["ok"].append(rel)
                    continue
                keep = os.path.join(d, f"{_rel_key(rel)}.unchecked.{disk_sha[:12]}.{int(time.time())}.bak")
                _atomic_bytes(keep, disk)
                os.unlink(path)
                os.unlink(pend_p)
                item = {"file": rel, "why": "new file written but never checked (crash between write and check)",
                        "unchecked_sha": disk_sha, "restored_sha": ABSENT, "unchecked_copy": keep}
                out["reverted"].append(item)
                _boot_log(root, dict(item, at=time.time(), action="removed"))
                continue
            if _match_trusted(rel, disk, trusted) is not None:
                if pend:
                    os.unlink(pend_p)    # the write never landed, or was rolled back: nothing unchecked
                if problems:
                    _boot_log(root, {"at": time.time(), "action": "ok_with_problems", "file": rel,
                                     "problems": problems})
                out["ok"].append(rel)
                continue
            # changed without a checked record: crash between write and check, or tampering
            if pend and pend.get("base_sha") in trusted:
                target = pend["base_sha"]
            else:
                target = trusted[-1] if trusted else None
            if target is None:
                why = "; ".join(problems) or "no trusted checked version"
                out["refused"].append({"file": rel, "why": why, "disk_sha": disk_sha})
                _boot_log(root, {"at": time.time(), "action": "refused", "file": rel, "why": why,
                                 "disk_sha": disk_sha})
                continue
            kind = ("crash between write and check" if pend and pend.get("pending_sha") == disk_sha
                    else "changed without a checked record")
            if problems:
                kind += f" ({'; '.join(problems)})"
            keep = None
            if disk is not None:
                keep = os.path.join(d, f"{_rel_key(rel)}.unchecked.{disk_sha[:12]}.{int(time.time())}.bak")
                _atomic_bytes(keep, disk)
            with open(_ck_paths(rel)["src"].format(target[:12]), "rb") as fh:
                good = fh.read()
            os.makedirs(os.path.dirname(path), exist_ok=True)
            _atomic_bytes(path, good)
            if pend:
                os.unlink(pend_p)
            item = {"file": rel, "why": kind, "unchecked_sha": disk_sha, "restored_sha": target,
                    "unchecked_copy": keep}
            out["reverted"].append(item)
            _boot_log(root, dict(item, at=time.time(), action="reverted"))
    for item in out["reverted"]:
        print(f"[LIFECYCLE] ERROR checked-boot: {item['file']} was {item['why']} "
              f"({str(item['unchecked_sha'])[:12]}); reverted to its last checked version "
              f"{item['restored_sha'][:12]} before load. Unchecked bytes kept at {item['unchecked_copy']}",
              file=sys.stderr, flush=True)
    if out.get("skipped_outside"):
        print(f"[LIFECYCLE] INFO checked-boot: {out['skipped_outside']} record(s) for paths outside the repo "
              f"skipped ({SW_REPO_ONLY}); not restored, nothing written", file=sys.stderr, flush=True)
    _BOOT_RESULT.update(out)
    if out["refused"]:
        _boot_log(root, {"at": time.time(), "action": "load_refused", "refused": out["refused"]})
        msg = "; ".join(f"{r['file']}: {r['why']}" for r in out["refused"])
        print(f"[LIFECYCLE] ERROR checked-boot: load REFUSED -- {msg}", file=sys.stderr, flush=True)
        raise CheckedBootRefused(msg)
    return out


_BOOT_RESULT: Dict[str, Any] = {}


def report_boot_result() -> None:
    """Once her logger is up (start_background): put the boot decision into her log."""
    for item in _BOOT_RESULT.get("reverted") or []:
        _log("ERROR", f"checked-boot: {item['file']} was {item['why']} ({str(item['unchecked_sha'])[:12]}); "
                      f"reverted to its last checked version {item['restored_sha'][:12]} before load")
    if _BOOT_RESULT.get("ok"):
        _log("INFO", f"checked-boot: {len(_BOOT_RESULT['ok'])} self-edited file(s) verified checked at boot")
    if _BOOT_RESULT.get("skipped_outside"):
        _log("INFO", f"checked-boot: {_BOOT_RESULT['skipped_outside']} record(s) for paths outside the repo "
                     f"skipped ({SW_REPO_ONLY})")


def boot_gate() -> None:
    """app.py, very first statements, only when ASTRA_SELF_EDIT_LIFECYCLE=1 and
    ASTRA_LIFECYCLE_CHECKED_BOOT=1. A refusal ends the process BEFORE anything loads, with
    exit code 0 so run_astra.bat treats it as a deliberate stop and does not loop on it.
    The check failing to run at all is a refusal too (fail closed), never a silent pass."""
    try:
        enforce_checked_boot()
        return
    except CheckedBootRefused as exc:
        why = f"unchecked self-edit(s) with nothing trusted to revert to: {exc}"
    except Exception as exc:  # noqa: BLE001  (fail closed, said out loud)
        why = f"the checked-boot check itself failed ({type(exc).__name__}: {exc})"
        try:
            _boot_log(ROOT, {"at": time.time(), "action": "load_refused", "why": why})
        except Exception as exc2:  # noqa: BLE001
            why += f"; boot_log not written either ({type(exc2).__name__}: {exc2})"
    print(f"[LIFECYCLE] ERROR checked-boot REFUSED TO LOAD: {why}. Nothing was imported. "
          f"Details: data/self_edit_lifecycle/checked/boot_log.jsonl. Jasper: inspect the file, "
          f"then restore it or record it with `python self_edit_lifecycle.py --mark-checked FILE`, "
          f"and relaunch.", file=sys.stderr, flush=True)
    raise SystemExit(0)


# ---------------------------------------------------------------- CLI (Jasper's controls)

def _confirm(word: str) -> bool:
    if not sys.stdin.isatty():
        print(f"refused: this needs a person at a terminal typing {word}")
        return False
    return input(f"Type {word} to confirm: ").strip() == word


def main(argv: Optional[List[str]] = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="ASTRA self-edit lifecycle (Jasper's controls)")
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--reset-breaker", metavar="REASON")
    ap.add_argument("--approve", metavar="KEY")
    ap.add_argument("--mark-checked", metavar="FILE",
                    help="record FILE's current bytes as checked (Jasper's own reviewed edit of a "
                         "self-edited file; otherwise checked-boot reverts it at the next boot)")
    ap.add_argument("--checked-status", action="store_true", help="what the next boot would do (read-only)")
    a = ap.parse_args(argv)
    if a.checked_status:
        d = checked_dir()
        files = sorted({str(_read_json(os.path.join(d, n), {}).get("rel") or "") for n in os.listdir(d)
                        if n.endswith(".json")} - {""})
        rows = []
        for rel in files:
            p = os.path.join(ROOT, *rel.split("/"))
            disk = open(p, "rb").read() if os.path.isfile(p) else None
            trusted, problems = trusted_versions(ROOT, rel)
            rows.append({"file": rel, "on_disk_checked": _match_trusted(rel, disk, trusted) is not None,
                         "trusted_versions": len(trusted), "problems": problems,
                         "pending": os.path.exists(_ck_paths(rel)["pending"])})
        print(json.dumps({"switch_on": sw(SW_CHECKED), "files": rows}, indent=2))
        return 0
    if a.mark_checked:
        rel = a.mark_checked.replace("\\", "/")
        p = os.path.join(ROOT, *rel.split("/"))
        if not os.path.isfile(p):
            print(f"no such file: {p}")
            return 2
        if not _confirm("CHECKED"):
            return 2
        with open(p, "rb") as fh:
            data = fh.read()
        with _ck_lock():
            sha = _add_version(ROOT, rel, data, origin="blessed by Jasper (CLI)")
            pend = _ck_paths(rel)["pending"]
            if os.path.exists(pend):
                os.unlink(pend)
        _boot_log(ROOT, {"at": time.time(), "action": "blessed", "file": rel, "sha": sha, "by": "Jasper (CLI)"})
        print(f"{rel} {sha[:12]} recorded as checked")
        return 0
    if a.reset_breaker:
        if not _confirm("RESET"):
            return 2
        print(json.dumps(reset_breaker("Jasper (CLI)", a.reset_breaker), indent=2, default=str))
        return 0
    if a.approve:
        if not _confirm("APPROVE"):
            return 2
        print("approved" if approve(a.approve, "Jasper (CLI)") else "no such pending review")
        return 0
    print(json.dumps({"switches": {s: sw(s) for s in ALL_SWITCHES}, "breaker": breaker_state(),
                      "restarts_in_window": len(restarts_in_window()),
                      "records": [{k: r.get(k) for k in ("id", "target", "stage")} for r in all_records()[-10:]]},
                     indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
