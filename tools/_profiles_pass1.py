"""Profiles pass 1: per-person tone + the people-book profile fields.

tone.py learns per speaker beside the global baseline (baseline keeps
learning from everyone -- "high" must mean higher than most she hears).
people.py gains looks/style histories (uncapped: recording is free),
fact categories, and charter-shaped impressions that only she revises.
biography() weaves the profile at query time only.
"""
import io
import py_compile

# ---------------- tone.py ----------------------------------------------------
src = io.open("tone.py", encoding="utf-8-sig").read()

old = 'def learn(sample: Dict[str, Any]) -> Dict[str, Any]:\n    """Running mean of heard speech. Fade-not-forget via EMA."""\n    with _LOCK:\n'
new = '''def _ema_into(d: Dict[str, Any], sample: Dict[str, Any]) -> None:
    n = int(d.get("n") or 0) + 1
    a = 0.12 if n > 8 else 0.35
    if sample.get("hz"):
        d["hz"] = (1 - a) * float(d.get("hz") or 180) + a * float(sample["hz"])
    if sample.get("wps"):
        d["wps"] = (1 - a) * float(d.get("wps") or 2.4) + a * float(sample["wps"])
    if sample.get("rms") is not None:
        d["rms"] = (1 - a) * float(d.get("rms") or 0.04) + a * float(sample["rms"])
    d["n"] = n
    d["updated"] = time.time()
    d["last_label"] = str(sample.get("label") or "")


def learn(sample: Dict[str, Any], speaker: str = "") -> Dict[str, Any]:
    """Running mean of heard speech. Fade-not-forget via EMA.

    The GLOBAL baseline learns from everyone -- relative words like
    "high" need a crowd to be relative to. When `speaker` names a known
    person, their own block learns too (P4->profiles, 2026-08-24):
    what THEY sound like, kept beside the baseline, uncapped.
    """
    with _LOCK:
'''
assert src.count(old) == 1
src = src.replace(old, new)

# retarget the old body onto the helper + add the per-person branch
old = '''        n = int(_learned.get("n") or 0) + 1
        a = 0.12 if n > 8 else 0.35
        if sample.get("hz"):
            _learned["hz"] = (1 - a) * float(_learned.get("hz") or 180) + a * float(sample["hz"])
        if sample.get("wps"):
            _learned["wps"] = (1 - a) * float(_learned.get("wps") or 2.4) + a * float(sample["wps"])
        if sample.get("rms") is not None:
            _learned["rms"] = (1 - a) * float(_learned.get("rms") or 0.04) + a * float(sample["rms"])
        _learned["n"] = n
        _learned["updated"] = time.time()
        _learned["last_label"] = str(sample.get("label") or "")
'''
new = '''        _ema_into(_learned, sample)
        who = str(speaker or "").strip().lower()
        if who:
            people = _learned.setdefault("people", {})
            _ema_into(people.setdefault(who, {}), sample)
'''
assert src.count(old) == 1
src = src.replace(old, new)

describe = '''

def describe(name: str) -> str:
    """How this person sounds TO HER, relative to everyone she hears.
    Empty until at least three attributed utterances -- no invented ears."""
    who = str(name or "").strip().lower()
    with _LOCK:
        p = (_learned.get("people") or {}).get(who) or {}
        if int(p.get("n") or 0) < 3:
            return ""
        bits = []
        g_hz = float(_learned.get("hz") or 180)
        g_wps = float(_learned.get("wps") or 2.4)
        g_rms = float(_learned.get("rms") or 0.04)
        hz, wps, rms = p.get("hz"), p.get("wps"), p.get("rms")
        if hz:
            if hz > g_hz * 1.08:
                bits.append("high")
            elif hz < g_hz * 0.92:
                bits.append("low")
        if wps:
            if wps > g_wps * 1.15:
                bits.append("quick")
            elif wps < g_wps * 0.85:
                bits.append("slow")
        if rms is not None:
            if rms > g_rms * 1.3:
                bits.append("strong")
            elif rms < g_rms * 0.7:
                bits.append("soft")
        return ", ".join(bits) if bits else "even"
'''
src = src.rstrip("\n") + "\n" + describe
io.open("tone.py", "w", encoding="utf-8", newline="\n").write(src)
py_compile.compile("tone.py", doraise=True)
print("tone.py: per-person voice")

# ---------------- people.py --------------------------------------------------
src = io.open("people.py", encoding="utf-8-sig").read()

# note_fact grows a category; facts stop being tail-capped (recording free)
old = '''def note_fact(name: str, text: str, source: str = "observed") -> bool:
    """Something learned about them. Deduped on exact text, capped."""
'''
new = '''def note_fact(name: str, text: str, source: str = "observed",
              category: str = "") -> bool:
    """Something learned about them. Deduped on exact text; UNCAPPED --
    recording is free, the budget only concerns what biography SENDS
    (Jasper's economy law, 2026-08-24). `category`: like / dislike /
    event / story / habit / relation -- so a question about likes can
    pull just the likes."""
'''
assert src.count(old) == 1
src = src.replace(old, new)

old = '''        facts.append({"text": text[:300], "source": str(source)[:24],
                      "at": round(time.time(), 3)})
        e["facts"] = facts[-_MAX_FACTS:]
'''
new = '''        row = {"text": text[:300], "source": str(source)[:24],
               "at": round(time.time(), 3)}
        if category:
            row["category"] = str(category)[:16]
        facts.append(row)
        e["facts"] = facts
'''
assert src.count(old) == 1
src = src.replace(old, new)

fields = '''

def set_looks(name: str, text: str) -> bool:
    """How they look, in her words. Full history kept -- recording is free."""
    name = str(name or "").strip()
    text = " ".join(str(text or "").split())[:240]
    if not name or not text:
        return False
    with _LOCK:
        d = _load()
        e = _ensure(d, name)
        lk = e.setdefault("looks", {"current": "", "history": []})
        if text != lk.get("current"):
            lk["history"].append({"text": text, "at": round(time.time(), 3)})
            lk["current"] = text
        _save(d)
        return True


def set_style(name: str, text: str) -> bool:
    """How they talk, in her words."""
    name = str(name or "").strip()
    text = " ".join(str(text or "").split())[:240]
    if not name or not text:
        return False
    with _LOCK:
        d = _load()
        e = _ensure(d, name)
        st = e.setdefault("style", {"current": "", "history": []})
        if text != st.get("current"):
            st["history"].append({"text": text, "at": round(time.time(), 3)})
            st["current"] = text
        _save(d)
        return True


def impression(name: str) -> Dict[str, Any]:
    with _LOCK:
        d = _load()
        e = d.get(str(name or "").strip()) or {}
        return dict(e.get("impression") or {"current": "", "revisions": []})


def revise_impression(name: str, text: str, reason: str = "") -> bool:
    """HER sense of a person, charter-shaped: current + append-only
    revisions with her reason. Nobody seeds an impression -- callers
    exist only on her own paths (free-time reflection)."""
    name = str(name or "").strip()
    text = " ".join(str(text or "").split())[:500]
    if not name or not text:
        return False
    with _LOCK:
        d = _load()
        e = _ensure(d, name)
        imp = e.setdefault("impression", {"current": "", "revisions": []})
        imp["revisions"].append({
            "ts": round(time.time(), 3),
            "when": time.strftime("%Y-%m-%d %H:%M"),
            "text": text,
            "reason": " ".join(str(reason or "").split())[:200],
        })
        imp["current"] = text
        _save(d)
        return True


def last_reflected(name: str) -> float:
    with _LOCK:
        d = _load()
        e = d.get(str(name or "").strip()) or {}
        return float(e.get("last_reflected") or 0.0)


def mark_reflected(name: str) -> None:
    with _LOCK:
        d = _load()
        e = _ensure(d, str(name or "").strip())
        e["last_reflected"] = round(time.time(), 3)
        _save(d)
'''
anchor = "def set_conversation_gist("
assert src.count(anchor) == 1
src = src.replace("def set_conversation_gist(", fields.strip("\n") + "\n\n\ndef set_conversation_gist(", 1)

io.open("people.py", "w", encoding="utf-8", newline="\n").write(src)
py_compile.compile("people.py", doraise=True)
print("people.py: profile fields")
