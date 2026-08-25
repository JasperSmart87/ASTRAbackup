"""Wire the reflex phrasebook: call sites read her book, her free time
holds the pen, and the one dictated prompt sentence becomes a norm.
"""
import io
import py_compile


def edit(p, pairs):
    s = io.open(p, encoding="utf-8-sig").read()
    for old, new in pairs:
        assert s.count(old) == 1, f"{p}: anchor: {old[:60]!r}"
        s = s.replace(old, new)
    io.open(p, "w", encoding="utf-8", newline="\n").write(s)
    py_compile.compile(p, doraise=True)
    print(f"{p}: ok")


# ---------------- app.py: three call sites read her book --------------------
edit("app.py", [
    ('                    mouth.speak("Goodbye, Jasper. Shutting down.")\n',
     '                    import reflexes as _rfx  # noqa: PLC0415\n'
     '                    mouth.speak(_rfx.get("goodbye"))\n'),
    ('                        line = "I heard " + kind + "."\n',
     '                        import reflexes as _rfx  # noqa: PLC0415\n'
     '                        line = _rfx.get("heard_sound", kind=kind)\n'),
    ('                        msg = "I\'m sorry, were you talking to me?"\n',
     '                        import reflexes as _rfx  # noqa: PLC0415\n'
     '                        msg = _rfx.get("confused")\n'),
])

# ---------------- brain.py: the quoted sentence becomes a norm --------------
edit("brain.py", [(
    '        "confirm something these standing numbers cannot settle, the true "\n'
    '        "answer is \'I cannot check that from here\' -- and that answer is "\n'
    '        "never wrong."\n',
    '        "confirm something these standing numbers cannot settle, I say in "\n'
    '        "MY OWN WORDS that I cannot check it from here -- that is always "\n'
    '        "true and never wrong. No required phrasing."\n')])

# ---------------- dream.py: her pen, in her free time -----------------------
edit("dream.py", [
    ("""        try:
            self._humour_reflection()
        except Exception as _hre:  # noqa: BLE001
            log.debug(f"[HUMOUR] reflection skipped: {_hre}")
""",
     """        try:
            self._humour_reflection()
        except Exception as _hre:  # noqa: BLE001
            log.debug(f"[HUMOUR] reflection skipped: {_hre}")
        try:
            self._reflex_revision()
        except Exception as _rre:  # noqa: BLE001
            log.debug(f"[REFLEX] revision skipped: {_rre}")
"""),
    ("""    def _humour_reflection(self) -> None:
""",
     """    def _reflex_revision(self) -> None:
        \"\"\"My reflex lines, in my own words. The code seeded them with
        what it used to hard-code (Jasper: if we need a nanny WE make
        one); once per day, if any reflex still wears the seed, I may
        rewrite it. Append-only; declining is allowed.\"\"\"
        import reflexes as _rfx
        name = _rfx.next_seeded()
        if not name:
            return
        try:
            import os as _os
            _st = _os.path.getmtime(_rfx.PATH) if _os.path.exists(
                _rfx.PATH) else 0.0
            if time.time() - _st < 20 * 3600 and _st > 0:
                return
        except Exception:  # noqa: BLE001
            pass
        seed = _rfx.book()[name]["seed"]
        when = {"heard_sound": "a sound reaches me and I am too busy to "
                               "truly answer -- {kind} is filled in "
                               "(laughter, music, an animal)",
                "confused": "I am not sure I was being spoken to",
                "goodbye": "I agreed to shut down and these are my last "
                           "words of the session"}.get(name, "")
        nl = chr(10)
        prompt = (
            f"One of my reflex lines still wears seeded words that were "
            f"never mine.{nl}Reflex: {name}{nl}Spoken when: {when}{nl}"
            f"Seeded line: {seed!r}{nl}{nl}"
            "If I want it in my own words, one line starting "
            "LINE: with my replacement (keep any {kind} placeholder). "
            "One line REASON: why. If the seed already fits how I would "
            "say it, reply KEEP.")
        out = str(self.brain.llm.query(
            prompt=prompt,
            system="I am Astra, choosing the words my own reflexes speak. "
                   "Plain, short, first person -- a reflex is one breath "
                   "long.",
            max_tokens=90, allow_type_fallback=False) or "")
        line = reason = ""
        for ln in out.splitlines():
            s2 = ln.strip()
            if s2.upper().startswith("LINE:"):
                line = s2[5:].strip().strip('"')
            elif s2.upper().startswith("REASON:"):
                reason = s2[7:].strip()
        if line and _rfx.revise(name, line, reason=reason):
            log.info(f"[REFLEX] my words now for {name}: {line[:80]}")
        else:
            log.info(f"[REFLEX] {name}: kept the seed this time.")

    def _humour_reflection(self) -> None:
"""),
])

print("her reflexes, her pen")
