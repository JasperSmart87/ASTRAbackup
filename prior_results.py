"""Results carried across a project rotation (ASTRA_CARRY_PRIOR_RESULTS).

Live 2026-10-14 23:20:46 and 23:36: each PROJECT ROTATED reset history to [],
so the next prompt read "COMMAND: (none) / Project just started" and my
OBSERVATION said "no prior result this cycle" although the archived project
had real outcomes (Koch Betti-0 at o=4/o=5, a LITERATURE_FOUND for
kc-howe/Betti-Numbers at 21:49). At rotation the bridge saves my own
success-tagged history entries verbatim; the first prompt of the next project
shows them as COMMAND/STATUS/OUTPUT. Nothing here is written by hand or
canned: every line comes from my stored history.  0 = old behaviour.
"""
from __future__ import annotations

import json
import os
import re
import time

FILE = "carried_results.json"
KINDS = ("EXPERIMENT_RAN", "LITERATURE_FOUND", "LITERATURE_CITED",
         "CLAIM_VERIFIED", "CODE_RAN")
_OUT = re.compile(r"\[OUTCOME\]:\s*([A-Z_]+)\s*\((success|not-success);")


def on() -> bool:
    return os.environ.get("ASTRA_CARRY_PRIOR_RESULTS", "1") != "0"


def pick(history, limit: int = 4):
    """My newest success outcomes of the kinds that carry knowledge."""
    out = []
    for entry in reversed(list(history or [])):
        text = str(entry)
        m = None
        for m in _OUT.finditer(text):
            pass
        if m and m.group(2) == "success" and m.group(1) in KINDS:
            out.append({"kind": m.group(1), "entry": text[:1800]})
            if len(out) >= limit:
                break
    return list(reversed(out))


def save_carry(workspace: str, title: str, history, reason: str = "",
               salvaged=None) -> int:
    """salvaged: research_loop.salvage() report (ASTRA_ARCHIVE_SALVAGE); None
    keeps the old carry exactly."""
    if not on() or not workspace:
        return 0
    items = pick(history)
    path = os.path.join(workspace, FILE)
    if not items and not salvaged:
        if os.path.isfile(path):
            os.remove(path)   # a stale carry from an older project must not resurface
        return 0
    data = {"title": str(title)[:160], "reason": str(reason)[:200],
            "archived_at": time.time(), "entries": items}
    if salvaged:
        data["salvaged"] = list(salvaged)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, path)
    return len(items)


def carry_block(workspace: str, max_out: int = 700) -> str:
    if not on() or not workspace:
        return ""
    # ASTRA_TIMELINE_VIEWS (default 1; 0 = carried_results.json only): what my
    # previous project held, rebuilt from my timeline's close moment. The file
    # is deleted when a close carried no success (live 00:47); moments are not.
    if os.environ.get("ASTRA_TIMELINE_VIEWS", "1") != "0":
        try:
            import timeline as _tl
            view = _tl.carried_view()
        except Exception as exc:  # noqa: BLE001
            import logging
            logging.getLogger("TIMELINE").warning(
                f"[TIMELINE] carried view unavailable, file carry used: {type(exc).__name__}: {exc}")
            view = ""
        if view:
            return view
    path = os.path.join(workspace, FILE)
    if not os.path.isfile(path):
        return ""
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    items = data.get("entries") or []
    salvaged = data.get("salvaged") or []
    if not items and not salvaged:
        return ""
    from dream_prompts import format_last_action_ground_truth  # noqa: PLC0415
    when = time.strftime("%H:%M", time.localtime(float(data.get("archived_at") or 0)))
    parts = [f"MY RESULTS CARRIED FROM MY PREVIOUS PROJECT '{data.get('title', '')}' "
             f"(archived {when}: {data.get('reason', '')}). These are my real stored "
             f"outcomes; I may quote them in OBSERVATION and build on them:"]
    for it in items:
        e = str(it.get("entry") or "")
        tail = e.split("->", 1)[1].strip() if "->" in e else e
        cmd = e.split("->", 1)[0]
        if "]:" in cmd:
            cmd = cmd.split("]:", 1)[1]
        parts.append(format_last_action_ground_truth(
            e, command=cmd.strip()[:300], stdout=tail, max_out=max_out))
    for it in salvaged:
        meas = " ".join(f"{k}={v}" for k, v in (it.get("measurements") or {}).items())
        if it.get("claim"):
            where = (f"attached to {it['claim']} as "
                     + ("measured evidence" if it.get("verified") else
                        "unweighted evidence (the run was not bound to that claim before it ran; "
                        "EXPERIMENT name@" + str(it["claim"]) + " makes it count)"))
            if it.get("verdict"):
                where += f"; {it['claim']} is now {it['verdict']}"
        else:
            where = "bound to no claim (no single open claim matched its output)"
        parts.append(f"SALVAGED RUN {str(it.get('run_id', ''))[:8]} '{it.get('name', '')}' "
                     f"({it.get('timestamp', '')}): {meas} -> {where}")
    return "\n\n".join(parts)


def trial_carry_block(name: str = "", limit: int = 4) -> str:
    """ASTRA_TRIAL_STATE: prior failures for the next attempt (via self_judgment)."""
    try:
        import self_judgment as _sj
        return _sj.trial_block(name, limit=limit)
    except Exception:
        return ""
