"""A real fence around my experiment code (ASTRA_EXPERIMENT_GUARD, default 0 = off; set 1 to turn it on).

Before this, an EXPERIMENT ran as plain Python with my whole environment
(tokens included), in my workspace, with only a 60 s timeout: nothing stopped
it deleting files, writing over my state, starting programs or using the
network. Prior art in this codebase: own_tools.py already refuses sockets and
strips the environment for approved tools; this applies the same idea to
experiments, plus file and process limits.

Inside the child, a Python audit hook (PEP 578) refuses:
  * writes, deletes, renames, chmods and new folders outside the write roots
    (paper/ in my workspace, a private temp folder, and NEW files or plain data
    files directly in the workspace top level);
  * starting processes (subprocess, os.system, exec/spawn, startfile, kill);
  * network (socket connect/bind/DNS);
  * reading secrets (.env, tokens, keys, credentials) and the logs folder.
Reading my code and data stays allowed, read-only, because my instruments
(astra_tools.body and friends) read them on purpose.
The parent also drops secret-looking variables from the child's environment.
A refusal raises PermissionError with a plain reason, which my experiment
fix-loop sees like any other error. ASTRA_EXPERIMENT_GUARD=0: the old run.

Limits, said plainly: this is a Python-level fence, not an OS sandbox. Native
code (ctypes, compiled extensions) can step around an audit hook. It stops the
ordinary ways Python code does damage, which is what my experiments write.
"""
from __future__ import annotations

import os
import re
import tempfile

_ROOT = os.path.dirname(os.path.abspath(__file__))
_SECRET_ENV = re.compile(r"TOKEN|SECRET|PASSW|API_?KEY|_KEY$|CREDENTIAL|COOKIE|SESSION|DISCORD|OPENAI|ANTHROPIC|HF_", re.I)


def enabled() -> bool:
    return os.environ.get("ASTRA_EXPERIMENT_GUARD", "0") == "1"   # default OFF by Jasper's choice (2026-10-14); 1 turns the fence on


def applies_to(path: str, workspace: str) -> bool:
    """Guard scripts that live in my workspace (where EXPERIMENT writes them)."""
    try:
        ws = os.path.abspath(workspace or "")
        return bool(ws) and os.path.commonpath([ws, os.path.abspath(path)]) == ws
    except ValueError:
        return False


def child_env(env: dict, workspace: str) -> dict:
    """The child's environment: secrets out, guard settings in."""
    out = {k: v for k, v in env.items() if not _SECRET_ENV.search(k)}
    tmp = tempfile.mkdtemp(prefix="astra_exp_")
    out["ASTRA_GUARD_WORKSPACE"] = os.path.abspath(workspace)
    out["ASTRA_GUARD_ROOT"] = _ROOT
    out["ASTRA_GUARD_TMP"] = tmp
    out["TMP"] = out["TEMP"] = out["TMPDIR"] = tmp
    out["MPLCONFIGDIR"] = tmp
    out["PYTHONDONTWRITEBYTECODE"] = "1"
    return out


# Runs first in the child, before my experiment's code. Plain text so it can be
# passed with -c; reads its settings from the environment child_env() set.
PRELUDE = r'''
import os as _g_os, sys as _g_sys
def _g_install():
    nc = lambda p: _g_os.path.normcase(_g_os.path.abspath(p))
    ws = nc(_g_os.environ["ASTRA_GUARD_WORKSPACE"]); root = nc(_g_os.environ["ASTRA_GUARD_ROOT"])
    tmp = nc(_g_os.environ["ASTRA_GUARD_TMP"])
    paper = _g_os.path.join(ws, "paper")
    logs = _g_os.path.join(root, "logs")
    data_ext = (".csv", ".png", ".jpg", ".svg", ".txt", ".npy", ".npz", ".ply", ".pdf", ".md")
    secret = ("token", "secret", "credential", "password", ".env", ".key", ".pem", "cookie")
    _g_sys.dont_write_bytecode = True
    def inside(p, base):
        try:
            return _g_os.path.commonpath([p, base]) == base
        except ValueError:
            return False
    def may_write(p):
        p = nc(p)
        if inside(p, paper) or inside(p, tmp):
            return True
        if _g_os.path.dirname(p) == ws:
            return (not _g_os.path.exists(p)) or p.endswith(data_ext)
        return False
    def deny(what):
        raise PermissionError("EXPERIMENT GUARD: " + what + " is not allowed in an experiment")
    procs = ("subprocess.Popen", "os.system", "os.exec", "os.spawn", "os.posix_spawn",
             "os.startfile", "os.kill", "os.fork", "_winapi.CreateProcess", "pty.spawn")
    nets = ("socket.connect", "socket.bind", "socket.getaddrinfo", "socket.sendto",
            "socket.gethostbyname", "socket.getnameinfo")
    paths1 = ("os.remove", "os.rmdir", "os.mkdir", "os.chmod", "os.truncate", "shutil.rmtree",
              "os.utime", "os.chown")
    def hook(event, args):
        if event == "open":
            path = args[0] if args else None
            if not isinstance(path, (str, bytes)) or isinstance(path, bytes):
                return
            mode = args[1] if len(args) > 1 else None
            flags = args[2] if len(args) > 2 and isinstance(args[2], int) else 0
            wflags = _g_os.O_WRONLY | _g_os.O_RDWR | _g_os.O_CREAT | _g_os.O_TRUNC | _g_os.O_APPEND
            writing = (isinstance(mode, str) and any(c in mode for c in "wax+")) or bool(flags & wflags)
            if writing and not may_write(path):
                deny("writing " + str(path))
            low = nc(path).lower()
            base = _g_os.path.basename(low)
            mine = inside(nc(path), root) or inside(nc(path), ws)
            if inside(nc(path), logs) or (mine and not base.endswith(".py")
                                          and any(s in base for s in secret)):
                deny("reading " + str(path))
            return
        if event in paths1:
            p = args[0] if args else None
            if isinstance(p, str) and not may_write(p):
                deny(event + " on " + p)
            elif not isinstance(p, str):
                deny(event)
            return
        if event in ("os.rename", "os.replace", "os.link", "os.symlink", "shutil.move", "shutil.copyfile"):
            for p in args[:2]:
                if isinstance(p, str) and not may_write(p) and event != "shutil.copyfile":
                    deny(event + " on " + p)
            if event == "shutil.copyfile" and len(args) > 1 and isinstance(args[1], str) and not may_write(args[1]):
                deny("copying onto " + args[1])
            return
        if event.startswith(procs):
            deny("starting a program (" + event + ")")
        if event.startswith(nets):
            deny("network access (" + event + ")")
        if event.startswith("winreg.") and "Open" not in event and "Query" not in event:
            deny("changing the registry (" + event + ")")
    _g_sys.addaudithook(hook)
_g_install()
del _g_install
'''
