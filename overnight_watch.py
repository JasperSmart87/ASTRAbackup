# overnight_watch.py — launch/monitor Astra, cool GPU, restart on death/faults
from __future__ import annotations
import json, os, re, subprocess, sys, time, traceback
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RUNS = ROOT / "runs"
RUNS.mkdir(exist_ok=True)
META = RUNS / "overnight_meta.json"
STATE = RUNS / "overnight_watch_state.json"
PY = sys.executable
HOT_C = 88
COOL_C = 75
CHECK_S = 180
HOT_STREAK_NEED = 2
COOL_S = 480  # 8 min cool
LAUNCH_GRACE_S = 600  # no thermal kill first 10 min after launch  # 3 min between checks when running foreground loop
MAX_LOG_TAIL = 120

def log(msg: str) -> None:
    line = f"[{datetime.now().strftime('%H:%M:%S')}] [NIGHT] {msg}"
    print(line, flush=True)
    try:
        with open(RUNS / "overnight_watch.log", "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        # The print above already carried this line to the console; a locked
        # or full runs/ dir costs the on-disk copy, not the watch. There is
        # nowhere to report it either -- this IS log().
        pass

def gpu_temp() -> int | None:
    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=temperature.gpu", "--format=csv,noheader,nounits"],
            text=True, timeout=15,
        )
        return int(out.strip().splitlines()[0].strip())
    except Exception:
        return None

def find_app_pids() -> list[int]:
    pids: list[int] = []
    ps = (
        "Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | "
        "Where-Object { $_.CommandLine -and ($_.CommandLine -match 'app\.py') "
        "-and ($_.CommandLine -notmatch 'overnight_watch') } | "
        "ForEach-Object { $_.ProcessId }"
    )
    try:
        out = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", ps],
            text=True, timeout=45, stderr=subprocess.DEVNULL,
        )
        for tok in out.split():
            if tok.isdigit():
                pids.append(int(tok))
    except Exception as _e:  # noqa: BLE001
        log(f"pid scan failed ({_e}) - reporting no app.py pids this check")
    return list(dict.fromkeys(pids))

def kill_app() -> None:
    for pid in find_app_pids():
        try:
            subprocess.run(["taskkill", "/PID", str(pid), "/F"], timeout=20,
                           capture_output=True)
            log(f"killed app.py pid={pid}")
        except Exception as e:
            log(f"kill failed pid={pid}: {e}")
    time.sleep(2)

def launch_app() -> Path:
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    logf = RUNS / f"overnight_{ts}.log"
    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["ASTRA_APPRENTICE_AUTOCOMPLETE"] = "0"
    env["ASTRA_REPENG_DEVICE"] = "cpu"
    env["ASTRA_EMBED_LOCAL"] = "1"
    env["ASTRA_EMBED_DIM"] = "768"
    env["ASTRA_ARCHITECT_LOCAL"] = "1"
    env["ASTRA_ARCHITECT_LOCAL_ALL"] = "1"
    env["ASTRA_LLM_LOCAL_ONLY"] = "1"
    env["ASTRA_VISION_LOCAL"] = "1"
    env["ASTRA_VISION_EVICT_ARCHITECT"] = "1"
    env["ASTRA_SEE_MIN_INTERVAL"] = env.get("ASTRA_SEE_MIN_INTERVAL") or "12"
    env["ASTRA_VISION_TIMEOUT_S"] = env.get("ASTRA_VISION_TIMEOUT_S") or "45"
    # pin worktree models
    models = ROOT / "models"
    env["ASTRA_ARCHITECT_MODEL_PATH"] = str(models / "ministral-3-3b")
    env["ASTRA_REPENG_MODEL_PATH"] = str(models / "qwen2.5-1.5b")
    env["ASTRA_VISION_MODEL_PATH"] = str(models / "ministral-3-3b")
    nomic = models / "nomic-embed-text-v1.5"
    if (nomic / "config.json").is_file():
        env["ASTRA_EMBED_LOCAL_MODEL"] = str(nomic)
    env["PYTHONPATH"] = str(ROOT)
    # Detached creation flags on Windows
    CREATE_NEW_PROCESS_GROUP = 0x00000200
    DETACHED_PROCESS = 0x00000008
    CREATE_NO_WINDOW = 0x08000000
    flags = CREATE_NEW_PROCESS_GROUP | DETACHED_PROCESS | CREATE_NO_WINDOW
    lf = open(logf, "a", encoding="utf-8", errors="replace")
    lf.write(f"\n==== overnight launch {ts} ====\n")
    lf.flush()
    proc = subprocess.Popen(
        [PY, "-u", str(ROOT / "app.py")],
        cwd=str(ROOT),
        env=env,
        stdout=lf,
        stderr=subprocess.STDOUT,
        creationflags=flags,
        close_fds=True,
    )
    meta = {"pid": proc.pid, "log": str(logf), "ts": ts, "mode": "overnight"}
    META.write_text(json.dumps(meta, indent=2), encoding="utf-8")
    log(f"launched app.py pid={proc.pid} log={logf.name}")
    return logf

def latest_log() -> Path | None:
    if META.is_file():
        try:
            p = Path(json.loads(META.read_text(encoding="utf-8")).get("log") or "")
            if p.is_file():
                return p
        except Exception as _e:  # noqa: BLE001
            log(f"overnight_meta.json unreadable ({_e}) - falling back to "
                "newest overnight_*.log")
    cands = sorted(RUNS.glob("overnight_*.log"), key=lambda x: x.stat().st_mtime, reverse=True)
    return cands[0] if cands else None

def tail_text(path: Path, n: int = MAX_LOG_TAIL) -> str:
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        return "\n".join(lines[-n:])
    except Exception:
        return ""

def load_state() -> dict:
    if STATE.is_file():
        try:
            return json.loads(STATE.read_text(encoding="utf-8"))
        except Exception as _e:  # noqa: BLE001
            log(f"watch state unreadable ({_e}) - restart/pause counts and "
                "cooling deadline start from zero")
    return {"restarts": 0, "pauses": 0, "last_action": "", "fixes": []}

def save_state(st: dict) -> None:
    try:
        STATE.write_text(json.dumps(st, indent=2), encoding="utf-8")
    except Exception as _e:  # noqa: BLE001
        log(f"watch state save failed ({_e}) - this check is not remembered "
            "across a watcher restart")


def ensure_koch_ladder_force() -> None:
    """If Koch project is active and an order 3..6 is unmeasured, re-seed force file.
    Does not overwrite a non-empty force that already targets a koch_order.
    Live 2026-08-02 overnight: force was cleared after RECORD take; ladder stalled.
    """
    try:
        pj = ROOT / "project.json"
        if not pj.is_file():
            return
        d = json.loads(pj.read_text(encoding="utf-8-sig"))
        if not d.get("active"):
            return
        title = str(d.get("title") or "").lower()
        # Live 2026-08-02: "box-count" alone matched Mandelbrot projects and
        # reseeded koch_order3 force during a new inquiry. Require "koch".
        if "koch" not in title:
            return
        exp_dir = ROOT / "astra_workspace" / "paper" / "experiments"
        fp = ROOT / "tools" / ".force_next_move.txt"
        cur = ""
        if fp.is_file():
            cur = fp.read_text(encoding="utf-8").strip()
        if cur and "koch_order" in cur.lower() and "koch_curve" in cur.lower():
            return  # already on ladder
        for ord_n in (3, 4, 5, 6):
            name = f"exp_koch_order{ord_n}_box.py"
            if (exp_dir / name).is_file():
                continue
            body = (
                f"EXPERIMENT: koch_order{ord_n}_box | from astra_tools.fractals import "
                f"koch_curve, box_count_dimension; pts = koch_curve({ord_n}); "
                f"dim = box_count_dimension(pts); "
                f'print(f"koch_box_dim={{dim:.4f}} order={ord_n} n={{len(pts)}}")'
            )
            fp.parent.mkdir(parents=True, exist_ok=True)
            fp.write_text(body + "\n", encoding="utf-8")
            log(f"seeded force koch_order{ord_n}_box (missing experiment file)")
            return
    except Exception as e:
        log(f"koch ladder force skip: {e}")


def apply_safe_fixes(st: dict, text: str) -> None:
    """Cheap on-disk fixes without restart when possible."""
    ensure_koch_ladder_force()
    # Clear poison project titles that recycle rotation reasons
    try:
        pj = ROOT / "project.json"
        if pj.is_file():
            d = json.loads(pj.read_text(encoding="utf-8-sig"))
            title = str(d.get("title") or "")
            bad = (
                title.startswith("FINAL COMMAND")
                or "line of inquiry resolved" in title.lower()
                or title.startswith("DRAFT QUESTION: EXPERIMENT")
            )
            if bad and d.get("active"):
                d = {"title": "None", "step": 0, "history": [], "active": False}
                pj.write_text(json.dumps(d, indent=2), encoding="utf-8")
                st.setdefault("fixes", []).append(
                    f"{datetime.now().isoformat()} cleared poison project title"
                )
                log("cleared poison project title")
    except Exception as e:
        log(f"project clean skip: {e}")

    # If force_next points at already-named measured n, leave activate scale to handle;
    # but drop empty force files
    try:
        fp = ROOT / "tools" / ".force_next_move.txt"
        if fp.is_file() and not fp.read_text(encoding="utf-8").strip():
            fp.unlink()
    except Exception as _e:  # noqa: BLE001
        log(f"empty force_next_move cleanup skip: {_e}")

def needs_restart(text: str) -> str | None:
    if not text.strip():
        return None
    # hard faults
    if "CUDA error: out of memory" in text or "CUBLAS_STATUS" in text:
        return "cuda_oom"
    if "Neural link offline" in text and text.count("Neural link offline") >= 2:
        return "neural_offline"
    # death
    if "Traceback (most recent call last)" in text and "Error" in text[-2000:]:
        # only if process also dead — checked by caller
        pass
    # thrash rotate storm
    if text.count("PROJECT ROTATED:") >= 3 and text.count("line of inquiry resolved") >= 3:
        return "rotate_storm"
    return None

def one_check(st: dict) -> None:
    temp = gpu_temp()
    pids = find_app_pids()
    logf = latest_log()
    text = tail_text(logf) if logf else ""
    log(f"check temp={temp} pids={pids} log={logf.name if logf else None}")

    apply_safe_fixes(st, text)

    # thermal management (ignore brief load spikes; need streak)
    launched_at = float(st.get("launched_at") or 0)
    in_launch_grace = launched_at and (time.time() - launched_at) < LAUNCH_GRACE_S
    if temp is not None and temp >= HOT_C and not in_launch_grace:
        streak = int(st.get("hot_streak") or 0) + 1
        st["hot_streak"] = streak
        log(f"GPU hot {temp}C (streak {streak}/{HOT_STREAK_NEED})")
        if pids and streak >= HOT_STREAK_NEED:
            log(f"GPU sustained hot {temp}C >= {HOT_C} — shutting down Astra to cool")
            kill_app()
            st["pauses"] = int(st.get("pauses") or 0) + 1
            st["last_action"] = f"pause_hot_{temp}"
            st["cooling_until"] = time.time() + COOL_S
            st["hot_streak"] = 0
            save_state(st)
            return
        save_state(st)
    else:
        st["hot_streak"] = 0
    cooling_until = float(st.get("cooling_until") or 0)
    if cooling_until and time.time() < cooling_until:
        if temp is not None and temp <= COOL_C:
            log(f"GPU cooled to {temp}C — clearing cool wait")
            st["cooling_until"] = 0
        else:
            log(f"still cooling (until {cooling_until:.0f}, temp={temp})")
            save_state(st)
            return

    if not pids:
        time.sleep(2)
        pids = find_app_pids()
        if pids:
            log(f"app appeared during recheck pids={pids}")
            st["last_action"] = "ok_race"
            save_state(st)
            return
        reason = needs_restart(text) or "not_running"
        log(f"app not running ({reason}) — launch")
        launch_app()
        st["restarts"] = int(st.get("restarts") or 0) + 1
        st["launched_at"] = time.time()
        st["last_action"] = f"launch_{reason}"
        save_state(st)
        return

    reason = needs_restart(text)
    if reason in ("cuda_oom", "neural_offline", "rotate_storm"):
        log(f"fault {reason} — restart")
        kill_app()
        time.sleep(5)
        if reason == "cuda_oom":
            # cool a bit
            st["cooling_until"] = time.time() + 180
        launch_app()
        st["restarts"] = int(st.get("restarts") or 0) + 1
        st["launched_at"] = time.time()
        st["last_action"] = f"restart_{reason}"
        save_state(st)
        return

    # health summary from log
    if "Embeddings IN-PROCESS" in text:
        pass  # good
    if "already_measured" in text[-3000:]:
        log("note: already_measured still appearing in recent tail")
    if "PROJECT ROTATED" in text[-3000:]:
        log("note: recent project rotate in tail")
    st["last_action"] = "ok"
    save_state(st)

STOP_FILE = RUNS / "overnight_STOP"

def main():
    mode = (sys.argv[1] if len(sys.argv) > 1 else "once").lower()
    st = load_state()
    if mode == "loop":
        log("overnight loop start")
        while True:
            if STOP_FILE.is_file():
                log("STOP file present - exiting loop cleanly")
                break
            try:
                one_check(st)
            except KeyboardInterrupt:
                log("loop interrupted")
                break
            except Exception:
                log("check error: " + traceback.format_exc()[:800])
            time.sleep(CHECK_S)
    else:
        one_check(st)

if __name__ == "__main__":
    main()
