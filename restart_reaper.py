"""restart_reaper.py -- before a restart hands over, stop the old Discord bridge.

ASTRA_RESTART_REAP_CHILDREN (default 1, Jasper 2026-10-13). /api/restart used to
keep the bridge "for the successor"; the successor's run_astra.bat then found it
still holding bridge.lock and started none, so the OLD bridge (old code) lingered.
Now the restart asks it to stop, waits, and escalates to terminate and kill.

Only processes that are BOTH a bridge by command line (-m astra_discord or
-m astra_voice, never --check) AND anchored to her tree are touched: a pid she
recorded (bridge.json, voice.lock), an executable under ROOT, or a parent whose
executable is under ROOT (a venv launcher's real child runs the base Python).
Never this process, never its ancestors, never any other python.
"""
from __future__ import annotations

import os
import time
from typing import Any, Callable, Dict, Iterable, List, Optional, Set

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))   # C:\Astra
BRIDGE_MODULES = ("astra_discord", "astra_voice")


def enabled() -> bool:
    return os.environ.get("ASTRA_RESTART_REAP_CHILDREN", "1") != "0"


def is_bridge_cmd(cmdline: Optional[Iterable[str]]) -> bool:
    args = [str(a).strip().lower() for a in (cmdline or [])]
    if "--check" in args:
        return False
    return any(a == "-m" and i + 1 < len(args) and args[i + 1] in BRIDGE_MODULES
               for i, a in enumerate(args))


def _under(path: Optional[str], root: str) -> bool:
    if not path:
        return False
    p = os.path.normcase(os.path.abspath(path))
    r = os.path.normcase(os.path.abspath(root)).rstrip("\\/")
    return p.startswith(r + os.sep)


def recorded_pids() -> Set[int]:
    """Pids her bridge and voice process wrote down. Anchors only, never targets alone."""
    out: Set[int] = set()
    try:
        import discord_state as ds  # noqa: PLC0415
        b = ds.bridge_beat() or {}
        if type(b.get("pid")) is int and b["pid"] > 0:
            out.add(b["pid"])
        vlock = os.path.join(ds.DIR, "voice", "voice.lock")
        if os.path.exists(vlock):
            with open(vlock, "rb") as fh:
                fh.seek(8)
                raw = fh.read(16).decode("ascii", "replace").strip()
            if raw.isdigit():
                out.add(int(raw))
    except Exception:  # noqa: BLE001 -- a missing record only removes an anchor
        pass
    return out


def find_children(ps, root: str = ROOT, recorded: Iterable[int] = (),
                  me: Optional[int] = None) -> Dict[str, List[Any]]:
    me = os.getpid() if me is None else me
    recorded = set(recorded)
    protected = {me}
    try:
        protected.update(p.pid for p in ps.Process(me).parents())
    except Exception:  # noqa: BLE001
        pass
    targets, skipped = [], []
    for p in ps.process_iter(["pid", "cmdline", "exe", "ppid"]):
        info = p.info
        if info.get("pid") in protected or not is_bridge_cmd(info.get("cmdline")):
            continue
        anchored = info["pid"] in recorded or _under(info.get("exe"), root)
        if not anchored:
            try:
                parent = ps.Process(info.get("ppid"))
                anchored = _under(parent.exe(), root) or parent.pid in recorded
            except Exception:  # noqa: BLE001
                anchored = False
        (targets if anchored else skipped).append(p)
    # Their own children (an ffmpeg feeding voice) go with them.
    seen = {t.pid for t in targets}
    for t in list(targets):
        try:
            for c in t.children(recursive=True):
                if c.pid not in seen and c.pid not in protected:
                    seen.add(c.pid)
                    targets.append(c)
        except Exception:  # noqa: BLE001
            pass
    return {"targets": targets, "skipped": skipped}


def _desc(p) -> str:
    try:
        cmd = " ".join((p.info if hasattr(p, "info") and p.info else {}).get("cmdline") or p.cmdline())
    except Exception:  # noqa: BLE001
        cmd = "?"
    return f"pid {p.pid} ({cmd[:120]})"


def reap(log, ps=None, request_stop: Optional[Callable[[], Dict[str, Any]]] = None,
         wait_s: Optional[float] = None, term_wait_s: float = 3.0, kill_wait_s: float = 5.0,
         root: str = ROOT, recorded: Optional[Iterable[int]] = None) -> Dict[str, Any]:
    if ps is None:
        import psutil as ps  # noqa: PLC0415
    if wait_s is None:
        wait_s = float(os.environ.get("ASTRA_RESTART_REAP_WAIT_S", "15") or 15)
    report = {"found": [], "exited": [], "terminated": [], "killed": [], "survived": [], "skipped": []}
    log.info("[RESTART] reap: stopping the old Discord bridge/voice before the successor starts.")
    try:
        if request_stop is None:
            import discord_state as ds  # noqa: PLC0415
            request_stop = ds.request_bridge_shutdown
        asked = request_stop() or {}
        log.info(f"[RESTART] reap: graceful stop request {'sent to pid ' + str(asked.get('pid')) if asked.get('requested') else 'not sent (no fresh bridge heartbeat)'}.")
    except Exception as e:  # noqa: BLE001
        log.warning(f"[RESTART] reap: graceful stop request failed ({type(e).__name__}: {e}); escalation still follows.")
    found = find_children(ps, root=root, recorded=recorded_pids() if recorded is None else recorded)
    for p in found["skipped"]:
        report["skipped"].append(p.pid)
        log.info(f"[RESTART] reap: left alone, not anchored under {root}: {_desc(p)}")
    targets = found["targets"]
    if not targets:
        log.info("[RESTART] reap: no bridge or voice process found; nothing to stop.")
        return report
    for p in targets:
        report["found"].append(p.pid)
        log.info(f"[RESTART] reap: found {_desc(p)}")
    gone, alive = ps.wait_procs(targets, timeout=wait_s)
    for p in gone:
        report["exited"].append(p.pid)
        log.info(f"[RESTART] reap: pid {p.pid} exited by itself.")
    if alive:
        for p in alive:
            log.warning(f"[RESTART] reap: {_desc(p)} still running after {wait_s:.0f}s; terminating.")
            try:
                p.terminate()
            except Exception as e:  # noqa: BLE001
                log.warning(f"[RESTART] reap: terminate pid {p.pid} failed: {type(e).__name__}")
        gone, alive = ps.wait_procs(alive, timeout=term_wait_s)
        for p in gone:
            report["terminated"].append(p.pid)
            log.warning(f"[RESTART] reap: terminated pid {p.pid}.")
    if alive:
        for p in alive:
            log.warning(f"[RESTART] reap: {_desc(p)} ignored terminate; killing.")
            try:
                p.kill()
            except Exception as e:  # noqa: BLE001
                log.warning(f"[RESTART] reap: kill pid {p.pid} failed: {type(e).__name__}")
        gone, alive = ps.wait_procs(alive, timeout=kill_wait_s)
        for p in gone:
            report["killed"].append(p.pid)
            log.warning(f"[RESTART] reap: KILLED pid {p.pid}.")
        for p in alive:
            report["survived"].append(p.pid)
            log.error(f"[RESTART] reap: could NOT stop pid {p.pid}; the successor's bridge will refuse to start while it holds bridge.lock.")
    log.info(f"[RESTART] reap done: exited {report['exited']}, terminated {report['terminated']}, "
             f"killed {report['killed']}, survived {report['survived']}.")
    return report
