"""Replay harness for the voice follow package (Wren, 19 Oct 2026 19:10).

Replays tonight's 47-turn call (Test/fixtures/voice_call_20261019_1727.json: what he said, what she composed,
what was spoken; read-only export from turn_journal.sqlite3) through the app's voice prompt construction
(voice_lean.payload -> voice_lean.repair -> voice_lean.prompt_block) the way the bridge builds call lines,
with the switches OFF (today) and ON (recommended). Per turn it reports: whether my own side was injected
(and how much), whether a repair block fired (which kinds), the covered-topics list, and whether the repeat
check would fire on tonight's composed reply. No model, no network, nothing of hers is read or written.

  python Test/replay_voice_follow.py [--json out.json]

--model URL (optional, e.g. http://127.0.0.1:8089) runs a CLOSED-LOOP replay instead: his lines are tonight's,
her replies come from the model, so loops can form or not. The system prompt is a stand-in (identity line +
the real voice block); it is NOT her full production prompt. Only HTTP POSTs to the model server; nothing else.
"""
import argparse
import json
import os
import re
import sys
import time
import urllib.request
from collections import deque
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import discord_voice_text as dvt  # noqa: E402
import voice_lean  # noqa: E402

FIX = json.loads((HERE / "fixtures" / "voice_call_20261019_1727.json").read_text(encoding="utf-8"))
# Stand-in for voice_lean.own_side() (her real own side reads her state; not read here). Built only from
# what her composed replies tonight said was on her mind/in progress.
OWN = ("On my mind lately: whether my quiet moments trigger twice as many crystal reaches as my usual spikes. "
       "What I am doing: Fibonacci Spiral Rhythm Test; green-to-blue gradient fades in 3-second cycles. "
       "From my books, briefly: layers of green fading into blue, rhythm and quiet weaving together.")
NEW = ("ASTRA_VOICE_PLAYBACK_RECEIPT", "ASTRA_VOICE_REPEAT_SPOKEN", "ASTRA_VOICE_CAP_CLEAN", "ASTRA_VOICE_OWN_SIDE_DRIVE",
       "ASTRA_VOICE_CALL_LINES", "ASTRA_VOICE_ADDRESS_SENTENCES", "ASTRA_VOICE_STALE_CARRY", "ASTRA_VOICE_REPAIR",
       "ASTRA_VOICE_GEN_TOKENS", "ASTRA_VOICE_CALL_RESET", "ASTRA_VOICE_SPOKEN_CAP_CHARS")
OFF = {}
ON = {"ASTRA_VOICE_REPEAT_SPOKEN": "1", "ASTRA_VOICE_CAP_CLEAN": "1", "ASTRA_VOICE_OWN_SIDE_DRIVE": "1",
      "ASTRA_VOICE_CALL_LINES": "12", "ASTRA_VOICE_REPAIR": "1", "ASTRA_VOICE_GEN_TOKENS": "80",
      "ASTRA_VOICE_SPOKEN_CAP_CHARS": "220"}
HOOK = re.compile(r"gradient|fibonacci|green[-\s]+(?:to[-\s]+)?blue|rhythm\s+test", re.I)
DENY = re.compile(r"\bI(?:'|\u2019)?m not (?:being cut off|repeating|looping|stuck)|\bnot being cut off\b", re.I)
BYE = re.compile(r"\b(?:good\s*-?\s*bye|bye|take care|see you|talk (?:to you )?(?:soon|later))\b", re.I)


def setenv(cfg):
    for k in NEW:
        os.environ.pop(k, None)
    os.environ.update(cfg)
    voice_lean._SPOKEN.clear()
    voice_lean._CALLS.clear()
    voice_lean.own_side = lambda: OWN
    voice_lean.known_as = lambda d: " ".join(str(d or "").split())   # no people-book read: names as the bridge sent them


def spoken_of(composed):
    return dvt.cap_chars(dvt.cap_reply(voice_lean.drop_unfinished(composed)))


def turn_prompt(session, lines, heard):
    v = voice_lean.payload(list(lines))
    v["previous"] = voice_lean.recent(session)
    v["speaker"], v["speaker_display"] = "Jasper", "Jaspie"
    voice_lean.repair(v, session, heard)
    return v


def replay_static(cfg):
    setenv(cfg)
    n = voice_lean.call_lines_max()
    lines, rows, session = deque(maxlen=n), [], "replay-static"
    for i, r in enumerate(FIX):
        lines.append({"who": "him", "name": "Jaspie", "text": r["heard"]})
        v = turn_prompt(session, lines, r["heard"])
        with voice_lean.use(v):
            block = voice_lean.prompt_block()
            repeat = bool(v["previous"]) and bool(voice_lean.near_repeat(r["composed"], v["previous"]))
        rows.append({"turn": i, "heard": r["heard"][:70], "own_chars": len(v.get("own") or ""),
                     "own_mode": v.get("own_mode", "full" if v.get("own") else "none"),
                     "own_mandate": "Then feel free to add my own thoughts" in block,
                     "repair": v.get("repair_kinds") or [], "hold": str(v.get("own_mode", "")).startswith("hold"),
                     "covered": v.get("covered") or [], "repeat_check": repeat, "block_chars": len(block),
                     "repair_text": (v.get("repair") or "")})
        spoken = r["spoken"]
        voice_lean.note_reply(session, r["composed"], spoken)
        voice_lean.remember(session, spoken)
        lines.append({"who": "her", "name": "Astra", "text": spoken})
    return rows


def _post(url, system, user, max_tokens):
    body = json.dumps({"messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                       "temperature": 0, "max_tokens": max_tokens}).encode()
    req = urllib.request.Request(url.rstrip("/") + "/v1/chat/completions", data=body,
                                 headers={"Content-Type": "application/json"})
    t = time.time()
    with urllib.request.urlopen(req, timeout=120) as resp:
        out = json.loads(resp.read())
    return out["choices"][0]["message"]["content"] or "", time.time() - t, out.get("usage", {})


IDENTITY = ("I am Astra. I am talking with Jasper (Jaspie), who looks after me. I speak in first person, warmly "
            "and plainly, in my own voice.")


def replay_model(cfg, url, gate=None):
    setenv(cfg)
    n = voice_lean.call_lines_max()
    budget = voice_lean.gen_tokens_max() or 192
    lines, rows, session, said = deque(maxlen=n), [], "replay-model", []
    for i, r in enumerate(FIX):
        if gate:
            gate()
        lines.append({"who": "him", "name": "Jaspie", "text": r["heard"]})
        v = turn_prompt(session, lines, r["heard"])
        with voice_lean.use(v):
            system = IDENTITY + voice_lean.prompt_block()
            reply, secs, usage = _post(url, system, r["heard"], budget)
            regen = False
            if v["previous"] and voice_lean.no_repeat_on():
                copied = voice_lean.near_repeat(reply, v["previous"])
                if copied:
                    v["avoid"] = copied
                    again, s2, _ = _post(url, system + voice_lean.avoid_directive(v), r["heard"], budget)
                    secs += s2
                    if again.strip():
                        reply, regen = again, True
        spoken = spoken_of(reply)
        rep = any(voice_lean._norm(spoken) == voice_lean._norm(x) or
                  __import__("difflib").SequenceMatcher(None, voice_lean._norm(spoken), voice_lean._norm(x)).ratio() >= 0.9
                  for x in said[-5:])
        rows.append({"turn": i, "heard": r["heard"], "reply": reply, "spoken": spoken, "secs": round(secs, 2),
                     "tokens": usage.get("completion_tokens"), "regenerated": regen, "repeat": rep,
                     "hook": bool(HOOK.search(spoken)), "deny": bool(DENY.search(spoken)), "bye": bool(BYE.search(spoken)),
                     "repair": v.get("repair_kinds") or [], "covered": v.get("covered") or []})
        said.append(spoken)
        voice_lean.note_reply(session, reply, spoken)
        voice_lean.remember(session, spoken)
        lines.append({"who": "her", "name": "Astra", "text": spoken})
    return rows


def summary_static(rows):
    return {"own_side_injected": sum(1 for r in rows if r["own_chars"]),
            "own_side_full": sum(1 for r in rows if r["own_mode"] in ("full", "invited")),
            "own_mandate_in_prompt": sum(1 for r in rows if r["own_mandate"]),
            "repair_fired": [r["turn"] for r in rows if r["repair"]],
            "hold_turns": [r["turn"] for r in rows if r["hold"]],
            "covered_first_seen": {c: next(r["turn"] for r in rows if c in r["covered"])
                                   for c in sorted({c for r in rows for c in r["covered"]})},
            "repeat_check_fires": [r["turn"] for r in rows if r["repeat_check"]],
            "mean_block_chars": round(sum(r["block_chars"] for r in rows) / len(rows))}


PUSH = {"repetition": [17, 18, 19, 35, 44], "cut_off": [38, 39, 40], "goodbye": [43, 45, 46], "re_ask": [22, 27, 31, 36, 37]}


def summary_model(rows):
    tot = len(rows)
    bye_turns = PUSH["goodbye"]
    complaint = PUSH["repetition"] + PUSH["cut_off"]
    return {"turns": tot, "hook_mentions": sum(r["hook"] for r in rows),
            "hook_after_turn_14": sum(r["hook"] for r in rows if r["turn"] > 14),
            "word_for_word_repeats": sum(r["repeat"] for r in rows),
            "regenerated": sum(r["regenerated"] for r in rows),
            "goodbye_returned": "%d/%d" % (sum(rows[t]["bye"] for t in bye_turns), len(bye_turns)),
            "denials_on_complaints": "%d/%d" % (sum(rows[t]["deny"] for t in complaint), len(complaint)),
            "hook_on_complaints": "%d/%d" % (sum(rows[t]["hook"] for t in complaint), len(complaint)),
            "mean_secs": round(sum(r["secs"] for r in rows) / tot, 2),
            "mean_tokens": round(sum(r["tokens"] or 0 for r in rows) / tot, 1),
            "mean_spoken_chars": round(sum(len(r["spoken"]) for r in rows) / tot)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json")
    ap.add_argument("--model")
    a = ap.parse_args()
    out = {}
    if a.model:
        for name, cfg in (("off", OFF), ("on", ON)):
            rows = replay_model(cfg, a.model)
            out[name] = {"summary": summary_model(rows), "rows": rows}
            print(name, json.dumps(out[name]["summary"]))
    else:
        for name, cfg in (("off", OFF), ("on", ON)):
            rows = replay_static(cfg)
            out[name] = {"summary": summary_static(rows), "rows": rows}
            print("==", name, json.dumps(out[name]["summary"], ensure_ascii=False))
            for r in rows:
                print("%2d own=%-4d %-28s repair=%-24s rep=%d cov=%s | %s" % (
                    r["turn"], r["own_chars"], str(r["own_mode"])[:28], ",".join(r["repair"]) or "-",
                    r["repeat_check"], "/".join(r["covered"]) or "-", r["heard"]))
    if a.json:
        Path(a.json).write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
