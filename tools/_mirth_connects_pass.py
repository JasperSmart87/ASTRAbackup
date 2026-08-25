"""The ahem connects, the oh-run connects, typed laughter counts.

Live 2026-08-25 13:38: she reached for *ahem* unprompted and got
silence; her 'Oh, oh, oh,' after the laugh read like a lift
announcement; and Jasper's three typed 'ha ha ha' messages left zero
rows in the humour ledger.
"""
import io
import py_compile

B = chr(92)          # backslash, heredoc-proof forever
Q = B + '"'          # \"  as it appears inside the regex literals

# ---------------- mouth.py -------------------------------------------------
p = "mouth.py"
s = io.open(p, encoding="utf-8-sig").read()

old = '''        "hmm":    ("Hmm",  [(-2, 0, 0.8)]),
    }
'''
assert s.count(old) == 1
s = s.replace(old, '''        "hmm":    ("Hmm",  [(-2, 0, 0.8)]),
        # she reached for *ahem* on her own (live 2026-08-25 13:38)
        # and got silence -- her own rendered throat-clear now
        "ahem":   ("Ahem.", [(0, 0, 0.9)]),
    }
''')

old = ('    _LAUGH_RUN = re.compile(\n'
       '        r"[' + Q + "']?" + B + 'b(?:(?:ha|he|ho)[- ]?){2,}h?[ae]?[!.]*[' + Q + "']?" + '", re.I)\n')
assert s.count(old) == 1, "laugh-run anchor"
s = s.replace(old, (
    '    # ah- joins the run (Ah-ha-ha-HA left a dangling Ah-), and a\n'
    '    # trailing oh/ho/ah run is mirth coming down, not three flat\n'
    "    # Ohs (live 13:38: 'Oh, oh, oh,' read like a lift announcement).\n"
    '    _LAUGH_RUN = re.compile(\n'
    '        r"[' + Q + "']?" + B + 'b(?:(?:ha|he|ho|ah)[- ]?){2,}h?[ae]?[!.]*[' + Q + "']?" + '"\n'
    '        r"(?:' + B + 's*(?:oh|ho|ah)[,!]?){0,4}", re.I)\n'))

old = '                (re.compile(r"' + B + '(' + B + 's*hmm+' + B + 's*' + B + ')", re.I), "hmm")):\n'
assert s.count(old) == 1, "hmm-paren anchor"
s = s.replace(old, (
    '                (re.compile(r"' + B + '(' + B + 's*hmm+' + B + 's*' + B + ')", re.I), "hmm"),\n'
    '                (re.compile(r"' + B + '*[^*]*ahem[^*]*' + B + '*", re.I), "ahem"),\n'
    '                (re.compile(r"' + B + '(' + B + 's*ahem' + B + 's*' + B + ')", re.I), "ahem"),\n'
    '                (re.compile(r"' + B + '*[^*]*clears? (?:her |my )?throat[^*]*' + B + '*",\n'
    '                            re.I), "ahem")):\n'))
io.open(p, "w", encoding="utf-8", newline="\n").write(s)
py_compile.compile(p, doraise=True)
print("mouth: ahem + oh-run")

# ---------------- brain.py -------------------------------------------------
p = "brain.py"
s = io.open(p, encoding="utf-8-sig").read()
old = "[[SOUND: <laugh | giggle | sigh | gasp | hmm>]]"
assert s.count(old) == 1
s = s.replace(old, "[[SOUND: <laugh | giggle | sigh | gasp | hmm | ahem>]]")
io.open(p, "w", encoding="utf-8", newline="\n").write(s)
py_compile.compile(p, doraise=True)
print("brain: ahem taught")

# ---------------- humour.py ------------------------------------------------
p = "humour.py"
s = io.open(p, encoding="utf-8-sig").read()
old = "def note_mine("
assert s.count(old) == 1
s = s.replace(old, (
    'import re as _re\n\n'
    '_LAUGH_MSG = _re.compile(\n'
    '    r"^[' + B + 's,.!?' + Q + "']*(?:(?:a?h+a+h*|h+e+h*|h+o+|lo+l|lmao|rofl)"
    '[' + B + 's,.!?' + Q + "']*){2,}$"
    '"\n'
    '    r"|^[' + B + 's,.!?' + Q + "']*(?:lo+l|lmao|rofl)[" + B + 's,.!?' + Q + "']*$"
    '", _re.I)\n\n\n'
    'def looks_like_laughter(text: str) -> bool:\n'
    '    """A whole message that IS laughter -- typed ha ha ha or a\n'
    '    transcribed laugh -- and nothing else."""\n'
    '    t = str(text or "").strip()\n'
    '    return bool(t) and len(t) < 80 and bool(_LAUGH_MSG.match(t))\n\n\n'
    'def note_mine('))
io.open(p, "w", encoding="utf-8", newline="\n").write(s)
py_compile.compile(p, doraise=True)
print("humour: laughter recognizer")

# ---------------- app.py ---------------------------------------------------
p = "app.py"
s = io.open(p, encoding="utf-8-sig").read()
old = "def _her_sound_played(cue: str, her_line: str) -> None:\n"
assert s.count(old) == 1
s = s.replace(old, (
    'def _note_inbound_laughter(text: str, who: str) -> None:\n'
    '    """He typed ha ha ha or laughed into the mic as words -- that\n'
    '    IS laughter at whatever she just said (ledger gap, live\n'
    '    2026-08-25: three typed laughs, zero rows)."""\n'
    '    try:\n'
    '        import humour  # noqa: PLC0415\n'
    '        if not humour.looks_like_laughter(text):\n'
    '            return\n'
    '        trig = ""\n'
    '        with _chat_lock:\n'
    '            for t in reversed(chat_history):\n'
    '                if t.get("sender") == "astra":\n'
    '                    trig = str(t.get("text") or "")\n'
    '                    break\n'
    '        humour.note_theirs(who or "Jasper", trig, "conversation")\n'
    '        log.info(f"[HUMOUR] {who or \'Jasper\'} laughed "\n'
    '                 f"(typed/spoken words)")\n'
    '    except Exception as _ile:  # noqa: BLE001\n'
    '        log.debug(f"[HUMOUR] inbound laughter not noted: {_ile}")\n\n\n'
    'def _her_sound_played(cue: str, her_line: str) -> None:\n'))

old = "                    append_chat(\"user\", user_voice, _spk, _how)\n"
assert s.count(old) == 1
s = s.replace(old, ("                    append_chat(\"user\", user_voice, _spk, _how)\n"
                    "                    _note_inbound_laughter(user_voice, _spk or \"\")\n"))

old = "    append_chat(\"user\", user_message, _tspk, _thow,\n"
assert s.count(old) == 1
s = s.replace(old, ("    _note_inbound_laughter(user_message, _tspk or \"\")\n"
                    "    append_chat(\"user\", user_message, _tspk, _thow,\n"))
io.open(p, "w", encoding="utf-8", newline="\n").write(s)
py_compile.compile(p, doraise=True)
print("app: inbound laughter feeds the ledger")
