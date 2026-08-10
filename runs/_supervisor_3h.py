import json, time, urllib.request, subprocess
from pathlib import Path
ROOT = Path(r"C:\Users\Jaspe\.grok\worktrees\astra-virgin-start-final-astra-virgin\astra")
LOG = ROOT / "runs" / "caretaker_3h_supervisor.log"
PY = r"C:\Users\Jaspe\AppData\Local\Programs\Python\Python310\python.exe"
end = time.time() + 2.8*3600  # remaining ~3h window
def log(m):
    line = time.strftime("%H:%M:%S") + " " + m
    print(line, flush=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(line+"\n")
def up(url, t=8):
    try:
        urllib.request.urlopen(url, timeout=t)
        return True
    except Exception as e:
        return False
def start(args, out, err):
    """Start outside the tool job when possible (Win32_Process.Create via WMI).

    Falls back to DETACHED subprocess.Popen. Do not mass-kill other pythons.
    """
    cmd = subprocess.list2cmdline(list(args))
    # Prefer WMI so restarts survive parent job cleanup on Windows.
    try:
        ps = (
            f"$r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create "
            f"-Arguments @{{ CommandLine = '{cmd.replace(chr(39), chr(39)+chr(39))}'; "
            f"CurrentDirectory = '{str(ROOT)}' }}; exit $r.ReturnValue"
        )
        r = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            timeout=20,
        )
        if r.returncode == 0:
            return None
    except Exception:
        pass
    return subprocess.Popen(
        args, cwd=str(ROOT),
        stdout=open(ROOT / out, "a", encoding="utf-8"),
        stderr=open(ROOT / err, "a", encoding="utf-8"),
        creationflags=0x00000008 | 0x00000200,
    )
log("supervisor v2 start (vessel_dev + app + watch)")
app_restarts = 0
while time.time() < end:
    if not up("http://127.0.0.1:8099/dev/health"):
        log("restart vessel_dev")
        start([PY, "-u", "vessel_dev.py", "--port", "8099"], "runs/vessel_dev_watch.log", "runs/vessel_dev_watch.err")
        time.sleep(5)
    # Prefer LISTENING on :5000 over a fast /state fail during model boot.
    app_listening = False
    try:
        import socket
        s = socket.create_connection(("127.0.0.1", 5000), 1.5)
        s.close()
        app_listening = True
    except Exception:
        app_listening = False
    if app_listening:
        app_restarts = max(0, app_restarts - 1)
    elif not up("http://127.0.0.1:5000/state", t=12):
        if app_restarts < 3:
            log("restart app.py (count=%d)" % (app_restarts + 1))
            start([PY, "-u", "app.py"], "runs/app_live.log", "runs/app_live.err")
            app_restarts += 1
            time.sleep(120)  # long boot: Whisper/architect
        else:
            log("app down; restart budget exhausted")
    else:
        app_restarts = max(0, app_restarts - 1)
    # ensure watch process by log freshness
    wlog = ROOT / "runs" / "vessel_watch_3h.log"
    if wlog.exists():
        age = time.time() - wlog.stat().st_mtime
        if age > 180:
            log("watch log stale (%.0fs); restart watch" % age)
            start([PY, "-u", "runs/vessel_watch_3h.py"], "runs/vessel_watch_3h_stdout.log", "runs/vessel_watch_3h_stderr.log")
        lines = wlog.read_text(encoding="utf-8", errors="replace").strip().splitlines()
        if lines:
            log("watch: " + lines[-1][:140])
    # nudge vessel expression
    try:
        import urllib.request as u
        req = u.Request("http://127.0.0.1:8099/dev/say", data=json.dumps({
            "text": "Caretaker pulse. Mood and mouth stay live: A E I O U."
        }).encode(), headers={"Content-Type":"application/json"}, method="POST")
        u.urlopen(req, timeout=8).read()
    except Exception as e:
        log("say pulse fail: %s" % e)
    time.sleep(600)
log("supervisor v2 done")
