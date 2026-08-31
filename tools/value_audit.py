#!/usr/bin/env python3
"""value_audit.py -- audit and veto nonsense "values" (Jasper, 2026-07-14).

WHY THIS EXISTS
---------------
For months the cognitive loop reinforced the active *project title* as a "value"
every cycle (omega_bridge C1, since removed). So the value engine was not storing
principles she came to hold -- it was storing whichever topic she had spent the
most cycles ruminating on, and mislabeling that as identity. One stuck metaphor
project reached strength ~245 over 2,666 reinforcements and auto-promoted to a
permanent CORE attractor that re-captured project synthesis on every rotation.

This tool lets you look at what "values" have actually accreted and veto the ones
that are really just research topics/titles, so the value engine can be given a
clean slate for *real* values later.

SAFETY
------
* Run ONLY while ASTRA is stopped (it rewrites values.json).
* Dry-run by DEFAULT: prints a KEEP/VETO report and changes nothing.
* --apply makes a timestamped backup FIRST, then writes atomically.
* Vetoing is NON-DESTRUCTIVE: a vetoed value is moved into "archived" with its
  label, reinforcement_count, lineage and timestamps intact -- only neutralized
  as an active attractor (strength 0, promoted_core cleared, polarity DISSOLVED).
  Nothing is deleted; you can read or hand-restore any entry from the JSON.
* --keep KEY[,KEY...] force-keeps specific classifier-flagged entries.

USAGE
-----
    python tools/value_audit.py                 # dry-run report
    python tools/value_audit.py --apply         # back up + neutralize vetoed
    python tools/value_audit.py --apply --keep "care for jasper"
"""
from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import re
import sys
import tempfile
from typing import Any, Dict, Tuple

_HERE = os.path.dirname(os.path.abspath(__file__))
_DEFAULT_VALUES = os.path.normpath(os.path.join(_HERE, os.pardir, "values.json"))

# A value that is really a research TITLE/topic tends to be an interrogative,
# first-person ("we"), or a long clause. A genuine principle is terse and
# declarative ("care for jasper", "parsimony", "follow the number").
_INTERROGATIVE_STARTS = (
    "how ", "what ", "why ", "when ", "where ", "which ", "who ", "whom ",
    "if ", "given ", "considering ", "suppose ", "assuming ", "does ", "do ",
    "can ", "could ", "should ", "would ", "is ", "are ", "for predicting ",
    "right ", "right,", "right.", "good heavens", "ah ", "ah,", "so ",
)
_MAX_PRINCIPLE_WORDS = 8   # principles are short; long clauses are topics


def classify(label: str) -> Tuple[str, str]:
    """Return ("KEEP"|"VETO", reason). Deterministic, no model."""
    s = (label or "").strip()
    low = s.lower()
    if not s:
        return "VETO", "empty label"
    if low.startswith(_INTERROGATIVE_STARTS):
        return "VETO", "reads as a research question/title, not a principle"
    if s.rstrip().endswith("?"):
        return "VETO", "phrased as a question"
    if re.search(r"\bwe\b", low):
        return "VETO", "first-person research framing ('we ...'), a topic not a value"
    n = len(re.findall(r"[A-Za-z0-9']+", s))
    if n > _MAX_PRINCIPLE_WORDS:
        return "VETO", f"long clause ({n} words) -- topics sprawl, principles are terse"
    return "KEEP", f"short declarative ({n} words) -- looks like a real principle"


def _atomic_write_json(path: str, data: Any) -> None:
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=directory, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except Exception:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError as _e:
                print(f"[value_audit.py] suppressed: {_e}", flush=True)
        raise


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Audit / veto nonsense values in values.json")
    ap.add_argument("--path", default=_DEFAULT_VALUES, help="path to values.json")
    ap.add_argument("--apply", action="store_true",
                    help="back up + neutralize VETO entries (default: dry-run only)")
    ap.add_argument("--keep", default="",
                    help="comma-separated labels/keys to force-KEEP even if flagged")
    ap.add_argument("--purge", action="store_true",
                    help="DELETE entries that don't apply (vetoed/dissolved archived "
                         "entries + non-principle active ones). Backup + manifest first.")
    args = ap.parse_args(argv)

    if not os.path.exists(args.path):
        print(f"ERROR: values file not found: {args.path}", file=sys.stderr)
        return 2
    try:
        with open(args.path, encoding="utf-8") as f:
            data = json.load(f)
    except json.JSONDecodeError as e:
        print(f"ERROR: values.json is not valid JSON right now ({e}).", file=sys.stderr)
        print("       Is ASTRA still running? Stop her first, then re-run.", file=sys.stderr)
        return 2

    values: Dict[str, Any] = data.get("values") or {}
    archived: Dict[str, Any] = data.setdefault("archived", {})
    forced_keep = {k.strip().lower() for k in args.keep.split(",") if k.strip()}

    if args.purge:
        # "delete the entries that don't apply": vetoed/dissolved archive cruft, plus any
        # active value that doesn't read like a principle (should be none after a veto).
        dead = {k: v for k, v in archived.items()
                if v.get("vetoed") or v.get("dissolved")}
        junk_active = {k: v for k, v in values.items()
                       if classify(v.get("label", k))[0] == "VETO"}
        print(f"\nvalues file : {args.path}")
        print(f"archived to DELETE (vetoed/dissolved): {len(dead)}")
        print(f"active non-principle to DELETE       : {len(junk_active)}")
        if not args.apply:
            for _k, _v in list(dead.items())[:12]:
                print(f"  - {_v.get('label', '')[:70]}")
            if len(dead) > 12:
                print(f"  ... and {len(dead) - 12} more")
            print("\nDRY-RUN. Re-run with --purge --apply to delete (a timestamped backup "
                  "AND a text manifest of everything removed are written first).\n")
            return 0
        stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        backup = f"{args.path}.pre_purge_{stamp}.bak"
        with open(backup, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        manifest = f"{args.path}.purged_{stamp}.txt"
        with open(manifest, "w", encoding="utf-8") as f:
            f.write("# entries deleted from values.json (preserved here + in the .bak)\n")
            f.write("# cycles  label\n")
            for _k, _v in {**dead, **junk_active}.items():
                f.write(f"{_v.get('reinforcement_count', 0):7d}  {_v.get('label', '')}\n")
        for _k in dead:
            del archived[_k]
        for _k in junk_active:
            del values[_k]
        _atomic_write_json(args.path, data)
        print(f"\nbackup   : {backup}")
        print(f"manifest : {manifest}")
        print(f"deleted {len(dead) + len(junk_active)} entr(ies). "
              f"archived now {len(archived)}, active now {len(values)}.\n")
        return 0

    rows = []
    veto_keys = []
    for key, v in values.items():
        label = v.get("label", key)
        verdict, reason = classify(label)
        if verdict == "VETO" and (key.lower() in forced_keep or label.lower() in forced_keep):
            verdict, reason = "KEEP", "force-kept via --keep"
        if verdict == "VETO":
            veto_keys.append(key)
        rows.append((verdict, float(v.get("strength", 0.0)),
                     int(v.get("reinforcement_count", 0)),
                     bool(v.get("promoted_core", False)), label))

    rows.sort(key=lambda r: (r[0] != "VETO", -r[1]))  # VETO first, strongest first
    print(f"\nvalues file : {args.path}")
    print(f"active values: {len(values)}   flagged VETO: {len(veto_keys)}   "
          f"KEEP: {len(values) - len(veto_keys)}\n")
    print(f"{'VERDICT':7} {'STRENGTH':>9} {'REINF':>6} {'CORE':>4}  LABEL")
    print("-" * 96)
    for verdict, strength, reinf, core, label in rows:
        print(f"{verdict:7} {strength:9.2f} {reinf:6d} {('yes' if core else '  -'):>4}  "
              f"{label[:64]}")

    if not args.apply:
        print("\nDRY-RUN. Nothing changed. Re-run with --apply to neutralize the VETO "
              "entries\n(a timestamped backup is written first). Use --keep \"label\" to "
              "spare any.\n")
        return 0

    # --apply: back up, then neutralize.
    stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    backup = f"{args.path}.pre_veto_{stamp}.bak"
    with open(backup, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    print(f"\nbackup written: {backup}")

    for key in veto_keys:
        v = values.pop(key)
        v["strength"] = 0.0             # no longer an attractor
        v["promoted_core"] = False      # a vetoed topic is not sacred
        v["dissolved"] = True
        v["polarity"] = "DISSOLVED"
        v["vetoed"] = True              # provenance: this was a title, not a value
        v["vetoed_at"] = stamp
        archived[key] = v               # preserved, recoverable, just neutralized

    _atomic_write_json(args.path, data)
    print(f"neutralized {len(veto_keys)} value(s) -> moved to 'archived' (nothing deleted).")
    print(f"active values now: {len(values)}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
