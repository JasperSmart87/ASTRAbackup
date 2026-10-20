#!/usr/bin/env python3
"""self_edit_watchdog.py -- watches the boot that loads one of my self-edits.

Batch 20261015-1708-selfedit-lifecycle (ASTRA_LIFECYCLE_AUTO_ROLLBACK, default 0).
A separate, detached process started by self_edit_lifecycle just before I ask for
my own restart, so it survives the restart it is watching. Standard library only.

  1. wait for the old process to exit (when given its pid);
  2. a boot counts once a new 'wake' row is in sleep_ledger.jsonl AND the health
     endpoint answers 200 within ASTRA_LIFECYCLE_BOOT_TIMEOUT_S (300);
  3. watch ASTRA_LIFECYCLE_BOOT_WINDOW_S (180): ERROR lines / tracebacks in my log
     since the restart (over ASTRA_LIFECYCLE_BOOT_MAX_ERRORS, default 0), a traceback
     naming the edited file, the health endpoint going away, or a crash loop (two
     unclean wakes) all count as an unhealthy boot;
  4. unhealthy -> restore the pre-edit bytes (only if the file is still exactly the
     edit), commit that one path, restart ONCE more (via /api/restart if I am up;
     if I am down, run_astra.bat's own crash relaunch loads the restored file) and
     watch again; a second unhealthy boot trips the breaker and tells Jasper.
     Never a third restart. Never touches run_astra.bat or thermal.

This file is on the pinned deny list: readable, never self-editable.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Tuple


def load_lifecycle(root: str):
    path = os.path.join(root, "self_edit_lifecycle.py")
    spec = importlib.util.spec_from_file_location("astra_self_edit_lifecycle", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def say(msg: str) -> None:
    print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] [WATCHDOG] {msg}", flush=True)


def setting(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, "") or default)
    except ValueError:
        say(f"{name} is not a number; using {default}")
        return float(default)


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000, False, int(pid))   # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        ok = k.GetExitCodeProcess(h, ctypes.byref(code))
        k.CloseHandle(h)
        return bool(ok) and code.value == 259      # STILL_ACTIVE
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def health(url: str, timeout: float = 5.0) -> bool:
    path = os.environ.get("ASTRA_LIFECYCLE_HEALTH_PATH", "/api/continuity/state")
    try:
        with urllib.request.urlopen(url + path, timeout=timeout) as r:
            return r.status == 200
    except Exception as exc:  # noqa: BLE001
        say(f"health {path}: {type(exc).__name__}")
        return False


def wakes_since(root: str, t0: float) -> List[Dict[str, Any]]:
    path = os.environ.get("ASTRA_LIFECYCLE_SLEEP_LEDGER") or os.path.join(root, "sleep_ledger.jsonl")
    out = []
    if not os.path.isfile(path):
        return out
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if row.get("event") == "wake" and float(row.get("ts") or 0) > t0:
                out.append(row)
    return out


def log_since(path: str, offset: int) -> List[str]:
    """Lines appended to my log since `offset` (handles one rotation)."""
    chunks: List[str] = []
    try:
        size = os.path.getsize(path)
    except OSError:
        return chunks
    if size < offset and os.path.isfile(path + ".1"):
        with open(path + ".1", "r", encoding="utf-8", errors="replace") as fh:
            fh.seek(offset)
            chunks.append(fh.read())
        offset = 0
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        fh.seek(min(offset, size))
        chunks.append(fh.read())
    return "".join(chunks).splitlines()


def boot_problems(lines: List[str], target: str, max_errors: int) -> List[str]:
    errs = [ln for ln in lines if "] ERROR [" in ln]
    tbs = [i for i, ln in enumerate(lines) if "Traceback (most recent call last)" in ln]
    base = os.path.basename(target.replace("\\", "/"))
    probs = []
    for i in tbs:
        block = lines[i:i + 40]
        if any(re.search(r'File ".*[\\/]' + re.escape(base) + r'"', b) for b in block):
            probs.append(f"traceback through {base}: {' | '.join(block[-2:])[:240]}")
            break
    if len(errs) + len(tbs) > max_errors:
        first = (errs[0] if errs else lines[tbs[0]])[:200]
        probs.append(f"{len(errs)} ERROR line(s) and {len(tbs)} traceback(s) since the restart "
                     f"(allowed {max_errors}); first: {first}")
    return probs


def watch_boot(*, root: str, url: str, log: str, offset: int, since: float, target: str,
               old_pid: int = 0, health_fn: Callable[[str], bool] = health,
               sleep: Callable[[float], None] = time.sleep) -> Tuple[bool, str]:
    """(healthy, why). Blocks for up to timeout + window."""
    timeout = setting("ASTRA_LIFECYCLE_BOOT_TIMEOUT_S", 300)
    window = setting("ASTRA_LIFECYCLE_BOOT_WINDOW_S", 180)
    max_err = int(setting("ASTRA_LIFECYCLE_BOOT_MAX_ERRORS", 0))
    poll = setting("ASTRA_LIFECYCLE_POLL_S", 3)
    if old_pid:
        t_end = time.time() + 120
        while pid_alive(old_pid) and time.time() < t_end:
            sleep(poll)
        if pid_alive(old_pid):
            return False, f"restart_not_observed: old process {old_pid} still running after 120 s"
    deadline = time.time() + timeout
    up = False
    while time.time() < deadline:
        w = wakes_since(root, since)
        if sum(1 for r in w if r.get("prev_end") == "unclean") >= 2:
            return False, f"crash loop: {len(w)} wakes since the restart, unclean ends"
        if w and health_fn(url):
            up = True
            break
        sleep(poll)
    if not up:
        return False, f"no healthy boot within {timeout:.0f} s (wakes seen: {len(wakes_since(root, since))})"
    say("boot is up; watching the boot window")
    w_end = time.time() + window
    misses = 0
    while time.time() < w_end:
        sleep(poll)
        if health_fn(url):
            misses = 0
        else:
            misses += 1
            if misses >= 3:
                return False, "health endpoint stopped answering during the boot window"
        w = wakes_since(root, since)
        if sum(1 for r in w if r.get("prev_end") == "unclean") >= 2:
            return False, f"crash loop: {len(w)} wakes since the restart"
    probs = boot_problems(log_since(log, offset), target, max_err)
    if probs:
        return False, "; ".join(probs)
    return True, f"healthy boot; {window:.0f} s window clean"


def _git(root: str, *args: str) -> Tuple[int, str]:
    r = subprocess.run(["git", "-C", root, *args], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=120)
    return r.returncode, (r.stdout or r.stderr or "").strip()


def rollback(lc, rec: Dict[str, Any], root: str) -> Tuple[bool, str]:
    """Restore the session's pre-edit bytes for exactly the edited file, then commit that path."""
    target = str(rec.get("target") or "")
    path = os.path.join(root, *target.replace("\\", "/").split("/"))
    pre = os.path.join(lc.lc_dir(), "records", f"{rec['id']}.before")
    if not os.path.isfile(pre):
        return False, "no pre-edit bytes saved for this record"
    with open(pre, "rb") as fh:
        before = fh.read()
    if rec.get("before_sha") and lc.sha_bytes(before) != rec["before_sha"]:
        return False, "saved pre-edit bytes fail their sha check"
    with open(path, "rb") as fh:
        cur = fh.read()
    if lc.sha_bytes(cur) == lc.sha_bytes(before):
        return True, "file already holds the pre-edit bytes"
    if rec.get("after_sha") and lc.sha_bytes(cur) != rec["after_sha"]:
        return False, (f"{target} changed after the edit (sha {lc.sha_bytes(cur)[:12]} is not the edit "
                       f"{str(rec['after_sha'])[:12]}); not overwriting someone else's change")
    tmp = path + ".lifecycle-rollback.tmp"
    with open(tmp, "wb") as fh:
        fh.write(before)
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)
    with open(path, "rb") as fh:
        if lc.sha_bytes(fh.read()) != lc.sha_bytes(before):
            return False, "restore did not verify"
    msg = "restored pre-edit bytes"
    rc, _ = _git(root, "rev-parse", "--is-inside-work-tree")
    if rc == 0:
        rc, _ = _git(root, "ls-files", "--error-unmatch", "--", target)
        if rc == 0:
            rc, out = _git(root, "commit", "--only", "--no-verify", "-m",
                           f"[lifecycle-rollback] {target}: unhealthy boot after self-edit {rec['id']}",
                           "--", target)
            msg += "; committed" if rc == 0 else f"; git commit failed ({out[:160]}), file restored anyway"
    return True, msg


def run(args, *, health_fn: Callable[[str], bool] = health, post: Optional[Callable] = None,
        sleep: Callable[[float], None] = time.sleep) -> str:
    lc = load_lifecycle(args.root)
    os.environ["ASTRA_LIFECYCLE_DIR"] = args.dir
    lock = os.path.join(args.dir, "watchdog.lock")
    with lc.FileLock(lock, timeout=5.0, stale=3600.0):
        rec = lc.load_record(args.record)
        if rec is None:
            say(f"no record {args.record}")
            return "no_record"
        since = float(rec.get("restart_requested_at") or time.time())
        ok, why = watch_boot(root=args.root, url=args.url, log=args.log, offset=args.log_offset,
                             since=since, target=rec.get("target") or "", old_pid=args.old_pid,
                             health_fn=health_fn, sleep=sleep)
        say(f"first boot: {'healthy' if ok else 'UNHEALTHY'}: {why}")
        if ok:
            lc.update_record(rec["id"], lambda r: (r.__setitem__("boot_ok_at", time.time()),
                                                   lc.event(r, "booted_ok", why, outcome="booted_ok")))
            return "booted_ok"
        if why.startswith("restart_not_observed"):
            lc.update_record(rec["id"], lambda r: lc.event(r, "accepted", why, outcome="retry"))
            return "restart_not_observed"
        done, how = rollback(lc, rec, args.root)
        if not done:
            lc.update_record(rec["id"], lambda r: (r.__setitem__("boot_problem", why),
                                                   lc.event(r, "rollback_refused", f"{why} | rollback refused: {how}",
                                                            outcome="failure")))
            lc.trip_breaker(f"unhealthy boot after self-edit {rec['id']} on {rec.get('target')} and the "
                            f"automatic rollback refused: {how}")
            return "rollback_refused"
        lc.update_record(rec["id"], lambda r: (r.__setitem__("boot_problem", why),
                                               lc.event(r, "rolled_back", f"{why} | {how}", outcome="failure")))
        lc.breaker_note("rolled_back", lc.load_record(rec["id"]), why)
        # one more restart, never a third
        t1 = time.time()
        lp_off = os.path.getsize(args.log) if os.path.exists(args.log) else 0
        lc.note_restart()
        if health_fn(args.url):
            posted, body = (post or lc.http_post)(args.url + "/api/restart",
                                                  {"by": f"self-edit watchdog rollback {rec['id']}"})
            say(f"rollback restart requested: {posted} {body[:120]}")
        else:
            say("I am down; run_astra.bat's crash relaunch loads the restored file")
        ok2, why2 = watch_boot(root=args.root, url=args.url, log=args.log, offset=lp_off, since=t1,
                               target=rec.get("target") or "", old_pid=0, health_fn=health_fn, sleep=sleep)
        say(f"boot after rollback: {'healthy' if ok2 else 'UNHEALTHY'}: {why2}")
        if ok2:
            lc.update_record(rec["id"], lambda r: lc.event(r, "rolled_back_ok", f"old version booted: {why2}",
                                                           outcome="rolled_back"))
            return "rolled_back_ok"
        lc.update_record(rec["id"], lambda r: lc.event(r, "rollback_boot_failed",
                                                       f"still unhealthy after the rollback: {why2}", outcome="failure"))
        lc.breaker_note("rollback_boot_failed", lc.load_record(rec["id"]), why2)
        lc.trip_breaker(f"still unhealthy after rolling back self-edit {rec['id']} ({rec.get('target')}): "
                        f"{why2}. No further restarts from me.")
        return "rollback_boot_failed"


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="ASTRA self-edit boot watchdog")
    ap.add_argument("--record", required=True)
    ap.add_argument("--dir", required=True)
    ap.add_argument("--root", required=True)
    ap.add_argument("--url", required=True)
    ap.add_argument("--log", required=True)
    ap.add_argument("--log-offset", type=int, default=0)
    ap.add_argument("--old-pid", type=int, default=0)
    ap.add_argument("--mode", default="watch")
    a = ap.parse_args(argv)
    try:
        say(f"result: {run(a)}")
    except Exception as exc:  # noqa: BLE001
        say(f"watchdog crashed: {type(exc).__name__}: {exc}")
        raise
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
