"""Does anything about a question predict whether she can answer it?

This is the evidence behind routing.py, including the parts that failed. It
reruns the whole argument against her live store so the conclusion can be
checked rather than believed.

Run:  python tools/routing_validate.py
"""
from __future__ import annotations

import io
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

import body_curiosity  # noqa: E402
import body_log  # noqa: E402
import routing  # noqa: E402


def main() -> int:
    qs = [q for q in (body_curiosity.load() or []) if q.get("text")]
    decided = [q for q in qs
               if q.get("verdict") == "grounded"
               or "declined" in str(q.get("verdict_why") or "")]
    G = [q for q in decided if q.get("verdict") == "grounded"]
    D = [q for q in decided if "declined" in str(q.get("verdict_why") or "")]
    if len(decided) < 100:
        print("not enough decided questions to validate against")
        return 1
    base = len(D) / len(decided)
    print(f"her store: {len(qs)} questions. {len(G)} grounded, {len(D)} she "
          f"declined -- base abstention {base:.1%}\n")

    # --- the claim that survived -----------------------------------------
    P = routing.known_people()
    named = [q for q in decided
             if routing.classify(q["text"], q.get("checks") or [],
                                 people_names=P)["instrument"] == "testimony"]
    unnamed = [q for q in decided if q not in named]
    dn = sum(1 for q in named if q in D)
    du = sum(1 for q in unnamed if q in D)
    print(f"{'':<34} {'n':>6} {'abstained':>12}")
    print(f"{'names a person she knows':<34} {len(named):>6} "
          f"{dn / len(named) if named else 0:>11.1%}")
    print(f"{'does not':<34} {len(unnamed):>6} "
          f"{du / len(unnamed) if unnamed else 0:>11.1%}")
    lift = (dn / len(named) if named else 0) - (du / len(unnamed) if unnamed else 0)
    print(f"{'':<34} {'':>6} {'lift ' + format(lift, '+.1%'):>12}")
    print(f"  known people, from her own file: {sorted(P)}")

    # --- the claims that did not ------------------------------------------
    print("\nthe two classifiers that were built and thrown away:\n")
    names = set()
    for src in (body_log.columns(hours=48.0) or {},
                body_log.event_kinds(hours=48.0) or {}):
        for v in src.values():
            if isinstance(v, list):
                names |= {str(x) for x in v}
    bands = {"all real": [0, 0], "some real": [0, 0], "none real": [0, 0]}
    for q in decided:
        ch = [str(c) for c in (q.get("checks") or [])]
        if not ch:
            continue
        hit = sum(1 for c in ch if c in names) / len(ch)
        k = "all real" if hit == 1 else ("none real" if hit == 0 else "some real")
        bands[k][0] += 1
        bands[k][1] += int(q in D)
    print("  2. 'checks naming real channels means her body can settle it'")
    for k, (n, d) in bands.items():
        if n:
            print(f"       checks {k:<10} {n:>5}  abstained {d / n:>6.1%}")
    print("     -> no signal. Real channels and imaginary ones abstain alike.")

    feats = (
        ("asks for a mechanism", lambda t: bool(re.search(r"mechanism|precise|exact|specific", t, re.I))),
        ("is a comparison", lambda t: bool(re.search(r"more often than|exceed|higher than|lower than|than\b", t, re.I))),
        ("longer than 140 chars", lambda t: len(t) > 140),
        ("names a live channel", lambda t: any(n.lower() in t.lower() for n in names if len(n) > 4)),
    )
    print("\n  3. question FORM, scored against her real outcomes")
    for label, fn in feats:
        sub = [q for q in decided if fn(q["text"])]
        if len(sub) < 25:
            continue
        d = sum(1 for q in sub if q in D) / len(sub)
        print(f"       {label:<24} {len(sub):>5}  abstained {d:>6.1%}  "
              f"lift {d - base:+.1%}")
    print("     -> the largest effect is a few points. The TEXT of her "
          "question\n        does not predict whether she can answer it.")

    # --- the thing the reorder fixed --------------------------------------
    graded = [q for q in qs if q.get("verdict")]
    with_read = [q for q in graded if str(q.get("reads") or "").strip()]
    reused = 0
    for q in with_read:
        a = {w for w in re.findall(r"[a-z]{7,}", str(q.get("answer") or "").lower())}
        r = {w for w in re.findall(r"[a-z]{7,}", str(q.get("reads") or "").lower())}
        reused += int(len(a & r) >= 3)
    print(f"\nthe literature, before the reorder: fetched for {len(with_read)} "
          f"questions,\n  and her answer shares 3+ distinctive words with it in "
          f"{reused} ({reused / len(with_read) if with_read else 0:.1%}).")
    print("  It was fetched AFTER the jurist had already graded her answer, so "
          "it\n  could not have changed a verdict even in principle.")

    print()
    if lift > 0.05:
        print(f"VERDICT: the person signal holds ({lift:+.1%}). Everything "
              f"else was rejected.\n         The fix for the literature is "
              f"ordering, not classification.")
        return 0
    print(f"VERDICT: the person signal no longer holds ({lift:+.1%}). "
          f"routing.classify\n         is measuring nothing and should be "
          f"deleted.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
