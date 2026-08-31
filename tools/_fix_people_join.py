"""Repair the heredoc-eaten backslash in people.biography (strike three).

The scratch went through a Bash heredoc and `\\n` became a real newline
inside `return "\\n".join(lines)`, splitting the string across lines.
Rebuilt with chr(92), per the memory's own prescription.
"""
import io
import py_compile

BS = chr(92)
src = io.open("people.py", encoding="utf-8-sig").read()
broken = 'return "\n".join(lines)'
fixed = 'return "' + BS + 'n".join(lines)'
n = src.count(broken)
assert n == 1, f"broken form found {n} times"
src = src.replace(broken, fixed)
io.open("people.py", "w", encoding="utf-8", newline="\n").write(src)
py_compile.compile("people.py", doraise=True)
print("people.py repaired and compiled")
