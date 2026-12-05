"""exp_progress backfill (Wren, staged 29 Oct 2026). READ-ONLY: reads her logs, experiment progress rows and
claims.json, prints one JSON row and one plain line per day to stdout, and writes nothing.

    python -B tools\\exp_progress_backfill.py [--root C:\\Astra\\ASTRA-main] [--days 2026-10-27,2026-10-28,2026-10-29]

Sources (what the live counter counts, rebuilt from what was kept):
  EXPERIMENT attempts that ran  astra_workspace/paper/experiments/*.progress.jsonl (exp_habits, one row per run)
  static refusals               log "[DREAM] EXPERIMENT static batch refuse (N issues) name=..."
  signature refusals            log "[CURIOSITY] It returned: [SIGNATURE] ..." (curiosity runs only; an architect
                                [SIGNATURE] refusal is not logged, so this is a floor)
  RECORD stored, by kind        claims.json evidence rows, by local day of their ts
  RECORD refused                log "[TIMELINE] record moment ...: RECORD <claim> refused: ..."
  VERIFY                        log replies "SUCCESS: verified" / commands "VERIFY:" (none were kept 27-29 Oct)
  other refusals                not kept anywhere -> null
"""
import argparse
import glob
import json
import os
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import exp_progress as xp  # noqa: E402

_TS = re.compile(r"^(\d{4}-\d\d-\d\d) (\d\d:\d\d:\d\d) ")
_STATIC = re.compile(r"\[DREAM\] EXPERIMENT static batch refuse \((\d+) issues?\) name='([^']*)'")
_CURIO = re.compile(r"\[CURIOSITY\] I run a computation for my own question \((\w+)\)")
_SIG = re.compile(r"\[CURIOSITY\] It returned: \[SIGNATURE\]")
_REC_REFUSED = re.compile(r"\[TIMELINE\] record moment [0-9a-f]+: RECORD \S+ refused:")
_REC_MOMENT = re.compile(r"\[TIMELINE\] record moment [0-9a-f]+: RECORD ")
_VERIFY_OK = re.compile(r"^SUCCESS: verified ")


def log_files(root):
    base = os.path.join(root, "logs", "astra.log")
    rot = sorted(glob.glob(base + ".*"), key=lambda p: -int(p.rsplit(".", 1)[1]) if p.rsplit(".", 1)[1].isdigit() else 0)
    return [p for p in rot if p.rsplit(".", 1)[1].isdigit()] + ([base] if os.path.isfile(base) else [])


def progress_events(root):
    ev = []
    for f in glob.glob(os.path.join(root, "astra_workspace", "paper", "experiments", "*.progress.jsonl")):
        name = os.path.basename(f)[: -len(".progress.jsonl")]
        with open(f, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                out, reason = str(d.get("output") or ""), str(d.get("reason") or "")
                if d.get("passed"):
                    c = {"outcome": "success", "crash": ""}
                elif re.search(r"ERROR: RUN '[^']*' timed out at \d+(?:\.\d+)?s\. Process killed\.", out):
                    c = {"outcome": "timeout", "crash": ""}
                elif reason.startswith(("my own pre-record review said REVISE", "ran cleanly (rc=0) but printed")):
                    c = {"outcome": "hold", "crash": ""}
                else:
                    c = {"outcome": "crash", "crash": xp.crash_type("RUN OUTPUT:\n" + out)}
                ev.append((str(d.get("ts", "")).replace("T", " ")[:19], {"verb": "EXPERIMENT", "name": name, **c}))
    return ev


def log_events(root, days):
    ev, other = [], {"record_moments_stored": {}, "verify_seen": {}}
    cur_q = None
    for p in log_files(root):
        with open(p, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                m = _TS.match(line)
                if not m or m.group(1) not in days:
                    continue
                ts = m.group(1) + " " + m.group(2)
                q = _CURIO.search(line)
                if q:
                    cur_q = q.group(1)
                s = _STATIC.search(line)
                if s:
                    ev.append((ts, {"verb": "EXPERIMENT", "name": s.group(2), "outcome": "static_refusal", "crash": ""}))
                elif _SIG.search(line):
                    ev.append((ts, {"verb": "EXPERIMENT", "name": f"curio_{cur_q}" if cur_q else "?",
                                    "outcome": "signature_refusal", "crash": ""}))
                elif _REC_REFUSED.search(line):
                    ev.append((ts, {"verb": "RECORD", "name": "", "outcome": "record_refused", "crash": ""}))
                elif _REC_MOMENT.search(line):
                    other["record_moments_stored"][m.group(1)] = other["record_moments_stored"].get(m.group(1), 0) + 1
                body = line[len(ts) + 1:].lstrip()
                if _VERIFY_OK.match(body) or re.match(r"VERIFY\s*:", body):
                    other["verify_seen"][m.group(1)] = other["verify_seen"].get(m.group(1), 0) + 1
    return ev, other


def record_kinds(root, days):
    out = {d: {"experiment": 0, "reasoning": 0, "literature": 0} for d in days}
    p = os.path.join(root, "astra_workspace", "paper", "claims.json")
    try:
        with open(p, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return out
    for c in data.get("claims", []) if isinstance(data, dict) else []:
        for e in c.get("evidence", []) or []:
            try:
                day = time.strftime("%Y-%m-%d", time.localtime(float(e.get("ts"))))
            except (TypeError, ValueError):
                continue
            if day in out and e.get("kind") in out[day]:
                out[day][e["kind"]] += 1
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=os.path.dirname(HERE))
    ap.add_argument("--days", default="2026-10-27,2026-10-28,2026-10-29")
    a = ap.parse_args(argv)
    days = [d.strip() for d in a.days.split(",") if d.strip()]
    pe = progress_events(a.root)
    le, other = log_events(a.root, set(days))
    kinds = record_kinds(a.root, days)
    names = {}
    for ts, c in sorted(e for e in pe if e[0][:10] < min(days)):   # history before the window: who has run before
        xp.add(xp.empty_counts(), names, c)
    per = {d: xp.empty_counts() for d in days}
    for ts, c in sorted(e for e in pe + le if e[0][:10] in per):
        xp.add(per[ts[:10]], names, c)
    rows = []
    for d in days:
        c = per[d]
        for k in ("experiment", "reasoning", "literature"):
            c["record_" + k] = kinds[d][k]
        c["verify_uses"] = other["verify_seen"].get(d, 0)
        c["verify_ok"] = 0
        row = {"day": d, **c, "other_refusals": None, "source": "backfill",
               "record_moments_stored": other["record_moments_stored"].get(d, 0),
               "notes": "signature refusals: curiosity runs only (architect ones are not logged); other refusals "
                        "are not kept; VERIFY: none kept in the log"}
        rows.append(row)
        print(json.dumps(row, ensure_ascii=False))
        print(xp.day_line(d, {**c, "other_refusals": "n/a"}))
    return rows


if __name__ == "__main__":
    main()
