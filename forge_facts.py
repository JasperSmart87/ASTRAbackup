"""forge_facts.py - facts about my own tools and my own errors, derived, never canned.

Every function here reads the real astra_tools source (AST, no import), the
real installed libraries (in a child process with my own python), or the
real traceback of the script I just ran, and returns what is TRUE about
them. Nothing in here invents a hint: if a fact cannot be measured the
function returns "" and says nothing.

Switches (default 1; 0 = the caller keeps its exact old behaviour):
  ASTRA_SYMBOL_HOME       a missing astra_tools.X whose imported names DO exist
                          elsewhere in astra_tools names that module (2026-10-14
                          22:05-22:32 koch_curve lived in fractals all along).
  ASTRA_TOOL_KWARG_GUARD  calls into astra_tools with keywords/positional
                          counts the real def does not accept (21:06 axis=).
  ASTRA_TOOL_SIGNATURES   signature listings instead of bare names.
  ASTRA_ERROR_FACTS       ImportError / ModuleNotFoundError / AttributeError /
                          TypeError facts measured from the real library
                          (21:37 scipy.spatial ConnectedComponents).
  ASTRA_JSON_COMMAND      a FINAL COMMAND written as a JSON object is read as
                          the verb it names (21:30 ACTION, 21:53, 22:26 FILE).
  ASTRA_SIG_HINT_PUBLIC_DEFAULTS
                          signature hints show a real default value (or a public
                          / builtin name), never a private module name such as
                          _K_MAX_DEFAULT (2 Dec 2026, step chain af9db69e925a).
                          "0" restores ast.unparse of the default as written.
"""
from __future__ import annotations

import ast
import difflib
import json
import os
import re
import subprocess
import sys
from typing import Dict, List, Optional, Tuple

try:
    from log import get_logger
    log = get_logger("FORGE_FACTS")
except Exception:  # noqa: BLE001  (tests outside the app)
    import logging
    log = logging.getLogger("FORGE_FACTS")


def on(name: str) -> bool:
    return os.environ.get(name, "1") != "0"


# ------------------------------------------------------------------ AST side
def _parse(path: str):
    with open(path, "r", encoding="utf-8-sig", errors="replace") as fh:
        return ast.parse(fh.read())


# ASTRA_SIG_HINT_PUBLIC_DEFAULTS (Wren, 2 Dec 2026; default on, "0" = ast.unparse as written).
_PRIVATE_NAME = re.compile(r"\b_[A-Za-z_]\w*")
_ENV_CACHE: Dict[str, Dict[str, ast.AST]] = {}


def _sig_hint_public_defaults_on() -> bool:
    return os.environ.get("ASTRA_SIG_HINT_PUBLIC_DEFAULTS", "1") != "0"


def _bind_assign(tree: ast.AST) -> Dict[str, ast.AST]:
    """Top-level name -> value AST, so a default alias can be shown as its value."""
    env: Dict[str, ast.AST] = {}
    for node in getattr(tree, "body", []) or []:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            env[node.targets[0].id] = node.value
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value is not None:
            env[node.target.id] = node.value
    return env


def module_bindings(tools_dir: str, module: str) -> Dict[str, ast.AST]:
    path = os.path.join(tools_dir or "", module + ".py")
    if not tools_dir or not os.path.isfile(path):
        return {}
    key = os.path.abspath(path)
    cached = _ENV_CACHE.get(key)
    if cached is not None:
        return cached
    try:
        env = _bind_assign(_parse(path))
    except Exception:  # noqa: BLE001
        env = {}
    _ENV_CACHE[key] = env
    return env


def _hint_default(node: ast.AST, env: Optional[Dict[str, ast.AST]] = None,
                  seen: Optional[set] = None) -> Optional[str]:
    """A literal or public/builtin name for a hint. Never a private module name."""
    env = env or {}
    seen = set() if seen is None else seen
    if isinstance(node, ast.Constant):
        return ast.unparse(node)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        inner = _hint_default(node.operand, env, seen)
        if inner is None:
            return None
        return ("-" if isinstance(node.op, ast.USub) else "") + inner.lstrip("+")
    if isinstance(node, ast.Name):
        if node.id in ("None", "True", "False"):
            return node.id
        if node.id.startswith("_"):
            if node.id in seen or node.id not in env:
                return None
            seen.add(node.id)
            return _hint_default(env[node.id], env, seen)
        if node.id in env:
            val = _hint_default(env[node.id], env, seen)
            return val if val is not None else node.id
        try:
            builtins_ns = __builtins__ if isinstance(__builtins__, dict) else vars(__builtins__)
        except Exception:  # noqa: BLE001
            builtins_ns = {}
        return node.id if node.id in builtins_ns else None
    if isinstance(node, ast.Attribute):
        text = ast.unparse(node)
        return None if _PRIVATE_NAME.search(text) else text
    if isinstance(node, ast.Call):
        # Sentinel/wrapper constructors: _KMaxDefault(7) -> 7
        if len(node.args) == 1 and not node.keywords:
            inner = _hint_default(node.args[0], env, seen)
            if inner is not None:
                return inner
        text = ast.unparse(node)
        return None if _PRIVATE_NAME.search(text) else text
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        parts = []
        for elt in node.elts:
            p = _hint_default(elt, env, seen)
            if p is None:
                return None
            parts.append(p)
        if isinstance(node, ast.Tuple):
            return "(" + ", ".join(parts) + ("," if len(parts) == 1 else "") + ")"
        if isinstance(node, ast.Set):
            return "{" + ", ".join(parts) + "}"
        return "[" + ", ".join(parts) + "]"
    if isinstance(node, ast.Dict):
        items = []
        for key, val in zip(node.keys, node.values):
            if key is None:
                return None
            ks, vs = _hint_default(key, env, seen), _hint_default(val, env, seen)
            if ks is None or vs is None:
                return None
            items.append(f"{ks}: {vs}")
        return "{" + ", ".join(items) + "}"
    try:
        text = ast.unparse(node)
    except Exception:  # noqa: BLE001
        return None
    return None if _PRIVATE_NAME.search(text) else text


def _default_text(node: ast.AST, env: Optional[Dict[str, ast.AST]] = None) -> str:
    if not _sig_hint_public_defaults_on():
        try:
            return ast.unparse(node)
        except Exception:  # noqa: BLE001
            return "..."
    text = _hint_default(node, env)
    if text is not None:
        return text
    try:
        raw = ast.unparse(node)
    except Exception:  # noqa: BLE001
        return "..."
    return "..." if _PRIVATE_NAME.search(raw) else raw


def public_signature_text(text: str) -> str:
    """Sanitize an inspect.signature() string the same way as an AST hint."""
    if not _sig_hint_public_defaults_on() or not _PRIVATE_NAME.search(text or ""):
        return text
    try:
        mod = ast.parse("def " + str(text or "f()").lstrip() + ":\n pass")
        fn = next(n for n in mod.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)))
        return _sig(fn, env=None)
    except Exception:  # noqa: BLE001
        return _PRIVATE_NAME.sub("...", text)


def _sig(node, env: Optional[Dict[str, ast.AST]] = None) -> str:
    """Render a def's real parameter list from its AST."""
    a = node.args
    parts: List[str] = []
    pos = list(getattr(a, "posonlyargs", [])) + list(a.args)
    defaults = [None] * (len(pos) - len(a.defaults)) + list(a.defaults)
    for arg, d in zip(pos, defaults):
        s = arg.arg
        if d is not None:
            s += "=" + _default_text(d, env)
        parts.append(s)
    if a.vararg:
        parts.append("*" + a.vararg.arg)
    elif a.kwonlyargs:
        parts.append("*")
    for arg, d in zip(a.kwonlyargs, a.kw_defaults):
        s = arg.arg
        if d is not None:
            s += "=" + _default_text(d, env)
        parts.append(s)
    if a.kwarg:
        parts.append("**" + a.kwarg.arg)
    return f"{node.name}({', '.join(parts)})"


def module_defs(tools_dir: str, module: str) -> Dict[str, ast.AST]:
    """Public top-level defs/classes of one real astra_tools module."""
    path = os.path.join(tools_dir or "", module + ".py")
    if not tools_dir or not os.path.isfile(path):
        return {}
    try:
        tree = _parse(path)
    except Exception as e:  # noqa: BLE001
        log.debug(f"[FORGE_FACTS] cannot parse {path}: {type(e).__name__}: {e}")
        return {}
    out = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) \
                and not node.name.startswith("_"):
            out[node.name] = node
    return out


def _class_sig(node: ast.ClassDef, env: Optional[Dict[str, ast.AST]] = None) -> str:
    for b in node.body:
        if isinstance(b, ast.FunctionDef) and b.name == "__init__":
            s = _sig(b, env)
            return node.name + "(" + s.split("(", 1)[1].replace("self, ", "", 1).replace("self)", ")")
    return node.name + "()"


def signature_of(node, env: Optional[Dict[str, ast.AST]] = None) -> str:
    return _class_sig(node, env) if isinstance(node, ast.ClassDef) else _sig(node, env)


def tool_modules(tools_dir: str) -> List[str]:
    if not tools_dir or not os.path.isdir(tools_dir):
        return []
    return sorted(f[:-3] for f in os.listdir(tools_dir)
                  if f.endswith(".py") and not f.startswith("_"))


def signatures(tools_dir: str, module: str) -> List[str]:
    env = module_bindings(tools_dir, module)
    return [signature_of(n, env) for n in module_defs(tools_dir, module).values()]


def signature_listing(tools_dir: str, modules: Optional[List[str]] = None,
                      per_module: int = 12) -> str:
    """One line per real module: `astra_tools.m: f(a, b=1), g(x)`."""
    lines = []
    for m in (modules or tool_modules(tools_dir)):
        sigs = signatures(tools_dir, m)
        if not sigs:
            continue
        more = f" (+{len(sigs) - per_module} more)" if len(sigs) > per_module else ""
        lines.append(f"astra_tools.{m}: {', '.join(sigs[:per_module])}{more}")
    return "\n".join(lines)


def symbol_homes(tools_dir: str, name: str) -> List[Tuple[str, str]]:
    """Every real module that defines `name`, with its real signature."""
    homes = []
    for m in tool_modules(tools_dir):
        node = module_defs(tools_dir, m).get(name)
        if node is not None:
            homes.append((m, signature_of(node, module_bindings(tools_dir, m))))
    return homes


def _imports_from_missing(body: str, real: set) -> Dict[str, List[str]]:
    """{missing_module: [names imported from it]} read from the script."""
    out: Dict[str, List[str]] = {}
    try:
        tree = ast.parse(body or "")
    except SyntaxError:
        for m in re.finditer(r"from\s+astra_tools\.(\w+)\s+import\s+([\w ,]+)", body or ""):
            if m.group(1) not in real:
                out.setdefault(m.group(1), []).extend(
                    n.strip().split(" as ")[0] for n in m.group(2).split(",") if n.strip())
        return out
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("astra_tools."):
            mod = node.module.split(".", 2)[1]
            if mod not in real:
                out.setdefault(mod, []).extend(a.name for a in node.names if a.name != "*")
    return out


def symbol_home_note(tools_dir: str, body: str, workspace: str = "") -> str:
    """When I import names from an astra_tools module that does not exist,
    say where those names REALLY live (if anywhere) and whether a file of
    that name is sitting in my workspace where experiments cannot import it.
    Returns "" when there is nothing true to add."""
    if not on("ASTRA_SYMBOL_HOME"):
        return ""
    real = set(tool_modules(tools_dir)) | {"__init__"}
    wanted = _imports_from_missing(body, real)
    if not wanted:
        return ""
    lines: List[str] = []
    for mod, names in sorted(wanted.items()):
        found, missing = [], []
        for n in names:
            h = symbol_homes(tools_dir, n)
            (found if h else missing).append((n, h))
        for n, h in found:
            m, s = h[0]
            lines.append(
                f"[SYMBOL HOME] `astra_tools.{mod}` is not a module, but `{n}` "
                f"already exists: astra_tools.{m}.{s}. Change the import to "
                f"`from astra_tools.{m} import {n}` and call it with those "
                f"parameters - do NOT FORGE a duplicate.")
        if missing and found:
            lines.append(
                "Still missing (FORGE into an existing module or a new one): "
                + ", ".join(n for n, _ in missing))
        shadow = os.path.join(workspace or "", "astra_tools", mod + ".py")
        if workspace and os.path.isfile(shadow):
            lines.append(
                f"Note: {shadow} exists, but that is my WORKSPACE copy; "
                f"experiments import astra_tools from the project kit "
                f"({tools_dir}), so that file is never imported.")
    return "\n".join(lines)


def _takers(tools_dir: str, target: Tuple[str, str], bad: List[str]) -> List[str]:
    """ASTRA_REAL_CALL: for each keyword the called def lacks, the real astra_tools functions that take it
    (same module first, then the other modules), with their real parameters. Read from the tools' AST."""
    out: List[str] = []
    mods = [target[0]] + [m for m in tool_modules(tools_dir) if m != target[0]]
    for b in bad:
        hits = []
        for m in mods:
            for name, d in module_defs(tools_dir, m).items():
                if isinstance(d, ast.ClassDef) or (m, name) == tuple(target):
                    continue
                a = d.args
                names = [x.arg for x in list(getattr(a, "posonlyargs", [])) + list(a.args) + list(a.kwonlyargs)]
                if b in names:
                    near = difflib.SequenceMatcher(None, target[1], name).ratio()
                    hits.append((m != target[0], -near, f"{_sig(d, module_bindings(tools_dir, m))} [astra_tools.{m}]"))
        hits = [h[2] for h in sorted(hits)]   # same module, closest name to the one called, first
        if hits:
            shown = ", ".join(hits[:6]) + (f" (+{len(hits) - 6} more)" if len(hits) > 6 else "")
            out.append(f"`{b}` is taken by: {shown}.")
    return out


def kwarg_issues(tools_dir: str, body: str) -> str:
    """Calls into my own astra_tools functions that the real def would reject
    with TypeError. Derived from the script's AST and the tool's AST."""
    if not on("ASTRA_TOOL_KWARG_GUARD"):
        return ""
    try:
        tree = ast.parse(body or "")
    except SyntaxError:
        return ""
    bound: Dict[str, Tuple[str, str]] = {}       # local name -> (module, def)
    mods: Dict[str, str] = {}                    # alias -> module
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("astra_tools."):
            m = node.module.split(".", 2)[1]
            for a in node.names:
                bound[a.asname or a.name] = (m, a.name)
        elif isinstance(node, ast.ImportFrom) and node.module == "astra_tools":
            for a in node.names:
                mods[a.asname or a.name] = a.name
        elif isinstance(node, ast.Import):
            for a in node.names:
                if a.name.startswith("astra_tools."):
                    mods[a.asname or a.name] = a.name.split(".", 2)[1]
    issues: List[str] = []
    seen = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        f = node.func
        target = None
        if isinstance(f, ast.Name) and f.id in bound:
            target = bound[f.id]
        elif isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id in mods:
            target = (mods[f.value.id], f.attr)
        if not target:
            continue
        d = module_defs(tools_dir, target[0]).get(target[1])
        if d is None or isinstance(d, ast.ClassDef):
            continue
        a = d.args
        if a.kwarg is not None:
            continue
        params = [x.arg for x in list(getattr(a, "posonlyargs", [])) + list(a.args)]
        kwonly = [x.arg for x in a.kwonlyargs]
        bad = [k.arg for k in node.keywords if k.arg and k.arg not in params + kwonly]
        npos = sum(1 for x in node.args if not isinstance(x, ast.Starred))
        too_many = a.vararg is None and npos > len(params)
        if not bad and not too_many:
            continue
        key = (target, tuple(bad), too_many)
        if key in seen:
            continue
        seen.add(key)
        sig = _sig(d, module_bindings(tools_dir, target[0]))
        if bad:
            close = {b: difflib.get_close_matches(b, params + kwonly, n=1, cutoff=0.5) for b in bad}
            near = "; ".join(f"`{b}`" + (f" (closest real parameter: `{c[0]}`)" if c else "")
                             for b, c in close.items())
            issues.append(f"[SIGNATURE] line {node.lineno}: astra_tools.{target[0]}.{sig} "
                          f"has no parameter {near}. It would raise TypeError.")
            if on("ASTRA_REAL_CALL"):  # ASTRA_REAL_CALL (24 Oct 2026; 0 = as before): the functions that DO take it
                issues.extend(_takers(tools_dir, target, bad))
        if too_many:
            issues.append(f"[SIGNATURE] line {node.lineno}: {npos} positional argument(s) "
                          f"passed to astra_tools.{target[0]}.{sig}, which takes {len(params)}.")
    if issues:
        issues.append("Change the call to the real parameters above and re-run the EXPERIMENT. Nothing was run.")
    return "\n".join(issues)


# ------------------------------------------------------- library side (child)
_PROBE = r'''
import importlib, json, sys, pkgutil, re
mod, want, mode = sys.argv[1], sys.argv[2], sys.argv[3]
out = {"module": mod, "importable": False}
def norm(s): return re.sub(r"[^a-z0-9]", "", s.lower())
try:
    m = importlib.import_module(mod)
    out["importable"] = True
    names = [n for n in dir(m) if not n.startswith("_")]
    out["n_names"] = len(names)
    out["has"] = want in names
    out["names"] = names
    if mode == "sig" and want in names:
        import inspect
        try: out["sig"] = want + str(inspect.signature(getattr(m, want)))
        except Exception as e: out["sig_err"] = type(e).__name__
    if mode == "search" and not out["has"]:
        top = mod.split(".")[0]
        hits = []
        try:
            tm = importlib.import_module(top)
            subs = [top] + [top + "." + i.name for i in pkgutil.iter_modules(getattr(tm, "__path__", []))
                            if not i.name.startswith("_") and "test" not in i.name]
            subs2 = []
            for s in subs[1:]:
                try:
                    sm = importlib.import_module(s)
                    subs2 += [s + "." + i.name for i in pkgutil.iter_modules(getattr(sm, "__path__", []))
                              if not i.name.startswith("_") and "test" not in i.name]
                except Exception:
                    pass
            for s in subs + subs2:
                try:
                    sm = importlib.import_module(s)
                except Exception:
                    continue
                for n in dir(sm):
                    if not n.startswith("_") and norm(n) == norm(want):
                        hits.append(s + "." + n)
                if len(hits) >= 6: break
        except Exception as e:
            out["search_err"] = type(e).__name__
        out["elsewhere"] = hits
except Exception as e:
    out["error"] = type(e).__name__ + ": " + str(e)[:200]
    if mode == "find":
        out["installed_top"] = sorted({i.name for i in pkgutil.iter_modules()})
print("@@FACTS@@" + json.dumps(out))
'''


def _probe(module: str, want: str, mode: str, python: str = "", env=None,
           timeout: float = 40.0) -> dict:
    try:
        r = subprocess.run([python or sys.executable, "-c", _PROBE, module, want, mode],
                           capture_output=True, text=True, timeout=timeout,
                           env=env, encoding="utf-8", errors="replace")
        for ln in (r.stdout or "").splitlines():
            if ln.startswith("@@FACTS@@"):
                return json.loads(ln[len("@@FACTS@@"):])
        return {"probe_error": (r.stderr or "")[-200:]}
    except Exception as e:  # noqa: BLE001
        return {"probe_error": f"{type(e).__name__}: {e}"}


_RX_CANNOT = re.compile(r"ImportError: cannot import name '([\w]+)' from '([\w.]+)'")
_RX_NOMOD = re.compile(r"ModuleNotFoundError: No module named '([\w.]+)'")
_RX_NOATTR = re.compile(r"AttributeError: module '([\w.]+)' has no attribute '([\w]+)'")
_RX_KW = re.compile(r"TypeError: ([\w.]+)\(\) got an unexpected keyword argument '(\w+)'")
_RX_POS = re.compile(r"TypeError: ([\w.]+)\(\) takes (\d+) positional arguments? but (\d+)")


def _close(name: str, names: List[str], n: int = 4) -> List[str]:
    lo = {x.lower(): x for x in names}
    c = difflib.get_close_matches(name.lower(), list(lo), n=n, cutoff=0.6)
    return [lo[x] for x in c]


def _owner_module(script: str, func: str) -> str:
    """Which module my script imported `func` from (for TypeError facts)."""
    base = func.split(".")[-1]
    try:
        tree = ast.parse(script or "")
    except SyntaxError:
        return ""
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module:
            for a in node.names:
                if (a.asname or a.name) == base:
                    return node.module + ":" + a.name
    return ""


def error_facts(script: str, output: str, tools_dir: str = "", python: str = "",
                env=None) -> str:
    """Measured facts for the FIRST import/attribute/signature error in the
    real output of my run. "" when the output holds none of them."""
    if not on("ASTRA_ERROR_FACTS"):
        return ""
    out = output or ""
    facts: List[str] = []
    m = _RX_CANNOT.search(out) or None
    attr = _RX_NOATTR.search(out)
    if m or attr:
        name, mod = (m.group(1), m.group(2)) if m else (attr.group(2), attr.group(1))
        if mod.startswith("astra_tools.") or mod == "astra_tools":
            sub = mod.split(".", 1)[1] if "." in mod else ""
            sigs = signatures(tools_dir, sub) if sub else []
            homes = symbol_homes(tools_dir, name)
            facts.append(f"FACT: astra_tools.{sub} really defines: {', '.join(sigs) or '(nothing public)'}.")
            if homes:
                facts.append("FACT: `" + name + "` is defined in " +
                             ", ".join(f"astra_tools.{h}.{s}" for h, s in homes) + ".")
        else:
            p = _probe(mod, name, "search", python, env)
            if p.get("importable"):
                names = p.get("names") or []
                close = _close(name, names)
                facts.append(f"FACT: `{mod}` imports fine and has {p.get('n_names', len(names))} "
                             f"public names; `{name}` is not one of them."
                             + (f" Closest names in {mod}: {', '.join(close)}." if close else
                                f" Nothing in {mod} is spelled close to it."))
                if p.get("elsewhere"):
                    facts.append(f"FACT: a name matching `{name}` (ignoring case/underscores) "
                                 f"exists at: {', '.join(p['elsewhere'])}.")
                elif "elsewhere" in p:
                    facts.append(f"FACT: no module inside `{mod.split('.')[0]}` (two levels deep) "
                                 f"has a name matching `{name}`.")
            elif p:
                facts.append(f"FACT: `{mod}` itself does not import here: {p.get('error') or p.get('probe_error', '')}")
    nm = _RX_NOMOD.search(out)
    if nm and not facts:
        mod = nm.group(1)
        if mod.startswith("astra_tools."):
            sub = mod.split(".")[1]
            real = tool_modules(tools_dir)
            facts.append(f"FACT: astra_tools has no module `{sub}`. Real modules: {', '.join(real)}.")
            for n in _imports_from_missing(script, set(real)).get(sub, []):
                for h, s in symbol_homes(tools_dir, n):
                    facts.append(f"FACT: `{n}` is defined in astra_tools.{h}.{s}.")
        else:
            p = _probe(mod, "", "find", python, env)
            top = p.get("installed_top") or []
            close = _close(mod.split(".")[0], top)
            facts.append(f"FACT: `{mod}` is not installed in my python."
                         + (f" Installed packages spelled close to it: {', '.join(close)}." if close else ""))
    kw = _RX_KW.search(out) or _RX_POS.search(out)
    if kw and not facts:
        func = kw.group(1)
        owner = _owner_module(script, func)
        if owner:
            mod, name = owner.split(":")
            if mod.startswith("astra_tools."):
                node = module_defs(tools_dir, mod.split(".")[1]).get(name)
                if node is not None:
                    facts.append(f"FACT: the real signature is {mod}.{signature_of(node, module_bindings(tools_dir, mod.split('.')[1]))}.")
            else:
                p = _probe(mod, name, "sig", python, env)
                if p.get("sig"):
                    facts.append(f"FACT: the real signature is {mod}.{public_signature_text(p['sig'])}.")
    return "\n".join(facts)


# ------------------------------------------------------------ JSON commands
_VERB_KEYS = ("function", "action", "command", "tool", "verb", "name")
_ARG_KEYS = ("parameters", "arguments", "args", "params", "input")
_ARG_KEYS_EXTRA = ("payload", "fields", "data")  # ASTRA_JSON_CMD_SHAPES
_KEY_ALIASES = {"target": "file", "path": "file", "filename": "file",
                "code": None, "content": None, "source": None, "body": None}


def _closed_strings(src: str):
    """ASTRA_FINAL_COMMAND_RUNS (her-choice-runs item 1): a JSON string value left open at the end of its line
    (live 23 Oct 03:43:10, her EXPERIMENT "code" value) is closed there, then read. None when it still does not parse."""
    if not on("ASTRA_FINAL_COMMAND_RUNS"):
        return None
    out = []
    for ln in src.splitlines():
        body = re.sub(r'\\.', '', ln)
        if re.match(r'^\s*"[^"]+"\s*:\s*"', ln) and body.count('"') % 2 == 1:
            ln = ln.rstrip().rstrip(",") + '"' + ("," if ln.rstrip().endswith(",") else "")
        out.append(ln)
    try:
        o = json.loads("\n".join(out), strict=False)
    except Exception:  # noqa: BLE001
        return None
    return o if isinstance(o, dict) else None


def _json_objects(text: str) -> List[dict]:
    objs = []
    for m in re.finditer(r"```(?:json)?\s*(\{.*?\})\s*```", text or "", re.S):
        try:
            o = json.loads(m.group(1), strict=False)
            if isinstance(o, dict):
                objs.append(o)
        except Exception:  # noqa: BLE001
            o = _closed_strings(m.group(1))  # ASTRA_FINAL_COMMAND_RUNS
            if isinstance(o, dict):
                objs.append(o)
    s = (text or "").strip()
    if s.startswith("{") and not objs:
        try:
            o = json.loads(s, strict=False)
            if isinstance(o, dict):
                objs.append(o)
        except Exception:  # noqa: BLE001
            pass
    return objs


def _final_section(raw: str) -> str:
    m = None
    for m in re.finditer(r"(?i)FINAL\s+COMMAND\s*\**\s*:?", raw or ""):
        pass
    return (raw or "")[m.end():] if m else ""


def json_command(command: str, raw: str = "") -> str:
    """Read a FINAL COMMAND written as a JSON object as the command it names.
    Uses command_tools.reconstruct (the native-tool bridge), so the result
    is byte-identical to what a native tool call of the same verb produces
    and goes through the same preflight. "" when nothing maps cleanly."""
    if not on("ASTRA_JSON_COMMAND"):
        return ""
    cand = command or ""
    objs = _json_objects(cand) if cand.lstrip().startswith(("```", "{")) else []
    if not objs:
        objs = _json_objects(_final_section(raw))
    if not objs:
        return ""
    try:
        import command_tools as ct  # noqa: PLC0415
        from command_model import KNOWN_VERBS, canonicalize_verb  # noqa: PLC0415
    except Exception as e:  # noqa: BLE001
        log.warning(f"[FORGE_FACTS] JSON command bridge unavailable: {type(e).__name__}: {e}")
        return ""
    o = objs[-1]
    # ASTRA_JSON_CMD_SHAPES (2026-10-14 22:56/23:09): two real shapes were
    # dropped -- {"command": {"name": VERB, "args": {...}}} (verb key holds
    # a nested object) and {"verb": VERB, "payload": {...}} (args under
    # "payload"). 0 = exact old reading.
    shapes = on("ASTRA_JSON_CMD_SHAPES")
    if shapes and not any(isinstance(o.get(k), str) for k in _VERB_KEYS):
        for k in _VERB_KEYS:
            if isinstance(o.get(k), dict):
                o = o[k]
                break
    if on("ASTRA_FINAL_COMMAND_RUNS") and not any(isinstance(o.get(k), str) for k in _VERB_KEYS):
        # her-choice-runs item 1: {"command": {"EXPERIMENT": {...}}} (live 23 Oct 03:44:56, 04:04:27) -- the one
        # key that is a verb names the command, its object holds the arguments
        _vk = [k for k in o if isinstance(o[k], dict) and (canonicalize_verb(k.strip()) or k.strip().upper()) in KNOWN_VERBS]
        if len(_vk) == 1:
            o = {"verb": _vk[0], "arguments": o[_vk[0]]}
    verb = ""
    for k in _VERB_KEYS:
        v = o.get(k)
        if isinstance(v, str):
            cv = (canonicalize_verb(v.strip()) or v.strip().upper())
            if cv in KNOWN_VERBS:
                verb = cv
                break
    args = None
    for k in (_ARG_KEYS + _ARG_KEYS_EXTRA if shapes else _ARG_KEYS):
        if isinstance(o.get(k), dict):
            args = dict(o[k])
            break
    if args is None:
        args = {k: v for k, v in o.items() if k not in _VERB_KEYS or (k == "name" and not verb)}
    if not verb:
        # No verb key: the keys must match exactly ONE verb's schema.
        keys = set(args)
        fits = []
        for v, spec in ct._SPECS.items():
            names = {p for p, _r, _d in spec}
            req = {p for p, r, _d in spec if r}
            if keys <= names and req <= keys:
                fits.append(v)
        if len(fits) != 1:
            return ""
        verb = fits[0]
    spec = {p for p, _r, _d in ct._spec_for(verb)}
    fixed = {}
    body_name = next((p for p in ("source", "code", "content", "prose", "summary") if p in spec), None)
    for k, v in args.items():
        k2 = k
        if k not in spec:
            if k in _KEY_ALIASES:
                k2 = _KEY_ALIASES[k] or body_name or k
            if k2 not in spec:
                return ""
        fixed[k2] = v if isinstance(v, str) else json.dumps(v)
    cmd, reasons = ct.reconstruct([{"name": verb, "arguments": fixed}])
    if reasons:
        log.info(f"[FORGE_FACTS] JSON command not readable as {verb}: {reasons}")
    return cmd or ""


# ---------------------------------------------------------------- forge merge
def merge_into_existing(existing_src: str, body: str) -> Tuple[str, str]:
    """FORGE into an existing astra_tools module with a body that adds defs
    but does not restate the module: keep every existing def, replace the
    ones the body redefines, append the new ones. Returns (merged, note);
    ("", "") when the body is a full replacement (it redefines every
    existing public def) or either side does not parse."""
    try:
        old = ast.parse(existing_src)
        new = ast.parse(body)
    except SyntaxError:
        return "", ""
    old_defs = {n.name: n for n in old.body
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}
    new_defs = {n.name: n for n in new.body
                if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}
    pub_old = {n for n in old_defs if not n.startswith("_")}
    if not new_defs or (pub_old and pub_old <= set(new_defs)):
        return "", ""
    lines = existing_src.splitlines()
    replaced = []
    # Replace redefined defs in place, bottom-up so line numbers stay valid.
    blines = body.splitlines()
    for name in sorted(set(old_defs) & set(new_defs),
                       key=lambda n: old_defs[n].lineno, reverse=True):
        on_ = old_defs[name]
        nn = new_defs[name]
        start = min([on_.lineno] + [d.lineno for d in getattr(on_, "decorator_list", [])]) - 1
        nstart = min([nn.lineno] + [d.lineno for d in getattr(nn, "decorator_list", [])]) - 1
        lines[start:on_.end_lineno] = blines[nstart:nn.end_lineno]
        replaced.append(name)
    # Everything else from the body (imports, new defs, main block) appended.
    keep = []
    for n in new.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.name in replaced:
            continue
        if isinstance(n, ast.Expr) and isinstance(getattr(n, "value", None), ast.Constant) \
                and isinstance(n.value.value, str) and n is new.body[0]:
            continue   # the body's module docstring
        s = min([n.lineno] + [d.lineno for d in getattr(n, "decorator_list", [])]) - 1
        keep.append("\n".join(blines[s:n.end_lineno]))
    merged = "\n".join(lines).rstrip() + "\n\n\n" + "\n\n".join(keep).rstrip() + "\n"
    try:
        ast.parse(merged)
    except SyntaxError:
        return "", ""
    added = sorted(set(new_defs) - set(old_defs))
    note = (f"merged into the existing module: kept {len(old_defs) - len(replaced)} existing "
            f"def(s), replaced {replaced or 'none'}, added {added or 'none'}")
    return merged, note


def forge_targets_line(tools_dir: str, old: str) -> str:
    """ASTRA_TOOL_SIGNATURES: the capability block suggested FORGEing
    koch_curve while astra_tools.fractals.koch_curve existed. Keep the
    suggestion list, but move what is already built out of it, with the
    real signature. Switch 0 (or nothing built) -> the old line unchanged."""
    if not on("ASTRA_TOOL_SIGNATURES"):
        return old
    targets = [("koch_curve", "koch"), ("julia set", "julia"), ("menger sponge points", "menger")]
    built, todo = [], []
    for label, token in targets:
        hits = []
        for m in tool_modules(tools_dir):
            for n, node in module_defs(tools_dir, m).items():
                if token in n.lower():
                    hits.append(f"astra_tools.{m}.{signature_of(node, module_bindings(tools_dir, m))}")
        (built if hits else todo).append((label, hits))
    if not built:
        return old
    return ("Already built (use them, do NOT FORGE again): "
            + "; ".join(f"{l} -> {', '.join(h)}" for l, h in built) + ". "
            + "Good forge targets: " + ", ".join(l for l, _ in todo)
            + (", " if todo else "") + "new parameter sweeps of existing tools. ")
