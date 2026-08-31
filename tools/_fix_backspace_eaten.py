"""Repair two faults from a heredoc-authored edit (2026-08-24).

The Bash heredoc ate backslash-b: strip_breath_meta's patterns carry
literal backspace characters and match nothing. And _THINKING_PAT was
placed above llm.py's `import re as _re_channel`, so import crashes.
Anchor by position, per the heredoc-hazard lesson.
"""
import io
import py_compile

# ---- calling.py: rebuild strip_breath_meta cleanly --------------------------
src = io.open("calling.py", encoding="utf-8-sig").read()
a = src.index("def strip_breath_meta")
b = src.index("def is_done_breath")
BS = chr(92)  # backslash, built without heredoc risk
body = (
    'def strip_breath_meta(text: str) -> str:\n'
    '    """The DONE terminator and protocol talk are mine, never speech.\n'
    "    Live 2026-08-24: the new mouth ended merges with 'DONE.' out loud\n"
    "    and opened them with 'I apologize for the mistake earlier!'.\"\"\"\n"
    '    t = str(text or "")\n'
    '    t = re.sub(r"(?i)i apologi[sz]e for the (?:mistake|oversight|"\n'
    '               r"confusion)[^.!?]*[.!?]' + BS + 's*", "", t)\n'
    '    t = re.sub(r"(?i)here\'?s my revised response:?' + BS + 's*", "", t)\n'
    '    t = re.sub(r"(?i)since i(?:\'ve| have) already taken a breath"\n'
    '               r"[^.!?]*[.!?]' + BS + 's*", "", t)\n'
    '    t = re.sub(r"' + BS + 's*DONE[.!]?' + BS + 's*$", "", t.strip())\n'
    '    return t.strip()\n'
    '\n'
    '\n'
)
src = src[:a] + body + src[b:]
io.open("calling.py", "w", encoding="utf-8", newline="\n").write(src)
py_compile.compile("calling.py", doraise=True)
print("calling.py rebuilt")

# ---- llm.py: give the pattern its own import, placed where it stands --------
src = io.open("llm.py", encoding="utf-8-sig").read()
old = "_THINKING_PAT = _re_channel.compile(\n"
new = "import re as _re_think  # module import sits below this block\n_THINKING_PAT = _re_think.compile(\n"
assert src.count(old) == 1
src = src.replace(old, new)
old2 = '    r"gemma|deepseek|r1|qwq|reason|think", _re_channel.I)\n'
new2 = '    r"gemma|deepseek|r1|qwq|reason|think", _re_think.I)\n'
assert src.count(old2) == 1
src = src.replace(old2, new2)
io.open("llm.py", "w", encoding="utf-8", newline="\n").write(src)
py_compile.compile("llm.py", doraise=True)
print("llm.py repaired")
