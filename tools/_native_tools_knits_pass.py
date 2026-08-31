"""Part A of the native-tools plan: knit the pre-issues.

A1: test_si_prompt asserts the pre-first-person wording ("your own
    mind"); her prompts say "my own mind" (955e104 family). Tests
    follow her voice.
A2: the dream architect's system strings type as "generic" -- wrong
    cache bucket, indiscriminate speak-now retry. The two room
    strings now mark "architect".
A3: _extract learns tool_calls exist: content-empty + tool_calls
    present returns "" (not None) so the speak-now retry cannot fire
    and discard a structured reply.
"""
import io
import py_compile

# ---------------- A1: tests follow her voice --------------------------------
p = "Test/test_si_prompt.py"
s = io.open(p, encoding="utf-8-sig").read()
old = '        self.assertIn("engineer of your own mind", p)\n'
assert s.count(old) == 1
s = s.replace(old, '        # her prompts speak in HER person (955e104 family)\n'
                   '        self.assertIn("engineer of my own mind", p)\n')
old = '        self.assertIn("engineer repairing your own mind", self.src)\n'
assert s.count(old) == 1
s = s.replace(old, '        self.assertIn("engineer repairing my own mind", self.src)\n')
io.open(p, "w", encoding="utf-8", newline="\n").write(s)
py_compile.compile(p, doraise=True)
print("A1: tests in her voice")

# ---------------- A2 + A3: llm.py -------------------------------------------
p = "llm.py"
s = io.open(p, encoding="utf-8-sig").read()

old = '''_TYPE_MARKERS: list[tuple[str, str]] = [
    ("architect",  "architect"),
'''
assert s.count(old) == 1
s = s.replace(old, '''_TYPE_MARKERS: list[tuple[str, str]] = [
    ("architect",  "architect"),
    # the dream architect's actual system strings (dream.py) never
    # contain the word "architect" -- they typed as "generic", landed
    # in the wrong cache bucket, and took the speak-now retry
    # indiscriminately (survey 2026-08-25).
    ("architect",  "research scientist"),
    ("architect",  "engineer repairing"),
'''
)

old = '''        choice = response.choices[0]
        message = getattr(choice, "message", None)
        content = getattr(message, "content", None) if message else None
        if content is None or str(content).strip() in ("", "None"):
'''
assert s.count(old) == 1
s = s.replace(old, '''        choice = response.choices[0]
        message = getattr(choice, "message", None)
        content = getattr(message, "content", None) if message else None
        # A structured reply is not an empty reply: content may be
        # null while message.tool_calls carries the whole answer.
        # Returning None here fired the speak-now prose retry and
        # discarded the calls (native-tools knit, 2026-08-25).
        if getattr(message, "tool_calls", None):
            return _strip_thought_channel(str(content)) if content else ""
        if content is None or str(content).strip() in ("", "None"):
'''
)
io.open(p, "w", encoding="utf-8", newline="\n").write(s)
py_compile.compile(p, doraise=True)
print("A2+A3: llm typed and tool-aware")
