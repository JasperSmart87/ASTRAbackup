"""My own Python tools as abilities I can call by name (ASTRA_OWN_TOOLS, default on).

Prior art: Voyager's skill library (https://arxiv.org/abs/2305.16291) keeps verified, reusable
programs and calls them by name. Here the verification is Jasper's: a tool in astra_tools/ is
callable only when he approves the exact sha256 of its current source on the self-modification
panel. Any edit changes the hash and the tool waits for approval again.

Each call runs in a fresh subprocess, in a throwaway temp folder holding a COPY of astra_tools,
with a timeout, JSON in and out, capped output, sockets refused inside the child, and a check
afterwards that none of my source or approval files changed. Every failure raises OwnToolError
with a plain reason; nothing is swallowed. Every call is logged as [MYTOOL] and recorded.
"""
import ast
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time

from log import get_logger

log = get_logger("MYTOOL")
_ROOT = os.path.dirname(os.path.abspath(__file__))
_lock = threading.Lock()
OUT_CAP = 20000


class OwnToolError(RuntimeError):
    pass


def enabled():
    return os.environ.get("ASTRA_OWN_TOOLS", "1") != "0"


def tools_dir():
    return os.path.join(_ROOT, "astra_tools")


def _approvals_path():
    return os.path.join(_ROOT, "tools", "own_tools_approved.json")


def _record_path():
    return os.path.join(_ROOT, "tools", "own_tools_record.jsonl")


def timeout_s():
    return max(1.0, min(300.0, float(os.environ.get("ASTRA_OWN_TOOLS_TIMEOUT", "30"))))


def _sha(path):
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def registry():
    """Every public module in astra_tools: its functions, their arguments, a summary and the source hash."""
    out = {}
    d = tools_dir()
    for fname in sorted(os.listdir(d)):
        if not fname.endswith(".py") or fname.startswith("_"):
            continue
        path = os.path.join(d, fname)
        src = open(path, encoding="utf-8", errors="replace").read()
        entry = {"name": fname[:-3], "sha256": _sha(path), "functions": {}, "error": None}
        try:
            tree = ast.parse(src)
        except SyntaxError as error:
            entry["error"] = f"syntax error line {error.lineno}: {error.msg}"
            out[entry["name"]] = entry
            continue
        doc = ast.get_docstring(tree) or ""
        entry["summary"] = doc.strip().splitlines()[0][:160] if doc.strip() else ""
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and not node.name.startswith("_"):
                fdoc = (ast.get_docstring(node) or "").strip()
                entry["functions"][node.name] = {"args": [a.arg for a in node.args.args],
                                                 "summary": fdoc.splitlines()[0][:160] if fdoc else ""}
        out[entry["name"]] = entry
    return out


def _load_approvals():
    p = _approvals_path()
    if not os.path.exists(p):
        return {}
    with open(p, encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise OwnToolError("own_tools_approved.json is not a JSON object")
    return data


def _save_approvals(data):
    p = _approvals_path()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)
    os.replace(tmp, p)


def status():
    """For the panel: each tool, its current hash, whether that exact hash is approved, and its record."""
    reg = registry()
    appr = _load_approvals()
    rec = record_summary()
    rows = []
    for name, e in reg.items():
        a = appr.get(name) or {}
        rows.append({"name": name, "sha256": e["sha256"], "functions": e["functions"], "summary": e.get("summary", ""),
                     "error": e["error"], "approved_sha256": a.get("sha256"),
                     "approved": a.get("sha256") == e["sha256"] and not e["error"],
                     "changed_since_approval": bool(a.get("sha256")) and a.get("sha256") != e["sha256"],
                     "record": rec.get(name, {"ok": 0, "failed": 0})})
    return rows


def approve(name, sha256, by="Jasper"):
    reg = registry()
    if name not in reg:
        raise OwnToolError(f"no tool named {name!r} in astra_tools")
    if reg[name]["error"]:
        raise OwnToolError(f"{name} does not parse: {reg[name]['error']}")
    if str(sha256 or "").lower() != reg[name]["sha256"]:
        raise OwnToolError(f"{name} changed since you looked at it; refresh and approve the current version")
    with _lock:
        appr = _load_approvals()
        appr[name] = {"sha256": reg[name]["sha256"], "approved_at": time.time(), "by": str(by)[:40]}
        _save_approvals(appr)
    log.info(f"[MYTOOL] approved {name} sha256={reg[name]['sha256'][:12]} by {by}")
    return True


def revoke(name):
    with _lock:
        appr = _load_approvals()
        if name not in appr:
            raise OwnToolError(f"{name} is not approved")
        del appr[name]
        _save_approvals(appr)
    log.info(f"[MYTOOL] approval revoked for {name}")
    return True


def approved_names():
    return [r["name"] for r in status() if r["approved"]]


def schema():
    """The use_my_tool schema for a chat turn, listing only approved tools; None when none are approved."""
    if not enabled():
        return None
    rows = [r for r in status() if r["approved"]]
    if not rows:
        return None
    desc = "; ".join(f"{r['name']}: " + ", ".join(f"{fn}({', '.join(v['args'])})" for fn, v in r["functions"].items())
                     for r in rows)[:1500]
    return {"type": "function", "function": {
        "name": "use_my_tool",
        "description": ("Run one of my own approved Python tools from astra_tools in a sandbox and get its JSON result. "
                        "Approved tools: " + desc),
        "parameters": {"type": "object", "properties": {
            "tool": {"type": "string", "enum": [r["name"] for r in rows]},
            "function": {"type": "string"},
            "args": {"type": "object"}},
            "required": ["tool", "function"], "additionalProperties": False}}}


_CHILD = r'''
import json, socket, sys
def _no_net(*a, **k):
    raise PermissionError("network is not available to my own tools")
socket.socket = _no_net
socket.create_connection = _no_net
sys.path.insert(0, ".")
req = json.loads(sys.stdin.read())
import importlib
mod = importlib.import_module("astra_tools." + req["tool"])
fn = getattr(mod, req["function"])
result = fn(**(req.get("args") or {}))
def _default(o):
    try:
        import numpy as np
        if isinstance(o, np.ndarray):
            return o.tolist()
        if isinstance(o, np.generic):
            return o.item()
    except ImportError:
        pass
    return repr(o)
sys.stdout.write("\n__MYTOOL_RESULT__" + json.dumps(result, default=_default))
'''


def _guarded_snapshot():
    """Mtime and size of my source files, my tools and the approval file -- what a tool must never touch."""
    snap = {}
    for base, recurse in ((_ROOT, False), (tools_dir(), False), (os.path.join(_ROOT, "templates"), False)):
        if not os.path.isdir(base):
            continue
        for e in os.scandir(base):
            if e.is_file() and (e.name.endswith((".py", ".html", ".bat", ".ps1"))):
                st = e.stat()
                snap[e.path] = (st.st_mtime_ns, st.st_size)
    p = _approvals_path()
    if os.path.exists(p):
        st = os.stat(p)
        snap[p] = (st.st_mtime_ns, st.st_size)
    return snap


def record(name, function, ok, seconds, detail):
    os.makedirs(os.path.dirname(_record_path()), exist_ok=True)
    with open(_record_path(), "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"at": time.time(), "tool": name, "function": function, "ok": bool(ok),
                             "seconds": round(seconds, 3), "detail": str(detail)[:300]}) + "\n")


def record_summary():
    out = {}
    p = _record_path()
    if not os.path.exists(p):
        return out
    with open(p, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            s = out.setdefault(row["tool"], {"ok": 0, "failed": 0, "last": None})
            s["ok" if row["ok"] else "failed"] += 1
            s["last"] = row.get("detail")
    return out


def run(name, function, args=None):
    """Run an APPROVED tool's function in a sandboxed subprocess. Raises OwnToolError on any failure."""
    if not enabled():
        raise OwnToolError("my own tools are switched off on this run (ASTRA_OWN_TOOLS=0)")
    started = time.time()
    try:
        reg = registry()
        if name not in reg:
            raise OwnToolError(f"no tool named {name!r} in astra_tools")
        entry = reg[name]
        appr = _load_approvals().get(name) or {}
        if appr.get("sha256") != entry["sha256"]:
            raise OwnToolError(f"{name} is not approved in its current version; Jasper approves it on the panel")
        if function not in entry["functions"]:
            raise OwnToolError(f"{name} has no public function {function!r}; it has: {', '.join(entry['functions'])}")
        if args is not None and not isinstance(args, dict):
            raise OwnToolError("args must be a JSON object of keyword arguments")
        payload = json.dumps({"tool": name, "function": function, "args": args or {}})
        if len(payload) > 20000:
            raise OwnToolError("arguments too large (over 20000 characters)")
        work = tempfile.mkdtemp(prefix="astra_mytool_")
        try:
            shutil.copytree(tools_dir(), os.path.join(work, "astra_tools"),
                            ignore=shutil.ignore_patterns("__pycache__"))
            with open(os.path.join(work, "_child.py"), "w", encoding="utf-8") as fh:
                fh.write(_CHILD)
            env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("PYTHON", "ASTRA_"))}
            env.update({"HTTP_PROXY": "http://127.0.0.1:9", "HTTPS_PROXY": "http://127.0.0.1:9", "NO_PROXY": "",
                        "PYTHONDONTWRITEBYTECODE": "1", "TEMP": work, "TMP": work})
            before = _guarded_snapshot()
            try:
                proc = subprocess.run([sys.executable, "-I", "_child.py"], input=payload, capture_output=True,
                                      text=True, cwd=work, env=env, timeout=timeout_s())
            except subprocess.TimeoutExpired:
                raise OwnToolError(f"{name}.{function} timed out after {timeout_s():.0f}s and was stopped") from None
            after = _guarded_snapshot()
            changed = sorted(p for p in set(before) | set(after) if before.get(p) != after.get(p))
            if changed:
                raise OwnToolError("my own files changed while the tool ran: " + ", ".join(
                    os.path.relpath(p, _ROOT) for p in changed[:5]))
        finally:
            shutil.rmtree(work, ignore_errors=False)
        out = proc.stdout or ""
        if proc.returncode != 0:
            raise OwnToolError(f"{name}.{function} failed (exit {proc.returncode}): {(proc.stderr or '')[-800:]}")
        marker = out.rfind("\n__MYTOOL_RESULT__")
        if marker < 0:
            raise OwnToolError(f"{name}.{function} returned no result")
        printed, raw = out[:marker], out[marker + len("\n__MYTOOL_RESULT__"):]
        if len(raw) > OUT_CAP:
            raise OwnToolError(f"{name}.{function} returned {len(raw)} characters; the cap is {OUT_CAP}")
        result = {"tool": name, "function": function, "ok": True, "result": json.loads(raw),
                  "printed": printed[-2000:], "seconds": round(time.time() - started, 3)}
        record(name, function, True, time.time() - started, "ok")
        log.info(f"[MYTOOL] {name}.{function} ok in {result['seconds']}s, {len(raw)} chars")
        return result
    except OwnToolError as error:
        record(name, function, False, time.time() - started, error)
        log.warning(f"[MYTOOL] {name}.{function} FAILED: {error}")
        raise
