import subprocess, time, json
from pathlib import Path
ROOT = Path(r"C:\Users\Jaspe\.grok\worktrees\astra-virgin-start-final-astra-virgin\astra")
PY = r"C:\Users\Jaspe\AppData\Local\Programs\Python\Python310\python.exe"
# DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP only
FLAGS = 0x00000008 | 0x00000200
jobs = [
    (["-u", "vessel_dev.py", "--port", "8099"], "runs/vd_live.log", "runs/vd_live.err"),
    (["-u", "app.py"], "runs/ap_live.log", "runs/ap_live.err"),
    (["-u", "runs/vessel_watch_3h.py"], "runs/wt_live.log", "runs/wt_live.err"),
    (["-u", "runs/_supervisor_3h.py"], "runs/su_live.log", "runs/su_live.err"),
    (["-u", "runs/_caretaker_long.py"], "runs/cl_live.log", "runs/cl_live.err"),
]
pids = []
for args, out, err in jobs:
    fo = open(ROOT / out, "a", encoding="utf-8")
    fe = open(ROOT / err, "a", encoding="utf-8")
    p = subprocess.Popen([PY] + args, cwd=str(ROOT), stdout=fo, stderr=fe, creationflags=FLAGS)
    pids.append({"cmd": args[1], "pid": p.pid})
    print(f"started {args[1]} pid={p.pid}", flush=True)
(ROOT / "runs" / "detached_stack.json").write_text(json.dumps({"pids": pids, "t": time.time()}, indent=2), encoding="utf-8")
print("done", flush=True)
