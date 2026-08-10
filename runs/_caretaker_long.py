import json, time, urllib.request, subprocess, socket
from pathlib import Path
ROOT = Path(r"C:\Users\Jaspe\.grok\worktrees\astra-virgin-start-final-astra-virgin\astra")
LOG = ROOT / "runs" / "caretaker_long.log"
PY = r"C:\Users\Jaspe\AppData\Local\Programs\Python\Python310\python.exe"
end = time.time() + 2.5 * 3600
SAY = [
  "Caretaker pulse. Warm face while I say A E I O U.",
  "Mood and mouth stay linked. Hello Jasper, clear speech test.",
  "Curiosity lifts brows. I speak so the avatar shapes each vowel.",
  "Happy and open. Watch the smile and mouth move together.",
]

def log(m):
    line = time.strftime("%H:%M:%S") + " " + m
    print(line, flush=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(line + "\n")

def http(method, url, body=None, timeout=8):
    data = None
    headers = {}
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except Exception as e:
        return 0, str(e)

def listening(port):
    try:
        s = socket.create_connection(("127.0.0.1", port), 1.2)
        s.close()
        return True
    except Exception:
        return False

def py_running(fragment):
    try:
        out = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command",
             f"Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | Where-Object {{ $_.CommandLine -match '{fragment}' }} | Measure-Object | Select-Object -ExpandProperty Count"],
            text=True, cwd=str(ROOT), timeout=15,
        )
        return int((out or "0").strip() or "0") > 0
    except Exception:
        return False

def start(args, out, err):
    subprocess.Popen(
        args, cwd=str(ROOT),
        stdout=open(ROOT / out, "a", encoding="utf-8"),
        stderr=open(ROOT / err, "a", encoding="utf-8"),
        creationflags=0x00000008,
    )

log("long caretaker start (2.5h)")
n = 0
while time.time() < end:
    n += 1
    rem = int((end - time.time()) / 60)
    dev = listening(8099)
    app = listening(5000)
    st_dev, body_dev = http("GET", "http://127.0.0.1:8099/dev/health")
    st_app, body_app = http("GET", "http://127.0.0.1:5000/state", timeout=12)
    notes = []
    if not dev or st_dev != 200:
        notes.append("heal vessel_dev")
        start([PY, "-u", "vessel_dev.py", "--port", "8099"], "runs/vd_recover.log", "runs/vd_recover.err")
        time.sleep(3)
    if not app and not py_running("app\\.py"):
        notes.append("heal app")
        start([PY, "-u", "app.py"], "runs/ap_recover.log", "runs/ap_recover.err")
    if not py_running("vessel_watch_3h"):
        notes.append("heal watch")
        start([PY, "-u", "runs/vessel_watch_3h.py"], "runs/wt_recover.log", "runs/wt_recover.err")
    # expression pulse on vessel_dev
    mood = {"valence": 0.55 + 0.2 * ((n % 3) - 1), "arousal": 0.45, "curiosity": 0.55 + 0.1 * (n % 2), "cognitive_state": "speaking"}
    http("POST", "http://127.0.0.1:8099/dev/mood", mood)
    http("POST", "http://127.0.0.1:8099/dev/say", {"text": SAY[n % len(SAY)]})
    # occasional app vessel say if up
    if st_app == 200 and n % 4 == 0:
        http("POST", "http://127.0.0.1:5000/vessel/command", {
            "ops": [{"op": "say", "text": SAY[n % len(SAY)]}]
        }, timeout=10)
    cog = ""
    if st_app == 200:
        try:
            j = json.loads(body_app)
            cog = j.get("cognitive_state") or ""
            sp = (j.get("speech") or "")[:40]
            notes.append(f"app cog={cog} speech={sp}")
        except Exception:
            pass
    log(f"cycle {n} rem={rem}m dev={st_dev} app={st_app} {' | '.join(notes) if notes else 'ok'}")
    time.sleep(180)
log("long caretaker done")
