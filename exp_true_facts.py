"""exp_true_facts -- plain facts after an experiment runs (Wren, round 19, staged 1 Nov 2026).

ASTRA_EXP_TRUE_FACTS: only "1" enables it. Off, nothing here is imported and every caller is byte-identical.

Why (measured 1 Nov 2026, astra.log + paper/experiments/*.progress.jsonl): 32 of her 48 runs were repeats of
verify_n_2048 / verify_n_4096 with the same printed line each time. The "[ALREADY MEASURED]" text that
novelty_reward builds for a repeat is only logged (HER_COMMAND_LANDS), so she never saw the count, the identical
line, that verify_n_8192 -- in her own CANDIDATE ACTIONS every turn -- had not run since 30 Oct, or why
record_experiment for C29 stays open.

after_run(command, result, workspace) appends, to a successful EXPERIMENT's reply only, lines that each start with
"[exp fact] " (a system marker for dream_prompts.split_measured_vs_system_output, so they are never read as her
measured output):
  * a repeat: how many passing runs of the same tool+params (same name, or same novelty signature) today, first and
    last time, whether every one printed the same line, and the line;
  * the EXPERIMENT names in this turn's CANDIDATE ACTIONS that have not run today, with their last run and line;
  * the roadmap step this run was recorded against and the verb that ticks it (from her_step);
  * the open record_experiment item: its claim, its run's printed line, and her newest RECORD on that claim if it was
    stored as reasoning / literature, with metric names the run did not print;
  * a run that printed no number: the words its script looked for in her text channels and how many rows hold them.
Facts only, third person, from her own files. Nothing is held, rerun, relabelled or scored: the reply object keeps its
type and receipt, and the command already ran as written before this is called.
"""
from __future__ import annotations

import datetime
import json
import os
import re
import time
from typing import Any, Dict, List, Optional, Tuple

SWITCH = "ASTRA_EXP_TRUE_FACTS"
TAG = "[exp fact] "
_EXP = re.compile(r"^\s*EXPERIMENT:\s*([A-Za-z0-9_.\-]+)\s*(?:\|\s*(.*))?$", re.S | re.I)
_CAND = {"t": 0.0, "names": []}


def on() -> bool:
    return os.environ.get(SWITCH) == "1"


# ------------------------------------------------------------------ candidates of this turn
def note_candidates(raw_response: str, now: Optional[float] = None) -> List[str]:
    """Keep the EXPERIMENT names in this turn's CANDIDATE ACTIONS (they are a note; they never run)."""
    m = re.search(r"CANDIDATE ACTIONS?\s*:?(.*?)(?:EXPECTED OUTCOME|FINAL COMMAND|$)",
                  str(raw_response or ""), re.I | re.S)
    names: List[str] = []
    for n in re.findall(r"EXPERIMENT:\s*([A-Za-z0-9_.\-]+)", m.group(1) if m else ""):
        if n not in names:
            names.append(n)
    _CAND["t"] = time.time() if now is None else now
    _CAND["names"] = names
    return names


def _candidates(now: float) -> List[str]:
    return list(_CAND["names"]) if now - _CAND["t"] <= 900 else []


# ------------------------------------------------------------------ her progress logs
def _exp_dir(ws: str) -> str:
    return os.path.join(ws, "paper", "experiments")


def _progress(ws: str, name: str) -> List[Dict[str, Any]]:
    base = name[4:] if name.startswith("exp_") else name
    out = []
    try:
        with open(os.path.join(_exp_dir(ws), base + ".progress.jsonl"), encoding="utf-8") as fh:
            for ln in fh:
                try:
                    d = json.loads(ln)
                except ValueError:
                    continue
                if isinstance(d, dict) and d.get("passed") and str(d.get("ts") or ""):
                    out.append(d)
    except OSError:
        pass
    return out


def _sig(command: str) -> str:
    try:
        import novelty_reward as _nv  # noqa: PLC0415
        return _nv.experiment_body_signature(command)
    except Exception:  # noqa: BLE001
        return ""


def _script_sig(ws: str, name: str) -> str:
    try:
        with open(os.path.join(_exp_dir(ws), "exp_" + name + ".py"), encoding="utf-8", errors="replace") as fh:
            return _sig("EXPERIMENT: " + name + " | " + fh.read())
    except OSError:
        return ""


def _same_names(ws: str, name: str, body: str, day: str) -> List[str]:
    """This name plus every experiment run today whose script has the same tool+params signature."""
    names = [name]
    sig = _script_sig(ws, name) or (_sig("EXPERIMENT: " + name + " | " + re.sub(r";\s*", "\n", body))
                                    if body.strip() else "")
    if not sig:
        return names
    try:
        files = os.listdir(_exp_dir(ws))
    except OSError:
        return names
    for f in sorted(files):
        if not f.endswith(".progress.jsonl"):
            continue
        n = f[: -len(".progress.jsonl")]
        if n in names:
            continue
        try:
            if datetime.datetime.fromtimestamp(os.path.getmtime(os.path.join(_exp_dir(ws), f))).strftime(
                    "%Y-%m-%d") != day:
                continue
        except OSError:
            continue
        if _script_sig(ws, n) == sig:
            names.append(n)
    return names


def _hm(ts: str) -> str:
    return str(ts)[11:16]


def _dhm(ts: str) -> str:
    try:
        return datetime.datetime.fromisoformat(str(ts)[:19]).strftime("%d %b %H:%M").lstrip("0")
    except ValueError:
        return str(ts)[:16]


def _line(out: Any) -> str:
    s = " ".join(str(out or "").split())
    return s if len(s) <= 160 else s[:160] + "..."


def repeat_lines(ws: str, name: str, body: str, now: Optional[float] = None,
                 candidates: Optional[List[str]] = None) -> List[str]:
    now = time.time() if now is None else now
    day = datetime.datetime.fromtimestamp(now).strftime("%Y-%m-%d")
    names = _same_names(ws, name, body, day)
    runs = []
    for n in names:
        runs += [(str(e["ts"]), n, _line(e.get("output"))) for e in _progress(ws, n)]
    runs = [r for r in runs if r[0][:19] <= datetime.datetime.fromtimestamp(now).strftime("%Y-%m-%dT%H:%M:%S")]
    runs.sort()
    today = [r for r in runs if r[0][:10] == day]
    before = [r for r in runs if r[0][:10] < day]
    out: List[str] = []
    if len(runs) >= 2 and today:
        who = name if len(names) == 1 else (name + " (same tool and params as " + ", ".join(names[1:]) + ")")
        lines = sorted({r[2] for r in today})
        out.append(TAG + f"{who}: {len(today)} passing run{'s' if len(today) != 1 else ''} today, "
                   + (f"{_hm(today[0][0])} to {_hm(today[-1][0])}" if len(today) > 1 else f"at {_hm(today[0][0])}")
                   + (f"; {len(before)} before today, first {_dhm(before[0][0])}" if before else "") + ".")
        if len(lines) == 1:
            out.append(TAG + f"Every run today printed the same line: {lines[0]}")
        else:
            out.append(TAG + f"Today's runs printed {len(lines)} different lines; the newest: {today[-1][2]}")
    for c in candidates if candidates is not None else _candidates(now):
        if c in names:
            continue
        cr = sorted((str(e["ts"]), _line(e.get("output"))) for e in _progress(ws, c))
        if any(t[:10] == day for t, _o in cr):
            continue
        if not out:
            continue   # only alongside a repeat; a first run gets no candidate list
        out.append(TAG + f"{c} is in this turn's CANDIDATE ACTIONS and has not run today; "
                   + (f"its last passing run was {_dhm(cr[-1][0])}: {cr[-1][1]}" if cr else "it has never run") + ".")
    return out


# ------------------------------------------------------------------ roadmap step and open item
def step_lines(ws: str) -> List[str]:
    try:
        import her_step  # noqa: PLC0415
        if not her_step.on():
            return []
        st = her_step.read(ws)
        cur = st.get("current")
        if not cur:
            return []
        verb = her_step.step_verb(cur["text"])
        if not verb or verb == "EXPERIMENT":
            return []
        out = [TAG + f"Roadmap Step {cur['n']} is open and its line starts with {verb}; an EXPERIMENT is recorded "
                     f"against it and does not tick it."]
        if not __import__("her_way").closes_on():
            out += [TAG + ln for ln in her_step.how_it_closes(st, cur)]
        return out
    except Exception:  # noqa: BLE001
        return []


def _ledger(ws: str) -> Dict[str, Any]:
    for p in (os.path.join(ws, "continuity", "ledger.json"),):
        try:
            with open(p, encoding="utf-8") as fh:
                d = json.load(fh)
            if isinstance(d, dict):
                return d
        except (OSError, ValueError):
            pass
    return {}


def _claims(ws: str) -> List[Dict[str, Any]]:
    try:
        with open(os.path.join(ws, "paper", "claims.json"), encoding="utf-8") as fh:
            d = json.load(fh)
    except (OSError, ValueError):
        return []
    d = d.get("claims", d) if isinstance(d, dict) else d
    return [c for c in d if isinstance(c, dict)] if isinstance(d, list) else []


_METRIC = re.compile(r"(?<![\w.])([A-Za-z_][\w.]*)\s*=\s*-?\d")


def record_lines(ws: str) -> List[str]:
    ob = _ledger(ws).get("active_obligation")
    if not isinstance(ob, dict) or str(ob.get("mode")) != "record_experiment":
        return []
    cid = str(ob.get("claim_id") or "").strip().upper()
    hint = str(ob.get("result_hint") or "").split(" ; ")[0].strip()
    printed = []
    for k in _METRIC.findall(hint):
        if k not in printed:
            printed.append(k)
    out = [TAG + f"Open on her record: record_experiment" + (f" for claim {cid}" if cid else "")
           + (f", run {ob.get('experiment')}" if ob.get("experiment") else "")
           + (f", which printed: {_line(hint)}" if hint else "") + "."]
    claim = next((c for c in _claims(ws) if str(c.get("id") or "").upper() == cid), None)
    ev = [e for e in (claim or {}).get("evidence") or [] if isinstance(e, dict)]
    if ev:
        last = max(ev, key=lambda e: float(e.get("ts") or 0))
        kind = str(last.get("kind") or "")
        if kind in ("reasoning", "literature") and str(last.get("source") or "") == "self":
            when = datetime.datetime.fromtimestamp(float(last.get("ts") or 0)).strftime("%d %b %H:%M").lstrip("0")
            named = [k for k in _METRIC.findall(str(last.get("ref") or "")) if k not in printed]
            out.append(TAG + f"Her newest RECORD on {cid} ({when}) was stored as {kind}, not experiment: "
                       f"{_line(last.get('ref'))}"
                       + (f". It names {', '.join(named)}; that run printed {', '.join(printed)}" if named and printed
                          else "") + ".")
    if not __import__("her_way").closes_on():
        out.append(TAG + "record_experiment closes on a RECORD on its claim whose reply starts \"SUCCESS: recorded\", "
                         "unless its third field is reasoning or literature; an experiment RECORD's metric names "
                         "are checked against the names the run printed.")
    return out


# ------------------------------------------------------------------ a run that printed no number
_TEXT_LOOK = re.compile(r"""['"]([A-Za-z][A-Za-z \-]{1,40})['"]\s+(?:not\s+)?in\s+(?=([^\n]{0,80}))""")
_CHAN_REF = re.compile(r"""(?:\[\s*|\.get\(\s*|says\(\s*|condition\s*=\s*)['"]([A-Za-z_]\w*)['"]""")
_PHRASE_KW = re.compile(r"""phrase\s*=\s*['"]([^'"]{1,40})['"]""")


def _stdout_of(result: Any) -> str:
    r = getattr(result, "execution_receipt", None)
    if isinstance(r, dict) and isinstance(r.get("stdout"), str):
        return r["stdout"]
    s = str(result or "")
    return s.split("STDOUT:", 1)[1] if "STDOUT:" in s else ""


def no_number_lines(ws: str, name: str, body: str, result: Any, rows: Optional[List[Dict[str, Any]]] = None
                    ) -> List[str]:
    stdout = _stdout_of(result)
    if not stdout.strip() or re.search(r"\d", stdout):
        return []
    code = body
    if not code.strip() or "\n" not in code:
        try:
            with open(os.path.join(_exp_dir(ws), "exp_" + name + ".py"), encoding="utf-8", errors="replace") as fh:
                code = fh.read()
        except OSError:
            pass
    if "body" not in code:
        return [TAG + "This run printed no number."]
    from astra_tools import body as _b  # noqa: PLC0415
    rs = rows if rows is not None else _b.rows()
    cat = _b.channels(rs)["categorical"] if rs else []
    chans = [c for c in _CHAN_REF.findall(code) if c in cat]
    phrases = []
    for ph, rest in _TEXT_LOOK.findall(code):
        if not re.match(r"\s*[\w.]*(?:\[|\.get\(|\.lower\(|lower_)", rest) and "want" not in rest[:30]:
            continue   # 'x' in r -- a key test, not a phrase search
        if ph not in phrases:
            phrases.append(ph)
    for ph in _PHRASE_KW.findall(code):
        if ph not in phrases:
            phrases.append(ph)
    out = [TAG + "This run printed no number."]
    if not chans or not phrases:
        return out
    bits = []
    for c in dict.fromkeys(chans):
        got = _b.says(c, src=rs)
        for ph in phrases:
            h = sum(k for v, k in got["counts"].items() if ph.lower() in v.lower())
            bits.append(f"'{ph}' in {c}: {h} of {got['n']} rows")
    out.append(TAG + "Words its script looked for: " + "; ".join(bits[:8]) + ".")
    for c in dict.fromkeys(chans):
        got = _b.says(c, src=rs)
        if len(got["counts"]) <= 12:
            out.append(TAG + f"{c} holds these values: " + ", ".join(f"'{v}' {k}" for v, k in got["counts"].items())
                       + ".")
    return out


# ------------------------------------------------------------------ the hook
def _ok(result: Any) -> bool:
    s = str(result or "").lstrip().upper()
    return bool(s) and not s.startswith(("ERROR", "CRITICAL", "ABORTED", "EXPERIMENT DOWNGRADED", "NOTE"))


def facts_for(command: str, result: Any, ws: str, now: Optional[float] = None,
              candidates: Optional[List[str]] = None, rows=None) -> List[str]:
    m = _EXP.match(str(command or ""))
    if not m or not _ok(result):
        return []
    name, body = m.group(1), m.group(2) or ""
    lines = repeat_lines(ws, name, body, now=now, candidates=candidates)
    if lines:
        lines += step_lines(ws) + record_lines(ws)
    try:
        lines += no_number_lines(ws, name, body, result, rows=rows)
    except Exception:  # noqa: BLE001
        pass
    return lines


def with_facts(result: Any, lines: List[str]) -> Any:
    """The reply with the lines appended; same str subclass and attributes (receipt) as before."""
    if not lines:
        return result
    text = str(result) + "\n" + "\n".join(lines)
    cls = type(result)
    try:
        new = str.__new__(cls, text) if issubclass(cls, str) and cls is not str else text
        if new is not text:
            new.__dict__.update(getattr(result, "__dict__", {}))
        return new
    except Exception:  # noqa: BLE001
        return text


def after_run(command: str, result: Any, workspace: str, log: Any = None) -> Any:
    if not on() or not workspace:
        return result
    lines = facts_for(command, result, workspace)
    if lines and log is not None:
        log.info(f"[EXP_TRUE_FACTS] {len(lines)} plain fact line(s) after {str(command)[:60]!r}")
    return with_facts(result, lines)
