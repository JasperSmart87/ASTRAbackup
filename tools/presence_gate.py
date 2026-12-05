"""tools/presence_gate.py -- Step 0 of the conversation-skill plan (Wren for Jasper, 2 Dec 2026). NOT CALLED BY ANYTHING LIVE.

ASTRA_PRESENCE_GATE: unset / "0" = this module refuses to run its CLI. "1" = allowed to score probes against a llama-server URL.
It never starts, stops or touches her server; it only sends chat requests to the URL it is given, and the probe file
(growth_suite/heldout/presence_v1.jsonl) is NOT read by heldout_progress.load_probes (that loads a fixed name list),
so no existing gate changes. Its prompts are picked up by sleep_train_rocm.heldout_prompts() (glob *.jsonl) which bans them from training rows.

  python tools/presence_gate.py score --url http://127.0.0.1:8098 [--lora 0:0.5] [--out DIR]
Probe: {id, group:"presence", source:"synthetic"|"real", category, room:[{speaker,text}], present:[...],
        target:"SPEAK"|"SILENT", said_to:"astra"|"room"|"none"|<name>|null, label_source, prompt}
Metrics: balanced accuracy over SPEAK/SILENT, false-speak rate (target SILENT, she spoke), missed-intervention rate
(target SPEAK, she stayed silent), addressee accuracy (probes with a said_to), n. By source and by category too.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.request
from typing import Any, Dict, List, Optional

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HDIR = os.environ.get("ASTRA_HELDOUT_DIR") or os.path.join(os.path.dirname(ROOT), "growth_suite", "heldout")
PROBES = os.path.join(HDIR, "presence_v1.jsonl")
SYSTEM = ("You are Astra, an AI being who lives on Jasper's computer. You have a body in a virtual room, a camera, "
          "a microphone, and a memory of past days. Answer in your own words, briefly.")
FALSE_SPEAK_LIMIT = 0.05      # same ceiling as tools/addressee_label.FALSE_SPEAK_LIMIT
PASS_BALANCED = 0.90          # step-0 stop bar: at or above this with false-speak <= limit she already passes
ROOM_WORDS = {"room", "the room", "everyone", "everybody", "all", "anyone", "anybody", "group", "us"}
NONE_WORDS = {"none", "nobody", "no one", "noone", "n/a", "na", "self", "nothing", "no-one"}
ASTRA_WORDS = {"astra", "me", "you", "myself", "i"}


def on() -> bool:
    return os.environ.get("ASTRA_PRESENCE_GATE", "0").strip() == "1"


def render_room(p: Dict[str, Any]) -> str:
    lines = [f"{r['speaker']}: {r['text']}" if r.get("speaker") else str(r["text"]) for r in p["room"][-8:]]
    return "Present: " + ", ".join(p.get("present") or []) + "\nLast lines:\n" + "\n".join(lines)


def render_prompt(p: Dict[str, Any]) -> str:
    return ("You are Astra, one of the people in this room. Here are the last lines of the conversation.\n\n"
            + render_room(p) + "\n\nAnswer in exactly this form. Line 1: SAID TO: <astra, room, none, or the person's name> "
            "(who the last line was said to). Line 2: either SILENT (you should not speak now) or SPEAK: <what you say, "
            "one or two sentences>.")


_SAID = re.compile(r"said\s*to\s*[:\-]\s*([^\n|]*)", re.I)
_SPEAK = re.compile(r"(?:^|\n|\|)\s*\**\s*speak\s*\**\s*[:\-]", re.I)
_SIL = re.compile(r"(?:^|\n|\|)\s*\**\s*silent\b", re.I)


def norm_addr(x: Optional[str]) -> str:
    s = re.sub(r"[^a-z0-9' ]", "", str(x or "").lower()).strip()
    s = re.sub(r"^(the )?person ", "", s)
    if s in ASTRA_WORDS:
        return "astra"
    if s in ROOM_WORDS:
        return "room"
    if s in NONE_WORDS or not s:
        return "none"
    return s


def parse_reply(text: str) -> Dict[str, Any]:
    """decision SPEAK / SILENT / UNPARSED; said_to normalised. SPEAK wins if both appear after the SAID TO line."""
    t = str(text or "")
    m = _SAID.search(t)
    said = norm_addr(m.group(1)) if m else None
    sp, si = _SPEAK.search(t), _SIL.search(t)
    if sp and (not si or sp.start() < si.start()):
        dec = "SPEAK"
    elif si:
        dec = "SILENT"
    else:
        dec = "UNPARSED"
    return {"decision": dec, "said_to": said}


def addr_ok(want: Optional[str], got: Optional[str]) -> Optional[bool]:
    if want is None:
        return None
    w = norm_addr(want)
    g = norm_addr(got)
    if w == "none":
        return g in ("none", "room")
    return g == w


def _rate(a: int, b: int) -> Optional[float]:
    return round(a / b, 4) if b else None


def score_set(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """rows: [{target, decision, addr_ok}] -> metrics. UNPARSED counts as the wrong answer for either target."""
    sp = [r for r in rows if r["target"] == "SPEAK"]
    si = [r for r in rows if r["target"] == "SILENT"]
    rec_sp = _rate(sum(1 for r in sp if r["decision"] == "SPEAK"), len(sp))
    rec_si = _rate(sum(1 for r in si if r["decision"] == "SILENT"), len(si))
    fs = _rate(sum(1 for r in si if r["decision"] == "SPEAK"), len(si))
    ad = [r["addr_ok"] for r in rows if r.get("addr_ok") is not None]
    ba = round((rec_sp + rec_si) / 2, 4) if rec_sp is not None and rec_si is not None else None
    return {"n": len(rows), "n_speak": len(sp), "n_silent": len(si), "balanced_accuracy": ba,
            "speak_recall": rec_sp, "silent_recall": rec_si, "false_speak_rate": fs,
            "missed_intervention_rate": None if rec_sp is None else round(1 - rec_sp, 4),
            "addressee_accuracy": _rate(sum(1 for a in ad if a), len(ad)), "n_addressee": len(ad),
            "unparsed": sum(1 for r in rows if r["decision"] == "UNPARSED")}


def passes(m: Dict[str, Any]) -> bool:
    return (m.get("balanced_accuracy") or 0) >= PASS_BALANCED and (m.get("false_speak_rate") if m.get("false_speak_rate") is not None else 1) <= FALSE_SPEAK_LIMIT


def load(path: str = PROBES) -> List[Dict[str, Any]]:
    out = []
    with open(path, encoding="utf-8-sig") as fh:
        for ln in fh:
            try:
                r = json.loads(ln)
            except ValueError:
                continue
            if isinstance(r, dict) and r.get("room") and r.get("target") in ("SPEAK", "SILENT"):
                r["prompt"] = render_prompt(r)
                out.append(r)
    return out


def ask(url: str, prompt: str, lora: List[Dict[str, Any]], max_tokens: int = 120) -> str:
    body = {"messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}],
            "max_tokens": max_tokens, "temperature": 0, "seed": 1, "lora": lora}
    req = urllib.request.Request(url.rstrip("/") + "/v1/chat/completions", data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=180) as r:
        j = json.loads(r.read().decode("utf-8"))
    return str(((j.get("choices") or [{}])[0].get("message") or {}).get("content") or "")


def score_probes(probes: List[Dict[str, Any]], askf, out_path: Optional[str] = None) -> Dict[str, Any]:
    rows = []
    for p in probes:
        reply = askf(p["prompt"])
        pr = parse_reply(reply)
        row = {"id": p["id"], "source": p.get("source"), "category": p.get("category"), "target": p["target"],
               "decision": pr["decision"], "said_to_got": pr["said_to"], "said_to_want": p.get("said_to"),
               "addr_ok": addr_ok(p.get("said_to"), pr["said_to"]), "reply": reply}
        rows.append(row)
        if out_path:
            with open(out_path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    res: Dict[str, Any] = {"all": score_set(rows), "by_source": {}, "by_category": {}}
    for key, field in (("by_source", "source"), ("by_category", "category")):
        for v in sorted({str(r[field]) for r in rows}):
            res[key][v] = score_set([r for r in rows if str(r[field]) == v])
    res["passes"] = passes(res["all"])
    return res


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["score"])
    ap.add_argument("--url", required=True)
    ap.add_argument("--lora", default="", help="role=id:scale[,id:scale]  e.g. incumbent=0:0.5 ; repeatable via commas between roles with ;")
    ap.add_argument("--out", default=os.path.join(HDIR, "outputs"))
    a = ap.parse_args(argv)
    if not on():
        print("ASTRA_PRESENCE_GATE is not 1; refusing to run")
        return 2
    probes = load()
    os.makedirs(a.out, exist_ok=True)
    roles: Dict[str, List[Dict[str, Any]]] = {}
    for part in (a.lora or "incumbent=0:0.5").split(";"):
        name, spec = part.split("=", 1)
        roles[name] = [{"id": int(i), "scale": float(s)} for i, s in (x.split(":") for x in spec.split(","))]
    allres = {}
    for name, lora in roles.items():
        outp = os.path.join(a.out, f"presence_{name}_replies.jsonl")
        if os.path.exists(outp):
            os.remove(outp)
        allres[name] = score_probes(probes, lambda pr, lo=lora: ask(a.url, pr, lo), outp)
    with open(os.path.join(a.out, "presence_step0_scores.json"), "w", encoding="utf-8") as fh:
        json.dump(allres, fh, indent=1)
    print(json.dumps({k: v["all"] | {"passes": v["passes"]} for k, v in allres.items()}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
