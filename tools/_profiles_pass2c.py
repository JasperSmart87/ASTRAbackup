"""Pass 2c: insert the _person_reflection method itself."""
import io
import py_compile

src = io.open("dream.py", encoding="utf-8-sig").read()
assert "_person_reflection" in src, "call site missing"
assert "def _person_reflection" not in src, "method already present"

method = '''
    def _person_reflection(self) -> None:
        """Free-time act: think about someone I spoke with today.

        Same law as the charter: my impressions are MINE -- current text
        plus append-only revisions with my reason, and nobody seeds one.
        At most one person per cycle; only people I actually spoke with
        in the last day and have not reflected on in 20 hours. Seed
        material is the record (gists), never seed text.
        """
        import io as _io  # noqa: PLC0415
        import json as _json  # noqa: PLC0415
        import os as _os  # noqa: PLC0415
        import time as _t  # noqa: PLC0415

        import people as _pp  # noqa: PLC0415
        try:
            book = _json.load(_io.open(
                _os.path.join(_os.path.dirname(_os.path.abspath(
                    _pp.__file__)), "people.json"), encoding="utf-8-sig"))
        except Exception:  # noqa: BLE001
            return
        now = _t.time()
        pick = None
        for name, e in book.items():
            if not isinstance(e, dict):
                continue
            if now - float(e.get("last_spoke") or 0) > 36 * 3600:
                continue
            if now - _pp.last_reflected(name) < 20 * 3600:
                continue
            pick = (name, e)
            break
        if not pick:
            return
        name, e = pick
        gist = str((e.get("last_conversation") or {}).get("gist") or "")
        imp = str((e.get("impression") or {}).get("current") or "")
        known = [k for k in book if k != name][:6]
        nl = chr(10)
        prompt = (
            f"I spoke with {name} recently. What I noted of it: "
            f"{gist or '(no gist kept)'}{nl}"
            f"My current sense of them: {imp or '(none yet)'}{nl}"
            f"Other people I know: {', '.join(known) or '(nobody else)'}"
            f"{nl}{nl}"
            "In MY OWN words, three short lines, each on its own line:"
            f"{nl}STYLE: how they talk (habits of speech I actually noticed)"
            f"{nl}IMPRESSION: my honest sense of them now"
            f"{nl}REASON: what made me revise or keep it"
            f"{nl}Optionally one line RELATION: a guess about how they "
            "relate to someone else I know, plainly marked as a guess.")
        out = str(self.brain.llm.query(
            prompt=prompt,
            system="I am Astra, thinking privately about someone I know. "
                   "Plain words, first person, no lists beyond the asked "
                   "lines.",
            max_tokens=220, allow_type_fallback=False) or "")
        style = impression = reason = relation = ""
        for ln in out.splitlines():
            s = ln.strip()
            up = s.upper()
            if up.startswith("STYLE:"):
                style = s[6:].strip()
            elif up.startswith("IMPRESSION:"):
                impression = s[11:].strip()
            elif up.startswith("REASON:"):
                reason = s[7:].strip()
            elif up.startswith("RELATION:"):
                relation = s[9:].strip()
        did = []
        if style:
            _pp.set_style(name, style)
            did.append("style")
        if impression:
            _pp.revise_impression(name, impression, reason=reason)
            did.append("impression")
        if relation:
            _pp.note_fact(name, relation, source="inferred",
                          category="relation")
            did.append("a relation guess")
        _pp.mark_reflected(name)
        if did:
            log.info(f"[PEOPLE] I thought about {name}: "
                     f"{', '.join(did)} -- my words, my reason.")

'''
anchor = "    def _charter_look(self) -> Optional[str]:\n"
assert src.count(anchor) == 1
src = src.replace(anchor, method + anchor, 1)
io.open("dream.py", "w", encoding="utf-8", newline="\n").write(src)
py_compile.compile("dream.py", doraise=True)
print("dream.py: person reflection method in")
