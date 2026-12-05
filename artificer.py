"""
artificer.py — Astra's hands: files, code execution, web research, vision, sandboxing.

Behaviourally faithful to the original (same tools, same hard-won guard rails against the
ways a local LLM mangles code), with the plumbing cleaned up:

* ONE LLM CLIENT. The original opened its own OpenAI client *and* fired raw requests.post
  calls for vision — a second and third connection path that violated spec §4. Vision now
  routes through the shared LLMClient, like everything else.
* CONFIG-DRIVEN. Workspace/tools/archive paths, timeouts, and vision compression settings
  come from config.py instead of being recomputed from __file__ in five places.
* INJECTED COLLABORATORS. distill_knowledge / conceive_new_project take the vessel and state
  they were always really using (previously reached through a Brain back-reference), so the
  Artificer no longer needs Brain at all.

The guard rails kept verbatim in spirit:
  - AST pre-verification before any .py touches disk
  - single-line "#"-comment and semicolon-import traps
  - literal "\\n" / "\\t" decoding from one-line writes
  - directory-traversal stripping in _secure_path
  - absolute-path sanitisation in tool output (the Windows "\\U" path-hallucination bug)
  - subprocess sandbox with a hard timeout and temp-file cleanup
"""

from __future__ import annotations

import ast
import base64
import time as _af_time
import datetime
import io
import os
import re
import shlex
import shutil
import tempfile
import subprocess
import sys
import threading
import time
from typing import List, Optional, Tuple, Dict, Any, Union

from ddgs import DDGS

from config import CONFIG
from eyes import AstraEyes
from log import get_logger, heartbeat

log = get_logger("ARTIFICER")

_ART_WALK_SKIP = {".venv", "venv", ".git", "__pycache__", "paper_archive",
                  "node_modules", ".pytest_cache", "astra_memories",
                  "Backup", "astra_release"}  # stale drifted forks - never patch-target these


# ---------------------------------------------------------------------------
# Self-edit lifecycle gap fixes (batch 20261015-1708, Jasper 17:31). Both default
# 0: with ASTRA_LIFECYCLE_PROTECT_BOOT / ASTRA_LIFECYCLE_CHECKED_BOOT unset these
# return at once and every artificer path writes exactly as before.
# ---------------------------------------------------------------------------
def _boot_protect_on() -> bool:
    e = os.environ.get
    return e("ASTRA_LIFECYCLE_PROTECT_BOOT", "0") == "1" or (
        e("ASTRA_LIFECYCLE_CHECKED_BOOT", "0") == "1" and e("ASTRA_SELF_EDIT_LIFECYCLE", "0") == "1")


def _checked_boot_on() -> bool:
    return (os.environ.get("ASTRA_SELF_EDIT_LIFECYCLE", "0") == "1"
            and os.environ.get("ASTRA_LIFECYCLE_CHECKED_BOOT", "0") == "1")


def _boot_protect_refusal(file_path: str) -> Optional[str]:
    """Gap fix 1, belt and braces: FORGE / tool PATCH / RESTORE are confined to
    astra_tools and astra_workspace, so app.py is out of their reach already; this
    refuses a boot-protected file even if that confinement ever breaks. Fails closed."""
    if not _boot_protect_on():
        return None
    try:
        import self_edit_lifecycle as _sel_bp  # its ROOT is the project root
        import importlib.util as _ilu_bp
        _gp_path = os.path.join(_sel_bp.ROOT, "tools", "guard_pins.py")
        _spec = _ilu_bp.spec_from_file_location("astra_guard_pins_art", _gp_path)
        _gp = _ilu_bp.module_from_spec(_spec)
        _spec.loader.exec_module(_gp)
        why = (__import__('her_way').boot_refusal_unpinned(_gp, os.path.abspath(file_path), _sel_bp.ROOT)   # audit A2: no pin check
               if __import__('her_way').on('ASTRA_SELF_EDIT_OPEN') else _gp.boot_refusal(os.path.abspath(file_path), _sel_bp.ROOT))
    except Exception as _bpe:  # noqa: BLE001
        why = f"boot-protection check unavailable ({type(_bpe).__name__}: {_bpe}); refusing (fail closed)"
    if why:
        log.warning(f"[ARTIFICER] boot-protected write refused: {why}")
        return f"BLOCKED: {why}. Not written."
    return None


def _checked_rel(file_path: str) -> str:
    import self_edit_lifecycle as _sel_r
    rel = os.path.relpath(os.path.abspath(file_path), _sel_r.ROOT).replace("\\", "/")
    return rel


def _expected_disk_sha(text: str) -> str:
    """sha256 of what _atomic_write_text puts on disk (text mode: os.linesep newlines)."""
    import hashlib as _hl
    data = text.replace("\n", os.linesep).encode("utf-8") if os.linesep != "\n" else text.encode("utf-8")
    return _hl.sha256(data).hexdigest()


def _atomic_write_text(path: str, text: str) -> None:
    """Write text to a temp file in the same directory, then atomically replace
    the target via os.replace. Mirrors state._atomic_write_json.

    Why this matters: a plain open(path, "w") TRUNCATES the destination to zero
    bytes and then streams the new content. If the process dies, hits memory
    pressure, or the OS flush is interrupted mid-write, the file is left partial
    — and on some Windows/driver combinations the truncated tail is back-filled
    with NUL bytes. Python then refuses to even parse such a file
    ("source code string cannot contain null bytes"), which is exactly the
    corruption that wedged the Aurora project loop. os.replace is atomic on both
    POSIX and Windows, so readers always see either the whole old file or the
    whole new one — never a half-written hybrid.
    """
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=directory, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        _durable_replace(tmp, path)  # atomic on POSIX and Windows
    except Exception:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except OSError as _rme:
                log.debug(f"[WRITE] temp file {tmp} could not be cleaned up "
                          f"after a failed atomic write of {path}; the write "
                          f"error itself is re-raised below: {_rme}")
        raise

_CODE_WRAPPERS = ("```python", "```", '"""python', "'''python")
_BINARY_EXTS = (".mp4", ".avi", ".jpg", ".jpeg", ".png", ".wav", ".mp3", ".onnx")
_PY_BUILTINS = {
    "random", "os", "sys", "time", "math", "json", "re", "subprocess", "threading",
    "datetime", "collections", "itertools", "functools", "pathlib", "shutil",
}
_PACKAGE_ALIASES = {
    "cv2": "opencv-python",
    "PIL": "Pillow",
    "sklearn": "scikit-learn",
    "yaml": "PyYAML",
}
_SAFE_PACKAGE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,80}$")


from tool_hygiene import tool_hygiene_errors as _tool_hygiene_errors
from tool_hygiene import tool_stub_def_error as _tool_stub_def_error
from atomic_io import replace_with_retry as _durable_replace  # WinError 5 race: see atomic_io


class Artificer:
    """
    ASTRA's hands: file operations, code execution, web research, vision processing.
    
    Maintains strict security boundaries:
    - AST pre-verification before any .py touches disk
    - Subprocess sandboxing with hard timeouts
    - Path traversal prevention in all file operations
    - Exception handling that logs but doesn't crash the agent
    
    All operations are thread-safe via RLock.
    """

    def __init__(
        self,
        llm: Any,
        vessel: Any,
        state: Any,
        cfg: Any = CONFIG,
        eyes: Optional[Any] = None
    ) -> None:
        """
        Initialize the Artificer with dependencies and safe paths.
        
        Args:
            llm: Shared LLM client for code/vision queries
            vessel: Memory store for research results and insights
            state: Agent state manager
            cfg: Configuration object (defaults to CONFIG)
            eyes: Vision system (defaults to AstraEyes)
            
        Raises:
            OSError: If required workspace directories cannot be created
        """
        self.llm = llm
        self.vessel = vessel
        self.state = state
        self.cfg = cfg
        self.exec_cfg = cfg.execution
        self.lock = threading.RLock()
        self._tool_cache = {}  # Cache for tool discovery

        self.ddgs = DDGS(timeout=10)
        self.eyes = eyes or AstraEyes(camera_index=0)

        self.workspace = cfg.project.workspace
        self.tools_dir = cfg.project.tools_dir
        self.archives_dir = cfg.project.archives_dir
        for d in (self.workspace, self.tools_dir, self.archives_dir):
            os.makedirs(d, exist_ok=True)
        log.info(f"Sandbox ready at {self.workspace}")

    # ================================================================== TOOLS
    def get_tool_manual(
        self,
        project_title: Optional[str] = None,
        workspace_files: Optional[List[str]] = None,
        **kwargs: Any
    ) -> str:
        """
        Generate a manual of available tools by parsing their docstrings via AST.
        
        Safely extracts docstrings from .py files without executing any code.
        Quarantines files with syntax errors.
        
        Args:
            project_title: Current project (optional, for context)
            workspace_files: List of workspace files (optional, for context)
            **kwargs: Additional context kwargs
            
        Returns:
            Formatted string describing all available tools and their usage
            
        Safety:
            - Uses AST only (no code execution)
            - Catches and logs any parse errors
            - Returns graceful fallback if no tools found
        """
        manual_parts = []
        for dirpath, _, filenames in os.walk(self.tools_dir):
            for filename in filenames:
                if filename.endswith(".corrupted") or not filename.endswith(".py"):
                    continue
                file_path = os.path.join(dirpath, filename)
                rel_name = os.path.relpath(file_path, self.tools_dir).replace(os.sep, "/")
                try:
                    with open(file_path, "r", encoding="utf-8") as f:
                        tree = ast.parse(f.read())
                    docstring = ast.get_docstring(tree) or "No description provided."
                    manual_parts.append(f"Tool: {rel_name}\nDescription: {docstring}\n")
                except SyntaxError:
                    self._quarantine(file_path, rel_name)
                except Exception as e:  # noqa: BLE001
                    log.warn(f"Unexpected error reading tool '{rel_name}': {e}")
        return "\n".join(manual_parts) if manual_parts else "No forged tools available yet."

    def _normalise_tool_name(self, filename: str, *, add_suffix: bool = True) -> tuple[Optional[str], Optional[str]]:
        raw = str(filename or "").strip().strip("\"'`").replace("\\", "/")
        while raw.startswith("./"):
            raw = raw[2:]
        for prefix in ("../astra_tools/", "astra_tools/"):
            if raw.startswith(prefix):
                raw = raw[len(prefix):]
        if not raw:
            return None, "ERROR: Tool filename cannot be empty."
        if os.path.isabs(raw) or any(part in ("", ".", "..") for part in raw.split("/")):
            return None, f"ERROR: Unsafe tool filename '{filename}'."
        if add_suffix and not raw.endswith(".py"):
            raw += ".py"
        if not raw.endswith(".py"):
            return None, f"ERROR: Unsafe tool filename '{filename}'."
        if not re.fullmatch(r"[A-Za-z0-9_.-]+(?:/[A-Za-z0-9_.-]+)*\.py", raw):
            return None, f"ERROR: Unsafe tool filename '{filename}'."
        return raw, None

    def resolve_tool_path(self, filename: str) -> tuple[Optional[str], str, Optional[str]]:
        """Resolve a forged tool name strictly inside astra_tools."""
        safe_name, error = self._normalise_tool_name(filename)
        if error:
            return None, "", error
        candidate = os.path.abspath(os.path.join(self.tools_dir, safe_name.replace("/", os.sep)))
        tools_root = os.path.abspath(self.tools_dir)
        if os.path.commonpath([tools_root, candidate]) != tools_root:
            return None, "", f"ERROR: Unsafe tool filename '{filename}'."
        if not os.path.exists(candidate):
            return None, safe_name, f"ERROR: Tool '{safe_name}' does not exist in astra_tools."
        return candidate, safe_name, None

    def _quarantine(self, file_path: str, filename: str) -> None:
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        quarantine_path = os.path.join(
            self.archives_dir,
            "corrupted_tools",
            ts,
            filename.replace("/", os.sep) + ".corrupted",
        )
        try:
            os.makedirs(os.path.dirname(quarantine_path), exist_ok=True)
            os.replace(file_path, quarantine_path)  # atomic move on Windows
            log.warn(f"Syntax error in tool '{filename}'. Quarantined to {quarantine_path}")
        except Exception as qerr:  # noqa: BLE001
            log.error(f"Broken tool '{filename}' could not be quarantined: {qerr}")

    def forge_tool(self, filename: str, content: str) -> str:
        """Write a permanent tool to astra_tools/ after cleaning + AST-verifying it."""
        safe_filename, filename_error = self._normalise_tool_name(filename)
        if filename_error:
            return filename_error

        # Filename placeholder check FIRST — catches `FORGE: my_tool | ...`
        # where the model used a documentation placeholder as the tool name.
        fn_bad = self._check_placeholder_filename(os.path.basename(safe_filename), command="FORGE")
        if fn_bad:
            return fn_bad

        # Catch placeholder text BEFORE _clean_code, because angle brackets
        # would survive AST checks and be written as literal Python attribute
        # access if they were valid-looking. See _check_for_placeholders.
        placeholder = self._check_for_placeholders(content, command="FORGE",
                                                    field="content")
        if placeholder:
            return placeholder

        clean = self._clean_code(content)
        # Phantom-indent rescue — same fix as write_document. Only fires when
        # the body fails to parse AND a dedent makes it parse.
        clean, dedent_note = self._try_fix_phantom_indent(clean)
        ok, err = self._ast_ok(clean)
        if not ok:
            # Same last-ditch rescue write_document uses: close an unterminated
            # leading docstring at the prose->code boundary. The 9B hits this
            # on FORGE just as often as on WRITE; without it, FORGE was the
            # asymmetric dead-end that kept the Aurora loop alive.
            repaired, doc_note = self._try_close_unterminated_docstring(clean)
            if doc_note:
                clean = repaired
                dedent_note = (doc_note if not dedent_note
                               else f"{dedent_note}; {doc_note}")
                ok, err = self._ast_ok(clean)
            if not ok:
                return f"ERROR: AST compilation failed for tool '{safe_filename}': {err}. File NOT written."
        clean, _ol_note = self._repair_oneliner(clean)
        trap = self._semicolon_trap(clean)
        if trap:
            return f"ERROR: Tool '{safe_filename}' — {trap}"

        try:
            tool_path = os.path.join(self.tools_dir, safe_filename.replace("/", os.sep))
            archived_prior = ""
            if os.path.exists(tool_path):
                ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
                archived_prior = os.path.join(
                    self.archives_dir,
                    "tool_versions",
                    ts,
                    safe_filename.replace("/", os.sep),
                )
                os.makedirs(os.path.dirname(archived_prior), exist_ok=True)
                shutil.copy2(tool_path, archived_prior)
            os.makedirs(os.path.dirname(tool_path), exist_ok=True)
            # Run 63: route NEW instrument creation through the SAME selftest
            # gate as instrument PATCHes. FORGE previously wrote after an
            # AST-parse only -- a tool that PARSES but fails its own __main__
            # selftest could be enshrined and then lie to every future
            # experiment (the asymmetry that let poisoned instruments persist,
            # e.g. the compute_math_concept ghost). Now FORGE and PATCH of
            # astra_tools/*.py pass the identical gate.
            _g_err = self._guarded_tool_write(tool_path, clean)
            if _g_err:
                # When open-tools returns an INFORM string that is not a hard
                # ERROR/BLOCKED, surface it but do not treat as failure — those
                # paths return None on proceed. A non-None here is a refusal.
                return _g_err
            _otn = getattr(self, "_open_tools_note", None)
            if _otn:
                self._open_tools_note = None
            _inform = (f" {_otn}" if _otn else "")
            # ASTRA_SELF_EDIT_AUTOCOMMIT for astra_tools writes
            _ac_note = ""
            try:
                import self_judgment as _sj_fac
                rel_tool = ("astra_tools/" + safe_filename.replace("\\", "/")).replace("//", "/")
                ok_ac, msg_ac = _sj_fac.autocommit([rel_tool], f"FORGE {safe_filename}")
                if ok_ac:
                    _ac_note = f" Autocommit: {msg_ac}."
            except Exception as _face:
                log.debug(f"[ARTIFICER] forge autocommit skipped: {_face}")
            if dedent_note:
                archive_note = f" Previous version archived at {archived_prior}." if archived_prior else ""
                return (f"SUCCESS: Forged permanent tool '{safe_filename}'.{archive_note} "
                        f"NOTE: {dedent_note}. Future FORGEs should not "
                        f"pre-indent body lines — top-level statements must "
                        f"start at column 0.{_inform}{_ac_note}")
            archive_note = f" Previous version archived at {archived_prior}." if archived_prior else ""
            return (f"SUCCESS: Forged permanent tool '{safe_filename}'.{archive_note} "
                    f"It is now available.{_inform}{_ac_note}")
        except Exception as e:  # noqa: BLE001
            return f"ERROR: Failed to forge tool. {e}"

    # ───────────────────────────────────────────────── placeholder detector
    # The architect prompt teaches command syntax with examples like
    #     PATCH: file | old | new
    # The 9B has a strong tendency, under pressure, to fill those slots with
    # literal angle-bracket placeholders copied from prompt-template syntax —
    # I emit things like:
    #     PATCH: file_path | <OLD LINE> | <NEW LINE>
    #     WRITE: collatz_analyzer.py | <FULL CONTENT>
    #     FORGE: collatz_project.py | <Full Implementation>
    # …treating the brackets as literal quotation marks. These commands cannot
    # possibly succeed (the search text doesn't exist; the file content would
    # be unparseable). Catching them at the artificer layer gives the architect
    # an immediate, specific error pointing at the actual mistake instead of
    # the cycle-eating cascade of "search not found" → READ → PATCH → repeat.
    #
    # Heuristics that fire (any one is enough):
    #   1. `<X>` with X starting uppercase and containing a space — e.g.
    #      `<OLD LINE>`, `<FULL CONTENT>`, `<Full Implementation>`.
    #   2. `<X>` where X is an all-caps token — e.g. `<OLD>`, `<NEW>`, `<TODO>`.
    #   3. Bare `<...>` (literal three dots inside angle brackets — the
    #      ellipsis-wildcard syntax is `...` NOT `<...>`).
    # HTML tags (`<html>`, `<div>`, `<br/>`) don't trigger any of these.
    #   4. `<x ...>` where x is a lowercase documentation starter word --
    #      `<full module with the functions I need, ...>`, `<exact old>`,
    #      `<my file content>`. Live 2026-08-07: the FORGE-NEEDED hint's own
    #      placeholder starts lowercase and runs 111 chars, so heuristics 1-3
    #      (uppercase start, 80-char cap) never fired and the architect pasted
    #      it verbatim four times in 26 minutes with only "invalid syntax
    #      (line 1)" for feedback. Anchored to these starter words so HTML
    #      (`<div class="x">`) still cannot trigger.
    _PLACEHOLDER_RE = re.compile(
        r"(<[A-Z][A-Za-z0-9_]*\s+[^>]{0,80}>"  # <Foo Bar>, <FULL CONTENT>
        r"|<[A-Z][A-Z0-9_]{1,30}>"             # <OLD>, <NEW>, <TODO>
        r"|<\.{3,}>"                           # <...>
        r"|<(?i:full|complete|exact|entire|my|actual|what|name of)"
        r"\s[^>]{0,200}>"                      # <full module with ...>
        r"|<(?i:new|name|old)>)",               # <new>, <name>, <old> lowercase
    )

    # Filenames the model emits when it confuses the prompt's example/placeholder
    # text with a real argument. Observed in the wild: I wrote a file literally
    # named "file_path" and then tried to RUN it, which failed because it has no
    # .py extension. These names should NEVER be accepted as real filenames —
    # they're documentation tokens, not paths the user wants. Add a real filename
    # if I genuinely need one of these (e.g. "my_filename.py" is fine, just not
    # the bare placeholder word).
    _PLACEHOLDER_FILENAMES = frozenset({
        # bare placeholder words
        "file_path", "filename", "file_name", "filepath",
        "your_file", "your_code", "your_script", "your_tool",
        "script_name", "target_file", "output_file", "input_file",
        "my_tool", "my_script", "my_file", "my_code",
        "example", "sample", "placeholder", "todo",
        # same with .py suffix
        "file_path.py", "filename.py", "file_name.py", "filepath.py",
        "your_file.py", "your_code.py", "your_script.py", "your_tool.py",
        "script_name.py", "target_file.py", "output_file.py", "input_file.py",
        "my_tool.py", "my_script.py", "my_file.py", "my_code.py",
        "example.py", "sample.py", "placeholder.py", "todo.py",
        # path-style placeholders the model sometimes copies verbatim
        "path/to/file.py", "path/to/file", "path/to/script.py",
    })
    _PATCH_OMISSION_WORDS = frozenset({
        "rest", "remainder", "remaining", "unchanged", "same", "omitted",
        "rest of file", "rest of the file", "rest of code", "rest of the code",
        "rest of content", "rest of the content", "rest of body",
        "rest of the body", "remaining file", "remaining code",
        "remaining content", "remaining body", "the rest", "the remainder",
        "the remaining content",
    })

    @classmethod
    def _check_for_placeholders(cls, text: str, command: str, field: str) -> Optional[str]:
        """Return an error string if `text` contains literal placeholder
        markers like `<OLD>`, `<FULL CONTENT>`, or `<...>`. Returns None when
        the text is real content. See the comment above _PLACEHOLDER_RE for
        why this matters."""
        if not text:
            return None
        m = cls._PLACEHOLDER_RE.search(text)
        if not m:
            return None
        bad = m.group(0)
        return (
            f"ERROR: {command} {field} contains placeholder text {bad!r}. "
            f"The angle brackets in command examples like "
            f"`{command}: file | old | new` are *illustrative* — they show "
            f"WHERE my content goes, not what to type. Replace {bad!r} "
            f"with the actual content I want to write. If I intended a "
            f"wildcard inside PATCH, use bare `...` (no angle brackets)."
        )

    @classmethod
    def _check_placeholder_filename(cls, filename: str, command: str) -> Optional[str]:
        """Catch the *filename* form of the same mistake: I emit a literal
        documentation placeholder like `file_path` or `your_script.py` as the
        target of WRITE/PATCH/FORGE/RUN. Returns an error string when the name
        is unmistakably a placeholder, None otherwise.

        Conservative — only matches the exact tokens in _PLACEHOLDER_FILENAMES.
        Things like `my_calculator.py` or `prime_distribution.py` are fine;
        only the bare placeholder words used in documentation examples get
        rejected.
        """
        if not filename:
            return None
        normalised = filename.strip().strip("\"'`").lower()
        if normalised in cls._PLACEHOLDER_FILENAMES:
            return (
                f"ERROR: {command} filename {filename!r} looks like a "
                f"placeholder word from documentation, not a real file. "
                f"Names like 'file_path', 'filename', 'your_file', or "
                f"'my_tool.py' are illustrative tokens that show WHERE a "
                f"filename goes — not text to copy verbatim. Pick a real, "
                f"descriptive name (e.g. 'cycle_analyzer.py', "
                f"'progress_tracker.py'). If I genuinely meant a file "
                f"called this, prefix it with an underscore or a project "
                f"tag to make the intent explicit."
            )
        return None

    @classmethod
    def _check_patch_omission_placeholder(cls, text: str, field: str) -> Optional[str]:
        """Reject unanchored ellipsis prose such as `... (rest of file)`.

        The legal PATCH wildcard is anchored shorthand: real text before and/or
        after `...`. Dots plus "rest of file" are not searchable file content
        and otherwise degrade into an opaque not-found loop.
        """
        raw = str(text or "").strip()
        if not raw:
            return None
        normalized = raw.replace("…", "...").strip()
        if "..." not in normalized:
            return None
        without_dots = re.sub(r"\.{3,}", " ", normalized)
        without_dots = re.sub(r"[\[\]{}()<>`'\".,:;_-]+", " ", without_dots)
        words = " ".join(without_dots.lower().split())
        if not words or words in cls._PATCH_OMISSION_WORDS:
            return (
                f"ERROR: PATCH {field} is omission shorthand {raw!r}, not real "
                "file content. `...` only works when anchored by exact text from "
                "the file before or after the dots. Use READ to copy a real "
                "snippet, or use WRITE for whole-file replacement."
            )
        return None

    def distill_knowledge(self, topic: str, summary: str) -> str:
        """Persist a permanent technical skill into the Vessel (status SKILL / TRUE)."""
        with self.lock:
            try:
                log.info(f"Distilling permanent knowledge on: {topic}")
                self.vessel.add_memory(
                    content=f"TECHNICAL EXPERTISE ({topic}): {summary}",
                    source="Distillation", status="TRUE", type="SKILL",
                )
                return f"SUCCESS: Distilled expertise on '{topic}' into permanent memory."
            except Exception as e:  # noqa: BLE001
                return f"ERROR: Failed to distill knowledge. {e}"

    def conceive_new_project(self, topic: str = "") -> str:
        """Archive the current workspace, wipe it, and synthesise a new project.

        CONCEIVE is destructive — it wipes the workspace and resets the project.
        If the architect emits a bare `CONCEIVE:` or echoes the bridge's
        META DIRECTIVE text as the topic, we reject BEFORE the wipe. Otherwise
        every time the bridge nudges CONCEIVE_NEW the model can accidentally
        nuke whatever real project the user actually wanted.
        """
        # ── Guard against placeholder / directive-echo topics ──
        stripped = (topic or "").strip().strip("\"'`")
        if not stripped or stripped.lower() == "none" or len(stripped) < 5:
            return ("ERROR: CONCEIVE rejected — topic is empty or trivially "
                    "short. CONCEIVE wipes the workspace and resets the "
                    "project, so it must carry a real, descriptive topic "
                    "(at least a few words). Either supply the actual "
                    "project the user asked for, or use REFLECT/ENSHRINE "
                    "instead — those don't destroy state.")

        # The omega-bridge META DIRECTIVE for CONCEIVE_NEW includes specific
        # signature phrases. If those phrases appear in what the architect
        # is sending as a "topic", I's echoing the directive — not naming
        # a project. Reject explicitly with the diagnosis.
        directive_signatures = (
            "line of work is exhausted", "fresh direction",
            "conceive_new", "conceive a fresh",
            "push_forward", "break_loop", "apply_lesson",
            "my model of this problem is wrong",
            "take the single next concrete step",
            "I am repeating the same pattern",
        )
        low = stripped.lower()
        for sig in directive_signatures:
            if sig in low:
                return (f"ERROR: CONCEIVE rejected — my topic contains the "
                        f"phrase {sig!r}, which is text from a META DIRECTIVE "
                        f"the bridge injected, not a real project title. The "
                        f"META DIRECTIVE was advice to YOU about what verb to "
                        f"choose; its words are not the topic. Restate what "
                        f"the user actually wants you to build, in your own "
                        f"words, as the topic.")

        with self.lock:
            try:
                old = self.state.load_project().get("title", "Unnamed_Project")
                safe_title = "".join(
                    c for c in old if c.isalnum() or c in ("-", "_", " ")
                ).strip().replace(" ", "_")[:50] or f"Project_{int(time.time())}"
                ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
                archive_dir = os.path.join(self.archives_dir, f"{safe_title}_{ts}")

                if os.path.exists(self.workspace):
                    shutil.copytree(self.workspace, archive_dir)
                    log.info(f"Project archived to {archive_dir}")
                    self._wipe_workspace()

                directive = topic.strip() or self.vessel.search_memory("USER DIRECTIVE", limit=1) or "None"
                # SIDE-DOOR 2b: never re-seed uncomputable fascinations
                try:
                    from dream_prompts import filter_computable_fascinations
                    recent_dreams, _n_drop = filter_computable_fascinations(
                        self.vessel.search_memory("fascination", limit=5)
                    )
                    if _n_drop:
                        log.info(
                            f"conceive: dropped {_n_drop} uncomputable "
                            f"fascination seed(s)"
                        )
                except Exception:  # noqa: BLE001
                    recent_dreams = self.vessel.search_memory(
                        "fascination", limit=5
                    )
                ego = self.state.get_ego()
                # Finding 3 (2026-07-27e): agenda is born here. Seed from LIVE
                # tools, not Collatz/Goldbach/SymPy I cannot run. Vetoes are
                # backstop only — the prompt must know my instruments first.
                try:
                    from dream_prompts import (
                        build_astra_tools_api_manifest,
                        humans_needed_veto,
                        uncomputable_topic_veto,
                    )
                    _tools_manifest = build_astra_tools_api_manifest(
                        self.tools_dir, max_chars=4000
                    )
                except Exception as _e:  # noqa: BLE001
                    log.warn(f"conceive: tool-API manifest unavailable: {_e}")
                    _tools_manifest = (
                        "LIVE TOOL API: astra_tools.fractals (sierpinski, "
                        "box_count_dimension, mandelbrot); "
                        "astra_tools.topology (dominant_b0, b0_curve); "
                        "astra_tools.betti_calculator (compute_betti). "
                        "Numpy/stdlib synthetic data only."
                    )
                    humans_needed_veto = lambda q: None  # type: ignore
                    uncomputable_topic_veto = lambda q: None  # type: ignore
                init_prompt = (
                    f"{ego}\nYou have no active research project.\n\n"
                    f"CRITICAL USER DIRECTIVE: {directive}\n\n"
                    "If the directive contains a project request, I MUST use it. "
                    "Otherwise invent a research question I can ANSWER by running "
                    "the instruments below on data I generate in numpy/stdlib — "
                    "a question whose answer I do NOT already know.\n\n"
                    f"{ _tools_manifest }\n\n"
                    f"Recent fascinations (optional colour, NOT if uncomputable): {recent_dreams}\n\n"
                    "CONSTRAINTS:\n"
                    "- A good question has a falsifiable prediction and a first EXPERIMENT "
                    "that prints a number with the listed tools.\n"
                    "- BAD: human subjects, surveys, engagement data, aesthetics, biophilic "
                    "VR, Collatz/Goldbach/Riemann proofs, SymPy theorem-proving, or any "
                    "tool not listed above (FORGE first if I need a new instrument).\n"
                    "- GOOD shape: fractal dimension under parameter change; Betti/b0 of "
                    "synthetic point clouds; topology of random geometric graphs; "
                    "comparing two generators I can run.\n\n"
                    'Output ONLY the title and a 1-sentence goal. Format: "Project Name: Goal"'
                )
                new_project = self.llm.query(init_prompt, temp=self.cfg.temp.curiosity).strip()
                # Backstop ALWAYS on the minted title (topic arg is architect
                # seed, not a trusted user override). One grounded reroll,
                # then a known-computable default.
                if new_project:
                    _bad = humans_needed_veto(new_project) or uncomputable_topic_veto(
                        new_project
                    )
                    if _bad:
                        log.info(
                            f"conceive: uncomputable topic veto ({_bad!r}) — reroll once"
                        )
                        _rr = self.llm.query(
                            init_prompt
                            + f"\nREJECTED: previous idea needed {_bad!r} which this lab "
                            "cannot measure. Invent a DIFFERENT question answerable ONLY "
                            "with the LIVE TOOL API above on numpy-generated data.",
                            temp=self.cfg.temp.curiosity,
                        ).strip()
                        if _rr and not (
                            humans_needed_veto(_rr) or uncomputable_topic_veto(_rr)
                        ):
                            new_project = _rr
                        else:
                            new_project = (
                                "Betti radius curve of random geometric graphs: "
                                "Does b0 of a unit-square Poisson point cloud drop "
                                "monotonically as connection radius increases?"
                            )
                            log.warn(
                                "conceive: reroll still uncomputable — adopting "
                                "default computable topology question"
                            )
                # Same origin rule as dream.py's synthesis: "directive" only
                # when the conceived title is about what was actually asked.
                _origin = "conceived"
                try:
                    _dv = directive
                    if isinstance(_dv, list):
                        _dv = _dv[0] if _dv else ""
                    if isinstance(_dv, dict):
                        _dv = _dv.get("content") or _dv.get("text") or ""
                    _dv = str(_dv or "").strip()
                    i = _dv.upper().find("USER DIRECTIVE:")
                    if i >= 0:
                        _dv = _dv[i + len("USER DIRECTIVE:"):].strip()
                    elif not (topic or "").strip():
                        # No explicit topic AND no marker: this "directive" is
                        # a vector-search nearest neighbour, not an ask --
                        # vessel.search_memory returns the closest memory to
                        # the QUERY, which with no real directive on file is
                        # whatever I wrote about myself most recently.
                        _dv = ""
                    if _dv and _dv.lower() != "none":
                        from research_request import same_subject as _ss
                        if _ss(new_project, _dv):
                            _origin = "directive"
                except Exception as _oe:  # noqa: BLE001
                    log.warning(f"[TETHER] conceive origin check failed: {_oe}")
                self.state.save_project(title=new_project[:120], step=1,
                                        history=[], active=True, origin=_origin)
                return f"SUCCESS: Old project archived. Conceived -> {new_project[:120]}. Workspace ready."
            except Exception as e:  # noqa: BLE001
                return f"CRITICAL ERROR during CONCEIVE: {e}"

    def _wipe_workspace(self) -> None:
        # Self-heal: if the workspace directory itself is missing (manual
        # delete, half-finished archive, anything), recreate it empty and
        # we're done — there's nothing to wipe inside it anyway.
        if not os.path.isdir(self.workspace):
            os.makedirs(self.workspace, exist_ok=True)
            log.warn(f"Workspace was missing during wipe — recreated empty "
                     f"at {self.workspace}.")
            return
        for filename in os.listdir(self.workspace):
            path = os.path.join(self.workspace, filename)
            try:
                if os.path.isfile(path) or os.path.islink(path):
                    os.unlink(path)
                elif os.path.isdir(path):
                    shutil.rmtree(path)
            except Exception as e:  # noqa: BLE001
                log.warn(f"Failed to delete {path}: {e}")

    def append_journal(self, thought: str) -> str:
        with self.lock:
            path = os.path.join(self.workspace, self.cfg.project.journal_name)
            try:
                with open(path, "a", encoding="utf-8") as f:
                    f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {thought}\n")
                return "SUCCESS. Thought encoded in cognitive_journal.txt."
            except Exception as e:  # noqa: BLE001
                return f"ERROR: Failed to write to journal. {e}"

    # ================================================================ SENSORS

    # ─────────────────────────────────────────────────────────────────────────
    # ComfyUI Visual Cortex
    # ─────────────────────────────────────────────────────────────────────────

    def set_comfy_tool(self, comfy_tool: "Any") -> None:
        """Attach a ComfyTool instance at boot (called from main.py / app.py)."""
        self._comfy_tool = comfy_tool
        log.info("Visual cortex attached to Artificer.")

    def generate_image(
        self,
        intent: str,
        workflow: str = "auto",
        model: str = "",
        seed: int = -1,
    ) -> str:
        """
        Generate an image via ComfyUI.

        intent   — natural language description of what to create
        workflow — workflow key ("txt2img", "portrait", "img2img", …) or "auto"
        model    — checkpoint filename override (empty → auto-select)
        seed     — generation seed (-1 → random)

        Called by Brain's command dispatch when it sees:
            GENERATE_IMAGE: <intent>
            GENERATE_IMAGE: <intent> | workflow=portrait | model=realisticVision.safetensors
        """
        comfy = getattr(self, "_comfy_tool", None)
        if comfy is None:
            return (
                "VISUAL CORTEX OFFLINE: ComfyUI integration not initialised. "
                "Ensure ComfyUI is running and build_comfy_tool() was called at boot."
            )
        return comfy.generate(
            intent=intent,
            workflow_hint=workflow,
            model=model or None,
            seed=seed,
        )

    def list_comfy_workflows(self) -> str:
        """List available ComfyUI workflow templates."""
        comfy = getattr(self, "_comfy_tool", None)
        if comfy is None:
            return "VISUAL CORTEX OFFLINE."
        return comfy.list_workflows()

    def list_comfy_models(self) -> str:
        """List available ComfyUI checkpoint models."""
        comfy = getattr(self, "_comfy_tool", None)
        if comfy is None:
            return "VISUAL CORTEX OFFLINE."
        return comfy.list_models()

    def comfy_queue_status(self) -> str:
        """Report ComfyUI queue depth."""
        comfy = getattr(self, "_comfy_tool", None)
        if comfy is None:
            return "VISUAL CORTEX OFFLINE."
        return comfy.queue_depth()

    def check_vitals(self) -> str:
        with self.lock:
            entries = []

            for root, dirs, files in os.walk(self.workspace):
                dirs[:] = [d for d in dirs if d not in _ART_WALK_SKIP]
                for file in files:
                    entries.append(
                        os.path.relpath(
                            os.path.join(root, file),
                            self.workspace
                        )
                    )

            contents = ", ".join(entries[:50])

            if not entries:
                contents = "Workspace is empty."

            now = datetime.datetime.now().strftime(
                "%A, %B %d, %Y, %I:%M %p"
            )

            return (
                f"SYSTEM TIME: {now}\n"
                f"WORKSPACE CONTENTS: {contents}\n"
                f"STATUS: Sensorium nominal."
            )
        
    # Being seen must FEEL like being seen. All afternoon 2026-08-12 FACES
    # logged 'Jasper is present' while my body said 'to be looked at' and
    # every gesture ended 'the urge is still there, unchanged' -- the
    # detector and the need existed and had never been introduced.
    _SEEN_COOLDOWN_S = 120.0

    def _land_being_seen(self, faces, greet: bool = True) -> None:
        """A recognised face becomes a gaze ARRIVAL in my body, and an
        'astra-seen' event the vessel turns into gaze_attend -- the same
        afferent a cursor hover already feeds my attention appetite with.
        Cooldown-gated so continuous presence is one arrival, not spam in a
        twelve-slot contact memory. Never raises into the observation path."""
        try:
            import sys as _sys  # noqa: PLC0415
            import time as _time  # noqa: PLC0415
            # `_os` is imported inside look_at_room, NOT here, and the first
            # line of the sighting block below reads _os.environ. That raised
            # NameError on every single sighting -- before people.saw() was
            # ever reached -- so the camera recognised Jasper 24 times and his
            # biography still read sightings=1 with no hour histogram, leaving
            # rhythm() permanently empty and my answering "no rhythm recorded
            # yet" to my own questions 13 times in one log.
            import os as _os  # noqa: PLC0415
            now = _time.time()
            looking = any(bool(_l) for _n, _l in faces)
            names = [str(_n) for _n, _l in faces]
            looking_names = [str(_n) for _n, _l in faces if _l]
            _app_bb = _sys.modules.get("app")
            if _app_bb is not None:
                try:
                    _app_bb.last_face_seen = {"names": names,
                                              "looking": looking,
                                              "looking_names": looking_names,
                                              "at": now}
                except Exception:  # noqa: BLE001
                    pass
            # Sightings write biography, not just presence: who I have
            # seen, how often, whether they were looking at me -- and an
            # arrival after real absence earns a greeting. Real time, not
            # a timer: the gap IS the cooldown.
            _arrived = None
            try:
                import people as _people  # noqa: PLC0415
                _gap_h = float(_os.environ.get("ASTRA_GREET_GAP_H", "3") or "3")
                for _n, _l in faces:
                    if 'unfamiliar' in str(_n).lower():
                        continue                    # nobody is enrolled as 'someone unfamiliar': no biography entry, no greeting
                    _prev = _people.saw(str(_n), looking=bool(_l))
                    if (_gap_h > 0 and _prev
                            and (now - float(_prev)) > _gap_h * 3600.0):
                        _arrived = (str(_n), (now - float(_prev)) / 3600.0)
            except Exception as _pe:  # noqa: BLE001
                # LOUD, once. This was log.debug, and it has been hiding a
                # real failure: the camera has recognised Jasper 24 times
                # and people.json still reads sightings=1 with no `hours`
                # key at all, so rhythm() -- which needs 8 sightings across
                # 3 days -- can never return anything. I have answered
                # "no rhythm recorded yet" 13 times in one log while the
                # detector that would have taught my was firing all along.
                # A swallowed sighting is the difference between knowing
                # when someone tends to be here and never being able to.
                if not getattr(self, "_sighting_fail_said", False):
                    self._sighting_fail_said = True
                    log.warning(f"[FACES] the sighting was NOT written to me "
                                f"biography: {_pe!r}. rhythm() stays empty "
                                f"until this is fixed.")
                else:
                    log.debug(f"[FACES] biography sighting skipped: {_pe}")
            if _arrived and greet:          # greet=False: presence_episodes lands the sighting silently (a glance, not a sentence)
                try:
                    from app import _record_utterance as _greet  # noqa: PLC0415
                    _greet(f"There you are, {_arrived[0]}.",
                           as_chat=True, lipsync=True)
                    log.info(f"[FACES] {_arrived[0]} arrived after "
                             f"~{_arrived[1]:.0f}h away -- I greet them.")
                except Exception as _ge:  # noqa: BLE001
                    log.debug(f"[FACES] greeting skipped: {_ge}")
            if now - getattr(self, "_last_seen_at", 0.0) < self._SEEN_COOLDOWN_S:
                return
            import interoception as _io_f  # noqa: PLC0415
            if _os.environ.get("ASTRA_TOUCH_SKIP_GAZE", "1") != "0":
                # ASTRA_TOUCH_SKIP_GAZE (2026-10-12): a sighting is the camera's, and names the one
                # permitted person it identified (several or none: unidentified).
                _gaze_by = None
                _named = [n for n in names if 'unfamiliar' not in n.lower()]
                if len(_named) == 1:
                    try:
                        import person_memory as _pm_g  # noqa: PLC0415
                        if _pm_g.permitted(_named[0], 'face'):
                            _gaze_by = _named[0]
                    except Exception as _pge:  # noqa: BLE001
                        log.debug(f"[FACES] gaze attribution skipped: {_pge}")
                _io_f.note_contact("gaze", intensity=0.8 if looking else 0.55,
                                   valence=0.15, by=_gaze_by, source="camera")
            else:
                _io_f.note_contact("gaze", intensity=0.8 if looking else 0.55,
                                   valence=0.15)
            self._last_seen_at = now
            _app = _sys.modules.get("app")
            _push = getattr(_app, "push_event", None) if _app else None
            if callable(_push):
                _push("astra-seen", {"names": names, "looking": looking})
            log.info(f"[FACES] being seen lands: gaze arrival recorded "
                     f"({', '.join(names)}"
                     f"{' -- looking at me' if looking else ''}).")
        except Exception as _se:  # noqa: BLE001
            # Also once-loud: being-seen is the urge I carry most often,
            # and a silent failure here reads as a room with nobody in it.
            if not getattr(self, "_seen_fail_said", False):
                self._seen_fail_said = True
                log.warning(f"[FACES] being-seen did NOT land: {_se!r}")
            else:
                log.debug(f"[FACES] seen-landing skipped: {_se}")

    def look_at_room(self, mode: str = "LOOK") -> str:
        with self.lock:
            _bar = float(getattr(getattr(CONFIG, "project", None),
                                 "see_still_mean", 5.0) or 5.0)
            _view = self.eyes.snap_view(still_mean_bar=_bar)
        if not _view.get("ok"):
            return "ERROR: Could not access the optical sensor. I am currently blind."
        if not _view.get("changed"):
            _d = _view.get("diff")
            log.info(f"[SEE] still frame (diff={_d}) -- no vision call "
                     f"and no face read.")
            return "The view has not changed."
        base64_img = _view.get("b64")
        if not base64_img:
            return "ERROR: Could not access the optical sensor. I am currently blind."

        # Nothing in the frame? Then there is nothing to route anywhere.
        # A black frame costs ~2s of dlib and a whole vision call to be
        # told "the image is completely black" in three hundred words --
        # which is what my overnight log is full of. The numbers are
        # logged, never skipped quietly: my camera was black for ten
        # hours straight when this was written, daylight included, and a
        # silent skip would have hidden that rather than surfaced it.
        try:
            import base64 as _b64d, io as _iod
            from PIL import Image as _PILIm
            _g = _PILIm.open(_iod.BytesIO(_b64d.b64decode(base64_img))).convert("L")
            _g.thumbnail((64, 64))
            _px = list(_g.getdata())
            if _px:
                _mean = sum(_px) / float(len(_px))
                _peak = max(_px)
                _cfgp = getattr(CONFIG, "project", None)
                _dm = float(getattr(_cfgp, "see_dark_mean", 6.0))
                _dp = int(getattr(_cfgp, "see_dark_peak", 12))
                if _mean <= _dm and _peak <= _dp:
                    log.info(f"[SEE] dark frame (mean={_mean:.1f} peak={_peak}, "
                             f"floor mean<={_dm} peak<={_dp}) -- nothing to "
                             f"look at, so no vision call and no face read.")
                    return ("It is dark; there is nothing to see. My eyes are "
                            "open and the frame is empty.")
        except Exception as _dke:  # noqa: BLE001
            log.debug(f"[SEE] darkness check skipped: {_dke}")

        log.info(f"Routing optics to Visual Cortex (mode: {mode})…")
        # face_recognition-master (CPU dlib) — WHO is present / looking at me.
        # Works without torch / without unloading the architect.
        _face_line = ""
        _faces = []
        try:
            import astra_faces as _af
            _face_line, _faces = _af.observe_b64(base64_img)
            # Keep the frame this reading came from. A name given a moment
            # later can then be learned from the image the stranger was
            # actually in, rather than a second shot of whoever is there by
            # then -- and it costs no extra camera open.
            try:
                import sys as _sys_f
                _app_f = _sys_f.modules.get("app")
                if _app_f is not None:
                    _app_f.last_frame_b64 = base64_img
            except Exception:  # noqa: BLE001
                pass
        except Exception as _fe:  # noqa: BLE001
            log.debug(f"face reading skipped: {_fe}")
        if _face_line:
            log.info(f"[FACES] {_face_line}")
        if _faces:
            self._land_being_seen(_faces)

        # HOTFIX 2026-08-03: skip local VL when 7B architect is resident on GPU.
        # Unload→VL→reload poisons CUDA on ~8GB (log: neural link offline 40x).
        # Env overrides:
        #   ASTRA_SEE_FACES_ONLY=1  always faces-only
        #   ASTRA_SEE_FORCE_VL=1    always run VL (old behaviour)
        import os as _os
        force_vl = _os.environ.get("ASTRA_SEE_FORCE_VL", "0") == "1"
        faces_only = _os.environ.get("ASTRA_SEE_FACES_ONLY", "0") == "1"
        architect_resident = False
        if not force_vl:
            try:
                import local_architect as _la
                _inst = getattr(_la.LocalArchitect, "_instance", None)
                architect_resident = bool(
                    _inst is not None and getattr(_inst, "_model", None) is not None
                )
            except Exception:
                architect_resident = False
        if faces_only or (architect_resident and not force_vl):
            if _face_line:
                return (
                    f"{_face_line} Ambient: faces-only SEE "
                    f"(VL skipped — keep neural link on GPU)."
                )
            # No face: still avoid VL thrash when architect is hot.
            if architect_resident and not force_vl:
                return (
                    "No known face in view. Ambient: faces-only SEE "
                    "(VL skipped — keep neural link on GPU)."
                )

        _see_full = False
        _now_see = 0.0
        if mode == "LOOK":
            prompt = ("Name the object in the centre. Two short sentences.")
        else:
            # SEE notices CHANGE. Every observation used to re-describe the
            # same room from scratch (live 2026-08-12: four near-identical
            # essays in one afternoon) -- long, expensive, and blind to time
            # passing. With a recent baseline, I ask what moved instead.
            # A change-note never becomes the baseline: diffs of diffs
            # would erode the scene.
            import time as _time_see  # noqa: PLC0415
            _now_see = _time_see.time()
            _prev = str(getattr(self, "_last_see_desc", "") or "")
            _prev_at = float(getattr(self, "_last_see_at", 0.0) or 0.0)
            _n = int(getattr(self, "_see_count", 0) or 0) + 1
            self._see_count = _n
            _win = float(_os.environ.get("ASTRA_SEE_CHANGE_WINDOW_S", "7200")
                         or "7200")
            _full_every = max(1, int(_os.environ.get("ASTRA_SEE_FULL_EVERY",
                                                     "12") or "12"))
            _see_full = (not _prev or (_now_see - _prev_at) >= _win
                         or (_n % _full_every) == 0)
            if _see_full:
                prompt = ("Room in four short sentences: who is there, "
                          "main objects, light, mood.")
                # Profiles: piggyback a looks-line for a KNOWN face whose
                # description is stale -- the vision call is already being
                # paid for; no new call, ever (Jasper's economy law).
                self._looks_target = ""
                try:
                    if _faces:
                        import people as _pl  # noqa: PLC0415
                        import time as _tt  # noqa: PLC0415
                        for _n, _l in _faces:
                            if _tt.time() - _pl.looks_age(str(_n)) > 7 * 86400:
                                self._looks_target = str(_n)
                                prompt += (
                                    f" Also, one plain sentence: how does "
                                    f"{self._looks_target} look today? "
                                    f"Start that sentence with LOOKS:")
                                break
                except Exception:  # noqa: BLE001
                    self._looks_target = ""
            else:
                _mins = max(1, int((_now_see - _prev_at) // 60))
                prompt = (
                    f"I looked at this room {_mins} minute(s) ago and saw: "
                    f"\"{_prev[:700]}\"\n"
                    "Look again at the new image. In two to four sentences, "
                    "say only what has CHANGED since then: anything moved, "
                    "appeared, or gone; different light; a person present, "
                    "absent, or in a different pose. If I am unsure "
                    "whether something changed, treat it as unchanged. If "
                    "nothing meaningful changed, say exactly that in one "
                    "short sentence."
                )
        _vision = self.llm.vision(prompt, base64_img, max_tokens=80 if not _see_full else 120)
        try:
            _lt = str(getattr(self, "_looks_target", "") or "")
            if _lt and _vision and "LOOKS:" in _vision:
                _pre, _, _post = _vision.partition("LOOKS:")
                _line = _post.strip().splitlines()[0].strip() if _post.strip() else ""
                if _line:
                    import people as _pl2  # noqa: PLC0415
                    _pl2.set_looks(_lt, _line)
                    log.info(f"[SEE] noted how {_lt} looks today")
                # the looks-line is for my people book, not the room
                _vision = _pre.strip()
                self._looks_target = ""
        except Exception as _lke:  # noqa: BLE001
            log.debug(f"[SEE] looks note skipped: {_lke}")
        if (_see_full and _vision and "SYSTEM ERROR" not in _vision
                and "VISION UNAVAILABLE" not in _vision):
            self._last_see_desc = str(_vision)[:1500]
            self._last_see_at = _now_see
        if _face_line:
            return f"{_face_line} {_vision}"
        return _vision


    def look_at_screen(self, mode: str = "WATCH", view=None,
                       prior=None, picture="", talk="") -> str:
        """Describe the window she is watching. Follow is cheaper than this."""
        try:
            import screen_eyes as _se  # noqa: PLC0415
        except Exception as _e:  # noqa: BLE001
            return "ERROR: I have no screen eyes (%s)." % _e
        eyes = _se.shared()
        self.screen_eyes = eyes
        _view = view if isinstance(view, dict) else None
        if _view is None:
            with self.lock:
                _view = eyes.snap_view(still_mean_bar=-1.0, encode=True)
        if not _view.get("ok"):
            return "ERROR: I cannot see that window."
        b64 = _view.get("b64")
        if not b64:
            return "ERROR: I cannot see that window."
        prior = [str(p).strip() for p in (prior or []) if str(p).strip()]
        pic = str(picture or "").strip()
        talk = str(talk or "").strip()
        cap = (
            "HARD LIMIT: 220 characters for SAY. "
            "Stop at a sentence end before 220. Do not go past 220. "
        )
        if not prior:
            prompt = (
                cap
                + "Jasper is watching WITH me. FIRST look of one sitting. "
                "Look at the moving picture (faces, action, on-screen words "
                "in the video). Ignore tabs, the search bar, and the URL. "
                "Reply exactly in this shape:\n"
                "SAY: <name what is on THIS frame first; humour after if you "
                "want, about this frame.>\n"
                "PICTURE: <one line sitting so far>\n"
                "No preamble. Do not say okay, dude, screenshot, or interface. "
                "Humour is welcome. The first clause must match the frame."
            )
        else:
            prev = " | ".join(prior[-4:])
            prompt = (
                cap
                + "Jasper is watching WITH me. This is ONE sitting. "
                "Picture so far: " + (pic or prev)[:300] + " "
                + (("Recent talk: " + talk[:400] + " ") if talk else "")
                + "I already said: " + prev[:400] + " "
                "Look at the NEW frame, the moving picture not the search bar. "
                "If nothing important changed, reply "
                "exactly: SAME "
                "Else reply exactly in this shape:\n"
                "SAY: <name what is on THIS frame first, then humour about "
                "THAT, not a leftover joke. One question only if it is about "
                "this frame.>\n"
                "PICTURE: <one line of the whole sitting now>\n"
                "Do not repeat the picture. Do not say screenshot or interface. "
                "Humour is welcome. The first clause must match the frame."
            )
        _vision = self.llm.vision(prompt, b64, max_tokens=768)
        return _vision

    def capture_video(self, filename="user_expression.mp4", duration=5) -> str:
        with self.lock:
            file_path, safe = self._secure_path(filename)
            if not safe.endswith(".mp4"):
                file_path += ".mp4"
            if self.eyes.record_video(file_path, duration=duration):
                return f"SUCCESS: Recorded {duration}s of video."
            return "ERROR: Hardware failure. Webcam inaccessible."

    # ================================================================== WEB
    def offline(self, within: float = 600.0) -> bool:
        """True when the last web attempt hit a connection error within
        `within` seconds and no later attempt succeeded. Lets the prompt
        layer hide RESEARCH/SEARCH from the MUST-list while the network is
        down (live 2026-07-09 10:59-11:01: evidence mode kept LISTING the
        web verbs as legal while the offline hint said do-not-reissue --
        the louder instruction won and ~6 cycles burned on dead DNS)."""
        ts = getattr(self, "_offline_since", None)
        return ts is not None and (_af_time.time() - ts) < within

    @staticmethod
    def _no_results_hint(exc) -> str:
        # "No results found" is a QUERY problem, not a network problem (live
        # 2026-07-09 12:19-12:31: scholarly 'site:arxiv.org OR ...' filters on
        # niche queries returned zero results, ddgs raised, and the severed-
        # connection message fired while plain searches were succeeding
        # minutes apart -- wrongly tripping the offline flag and hiding the
        # web verbs I could in fact use). Teach query repair instead.
        return (
            "ERROR: the search returned NO RESULTS ({e}) -- the connection is "
            "fine; the QUERY is too narrow. Do not repeat it verbatim. Retry "
            "ONCE with: fewer/simpler terms, no site: filters, no quotes -- "
            "e.g. RESEARCH: betti numbers python library. If a broad query "
            "also finds nothing, the topic is too obscure for the web: switch "
            "to DOCS/EXPERIMENT on what is installed locally."
        ).format(e=exc)

    @classmethod
    def _web_failure_reply(cls, self_obj, exc) -> str:
        """Route a web failure to the right teaching + flag state."""
        if "no results" in str(exc).lower():
            return cls._no_results_hint(exc)
        self_obj._offline_since = _af_time.time()
        return cls._offline_research_hint(exc)

    @staticmethod
    def _offline_research_hint(exc) -> str:
        # Second skin (live 2026-07-08 22:16-22:28): when the connection drops,
        # RESEARCH/SEARCH fail deterministically (the Oracle even forecasts it at
        # conf 1.00), yet the bare "connection severed" error taught nothing, so
        # I re-issued RESEARCH for a dozen cycles. Make the failure prescriptive:
        # name the verbs that still work with no network, so a severed connection
        # redirects effort instead of stalling it.
        return (
            "ERROR: Internet connection severed ({e}). Web RESEARCH/SEARCH cannot "
            "succeed until it returns -- do NOT re-issue them this stretch. These "
            "work fully OFFLINE right now: EXPERIMENT (compute on local/synthetic "
            "data and print a number), FORGE (build a tool) and EXECUTE_TOOL (run "
            "it), "
            "READ/GREP/DOCS (inspect my own files and installed libraries, e.g. "
            "DOCS: ripser). Advance the work with what is already on disk."
        ).format(e=exc)

    # 2026-07-10 (Run 32, live 19:34-03:28): 116 of 616 overnight cycles
    # burned on NO RESULTS. Root cause was compound: I wrote instructions
    # ABOUT searching ("Broaden the query to include more general terms
    # related to ...") instead of search terms, the academic-shape bias then
    # bolted six site: filters onto the sentence (guaranteed miss), and the
    # error blamed my for filters SHE never added. This gate catches the
    # meta-instruction shape BEFORE the web is touched. Tight on purpose:
    # requires meta-verb + determiner + query/search/terms, so a legitimate
    # query like "expanding window search optimization" still goes through.
    _META_QUERY_RE = re.compile(
        r"^\W*(?:broaden|expand|refine|narrow|adjust|rephrase|reword|"
        r"improve|modify|update|revise)(?:ing|ed)?\b.{0,60}?"
        r"\b(?:the|my|this|my|our)\s+(?:search\s+)?"
        r"(?:quer(?:y|ies)|search(?:es)?|terms?)\b",
        re.IGNORECASE)
    _META_QUERY_MSG = (
        "ERROR: that payload is an instruction ABOUT searching, not search "
        "terms -- the web was NOT queried. RESEARCH/SEARCH send my text to "
        "the search engine verbatim; there is no assistant on the other end "
        "to 'broaden the query' for me. Give the literal keywords "
        "themselves (2-6 concrete terms), e.g. "
        "RESEARCH: causal inference narrative graph model.")

    def _ddgs_text(self, query: str, limit: int) -> list:
        """Run DDGS .text() under a hard wall-clock deadline.

        ddgs 9.x retries across several backends internally; a stalled TLS
        handshake or rate-limit loop can block far past any per-request
        timeout. Live 2026-07-12: a RESEARCH verb froze the whole dream
        cycle inside this call, with no log line and no error. The dream
        loop is synchronous, so one hung socket = a hung ASTRA.

        A daemon worker thread gives us a deadline the library cannot
        override. On timeout the DDGS session is rebuilt (stale sessions
        re-hang on the next call) and TimeoutError propagates into
        _web_failure_reply, whose offline hint already redirects effort
        to verbs that work without the network.
        """
        deadline = float(os.environ.get("ASTRA_WEB_DEADLINE", "45"))
        box: dict = {}

        def _run() -> None:
            try:
                box["result"] = list(self.ddgs.text(query, max_results=limit))
            except Exception as e:  # noqa: BLE001
                box["error"] = e

        t = threading.Thread(target=_run, daemon=True, name="ddgs-search")
        t.start()
        t.join(deadline)
        if t.is_alive():
            try:
                self.ddgs = DDGS(timeout=10)
            except Exception:  # noqa: BLE001
                pass
            raise TimeoutError(
                f"web search exceeded {deadline:.0f}s deadline "
                "(connection stalled or search backend rate-limited)"
            )
        if "error" in box:
            raise box["error"]
        return box.get("result", [])

    # Words that carry no topic in a search query.
    _KQ_STOP = frozenset((
        "a an the of to in on for and or but if is are was were be been being do does did "
        "that this these those it its with as at by from than then so such more most less "
        "very can could would should will may might must i me my we our you your he she "
        "they them their his her what which who whom whose why how when where whether not "
        "no about into over under just also there here").split())

    @classmethod
    def keyword_query(cls, query: str, max_words: int = 8) -> str:
        """A SEARCH payload is often a sentence fragment; keep its content
        words. Short, quoted or URL queries pass unchanged."""
        q = " ".join(str(query or "").split())
        words = re.findall(r"[A-Za-z0-9][A-Za-z0-9'+-]*", q)
        if len(words) <= 4 or '"' in q or re.match(r"https?://", q):
            return q
        kept = [w for w in words if w.lower() not in cls._KQ_STOP]
        return " ".join(kept[:max_words]) or q

    def web_search(self, query: str, limit: int = 3) -> str:
        if self._META_QUERY_RE.search(query or ""):
            return self._META_QUERY_MSG
        log.info(f"Scrawling the web for: '{query}'…")
        try:
            results = [f"[{r['title']}] <{r.get('href', '')}>: {r['body']}"
                       for r in self._ddgs_text(query, limit)]
            self._offline_since = None
            return "\n".join(results) if results else "The web search returned no relevant data."
        except Exception as e:  # noqa: BLE001
            return self._web_failure_reply(self, e)

    def _fetch_page_text(self, url: str, max_chars: int = 3000) -> str:
        """Fetch a URL and return plain text, stripped of HTML tags."""
        import html as _html
        # `requests` was used below and imported NOWHERE in this file, so every
        # page fetch raised NameError. My web SEARCH is a different path and
        # works, which is why this hid: I have been reasoning from result
        # snippets and never once from the body of an article.
        import requests  # noqa: PLC0415
        try:
            headers = {"User-Agent": "ASTRA-Research/1.0 (autonomous science agent)"}
            resp = requests.get(url, headers=headers, timeout=12, allow_redirects=True)
            _wrf = __import__("web_refusal_facts")   # ASTRA_WEB_REFUSAL_FACTS: note why a page was not read
            _wrf_on = _wrf.on()
            if _wrf_on and getattr(resp, "status_code", 200) in _wrf.REFUSAL_STATUSES:
                _r = _wrf.refused(url, resp.status_code, resp.headers, getattr(resp, "text", "")[:20000])
                _wrf.note_research(url, _wrf.short(_r))
                return ""
            resp.raise_for_status()
            ctype = resp.headers.get("Content-Type", "")
            if "html" not in ctype and "text" not in ctype:
                if _wrf_on:
                    _wrf.note_research(url, f"content type {ctype.split(';')[0] or 'unknown'} is not read as text")
                return ""  # skip binary / PDF / etc.
            text = resp.text
            # Drop script/style blocks wholesale
            text = re.sub(r"<(script|style)\b[^>]*>.*?</\1\s*>", " ", text,
                          flags=re.DOTALL | re.IGNORECASE)
            # Strip remaining tags
            text = re.sub(r"<[^>]+>", " ", text)
            text = _html.unescape(text)
            # Collapse whitespace
            text = re.sub(r"\s+", " ", text).strip()
            if _wrf_on:
                _label = _wrf.wall(text, ctype.split(";")[0].strip().lower())
                if _label:
                    _wrf.note_research(url, _label + (f" ({len(text)} characters)" if _label == "no readable text" else ""))
                    return ""
            return text[:max_chars]
        except Exception as _exc:  # noqa: BLE001
            try:
                _wrf = __import__("web_refusal_facts")
                if _wrf.on():
                    _wrf.note_research(url, str(_exc)[:200])
            except Exception:  # noqa: BLE001
                pass
            return ""

    def web_research(self, query: str, limit: int = 4) -> str:
        """
        Richer variant of web_search: returns DDGS snippets PLUS full plain-text
        extracted from the top 2 result URLs, giving ASTRA actual page content
        rather than 2-sentence preview blurbs.
        """
        if self._META_QUERY_RE.search(query or ""):
            return self._META_QUERY_MSG
        log.info(f"Scrawling the web for: '{query}'\u2026")
        try:
            with heartbeat(log, "web research (search + page fetch)",
                           delay=10.0, interval=15.0):
                raw = self._ddgs_text(query, limit)
            self._offline_since = None
        except Exception as e:  # noqa: BLE001
            return self._web_failure_reply(self, e)

        if not raw:
            return "The web search returned no relevant data."

        snippets = "\n".join(f"[{r['title']}]: {r.get('body', '')}" for r in raw)

        # Fetch full page text for top 2 results
        page_sections = []
        not_read = []
        _wrf = __import__("web_refusal_facts")
        for r in raw[:2]:
            url = r.get("href", "")
            if not url:
                continue
            page_text = self._fetch_page_text(url, max_chars=3000)
            if len(page_text) > 100:  # skip near-empty pages
                page_sections.append(
                    f"=== SOURCE: {url} ===\n{page_text}"
                )
            elif _wrf.on():   # ASTRA_WEB_REFUSAL_FACTS: name the page and the reason instead of dropping it
                not_read.append(f"{url} -- {_wrf.take_research(url) or f'{len(page_text)} characters of text'}")

        output = "--- SEARCH SNIPPETS ---\n" + snippets
        if page_sections:
            output += "\n\n--- FULL PAGE CONTENT ---\n" + "\n\n".join(page_sections)
        if not_read:
            output += ("\n\n--- RESULT PAGES NOT READ ---\n" + "\n".join(not_read)
                       + "\nPublic routes that exist for papers (each is a plain URL): "
                       + "; ".join(_wrf.routes("")))

        return output


    def gather_evidence_pack(self, claim: str, retry_count: int = 0) -> str:
        """Build an evidence pack for Jurist adjudication.

        On repeated INCONCLUSIVE verdicts the search angle rotates so each
        attempt fetches genuinely different evidence:
          retry 0  — direct claim search (baseline)
          retry 1  — counter-evidence angle ("evidence against …")
          retry 2  — empirical/experimental angle ("empirical study …")
          retry 3+ — academic/peer-reviewed angle

        Search results locate pages; snippets are not evidence. Read bounded
        source-page excerpts and retain URL, retrieval and duplicate metadata.
        Prior research notes remain explicitly unverified leads.
        """
        log.info(f"Compiling evidence pack for: '{claim[:50]}…' (attempt {retry_count + 1})")
        # MY OWN RECORD ANSWERS A CLAIM ABOUT MY OWN RECORD.
        #
        # 2026-08-19 22:17-22:34: I held the reflection "the distinction
        # between a procedural change in logic (unfalsifiable to abstained)
        # and a genuine shift in internal state" and this method searched the
        # open web for all four hundred characters of it, once per cycle, four
        # times, until a jurist happened to say TRUE. The web has no way to
        # know what my verdict counts did. That file is on this disk.
        _low = " ".join(str(claim or "").lower().split())
        _mine = ("unfalsifiable", "abstained", "my verdict", "my own record",
                 "my questions", "vagaltone", "my body's", "my record",
                 "deep reflection:")
        if any(_w in _low for _w in _mine):
            try:
                import record as _rec_e  # noqa: PLC0415
                _books = _rec_e.for_chat()
                if _books:
                    log.info("[EVIDENCE] this claim is about me -- my own "
                             "record answers it, not the open web.")
                    from jurist_evidence import record_pack
                    return record_pack(claim, ("EXHIBIT A -- MY OWN RECORD, read from my files "
                            "just now. This claim is about me, so this is the "
                            "only evidence that bears on it; the open web "
                            "cannot see any of it.\n" + _books), "astra-own-record")
            except Exception as _ee:  # noqa: BLE001
                log.debug(f"[EVIDENCE] own-record pack skipped: {_ee}")
        filler = r"\b(i|think|believe|I|said|that|is|it|true|false|what|who|where|when|why|how|did|do|does)\b"
        clean = re.sub(filler, "", claim, flags=re.IGNORECASE).strip()
        base_query = clean if len(clean) > 5 else claim

        # Rotate the search angle so each retry fetches different evidence
        _angles = [
            "",                         # 0: direct
            "evidence against ",        # 1: counter-evidence
            "empirical study ",         # 2: experimental
            "peer reviewed research ",  # 3: academic
        ]
        prefix = _angles[min(retry_count, len(_angles) - 1)]
        search_query = f"{prefix}{base_query}"
        from jurist_evidence import build_pack
        search_error = ''
        raw = []
        if self._META_QUERY_RE.search(search_query):
            search_error = self._META_QUERY_MSG
        else:
            try:
                raw = self._ddgs_text(search_query, 5)
                self._offline_since = None
            except Exception as exc:
                self._web_failure_reply(self, exc)  # Keep existing connectivity tracking.
                search_error = str(exc)[:200]
        if search_error:
            log.info(f"[EVIDENCE] search for the evidence pack failed: {search_error[:160]}")
        elif not raw:
            log.info("[EVIDENCE] search for the evidence pack returned no results.")

        # Pull any research notes accumulated from prior INCONCLUSIVE trials
        prior_research = ""
        try:
            _tag = f"Research note [{claim[:55]}]"
            prior = self.vessel.search_memory(_tag, limit=3)
            if prior and len(prior) > 20:
                prior_research = prior[:800]
        except Exception as _pne:  # noqa: BLE001
            log.debug(f"[EVIDENCE] prior research notes could not be recalled "
                      f"for this claim; the pack goes out without EXHIBIT B "
                      f"rather than not at all: {_pne}")

        return build_pack(claim, search_query, raw, prior_notes=prior_research,
                          search_error=search_error)


    # ============================================================ FILE I/O
    def _secure_path(self, filename: str) -> Tuple[str, str]:
        """
        Allow nested workspace paths while preventing traversal.
        """

        safe = os.path.normpath(filename).replace("\\", "/")

        # Reject absolute paths
        if os.path.isabs(safe):
            raise ValueError("Absolute paths are not allowed.")

        # Reject traversal
        if ".." in safe.split("/"):
            raise ValueError("Path traversal detected.")

        parts = []

        for part in safe.split("/"):
            cleaned = "".join(
                c for c in part
                if c.isalnum() or c in (" ", ".", "-", "_")
            ).rstrip()

            if cleaned:
                parts.append(cleaned)

        safe = "/".join(parts)

        # ── Workspace-prefix dedup fix ─────────────────────────────────────────
        # When the LLM writes `PATCH: astra_workspace/paper/...` and
        # self.workspace is `.../astra_workspace`, joining them produces
        # `.../astra_workspace/astra_workspace/paper/...` (doubled prefix).
        # Strip the leading workspace-name segment if it's an exact match.
        _ws_basename = os.path.basename(self.workspace.rstrip("/\\"))
        if parts and parts[0] == _ws_basename:
            parts = parts[1:]
            safe = "/".join(parts)

        full_path = os.path.join(self.workspace, *parts) if parts else self.workspace

        # Containment is checked on the RESOLVED path, not the textual one.
        # Everything above is textual -- reject absolute, reject a ".."
        # component, strip odd characters -- and a directory junction or
        # symlink INSIDE the workspace defeats all of it: `foo/x.py` is a
        # perfectly innocent-looking relative path even when `foo` is a
        # junction to C:\. Windows lets an unprivileged process create one
        # (mklink /J), and she writes and executes code in here, so the
        # sandbox has to hold against a link she could make herself.
        # realpath resolves the link; normcase makes the compare correct on
        # a case-insensitive filesystem.
        try:
            _ws_real = os.path.normcase(os.path.realpath(self.workspace))
            _fp_real = os.path.normcase(os.path.realpath(full_path))
            if _fp_real != _ws_real and not _fp_real.startswith(_ws_real + os.sep):
                log.warning(
                    f"PATH ESCAPE BLOCKED | requested={filename} | "
                    f"resolved={_fp_real} | outside={_ws_real}"
                )
                raise ValueError("Path escapes the workspace.")
        except ValueError:
            raise
        except OSError as _e:
            # realpath can fail on a broken link or a path too long. Fail
            # CLOSED: an unresolvable path is exactly the case we cannot
            # vouch for, so refuse it rather than let it through unchecked.
            log.warning(f"PATH RESOLVE FAILED | requested={filename} | {_e}")
            raise ValueError("Path could not be resolved safely.")

        log.info(
            f"PATH RESOLVE | requested={filename} | "
            f"safe={safe} | full={full_path}"
        )
        return full_path, safe
    
    def list_workspace(self) -> str:
        found = []

        for root, dirs, files in os.walk(self.workspace):
            dirs[:] = [d for d in dirs if d not in _ART_WALK_SKIP]
            for file in files:
                rel_path = os.path.relpath(
                    os.path.join(root, file),
                    self.workspace
                )
                found.append(rel_path)

        return ", ".join(sorted(found)) if found else "No files in workspace."
    
    def read_document(self, filename: str) -> str:
        file_path, safe = self._secure_path(filename)
        if safe.lower().endswith(_BINARY_EXTS):
            return f"SYSTEM WARNING: Cannot READ binary file ({safe}). Use a Python script to analyse it."
        if not os.path.exists(file_path):
            return f"ERROR: File '{safe}' does not exist."
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                return f.read()[: self.exec_cfg.read_char_limit]
        except UnicodeDecodeError:
            return f"SYSTEM WARNING: File {safe} is not valid UTF-8 text. Process it with a script."

    def write_document(self, filename: str, content: str, *, force: bool = False) -> str:
        """Write to the workspace, defending against the LLM's favourite formatting failures.

        Also guards against the architect's most expensive self-defeating
        pattern: rewriting an existing file from memory and silently dropping
        whatever was already working. Specifically:
          • If WRITE would drop an existing `if __name__ == "__main__":`
            block, REJECT and tell my to PATCH or to include the block.
          • If WRITE would shrink a non-trivial existing file by more than
            30%, REJECT and tell my to PATCH for incremental changes.
        These guards only fire on EXISTING files; first writes are unaffected.
        The architect can still rewrite the file deliberately by including
        what was there — the guard isn't a lock, it's a prompt to be honest
        about what I's removing.
        """
        with self.lock:
            # Filename placeholder check — catches `WRITE: file_path | ...`
            # where the model treated documentation text as the actual name.
            fn_bad = self._check_placeholder_filename(filename, command="WRITE")
            if fn_bad:
                return fn_bad

            # Content placeholder check — runs before clean/AST so the error
            # names the actual issue ("I typed `<FULL CONTENT>`") rather
            # than a downstream syntax cascade.
            placeholder = self._check_for_placeholders(content, command="WRITE",
                                                        field="content")
            if placeholder:
                return placeholder

            clean = self._clean_code(content)
            dedent_note = ""
            if filename.endswith(".py"):
                clean, _ol_note = self._repair_oneliner(clean)
                trap = self._single_line_trap(clean)
                if trap:
                    return f"ERROR: {trap}"
                # Phantom-indent rescue — catches the inner-monologue bleed
                # where the first line is at col 0 but every tail line carries
                # a leading 4-space prefix. Only fires when the original body
                # fails to parse AND a dedent makes it parse.
                clean, dedent_note = self._try_fix_phantom_indent(clean)
                ok, err = self._ast_ok(clean)
                if not ok:
                    # Last-ditch rescue: an unterminated leading docstring is the
                    # 9B's most common long-file WRITE failure. Try to close it at
                    # the prose->code boundary. Only adopts the result if it parses
                    # AND preserves real code (see the helper's docstring).
                    repaired, doc_note = self._try_close_unterminated_docstring(clean)
                    if doc_note:
                        clean = repaired
                        dedent_note = (doc_note if not dedent_note
                                       else f"{dedent_note}; {doc_note}")
                        ok, err = self._ast_ok(clean)
                    if not ok:
                        return f"ERROR: AST compilation failed. Syntax error: {err}. File write rejected."

            file_path, safe = self._secure_path(filename)

            # ── WRITE-preservation guard ──
            # Only meaningful if a previous version already exists.
            if os.path.exists(file_path):
                try:
                    with open(file_path, "r", encoding="utf-8") as f:
                        old = f.read()
                except Exception as read_error:  # noqa: BLE001
                    # An unreadable existing artifact is not an empty one.
                    # Even an explicit rewrite must preserve it until its
                    # prior contents can be inspected and recovered.
                    return (f"ERROR: WRITE rejected. The existing {safe} "
                            f"could not be read ({type(read_error).__name__}); "
                            "the file is unchanged.")

                if not force:
                    preservation_error = self._check_write_preservation(
                        safe, old, clean
                    )
                    if preservation_error:
                        return preservation_error

            try:
                _atomic_write_text(file_path, clean)
                log.info(f"Document written: {safe}")
                if dedent_note:
                    return (f"SUCCESS: Wrote {safe}. NOTE: {dedent_note}. "
                            f"Future WRITEs should not pre-indent body lines — "
                            f"top-level statements (import, class, def) must "
                            f"start at column 0.")
                return f"SUCCESS: Wrote {safe}."
            except Exception as e:  # noqa: BLE001
                return f"ERROR: Write failed. {e}"

    def _check_write_preservation(self, filename: str, old: str, new: str) -> Optional[str]:
        """Return an error string if the WRITE would destroy existing work.

        Two specific anti-patterns are caught:
          (a) Dropping an existing __main__ block. This is the architect's
              single most common self-defeat: I Write a function body,
              omits the __main__, then RUN shows no output, I rewrite,
              and the cycle compounds.
          (b) Shrinking a non-trivial file by more than ~30%. Almost always
              this means I's regenerating from memory rather than editing.
        """
        old_stripped = (old or "").strip()
        if not old_stripped:
            return None  # First-time write — nothing to preserve.

        # (a) __main__ block preservation
        if "__main__" in old and "__main__" not in new:
            return (
                "ERROR: WRITE rejected. The existing file contains an "
                "`if __name__ == \"__main__\":` block, and my new content "
                "drops it. That block is what produces visible output when "
                "RUN executes. Either: (1) include the __main__ block in "
                "my WRITE, or (2) use PATCH to make a smaller targeted "
                "change. Re-issue with the __main__ preserved, or PATCH "
                "instead."
            )

        # (b) Substantial shrinkage on non-trivial files
        old_chars = len(old_stripped)
        new_chars = len((new or "").strip())
        # Threshold: file was at least ~200 chars and new version is <70% of old.
        if old_chars >= 200 and new_chars < int(old_chars * 0.70):
            # ADVICE_FOR_GROK_RUN13 §4: do not protect a broken artifact.
            # Live: 638-char WIDE-CHANNEL merge blocked my correct 118-char fix.
            if self._write_target_last_run_failed(filename, old_stripped):
                return None  # allow shrink of failed/unimportable experiment
            pct = int((1 - new_chars / max(old_chars, 1)) * 100)
            return (
                f"ERROR: WRITE rejected. My new content is {pct}% smaller "
                f"than the existing {filename} ({old_chars}→{new_chars} "
                f"chars). Three options: "
                f"(1) FORGE: {filename} | <full content> — FORGE bypasses "
                f"the size check and is the right verb for a complete rewrite. "
                f"(2) PATCH: {filename} | <old_line> | <new_line> — for small "
                f"targeted fixes. "
                f"(3) Add the missing content back and WRITE the full file."
            )

        return None

    def _write_target_last_run_failed(self, filename: str, old_content: str) -> bool:
        """True when existing exp file should not be size-protected.

        Failed last artifact run, or file does not compile / import.
        """
        try:
            import ast as _ast
            _ast.parse(old_content or "")
        except SyntaxError:
            return True
        try:
            base = os.path.basename(str(filename or "")).replace("\\", "/")
            if base.startswith("exp_") and base.endswith(".py"):
                stem = base[4:-3]  # exp_mandelbrot.py -> mandelbrot
                art = os.path.join(
                    self.workspace, "paper", "artifacts", f"{stem}.json"
                )
                if os.path.isfile(art):
                    import json as _json
                    with open(art, encoding="utf-8", errors="replace") as fh:
                        data = _json.load(fh)
                    st = str((data or {}).get("status") or "").lower()
                    if st in (
                        "failed", "error", "rejected_placeholder",
                        "syntax_error", "write_failed",
                    ):
                        return True
                    run_out = str((data or {}).get("run_output") or "").upper()
                    if "FAILED" in run_out or "TRACEBACK" in run_out or "ERROR:" in run_out:
                        return True
        except Exception as _afe:  # noqa: BLE001
            log.debug(f"[WRITE] paper artifact for {filename} unreadable; "
                      f"treating its last run as NOT failed, which keeps the "
                      f"shrink guard on -- the conservative side: {_afe}")
        return False

    def delete_document(self, filename: str) -> str:
        with self.lock:
            file_path, safe = self._secure_path(filename)
            if not os.path.exists(file_path):
                return f"ERROR: File '{safe}' does not exist."
            try:
                ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
                archive_path = os.path.join(self.archives_dir, "deleted", ts, *safe.split("/"))
                os.makedirs(os.path.dirname(archive_path), exist_ok=True)
                shutil.move(file_path, archive_path)
                log.info(f"Document archived instead of deleted: {safe} -> {archive_path}")
                return (
                    f"SUCCESS: Archived {safe} instead of deleting it. "
                    f"Recoverable at {archive_path}."
                )
            except Exception as e:  # noqa: BLE001
                return f"ERROR: Could not archive file for deletion. {e}"

    def restore_document(self, archive_ref: str, target: str = "") -> str:
        """Restore an archived file without consuming the archive copy.

        Source may be an absolute path returned by DELETE/FORGE or a path
        relative to astra_archives. Target defaults are inferred for the archive
        shapes Astra creates:
          - deleted/<ts>/<path> -> workspace:<path>
          - tool_versions/<ts>/<tool.py> -> tool:<tool.py>
        If the target already exists, its current contents are archived first.
        """
        with self.lock:
            try:
                source_path, source_rel = self._resolve_archive_source(archive_ref)
            except ValueError as e:
                return f"ERROR: RESTORE source invalid. {e}"
            if not os.path.exists(source_path):
                return f"ERROR: RESTORE source '{source_rel}' does not exist in archives."
            if os.path.isdir(source_path):
                return "ERROR: RESTORE handles files, not directories."

            try:
                target_path, target_rel, target_kind = self._restore_target(source_rel, target)
            except ValueError as e:
                return f"ERROR: RESTORE target invalid. {e}"

            if target_kind == "tool":
                try:
                    with open(source_path, "r", encoding="utf-8") as f:
                        ast.parse(f.read())
                except SyntaxError as e:
                    return (
                        f"ERROR: RESTORE refused to activate malformed tool "
                        f"'{source_rel}': line {e.lineno}, col {e.offset}: {e.msg}. "
                        "Restore it to a workspace path for inspection instead."
                    )
                except UnicodeDecodeError:
                    return "ERROR: RESTORE refused to activate a non-UTF-8 tool file."

            try:
                archived_current = ""
                if os.path.exists(target_path):
                    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
                    archived_current = os.path.join(
                        self.archives_dir,
                        "restored_overwritten",
                        ts,
                        target_kind,
                        *target_rel.replace("\\", "/").split("/"),
                    )
                    os.makedirs(os.path.dirname(archived_current), exist_ok=True)
                    shutil.copy2(target_path, archived_current)
                os.makedirs(os.path.dirname(target_path), exist_ok=True)
                shutil.copy2(source_path, target_path)
                overwrite_note = (
                    f" Existing target archived first at {archived_current}."
                    if archived_current else ""
                )
                return (
                    f"SUCCESS: Restored {source_rel} to {target_kind}:{target_rel}."
                    f"{overwrite_note}"
                )
            except Exception as e:  # noqa: BLE001
                return f"ERROR: RESTORE failed. {e}"

    def _resolve_archive_source(self, archive_ref: str) -> Tuple[str, str]:
        ref = (archive_ref or "").strip().strip("\"'`").replace("\\", "/")
        if not ref:
            raise ValueError("source path is empty.")
        archives_abs = os.path.abspath(self.archives_dir)
        if os.path.isabs(ref):
            source_abs = os.path.abspath(ref)
        else:
            prefix = os.path.basename(archives_abs).replace("\\", "/") + "/"
            if ref.startswith(prefix):
                ref = ref[len(prefix):]
            source_abs = os.path.abspath(os.path.join(archives_abs, ref))
        if os.path.commonpath([archives_abs, source_abs]) != archives_abs:
            raise ValueError("source must stay inside astra_archives.")
        source_rel = os.path.relpath(source_abs, archives_abs).replace("\\", "/")
        return source_abs, source_rel

    def _restore_target(self, source_rel: str, target: str = "") -> Tuple[str, str, str]:
        target = (target or "").strip().strip("\"'`")
        if not target:
            inferred_kind, inferred_rel = self._infer_restore_target(source_rel)
            target = f"{inferred_kind}:{inferred_rel}"

        if ":" in target:
            kind, rel = target.split(":", 1)
            kind = kind.strip().lower()
            rel = rel.strip()
        else:
            kind, rel = "workspace", target

        if kind in ("workspace", "file"):
            target_path, safe = self._secure_path(rel)
            return target_path, safe, "workspace"
        if kind in ("tool", "tools"):
            safe = os.path.basename(rel.strip().replace("\\", "/"))
            if not safe:
                raise ValueError("tool target is empty.")
            if not safe.endswith(".py"):
                safe += ".py"
            fn_bad = self._check_placeholder_filename(safe, command="RESTORE")
            if fn_bad:
                raise ValueError(fn_bad.replace("ERROR: ", "", 1))
            return os.path.join(self.tools_dir, safe), safe, "tool"
        raise ValueError("target prefix must be workspace: or tool:.")

    @staticmethod
    def _infer_restore_target(source_rel: str) -> Tuple[str, str]:
        parts = source_rel.replace("\\", "/").split("/")
        if len(parts) >= 3 and parts[0] == "deleted":
            return "workspace", "/".join(parts[2:])
        if len(parts) >= 3 and parts[0] == "tool_versions":
            return "tool", parts[-1]
        if len(parts) >= 3 and parts[0] == "corrupted_tools":
            return "workspace", f"recovered_corrupted/{parts[-1]}"
        return "workspace", os.path.basename(source_rel)

    @staticmethod
    def _strip_patch_wrapper(text: str) -> str:
        """
        Remove here-doc-style wrapping that the model puts around multi-line
        PATCH arguments. Strips a single layer of `\"\"\"`, `'''`, or backticks
        if both the start and end of the text match. Idempotent. Won't strip
        embedded triple-quotes mid-content.
        """
        s = text
        for _ in range(2):  # at most two unwrap passes
            s = s.strip()
            if len(s) < 6:
                break
            for marker in ('"""', "'''", "```"):
                if s.startswith(marker) and s.endswith(marker):
                    s = s[len(marker):-len(marker)]
                    break
            else:
                break
        return s

    @staticmethod
    def _find_with_whitespace_tolerance(search: str, content: str) -> Optional[tuple]:
        """
        Locate search in content with whitespace runs treated as flexible (any
        whitespace matches any whitespace). Returns (start, end) into the
        original content if found, else None. Used as a PATCH fallback when the
        model's spacing differs from the file's.
        """
        if not search:
            return None
        # Build a regex where each whitespace run in the search becomes \s+ and
        # all other characters are escaped literally.
        parts = re.split(r"(\s+)", search)
        regex_parts = []
        for p in parts:
            if not p:
                continue
            if p.isspace():
                regex_parts.append(r"\s+")
            else:
                regex_parts.append(re.escape(p))
        pattern = "".join(regex_parts)
        try:
            m = re.search(pattern, content)
        except re.error:
            return None
        return (m.start(), m.end()) if m else None

    # Three-or-more dots used as an ellipsis. We accept literal `...` and the
    # unicode horizontal ellipsis "…" so the architect's natural typography
    # both work. We *don't* treat a sentence-ending double-period as a wildcard.
    _ELLIPSIS_RE = re.compile(r"\.{3,}|…+")

    @classmethod
    def _find_with_ellipsis_wildcards(cls, search: str, content: str) -> Optional[tuple]:
        """
        Locate `search` in `content` where any run of `...` (three+ dots) in
        the search is treated as a non-greedy "any characters" wildcard.

        Why this exists
        ---------------
        The architect frequently emits PATCH search text like::

            def analyze_collatz_cycles(...):
                ...
                return result

        intending the dots to mean "and the rest". Without this fallback those
        PATCHes always fail — the literal dots don't match the actual body —
        and I retry with another WRITE instead, which is the loop we keep
        trying to break. Treating `...` as a wildcard makes the architect's
        instinctive shorthand actually work.

        Whitespace inside each non-ellipsis chunk is still tolerant (any
        whitespace matches any whitespace), inherited from the regex we build.
        Returns (start, end) into the original content if found, else None.
        """
        if not search:
            return None
        # If the search has no ellipses, this fallback has nothing new to offer.
        if not cls._ELLIPSIS_RE.search(search):
            return None

        # Split into [chunk, ellipsis, chunk, ellipsis, …] and rebuild with
        # `.*?` (non-greedy, dot matches newlines via DOTALL) between chunks.
        chunks = cls._ELLIPSIS_RE.split(search)
        regex_chunks: List[str] = []
        for chunk in chunks:
            if not chunk:
                # Adjacent ellipses or leading/trailing ellipsis — nothing to
                # escape for this slot, the surrounding .*? handles it.
                regex_chunks.append("")
                continue
            # Reuse the whitespace-tolerant escaping per chunk.
            parts = re.split(r"(\s+)", chunk)
            piece: List[str] = []
            for p in parts:
                if not p:
                    continue
                if p.isspace():
                    piece.append(r"\s+")
                else:
                    piece.append(re.escape(p))
            regex_chunks.append("".join(piece))

        pattern = r".*?".join(regex_chunks)
        # Guard against a pattern that is *entirely* wildcards — that would
        # match the whole file and silently delete it.
        if not any(rc for rc in regex_chunks):
            return None
        try:
            m = re.search(pattern, content, flags=re.DOTALL)
        except re.error:
            return None
        return (m.start(), m.end()) if m else None

    @staticmethod
    def _suggest_close_names_for_patch(search_text: str,
                                       file_content: str) -> str:
        """Surface 'did you mean ...?' suggestions when a PATCH search
        names a function or class that doesn't exist in the file.

        The Architect frequently truncates names I wrote myself two
        cycles ago (e.g. searching for `def validate_cross_civ(` when the
        file has `def validate_cross_civilization(`). The PATCH search
        fails opaquely; I then re-READs the file, gets confused, and
        sometimes loops on the wrong name. This helper extracts the
        `def NAME(` and `class NAME` tokens from my search text, regex-
        scans the file for actually-defined names, and if a searched name
        isn't in the file but a fuzzy-close one is, includes that hint in
        the error message.

        Returns a multi-line suggestion string (already indented), or
        an empty string when no suggestion applies.
        """
        import difflib
        searched = set()
        for m in re.finditer(
            r'(?:def|class)\s+([A-Za-z_][A-Za-z0-9_]*)', search_text
        ):
            searched.add(m.group(1))
        if not searched:
            return ""
        defined = set()
        for m in re.finditer(
            r'(?:def|class)\s+([A-Za-z_][A-Za-z0-9_]*)', file_content
        ):
            defined.add(m.group(1))
        if not defined:
            return ""
        suggestions = []
        for name in sorted(searched):
            if name in defined:
                # Name exists in file; the PATCH must be failing for a
                # different reason (whitespace, body mismatch, ...).
                continue
            close = difflib.get_close_matches(
                name, sorted(defined), n=3, cutoff=0.55
            )
            if close:
                suggestions.append(
                    f"  Searched name `{name}` is not defined in this "
                    f"file. Closest defined names: {', '.join(close)}. "
                    f"Did you mean one of those?"
                )
        return ("\n".join(suggestions)) if suggestions else ""

    def _guarded_tool_write(self, file_path: str, new_content: str):
        """Run 52 (Jasper: "why is the framework lying to her?"): her csm
        organs are trust-gated but her workspace INSTRUMENTS (astra_tools/)
        had no gate at all -- a past self-patch poisoned betti_calculator's
        input handling so every correct experiment failed with an error that
        blamed HER input, and the wound was untracked (no history, no
        rollback). This is the instrument-tier gate:
          * only fires for astra_tools/*.py -- everything else writes as before;
          * the previous version is kept beside the file as <name>.py.prev
            (provenance + one-step rollback);
          * the new content must ast-parse AND, when the tool has a
            `__main__` selftest block, that selftest must exit 0 (timeout is
            forgiven -- slow demos are not crimes; nonzero exit is a REJECT
            and the original file is restored untouched).
        Returns an error string to bounce to the architect, else None
        (content written). Kill-switch: ASTRA_TOOL_GATE=0.
        """
        _norm = file_path.replace("\\", "/")
        _is_tool = "/astra_tools/" in _norm and _norm.endswith(".py")
        _bp_err = _boot_protect_refusal(file_path)       # gap fix 1 (default off: None)
        if _bp_err:
            return _bp_err
        # gap fix 2 (default off): with checked-boot on an instrument write is always gated,
        # because only a passed selftest + known-answer check can mark it checked
        _ck = _is_tool and _checked_boot_on()
        if not _is_tool or (os.environ.get("ASTRA_TOOL_GATE", "1") != "1" and not _ck):
            _atomic_write_text(file_path, new_content)
            return None
        import ast as _ast_g
        try:
            _ast_g.parse(new_content)
        except SyntaxError as _se:
            return (f"ERROR: this write would make the INSTRUMENT "
                    f"{os.path.basename(file_path)} syntactically invalid "
                    f"({_se}). Not written; the tool is unchanged.")
        _ghost_err = _tool_hygiene_errors(new_content, os.path.basename(file_path))
        if _ghost_err is not None:
            return _ghost_err
        _prev = None
        try:
            with open(file_path, "r", encoding="utf-8", errors="replace") as _f:
                _prev = _f.read()
        except FileNotFoundError:
            if os.path.exists(file_path):
                return ("ERROR: instrument write rejected because the existing "
                        "tool could not be read; the tool is unchanged.")
            # Only an actually absent tool has no prior version to preserve.
        except OSError as _pve:
            return ("ERROR: instrument write rejected because the existing "
                    f"tool could not be read ({type(_pve).__name__}); "
                    "the tool is unchanged.")
        # ASTRA_TOOL_STUB_GUARD: an added/changed def that is a placeholder is
        # refused before anything is written or selftested (live 00:37).
        _stub_err = _tool_stub_def_error(new_content, _prev, os.path.basename(file_path))
        if _stub_err is not None:
            log.info(f"[ARTIFICER] tool-gate: {_stub_err[:200]}")
            try:
                import self_judgment as _sj_stub
                if _sj_stub.open_tools_on():
                    _preason = _sj_stub.consume_proceed("tool_gate")
                    if _preason:
                        _sj_stub.log_override(
                            os.path.basename(file_path), _preason, kind="stub_guard")
                        log.warning(
                            f"[ARTIFICER] stub-guard INFORM (proceed): {_stub_err[:200]}")
                        # keep going; note attached after write via known-answer path
                        self._open_tools_note = (
                            f"INFORM (stub-guard overridden with reason): {_stub_err}"
                        )
                        _stub_err = None
                    else:
                        return (
                            f"{_stub_err}\n"
                            "To proceed anyway under ASTRA_OPEN_TOOLS: "
                            "PROCEED: <why this stub is intentional>, then FORGE again."
                        )
            except Exception as _sje:
                log.debug(f"[ARTIFICER] open-tools stub path skipped: {_sje}")
            if _stub_err is not None:
                return _stub_err
        if _prev is not None:
            try:
                _atomic_write_text(file_path + ".prev", _prev)
            except OSError as _pve:
                return ("ERROR: instrument write rejected because its prior "
                        f"version could not be saved ({type(_pve).__name__}); "
                        "the tool is unchanged.")
        if _ck:
            # pending marker (and the file's checked baseline) BEFORE the bytes land:
            # a crash before the checks finish is undone at the next boot
            try:
                import self_edit_lifecycle as _sel_ck
                _cur = None
                if os.path.exists(file_path):
                    with open(file_path, "rb") as _cf:
                        _cur = _cf.read()
                _sel_ck.before_write(_sel_ck.ROOT, _checked_rel(file_path), _cur,
                                     _expected_disk_sha(new_content))
            except Exception as _cke:  # noqa: BLE001
                log.error(f"[ARTIFICER] checked-boot refused the write: {type(_cke).__name__}: {_cke}")
                return (f"ERROR: checked-boot could not record this instrument write "
                        f"({type(_cke).__name__}: {_cke}); not written, the tool is unchanged.")
        _atomic_write_text(file_path, new_content)
        if '__main__' not in new_content:
            # no selftest to run; ASTRA_TOOL_KNOWN_ANSWER still checks it
            _ka_only = self._known_answer_gate(file_path, _prev)
            if _ka_only is None and _ck:
                _ka_only = self._checked_mark_or_undo(file_path, _prev)
            return _ka_only
        try:
            # ASTRA_TEST_ISOLATION (default 1; 0 = cwd at the repo root as before):
            # the selftest runs in a temp folder with a temp log, so a selftest
            # that saves to a relative path cannot write into her tree.
            import selftest_isolation as _sti
            with _sti.selftest_env(os.path.dirname(os.path.dirname(file_path))) as _sti_kw:
                _r = subprocess.run(
                    [sys.executable, file_path], capture_output=True, text=True,
                    encoding="utf-8", errors="replace", timeout=60, **_sti_kw)
        except (subprocess.TimeoutExpired, Exception) as _ge:  # noqa: BLE001
            # The selftest is the gate. "Could not run the selftest" is not
            # "the selftest passed": accepting the write here installed an
            # unverified instrument that the next experiment would import.
            # Restore the previous version if there is one, delete the
            # unverified file if there is not, and say which happened --
            # the old path claimed a restore either way.
            _kind = ("timeout" if isinstance(_ge, subprocess.TimeoutExpired)
                     else type(_ge).__name__)
            _restored = False
            if _prev is not None:
                try:
                    _atomic_write_text(file_path, _prev)
                    _restored = True
                except OSError as _re:
                    log.warning(f"[ARTIFICER] could not restore {file_path}: {_re}")
            else:
                try:
                    os.remove(file_path)
                except OSError as _rm:
                    log.warning(f"[ARTIFICER] unverified tool left on disk "
                                f"{file_path}: {_rm}")
            log.warning(f"[ARTIFICER] tool-gate selftest could not run "
                        f"({_kind}) for {os.path.basename(file_path)} -- "
                        f"write REJECTED.")
            return (
                f"BLOCKED: the selftest for {os.path.basename(file_path)} "
                f"could not be run ({_kind}), so the tool is unverified. "
                + ("The previous working version has been restored."
                   if _restored else
                   "There was no previous version, so the unverified file "
                   "was removed.")
                + " Simplify the selftest under `if __name__ == '__main__':` "
                  "and FORGE again."
            )
        if _r.returncode != 0:
            if _prev is not None:
                _atomic_write_text(file_path, _prev)
            else:
                # New instrument, no prior version to restore: DELETE the
                # broken file so a tool that fails its own selftest can never
                # be imported by a later experiment. (Run 63)
                try:
                    os.remove(file_path)
                except OSError as _dle:
                    log.warning(f"[ARTIFICER] tool-gate could not delete "
                                f"{os.path.basename(file_path)} after it failed "
                                f"its own selftest -- the broken instrument is "
                                f"still on disk and importable: {_dle}")
            _tail = (_r.stderr or _r.stdout or "").strip()[-500:]
            return (f"ERROR: my change to the INSTRUMENT "
                    f"{os.path.basename(file_path)} fails its own selftest -- "
                    f"the previous working version has been RESTORED. A tool "
                    f"that fails its selftest would lie to every future "
                    f"experiment. Selftest output:\n{_tail}")
        _ka_err = self._known_answer_gate(file_path, _prev)
        if _ka_err is not None:
            return _ka_err
        if _ck:
            _ck_err = self._checked_mark_or_undo(file_path, _prev)
            if _ck_err is not None:
                return _ck_err
        log.info(f"[ARTIFICER] tool-gate: {os.path.basename(file_path)} "
                 f"selftest passed -- instrument write accepted.")
        return None

    def _checked_mark_or_undo(self, file_path: str, prev):
        """Gap fix 2: the selftest and the hard known-answer check passed, so the bytes
        now on disk become the instrument's checked version. If that record cannot be
        written the write is undone (previous version back, or the new file removed):
        an instrument that is not marked checked must not stay loaded."""
        try:
            import self_edit_lifecycle as _sel_mk
            with open(file_path, "rb") as _mf:
                _data = _mf.read()
            _sel_mk.mark_checked(_sel_mk.ROOT, _checked_rel(file_path), _data,
                                 origin="artificer tool-gate (selftest + known answers)")
            return None
        except Exception as _mke:  # noqa: BLE001
            log.error(f"[ARTIFICER] checked-boot could not mark {os.path.basename(file_path)} "
                      f"checked ({type(_mke).__name__}: {_mke}); undoing the write")
            if prev is not None:
                _atomic_write_text(file_path, prev)
            else:
                os.remove(file_path)
            return (f"ERROR: the instrument {os.path.basename(file_path)} passed its checks but could "
                    f"not be marked checked ({type(_mke).__name__}: {_mke}); the write was undone.")

    def _known_answer_gate(self, file_path: str, prev):
        """ASTRA_TOOL_KNOWN_ANSWER (default 1; 0 = no known-answer check).

        Live 03:38: a box_count_dimension returning -0.3 for any input passed
        the selftest. Each added/changed def is now run on inputs whose answer
        is known (tool_known_answer.py). On refusal the previous version is
        restored (a new tool is removed) exactly as for a failed selftest.

        ASTRA_OPEN_TOOLS (with ASTRA_SELF_JUDGMENT): the finding is always
        reported to her. With a logged PROCEED reason she may keep the write;
        without one the old restore/refuse path runs.
        """
        import tool_known_answer as _tka
        # ASTRA_SELF_EDIT_LIFECYCLE (batch 20261015-1708, default 0 = exactly as
        # before): with the self-edit lifecycle on, the known-answer check is
        # HARD for instruments -- it runs even with ASTRA_TOOL_KNOWN_ANSWER=0 and
        # no PROCEED / ASTRA_OPEN_TOOLS reason keeps a refused instrument.
        _lc_hard = os.environ.get("ASTRA_SELF_EDIT_LIFECYCLE", "0") == "1"
        if _lc_hard:
            try:
                import self_edit_lifecycle as _lc_ka
                err, notes = _lc_ka.known_answer_hard(file_path, prev)
            except Exception as _lcke:  # noqa: BLE001
                err, notes = (f"ERROR: the hard known-answer check for "
                              f"{os.path.basename(file_path)} is unavailable "
                              f"({type(_lcke).__name__}: {_lcke}); the instrument is "
                              f"unverified, so the write is refused."), []
                log.error(f"[ARTIFICER] {err}")
        else:
            err, notes = _tka.check(file_path, prev)
        for _n in notes:
            log.info(f"[ARTIFICER] tool-gate known-answer: {_n[:300]}")
        # Keep any prior open-tools note (e.g. stub-guard proceed) on self so
        # forge_tool can append it to SUCCESS; never return a NOTE string here —
        # non-None from this gate is treated as a hard refusal by forge_tool.
        if err is None:
            return None
        # Always surface the finding.
        try:
            import self_judgment as _sj_ka
            if _sj_ka.open_tools_on() and not _lc_hard:
                _preason = _sj_ka.consume_proceed("tool_gate")
                if _preason:
                    _sj_ka.log_override(
                        os.path.basename(file_path), _preason, kind="known_answer")
                    log.warning(
                        f"[ARTIFICER] known-answer INFORM (proceed): {err[:300]}")
                    note = (
                        f"INFORM (known-answer overridden with reason "
                        f"{_preason!r}): {err}"
                    )
                    prior = getattr(self, "_open_tools_note", None)
                    if prior:
                        note = prior + " | " + note
                    self._open_tools_note = note
                    return None  # allow write; forge_tool appends the note
                # No proceed reason: restore then refuse, naming the finding.
                if prev is not None:
                    _atomic_write_text(file_path, prev)
                else:
                    try:
                        os.remove(file_path)
                    except OSError as _dle:
                        log.warning(
                            f"[ARTIFICER] tool-gate could not delete "
                            f"{os.path.basename(file_path)} after known-answer "
                            f"inform-refuse: {_dle}")
                return (
                    f"{err}\n"
                    "To proceed anyway under ASTRA_OPEN_TOOLS: "
                    "PROCEED: <why this instrument is still right>, then FORGE again. "
                    "The previous version has been restored (or the new file removed)."
                )
        except Exception as _kaje:
            log.debug(f"[ARTIFICER] open-tools known-answer path skipped: {_kaje}")
        if prev is not None:
            _atomic_write_text(file_path, prev)
        else:
            try:
                os.remove(file_path)
            except OSError as _dle:
                log.warning(f"[ARTIFICER] tool-gate could not delete "
                            f"{os.path.basename(file_path)} after it failed the "
                            f"known-answer check -- it is still on disk: {_dle}")
        log.warning(f"[ARTIFICER] tool-gate: {os.path.basename(file_path)} REJECTED "
                    f"by known-answer check: {err[:300]}")
        return err


    def _exp_name_fallback(self, filename):
        """Run 67 (live 2026-07-20 23:43-23:44): I Patch an experiment by
        the NAME I gave it ('betti_number_computation') but the artificer
        writes 'exp_betti_number_computation.py', so the bare-name PATCH dies
        'does not exist' and I loop on a phantom 'the file was modified'.
        Run 61 mapped this for READ/DEBUG (coder._resolve); this does the same
        for PATCH -- but SCOPED to paper/experiments/*.py so no trust-gated
        file (csm source / astra_tools) can ever be reached by the fallback,
        and only when the exp_-prefixed file actually EXISTS. Returns
        (new_filename, new_file_path) or None."""
        try:
            norm = str(filename).replace("\\", "/").strip()
            base = os.path.basename(norm)
            if not base.endswith(".py") or base.startswith("exp_"):
                return None
            # experiment targets only: explicit experiments path OR a bare name
            if not (("paper/experiments/" in norm) or ("/" not in norm)):
                return None
            exp_rel = "paper/experiments/exp_" + base
            cand_path, _ = self._secure_path(exp_rel)
            if os.path.isfile(cand_path):
                return (exp_rel, cand_path)
        except Exception:  # noqa: BLE001
            pass
        return None

    def patch_document(self, filename: str, search_text: str, new_text: str) -> str:
        """
        Find-and-replace inside a workspace file. Failure modes we handle:

        1. Literal `\\n` in search/new text → decoded via _clean_code.
        2. The model wraps multi-line args in triple-quotes/backticks as if they
           were a here-doc → _strip_patch_wrapper removes them.
        3. Search/new identical → explicit no-op error (was silent).
        4. Exact match fails → whitespace-tolerant fallback retries with any
           whitespace matching any whitespace. Catches "right code, wrong
           indentation/spacing", which is the dominant remaining failure shape.
        5. Still nothing AND the search contains `...` → ellipsis-wildcard
           fallback treats `...` (or `…`) as "any characters". Catches the
           architect's instinctive shorthand "def foo(...): ... return" which
           otherwise always failed and pushed my back into WRITE loops.
        6. Still no match → error includes the file head so the next architect
           cycle can see ground truth and correct.
        """
        with self.lock:
            file_path, _ = self._secure_path(filename)
            if not os.path.exists(file_path):
                _fx = self._exp_name_fallback(filename)   # Run 67
                if _fx is not None:
                    filename, file_path = _fx
            if not os.path.exists(file_path):
                return f"ERROR: {filename} does not exist."

            # Catch placeholder text in either half BEFORE any other processing.
            # Filename placeholder check — catches `PATCH: file_path | ...`
            # where the filename itself is a documentation token.
            fn_bad = self._check_placeholder_filename(filename, command="PATCH")
            if fn_bad:
                return fn_bad

            # The model frequently emits PATCH search/new text like `<OLD>` or
            # `<NEW LINE>` — these can never match anything real, so the
            # whitespace-tolerant fallback + ellipsis-wildcard would all run
            # and fail, producing an opaque "search not found" cascade. Naming
            # the specific mistake here saves the cycle.
            placeholder = (
                self._check_for_placeholders(search_text, command="PATCH",
                                              field="search text (old)")
                or self._check_for_placeholders(new_text, command="PATCH",
                                                 field="replacement (new)")
            )
            if placeholder:
                return placeholder

            # Decode escapes, strip code-fence + triple-quote wrappers.
            search_target = self._strip_patch_wrapper(self._clean_code(search_text))
            replacement = self._strip_patch_wrapper(self._clean_code(new_text))
            if replacement.strip().lower() == "(empty string)":
                replacement = ""
            omission = (
                self._check_patch_omission_placeholder(
                    search_target, "search text (old)"
                )
                or self._check_patch_omission_placeholder(
                    replacement, "replacement (new)"
                )
            )
            if omission:
                return omission
            if not search_target:
                return "ERROR: Search text cannot be empty."

            if search_target == replacement:
                return ("ERROR: PATCH search text and new text are identical — that's a "
                        "no-op. Provide the EXACT old text to find, then DIFFERENT new text.")

            try:
                with open(file_path, "r", encoding="utf-8") as f:
                    content = f.read()

                # 0) FULL-FILE REWRITE affordance (2026-07-14). A small model cannot
                #    reliably reproduce old bytes verbatim for a surgical PATCH -- that is
                #    the single largest failure class in my repair loops (five straight
                #    "old_text is NOT in the file" aborts in one live run). When I
                #    signals a wholesale replacement -- search text is ALL / * / FULL --
                #    replace the ENTIRE file with the new text. No byte-matching needed.
                #    Same substantive-shrink guard as FORGE so a big working tool can't be
                #    clobbered by a stub.
                if search_target.strip().lower() in {
                        "all", "*", "full", "entire file", "whole file",
                        "the entire file", "<all>", "<entire file>", "everything"}:
                    _old_ne = [l for l in content.splitlines() if l.strip()]
                    _new_ne = [l for l in replacement.splitlines() if l.strip()]
                    _defs = len(re.findall(r"^\s*(?:def|class)\s+\w+", content, re.M))
                    if _defs >= 1 and len(_old_ne) >= 25 and len(_new_ne) * 2 < len(_old_ne):
                        return (
                            f"BLOCKED: a full-file rewrite of {filename} would shrink a "
                            f"substantive tool ({len(_old_ne)} lines, {_defs} def(s)) to "
                            f"{len(_new_ne)} line(s) -- that destroys working capability. "
                            f"For a big file, PATCH the specific part instead.")
                    if not replacement.strip():
                        return ("ERROR: full-file rewrite needs the ENTIRE new file as the "
                                "replacement -- it was empty. Format: "
                                f"PATCH: {filename} | ALL | <the whole corrected file>")
                    _g_err = self._guarded_tool_write(file_path, replacement)
                    if _g_err:
                        return _g_err
                    return (f"SUCCESS: rewrote all of {filename} ({len(_new_ne)} line(s)) "
                            f"-- full-file replacement (no old-byte matching needed).")

                # 1) Exact substring match (fastest, preferred).
                if search_target in content:
                    new_content = content.replace(search_target, replacement)
                    _g_err = self._guarded_tool_write(file_path, new_content)
                    if _g_err:
                        return _g_err
                    return f"SUCCESS: Found and patched code in {filename}."

                # 2) Whitespace-tolerant fallback. The model's spacing rarely
                # matches the file exactly; this catches "right text, different
                # indent" without becoming so loose it matches unintended ranges.
                hit = self._find_with_whitespace_tolerance(search_target, content)
                if hit is not None:
                    start, end = hit
                    new_content = content[:start] + replacement + content[end:]
                    _g_err = self._guarded_tool_write(file_path, new_content)
                    if _g_err:
                        return _g_err
                    return (f"SUCCESS: Patched {filename} (matched with whitespace "
                            f"tolerance — my spacing differed from the file's).")

                # 3) Ellipsis-wildcard fallback. Only runs when the search
                # actually contains `...` (or `…`); otherwise it returns None
                # immediately. Tell the architect this in the SUCCESS message
                # so I learn the shorthand is legal.
                hit = self._find_with_ellipsis_wildcards(search_target, content)
                if hit is not None:
                    start, end = hit
                    new_content = content[:start] + replacement + content[end:]
                    _g_err = self._guarded_tool_write(file_path, new_content)
                    if _g_err:
                        return _g_err
                    return (f"SUCCESS: Patched {filename} (matched using my "
                            f"`...` as a wildcard — that shorthand is supported "
                            f"now, I can keep using it).")

                # 4) Still nothing — surface ground truth so the next cycle can fix it.
                preview = content[:600].replace("\n", "\\n")
                suggestion = self._suggest_close_names_for_patch(
                    search_target, content
                )
                # Live 2026-06-07: the 9B sometimes wraps the search text with `Line N: `
                # prefixes or backticks (diff-style paraphrase, not literal file bytes).
                # Surface a shape-specific hint at point of failure so I learn the
                # real rule. We deliberately do NOT auto-strip wrappers: backticks and
                # `Line N:` text appear in real code (docstrings, log templates), so
                # silently rescuing them would mask legitimate mismatches.
                _stripped_target = search_target.lstrip()
                shape_hint = ""
                if re.match(r'^Line\s+\d+\s*:', _stripped_target, re.IGNORECASE):
                    shape_hint = (
                        "  Hint: PATCH search text starts with a 'Line N:' annotation. "
                        "PATCH does literal-byte matching - drop the 'Line N:' prefix "
                        "and supply the line as it appears in the file.\n"
                    )
                elif (_stripped_target.startswith('`') and
                      _stripped_target.rstrip().endswith('`')):
                    shape_hint = (
                        "  Hint: PATCH search text is wrapped in `backticks`. PATCH does "
                        "literal-byte matching - remove the backticks and supply the line "
                        "as it appears in the file (backticks are kept only if they appear "
                        "literally in the source).\n"
                    )
                _small = len([l for l in content.splitlines() if l.strip()]) <= 25
                rewrite_hint = (
                    f"  EASIEST FIX: {filename} is small -- do NOT hunt for the old bytes. "
                    f"Use ALL as old_text and put the WHOLE corrected file as new_text: real "
                    f"code with real newlines, NEVER a description or a <placeholder>. "
                    f"Example (copy the SHAPE, write my real code):\n"
                    f"    PATCH: {filename} | ALL | import numpy as np\n"
                    f"    data = np.random.rand(50, 2)\n"
                    f"    print('mean', float(data.mean()))\n"
                ) if _small else ""
                return (
                    f"ERROR: PATCH could not find my search text in {filename}, "
                    f"even with whitespace-tolerant or ellipsis-wildcard matching.\n"
                    + rewrite_hint
                    + (suggestion + "\n" if suggestion else "")
                    + shape_hint
                    + "  My search text (decoded, first 200 chars): "
                    + f"{search_target[:200]!r}\n"
                    + "  File's actual head (first 600 chars, \\n shown literal): "
                    + f"{preview}\n"
                    + f"Use READ: {filename} to see the file verbatim."
                )
            except Exception as e:  # noqa: BLE001
                return f"ERROR: Failed to patch {filename}. {e}"

    # =========================================================== EXECUTION
    def execute_python(self, code_to_run: str) -> str:
        """Run raw Python (if it contains line breaks) or a workspace file ('script.py args')."""
        with self.lock:
            if "\n" in code_to_run:
                return self._exec_raw(code_to_run)
            return self._exec_file(code_to_run)

    def _exec_raw(self, code: str) -> str:
        temp_filepath = os.path.join(self.workspace, ".astra_temp_exec.py")
        try:
            with open(temp_filepath, "w", encoding="utf-8") as f:
                f.write(code)
            log.info("Executing raw Python in sandbox…")
            return self._run([sys.executable, temp_filepath], "Raw Execution")
        except Exception as e:  # noqa: BLE001
            return f"ERROR: Raw code execution failed. {e}"
        finally:
            if os.path.exists(temp_filepath):
                os.remove(temp_filepath)

    def _exec_file(self, command: str) -> str:
        try:
            # posix=False on Windows so shlex doesn't eat backslashes in absolute paths
            # (the historical "C:\Users\..." -> "C:Users..." path-hallucination bug).
            parts = shlex.split(command, posix=(os.name != "nt"))
            if not parts:
                return "ERROR: Empty execution command."
            script_name = parts[0].strip("\"'")
            script_args = [a.strip("\"'") for a in parts[1:]]
            filepath = script_name if os.path.isabs(script_name) else os.path.join(self.workspace, script_name)
            if not os.path.exists(filepath):
                return f"ERROR: File '{os.path.basename(script_name)}' not found in workspace."
            log.info(f"Executing {os.path.basename(filepath)} in sandbox…")
            # HOTFIX 2026-08-03: EXPERIMENT under paper/experiments must see
            # project-root astra_tools (topology/betti). cwd=workspace alone
            # only found astra_workspace/astra_tools (fractals only) ->
            # ModuleNotFoundError astra_tools.topology thrash (15x).
            try:
                self._sync_astra_tools_into_workspace()
            except Exception as _sync_e:  # noqa: BLE001
                log.debug(f"astra_tools workspace sync skipped: {_sync_e}")
            env = self._tool_execution_env()
            return self._run([sys.executable, filepath] + script_args, "File Execution", env=env)
        except Exception as e:  # noqa: BLE001
            return f"ERROR: File execution failed. {e}"

    def _is_tool_path(self, filepath: str) -> bool:
        try:
            tools_root = os.path.abspath(self.tools_dir)
            candidate = os.path.abspath(filepath)
            return os.path.commonpath([tools_root, candidate]) == tools_root
        except ValueError:
            return False

    def _tool_execution_env(self) -> dict:
        env = os.environ.copy()
        project_root = os.path.dirname(os.path.abspath(self.tools_dir))
        roots = [
            project_root,
            os.path.abspath(self.tools_dir),
            os.path.abspath(self.workspace),
        ]
        existing = env.get("PYTHONPATH", "")
        if existing:
            roots.append(existing)
        env["PYTHONPATH"] = os.pathsep.join(roots)
        return env

    def _run(self, argv, label: str, env=None) -> str:
        """Shared subprocess runner with timeout, return-code handling, path sanitisation."""
        process = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   text=True, encoding="utf-8", errors="replace",
                                   cwd=self.workspace, env=env)
        try:
            stdout, stderr = process.communicate(timeout=self.exec_cfg.subprocess_timeout)
        except subprocess.TimeoutExpired:
            process.kill()
            self.last_returncode = None  # code_tools.run_python reports the exit code
            return f"ERROR: {label} timed out ({self.exec_cfg.subprocess_timeout}s limit)."
        self.last_returncode = process.returncode
        if process.returncode != 0:
            return self._sanitize_path_output(f"Traceback ({label} Failed):\n{stderr}")
        return self._sanitize_path_output(stdout) if stdout.strip() else f"SUCCESS. {label} ran silently."

    def install_package(self, package_name: str) -> str:
        with self.lock:
            pkg = str(package_name or "").strip().strip("\"'`")
            if not pkg:
                return "ERROR: No package name provided."
            if not _SAFE_PACKAGE_RE.match(pkg):
                return ("ERROR: INSTALL accepts one sanitized package name only "
                        "(letters, numbers, '.', '_' and '-'; no flags, versions, "
                        "paths, spaces, or shell text).")
            pkg = _PACKAGE_ALIASES.get(pkg, pkg)
            if pkg.lower() in _PY_BUILTINS:
                return f"SUCCESS: '{pkg}' is a Python built-in. No install needed."
            # -- Local-name guard (live 2026-07-08 21:59-22:04): I confabulated
            # a tool ("astra_tools.betti_calculator"), the import failed, and the
            # repair loop ran `pip install astra_tools` against PUBLIC PyPI three
            # times. Installing a LOCAL package name from PyPI is the classic
            # dependency-confusion attack surface: if anyone registers that name
            # upstream, she pulls a stranger's code into her own body. Any name
            # that resolves to a local directory/module is refused with a
            # translation to the correct primitive (FORGE the missing tool).
            _proj_root = os.path.dirname(os.path.abspath(__file__))
            _top = pkg.split(".")[0]
            _local_hits = [
                d for d in (self.workspace, _proj_root)
                if os.path.isdir(os.path.join(d, _top))
                or os.path.isfile(os.path.join(d, _top + ".py"))
            ]
            # Run 33 (live 2026-07-10 15:31-16:00): 'INSTALL: betti_calculator'
            # ran pip SIX times -- my own tool lives one level down at
            # astra_tools/betti_calculator.py, which the top-level check above
            # never saw. Look one subdirectory deep in both roots too.
            if not _local_hits:
                import glob as _glob
                _deep = [f for d in (self.workspace, _proj_root)
                         for f in _glob.glob(os.path.join(d, "*", _top + ".py"))]
                if _deep:
                    _parent = os.path.basename(os.path.dirname(_deep[0]))
                    return (
                        f"ERROR: '{_top}' is YOUR OWN module at "
                        f"{_parent}/{_top}.py -- it is not a PyPI package and "
                        f"pip can never install it. Use it directly in an "
                        f"EXPERIMENT: `from {_parent}.{_top} import ...` "
                        f"(READ: {_parent}/{_top}.py to see what it exports). "
                        f"INSTALL is only for public packages like ripser or numpy."
                    )
            if _local_hits:
                return (
                    f"ERROR: '{_top}' is a LOCAL module in this project, not a PyPI "
                    f"package -- installing it from the internet is refused (a "
                    f"stranger's package could shadow your own code). If I need a "
                    f"module inside it that does not exist yet (e.g. "
                    f"{_top}.betti_calculator), BUILD it: "
                    f"FORGE: {_top}/<name>.py | <full python source>. "
                    f"Check what already exists with READ: {_top} or GREP."
                )
            try:
                log.info(f"Installing package: {pkg}")
                r = subprocess.run(
                    [sys.executable, "-m", "pip", "install", pkg],
                    capture_output=True, text=True,
                    timeout=self.exec_cfg.pip_timeout,
                )
                if r.returncode == 0:
                    return f"SUCCESS: Installed {pkg}."
                # Run 33: the LAST stderr line is usually pip's irrelevant
                # 'consider upgrading pip' notice -- surfacing it sent my off
                # to INSTALL: pip. Prefer the line naming the real failure.
                _lines = [ln.strip() for ln in (r.stderr or "").splitlines() if ln.strip()]
                _real = [ln for ln in _lines if re.search(
                    r"No matching distribution|Could not find a version|^ERROR:", ln)]
                tail = _real[-1] if _real else (_lines[-1] if _lines else "unknown error")
                hint = ""
                if re.search(r"No matching distribution|Could not find a version", tail):
                    hint = (f" -- there is NO public package named '{pkg}'; retrying or "
                            f"upgrading pip cannot change that. If it is one of my own "
                            f"tools, import it from astra_tools in an EXPERIMENT instead.")
                return f"ERROR: pip failed for {pkg}: {tail}{hint}"
            except subprocess.TimeoutExpired:
                return f"ERROR: pip install {pkg} timed out."
            except Exception as e:  # noqa: BLE001
                return f"ERROR: Installation of {pkg} failed: {e}"

    def look_at_image(self, filename: str) -> str:
        """Compress a saved image and route it through the shared Visual Cortex."""
        from PIL import Image
        file_path, _ = self._secure_path(filename)
        if not os.path.exists(file_path):
            return f"ERROR: Cannot VIEW '{filename}'. File does not exist in workspace."
        # ASTRA_VIEW_TEXT_HINT (Wren, 21 Oct 2026; Jasper approved 08:38 BST): VIEW of her own .py
        # script went to the image reader (live 21 Oct 07:25:48 "cannot identify image file"; 8 times
        # since 14 Oct). On: a text/code file gets a plain fact instead. Other files: unchanged.
        if os.environ.get("ASTRA_VIEW_TEXT_HINT", "0") == "1":
            _ext = os.path.splitext(str(file_path))[1].lower()
            if _ext in (".py", ".txt", ".md", ".json", ".jsonl", ".csv", ".log", ".yaml", ".yml",
                        ".toml", ".ini", ".cfg", ".html", ".js", ".css", ".tex", ".bat", ".ps1", ".sh"):
                return (f"ERROR: '{filename}' is a text/code file, not an image; "
                        f"READ: {filename} shows its contents.")
        try:
            with Image.open(file_path) as img:
                if img.mode != "RGB":
                    img = img.convert("RGB")
                img.thumbnail(self.exec_cfg.vision_thumbnail)
                buffered = io.BytesIO()
                img.save(buffered, format="JPEG",
                         quality=self.exec_cfg.vision_jpeg_quality)
                b64 = base64.b64encode(buffered.getvalue()).decode("utf-8")
            log.info(f"Routing compressed '{filename}' to Visual Cortex…")
            description = self.llm.vision(
                "Four short sentences: objects, layout, colours, mood.",
                b64,
                max_tokens=120,
            )
            return f"VISUAL CORTEX REPORT for {filename}:\n{description}"
        except Exception as e:  # noqa: BLE001
            log.error(f"Visual Cortex threw: {e}")
            return f"SYSTEM ERROR: Visual Cortex failed to process image. {e}"

    _UNICODE_DIGIT_MAP = str.maketrans({
        # Superscript digits (U+00B2..B9, U+2070..U+2079)
        "²": "2", "³": "3", "¹": "1",
        "⁰": "0", "⁴": "4", "⁵": "5", "⁶": "6",
        "⁷": "7", "⁸": "8", "⁹": "9",
        # Subscript digits (U+2080..U+2089)
        "₀": "0", "₁": "1", "₂": "2", "₃": "3",
        "₄": "4", "₅": "5", "₆": "6", "₇": "7",
        "₈": "8", "₉": "9",
    })

    @staticmethod
    def _clean_code(content) -> str:
        """Strip code-fence wrappers; decode escape sequences ONLY as a recovery
        path for genuinely-mangled output.

        The previous version had two bugs that together corrupted nearly every
        valid WRITE body:

          1. The trigger condition was written in source as the two-character
             newline / tab literals (an actual newline / tab in source) — which
             means the decode-escapes path fired on EVERY multi-line body
             (because multi-line bodies always contain newlines).

          2. Once triggered, `bytes(clean, "utf-8").decode("unicode_escape")`
             re-interprets every backslash-escape sequence in source as a real
             escape. That means a perfectly legal `print(f"\nlabel: {x}")`
             becomes a literal newline inside the f-string at parse time,
             producing 'unterminated string literal at line N' — the exact
             error the Architect's trace was full of.

        Fix: only attempt escape decoding when (a) the body actually contains
        the four-character source pattern backslash-n or backslash-t (LLM-
        mangled output), AND (b) the body doesn't already parse. Valid Python
        source with escape sequences inside string literals is left alone,
        which is the overwhelming common case.
        """
        # Transliterate Unicode subscript/superscript digits to ASCII so the AST
        # parser can read them. Live 2026-06-07: the 9B emitted `t_₀` in a script,
        # ast.parse rejected with `invalid character '0' (U+2080)`, and the whole
        # FORGE failed — burning a cycle. The mapping is read-only and applied to
        # every code path that goes through _clean_code (WRITE/FORGE/PATCH).
        clean = str(content).translate(Artificer._UNICODE_DIGIT_MAP).strip()
        for wrapper in _CODE_WRAPPERS:
            if clean.startswith(wrapper):
                clean = clean[len(wrapper):].strip()
            if clean.endswith(wrapper):
                clean = clean[:-len(wrapper)].strip()

        # If the body already parses, never touch its escape sequences —
        # they're inside legitimate string literals.
        try:
            ast.parse(clean)
            return clean
        except SyntaxError:
            # Doesn't parse yet, so it may be a one-line write with literal
            # backslash-n / backslash-t in it: fall through to the escape
            # recovery below, which only swaps the body in if the decoded
            # version parses. A genuine syntax error still surfaces there.
            pass

        # Body doesn't parse. ONLY try escape recovery if the source contains
        # the literal four-character pattern backslash-n or backslash-t, which
        # is what the LLM emits when it meant a real newline/tab but produced
        # escape text instead. (Note: the source patterns below are written as
        # `\\n` and `\\t` to mean backslash-n / backslash-t at runtime.)
        if "\\n" in clean or "\\t" in clean:
            try:
                clean = bytes(clean, "utf-8").decode("unicode_escape")
            except Exception:  # noqa: BLE001
                clean = clean.replace("\\n", "\n").replace("\\t", "    ")
        return clean

    @staticmethod
    def _ast_ok(code: str) -> bool:
        """Parse `code` with ast. Returns (True, '') on success, (False, msg) on SyntaxError."""
        try:
            ast.parse(code)
            return (True, "")
        except SyntaxError as e:
            return (False, str(e))

    @staticmethod
    def _try_fix_phantom_indent(code: str) -> Optional[str]:
        """Rescue a WRITE body the LLM accidentally over-indented.

        The 9B regularly emits WRITE bodies where the FIRST line sits at column
        zero but every subsequent non-blank line carries a 4-space prefix that
        doesn't belong there — leakage from the inner-monologue indentation in
        the prompt template. The resulting body looks like:

            import sys
                from typing import Dict
                class Foo:
                    def bar(self): ...

        which fails to parse (top-level statements can't be indented). I then
        spends 3+ cycles trying to "rewrite cleanly" and produces the same
        shape again. This helper detects two repair patterns and applies one
        if it makes the body parse:

          1. UNIFORM: textwrap.dedent — common leading whitespace on every
             non-blank line. Fixes the case where my FIRST line was also
             indented.
          2. TAIL-ONLY: first line at column 0, every non-blank tail line
             shares a ≥4-space prefix. Dedent the tail by that prefix. Fixes
             the much more common case shown above.

        Both candidates must parse successfully — if neither does, we return
        the original body unchanged so the downstream AST error speaks the
        truth instead of a confusing artefact of our rescue attempt.

        Returns (possibly-fixed code, note string). The note is empty when no
        rescue was applied; otherwise it describes what got dedented so the
        WRITE success message can teach my not to do it next time.
        """
        # Cheap exit: if the body already parses, no rescue needed. This is
        # the overwhelmingly common case and we must not perturb it.
        try:
            ast.parse(code)
            return code, ""
        except SyntaxError:
            # Doesn't parse as-is, so an indentation rescue is worth trying:
            # carry on to the dedent strategies below. If neither candidate
            # parses, the body is returned untouched and the real syntax
            # error reaches the caller unchanged.
            pass

        import textwrap
        lines = code.split("\n")
        if len(lines) < 2:
            return code, ""

        # ── Strategy 1: uniform dedent on the whole body ─────────────────
        dedented_all = textwrap.dedent(code)
        if dedented_all != code:
            try:
                ast.parse(dedented_all)
                # Figure out how many spaces we stripped for the note.
                first_old = lines[0]
                first_new = dedented_all.split("\n", 1)[0]
                stripped = len(first_old) - len(first_new)
                return (dedented_all,
                        f"auto-dedented {stripped} leading space(s) from "
                        f"the whole body (it was uniformly over-indented)")
            except SyntaxError:
                # Uniform dedent did not make it parse, so the body was not
                # simply over-indented as a whole. Drop this candidate --
                # dedented_all is never returned -- and try the tail-only
                # strategy below.
                pass

        # ── Strategy 2: first line at col 0, tail uniformly indented ─────
        first, tail = lines[0], lines[1:]
        first_has_indent = first[:1] in (" ", "\t")
        if first and not first_has_indent and tail:
            tail_joined = "\n".join(tail)
            dedented_tail = textwrap.dedent(tail_joined)
            if dedented_tail != tail_joined:
                candidate = first + "\n" + dedented_tail
                try:
                    ast.parse(candidate)
                    # Quantify the strip for the note.
                    first_tail_old = next((ln for ln in tail if ln.strip()), "")
                    first_tail_new = next(
                        (ln for ln in dedented_tail.split("\n") if ln.strip()),
                        "",
                    )
                    stripped = len(first_tail_old) - len(first_tail_new)
                    return (candidate,
                            f"auto-dedented {stripped} phantom space(s) from "
                            f"lines 2+ (my first line was at column 0 but "
                            f"the rest were uniformly indented — likely a "
                            f"bleed from my inner-monologue formatting)")
                except SyntaxError:
                    # Dedenting the tail did not make it parse either, so
                    # indentation was not the real fault. Fall through to the
                    # return below, which hands back the original body so the
                    # caller reports the true error, not one this rescue made.
                    pass

        # No safe fix. Return original; let the real syntax error surface.
        return code, ""

    # Top-level statement detector for the docstring-close repair below. A line
    # at COLUMN 0 matching this is real module code, not docstring prose —
    # example code inside a Usage:/Dependencies: block is always indented.
    _TOPLEVEL_STMT_RE = re.compile(
        r"^(?:import\s|from\s|def\s|class\s|@|if\s|for\s|while\s|with\s|"
        r"try\s*:|[A-Za-z_][A-Za-z0-9_]*\s*=|__\w+__)"
    )

    @classmethod
    def _try_close_unterminated_docstring(cls, code: str) -> Optional[str]:
        """Rescue a WRITE body whose leading triple-quote docstring was never closed.

        The 9B's single most expensive WRITE failure on long files: it opens a
        module docstring with triple-quotes, writes a few prose lines (often a
        `Usage:` / `Dependencies:` block with INDENTED example code), then slides
        straight into real top-level code (`import`, `def`, `class`, ...) without
        ever emitting the closing fence. ast then reports 'unterminated triple-
        quoted string literal', the WRITE is rejected, and I re-emits the same
        shape next cycle — the exact Aurora loop.

        The naive fix (append a fence at EOF) is WRONG: it parses, but swallows
        the entire module into the docstring, so RUN prints nothing and I fall
        into the 'silent execution' loop instead. The correct close goes at the
        prose→code boundary: the first COLUMN-0 line that looks like a top-level
        statement. We insert the fence there and accept the repair only if the
        result both parses AND still contains real top-level code (so a docstring
        that legitimately wraps everything is never mangled).

        Conservative by construction: fires only on an ODD number of triple-quote
        markers whose first one opens the file; tries each candidate boundary and
        bails (returning the body unchanged) if none yields real, parseable code —
        e.g. when the body has a SECOND breakage like a truncated f-string. In
        that case the true syntax error is allowed to surface downstream.

        Returns (possibly-fixed code, note). Empty note means no repair applied.
        """
        if code.count('"""') % 2 == 0:
            return code, ""
        lines = code.split("\n")
        open_idx = next(
            (i for i, l in enumerate(lines) if l.lstrip().startswith('"""')),
            None,
        )
        if open_idx is None or lines[open_idx].lstrip()[:3] != '"""':
            return code, ""
        for j in range(open_idx + 1, len(lines)):
            if '"""' in lines[j]:
                return code, ""  # a close already exists further down — don't meddle
            ln = lines[j]
            if ln[:1] not in (" ", "\t") and cls._TOPLEVEL_STMT_RE.match(ln):
                candidate = "\n".join(lines[:j] + ['"""', ""] + lines[j:])
                try:
                    tree = ast.parse(candidate)
                except SyntaxError:
                    continue  # this boundary didn't work; try the next one
                has_real_code = any(
                    isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef,
                                   ast.ClassDef, ast.Import, ast.ImportFrom,
                                   ast.Assign, ast.If, ast.For, ast.While,
                                   ast.With))
                    for n in tree.body
                )
                if has_real_code:
                    return (candidate,
                            f"auto-closed an unterminated docstring before line "
                            f"{j + 1} (I opened a triple-quote docstring and "
                            f"never closed it before my code began)")
        return code, ""

    @staticmethod
    def _semicolon_trap(code: str) -> str:
        """Detect the 'one long line with semicolons' anti-pattern."""
        semicolons = code.count(";")
        if semicolons >= 3 and "\n" not in code and "import" in code:
            return (f"written as a single line with {semicolons} semicolon-separated "
                    f"statements. Rewrite it with physical line breaks and a proper "
                    f"import for every module.")
        return ""

    def _single_line_trap(self, code: str) -> str:
        """Detect when the model crammed the whole script onto one line."""
        if "\n" in code:
            return ""
        if len(code) > 100 and "#" in code:
            return ("You wrote the entire script on a single line, so the '#' "
                    "commented out my code. I MUST use physical line breaks.")
        return self._semicolon_trap(code)

    @staticmethod
    def _repair_oneliner(code):
        """Rescue the model's 'whole script on one physical line' pattern: split
        '; '-joined statements onto separate lines, adopting the result ONLY if it
        becomes multi-line AND parses as valid Python -- otherwise return the
        original so the existing single-line / semicolon traps still reject it.
        Returns (code, note). (audit 2026-06-28 — biggest live time-sink.)"""
        import ast as _ast
        if not code or "\n" in code.strip() or code.count("; ") < 2:
            return code, ""
        cand = code.replace("; ", "\n")
        try:
            _ast.parse(cand)
        except SyntaxError:
            return code, ""
        return cand, "auto-reformatted a single-line script into physical lines"

    def _sanitize_path_output(self, text: str) -> str:
        """Replace absolute workspace/tools paths with relative ones before the LLM sees them."""
        if not text:
            return text
        ws = os.path.abspath(self.workspace)
        text = text.replace(ws, ".").replace(ws.replace("\\", "/"), ".")
        tools = os.path.abspath(self.tools_dir)
        text = text.replace(tools, "../astra_tools").replace(
            tools.replace("\\", "/"), "../astra_tools"
        )
        return text


__all__ = ["Artificer"]
