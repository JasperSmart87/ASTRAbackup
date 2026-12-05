"""decide_gut.py -- decide.py's yes/no reads given to her as a gut sense (Wren, 27 Oct 2026).

ASTRA_DECIDE_GUT (default off; only "1" turns it on) AND decide.on() (ASTRA_DECIDE_SHADOW=1, ASTRA_SLOT_PIN=1).
Approved by Jasper 27 Oct 2026 21:11 GMT (t786u): "build it but put it on so we can see and start recording".

A gut sense is a plain fact line, like her other body lines (tired_choice "Body: ...", body_choice
"the body wants ..."): third person / second person system wording, never "I", never in her voice.
  GUT SENSE (quick yes/no reads from your own model, shown as they come; a hunch, not a rule; ...):
    Gut: about painting on your canvas -- likely useful here (faint, untested)
    Gut: about whether this message is for you -- likely (faint, untested)

Rules this module keeps:
  * ready values only: decide.peek() reads the shadow worker's finished results; nothing here asks the
    model, waits, or queues anything. A value that is not ready is simply not shown.
  * only ADDS lines. Nothing is removed, reordered, relabelled, delayed or decided. The only reach it can add
    (tool_adds) needs a kind that PASSED calibration and calibrated P >= TOOL_P; until then it adds nothing.
  * strength tracks measured reliability: a kind that has not PASSED decide_calib (n >= 100, CV Brier below the
    base rate, CV ECE <= 0.10) is always "faint, untested", whatever its raw P(yes). Passed kinds say
    faint / moderate / strong from the CALIBRATED value.
  * every line shown is logged once per context to logs/decide/gut-YYYYMMDD.jsonl, with the shadow record's
    `key` (join with logs/decide/shadow-*.jsonl), and so is what she did next (tools used, Discord answered).

  python decide_gut.py report [days]     shown senses joined to outcomes and shadow codes, per kind

ASTRA_DECIDE_GUT_SOLO (staged 27 Oct 2026, t794u): the same tool lines in solo turns, tagged "turn":"solo"; the reads are
queued at the start of the solo turn (solo_prefetch) and, when none is back yet, round 1 still carries the HEADER with
PENDING_LINE. ASTRA_DECIDE_GUT_CODE: three more read kinds for her code group (code_read, code_write, code_run), each
its own shadow kind and calibration track, in chat and (with SOLO) solo tool steps. Both only "1"; both need SWITCH.
"""
from __future__ import annotations

import collections
import json
import os
import re
import sys
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

SWITCH = "ASTRA_DECIDE_GUT"
SOLO_SWITCH = "ASTRA_DECIDE_GUT_SOLO"   # solo turns too (default off; only "1"; needs SWITCH as well)
CODE_SWITCH = "ASTRA_DECIDE_GUT_CODE"   # reads for her code tools, chat and solo (default off; only "1"; needs SWITCH)
TOOL_P = 0.80                    # calibrated P a PASSED tool kind needs before it adds reach
LIKELY, UNLIKELY = 0.65, 0.35    # lean thresholds on the (calibrated, or raw while untested) value
MAX_TOOL_LINES = 4
ROOM_TTL_S = 900.0
TEXT_TTL_S = 900.0
ROOT = os.path.dirname(os.path.abspath(__file__))
LOG_DIR = os.path.join(ROOT, "logs", "decide")

HEADER = ("GUT SENSE (quick yes/no reads from your own model, shown as they come; a hunch, not a rule; "
          "untested ones are faint; nothing has been chosen for you and nothing happens unless you choose it):")
TOOL_WHAT = {   # decide.TOOL_QUESTIONS group -> how the line names it (system wording)
    "web": "searching the web",
    "paint": "painting on your canvas or looking at it",
    "notebooks": "your notebooks",
    "game": "your games",
    "interests": "your list of interests",
    "learning": "your training and adapter status",
    "camera": "the room camera",
}
# ASTRA_DECIDE_GUT_CODE: her code group (select_tools code: read_file, write_file, patch_file, run_python), one read
# per kind of use. Each is its own shadow kind, so decide_calib keeps a separate calibration track for each.
CODE_QUESTIONS = {   # kind -> what the tool does (system wording, as decide.TOOL_QUESTIONS)
    "code_read": "reading a file in her workspace",
    "code_write": "writing or editing a file in her workspace",
    "code_run": "running a Python script in her workspace",
}
CODE_TOOLS = {"code_read": {"read_file"}, "code_write": {"write_file", "patch_file"}, "code_run": {"run_python"}}
CODE_GROUP = "code"   # the select_tools group that loads all three
TOOL_WHAT.update({"code_read": "reading a file in your workspace",
                  "code_write": "writing or editing a file in your workspace",
                  "code_run": "running a Python script in your workspace"})
PENDING_LINE = "Gut: no read ready yet this turn (asked at the start of the turn; reads show here as they come)"

_lock = threading.Lock()
_room: Dict[str, Any] = {}                                            # the Discord message being answered
_texts: "collections.OrderedDict[str, float]" = collections.OrderedDict()   # texts requested_tool_names saw
_shown: "collections.OrderedDict[str, Dict[str, Any]]" = collections.OrderedDict()  # ctx -> {key: wording}
stats = {"lines": 0, "logged": 0, "outcomes": 0}


def on() -> bool:
    if os.environ.get(SWITCH, "0").strip() != "1":
        return False
    try:
        import decide  # noqa: PLC0415
        return decide.on()
    except Exception:  # noqa: BLE001
        return False


def solo_on() -> bool:
    """ASTRA_DECIDE_GUT_SOLO: the same gut sense in her solo/autonomous turns. Needs on() too."""
    return os.environ.get(SOLO_SWITCH, "0").strip() == "1" and on()


def code_on() -> bool:
    """ASTRA_DECIDE_GUT_CODE: reads for her code group, in chat and (with SOLO_SWITCH) solo. Needs on() and the
    code group to exist (code_tools.enabled())."""
    if os.environ.get(CODE_SWITCH, "0").strip() != "1" or not on():
        return False
    try:
        import memory_agent  # noqa: PLC0415
        return CODE_GROUP in memory_agent.TOOL_GROUPS
    except Exception:  # noqa: BLE001
        return False


def _groups() -> List[str]:
    """The read kinds shown and joined: decide.TOOL_QUESTIONS, plus the code kinds when code_on()."""
    import decide  # noqa: PLC0415
    return list(decide.TOOL_QUESTIONS) + (list(CODE_QUESTIONS) if code_on() else [])


def _tools_of(group) -> set:
    if group in CODE_TOOLS:
        return set(CODE_TOOLS[group])
    import memory_agent  # noqa: PLC0415
    return set(memory_agent.TOOL_GROUPS.get(group) or ())


def _kind(group) -> str:
    return group if group in CODE_QUESTIONS else "tool:" + group


# ------------------------------------------------------------------ wording
def sense(kind, p) -> Optional[Dict[str, Any]]:
    """{raw_p, value, calibrated, strength, lean} for a raw P(yes), or None. Never raises."""
    try:
        if p is None:
            return None
        p = float(p)
        c = None
        try:
            import decide_calib  # noqa: PLC0415
            c = decide_calib.calibrated(kind, p)
        except Exception:  # noqa: BLE001
            c = None
        v = p if c is None else float(c)
        if c is None:
            strength = "faint, untested"
            try:   # ASTRA_GUT_TRACK: a kind with a fair track record of its own says so (None while off/untested)
                import decide_track  # noqa: PLC0415
                strength = decide_track.strength(kind) or strength
            except Exception:  # noqa: BLE001
                pass
        else:
            d = abs(v - 0.5)
            strength = "strong" if d >= 0.35 else ("moderate" if d >= 0.2 else "faint")
        lean = "likely" if v >= LIKELY else ("unlikely" if v <= UNLIKELY else "unsure")
        return {"raw_p": round(p, 4), "value": round(v, 4), "calibrated": c is not None,
                "strength": strength, "lean": lean}
    except Exception:  # noqa: BLE001
        return None


def tool_line(group, s, loaded=True) -> str:
    what = TOOL_WHAT.get(group, group)
    lean = {"likely": "likely useful here", "unlikely": "unlikely to be needed", "unsure": "unsure"}[s["lean"]]
    tail = "" if loaded else "; not loaded this turn, select_tools %s loads it" % (CODE_GROUP if group in CODE_QUESTIONS else group)
    return "Gut: about %s -- %s (%s)%s" % (what, lean, s["strength"], tail)


def addr_line(name, s, astra=True) -> str:
    who = "you" if astra else name
    lean = {"likely": "likely", "unlikely": "unlikely", "unsure": "unsure"}[s["lean"]]
    return "Gut: about whether this message is for %s -- %s (%s)" % (who, lean, s["strength"])


def paper_line(s) -> str:
    lean = {"likely": "likely about what the search asks for", "unlikely": "unlikely to be about what the search asks for",
            "unsure": "unsure whether it is about what the search asks for"}[s["lean"]]
    return "      Gut: %s (%s)" % (lean, s["strength"])


# ------------------------------------------------------------------ log
def _log(rec) -> None:
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        path = os.path.join(LOG_DIR, "gut-%s.jsonl" % time.strftime("%Y%m%d"))
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
        stats["logged"] += 1
    except Exception:  # noqa: BLE001
        pass


def _shown_once(ctx, key, kind, where, s, wording, extra=None) -> None:
    """Log a shown line the first time this exact wording is shown for this context."""
    with _lock:
        rec = _shown.get(ctx)
        if rec is None:
            rec = _shown[ctx] = {"at": time.time(), "keys": {}}
        _shown.move_to_end(ctx)
        while len(_shown) > 300:
            _shown.popitem(last=False)
        if extra and extra.get("turn"):   # ASTRA_DECIDE_GUT_SOLO: so the outcome record carries the same tag
            rec["turn"] = extra["turn"]
        if extra and extra.get("group"):   # ack/agreed (log only): which family and which way each shown line leaned
            rec.setdefault("meta", {})[key] = {"group": extra["group"], "lean": s["lean"], "wording": wording}
        if rec["keys"].get(key) == wording:
            return
        rec["keys"][key] = wording
    _log({"ts": time.time(), "event": "shown", "type": kind, "where": where, "ctx": ctx, "key": key,
          "raw_p": s["raw_p"], "value": s["value"], "calibrated": s["calibrated"], "strength": s["strength"],
          "lean": s["lean"], "wording": wording, **(extra or {})})


def _shown_keys(ctx) -> Dict[str, str]:
    with _lock:
        rec = _shown.get(ctx)
        return dict(rec["keys"]) if rec else {}


# ------------------------------------------------------------------ hooks (each never raises, never waits)
def note_tool_text(text) -> None:
    """requested_tool_names saw this text (the shadow asked its tool questions about it)."""
    try:
        if not on():
            return
        with _lock:
            _texts[str(text or "")] = time.time()
            _texts.move_to_end(str(text or ""))
            while len(_texts) > 20:
                _texts.popitem(last=False)
    except Exception:  # noqa: BLE001
        pass


def tool_adds(text, names) -> set:
    """Extra tool names for a kind that PASSED calibration at calibrated P >= TOOL_P; never removes one.
    Nothing has passed yet, so this adds nothing until `decide_calib.py fit` says PASS."""
    out: set = set()
    try:
        note_tool_text(text)
        if not on():
            return out
        if code_on():
            _queue_code(text, names)
        import decide  # noqa: PLC0415
        import memory_agent  # noqa: PLC0415
        for group in decide.TOOL_QUESTIONS:
            rec = decide.peek(decide.tool_key(text, group))
            s = sense("tool:" + group, rec.get("p") if rec else None)
            if s and s["calibrated"] and s["value"] >= TOOL_P:
                out.update(memory_agent.TOOL_GROUPS.get(group) or ())
        out -= set(names or ())
    except Exception:  # noqa: BLE001
        return set()
    return out


def _queue_code(text, names) -> None:
    """ASTRA_DECIDE_GUT_CODE: queue the three code reads for `text` behind the tool reads (same slot, same text first,
    so the prompt cache does the batching). decide.shadow returns at once, dedupes, never raises."""
    import decide  # noqa: PLC0415
    have = set(names or ())
    for kind, what in CODE_QUESTIONS.items():
        decide.shadow(kind, str(text or "")[:3000], decide.Q_TOOL.format(what=what),
                      code=bool(have & CODE_TOOLS[kind]), key=decide.tool_key(text, kind), meta={"group": kind})


def solo_prefetch(user_text) -> None:
    """ASTRA_DECIDE_GUT_SOLO: memory_agent.run, start of a solo turn. Runs the same rule lookup her tool step runs
    later (requested_tool_names; its names are thrown away here) so the reads for this text are queued before
    memory, prompt and schema building rather than just before round 1. Changes nothing she is offered; the later
    identical queueing is deduped by decide.shadow. Never waits, never raises."""
    try:
        if not solo_on():
            return
        import memory_agent  # noqa: PLC0415
        memory_agent.requested_tool_names(str(user_text or ""), include_body=False)
        stats["prefetched"] = stats.get("prefetched", 0) + 1
    except Exception:  # noqa: BLE001
        pass


def _pending(user_text) -> bool:
    """True when this turn's reads were queued (decide.shadow saw the keys) and none has finished yet."""
    import decide  # noqa: PLC0415
    keys = [decide.tool_key(str(user_text or ""), g) for g in _groups()]
    with decide._lock:
        seen = any(k in decide._seen for k in keys)
        done = any(k in decide._values for k in keys)
    return seen and not done


def note_room(msg_id, author, candidates) -> None:
    """app._discord_room_block: the Discord message being answered and who it might be for."""
    try:
        if not on():
            return
        with _lock:
            _room.clear()
            _room.update({"mid": str(msg_id or ""), "author": str(author or ""),
                          "names": [c for c in dict.fromkeys(candidates or []) if c][:4], "at": time.time()})
    except Exception:  # noqa: BLE001
        pass


def _room_now() -> Optional[Dict[str, Any]]:
    with _lock:
        r = dict(_room)
    if not r.get("mid") or time.time() - float(r.get("at") or 0) > ROOM_TTL_S:
        return None
    try:
        import dialogue_context as _dlg  # noqa: PLC0415
        if not _dlg.is_discord():
            return None
    except Exception:  # noqa: BLE001
        return None
    return r


def _addr_lines(where) -> List[str]:
    r = _room_now()
    if not r:
        return []
    import decide  # noqa: PLC0415
    lines: List[str] = []
    others: List[Tuple[str, Dict[str, Any], str]] = []
    for name in r["names"]:
        key = decide.addr_key(r["mid"], name)
        rec = decide.peek(key)
        s = sense("addr", rec.get("p") if rec else None)
        if not s:
            continue
        if name == "Astra":
            line = addr_line(name, s, astra=True)
            lines.append(line)
            _shown_once("addr|%s" % r["mid"], key, "addr", where, s, line, {"name": name})
        elif s["lean"] == "likely":
            others.append((name, s, key))
    if len(others) == 1:   # one other name clearly leaned to; several would say nothing useful
        name, s, key = others[0]
        line = addr_line(name, s, astra=False)
        lines.append(line)
        _shown_once("addr|%s" % r["mid"], key, "addr", where, s, line, {"name": name})
    return lines


def _tool_lines(user_text, loaded_names, where, tag=None) -> List[str]:
    import decide  # noqa: PLC0415
    import memory_agent  # noqa: PLC0415
    now = time.time()
    with _lock:
        texts = [t for t, at in reversed(_texts.items()) if now - at <= TEXT_TTL_S]
    texts = [t for t in [str(user_text or "")] + texts if t]
    seen_text = None
    groups = _groups()
    for t in dict.fromkeys(texts):   # the turn's text first, then what requested_tool_names was given
        if any(decide.peek(decide.tool_key(t, g)) for g in groups):
            seen_text = t
            break
    if seen_text is None:
        return []
    ctx = "tool|%s" % decide.sha(seen_text)
    rows = []
    for group in groups:
        key = decide.tool_key(seen_text, group)
        rec = decide.peek(key)
        s = sense(_kind(group), rec.get("p") if rec else None)
        if s and s["lean"] != "unlikely":   # silence is the "no"; only a pull or an unsure is said
            rows.append((s["value"], group, key, s))
    rows.sort(key=lambda r: -r[0])
    loaded = set(loaded_names or ())
    lines = []
    for _, group, key, s in rows[:MAX_TOOL_LINES]:
        in_reach = bool(loaded & _tools_of(group))
        line = tool_line(group, s, loaded=in_reach)
        lines.append(line)
        _shown_once(ctx, key, group if group in CODE_QUESTIONS else "tool", where, s, line,
                    {"group": group, "loaded": in_reach, **(tag or {})})
    return lines


def tool_block(user_text, tools) -> str:
    """For the tool-phase system prompt: '' or '\\n' + HEADER + lines. Ready values only."""
    try:
        if not on():
            return ""
        names = []
        for t in tools or []:
            try:
                names.append(t["function"]["name"])
            except Exception:  # noqa: BLE001
                continue
        lines = _tool_lines(user_text, names, "tool_phase") + _addr_lines("tool_phase")
        if not lines:
            return ""
        stats["lines"] += len(lines)
        return "\n" + HEADER + "\n" + "\n".join("  " + ln for ln in lines) + "\n"
    except Exception:  # noqa: BLE001
        return ""


def solo_block(user_text, tools) -> str:
    """ASTRA_DECIDE_GUT_SOLO: tool_block for a solo turn. Tool lines only (no message is being answered, so
    no addressee line); same HEADER and wording; logged with "turn":"solo". Ready values only, never waits."""
    try:
        if not solo_on():
            return ""
        import decide  # noqa: PLC0415
        names = []
        for t in tools or []:
            try:
                names.append(t["function"]["name"])
            except Exception:  # noqa: BLE001
                continue
        lines = _tool_lines(user_text, names, "solo_tool_phase", {"turn": "solo"})
        if not lines and _pending(user_text):   # round 1: asked, nothing back yet -- the block is still there
            lines = [PENDING_LINE]
            _log({"ts": time.time(), "event": "pending", "type": "tool", "where": "solo_tool_phase",
                  "ctx": "tool|%s" % decide.sha(str(user_text or "")), "turn": "solo"})
        if not lines:
            return ""
        stats["lines"] += len(lines)
        return "\n" + HEADER + "\n" + "\n".join("  " + ln for ln in lines) + "\n"
    except Exception:  # noqa: BLE001
        return ""


def reply_block(user_text) -> str:
    """For the final reply's system prompt: the addressee sense only (tool senses belong to the tool phase)."""
    try:
        if not on():
            return ""
        lines = _addr_lines("reply")
        if not lines:
            return ""
        stats["lines"] += len(lines)
        return "\n" + HEADER + "\n" + "\n".join("  " + ln for ln in lines) + "\n"
    except Exception:  # noqa: BLE001
        return ""


def paper_lines(query, papers, lines) -> Optional[List[str]]:
    """A copy of the literature `lines` with one gut line under each paper title that has a ready value;
    None when there is nothing to add. Papers, order and the text of every line are unchanged."""
    try:
        if not on():
            return None
        import decide  # noqa: PLC0415
        q = " ".join(str(query or "").split())[:300]
        figs: Dict[int, Tuple[str, Dict[str, Any], str]] = {}
        for i, p in enumerate(papers or [], 1):
            key = decide.paper_key(q, p)
            rec = decide.peek(key)
            s = sense("paper", rec.get("p") if rec else None)
            if s:
                figs[i] = (key, s, paper_line(s))
        if not figs:
            return None
        out: List[str] = []
        for line in lines:
            out.append(line)
            for i, (key, s, pl) in figs.items():
                if line.startswith("  [%d] " % i):
                    out.append(pl)
        return out
    except Exception:  # noqa: BLE001
        return None


def papers_shown(query, papers, used_lines) -> None:
    """Log the paper senses that really went into the block (called only when it fit untrimmed)."""
    try:
        if not on():
            return
        import decide  # noqa: PLC0415
        q = " ".join(str(query or "").split())[:300]
        for i, p in enumerate(papers or [], 1):
            key = decide.paper_key(q, p)
            rec = decide.peek(key)
            s = sense("paper", rec.get("p") if rec else None)
            if s:
                _shown_once("paper|%s" % decide.sha(q), key, "paper", "literature", s, paper_line(s).strip(),
                            {"n": i, "title": str(p.get("title") or "")[:200], "doi": p.get("doi")})
    except Exception:  # noqa: BLE001
        pass


def turn_outcome(user_text, receipts, only_turn=None) -> None:
    """memory_agent.reply entry: what she did this turn, for each tool context a sense was shown in."""
    try:
        if not on():
            return
        import decide  # noqa: PLC0415
        import memory_agent  # noqa: PLC0415
        now = time.time()
        with _lock:
            texts = [t for t, at in _texts.items() if now - at <= TEXT_TTL_S]
        used, loaded, tried = [], [], []
        for r in list(receipts or []):
            if not isinstance(r, dict):
                continue
            name = str(memory_agent._tool_name(r) or "?")
            if name == "select_tools":
                loaded.append(str((r.get("arguments") or {}).get("group") or ""))
            elif r.get("success"):
                used.append(name)
            else:
                tried.append(name)   # ASTRA_GUT_TRACK only: calls that failed (unused while the switch is off)
        groups = sorted(g for g in _groups() if set(used) & _tools_of(g))
        for t in dict.fromkeys([str(user_text or "")] + texts):
            ctx = "tool|%s" % decide.sha(t)
            keys = _shown_keys(ctx)
            if not keys:
                continue
            with _lock:
                turn = (_shown.get(ctx) or {}).get("turn")
                meta = dict((_shown.get(ctx) or {}).get("meta") or {})
            if turn != only_turn:   # ASTRA_DECIDE_GUT_SOLO: a solo context gets its outcome at the end of the solo turn
                continue
            agreed = {k: agreed_of(meta.get(k), used) for k in sorted(keys)}
            _log({"ts": now, "event": "outcome", "type": "tool", "ctx": ctx, "shown_keys": sorted(keys),
                  "tools_used": used, "groups_used": groups, "select_tools": loaded, "agreed": agreed,
                  **({"turn": turn} if turn else {})})
            _stash_ack(user_text, ctx, {k: meta.get(k) for k in keys}, agreed, turn)
            _track_scores(decide, t, ctx, keys, used, tried, turn)
            stats["outcomes"] += 1
            with _lock:
                _shown.pop(ctx, None)
            with _lock:
                _texts.pop(t, None)
    except Exception:  # noqa: BLE001
        pass


def _track_scores(decide, text, ctx, keys, used, tried, turn) -> None:
    """ASTRA_GUT_TRACK: score every read of this context fairly (decide_track.score) and log it. Off: returns at once."""
    try:
        import decide_track  # noqa: PLC0415
        if not decide_track.on():
            return
        for group in _groups():
            key = decide.tool_key(text, group)
            rec = decide.peek(key)
            if not rec or rec.get("p") is None:
                continue
            fam = _tools_of(group)
            decide_track.record(_log, ctx, group, rec.get("p"), sum(1 for n in used if n in fam),
                                sum(1 for n in tried if n in fam), [n for n in tried if n in fam], turn,
                                shown=key in keys)
    except Exception:  # noqa: BLE001
        pass


# ------------------------------------------------------------------ acknowledged / agreed (log only, observational)
# Jasper (27 Oct 2026): does she acknowledge the hunch and factor it in? Nothing here changes a prompt or a choice.
# agreed:       likely useful -> she used a tool of that family this turn (True/False); unsure -> None (n/a);
#               unlikely lines are never shown, so never judged.
# acknowledged: her own words this turn (the final text of the turn, plus the string arguments of her own tool
#               calls, e.g. a reason question or a notebook entry) have a hunch word (HUNCH_RE) within ACK_NEAR chars
#               of a word naming that line's family (FAMILY_WORDS, or one of its tool names). "makes sense" and
#               "sense of" are not hunch words. The matched snippet (<= SNIPPET_MAX chars) is stored.
#               hunch_word_seen: a hunch word anywhere in her words, family named or not (for auditing the rule).
HUNCH_RE = re.compile(r"\b(?:gut|hunch(?:es)?|instinct(?:s|ive|ively)?|intuition|sense)\b"
                      r"(?<!\bmakes sense)(?<!\bmake sense)(?<!\bmade sense)(?<!\bmaking sense)(?!\s+of\b)", re.I)
FAMILY_WORDS = {
    "web": r"web|search(?:es|ed|ing)?|internet|online|url|page",
    "paint": r"paint(?:s|ed|ing)?|canvas",
    "notebooks": r"notebooks?|activit(?:y|ies)",
    "game": r"games?",
    "interests": r"interests?",
    "learning": r"training|adapters?|learning",
    "camera": r"camera|room",
    "code_read": r"read(?:ing)? (?:a |the )?files?|files?",
    "code_write": r"writ(?:e|ing) (?:a |the )?files?|edit(?:s|ed|ing)?|patch(?:es|ed|ing)?|files?",
    "code_run": r"python|scripts?|run(?:ning)? (?:it|the|a)\b|code",
}
ACK_NEAR = 80
SNIPPET_MAX = 120
_acks: "collections.OrderedDict[str, Dict[str, Any]]" = collections.OrderedDict()   # sha(user_text) -> outcomes to ack


def agreed_of(meta, used) -> Optional[bool]:
    """likely -> she used that family (True/False); unsure, unknown -> None."""
    if not meta or meta.get("lean") != "likely":
        return None
    return bool(set(used or ()) & _tools_of(meta.get("group")))


def _family_re(group):
    import memory_agent  # noqa: PLC0415
    words = [FAMILY_WORDS.get(group) or re.escape(str(group))]
    for name in sorted(_tools_of(group)):
        words += [re.escape(name), re.escape(name.replace("_", " "))]
    return re.compile(r"\b(?:%s)\b" % "|".join(words), re.I)


def ack_of(group, words) -> Dict[str, Any]:
    """{acknowledged, snippet, hunch_word_seen} for one shown family in her words. Never raises."""
    words = str(words or "")
    hunches = list(HUNCH_RE.finditer(words))
    out = {"acknowledged": False, "snippet": None, "hunch_word_seen": bool(hunches)}
    if not hunches or not group:
        return out
    fam = list(_family_re(group).finditer(words))
    for h in hunches:
        for f in fam:
            if f.start() - h.end() <= ACK_NEAR and h.start() - f.end() <= ACK_NEAR:
                a, b = min(h.start(), f.start()), max(h.end(), f.end())
                pad = max(0, (SNIPPET_MAX - (b - a)) // 2)
                a, b = max(0, a - pad), min(len(words), b + pad)
                out.update(acknowledged=True, snippet=words[a:b][:SNIPPET_MAX])
                return out
    return out


def _her_words(result) -> str:
    """The final text of her turn plus the string arguments of her own tool calls (her words, not tool output)."""
    if not isinstance(result, tuple) or not result:
        return str(result or "")
    parts = [str(result[0] or "")]
    for r in (result[1] if len(result) > 1 and isinstance(result[1], list) else []):
        if not isinstance(r, dict):
            continue
        for src in (r.get("tool_arguments"), r.get("arguments")):
            if isinstance(src, dict):
                parts += [v for k, v in src.items() if isinstance(v, str) and k != "action"]
    return "\n".join(p for p in parts if p)


def _stash_ack(user_text, ctx, meta, agreed, turn) -> None:
    import decide  # noqa: PLC0415
    with _lock:
        _acks.setdefault(decide.sha(str(user_text or "")), {"at": time.time(), "ctxs": []})["ctxs"].append(
            {"ctx": ctx, "meta": meta, "agreed": agreed, "turn": turn})
        while len(_acks) > 300:
            _acks.popitem(last=False)


def turn_ack(user_text, result) -> None:
    """memory_agent.run, end of every turn (chat or solo): one "ack" record per shown line whose outcome was logged
    this turn, joined on ctx + key. Log only; never raises, never waits."""
    try:
        if not on():
            return
        import decide  # noqa: PLC0415
        with _lock:
            rec = _acks.pop(decide.sha(str(user_text or "")), None)
        if not rec or time.time() - rec["at"] > TEXT_TTL_S:
            return
        words = _her_words(result)
        for c in rec["ctxs"]:
            for key in sorted(c["meta"]):
                m = c["meta"][key] or {}
                a = ack_of(m.get("group"), words)
                _log({"ts": time.time(), "event": "ack", "type": "tool", "ctx": c["ctx"], "key": key,
                      "group": m.get("group"), "lean": m.get("lean"), "agreed": c["agreed"].get(key), **a,
                      "words_chars": len(words), **({"turn": c["turn"]} if c["turn"] else {})})
    except Exception:  # noqa: BLE001
        pass


def solo_outcome(user_text, result) -> None:
    """ASTRA_DECIDE_GUT_SOLO: memory_agent.run, end of a solo turn (a solo turn that stops with finish_task
    returns without reply(), so reply's turn_outcome never sees it). What she did, for the solo senses shown. Log only."""
    try:
        if not solo_on():
            return
        receipts = result[1] if isinstance(result, tuple) and len(result) > 1 else []
        turn_outcome(user_text, receipts if isinstance(receipts, list) else [], only_turn="solo")
    except Exception:  # noqa: BLE001
        pass


def addr_outcome(msg_id, answered) -> None:
    """app.api_discord_inbound, after her turn: whether she answered the message a sense was shown for."""
    try:
        if not on():
            return
        ctx = "addr|%s" % msg_id
        keys = _shown_keys(ctx)
        if keys:
            _log({"ts": time.time(), "event": "outcome", "type": "addr", "ctx": ctx, "shown_keys": sorted(keys),
                  "answered": bool(answered)})
            stats["outcomes"] += 1
            with _lock:
                _shown.pop(ctx, None)
        with _lock:
            if _room.get("mid") == str(msg_id):
                _room.clear()
    except Exception:  # noqa: BLE001
        pass


# ------------------------------------------------------------------ report
def _read(prefix, days):
    out = []
    cut = time.time() - days * 86400
    try:
        names = sorted(f for f in os.listdir(LOG_DIR) if f.startswith(prefix) and f.endswith(".jsonl"))
    except OSError:
        return out
    for f in names:
        with open(os.path.join(LOG_DIR, f), encoding="utf-8") as fh:
            for line in fh:
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                if float(d.get("ts") or 0) >= cut:
                    out.append(d)
    return out


def report(days=7.0) -> Dict[str, Any]:
    gut = _read("gut-", days)
    shadow = {d.get("key"): d for d in _read("shadow-", days) if d.get("key")}
    shown = [d for d in gut if d.get("event") == "shown"]
    outs = {}
    for d in gut:
        if d.get("event") == "outcome":
            outs[d.get("ctx")] = d
    by: Dict[str, Dict[str, Any]] = {}
    for d in shown:
        k = d.get("type")
        b = by.setdefault(k, {"shown": 0, "untested": 0, "lean": collections.Counter(), "with_outcome": 0,
                              "followed": 0, "shadow_code": 0})
        b["shown"] += 1
        b["untested"] += 0 if d.get("calibrated") else 1
        b["lean"][d.get("lean")] += 1
        o = outs.get(d.get("ctx"))
        if o:
            b["with_outcome"] += 1
            if k == "tool" and d.get("group") in (o.get("groups_used") or []):
                b["followed"] += 1
            if k == "addr" and d.get("name") == "Astra" and o.get("answered") == (d.get("lean") == "likely"):
                b["followed"] += 1
        if (shadow.get(d.get("key")) or {}).get("code") is not None:
            b["shadow_code"] += 1
    for b in by.values():
        b["lean"] = dict(b["lean"])
    acks: Dict[str, Dict[str, int]] = {}   # per family (and solo/chat): did she name it, did her choice match it
    for d in gut:
        if d.get("event") == "ack":
            a = acks.setdefault("%s|%s" % (d.get("group"), d.get("turn") or "chat"),
                                {"lines": 0, "acknowledged": 0, "agreed": 0, "disagreed": 0, "n/a": 0})
            a["lines"] += 1
            a["acknowledged"] += 1 if d.get("acknowledged") else 0
            a[{True: "agreed", False: "disagreed"}.get(d.get("agreed"), "n/a")] += 1
    return {"days": days, "lines_shown": len(shown), "outcomes": len(outs), "by_type": by, "acks": acks}


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] != "report":
        print(__doc__)
        return 2
    days = float(argv[1]) if len(argv) > 1 else 7.0
    print(json.dumps(report(days), indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
