import json, time
from pathlib import Path

OLD_R = "RATE_TAG_LINE = 'RATE_IMPROVE_ACTIVE = False  # curriculum_si_rate_tag_v1'"
NEW_R = "RATE_TAG_LINE = 'RATE_IMPROVE_ACTIVE = True  # curriculum_si_rate_tag_v1'"

def seed(root: Path):
    qpath = root / "tools" / "self_improve_queue.json"
    tasks = []
    if qpath.exists():
        try:
            tasks = json.loads(qpath.read_text(encoding="utf-8"))
            if not isinstance(tasks, list):
                tasks = []
        except Exception:
            tasks = []
    open_ids = {
        t.get("id")
        for t in tasks
        if isinstance(t, dict)
        and not t.get("done")
        and str(t.get("status") or "").lower() != "done"
    }
    rate = root / "tools" / "curriculum_sandbox" / "si_rate_tag.py"
    if rate.exists():
        rt = rate.read_text(encoding="utf-8")
        if OLD_R in rt and "RATE-1" not in open_ids:
            tasks.append({
                "id": "RATE-1",
                "title": "Align RATE_TAG_LINE with CURRICULUM_SI_LEVEL=1",
                "target_file": "tools/curriculum_sandbox/si_rate_tag.py",
                "old_text": OLD_R,
                "new_text_hint": NEW_R,
                "instruction": (
                    "Set RATE_TAG_LINE to True so the marker matches "
                    "CURRICULUM_SI_LEVEL>=1. Keep rate_improve_active() logic."
                ),
                "author": "caretaker",
                "status": "pending",
                "source": "live_monitor_2026-08-05",
                "proposed_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            })
            print(root.name, "seeded RATE-1")
        else:
            print(root.name, "RATE-1 skip (present or already open)")
    qpath.parent.mkdir(parents=True, exist_ok=True)
    qpath.write_text(json.dumps(tasks, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    open_n = sum(
        1
        for t in tasks
        if isinstance(t, dict)
        and not t.get("done")
        and str(t.get("status") or "").lower() != "done"
    )
    print(root.name, "open=", open_n, "total=", len(tasks))

for r in [
    Path(r"C:\Users\Jaspe\.grok\worktrees\astra-virgin-start-final-astra-virgin\astra-3"),
    Path(r"C:\Users\Jaspe\.grok\worktrees\astra-virgin-start-final-astra-virgin\astra"),
]:
    seed(r)
