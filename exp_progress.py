"""exp_progress (Wren, staged 29 Oct 2026; Jasper approved step 2 in chat pt908u).

ASTRA_EXP_PROGRESS (default off; only exactly "1" turns it on): a daily counter of how her
experiments go. dream_exec calls observe(command, result) once per command after it has run.
It reads the command text and the reply text only. It never changes the reply, never blocks,
and never raises.

Files (under <tree>/data, or ASTRA_EXP_PROGRESS_DIR when set):
  exp_progress_today.json  today's counts plus, per experiment name, whether it has failed since
                           its last success (so "first try" and "fixed" can be told apart)
  exp_progress.jsonl       one row per finished day, appended when the first command of a new
                           day arrives; one log line "[EXP_PROGRESS] <day>: ..." is written then
"""
import json
import os
import re
import threading
import time

SW = "ASTRA_EXP_PROGRESS"
_LOCK = threading.Lock()
_MAX_NAMES = 2000

FIELDS = ("experiment_attempts", "first_try_success", "fix_worked", "repeat_success", "timeouts",
          "static_refusals", "signature_refusals", "crashes", "holds", "other_refusals",
          "record_experiment", "record_reasoning", "record_literature", "record_refused",
          "verify_uses", "verify_ok")

_EXC = re.compile(r"^\s*([A-Za-z_][\w.]*(?:Error|Exception|Exit|Interrupt|Warning))\b")
_TIMEOUT = re.compile(r"ERROR: RUN '[^']*' timed out at \d+(?:\.\d+)?s\. Process killed\.")
_STATIC = re.compile(r"^(?:ERROR: )?(?:My|This) EXPERIMENT has \d+ problems?\. Fix them together:")
_RECORDED = re.compile(r"^SUCCESS: recorded (experiment|reasoning|literature) evidence on ")

# exp_preflight_fix_pkg: ASTRA_EXP_PROGRESS_PREFLIGHT (only "1") -- an EXPERIMENT that preflight aborted
# (it never reached the executor) is counted too: once in preflight_aborts and once by what stopped it.
SW_PREFLIGHT = "ASTRA_EXP_PROGRESS_PREFLIGHT"
FIELDS_PREFLIGHT = ("preflight_aborts", "name_only_no_code")
_PF_HEAD = "ABORTED BY PREFLIGHT:"


def preflight_on() -> bool:
    return os.environ.get(SW_PREFLIGHT) == "1"


def on() -> bool:
    return os.environ.get(SW) == "1"


def _dir() -> str:
    d = os.environ.get("ASTRA_EXP_PROGRESS_DIR")
    return d or os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")


def verb_of(command) -> str:
    m = re.match(r"\s*\**\s*([A-Z_]+)\s*:", str(command or ""))
    return m.group(1) if m else ""


def exp_name(command) -> str:
    m = re.match(r"\s*\**\s*EXPERIMENT\s*:\s*([^|\n]*)", str(command or ""))
    return (m.group(1).split("@")[0].strip() if m else "")[:120]


def crash_type(result: str) -> str:
    text = str(result or "")
    run = text.split("RUN OUTPUT:", 1)[1] if "RUN OUTPUT:" in text else text
    run = run.split("DEBUG OUTPUT:", 1)[0]
    found = [m.group(1) for m in map(_EXC.match, run.splitlines()) if m]
    return found[-1].split(".")[-1] if found else "no exception line"


def classify(command, result) -> dict:
    """{"verb": ..., "name": ..., "outcome": ..., "crash": ...} from the command and its reply text."""
    verb = verb_of(command)
    text = str(result or "")
    head = text.lstrip()
    out = {"verb": verb, "name": "", "outcome": "", "crash": ""}
    if verb == "EXPERIMENT" and preflight_on() and head.startswith(_PF_HEAD):
        out["name"] = exp_name(command)
        out["preflight"] = True
        inner = head[len(_PF_HEAD):].lstrip()
        if _STATIC.match(inner):
            out["outcome"] = "static_refusal"
        elif "had a name but no code" in inner or "requires pipe-separated" in inner:
            out["outcome"] = "name_only"
        else:
            out["outcome"] = "other_refusal"
        return out
    if verb == "EXPERIMENT":
        out["name"] = exp_name(command)
        if head.startswith("SUCCESS"):
            out["outcome"] = "success"
        elif head.startswith("[SIGNATURE]"):
            out["outcome"] = "signature_refusal"
        elif _STATIC.match(head):
            out["outcome"] = "static_refusal"
        elif "failed (attempt" in head.split("\n", 1)[0]:
            if _TIMEOUT.search(text):
                out["outcome"] = "timeout"
            else:
                out["outcome"] = "crash"
                out["crash"] = crash_type(text)
        elif ("so it is NOT recorded as a result" in head.split("RUN OUTPUT:", 1)[0]
              or head.startswith("EXPERIMENT DOWNGRADED")):
            out["outcome"] = "hold"
        else:
            out["outcome"] = "other_refusal"
    elif verb == "RECORD":
        m = _RECORDED.match(head)
        out["outcome"] = ("record_" + m.group(1)) if m else "record_refused"
    elif verb == "VERIFY":
        out["outcome"] = "verify_ok" if head.startswith("SUCCESS: verified") else "verify_use"
    return out


def empty_counts() -> dict:
    c = {k: 0 for k in FIELDS}
    c["crash_types"] = {}
    return c


def add(counts: dict, names: dict, c: dict) -> None:
    """Fold one classify() result into counts; names holds {name: fails since its last success}."""
    o = c["outcome"]
    if c["verb"] == "EXPERIMENT":
        counts["experiment_attempts"] += 1
        n = c["name"] or "?"
        if o == "success":
            prev = names.get(n)
            if prev is None:
                counts["first_try_success"] += 1
            elif prev > 0:
                counts["fix_worked"] += 1
            else:
                counts["repeat_success"] += 1
            names[n] = 0
        else:
            names[n] = names.get(n, 0) + 1
            key = {"timeout": "timeouts", "static_refusal": "static_refusals",
                   "signature_refusal": "signature_refusals", "crash": "crashes", "hold": "holds",
                   "other_refusal": "other_refusals", "name_only": "name_only_no_code"}[o]
            counts[key] = counts.get(key, 0) + 1
            if c.get("preflight"):
                counts["preflight_aborts"] = counts.get("preflight_aborts", 0) + 1
            if o == "crash":
                counts["crash_types"][c["crash"]] = counts["crash_types"].get(c["crash"], 0) + 1
    elif c["verb"] == "RECORD":
        counts[o] += 1
    elif c["verb"] == "VERIFY":
        counts["verify_uses"] += 1
        if o == "verify_ok":
            counts["verify_ok"] += 1


def day_line(day: str, c: dict) -> str:
    crash = ", ".join(f"{k} {v}" for k, v in sorted(c.get("crash_types", {}).items(), key=lambda kv: (-kv[1], kv[0])))
    return (f"[EXP_PROGRESS] {day}: EXPERIMENT attempts {c['experiment_attempts']} "
            f"(succeeded first try {c['first_try_success']}, succeeded after a failed try {c['fix_worked']}, "
            f"succeeded again {c['repeat_success']}); timeouts {c['timeouts']}; static refusals "
            f"{c['static_refusals']}; signature refusals {c['signature_refusals']}; crashes {c['crashes']}"
            f"{' (' + crash + ')' if crash else ''}; held (no result / limitation) {c['holds']}; other refusals "
            f"{c['other_refusals']}. RECORD stored as experiment {c['record_experiment']}, reasoning "
            f"{c['record_reasoning']}, literature {c['record_literature']}; refused {c['record_refused']}. "
            f"VERIFY used {c['verify_uses']} (verified {c['verify_ok']})."
            + (f" Of the EXPERIMENT attempts, stopped by preflight {c['preflight_aborts']} (a name with no "
               f"code {c.get('name_only_no_code', 0)})." if "preflight_aborts" in c else ""))


def _load(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as fh:
            st = json.load(fh)
        if isinstance(st, dict) and isinstance(st.get("counts"), dict):
            return st
    except Exception:  # noqa: BLE001 -- a missing or unreadable state file starts a fresh day
        pass
    return {}


def _write_json(path: str, obj) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False)
    os.replace(tmp, path)


def observe(command, result, log=None, now=None) -> None:
    if not on():
        return
    try:
        c = classify(command, result)
        if not c["outcome"]:
            return
        day = time.strftime("%Y-%m-%d", time.localtime(now if now is not None else time.time()))
        d = _dir()
        with _LOCK:
            os.makedirs(d, exist_ok=True)
            sp = os.path.join(d, "exp_progress_today.json")
            st = _load(sp)
            names = st.get("names") if isinstance(st.get("names"), dict) else {}
            if st.get("day") and st["day"] != day:
                row = {"day": st["day"], **st["counts"], "source": "live"}
                with open(os.path.join(d, "exp_progress.jsonl"), "a", encoding="utf-8") as fh:
                    fh.write(json.dumps(row, ensure_ascii=False) + "\n")
                if log is not None:
                    log.info(day_line(st["day"], st["counts"]))
                st = {}
            counts = st.get("counts") or empty_counts()
            for k in FIELDS + (FIELDS_PREFLIGHT if preflight_on() else ()):
                counts.setdefault(k, 0)
            counts.setdefault("crash_types", {})
            add(counts, names, c)
            if len(names) > _MAX_NAMES:
                for k in list(names)[: len(names) - _MAX_NAMES]:
                    names.pop(k, None)
            _write_json(sp, {"day": day, "counts": counts, "names": names})
    except Exception as e:  # noqa: BLE001 -- counting must never touch her command
        if log is not None:
            log.warning(f"[EXP_PROGRESS] count skipped: {type(e).__name__}: {e}")


def observe_preflight(command, result, log=None, now=None) -> None:
    """exp_preflight_fix_pkg: dream.py calls this with an EXPERIMENT that preflight aborted. Never raises."""
    try:
        if not (on() and preflight_on()) or verb_of(command) != "EXPERIMENT":
            return
        if not str(result or "").lstrip().startswith(_PF_HEAD):
            return
    except Exception:  # noqa: BLE001
        return
    observe(command, result, log=log, now=now)
