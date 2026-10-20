"""Replay ASTRA_SOLO_SELF_VIEW on the night of 19-20 Oct: the block each night turn (05:16-07:54 BST) would have been shown.
python Test/replay_solo_self_view.py [turn numbers...]   (default 5 10 27; 'all' for every turn). Reads only the fixture."""
import datetime, json, os, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import solo_self_view as v
FIX = json.loads((Path(__file__).parent / "fixtures" / "solo_night_20261020.json").read_text(encoding="utf-8"))
TURNS = sorted(FIX["turns"], key=lambda t: -t["at"])
NIGHT = sorted([t for t in TURNS if t["at"] >= 1792469700], key=lambda t: t["at"])
proj = os.path.join(tempfile.mkdtemp(), "project.json")
Path(proj).write_text(json.dumps(FIX["project"]), encoding="utf-8"); os.utime(proj, (FIX["project_mtime"],) * 2)
ks = list(range(1, len(NIGHT) + 1)) if sys.argv[1:] == ["all"] else [int(x) for x in sys.argv[1:]] or [5, 10, 27]
for k in ks:
    now = NIGHT[k - 1]["at"] - 1
    b = v.block([t for t in TURNS if t["at"] < now], now, proj)
    print(f"=== night turn {k} ({datetime.datetime.fromtimestamp(NIGHT[k - 1]['at']):%H:%M}): {len(b)} chars{'' if b else ' (not shown)'}")
    if b: print(b.strip())
