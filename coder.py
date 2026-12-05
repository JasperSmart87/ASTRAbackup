"""
coder.py — Astra's coding cortex.  ★ PROFICIENT SOFTWARE ENGINEERING ★

The Artificer is my hands; this is my programming intellect — what a competent
engineer does *between* typing and shipping. Built on top of the Artificer for
low-level operations (subprocess, files), this module owns the higher-level
cognition that the v3 architecture didn't yet have:

  READ_CODE   — full file content (no 2KB cap), multi-root search across me
                source / workspace / tools / archives, fuzzy filename matching,
                line numbers in output.
  WRITE_CODE  — write with AST + style scan + structured diff against the prior
                version so I see exactly what changed.
  GREP        — regex search across my code surface (one call replaces 20 READs).
  LINT        — syntax check + unused-import detection + common-pitfall scan.
  RUN         — execute with FULL output capture: stdout, stderr, return code,
                wall time. The v2 PYTHON handler returned "ran silently" on
                zero-stdout success, which is useless. RUN always returns a
                structured outcome.
  DEBUG       — run, and on failure produce a structured traceback report:
                exception type, message, file, function, line, the line text.
                Removes the cognitive burden of parsing tracebacks line by line.
  TEST        — pytest runner if my project has tests.
  DOCS        — Python stdlib documentation lookup via pydoc (deterministic,
                offline, no web noise).
  RESEARCH    — web search biased toward Python docs and high-quality code
                sources (Python.org, StackOverflow, GitHub, PyPI).

The cortex is sandboxed: reads are restricted to four whitelisted roots; writes
delegate to the Artificer (which has its own sandbox + AST verification);
subprocess calls always have a wall-clock timeout. No path can leave the
project.

Wired in by main.py and exposed on Brain (`brain.coder`) so both the
conversational watcher and the autonomous dream Architect can use it.
"""

from __future__ import annotations

import ast
import difflib
import fnmatch
import hashlib
import os
import re
import shlex
import subprocess
import sys
import time
from typing import List, Optional, Tuple

from config import CONFIG
from log import get_logger

log = get_logger("CODER")

# Whitelisted read roots, relative to BASE_DIR (where this file lives).
#
# IMPORTANT — csm/ (BASE_DIR itself) is INTENTIONALLY NOT in this list.
# Earlier versions had `""` as the first root, meaning READ would find
# `csm/brain.py`, `csm/dream.py`, `csm/artificer.py` etc. before the
# workspace copy. That caused a deeply confusing failure mode: when the
# autonomous Architect invented a project file named `brain.py`, me WRITE
# went to `astra_workspace/brain.py` (correct sandbox) but my subsequent
# READ resolved to `csm/brain.py` (the real cognitive-architecture module).
# I'd read my own source code, write OBSERVATIONs about its real
# features ("579 lines, Brain class with dependency injection, watcher
# routing, affect-modulated synthesis…"), and never see the file I
# actually wrote. The two halves of my tool surface had asymmetric
# sandboxes and the asymmetry destroyed my mental model.
#
# By dropping csm/ from the read roots, READ is now symmetric with WRITE:
# both operate strictly inside astra_workspace / astra_tools / astra_archives.
# Conversational introspection ("show me brain.py") goes through different
# watcher tools in brain.think() and is unaffected.
_BASE_DIR = os.path.dirname(os.path.abspath(__file__))
_READ_ROOTS = (
    "astra_workspace",   # active project workspace
    "astra_tools",       # forged permanent tools
    "astra_archives",    # past archived projects
)

# Files the read surface always refuses, even if requested by exact name.
_FORBIDDEN_BASENAMES = {
    "traits.json", "beliefs.json", "oracle_state.json", "efficacy_policy.json",
    "reasoner_memory.json", "affect.json", "project.json",
    # private files and venv stuff — never useful as code to read for me
}
_FORBIDDEN_DIRS = {".venv", "venv", "myenv", "site-packages", "node_modules",
                   "_vendor", "__pycache__", ".git", "astra_memories",
                   "Backup", "astra_release", "astra_comfy"}  # venv/vendored libs + stale forks: never my code surface

_TEXT_EXTS = (".py", ".txt", ".md", ".json", ".cfg", ".ini", ".toml", ".yml",
              ".yaml", ".csv", ".html", ".js", ".css")


def _grep_code_first_on() -> bool:
    """ASTRA_GREP_CODE_FIRST: 1 = GREP searches my tools first, caps lines per file,
    lists the other matching files, and a glob naming a root folder limits the
    search to it. Unset or 0 = exactly the old GREP. Read at call time."""
    return os.environ.get("ASTRA_GREP_CODE_FIRST", "0").strip() == "1"


class Coder:
    """High-level coding primitives. All methods return human-readable strings."""

    def __init__(self, artificer, cfg=CONFIG):
        self.artificer = artificer
        self.cfg = cfg
        self.base = _BASE_DIR
        # Hard cap on a single read so even a giant log file can't poison the prompt.
        self.read_byte_cap = 60_000

    # =================================================================== READ
    def read_code(self, target: str) -> str:
        """
        Full-file read across my code surface. Returns content with line numbers
        and a header line. If the file isn't found, suggests fuzzy near-misses.
        """
        # Inventory: READ: astra_tools (or astra_tools/) lists the toolkit so
        # ImportError repair can see real modules/exports before re-running.
        _t = (target or "").strip().strip("'\"").replace("\\", "/").rstrip("/")
        if _t in ("astra_tools", "tools") or _t.endswith("/astra_tools"):
            return self._list_astra_tools_inventory()
        path = self._resolve(target)
        if path is None:
            return self._near_miss_suggestion(target)
        try:
            with open(path, "r", encoding="utf-8") as f:
                raw = f.read()
        except UnicodeDecodeError:
            return f"ERROR: '{target}' is not UTF-8 text. Read it with a Python script instead."
        except Exception as e:  # noqa: BLE001
            return f"ERROR reading '{target}': {e}"

        truncated = ""
        if len(raw) > self.read_byte_cap:
            raw = raw[: self.read_byte_cap]
            truncated = f"\n... [TRUNCATED at {self.read_byte_cap} bytes — file is larger] ..."

        rel = os.path.relpath(path, self.base)
        lines = raw.split("\n")
        width = len(str(len(lines)))
        body = "\n".join(f"{i+1:>{width}} | {line}" for i, line in enumerate(lines))
        return (f"=== {rel} ({len(lines)} lines, {len(raw)} bytes) ===\n"
                f"{body}{truncated}\n=== end {rel} ===")

    # =================================================================== WRITE
    def write_code(self, target: str, content: str) -> str:
        """
        Write a file via the Artificer's guarded write path, and additionally
        produce a unified diff against the prior version so the change is visible
        and reviewable.
        """
        path = self._resolve(target)
        prior = ""
        if path and os.path.isfile(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    prior = f.read()
            except Exception:  # noqa: BLE001
                prior = ""

        # Delegate the actual write. The Artificer does AST + single-line trap +
        # path sanitisation; we don't reimplement that.
        result = self.artificer.write_document(target, content)
        if not result.upper().startswith("SUCCESS"):
            return result

        # Now show what changed (best effort).
        new_path = self._resolve(target) or path
        new_content = ""
        if new_path and os.path.isfile(new_path):
            try:
                with open(new_path, "r", encoding="utf-8") as f:
                    new_content = f.read()
            except Exception:  # noqa: BLE001
                pass

        if not prior:
            return f"{result}  (new file, {len(new_content.splitlines())} lines)"

        diff_lines = list(difflib.unified_diff(
            prior.splitlines(keepends=False),
            new_content.splitlines(keepends=False),
            fromfile=f"{target} (before)",
            tofile=f"{target} (after)",
            n=2, lineterm="",
        ))
        if not diff_lines:
            return f"{result}  (no textual change)"
        diff = "\n".join(diff_lines[:120])
        if len(diff_lines) > 120:
            diff += f"\n... [diff truncated, {len(diff_lines) - 120} more lines]"
        return f"{result}\nDIFF:\n{diff}"

    # ==================================================================== GREP
    def grep(self, pattern: str, glob_filter: str = "*.py", limit: int = 50) -> str:
        """Case-insensitive regex search across my readable surface."""
        if _grep_code_first_on():
            return self._grep_code_first(pattern, glob_filter, limit)
        try:
            compiled = re.compile(pattern, re.IGNORECASE)
        except re.error as e:
            return f"ERROR: invalid regex '{pattern}': {e}"

        hits: List[str] = []
        for path in self._iter_files(glob_filter):
            try:
                with open(path, "r", encoding="utf-8", errors="replace") as f:
                    for lineno, line in enumerate(f, start=1):
                        if compiled.search(line):
                            rel = os.path.relpath(path, self.base)
                            snippet = line.rstrip()[:140]
                            hits.append(f"{rel}:{lineno}: {snippet}")
                            if len(hits) >= limit:
                                hits.append(f"... (capped at {limit} hits)")
                                return "\n".join(hits)
            except Exception:  # noqa: BLE001
                continue
        if not hits:
            return f"GREP /{pattern}/ in {glob_filter}: no matches."
        return "\n".join(hits)

    # ASTRA_GREP_CODE_FIRST (17 Oct 2026). Live 16:31: GREP: menger_sponge | *
    # walked astra_workspace first, 50 hits from my continuity ledger and journal
    # filled the cap, and astra_tools/fractals.py (hit 179) was never reached.
    # On: my tools first, at most GREP_PER_FILE lines per file, a short list of
    # the other matching files, and a glob that names a root folder limits the
    # search to that folder ("GREP: def | astra_tools" now finds my tool defs).
    GREP_PER_FILE = 3
    GREP_ROOT_ORDER = ("astra_tools", "astra_workspace", "astra_archives")
    GREP_SCAN_BUDGET_S = 8.0

    def _grep_scope(self, glob_filter: str):
        """(roots, name_glob, sub_glob) for a glob; a leading root folder narrows the roots."""
        g = (glob_filter or "*.py").strip().replace("\\", "/")
        while g.startswith("./"):
            g = g[2:]
        head, _, rest = g.partition("/")
        for root in _READ_ROOTS:
            if root and head.casefold() == root.casefold():
                rest = rest.strip("/")
                if not rest:
                    return (root,), "*", ""
                if "/" in rest:
                    return (root,), "", rest
                return (root,), rest, ""
        order = [r for r in self.GREP_ROOT_ORDER if r in _READ_ROOTS]
        order += [r for r in _READ_ROOTS if r not in order]
        return tuple(order), g, ""

    def _grep_code_first(self, pattern: str, glob_filter: str, limit: int) -> str:
        try:
            compiled = re.compile(pattern, re.IGNORECASE)
        except re.error as e:
            return f"ERROR: invalid regex '{pattern}': {e}"
        roots, name_glob, sub_glob = self._grep_scope(glob_filter)
        forbidden = {name.casefold() for name in _FORBIDDEN_DIRS}
        ranked = []  # (tier, order, path)
        n = 0
        for tier_root, root in enumerate(roots):
            root_path = os.path.join(self.base, root) if root else self.base
            if not os.path.isdir(root_path):
                continue
            for dirpath, dirnames, filenames in os.walk(root_path):
                dirnames[:] = [d for d in dirnames if d.casefold() not in forbidden]
                for fname in filenames:
                    if fname in _FORBIDDEN_BASENAMES:
                        continue
                    if not fname.lower().endswith(_TEXT_EXTS):
                        continue
                    path = os.path.join(dirpath, fname)
                    if sub_glob:
                        rel_in_root = os.path.relpath(path, root_path).replace("\\", "/")
                        if not fnmatch.fnmatch(rel_in_root, sub_glob):
                            continue
                    elif not fnmatch.fnmatch(fname, name_glob):
                        continue
                    if not self._allowed_read_path(path):
                        continue
                    # Code first: my tools, then workspace code, then workspace
                    # notes and data, then archives.
                    if root == "astra_tools":
                        tier = 0
                    elif root == "astra_workspace":
                        tier = 1 if fname.lower().endswith(".py") else 2
                    else:
                        tier = 3 + tier_root
                    ranked.append((tier, n, path))
                    n += 1
        ranked.sort()
        shown: List[str] = []
        others: List[Tuple[str, int]] = []
        total = files = 0
        stopped = False
        t0 = time.time()
        for _tier, _n, path in ranked:
            if time.time() - t0 > self.GREP_SCAN_BUDGET_S:
                stopped = True
                break
            rel = os.path.relpath(path, self.base)
            count = 0
            lines: List[str] = []
            try:
                with open(path, "r", encoding="utf-8", errors="replace") as f:
                    for lineno, line in enumerate(f, start=1):
                        if compiled.search(line):
                            count += 1
                            if len(lines) < self.GREP_PER_FILE:
                                lines.append(f"{rel}:{lineno}: {line.rstrip()[:140]}")
            except Exception:  # noqa: BLE001
                continue
            if not count:
                continue
            total += count
            files += 1
            if len(shown) < limit:
                room = limit - len(shown)
                shown.extend(lines[:room])
                extra = count - min(len(lines), room)
                if extra > 0:
                    shown.append(f"  ... +{extra} more in {rel}")
            else:
                others.append((rel, count))
        if not total:
            if stopped:
                return (f"GREP /{pattern}/ in {glob_filter}: no matches in the part "
                        f"scanned (scan stopped after {self.GREP_SCAN_BUDGET_S:.0f} s).")
            return f"GREP /{pattern}/ in {glob_filter}: no matches."
        where = ", ".join(roots)
        head = (f"GREP /{pattern}/ in {glob_filter}: {total} match(es) in {files} file(s) "
                f"[{where}; my tools first; up to {self.GREP_PER_FILE} lines per file]")
        out = [head] + shown
        if others:
            listed = []
            size = 0
            for rel, count in others:
                item = f"{rel} ({count})"
                if size + len(item) > 600:
                    break
                listed.append(item)
                size += len(item) + 2
            more = len(others) - len(listed)
            out.append("Also matching (not shown): " + ", ".join(listed)
                       + (f", +{more} more file(s)" if more > 0 else ""))
        if stopped:
            out.append(f"(scan stopped after {self.GREP_SCAN_BUDGET_S:.0f} s; narrow the glob, "
                       "e.g. GREP: <pattern> | astra_tools)")
        return "\n".join(out)

    # ==================================================================== LINT
    def lint(self, target: str) -> str:
        """AST syntax check + unused-import scan + common-pitfall flagging."""
        path = self._resolve(target)
        if path is None:
            return self._near_miss_suggestion(target)
        if not path.endswith(".py"):
            return f"ERROR: LINT only handles .py files. Got '{target}'."
        try:
            with open(path, "r", encoding="utf-8") as f:
                code = f.read()
        except Exception as e:  # noqa: BLE001
            return f"ERROR reading '{target}': {e}"

        try:
            tree = ast.parse(code)
        except SyntaxError as e:
            return (f"SYNTAX ERROR in {target} at line {e.lineno}, col {e.offset}: "
                    f"{e.msg}\n  {(e.text or '').rstrip()}")

        imported: dict = {}     # name -> lineno
        used: set = set()
        defined: List[str] = []
        has_main_guard = False
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    n = alias.asname or alias.name.split(".")[0]
                    imported[n] = node.lineno
            elif isinstance(node, ast.ImportFrom):
                for alias in node.names:
                    if alias.name == "*":
                        continue
                    n = alias.asname or alias.name
                    imported[n] = node.lineno
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                defined.append(f"{type(node).__name__.replace('Def', '').lower()} {node.name}")
            elif isinstance(node, ast.Name):
                used.add(node.id)
            elif isinstance(node, ast.Attribute):
                # Catch `foo.bar` where `foo` is the imported one.
                base = node
                while isinstance(base, ast.Attribute):
                    base = base.value
                if isinstance(base, ast.Name):
                    used.add(base.id)
            elif isinstance(node, ast.If):
                # name == "__main__" guard detection
                t = node.test
                if (isinstance(t, ast.Compare)
                        and isinstance(t.left, ast.Name) and t.left.id == "__name__"):
                    has_main_guard = True

        unused = sorted([n for n in imported if n not in used])
        issues: List[str] = []
        if unused:
            issues.append("Unused imports: " + ", ".join(unused[:8])
                          + (" …" if len(unused) > 8 else ""))
        if "plt.show" in code:
            issues.append("Calls plt.show() — headless sandbox; use plt.savefig() instead.")
        if "input(" in code and "def " not in code.split("input(")[0][-200:]:
            issues.append("Top-level input() call — sandbox is non-interactive; "
                          "it will hang the process.")
        if (".py" not in target or len(tree.body) == 0):
            issues.append("File has no top-level statements.")
        if not has_main_guard and any(isinstance(n, ast.FunctionDef) for n in tree.body):
            issues.append("No `if __name__ == \"__main__\":` block — functions are "
                          "defined but nothing will run when executed directly.")

        header = (f"LINT {target}: syntax OK, {len(tree.body)} top-level stmts, "
                  f"{len(defined)} defs ({', '.join(defined[:6])}"
                  f"{'…' if len(defined) > 6 else ''}), "
                  f"{len(imported)} imports")
        if not issues:
            return header + "\n  ✓ no issues detected."
        return header + "\n  " + "\n  ".join("• " + i for i in issues)

    # ===================================================================== RUN
    @staticmethod
    def _child_env(workspace: str = "") -> dict:
        """
        Return the environment dict that should be passed to every subprocess
        spawned by RUN / DEBUG / TEST / DOCS.

        On Windows, Python child processes default to the system codepage
        (cp1252) for stdout/stderr text encoding. When the Architect emits a
        script with `print('π ∞ φ')` or any non-ASCII character — which I
        do ALL THE TIME for math/physics topics — the print() call inside
        the child crashes with `UnicodeEncodeError: 'charmap' codec can't
        encode character`. The crash shows up as a Traceback in the RUN
        output, the Architect reads "the file failed", and I spend 3-5
        cycles rewriting the file with ASCII placeholders.

        Setting BOTH of these in the child env fixes the class:
          PYTHONIOENCODING=utf-8 — forces stdout/stderr to UTF-8
          PYTHONUTF8=1           — enables Python's UTF-8 Mode globally,
                                   so file I/O defaults to UTF-8 too

        This is a child-process-only change. Parent (the Astra core itself)
        is unaffected.
        """
        env = {
            **os.environ,
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUTF8": "1",
        }
        # --- and the project root, or my own tools do not exist to me ------
        #
        # This put ONLY the workspace on PYTHONPATH. astra_tools/ lives at the
        # project root, so every experiment doing `from astra_tools.fractals
        # import ...` died with ModuleNotFoundError -- while the failure
        # message helpfully listed the modules that were right there and
        # unreachable ("REAL modules today: __init__, betti_calculator,
        # examples, fractals, topology"). Live 2026-08-06 I burned two
        # consecutive cycles on it, and the repair path tried to `pip install
        # astra_tools` from PyPI, which the local-name guard then had to refuse.
        #
        # artificer._tool_execution_env() already adds the project root for the
        # same child processes. Two runners disagreeing about what is importable
        # is the bug; this makes them agree.
        # _BASE_DIR, not self.base: this is a @staticmethod. Using `self`
        # here raised NameError inside the try that wraps subprocess.run,
        # so it surfaced as "RUN <file> failed to launch: name 'self' is
        # not defined" and every RUN/DEBUG/TEST/DOCS child died before it
        # started. Caught live 2026-08-06 in my own dream cycle.
        roots = [r for r in (workspace, _BASE_DIR) if r]
        existing = env.get("PYTHONPATH", "")
        if existing:
            roots.append(existing)
        if roots:
            env["PYTHONPATH"] = os.pathsep.join(roots)
        return env

    def _guarded(self, argv, path, workspace, env):
        """ASTRA_EXPERIMENT_GUARD (default 1): a workspace script runs behind
        experiment_guard's fence (no deletes/writes outside paper/ and temp, no
        processes, no network, secrets out of the environment). 0 = as before."""
        try:
            import experiment_guard as _eg  # noqa: PLC0415
        except Exception as e:  # noqa: BLE001
            log.warn(f"[GUARD] experiment guard unavailable, refusing to run unguarded: {e}")
            raise
        if not (_eg.enabled() and _eg.applies_to(path, workspace)):
            return argv, env, ""
        genv = _eg.child_env(env, workspace)
        if len(argv) >= 3 and argv[1] == "-c":
            argv = [argv[0], "-c", _eg.PRELUDE + "\n" + argv[2]] + list(argv[3:])
        else:
            runner = ("import runpy,sys; sys.argv=sys.argv[1:]; "
                      "runpy.run_path(sys.argv[0], run_name='__main__')")
            argv = [argv[0], "-c", _eg.PRELUDE + "\n" + runner] + list(argv[1:])
        return argv, genv, genv["ASTRA_GUARD_TMP"]

    @staticmethod
    def _drop_guard_tmp(tmp):
        if not tmp:
            return
        import shutil  # noqa: PLC0415
        def _report(func, p, exc):
            log.debug(f"[GUARD] temp cleanup left {p}: {exc[1] if isinstance(exc, tuple) else exc}")
        shutil.rmtree(tmp, onerror=_report)

    def run(self, target: str, args: str = "") -> str:
        """
        Execute target (workspace OR astra_tools .py file) with full capture.
        The compatible display string carries a separate execution_receipt with
        complete stdout/stderr and a before/after checked source snapshot.
        """
        path = self._resolve(target, search_executable=True)
        if path is None:
            return self._near_miss_suggestion(target)
        if not path.endswith(".py"):
            return f"ERROR: RUN only executes .py files. Got '{target}'."

        from experiment_receipts import SNAPSHOT_BOOTSTRAP
        import base64
        argv = [sys.executable, "-c", SNAPSHOT_BOOTSTRAP, path] + (
            shlex.split(args, posix=(os.name != "nt")) if args else [])
        try:
            with open(path, "rb") as source_handle:
                source_bytes = source_handle.read()
        except OSError as error:
            return f"ERROR: RUN source could not be captured: {error}"
        start = time.time()
        workspace = os.path.abspath(getattr(self.artificer, "workspace", ""))
        cwd = os.path.dirname(path)
        try:
            if workspace and os.path.commonpath([workspace, os.path.abspath(path)]) == workspace:
                cwd = workspace
        except ValueError as _cpe:
            log.debug(f"RUN {target}: shares no common path with the "
                      f"workspace (different drive on Windows), so it runs "
                      f"from its own directory instead: {_cpe}")
        argv, _env, _gtmp = self._guarded(argv, path, workspace, self._child_env(workspace))
        try:
            proc = subprocess.run(
                argv, capture_output=True, text=True,
                input=base64.b64encode(source_bytes).decode("ascii"),
                timeout=self.cfg.execution.subprocess_timeout,
                cwd=cwd,
                env=_env,
            )
        except subprocess.TimeoutExpired:
            return (f"ERROR: RUN '{target}' timed out at "
                    f"{self.cfg.execution.subprocess_timeout}s. Process killed.")
        except Exception as e:  # noqa: BLE001
            return f"ERROR: RUN '{target}' failed to launch: {e}"
        finally:
            self._drop_guard_tmp(_gtmp)

        duration = time.time() - start
        from experiment_receipts import ExecutionReport, build_execution_receipt
        try:
            with open(path, "rb") as source_handle:
                after_sha = hashlib.sha256(source_handle.read()).hexdigest()
        except OSError:
            after_sha = None
        receipt = build_execution_receipt(
            source_path=os.path.relpath(path, self.base).replace(os.sep, "/"),
            source_bytes=source_bytes, source_after_sha256=after_sha,
            argv=argv, cwd=cwd, returncode=proc.returncode,
            stdout=proc.stdout or "", stderr=proc.stderr or "",
            started_at=start, completed_at=start + duration,
        )
        return ExecutionReport(self._format_run(target, path, duration, proc), receipt)

    def _format_run(self, target: str, path: str, duration: float, proc) -> str:
        rel = os.path.relpath(path, self.base)
        verdict = "SUCCESS" if proc.returncode == 0 else "FAILED"
        parts = [f"=== RUN {target} → {verdict} (rc={proc.returncode}, "
                 f"{duration:.2f}s, {rel}) ==="]
        out, err = (proc.stdout or "").strip(), (proc.stderr or "").strip()
        _stderr_cap = 4096
        _max_lines = 20
        try:
            from config import CONFIG as _CFG
            _dream = getattr(_CFG, "dream", None)
            _stderr_cap = getattr(_dream, "max_stderr_chars", 4096)
            _max_lines = int(getattr(_dream, "max_stdout_lines", 20) or 20)
        except Exception as _cce:  # noqa: BLE001
            log.debug(f"RUN output caps unreadable from CONFIG.dream; keeping "
                      f"{_stderr_cap} stderr chars / {_max_lines} stdout "
                      f"lines: {_cce}")
        # ADVICE_FOR_GROK_RUN12/13: STDERR first; cap STDOUT lines (prefill OOM).
        if err:
            parts.append("STDERR:\n" + self._excerpt_output(err, limit=_stderr_cap))
        if out:
            parts.append(
                "STDOUT:\n"
                + self._excerpt_output(
                    out, limit=max(1800, min(2500, _stderr_cap)), max_lines=_max_lines
                )
            )
        if not out and not err:
            parts.append("(no output — the script ran cleanly but printed nothing. "
                         "If I wanted to see results, add print() statements.)")
        return "\n".join(parts)

    @staticmethod
    def _excerpt_output(text: str, limit: int, max_lines: int = 0) -> str:
        """Compact long process output without losing traceback endings.

        ADVICE_FOR_GROK_RUN12: also cap line count (400 identical prints).
        """
        text = str(text or "")
        if max_lines and max_lines > 0:
            lines = text.splitlines()
            if len(lines) > max_lines:
                head_n = max(8, max_lines // 2)
                tail_n = max(4, max_lines - head_n - 1)
                omitted = len(lines) - head_n - tail_n
                text = (
                    "\n".join(lines[:head_n])
                    + f"\n... [{omitted} more lines omitted] ...\n"
                    + "\n".join(lines[-tail_n:])
                )
        if len(text) <= limit:
            return text
        note = (
            f"\n... [{len(text) - limit} middle bytes omitted; "
            "showing head and tail] ...\n"
        )
        head_len = max(800, limit // 3)
        tail_len = max(800, limit - head_len - len(note))
        return text[:head_len] + note + text[-tail_len:]

    # =================================================================== DEBUG
    def debug(self, target: str) -> str:
        """
        Run target; on failure, produce a structured analysis of the traceback —
        the deepest frame inside the target file, the offending source line, the
        exception type, and the message.
        """
        path = self._resolve(target, search_executable=True)
        if path is None:
            return self._near_miss_suggestion(target)
        if not path.endswith(".py"):
            return f"ERROR: DEBUG only handles .py files. Got '{target}'."

        argv = [sys.executable, path]
        workspace = os.path.abspath(getattr(self.artificer, "workspace", ""))
        cwd = os.path.dirname(path)
        try:
            if workspace and os.path.commonpath([workspace, os.path.abspath(path)]) == workspace:
                cwd = workspace
        except ValueError as _dbe:
            log.debug(f"DEBUG {target}: shares no common path with the "
                      f"workspace (different drive on Windows), so the "
                      f"traceback run happens in its own directory: {_dbe}")
        argv, _env, _gtmp = self._guarded(argv, path, workspace, self._child_env(workspace))
        try:
            proc = subprocess.run(
                argv, capture_output=True, text=True,
                timeout=self.cfg.execution.subprocess_timeout,
                cwd=cwd,
                env=_env,
            )
        except subprocess.TimeoutExpired:
            return (f"DEBUG '{target}': process hung past "
                    f"{self.cfg.execution.subprocess_timeout}s. Likely an infinite "
                    f"loop, blocking I/O, or an interactive input() call.")
        except Exception as e:  # noqa: BLE001
            return f"DEBUG '{target}': failed to launch — {e}"
        finally:
            self._drop_guard_tmp(_gtmp)

        if proc.returncode == 0:
            return f"DEBUG '{target}': clean run, nothing to debug. (rc=0)"
        return self._analyze_traceback(target, path, proc.stderr or "", proc.stdout or "")

    @staticmethod
    def _analyze_traceback(target: str, src_path: str, stderr: str, stdout: str) -> str:
        frame_re = re.compile(r'File "([^"]+)", line (\d+), in (\S+)')
        frames = frame_re.findall(stderr)
        if not frames:
            return ("DEBUG: process exited non-zero but no parseable traceback.\n"
                    f"stderr:\n{Coder._excerpt_output(stderr, limit=7000)}\n"
                    f"stdout:\n{Coder._excerpt_output(stdout, limit=1000)}")

        # Prefer the deepest frame still inside the user's file.
        normcase = lambda p: os.path.normcase(os.path.abspath(p))
        own = [f for f in frames if normcase(f[0]) == normcase(src_path)]
        chosen = own[-1] if own else frames[-1]
        file_, line, func = chosen

        offending = ""
        try:
            with open(file_, "r", encoding="utf-8") as f:
                src_lines = f.readlines()
            idx = int(line) - 1
            if 0 <= idx < len(src_lines):
                offending = src_lines[idx].rstrip()
        except Exception:  # noqa: BLE001
            pass

        # Extract the exception line — last line before trailing whitespace that
        # looks like "SomeError: message".
        exc_line = ""
        for ln in reversed([x for x in stderr.strip().split("\n") if x.strip()]):
            if re.match(r"^\S.*:", ln) and not ln.startswith(("Traceback", "File", "  ")):
                exc_line = ln.strip()
                break

        rel = os.path.relpath(file_, _BASE_DIR) if os.path.isabs(file_) else file_
        return ("DEBUG ANALYSIS\n"
                f"  Exception : {exc_line or '(unparseable)'}\n"
                f"  File      : {rel}\n"
                f"  Function  : {func}\n"
                f"  Line      : {line}\n"
                f"  Source    : {offending or '(unavailable)'}\n"
                "  --- traceback stderr excerpt ---\n"
                f"{Coder._excerpt_output(stderr, limit=7000)}")

    # ==================================================================== TEST
    def test(self, target: str = "") -> str:
        """Run pytest. Empty target = workspace root."""
        if target:
            path = self._resolve(target, search_executable=True)
            if path is None:
                return self._near_miss_suggestion(target)
            test_target = path
        else:
            test_target = self.artificer.workspace
        argv = [sys.executable, "-m", "pytest", "-x", "--tb=short", test_target]
        try:
            proc = subprocess.run(
                argv, capture_output=True, text=True,
                timeout=self.cfg.execution.subprocess_timeout,
                env=self._child_env(),
            )
        except subprocess.TimeoutExpired:
            return f"TEST timed out at {self.cfg.execution.subprocess_timeout}s."
        except FileNotFoundError:
            return ("ERROR: pytest not installed. Use INSTALL: pytest to add it, "
                    "then retry TEST.")

        verdict = "PASS" if proc.returncode == 0 else "FAIL"
        out = (proc.stdout or "").strip()[-3500:]
        err = (proc.stderr or "").strip()[-1000:]
        report = [f"TEST → {verdict} (rc={proc.returncode}, target={target or 'workspace'})"]
        if out:
            report.append("STDOUT:\n" + out)
        if err:
            report.append("STDERR:\n" + err)
        return "\n".join(report)

    # ==================================================================== DOCS
    def docs(self, symbol: str) -> str:
        """Python stdlib documentation via pydoc. Offline, deterministic."""
        symbol = symbol.strip()
        if not symbol:
            return "ERROR: DOCS needs a symbol (e.g. DOCS: itertools.chain)."
        try:
            proc = subprocess.run(
                [sys.executable, "-m", "pydoc", symbol],
                capture_output=True, text=True, timeout=15,
                env=self._child_env(),
            )
        except subprocess.TimeoutExpired:
            return f"ERROR: pydoc lookup for '{symbol}' timed out."
        except Exception as e:  # noqa: BLE001
            return f"ERROR: pydoc failed: {e}"

        out = (proc.stdout or "").strip()
        if not out:
            # pydoc writes "no Python documentation found" to stderr in some versions.
            return f"DOCS '{symbol}': not found in this Python's stdlib.\n{proc.stderr.strip()[:500]}"
        return f"DOCS {symbol}:\n{out[:3800]}"

    # ================================================================ RESEARCH
    # Python-shape detector — only when the query is actually about Python code
    # do we steer toward docs.python.org / StackOverflow. Live 2026-06-09:
    # unconditional bias appended "python documentation OR site:stackoverflow.com
    # OR site:docs.python.org" to a topology query ("persistent homology, stable
    # barcodes, symplectic geometry"), and the top result came back as Python
    # 3.14 release notes — which became an impossible-to-reproduce source_hint
    # in the cite_research obligation and triggered the recursive lockup.
    _PYTHON_SHAPE_RE = re.compile(
        # NOTE 2026-06-10: `self` removed — it false-matches "self-attention"
        # in ML/topology queries and triggers Python-docs bias on theory work.
        # `self.X` is still caught downstream by the dotted-lowercase pattern
        # (`\b[a-z_]{3,}\.[a-z_]{3,}\b`). Bare `self` is too generic.
        r"\b(?:"
        r"import|from\s+\w+\s+import|def\s+\w|class\s+\w|"
        r"__\w+__|"
        r"\w+(?:Error|Exception)|"
        r"numpy|scipy|pandas|sklearn|torch|tensorflow|matplotlib|"
        r"flask|django|pytest|asyncio|requests|pyplot|"
        r"stackoverflow|pypi|cpython|docstring|"
        r"python(?:\s|$|\d|\.)"
        r")\b|"
        r"\.py\b|"
        r"\b[a-z_]{3,}\.[a-z_]{3,}\b",
        re.IGNORECASE,
    )

    # Academic domains that surface papers rather than tutorial blog posts.
    _ACADEMIC_DOMAINS = (
        "site:arxiv.org OR site:aclanthology.org OR site:semanticscholar.org"
        " OR site:scholar.google.com OR site:springer.com OR site:acm.org"
    )
    # Signals that a query is CS-theory / linguistics / mathematics and would
    # benefit from academic-paper bias rather than Python-doc bias.
    _ACADEMIC_SHAPE_RE = re.compile(
        r"\b(grammar|parsing|categorial|combinatory|algebra|constraint|"
        r"entropy|topology|manifold|lattice|semiring|morphism|calculus|"
        r"formal|linguistic|syntax|semantics|inference|optimization|"
        r"theorem|algebra|stochastic|probabilistic|bayesian|markov)\b",
        re.IGNORECASE,
    )

    def research(self, query: str, limit: int = 4) -> str:
        """
        Web search with smart query biasing:
        - Python-shaped queries  → docs.python.org / StackOverflow
        - CS-theory / linguistics → arXiv / ACL Anthology / SemanticScholar
        - Everything else        → verbatim (avoids poisoning with irrelevant bias)
        """
        q = query or ""
        # REAL PAPERS BEFORE FAKE ONES. _ACADEMIC_DOMAINS below asks a general
        # web index for what a literature API returns natively, and the file
        # that receives it already records the outcome: artificer.py:1041,
        # "scholarly 'site:arxiv.org OR ...' filters on niche queries returned
        # zero results". So when the query maps onto terms the literature
        # actually indexes, go and get the literature.
        #
        # The test for "is this a paper question" is literature.translate()
        # itself rather than a second keyword regex: _ACADEMIC_SHAPE_RE knows
        # about manifolds and morphisms and has never heard of vagal tone or
        # interoception, which is most of what I wonder about, and a regex
        # kept in step with a term map by hand is a regex that falls behind.
        if not self._PYTHON_SHAPE_RE.search(q):
            try:
                import literature as _lit  # noqa: PLC0415
                _lq = _lit.translate(q)
                if _lq:
                    _lres = _lit.ask(q, limit=limit)
                    _ltext = _lit.format_as_search(_lres)
                    if _ltext:
                        log.info(f"Research via literature: {_lres['found']} "
                                 f"papers for {_lres['query']!r}")
                        return _ltext
                    log.info("Research: literature had nothing, falling back "
                             "to the open web.")
            except Exception as _le:  # noqa: BLE001
                log.warning(f"Research: literature path suppressed: {_le}")
        if self._PYTHON_SHAPE_RE.search(q):
            biased = f"{q} python documentation OR site:stackoverflow.com OR site:docs.python.org"
        elif self._ACADEMIC_SHAPE_RE.search(q):
            biased = f"{q} {self._ACADEMIC_DOMAINS}"
        else:
            biased = q
        log.info(f"Research query: {q}")
        out = self.artificer.web_research(biased, limit=limit)
        # 2026-07-10 (Run 32): if OUR domain bias found nothing, retry the
        # query verbatim before reporting failure -- the old error told me
        # to "drop the site: filters" that this method, not I, had added.
        if biased != q and self._no_hits(out):
            log.info("Research bias found nothing - retrying verbatim.")
            retry = self.artificer.web_research(q, limit=limit)
            if not self._no_hits(retry):
                return retry
        return out

    @staticmethod
    def _no_hits(reply: str) -> bool:
        r = (reply or "").lower()
        return "returned no relevant data" in r or "no results" in r

    # ============================================================== INTERNALS

    def _list_astra_tools_inventory(self) -> str:
        """List project-root astra_tools/*.py with top-level exports (READ surface)."""
        tools = os.path.join(self.base, "astra_tools")
        if not os.path.isdir(tools):
            return (
                "ERROR: astra_tools/ directory not found at project root. "
                "Seed fractals.py / topology.py / betti_calculator.py before boot."
            )
        lines = [
            "=== astra_tools/ inventory (real modules on disk) ===",
            f"path: {tools}",
            "Import with: from astra_tools.<module> import <name>",
            "",
        ]
        for fname in sorted(os.listdir(tools)):
            if not fname.endswith(".py") or fname.startswith("_"):
                continue
            mod = fname[:-3]
            path = os.path.join(tools, fname)
            if not self._allowed_read_path(path):
                continue
            exports = []
            try:
                import ast as _ast
                with open(path, "r", encoding="utf-8", errors="replace") as fh:
                    tree = _ast.parse(fh.read())
                for node in tree.body:
                    if isinstance(node, (_ast.FunctionDef, _ast.AsyncFunctionDef, _ast.ClassDef)):
                        if not node.name.startswith("_"):
                            exports.append(node.name)
                    elif isinstance(node, _ast.Assign):
                        for t in node.targets:
                            if isinstance(t, _ast.Name) and t.id == "__all__":
                                if isinstance(node.value, (_ast.List, _ast.Tuple)):
                                    exports = [
                                        e.value for e in node.value.elts
                                        if isinstance(e, _ast.Constant)
                                        and isinstance(e.value, str)
                                    ]
            except Exception:  # noqa: BLE001
                exports = []
            exp_s = ", ".join(exports) if exports else "(no public def/class parsed)"
            lines.append(f"  {fname}")
            lines.append(f"    exports: {exp_s}")
            lines.append(f"    READ: astra_tools/{fname}")
        lines.append("=== end astra_tools inventory ===")
        return "\n".join(lines)


    def _allowed_read_path(self, path: str) -> bool:
        """Apply one policy to exact resolution, fallback, grep and inventory."""
        try:
            logical = os.path.normcase(os.path.abspath(path))
            physical = os.path.normcase(os.path.realpath(path))
            project = os.path.normcase(os.path.realpath(self.base))
            if not os.path.isfile(path) or os.path.commonpath([project, physical]) != project:
                return False
            basename = os.path.basename(logical).casefold()
            if basename in {name.casefold() for name in _FORBIDDEN_BASENAMES}:
                return False
            if not basename.endswith(_TEXT_EXTS):
                return False
            forbidden = {name.casefold() for name in _FORBIDDEN_DIRS}
            for candidate in (logical, physical):
                relative = os.path.relpath(candidate, project).replace("\\", "/")
                if any(part.casefold() in forbidden for part in relative.split("/")[:-1]):
                    return False
            for root in _READ_ROOTS:
                allowed = os.path.normcase(os.path.abspath(os.path.join(self.base, root)))
                resolved = os.path.normcase(os.path.realpath(allowed))
                if (os.path.commonpath([allowed, logical]) == allowed
                        and os.path.commonpath([resolved, physical]) == resolved):
                    return True
        except (OSError, ValueError, TypeError):
            pass
        return False

    def _resolve(self, target: str, search_executable: bool = False) -> Optional[str]:
        """
        Resolve `target` to an absolute path inside the allowed roots. Returns
        None if not found or if it would escape the sandbox.

        Forgiveness rule: if `search_executable` and the verbatim resolution fails
        (including traversal-looking paths like `../astra_tools/foo.py`, which the
        Architect uses habitually), we fall back to a basename match across every
        allowed root. The sandbox is preserved because the fallback ONLY accepts a
        path that actually lives inside an allowed root.
        """
        if not target:
            return None
        clean = target.strip().strip("'\"").replace("\\", "/")
        if clean.startswith("astra_workspace/"):
            clean = clean[len("astra_workspace/"):]
        if os.path.isabs(clean):
            # Absolute paths are always rejected; never executable-fallback them.
            return None
        base = os.path.basename(clean)
        if base.casefold() in {name.casefold() for name in _FORBIDDEN_BASENAMES}:
            return None
        workspace_root = os.path.abspath(os.path.join(self.base, "astra_workspace"))
        if "/" not in clean:
            preferred_rels = []
            if base.startswith("exp_") and base.endswith(".py"):
                preferred_rels.append(os.path.join("paper", "experiments", base))
            if base.lower().endswith((".json", ".csv", ".tsv", ".png", ".jpg", ".jpeg", ".svg")):
                preferred_rels.append(os.path.join("paper", "figures", base))
            for rel in preferred_rels:
                candidate = os.path.join(workspace_root, rel)
                if self._allowed_read_path(candidate):
                    return os.path.abspath(candidate)

        # Reject `..` for non-executable reads (read sandbox is strict).
        is_traversal = ".." in clean.split("/")
        if is_traversal and not search_executable:
            return None

        # Try the verbatim path against each root first (skipped if traversal).
        # Exact relative paths must win before any basename fallback. Otherwise
        # READ: paper/experiments/result.json can accidentally resolve to an
        # unrelated result.json elsewhere in the workspace.
        if not is_traversal:
            # Architect frequently omits the .py extension (e.g.
            # `READ: paper/experiments/exp_foo`). Try the verbatim path AND, when
            # the basename has no extension, the .py form — otherwise the read
            # fails, poisons missing_files, and the V4 layer refuses every later
            # attempt on the real .py file. (live 2026-06-28 READ loop)
            _path_variants = [clean]
            if "." not in base:
                _path_variants.append(clean + ".py")
            # Paths that already include a read-root prefix (READ: astra_tools/foo.py)
            # must resolve under project base without doubling the root.
            for _pv in _path_variants:
                if any(_pv == r or _pv.startswith(r + "/") for r in _READ_ROOTS if r):
                    candidate = os.path.join(self.base, _pv)
                    if self._allowed_read_path(candidate):
                        return os.path.abspath(candidate)
            for root in _READ_ROOTS:
                for _pv in _path_variants:
                    # Avoid astra_tools/astra_tools/foo when _pv already has the root
                    if root and (_pv == root or _pv.startswith(root + "/")):
                        continue
                    candidate = (os.path.join(self.base, root, _pv) if root
                                 else os.path.join(self.base, _pv))
                    if self._allowed_read_path(candidate):
                        return os.path.abspath(candidate)
        # Recursive basename fallback for normal reads.
        # If the Architect says READ: foo.py but the file lives at
        # paper/experiments/foo.py, allow it only when there is exactly one match.
        if not search_executable:
            _base_variants = {base}
            if "." not in base:   # extensionless -> also match the .py source
                _base_variants.add(base + ".py")
            matches = [
                path for path in self._iter_files("*")
                if os.path.basename(path) in _base_variants
            ]

            if len(matches) == 1:
                return os.path.abspath(matches[0])

            if len(matches) > 1:
                workspace_matches = [
                    path for path in matches
                    if os.path.commonpath([workspace_root, os.path.abspath(path)]) == workspace_root
                ]
                if len(workspace_matches) == 1:
                    return os.path.abspath(workspace_matches[0])
                if len(workspace_matches) > 1:
                    ranked = sorted(
                        workspace_matches,
                        key=lambda path: (
                            len(os.path.relpath(path, workspace_root).split(os.sep)),
                            len(os.path.relpath(path, workspace_root)),
                        ),
                    )
                    best = ranked[0]
                    best_key = (
                        len(os.path.relpath(best, workspace_root).split(os.sep)),
                        len(os.path.relpath(best, workspace_root)),
                    )
                    tied = [
                        path for path in ranked
                        if (
                            len(os.path.relpath(path, workspace_root).split(os.sep)),
                            len(os.path.relpath(path, workspace_root)),
                        ) == best_key
                    ]
                    if len(tied) == 1:
                        return os.path.abspath(best)
                return None
            
        # Basename fallback for executable lookups — finds .py files anywhere in
        # the allowed roots regardless of the path the Architect wrote.
        if search_executable:
            matches = [
                path for path in self._iter_files("*.py")
                if os.path.basename(path) == base
            ]
            if len(matches) == 1:
                return os.path.abspath(matches[0])
            workspace_matches = [
                path for path in matches
                if os.path.commonpath([workspace_root, os.path.abspath(path)]) == workspace_root
            ]
            for preferred in workspace_matches:
                rel = os.path.relpath(preferred, workspace_root).replace(os.sep, "/")
                if rel == f"paper/experiments/{base}":
                    return os.path.abspath(preferred)

        # Run 61 (live 2026-07-20 21:31-21:38): I name an experiment
        # 'reduce_point_count' but the artificer writes it to disk as
        # 'exp_reduce_point_count.py'; my later DEBUG/READ then misses
        # because I never learns about the exp_ rename. LAST RESORT ONLY --
        # runs after every verbatim and basename attempt has failed, so a
        # real file always resolves first -- map a bare experiment name to
        # its exp_-prefixed file WHEN THAT FILE EXISTS. Never invents a path.
        _stem = base[:-3] if base.endswith(".py") else base
        if _stem and not _stem.startswith("exp_"):
            _exp = os.path.join(workspace_root, "paper", "experiments",
                                "exp_" + _stem + ".py")
            if self._allowed_read_path(_exp):
                return os.path.abspath(_exp)

        return None

    def _iter_files(self, glob_filter: str):
        """Yield every readable file under the allowed roots that matches glob."""
        for root in _READ_ROOTS:
            root_path = os.path.join(self.base, root) if root else self.base
            if not os.path.isdir(root_path):
                continue
            for dirpath, dirnames, filenames in os.walk(root_path):
                # Prune forbidden dirs in-place
                dirnames[:] = [d for d in dirnames if d.casefold() not in
                               {name.casefold() for name in _FORBIDDEN_DIRS}]
                # Don't recurse into other allowed roots from the project root
                if root == "":
                    dirnames[:] = [d for d in dirnames if d not in
                                   {r for r in _READ_ROOTS if r}]
                for fname in filenames:
                    if fname in _FORBIDDEN_BASENAMES:
                        continue
                    if not fnmatch.fnmatch(fname, glob_filter):
                        continue
                    if not fname.lower().endswith(_TEXT_EXTS):
                        continue
                    path = os.path.join(dirpath, fname)
                    if self._allowed_read_path(path):
                        yield path

    # Names of the cognitive-architecture modules (the files inside csm/).
    # If the Architect tries to READ one of these, the resolver returns None
    # because csm/ is NOT in _READ_ROOTS — but the error message has to
    # explain why so I don't conclude "the file is missing" and try to
    # WRITE my own version (which is exactly how I got into the
    # brain.py confabulation loop in the previous trace).
    _COGNITIVE_ARCH_NAMES = frozenset({
        "brain.py", "dream.py", "artificer.py", "coder.py", "app.py",
        "main.py", "state.py", "vessel.py", "persona.py", "affect.py",
        "ears.py", "mouth.py", "eyes.py", "compass.py", "whisper.py",
        "omega.py", "omega_bridge.py", "loom.py", "oracle.py",
        "counterfactual.py", "curator.py", "calibration.py", "efficacy.py",
        "embedder.py", "jurist.py", "llm.py", "log.py", "config.py",
        "coping.py", "glassmind.py", "participant.py", "reasoner.py",
    })

    def _near_miss_suggestion(self, target: str) -> str:
        """When a path doesn't resolve, suggest the closest filenames we do have.

        Special-cases the cognitive-architecture filenames: if I's trying
        to read brain.py / dream.py / artificer.py etc., the answer isn't
        "did you mean foo.py" — it's "those are reserved names for my own
        source code, pick a project-specific filename instead."
        """
        target_base = os.path.basename(target.strip().strip("'\""))

        # Reserved-name guard — explain the sandbox before suggesting matches.
        if target_base in self._COGNITIVE_ARCH_NAMES:
            return (
                f"ERROR: '{target}' is the name of one of Astra's own "
                f"cognitive-architecture modules (the code that runs HER). "
                f"READ is sandboxed to my workspace / tools / archives — it "
                f"cannot reach my source. If you meant a project file, "
                f"choose a project-specific name (NOT '{target_base}'). If "
                f"I've already WRITTEN a project file by that name, the "
                f"sandbox guard prevents the resolver from finding it; "
                f"rename my file to something distinct from the system "
                f"module (e.g. '{target_base.replace('.py', '_demo.py')}' or "
                f"'{target_base.replace('.py', '_v1.py')}'), re-WRITE, and "
                f"READ that instead."
            )

        all_files: List[str] = []
        for path in self._iter_files("*"):
            rel = os.path.relpath(path, self.base)
            all_files.append(rel)
        bases = [os.path.basename(f) for f in all_files]
        matches = difflib.get_close_matches(target_base, bases, n=3, cutoff=0.6)
        if matches:
            # Resolve back to the full relative paths
            sugg = []
            for m in matches:
                for f in all_files:
                    if os.path.basename(f) == m:
                        sugg.append(f)
                        break
            # Detect archive-only matches: if every suggestion lives under
            # paper_archive/, the file is retired.  Steer ASTRA away from
            # reading archive paths — I must FORGE a fresh experiment instead.
            all_archive = all("paper_archive" in s.replace("\\", "/") for s in sugg)
            if all_archive:
                _hint = target_base.replace(".py", "_v2.py")
                return (
                    f"ERROR: '{target}' not found in my active code surface. "
                    f"Archive-only matches found: {' | '.join(sugg)}. "
                    f"CRITICAL: Do NOT read from paper_archive — those files belong "
                    f"to finished past projects and CANNOT be run here. "
                    f"I must FORGE a new experiment with a UNIQUE name (e.g. "
                    f"'{_hint}') in paper/experiments/."
                )
            return (f"ERROR: '{target}' not found in my code surface "
                    f"(workspace / tools / archives). "
                    f"Closest matches: {' | '.join(sugg)}")
        return (f"ERROR: '{target}' not found in Astra's code surface "
                f"(searched: workspace, tools, archives -- my own source "
                f"code is intentionally out of reach).")


__all__ = ["Coder"]
