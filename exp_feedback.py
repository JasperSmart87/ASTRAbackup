"""Plain facts after a failed experiment or a RECORD (Wren, staged 29 Oct 2026).

Four switches. Each is on only when set to exactly "1"; any other value (or none) leaves the
calling code byte-identical to before.

  ASTRA_CURIO_FIX_REAL_ERROR  the one curiosity fix is given the real error line (not a RESULT_REF);
                              [SIGNATURE] counts as a failure that gets its fix; the static batch
                              refusal is worded neutrally and its issue text is logged.
  ASTRA_RECORD_READBACK       after each RECORD, a fact line on how it was read.
  ASTRA_SHAPE_FACTS           after a TypeError on None, an AttributeError on str or a KeyError, the
                              line of astra_tools.body.computation_help() about what that function returns.
  ASTRA_NO_RERUN_ON_TIMEOUT   after a clean runner timeout, DEBUG does not run the same script again;
                              the fact of the timeout and the existing timeout_simplify_hint are given.

Nothing here blocks, delays, relabels or shrinks a command. Evidence scoring and confidence are untouched.
"""
from __future__ import annotations

import difflib
import json
import os
import re

SW_REAL_ERROR = "ASTRA_CURIO_FIX_REAL_ERROR"
SW_READBACK = "ASTRA_RECORD_READBACK"
SW_SHAPE = "ASTRA_SHAPE_FACTS"
SW_NO_RERUN = "ASTRA_NO_RERUN_ON_TIMEOUT"


def on(name: str) -> bool:
    """Exactly "1" turns a switch on."""
    return os.environ.get(name) == "1"


# ------------------------------------------------------------------ the real error line
_EXC = re.compile(r"^(?:[A-Za-z_][\w.]*\.)?[A-Z]\w*(?:Error|Exception|Warning|Interrupt|Exit)\b(?::|$)")
_TIMEOUT = re.compile(r"^(?:ERROR: RUN '[^'\r\n]+' timed out at \d+s\. Process killed\."
                      r"|TEST timed out at \d+s\.|ERROR: [^\r\n]+? timed out \(\d+s limit\)\.)")
_SKIP = re.compile(r"^(RESULT_REF:|RUN_ID:|RUN OUTPUT:|DEBUG OUTPUT:|STDERR:|STDOUT:|Traceback \(most recent|"
                   r"File \"|\[DOWNGRADES\]|=== RUN |\^+$|~+$)")
_NUMBERED = re.compile(r"^\s{0,4}(\d+)\.\s+(\S.*)$")
_HOLD = re.compile(r"(?:ERROR: EXPERIMENT '[^']*' .*, so it is NOT recorded as a result"
                   r"|EXPERIMENT DOWNGRADED: '[^']*' .* and was recorded as a Limitation, not a result\.)", re.S)
_STATIC_HEAD = re.compile(r"^(?:ERROR:\s*)?(?:My|This) EXPERIMENT has \d+ problems?\. Fix them together:")


def _cut_tail(text: str) -> str:
    """Drop my own diagnosis / measured facts: they are commentary, not the error."""
    for mark in ("\nMY DIAGNOSIS:", "\nMEASURED FACTS"):
        i = text.find(mark)
        if i >= 0:
            text = text[:i]
    return text


def real_error_line(raw: str) -> str:
    """The one line that names what went wrong in an EXPERIMENT reply ('' if none).

    Order: [SIGNATURE] line(s) > the runner's timeout line > the Python exception line (RUN OUTPUT before
    DEBUG OUTPUT) > the numbered static issues > the hold / failure header ("ERROR: ...") > the first
    non-bookkeeping line. RESULT_REF / RUN_ID / headers / stack frames are never chosen.
    """
    text = _cut_tail(str(raw or ""))
    lines = [x.strip() for x in text.splitlines() if x.strip()]
    if not lines:
        return ""
    head = " ".join(text.split("RUN OUTPUT:", 1)[0].split())
    if _HOLD.match(head):
        return head[:600]
    sig = [ln for ln in lines if ln.startswith("[SIGNATURE]")]
    if sig:
        return " ".join(sig)
    for ln in lines:
        if _TIMEOUT.match(ln):
            return ln
    run_part = text.split("DEBUG OUTPUT:", 1)[0]
    for part in (run_part, text):
        exc = [x.strip() for x in part.splitlines() if _EXC.match(x.strip())]
        if exc:
            return exc[-1]
    if any(_STATIC_HEAD.match(ln) for ln in lines):
        issues = []
        for x in text.splitlines():
            m = _NUMBERED.match(x)
            if m and not x.startswith("      "):
                issues.append(m.group(1) + ". " + m.group(2).strip())
            elif issues and not _NUMBERED.match(x):
                break
        if issues:
            return " ".join(issues)
    first = lines[0]
    if first.upper().startswith(("ERROR", "EXPERIMENT DOWNGRADED")) and not _STATIC_HEAD.match(first):
        return first
    for ln in lines:
        if not _SKIP.match(ln):
            return ln
    return ""


def is_signature_refusal(raw: str) -> bool:
    return str(raw or "").lstrip().startswith("[SIGNATURE]")


# ------------------------------------------------------------------ neutral static batch wording
_NEUTRAL = (
    ("My EXPERIMENT has ", "This EXPERIMENT has "),
    ("For questions about my own body, astra_tools.body reads my record in the shape",
     "For body questions, astra_tools.body reads the body record in the shape"),
    ("For questions about my own paintings, astra_tools.brush_data reads my strokes",
     "For painting questions, astra_tools.brush_data reads the strokes"),
    ("My real astra_tools functions and their exact parameters:",
     "The real astra_tools functions and their exact parameters:"),
)


def neutral_batch_lines(lines):
    out = []
    for ln in lines:
        for old, new in _NEUTRAL:
            if ln.startswith(old):
                ln = new + ln[len(old):]
        out.append(ln)
    return out


def static_issue_log(issues) -> str:
    return "[DREAM] EXPERIMENT static issues: " + " | ".join(
        f"{i}. {' '.join(str(s).split())[:240]}" for i, s in enumerate(issues, 1))


# ------------------------------------------------------------------ no re-run after a clean timeout
_CODER_TIMEOUT = re.compile(r"^ERROR: RUN '([^'\r\n]+)' timed out at (\d+)s\. Process killed\.$")


def clean_timeout(run_res) -> tuple:
    """(target, seconds) when the run reply is exactly the runner's own timeout line, else ()."""
    m = _CODER_TIMEOUT.match(str(run_res or "").strip())
    return (m.group(1), int(m.group(2))) if m else ()


def timeout_fact(run_res, fname: str) -> str:
    """The DEBUG text used instead of re-running the same script after a clean timeout ('' otherwise)."""
    hit = clean_timeout(run_res)
    if not hit:
        return ""
    target, secs = hit
    try:
        from behavior_guards import timeout_simplify_hint  # noqa: PLC0415
        hint = timeout_simplify_hint(fname)
    except Exception:  # noqa: BLE001
        hint = ""
    return (f"DEBUG '{target}': not re-run. RUN FACT: it ran {secs} s, no output at kill "
            f"(the runner stopped it at the {secs} s limit and keeps no partial output).{hint}")


# ------------------------------------------------------------------ shape facts from computation_help
_FRAME = re.compile(r'File "([^"]+)", line (\d+), in ')
_CALL = re.compile(r"\bbody\.([A-Za-z_]\w*)\s*\(")
_ASSIGN = re.compile(r"^\s*(?:for\s+)?([A-Za-z_][\w\s,()]*?)\s*(?:=|\bin\b)\s*(?:list\()?\s*body\.([A-Za-z_]\w*)\s*\(", re.M)
_ROWFIELD = re.compile(r"\[\s*['\"]\w+['\"]\s*\]|\.get\(\s*['\"]\w+['\"]")


def _shape_kind(err: str) -> str:
    if err.startswith("TypeError") and "NoneType" in err:
        return "TypeError on None"
    if err.startswith("AttributeError") and "'str' object has no attribute" in err:
        return "AttributeError on str"
    if err.startswith("KeyError"):
        return "KeyError"
    return ""


def _offending(run_text: str, code: str):
    """(line number, source line) of the deepest frame in her own script."""
    lines = run_text.splitlines()
    hit = None
    for i, ln in enumerate(lines):
        m = _FRAME.search(ln)
        if m and (os.path.basename(m.group(1)).startswith("exp_") or m.group(1) == "<string>"
                  or "paper" in m.group(1).replace("\\", "/").split("/")):
            src = lines[i + 1].strip() if i + 1 < len(lines) and not _FRAME.search(lines[i + 1]) else ""
            hit = (int(m.group(2)), src)
    if hit and not hit[1] and code:
        cl = code.splitlines()
        if 0 < hit[0] <= len(cl):
            hit = (hit[0], cl[hit[0] - 1].strip())
    return hit


def _help_lines():
    try:
        from astra_tools.body import computation_help  # noqa: PLC0415
        return computation_help().splitlines()
    except Exception:  # noqa: BLE001
        return []


def _lines_for(fn: str, helps) -> list:
    out = []
    for i, ln in enumerate(helps):
        if f"body.{fn}(" in ln and "=" in ln.split(f"body.{fn}(", 1)[0]:
            out.append(ln)
            if i + 1 < len(helps) and helps[i + 1].startswith("print(") and "#" in helps[i + 1]:
                out.append(helps[i + 1])
            elif i + 1 < len(helps) and helps[i + 1].startswith("print(stats["):
                out.append(helps[i + 1])
            break
    if fn == "rows":
        out += [ln for ln in helps if ln.startswith("Use rows() for list/dict fields")
                or ln.startswith("not empty events.")]
    if fn == "conditional_summary":
        out += [ln for ln in helps if ln.startswith("Only use summary's mean")]
    return out


def shape_fact(code: str, run_text: str) -> str:
    """'\\nSHAPE FACT ...' for the three error kinds, from computation_help lines; '' otherwise."""
    text = str(run_text or "")
    err = real_error_line(text)
    kind = _shape_kind(err)
    if not kind:
        return ""
    code = str(code or "")
    off = _offending(text, code)
    src = off[1] if off else ""
    fns = []
    for fn in _CALL.findall(src):
        if fn not in fns:
            fns.append(fn)
    if not fns:
        for names, fn in _ASSIGN.findall(code):
            for v in re.findall(r"[A-Za-z_]\w*", names):
                if v not in ("for", "in", "list") and re.search(r"(?<![\w.])" + re.escape(v) + r"(?![\w])", src):
                    if fn not in fns:
                        fns.append(fn)
    if not fns and "body.rows(" in code and _ROWFIELD.search(src):
        fns.append("rows")
    helps = _help_lines()
    picked = []
    for fn in fns:
        for ln in _lines_for(fn, helps):
            if ln not in picked:
                picked.append(ln)
    if not picked:
        return ""
    where = f" at line {off[0]}" if off else ""
    named = ", ".join(f"body.{f}()" for f in fns)
    return (f"\nSHAPE FACT ({kind}{where}, values from {named}): what astra_tools.body.computation_help() "
            f"says it returns:\n" + "\n".join("  " + ln for ln in picked))


# ------------------------------------------------------------------ RECORD read-back
_UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
_HEXISH = re.compile(r"[0-9a-fA-F]{8}(?:-?[0-9a-fA-F]{1,12}){0,4}")
_KINDS = ("experiment", "reasoning", "literature")
_STORED = re.compile(r"SUCCESS: recorded (\w+) evidence on (\S+)")


def _fields(payload: str) -> list:
    try:
        from experiment_receipts import _record_fields  # noqa: PLC0415
        return list(_record_fields(payload))
    except Exception:  # noqa: BLE001
        out, cur, i = [], [], 0
        while i < len(payload):
            c = payload[i]
            if c == "\\" and i + 1 < len(payload) and payload[i + 1] in "\\|":
                i += 1
                cur.append(payload[i])
            elif c == "|":
                out.append("".join(cur))
                cur = []
            else:
                cur.append(c)
            i += 1
        out.append("".join(cur))
        return out


def _clip(s: str, n: int = 70) -> str:
    s = " ".join(str(s).split())
    return s if len(s) <= n else s[:n] + "..."


def _load_run(path: str):
    try:
        with open(path, encoding="utf-8") as fh:
            d = json.load(fh)
    except (OSError, ValueError):
        return None
    if isinstance(d, dict) and isinstance(d.get("execution_receipt"), dict) and d["execution_receipt"].get("run_id"):
        return d
    return None


def _names(receipt: dict) -> str:
    try:
        import her_way  # noqa: PLC0415
        names = her_way.printed_names(receipt)
    except Exception:  # noqa: BLE001
        names = list((receipt.get("measurements") or {}).keys())
    return ", ".join(names[:12]) + (f" (+{len(names) - 12} more)" if len(names) > 12 else "") if names else "(no metric names)"


def _describe(d: dict) -> str:
    r = d["execution_receipt"]
    rid = str(r.get("run_id"))
    nm = str(d.get("name") or "").strip()
    st = str(d.get("status") or "")
    return (f"run {rid}" + (f" ({nm})" if nm else "") + ("" if st == "success" else f", status {st}")
            + f", which printed: {_names(r)}")


def _run_ids(runs_dir: str) -> list:
    try:
        return sorted(f[:-5] for f in os.listdir(runs_dir) if f.endswith(".json"))
    except OSError:
        return []


def _close_match(typed: str, ids: list) -> list:
    t = typed.lower().replace("-", "")
    if len(t) < 8:
        return []
    pre = [i for i in ids if i.lower().replace("-", "").startswith(t[:8])]
    if pre:
        if len(pre) > 1:
            scored = sorted(pre, key=lambda i: difflib.SequenceMatcher(None, t, i.lower().replace("-", "")).ratio(),
                            reverse=True)
            a = difflib.SequenceMatcher(None, t, scored[0].lower().replace("-", "")).ratio()
            b = difflib.SequenceMatcher(None, t, scored[1].lower().replace("-", "")).ratio()
            return [scored[0]] if a - b >= 0.15 else pre
        return pre
    return [i for i in ids if difflib.SequenceMatcher(None, t, i.lower().replace("-", "")).ratio() >= 0.9]


def _ref_fact(label: str, ref: str, artifacts: str) -> str:
    """What one reference field points to."""
    ref = ref.strip().strip("`'\"").strip()
    if not ref:
        return ""
    runs_dir = os.path.join(artifacts, "runs")
    ws = os.path.dirname(os.path.dirname(artifacts))   # .../astra_workspace (artifacts = <ws>/paper/artifacts)
    m = _UUID.search(ref)
    if m and os.path.isfile(os.path.join(runs_dir, m.group().lower() + ".json")):
        d = _load_run(os.path.join(runs_dir, m.group().lower() + ".json"))
        if d:
            return f"{label} '{_clip(ref)}' points to {_describe(d)}."
    if ref.lower().endswith(".json") and not m:
        rel = ref.replace("\\", "/")
        for base in (ws, os.path.dirname(artifacts), artifacts):
            p = os.path.join(base, *rel.split("/"))
            if os.path.isfile(p):
                d = _load_run(p)
                if d:
                    return f"{label} '{_clip(ref)}' points to {_describe(d)}."
                return f"{label} '{_clip(ref)}' is a file but holds no sealed run."
    hx = m.group() if m else None
    if not hx:
        for tok in re.findall(r"[0-9a-fA-F-]{8,}", ref):
            if _HEXISH.fullmatch(tok) and re.search(r"\d", tok):
                hx = tok
                break
    if hx:
        ids = _run_ids(runs_dir)
        near = _close_match(hx, ids)
        if len(near) == 1:
            d = _load_run(os.path.join(runs_dir, near[0] + ".json"))
            if d:
                return (f"{label} '{_clip(ref)}' is not a run on file; the one close match is "
                        f"{_describe(d)}.")
        if len(near) > 1:
            return f"{label} '{_clip(ref)}' is not a run on file; {len(near)} runs are close to it."
        return f"{label} '{_clip(ref)}' is not a run on file and no run id is close to it."
    if re.fullmatch(r"[A-Za-z0-9][\w.-]{0,79}", ref) and os.path.isdir(runs_dir):
        named = []
        for rid in _run_ids(runs_dir):
            d = _load_run(os.path.join(runs_dir, rid + ".json"))
            if d and str(d.get("name") or "").strip().lower() == ref.lower():
                named.append((float(d["execution_receipt"].get("completed_at") or 0), d))
        if named:
            named.sort(key=lambda x: x[0], reverse=True)
            return (f"{label} '{_clip(ref)}' is the name of {len(named)} sealed run(s); the newest is "
                    f"{_describe(named[0][1])}.")
    return ""


def record_readback(payload: str, result, artifacts: str) -> str:
    """'\\nRECORD READ-BACK: ...' -- how this RECORD was read. Facts only; '' when nothing can be said."""
    payload = str(payload or "")
    fields = _fields(payload)
    if len(fields) < 2:
        return ""
    res = str(result or "")
    stored = _STORED.search(res)
    lines = []
    cid = fields[0].strip()
    n = len(fields)
    last = fields[-1].strip()
    lead = re.match(r"\s*(experiment|reasoning|literature)\b[\s:=,>-]*(.*)", fields[-1], re.I | re.S)
    refs = []
    if n >= 3 and last.lower() in _KINDS:
        how = f"field {n} says {last.lower()}"
    elif n >= 4 and fields[-2].strip().lower() in _KINDS:
        how = f"field {n - 1} says {fields[-2].strip().lower()}; field {n} is the run reference"
        refs.append((f"Field {n}", fields[-1]))
    elif n >= 3 and lead:
        rest = lead.group(2).strip()
        how = f"field {n} starts with {lead.group(1).lower()}" + (f", followed by '{_clip(rest, 60)}'" if rest else "")
        if rest and lead.group(1).lower() == "experiment":
            refs.append((f"The text after experiment in field {n}", rest))
    else:
        how = (f"no field is exactly experiment, reasoning or literature (the last field is '{_clip(last, 90)}'), "
               f"so the kind fell back to reasoning")
        if n >= 3:
            for k in range(2, n):
                f = fields[k].strip()
                if f and (re.search(r"\.json$|\.py$", f) or _UUID.search(f) or re.fullmatch(r"[\w.-]{3,80}", f)):
                    refs.append((f"Field {k + 1} (not used as a reference, since no kind was read)", f))
    lines.append(f"Claim {cid}; {how}.")
    if stored:
        lines.append(f"Stored as {stored.group(1)} evidence on {stored.group(2)}.")
    elif res.lstrip().upper().startswith(("ERROR", "BLOCKED", "REFUSED")):
        lines.append("Nothing was stored.")
    for label, ref in refs[:2]:
        fact = _ref_fact(label, ref, artifacts)
        if fact:
            lines.append(fact)
    return "\nRECORD READ-BACK: " + " ".join(lines)


def command_verb(command: str) -> str:
    verb = str(command or "").strip().partition(":")[0]
    if "\n" in verb:
        verb = verb.rsplit("\n", 1)[-1]
    return verb.strip().strip("*`'\"_").strip().upper()
