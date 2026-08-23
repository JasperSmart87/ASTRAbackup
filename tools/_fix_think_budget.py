"""Scratch editor: thinking headroom + thought-speech guard (llm.py, persona.py).

Live 2026-08-23 21:21: three calls in a row spent the whole output budget on
gemma's reasoning channel and the reply was empty; the recovery pass then
spoke a fragment of the PLAN aloud. Read -> assert unique -> replace ->
write LF -> py_compile, per the AASI protocol.
"""
import io
import py_compile

EDITS = {
    "llm.py": [
        (
            'OFFLINE_REPLY = "I lost that thought. Say it again?"\n',
            'OFFLINE_REPLY = "I lost that thought. Say it again?"\n'
            '\n'
            '# gemma-4-e4b cannot have its thinking disabled (the LM Studio toggle never\n'
            '# binds), and thinking spends OUTPUT tokens without ever entering the working\n'
            '# context. A budget clipped to the 2048 working law therefore starves the\n'
            '# answer: live 2026-08-23 21:21, three calls in a row spent the whole budget\n'
            '# reasoning and she had nothing to say. Thought gets its own transient room,\n'
            '# ceilinged by what is actually loaded in VRAM (checked live, never assumed).\n'
            'THINK_HEADROOM_TOKENS = int(os.environ.get("ASTRA_THINK_HEADROOM_TOKENS", "768"))\n'
        ),
        (
            '            _cap = _ta.cap_output(_pest, _want)\n'
            '            max_tokens = max(_ta.RESERVE_MIN, _cap)\n',
            '            _cap = _ta.cap_output(_pest, _want)\n'
            '            max_tokens = max(_ta.RESERVE_MIN, _cap)\n'
            '            if THINK_HEADROOM_TOKENS > 0:\n'
            '                _ld, _ = _loaded_context(self.cfg.llm.base_url)\n'
            '                if _ld > (_pest + max_tokens + 64):\n'
            '                    max_tokens = min(max_tokens + THINK_HEADROOM_TOKENS,\n'
            '                                     _ld - _pest - 64)\n'
        ),
        (
            '                        max_tokens=320,\n',
            '                        max_tokens=320 + max(0, THINK_HEADROOM_TOKENS),\n'
        ),
        (
            '        chunk = " ".join(parts[-2:])\n'
            '        if len(chunk) < 12:\n'
            '            return None\n'
            '        low = chunk.lower()\n'
            '        if "json" in low or "format:" in low or "psychological" in low:\n'
            '            return None\n'
            '        return chunk[:640]\n',
            '        # Speech is the last real sentence, not the plan (e0626dd\'s own law).\n'
            '        # A thought about HOW to answer -- outline markup, talk of drafts,\n'
            '        # budgets, "the response", "the user" -- must never reach the mouth:\n'
            '        # live 2026-08-23 21:21 she said aloud "~640 characters):** The\n'
            '        # response needs to be concise but evocative."\n'
            '        _plan = ("**", "response", "answer", "reply", "the user", "draft",\n'
            '                 "outline", "concise", "characters", "tokens", "budget",\n'
            '                 "i should", "let me", "needs to be", "format", "json",\n'
            '                 "psychological", "prompt")\n'
            '\n'
            '        def _speakable(s: str) -> bool:\n'
            '            if len(s) < 12 or not s[:1].isalpha() or not s[:1].isupper():\n'
            '                return False\n'
            '            low = s.lower()\n'
            '            return not any(m in low for m in _plan)\n'
            '        parts = [p for p in parts if _speakable(p)]\n'
            '        if not parts:\n'
            '            return None\n'
            '        chunk = " ".join(parts[-2:])\n'
            '        return chunk[:640]\n'
        ),
    ],
    "persona.py": [
        (
            '        if raw and ("Cognitive error:" in raw or "neural link severed" in raw):\n',
            '        if raw and ("Cognitive error:" in raw or "neural link severed" in raw\n'
            '                    or "I lost that thought" in raw):\n'
        ),
    ],
}

for path, pairs in EDITS.items():
    src = io.open(path, encoding="utf-8-sig").read()
    before_lines = src.count("\n")
    for old, new in pairs:
        n = src.count(old)
        assert n == 1, f"{path}: snippet occurs {n} times, expected 1:\n{old[:120]}"
        src = src.replace(old, new)
    with io.open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(src)
    py_compile.compile(path, doraise=True)
    print(f"{path}: {before_lines} -> {src.count(chr(10))} lines, compiled OK")
