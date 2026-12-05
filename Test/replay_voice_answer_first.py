"""Replay of the 19 Oct voice calls at prompt / cap level (Wren, 19 Oct 2026 22:35, voice answer-first package).

No model, no network, nothing of hers is read: her own side, people book and model are stubs. For each turn of
Test/fixtures/voice_call_20261019_1727.json (47) and voice_call_20261019_2216.json (8) it runs what
discord_voice_api runs on a voice turn -- voice_lean.payload, repair, prompt_block, brain's check_and_rewrite
(with a stub model that returns nothing, so a needed rewrite is MARKED, not invented), drop_unfinished,
cap_chars(cap_reply(...)), remember, note_reply -- and prints/saves what would be spoken, the prompt block,
and the voice log lines. The DRAFT text is her real composed reply from that night; only the choice of what of
it is spoken, and the prompt she would get, are simulated.

    python Test/replay_voice_answer_first.py --root . --mode new --out replay_new.json
    --mode live : the 11 switches live since 19 Oct 20:52 (+ ASTRA_GROUP_ROSTER=1), new switches unset
    --mode new  : live + this package's switches (GEN_TOKENS 0, SPEAK_ANSWER, PLAIN_LINES, REPEAT_SHAPE, ABOUT_ME,
                  SPOKEN_CAP_CHARS 320)
    --mode none : every ASTRA_VOICE_* / ASTRA_GROUP_ROSTER switch unset
"""
import argparse
import json
import logging
import os
import sys
import types
from collections import deque
from pathlib import Path

LIVE = {"ASTRA_VOICE_PLAYBACK_RECEIPT": "1", "ASTRA_VOICE_REPEAT_SPOKEN": "1", "ASTRA_VOICE_SPOKEN_CAP_CHARS": "220",
        "ASTRA_VOICE_CAP_CLEAN": "1", "ASTRA_VOICE_OWN_SIDE_DRIVE": "1", "ASTRA_VOICE_CALL_LINES": "12",
        "ASTRA_VOICE_ADDRESS_SENTENCES": "1", "ASTRA_VOICE_STALE_CARRY": "1", "ASTRA_VOICE_REPAIR": "1",
        "ASTRA_VOICE_CALL_RESET": "1", "ASTRA_VOICE_GEN_TOKENS": "80", "ASTRA_VOICE_INVITE_PLAIN": "1",
        "ASTRA_VOICE_INVITE_SELF_STATE": "1", "ASTRA_VOICE_ROSTER_RENAME": "1", "ASTRA_GROUP_ROSTER": "1"}
NEW = dict(LIVE, ASTRA_VOICE_GEN_TOKENS="0", ASTRA_VOICE_SPEAK_ANSWER="1", ASTRA_VOICE_PLAIN_LINES="1",
           ASTRA_VOICE_REPEAT_SHAPE="1", ASTRA_VOICE_ABOUT_ME="1", ASTRA_VOICE_SPOKEN_CAP_CHARS="320")
OWN = ("On my mind lately: whether my quiet moments trigger twice as many crystal reaches. "
       "A question I am carrying: whether Claude ever tops twice any single other person's count in a month. "
       "What I am doing: Rhythm Test: Midpoint Alignment Verification; green-to-blue gradient fades.")


class _Rec(logging.Handler):
    def __init__(self):
        super().__init__()
        self.lines = []

    def emit(self, record):
        self.lines.append(record.getMessage())


def _stubs():
    for name, attrs in (("memory_agent", {"runtime_identity_context": lambda: ""}),
                        ("given_names", {"called": lambda n: n}),
                        ("people", {"resolve": lambda n: n})):
        sys.modules[name] = types.SimpleNamespace(**attrs)


class _Model:
    def __init__(self):
        self.calls = 0

    def query(self, *a, **k):
        self.calls += 1
        return ""


def replay(root, mode, fixtures):
    for k in list(os.environ):
        if k.startswith("ASTRA_VOICE_") or k == "ASTRA_GROUP_ROSTER":
            del os.environ[k]
    os.environ["ASTRA_LOG_BRIDGE"] = "0"
    os.environ.update({"live": LIVE, "new": NEW, "none": {}}[mode])
    sys.path.insert(0, str(root))
    _stubs()
    import voice_lean  # noqa: PLC0415
    from discord_voice_text import cap_chars, cap_reply  # noqa: PLC0415
    voice_lean.own_side = lambda: OWN
    rec = _Rec()
    lg = logging.getLogger("VOICE_LEAN")
    lg.addHandler(rec)
    lg.setLevel(logging.INFO)
    lg.propagate = False
    out = {}
    for fx in fixtures:
        rows = json.loads(Path(fx).read_text(encoding="utf-8"))
        session = Path(fx).stem
        lines, turns = deque(maxlen=voice_lean.call_lines_max()), []
        for r in rows:
            text = r.get("request") or r["heard"]
            lines.append({"who": "him", "name": "Jaspie", "text": r["heard"]})
            rec.lines.clear()
            v = voice_lean.payload(list(lines))
            v["previous"] = voice_lean.recent(session) if voice_lean.no_repeat_on() else []
            v["speaker"], v["speaker_display"] = "Jaspie", "Jaspie"
            if voice_lean.group_roster_on():
                v["roster"] = ["Jaspie"]
                v["said_reason"] = "they said my name"
            if voice_lean.repair_on():
                voice_lean.repair(v, session, text)
            model = _Model()
            with voice_lean.use(v):
                prompt = voice_lean.prompt_block()
                reply = voice_lean.check_and_rewrite(model, text, r["composed"])
            reply = str(reply or "").strip()
            if voice_lean.gen_tokens_max():
                reply = voice_lean.drop_unfinished(reply)
            spoken = cap_chars(cap_reply(reply))
            if voice_lean.no_repeat_on():
                voice_lean.remember(session, spoken)
            if voice_lean.repair_on():
                voice_lean.note_reply(session, reply, spoken)
            if r.get("played", True):
                lines.append({"who": "her", "name": "Astra", "text": spoken})
            turns.append({"turn": r["turn"], "heard": r["heard"], "spoken_that_night": r["spoken"], "spoken": spoken,
                          "rewrite_model_call_needed": model.calls > 0, "log": list(rec.lines), "prompt": prompt})
        out[session] = turns
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(Path(__file__).resolve().parents[1]))
    ap.add_argument("--mode", choices=("live", "new", "none"), default="new")
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    fx = Path(__file__).parent / "fixtures"
    res = replay(Path(a.root), a.mode, [fx / "voice_call_20261019_1727.json", fx / "voice_call_20261019_2216.json"])
    if a.out:
        Path(a.out).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    for call, turns in res.items():
        for t in turns:
            print(call, t["turn"], ("REWRITE " if t["rewrite_model_call_needed"] else "") + "| " + t["heard"][:60])
            print("    ->", t["spoken"])


if __name__ == "__main__":
    main()
