"""exp_name_only (Wren, staged 29 Oct 2026; Jasper asked in chat pt928u). Package exp_preflight_fix_pkg.

Five switches. Each is on only when set to exactly "1"; any other value (or none) leaves the calling
code byte-identical in behaviour to before.

  ASTRA_EXP_NAME_ONLY_OWN_CODE  her FINAL COMMAND is "EXPERIMENT: <name>" with no code, and her own text
                                in the same turn holds a candidate "EXPERIMENT: <same name> | <code>" (or a
                                fenced code block under that header): that code of hers runs. The name is
                                matched exactly; a different name is never borrowed.
  ASTRA_EXP_NAME_ONLY_FACT      a name-only EXPERIMENT with no same-named candidate and no experiment file
                                gets one plain fact (it had a name but no code, nothing ran, and how to give
                                it) instead of "EXPERIMENT requires pipe-separated arguments."
  ASTRA_EXP_PATH_NOT_CODE       a body that is a path or a run line ("paper/experiments/exp_x.py",
                                "python exp_x.py") is never parsed as Python by the preflight static check;
                                the claim/quantity/instrument notes read that file's own source instead.
  ASTRA_EXP_HELP_RELEVANT       the static-refusal help is trimmed to what the code touches: the body line
                                only when the code is about the body, the painting line only when it is about
                                paintings, the astra_tools signature listing only for modules it uses or names.
  ASTRA_EXP_PROGRESS_PREFLIGHT  preflight aborts of an EXPERIMENT are counted by exp_progress (needs
                                ASTRA_EXP_PROGRESS=1 as well).

Nothing here blocks, delays or replaces a command she chose; no text is written in her voice. Every
function is pure (no I/O except reading an existing experiment file) and never raises to the caller.
"""
from __future__ import annotations

import os
import re
import textwrap

SW_OWN = "ASTRA_EXP_NAME_ONLY_OWN_CODE"
SW_FACT = "ASTRA_EXP_NAME_ONLY_FACT"
SW_PATH = "ASTRA_EXP_PATH_NOT_CODE"
SW_HELP = "ASTRA_EXP_HELP_RELEVANT"
SW_COUNT = "ASTRA_EXP_PROGRESS_PREFLIGHT"
SWITCHES = (SW_OWN, SW_FACT, SW_PATH, SW_HELP, SW_COUNT)

NO_CODE_MARK = "had a name but no code"


def on(name: str) -> bool:
    """Exactly "1" turns a switch on."""
    return os.environ.get(name) == "1"


# ------------------------------------------------------------------ names
_DECOR = "*_`'\" \t"


def safe_name(raw: str) -> str:
    """The file-name form dream_exec uses: exp_<safe_name>.py."""
    r = str(raw or "").strip().strip(_DECOR)
    r = r.rsplit("@", 1)[0].strip().strip(_DECOR)
    r = r.replace("\\", "/")
    if r.startswith("astra_workspace/"):
        r = r[len("astra_workspace/"):]
    stem = os.path.splitext(os.path.basename(r))[0] if r.lower().endswith(".py") else os.path.basename(r)
    return re.sub(r"[^A-Za-z0-9_]", "_", stem)[:40] or "experiment"


def _key(raw: str) -> str:
    s = safe_name(raw).lower()
    return s[4:] if s.startswith("exp_") else s


_HEAD = re.compile(r"^EXPERIMENT\s*:\s*(.*)$", re.S)
_LIST = re.compile(r"^\s*(?:(?:[-*+>]|\d{1,2}[.)])\s+)?")


def _header(line: str):
    """(name, rest-after-pipe or None) when the line is an EXPERIMENT header, else None."""
    s = _LIST.sub("", str(line or ""), count=1).strip()
    head, bar, tail = s.partition("|")
    head = head.replace("**", "").replace("__", "").strip().strip("`").strip()
    m = _HEAD.match(head)
    if not m:
        return None
    name = m.group(1).strip().strip(_DECOR).rstrip(":").strip()
    if not name or " " in name:
        return None
    return name, (tail.strip() if bar else None)


def name_only(command) -> str:
    """The name, when the command is a single EXPERIMENT with a name and no body at all; else ''."""
    c = str(command or "").strip()
    if not c or "\n" in c or ">>" in c or "|" in c or "->" in c:
        return ""
    h = _header(c)
    if not h or h[1] is not None:
        return ""
    return h[0]


# ------------------------------------------------------------------ her same-named candidate
_FENCE = re.compile(r"^\s*```")


def _fenced(lines, start):
    """Code inside the ``` block that opens at lines[start] (the opener may carry a language tag)."""
    out = []
    for ln in lines[start + 1:]:
        if _FENCE.match(ln):
            return textwrap.dedent("\n".join(out)).strip()
        out.append(ln)
    return ""


def _strip_code(code: str) -> str:
    c = str(code or "").strip()
    if len(c) >= 2 and c.startswith("`") and c.endswith("`") and "`" not in c[1:-1]:
        c = c[1:-1].strip()
    return c


def candidate_code(raw_response, name: str):
    """(code, line number) of the first EXPERIMENT with exactly this name and real code in her text; ("", 0)."""
    text = str(raw_response or "")
    if not text or not name:
        return "", 0
    want = _key(name)
    lines = text.splitlines()
    for i, ln in enumerate(lines):
        if re.match(r"^\s*\**\s*#*\s*FINAL\s+COMMAND", ln, re.I):
            continue
        h = _header(ln)
        if not h or _key(h[0]) != want:
            continue
        rest = h[1]
        code = ""
        if rest and not rest.startswith("```"):
            code = _strip_code(rest)
        else:
            if rest and rest.startswith("```"):
                # the fence opens on the header line itself
                code = _fenced([rest] + lines[i + 1:], 0)
            else:
                # the fence may follow after blank lines and up to two lines of her prose about it
                # (live 28 Oct 08:25:01: "*Re-run the same experiment ...*" sat between them)
                j, prose = i + 1, 0
                while j < len(lines):
                    t = lines[j].strip()
                    if _FENCE.match(lines[j]):
                        code = _fenced(lines, j)
                        break
                    if t:
                        if _header(t) or re.match(r"^(?:\d{1,2}[.)]\s|#|---|[A-Z][A-Z ]{3,}:)", t):
                            break
                        prose += 1
                        if prose > 2:
                            break
                    j += 1
        if code and not re.fullmatch(r"<[^>]*>|\.{3}|…", code):
            return code, i + 1
    return "", 0


def own_code_command(command, raw_response):
    """(command to run, log note) when a name-only EXPERIMENT has her same-named candidate code; ("", "")."""
    name = name_only(command)
    if not name:
        return "", ""
    code, line = candidate_code(raw_response, name)
    if not code:
        return "", ""
    head = str(command).strip()
    new = f"EXPERIMENT: {name} | {code}"
    note = (f"[EXP_NAME_ONLY] FINAL COMMAND '{head[:80]}' named no code; the candidate with the same name "
            f"in the same turn (line {line} of the frame) has code, so that code runs "
            f"({len(code)} chars).")
    return new, note


# ------------------------------------------------------------------ paths are not code
def is_run_body(body) -> bool:
    """True when the body is a path or a run line, not a script (same rule as dream_exec._is_run_request)."""
    b = str(body or "").strip()
    if not b:
        return False
    first = b.split("\n", 1)[0].strip().lower()
    if "\n" not in b and first.startswith(("python ", "python3 ", "py ", "run ", "./", ".\\")):
        return True
    return "\n" not in b and " " not in b and b.lower().endswith(".py")


def _run_target(body: str) -> str:
    b = str(body or "").strip().split("\n", 1)[0].strip()
    low = b.lower()
    for p in ("python3 ", "python ", "py ", "run "):
        if low.startswith(p):
            return b[len(p):].strip()
    if low.startswith(("./", ".\\")):
        return b[2:].strip()
    return b


def source_for_checks(body, workspace) -> str:
    """The file's own source when body is a run line for a file inside the workspace; else body unchanged."""
    if not is_run_body(body) or not workspace:
        return body
    try:
        rel = _run_target(body).replace("\\", "/").strip("`'\"")
        if rel.startswith("astra_workspace/"):
            rel = rel[len("astra_workspace/"):]
        if not rel or ".." in rel.split("/") or os.path.isabs(rel):
            return body
        ws = os.path.abspath(workspace)
        for cand in (rel, "paper/experiments/" + os.path.basename(rel)):
            p = os.path.abspath(os.path.join(ws, *cand.split("/")))
            if p.startswith(ws + os.sep) and os.path.isfile(p):
                with open(p, encoding="utf-8", errors="replace") as fh:
                    src = fh.read(20000)
                return src or body
    except Exception:  # noqa: BLE001 -- a check that cannot read the file keeps the old input
        return body
    return body


# ------------------------------------------------------------------ the one plain fact
def no_code_fact(name: str, workspace: str = "") -> str:
    """Name-only EXPERIMENT, no same-named candidate code and no file: what happened and how to give code."""
    shown = str(name or "").strip().strip(_DECOR) or "<name>"
    fname = f"paper/experiments/exp_{_key(shown)}.py"
    cand = (" no candidate with that name in the same turn had code, and" if on(SW_OWN) else "")
    return (f"EXPERIMENT: {shown} {NO_CODE_MARK}, so nothing ran:{cand} there is no experiment file "
            f"{fname} to run. The code goes after a | in the same command: "
            f"EXPERIMENT: {shown} | <python code that prints its result>.")


# ------------------------------------------------------------------ help only when relevant
_BODY_WORDS = re.compile(
    r"astra_tools\.body|from\s+astra_tools\s+import\s+[^\n]*\bbody\b|\bbody\s*\.|\bhrv\b|sympathetic|"
    r"\bposture\b|\bbreath\w*|\bheart\w*|\bmuscle\b|proprio|\bgut\b|\btouch\w*", re.I)
_PAINT_WORDS = re.compile(r"brush|stroke|paint|canvas|\bmask\b|easel", re.I)
_MOD_USE = re.compile(r"astra_tools\.(\w+)")
_FROM_PKG = re.compile(r"from\s+astra_tools\s+import\s+([\w\s,()]+)")
_UNDEF = re.compile(r"'([A-Za-z_]\w*)' is undefined")


def _modules_named(code: str) -> set:
    mods = set(_MOD_USE.findall(code))
    for grp in _FROM_PKG.findall(code):
        for tok in re.split(r"[\s,()]+", grp):
            if tok and tok != "as":
                mods.add(tok)
    return mods


def relevant_help(lines, body, issues):
    """The static-refusal lines with the body / painting / signature help kept only where the code touches it."""
    code = str(body or "")
    words = code + "\n" + "\n".join(str(i) for i in (issues or []))
    undefined = set(_UNDEF.findall(" ".join(str(i) for i in (issues or []))))
    mods = _modules_named(code)
    out = []
    for ln in lines:
        s = str(ln)
        if "astra_tools.body reads" in s:
            if _BODY_WORDS.search(words):
                out.append(s)
            continue
        if "astra_tools.brush_data" in s and "reads" in s and "strokes" in s:
            if _PAINT_WORDS.search(words):
                out.append(s)
            continue
        if "astra_tools functions and their exact parameters:" in s:
            head, _, listing = s.partition("\n")
            keep = []
            for row in listing.splitlines():
                m = re.match(r"\s*astra_tools\.(\w+):", row)
                if not m:
                    continue
                if m.group(1) in mods or any(re.search(r"\b" + re.escape(u) + r"\(", row) for u in undefined):
                    keep.append(row)
            if keep:
                out.append(head + "\n" + "\n".join(keep))
            continue
        out.append(s)
    return out
