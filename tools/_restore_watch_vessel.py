"""One-shot: re-store event ba8d8345 in her vessel with its pictures back.

Uses HER OWN classes (Vessel, watch_memory.remember_in_vessel) so every
convention holds. Run ONLY while her process is down. The thin row from
the night of the bug stays in Chroma; this richer row is what semantic
recall will surface -- 5,450 chars of the evening instead of a husk.
"""
import io
import json
import os
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)
os.chdir(_ROOT)

rows = [ln for ln in io.open("watch_events.jsonl", encoding="utf-8-sig")
        if ln.strip()]
ev = json.loads(rows[-1])
assert str(ev.get("id") or "").startswith("ba8d8345")
assert int(ev.get("n_looks") or 0) == 55, "run the backfill first"

from vessel import Vessel  # noqa: E402
import watch_memory as wm  # noqa: E402

v = Vessel()
text = wm.remember_in_vessel(ev, v)
print("stored", len(text), "chars for", str(ev.get("id"))[:8])
