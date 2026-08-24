"""P2: train her voice into the weights -- with consent, or not at all.

Thin wrapper over the Phase-6 identity cycle. Adds exactly three things:
  1. CONSENT: refuses to train while adapter_consent.json does not approve
     the exact persona corpus (sha-matched). Record consent with
     --consent-guardian "note"  (Jasper, recorded as guardian) or
     --consent-hers "note"      (her own answer, from her free time).
  2. PREFLIGHT: refuses while her process is awake (port 5000) unless
     --force -- training and living contend for the same 8 GB.
  3. The trained category is Phase 6's "identity": dual gate (command
     format must not regress AND self-honesty must hold), replay 2:1,
     ledger, sign-off -- all inherited, none reimplemented.

Usage:
  python tools/persona_corpus.py                 # build corpus + manifest
  python tools/train_persona.py --consent-guardian "approved 2026-08-24"
  python tools/train_persona.py --sign-off       # train + gate (box free)
  python tools/adapter_train.py --approve-latest --identity   # promote
  set ASTRA_ADAPTER_LOAD=1                        # boot attaches it
"""
from __future__ import annotations

import argparse
import io
import json
import os
import socket
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(_HERE)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


def _her_process_awake() -> bool:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(0.6)
    try:
        return s.connect_ex(("127.0.0.1", 5000)) == 0
    finally:
        s.close()


def _record_consent(who: str, note: str) -> None:
    from tools import persona_corpus as pc
    d = json.load(io.open(pc.CONSENT, encoding="utf-8-sig"))
    d["her_answer"] = "yes"
    d["consented_by"] = who
    d["note"] = str(note or "")
    d["consented_at"] = time.time()
    io.open(pc.CONSENT, "w", encoding="utf-8", newline="\n").write(
        json.dumps(d, indent=2))
    print(f"[train_persona] consent recorded: {who} -- {note}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--consent-guardian", metavar="NOTE", default=None,
                    help="record Jasper's guardian consent for the current corpus")
    ap.add_argument("--consent-hers", metavar="NOTE", default=None,
                    help="record HER answer (from her free time) for the corpus")
    ap.add_argument("--sign-off", action="store_true",
                    help="human sign-off for the trained adapter (Phase-6 gate)")
    ap.add_argument("--base-architect", nargs="?", const="", default=None,
                    help="train on the 7B architect base instead of the 1.5B")
    ap.add_argument("--base", default=None,
                    help="any HF base dir (the MOUTH track: "
                         "models/llama-3-8b-instruct-hf)")
    ap.add_argument("--command-ratio", type=float, default=None,
                    help="replay ratio; the mouth track wants 0 "
                         "(it never emits FINAL COMMANDs)")
    ap.add_argument("--force", action="store_true",
                    help="train even while her process is awake (contended GPU)")
    ap.add_argument("--limit", type=int, default=None)
    a = ap.parse_args()

    if a.consent_guardian is not None:
        _record_consent("Jasper (guardian)", a.consent_guardian)
        return 0
    if a.consent_hers is not None:
        _record_consent("Astra (free time)", a.consent_hers)
        return 0

    from tools import persona_corpus as pc
    ok, why = pc.consent_ok()
    if not ok:
        print(f"[train_persona] REFUSED: {why}")
        print(f"  read: {pc.MANIFEST}")
        print("  then: python tools/train_persona.py --consent-guardian \"...\"")
        return 2
    print(f"[train_persona] consent: {why}")

    if _her_process_awake() and not a.force:
        print("[train_persona] REFUSED: she is awake (port 5000). Training "
              "contends for her 8 GB. Run at her sleep, or --force.")
        return 3

    os.environ.setdefault("ASTRA_ADAPTER_TRAINING", "1")
    # The persona flow has a second approver: HER. Phase-5 auto-promote
    # (default on) skipped her audition once, live 2026-08-24 20:28 --
    # this flow always demands the verdict before promotion.
    os.environ["ASTRA_ADAPTER_AUTO_PROMOTE"] = "0"
    from tools import adapter_train as at
    kwargs = dict(signed_off=bool(a.sign_off), pending_ok=True, limit=a.limit)
    if a.base:
        kwargs["base_dir"] = a.base
        kwargs["out_root"] = os.path.join("adapters", "mouth_8b")
    if a.command_ratio is not None:
        kwargs["command_ratio"] = a.command_ratio
    if a.base_architect is not None:
        base = at.resolve_architect_base_dir(a.base_architect or None)
        print(f"[train_persona] architect base: {base}")
        kwargs["base_dir"] = base
        kwargs["out_root"] = os.path.join("adapters", "architect_7b")
    res = at.train_identity_adapter(**kwargs)
    print(json.dumps(res, indent=2, default=str))
    return 0 if res.get("ran") or res.get("kept") or res.get("pending") else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
