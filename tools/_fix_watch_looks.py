"""Scratch editor: watch looks were never recorded (app.py _watch_vl_job).

Live 2026-08-23 22:04: a 17-minute sitting kept event ba8d8345 with
looks=0 -- the vision branch only ever called set_picture(), and
watch_memory.note() is the one writer of the looks list. Silence over
the soundtrack is a mouth rule; it was acting as a memory rule.
Also: a picture landed 16 s after [WATCH] off (VL latency); late vision
now drops instead of writing into a closed sitting.
"""
import io
import py_compile

OLD = (
    '        nxt = _wm.clip_say(parsed.get("picture") or "", 220)\n'
    '        with _watch_lock:\n'
    '            if nxt:\n'
    '                _WATCH["desc"] = nxt[:400]\n'
    '        if nxt:\n'
    '            log.info("[WATCH] picture: " + nxt)\n'
    '            print("[WATCH picture]: " + nxt, flush=True)\n'
    '            try:\n'
    '                _wm.set_picture(nxt)\n'
    '            except Exception as _me:\n'
    '                log.debug("[WATCH] memory note: " + str(_me))\n'
    '        log.info("[WATCH] jpeg silent; soundtrack owns the mouth")\n'
)

NEW = (
    '        nxt = _wm.clip_say(parsed.get("picture") or "", 220)\n'
    '        with _watch_lock:\n'
    '            _still_on = bool(_WATCH.get("on"))\n'
    '            if nxt and _still_on:\n'
    '                _WATCH["desc"] = nxt[:400]\n'
    '        if not _still_on:\n'
    '            # The VL model can take 15+ s: live 2026-08-23 22:04:46 a\n'
    '            # picture landed 16 s after [WATCH] off. A finished sitting\n'
    '            # is closed -- drop the late look instead of writing into it.\n'
    '            log.info("[WATCH] vision finished after off; dropped")\n'
    '            return\n'
    '        if nxt:\n'
    '            log.info("[WATCH] picture: " + nxt)\n'
    '            print("[WATCH picture]: " + nxt, flush=True)\n'
    '            try:\n'
    '                # A look is RECORDED whether or not the mouth may speak\n'
    '                # it: silence is a mouth rule, never a memory rule\n'
    '                # (watch_law). Live 2026-08-23 22:04 a 17-minute sitting\n'
    '                # kept looks=0 -- only set_picture() ever ran, and\n'
    '                # note() is the one writer of the looks list.\n'
    '                _wm.note(nxt)\n'
    '                _wm.set_picture(nxt)\n'
    '            except Exception as _me:\n'
    '                log.debug("[WATCH] memory note: " + str(_me))\n'
    '        log.info("[WATCH] jpeg silent; soundtrack owns the mouth")\n'
)

src = io.open("app.py", encoding="utf-8-sig").read()
n = src.count(OLD)
assert n == 1, f"snippet occurs {n} times, expected 1"
src = src.replace(OLD, NEW)
with io.open("app.py", "w", encoding="utf-8", newline="\n") as f:
    f.write(src)
py_compile.compile("app.py", doraise=True)
print("app.py patched and compiled OK")
