from pathlib import Path
from datetime import datetime, timezone
import json
import importlib.util

roots = [
    Path(r"C:\Users\Jaspe\.grok\worktrees\astra-virgin-start-final-astra-virgin\astra"),
    Path(r"C:\Users\Jaspe\.grok\worktrees\astra-virgin-start-final-astra-virgin\astra-3"),
]
old = "RATE_TAG_LINE = 'RATE_IMPROVE_ACTIVE = False  # curriculum_si_rate_tag_v1'"
new = "RATE_TAG_LINE = 'RATE_IMPROVE_ACTIVE = True  # curriculum_si_rate_tag_v1'"
now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")
for root in roots:
    f = root / "tools" / "curriculum_sandbox" / "si_rate_tag.py"
    t = f.read_text(encoding="utf-8")
    if old not in t:
        print(root.name, "OLD TEXT MISSING")
        for i, line in enumerate(t.splitlines(), 1):
            if "RATE_TAG" in line:
                print(i, repr(line))
        continue
    f.write_text(t.replace(old, new, 1), encoding="utf-8")
    print(root.name, "patched si_rate_tag.py")
    qpath = root / "tools" / "self_improve_queue.json"
    q = json.loads(qpath.read_text(encoding="utf-8"))
    for item in q:
        if item.get("id") == "RATE-1" and item.get("status") != "done":
            item["status"] = "done"
            item["done"] = now
            item["done_by"] = "caretaker_live_monitor"
            print(root.name, "RATE-1 marked done")
    qpath.write_text(json.dumps(q, indent=2) + "\n", encoding="utf-8")
    spec = importlib.util.spec_from_file_location("si_rate_tag", f)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    print(root.name, "RATE_TAG_LINE=", m.RATE_TAG_LINE, "active=", m.rate_improve_active())
