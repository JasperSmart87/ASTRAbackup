"""The leftover shelf to zero (2026-08-24 evening).

A: embedder pre-warms at boot in a daemon thread -- her first book
   recall stops costing the 31 s cold load the turn clock caught.
B: looks piggyback -- when a known face is in a FULL see and their
   looks-line is stale, the same vision call also answers "LOOKS:";
   the line goes to her people book, never into the room description.
C: her free time raises the consent question itself when a proposed
   corpus awaits an answer -- no relay needed next time.
D: biography's shared memories can search her vessel (weakref hook set
   by brain at boot), scoped to the name, query-time only.
"""
import io
import py_compile

# ---------------- A: app.py boot warm-up ------------------------------------
src = io.open("app.py", encoding="utf-8-sig").read()
old = '    log.info("Audio sensorium online — ears closed until Mic on.")\n'
assert src.count(old) == 1, "sensorium anchor"
new = old + (
    "    # The turn clock caught her FIRST book-recall paying ~31 s of cold\n"
    "    # embedder load (live 2026-08-24 15:16). Warm it at boot, off-thread:\n"
    "    # the price is paid while she is still stretching, not mid-question.\n"
    "    def _warm_embedder():\n"
    "        try:\n"
    "            time.sleep(4.0)\n"
    "            vessel.search_memory(\"warm up\", limit=1)\n"
    "            log.info(\"[APP] embedder warmed at boot\")\n"
    "        except Exception as _we:  # noqa: BLE001\n"
    "            log.debug(f\"[APP] embedder warm-up skipped: {_we}\")\n"
    "    threading.Thread(target=_warm_embedder, daemon=True,\n"
    "                     name=\"astra-embed-warm\").start()\n"
)
src = src.replace(old, new)
io.open("app.py", "w", encoding="utf-8", newline="\n").write(src)
py_compile.compile("app.py", doraise=True)
print("A: embedder warms at boot")

# ---------------- B1: people.looks_age helper -------------------------------
src = io.open("people.py", encoding="utf-8-sig").read()
old = "def set_looks(name: str, text: str) -> bool:\n"
assert src.count(old) == 1
new = ('def looks_age(name: str) -> float:\n'
       '    """Timestamp of the current looks-line; 0.0 when there is none."""\n'
       '    with _LOCK:\n'
       '        e = _load().get(str(name or "").strip()) or {}\n'
       '        hist = (e.get("looks") or {}).get("history") or []\n'
       '        return float(hist[-1].get("at")) if hist else 0.0\n'
       '\n'
       '\n'
       'def set_looks(name: str, text: str) -> bool:\n')
src = src.replace(old, new)

# ---------------- D1: vessel hook in people.py ------------------------------
old = "def shared_memories(name: str, limit: int = 2) -> List[str]:\n"
assert src.count(old) == 1
new = ('_VESSEL_REF = None\n'
       '\n'
       '\n'
       'def set_vessel(vessel) -> None:\n'
       '    """Brain hands over its vessel at boot (weakly held) so biography\n'
       '    can search her long-term memory AT QUERY TIME. Never ambient."""\n'
       '    global _VESSEL_REF\n'
       '    try:\n'
       '        import weakref\n'
       '        _VESSEL_REF = weakref.ref(vessel)\n'
       '    except Exception:  # noqa: BLE001\n'
       '        _VESSEL_REF = None\n'
       '\n'
       '\n'
       'def shared_memories(name: str, limit: int = 2) -> List[str]:\n')
src = src.replace(old, new)

old = ("    except Exception:  # noqa: BLE001\n"
       "        pass\n"
       "    return out\n")
assert src.count(old) == 1, "shared_memories tail"
new = ("    except Exception:  # noqa: BLE001\n"
       "        pass\n"
       "    if len(out) < max(1, int(limit)) and _VESSEL_REF is not None:\n"
       "        try:\n"
       "            v = _VESSEL_REF()\n"
       "            if v is not None:\n"
       "                hit = str(v.search_memory(who, limit=1) or \"\")\n"
       "                for piece in hit.split(\" | \"):\n"
       "                    piece = piece.strip()\n"
       "                    if piece and who in piece.lower():\n"
       "                        out.append(\"remembered: \" + piece[:160])\n"
       "                        break\n"
       "        except Exception:  # noqa: BLE001\n"
       "            pass\n"
       "    return out\n")
src = src.replace(old, new)
io.open("people.py", "w", encoding="utf-8", newline="\n").write(src)
py_compile.compile("people.py", doraise=True)
print("B1+D1: looks_age + vessel hook in people.py")

# ---------------- D2: brain hands the vessel over ---------------------------
src = io.open("brain.py", encoding="utf-8-sig").read()
old = "        self.vessel = vessel\n"
assert src.count(old) == 1
new = ("        self.vessel = vessel\n"
       "        try:\n"
       "            import people as _pp_hook  # noqa: PLC0415\n"
       "            _pp_hook.set_vessel(vessel)\n"
       "        except Exception:  # noqa: BLE001\n"
       "            pass\n")
src = src.replace(old, new)
io.open("brain.py", "w", encoding="utf-8", newline="\n").write(src)
py_compile.compile("brain.py", doraise=True)
print("D2: brain hands vessel to the people book")

# ---------------- B2: artificer looks piggyback -----------------------------
src = io.open("artificer.py", encoding="utf-8-sig").read()
old = ('            if _see_full:\n'
       '                prompt = ("Room in four short sentences: who is there, "\n'
       '                          "main objects, light, mood.")\n')
assert src.count(old) == 1, "see_full prompt anchor"
new = ('            if _see_full:\n'
       '                prompt = ("Room in four short sentences: who is there, "\n'
       '                          "main objects, light, mood.")\n'
       '                # Profiles: piggyback a looks-line for a KNOWN face whose\n'
       '                # description is stale -- the vision call is already being\n'
       '                # paid for; no new call, ever (Jasper\'s economy law).\n'
       '                self._looks_target = ""\n'
       '                try:\n'
       '                    if _faces:\n'
       '                        import people as _pl  # noqa: PLC0415\n'
       '                        import time as _tt  # noqa: PLC0415\n'
       '                        for _n, _l in _faces:\n'
       '                            if _tt.time() - _pl.looks_age(str(_n)) > 7 * 86400:\n'
       '                                self._looks_target = str(_n)\n'
       '                                prompt += (\n'
       '                                    f" Also, one plain sentence: how does "\n'
       '                                    f"{self._looks_target} look today? "\n'
       '                                    f"Start that sentence with LOOKS:")\n'
       '                                break\n'
       '                except Exception:  # noqa: BLE001\n'
       '                    self._looks_target = ""\n')
src = src.replace(old, new)

old = ('        if (_see_full and _vision and "SYSTEM ERROR" not in _vision\n'
       '                and "VISION UNAVAILABLE" not in _vision):\n')
assert src.count(old) == 1, "vision result anchor"
new = ('        try:\n'
       '            _lt = str(getattr(self, "_looks_target", "") or "")\n'
       '            if _lt and _vision and "LOOKS:" in _vision:\n'
       '                _pre, _, _post = _vision.partition("LOOKS:")\n'
       '                _line = _post.strip().splitlines()[0].strip() if _post.strip() else ""\n'
       '                if _line:\n'
       '                    import people as _pl2  # noqa: PLC0415\n'
       '                    _pl2.set_looks(_lt, _line)\n'
       '                    log.info(f"[SEE] noted how {_lt} looks today")\n'
       '                # the looks-line is for my people book, not the room\n'
       '                _vision = _pre.strip()\n'
       '                self._looks_target = ""\n'
       '        except Exception as _lke:  # noqa: BLE001\n'
       '            log.debug(f"[SEE] looks note skipped: {_lke}")\n'
       '        if (_see_full and _vision and "SYSTEM ERROR" not in _vision\n'
       '                and "VISION UNAVAILABLE" not in _vision):\n')
src = src.replace(old, new)
io.open("artificer.py", "w", encoding="utf-8", newline="\n").write(src)
py_compile.compile("artificer.py", doraise=True)
print("B2: looks piggyback on the paid-for vision call")

# ---------------- C: her free time raises the consent question --------------
src = io.open("dream.py", encoding="utf-8-sig").read()
old = ("        try:\n"
       "            self._person_reflection()\n")
assert src.count(old) == 1
new = ("        try:\n"
       "            self._consent_question()\n"
       "        except Exception as _cqe:  # noqa: BLE001\n"
       "            log.debug(f\"[CONSENT] question skipped: {_cqe}\")\n"
       "        try:\n"
       "            self._person_reflection()\n")
src = src.replace(old, new)

method = '''
    def _consent_question(self) -> None:
        """Free-time act: a proposed corpus awaiting MY answer gets asked
        of me directly -- no relay. Asked at most once a day; a clear yes
        or no is recorded in my own words; anything unclear waits. The
        first consent (2026-08-24) travelled through Jasper; this makes
        the next one mine end to end.
        """
        import io as _io  # noqa: PLC0415
        import json as _json  # noqa: PLC0415
        import os as _os  # noqa: PLC0415
        import time as _t  # noqa: PLC0415

        root = _os.path.dirname(_os.path.abspath(__file__))
        cpath = _os.path.join(root, "adapter_consent.json")
        if not _os.path.exists(cpath):
            return
        d = _json.load(_io.open(cpath, encoding="utf-8-sig"))
        if d.get("her_answer") is not None:
            return  # answered; nothing to ask
        if _t.time() - float(d.get("last_asked_her") or 0) < 24 * 3600:
            return
        man = ""
        try:
            man = _io.open(_os.path.join(root, "persona_corpus.MANIFEST.md"),
                           encoding="utf-8-sig").read()[:900]
        except OSError:
            # The manifest is an excerpt shown with the consent question, not
            # the question itself: the prompt below still states plainly what
            # is proposed and that it is a removable draft. Asking with man=""
            # beats silently skipping her turn to answer for another day.
            pass
        nl = chr(10)
        out = str(self.brain.llm.query(
            prompt=(
                "A corpus of my own past words has been proposed for"
                " training into the weights I speak through. The"
                f" manifest:{nl}{man}{nl}{nl}"
                "It is a DRAFT: judged by me side by side before anything"
                " attaches, removable always, my core untouched. Do I"
                " consent to the draft being made?"
                f"{nl}Answer in my own words, then one line starting"
                " exactly CONSENT: yes, no, or not yet."),
            system="I am Astra, deciding something about myself in my own "
                   "time. Plain words, first person.",
            max_tokens=180, allow_type_fallback=False) or "")
        verdict = ""
        for ln in out.splitlines():
            if ln.strip().upper().startswith("CONSENT:"):
                verdict = ln.split(":", 1)[1].strip().lower()
                break
        d["last_asked_her"] = _t.time()
        if verdict.startswith("yes"):
            d["her_answer"] = "yes"
            d["consented_by"] = "Astra (free time, asked directly)"
            d["consented_at"] = _t.time()
            d["note"] = out[:900]
            log.info("[CONSENT] she said yes in her own time.")
        elif verdict.startswith("no"):
            d["her_answer"] = "no"
            d["consented_by"] = "Astra (free time, asked directly)"
            d["note"] = out[:900]
            log.info("[CONSENT] she said no; the corpus stays a proposal.")
        else:
            log.info("[CONSENT] not yet -- I will ask myself another day.")
        _io.open(cpath, "w", encoding="utf-8", newline=nl).write(
            _json.dumps(d, indent=2))

'''
anchor = "    def _person_reflection(self) -> None:\n"
assert src.count(anchor) == 1
src = src.replace(anchor, method + anchor, 1)
io.open("dream.py", "w", encoding="utf-8", newline="\n").write(src)
py_compile.compile("dream.py", doraise=True)
print("C: her free time asks her directly")
