"""research_aids.py - batch 20261015-08xx-integrity, what a careful researcher
needs in front of her, every line read from her own state. Each switch
defaults to 1; 0 gives exactly the old behaviour (nothing added).

  ASTRA_INSTRUMENT_CHECK_NOTE (a)  an EXPERIMENT that calls a measuring def
      from astra_tools/ gets that def's known-answer results (run by
      tool_known_answer in a temp folder, once per tool version) as a
      PREFLIGHT line, so she can trust or doubt the instrument.
  ASTRA_CLAIM_BOARD (b)  the research prompt gets a compact board of her open
      claims: the quantity each states, its bound evidence with the real
      numbers and run ids, and what measurement would settle it.
  ASTRA_EXP_QUANTITY_NOTE (c)  before an EXPERIMENT runs, a PREFLIGHT line
      compares what the script measures with the quantity its bound claim
      states, and says so plainly when they differ.

PREFLIGHT lines are SYSTEM STATUS for dream_prompts.split_measured_vs_system_output
('preflight' is one of its markers), so their numbers are never offered for RECORD.
"""
from __future__ import annotations

import ast
import os
import re
from typing import Dict, List, Optional, Tuple


def _on(name: str) -> bool:
    return os.environ.get(name, "1") != "0"


def instrument_note_on() -> bool:
    return _on("ASTRA_INSTRUMENT_CHECK_NOTE")


def claim_board_on() -> bool:
    return _on("ASTRA_CLAIM_BOARD")


def quantity_note_on() -> bool:
    return _on("ASTRA_EXP_QUANTITY_NOTE")


# ------------------------------------------------------------ (a) instruments
def tool_calls(script: str) -> Dict[str, List[str]]:
    """{astra_tools module: [defs the script imports from it and calls]}."""
    try:
        tree = ast.parse(str(script or ""))
    except SyntaxError:
        return {}
    alias_mod: Dict[str, str] = {}     # local name -> module (import astra_tools.x as m)
    name_mod: Dict[str, Tuple[str, str]] = {}   # local name -> (module, def)
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("astra_tools."):
            mod = node.module.split(".", 1)[1]
            for a in node.names:
                name_mod[a.asname or a.name] = (mod, a.name)
        elif isinstance(node, ast.ImportFrom) and node.module == "astra_tools":
            for a in node.names:
                alias_mod[a.asname or a.name] = a.name
        elif isinstance(node, ast.Import):
            for a in node.names:
                if a.name.startswith("astra_tools."):
                    alias_mod[a.asname or a.name] = a.name.split(".", 1)[1]
    out: Dict[str, List[str]] = {}
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        f = node.func
        hit = None
        if isinstance(f, ast.Name) and f.id in name_mod:
            hit = name_mod[f.id]
        elif isinstance(f, ast.Attribute):
            base = ast.unparse(f.value) if hasattr(ast, "unparse") else ""
            if base in alias_mod:
                hit = (alias_mod[base], f.attr)
            elif base.startswith("astra_tools."):
                hit = (base.split(".", 1)[1], f.attr)
        if hit and hit[1] not in out.setdefault(hit[0], []):
            out[hit[0]].append(hit[1])
    return {m: d for m, d in out.items() if d}


def instrument_lines(script: str, tools_dir: str) -> List[str]:
    """PREFLIGHT lines with the known-answer results of every measuring def
    the script calls. Empty when it calls none."""
    if not instrument_note_on() or not tools_dir:
        return []
    import tool_known_answer as tka
    lines = []
    for mod, defs in sorted(tool_calls(script).items()):
        path = os.path.join(tools_dir, mod + ".py")
        measuring = [d for d in defs if tka.kind_of(d) in ("dimension", "components")]
        if not measuring or not os.path.isfile(path):
            continue
        for r in tka.report(path, measuring):
            lines.append(r)
    return lines


# ------------------------------------------------------------ (c) quantity
def quantity_line(claim: Optional[dict], name: str, script: str,
                  unbound_why: str = "") -> str:
    """One PREFLIGHT line: what the script measures vs its bound claim."""
    if not quantity_note_on():
        return ""
    import research_loop as rl
    measured = rl.script_measures(name, script)
    rk = sorted(rl.quantity_kinds(measured))
    what = ", ".join(rk) if rk else "no quantity I can name from its code"
    if unbound_why:
        return (f"PREFLIGHT quantity check: exp_{name}.py measures {what}; {unbound_why} "
                f"- this run is NOT evidence for that claim.")
    if claim is None:
        return (f"PREFLIGHT quantity check: exp_{name}.py measures {what}; it is bound to no "
                f"claim, so its numbers count for none until a claim stating {what} names it.")
    ck = sorted(rl.quantity_kinds(claim.get("text")))
    ok, why = rl.quantity_match(claim.get("text"), measured)
    if ok and rl.subject_match_on():   # ASTRA_SUBJECT_MATCH: same quantity, but is it the same object/system?
        sok, swhy = rl.subject_match(claim.get("text"), name, script)
        if not sok:
            return (f"PREFLIGHT subject check: MISMATCH - exp_{name}.py and {claim['id']} both concern {', '.join(sorted(set(rk) & set(ck)))}, "
                    f"but {swhy}. Its numbers do not test {claim['id']}.")
    if ok:
        return (f"PREFLIGHT quantity check: exp_{name}.py -> {claim['id']}: {why}.")
    return (f"PREFLIGHT quantity check: MISMATCH - exp_{name}.py measures {what}, but "
            f"{claim['id']} states {', '.join(ck) if ck else 'no measurable quantity'}; "
            f"{why}. Its numbers do not test {claim['id']}.")


# ------------------------------------------------------------ (b) claim board
_COND = re.compile(r"\b(?:n|order|depth|iterations?|k)\s*[=:]\s*\d+(?:\.\d+)?|\b\d+(?:\.\d+)?\s*%", re.I)
_NUM = re.compile(r"(?<![\w.])[~\u2248]?\d+\.\d+|(?<![\w.=])(?:equal|be|=)\s+\d+\b", re.I)


def _measurements(row: dict) -> dict:
    prov = row.get("provenance") or {}
    m = prov.get("measurements")
    if not isinstance(m, dict):
        m = (prov.get("execution_receipt") or {}).get("measurements")
    return m if isinstance(m, dict) else {}


def _run_id(row: dict) -> str:
    return str((row.get("provenance") or {}).get("run_id")
               or (row.get("auto_salvaged") or {}).get("run_id") or "")[:8]


def _row_text(row: dict, claim_text: str) -> str:
    import research_loop as rl
    m = _measurements(row)
    if m:
        val = ", ".join(f"{k}={v}" for k, v in list(m.items())[:3])
        ok, _why = rl.quantity_match(claim_text, " ".join(m))
        tag = "" if ok else " [measures another quantity]"
    else:
        val = " ".join(str(row.get("result") or row.get("ref") or row.get("source") or "").split())[:60]
        tag = ""
    rid = _run_id(row)
    sign = "+" if row.get("supports") is True else ("-" if row.get("supports") is False else "?")
    return f"{sign}{val}{' run ' + rid if rid else ''} w={row.get('weight')}{tag}"


def claim_board(claims, limit: int = 6, max_chars: int = 1800) -> str:
    if not claim_board_on():
        return ""
    import research_loop as rl
    open_cs = [c for c in (claims or []) if str(c.get("status") or "") in ("hypothesis", "uncertain")]
    if not open_cs:
        return ""
    # claims with evidence first, then newest ids
    open_cs.sort(key=lambda c: (-len(c.get("evidence") or []), -int(re.sub(r"\D", "", str(c.get("id"))) or 0)))
    out = ["CLAIM BOARD (my paper; '+' supports, '-' contradicts, w=0 does not count):"]
    for c in open_cs[:limit]:
        text = " ".join(str(c.get("text") or "").split())
        kinds = sorted(rl.quantity_kinds(text))
        conds = sorted({m.group(0).replace(" ", "") for m in _COND.finditer(text)})
        nums = sorted({re.sub(r"^[^\d~\u2248]+", "", m.group(0).strip())
                       for m in _NUM.finditer(text)})[:3]
        ev = list(c.get("evidence") or [])
        live = [r for r in ev if (r.get("weight") or 0) > 0]
        zero = len(ev) - len(live)
        evs = "; ".join(_row_text(r, text) for r in live[-3:]) or "none weighted"
        if zero:
            evs += f" (+{zero} at w=0)"
        q = ", ".join(kinds) if kinds else "no measurable quantity named"
        if kinds:
            settle = (f"a run printing {kinds[0]}"
                      + (f" at {', '.join(conds)}" if conds else "")
                      + (f", compared with {', '.join(nums)}" if nums else ""))
        else:
            settle = "nothing yet: its wording names no quantity a run could print"
        out.append(f"  {c.get('id')} [{c.get('status')} {float(c.get('confidence') or 0):.2f}] "
                   f"quantity: {q}")
        out.append(f"     evidence: {evs}")
        out.append(f"     settles it: {settle}")
    if len(open_cs) > limit:
        out.append(f"  (+{len(open_cs) - limit} more open claims in the ledger above)")
    text = "\n".join(out)
    return text if len(text) <= max_chars else text[:max_chars - 15] + "\n  [board cut]"
