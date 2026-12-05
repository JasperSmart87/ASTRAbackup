"""tools/addressee_label.py -- fix176 (Wren for Jasper, 30 Nov 2026). Who was a line said TO: labels and log-only scoring.

Reads logs only. Never changes Astra's state, prompt or decisions; never run by her. (No runtime switch is needed
for that reason; the live rule stays under ASTRA_ROOM_ADDRESSEE as before.)

  python tools/addressee_label.py export            build the item list (data/addressee_labels/items.jsonl):
        discord  every inbox line, with a STRUCTURAL label where Discord says it outright:
                 a = a DM, an @mention of her, or a reply to her message;  n = a reply to someone else, or
                 @mentions of others and not her;  none = Discord does not say (left for a hand label)
        room     every room_addressee shadow row (ASTRA_ROOM_ADDRESSEE=shadow or 1), joined to the words in
                 conversations.jsonl by time and text hash, with the 4 lines before it as fixed context
  python tools/addressee_label.py label [--pass 1|2] [--source room|discord|all] [--limit N]
        one key per line:  a = said to Astra   n = not to her   ? = ambiguous   s = skip   b = back   q = quit
        pass 2 shows the same items in a different fixed order, for Jasper's agreement with himself (kappa).
  python tools/addressee_label.py score             the rule against the labels (log only):
        per source: confusion, FALSE-SPEAK rate (rule says 'me' when the label is n) -- the number that must stay
        under its limit -- miss rate, ambiguous handling (staying quiet / unclear counts as correct), and pass-1 vs
        pass-2 Cohen kappa. If kappa < 0.6 the report says so and scores only items where both passes agree.
Labels: data/addressee_labels/labels.jsonl {key, label, pass, at}. Report: data/addressee_labels/score.json.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import sys
import time
from typing import Any, Dict, Iterable, List, Optional

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.environ.get("ASTRA_ADDRESSEE_LABEL_DIR", os.path.join(ROOT, "data", "addressee_labels"))
ITEMS = os.path.join(OUT, "items.jsonl")
LABELS = os.path.join(OUT, "labels.jsonl")
SCORE = os.path.join(OUT, "score.json")
CONTEXT_LINES = 4
JOIN_S = 20.0
KAPPA_MIN = 0.6
FALSE_SPEAK_LIMIT = 0.05      # the agreed ceiling; never widened by this tool
KEYS = {"a": "a", "n": "n", "?": "?"}


def _jsonl(path: str) -> List[Dict[str, Any]]:
    out = []
    try:
        with open(path, encoding="utf-8-sig") as fh:
            for ln in fh:
                try:
                    r = json.loads(ln)
                    if isinstance(r, dict):
                        out.append(r)
                except ValueError:
                    continue
    except OSError:
        pass
    return out


def _sha8(text: Any) -> str:
    return hashlib.sha256(str(text or "").encode("utf-8")).hexdigest()[:8]


def structural(row: Dict[str, Any]) -> Optional[str]:
    """What Discord itself says about a line's addressee, or None."""
    if row.get("is_dm") or row.get("mentions_me") or str(row.get("reply_to_author") or "") == "me":
        return "a"
    if str(row.get("reply_to_author") or "") not in ("", "me"):
        return "n"
    if row.get("mentions"):
        return "n"
    return None


def discord_items(rows: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    rows = sorted([r for r in rows if r.get("id") and r.get("text") and not r.get("is_bot")],
                  key=lambda r: float(r.get("ts") or 0))
    by_chan: Dict[str, List[Dict[str, Any]]] = {}
    out = []
    for r in rows:
        ch = str(r.get("channel_id") or r.get("channel") or "")
        prev = by_chan.setdefault(ch, [])
        out.append({"key": "discord:" + str(r["id"]), "source": "discord", "at": float(r.get("ts") or 0),
                    "speaker": r.get("author"), "text": str(r.get("text"))[:600],
                    "context": [f"{p.get('author')}: {str(p.get('text'))[:200]}" for p in prev[-CONTEXT_LINES:]],
                    "where": ("DM" if r.get("is_dm") else "#" + str(r.get("channel") or "?")),
                    "structural": structural(r), "mentions": r.get("mentions") or []})
        prev.append(r)
    return out


def room_items(shadow: Iterable[Dict[str, Any]], convo: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    convo = sorted(convo, key=lambda r: float(r.get("at") or 0))
    users = [(i, r) for i, r in enumerate(convo) if str(r.get("sender")) == "user"]
    out = []
    for s in shadow:
        at = float(s.get("at") or 0)
        hit = None
        for i, r in users:
            if abs(float(r.get("at") or 0) - at) <= JOIN_S and _sha8(r.get("text")) == s.get("text_sha8"):
                hit = (i, r)
                break
        if hit is None:
            continue
        i, r = hit
        ctx = convo[max(0, i - CONTEXT_LINES):i]
        out.append({"key": f"room:{at:.3f}:{s.get('text_sha8')}", "source": "room", "at": at,
                    "speaker": r.get("speaker"), "text": str(r.get("text"))[:600],
                    "context": [f"{c.get('speaker') or c.get('sender')}: {str(c.get('text'))[:200]}" for c in ctx],
                    "where": "room", "structural": None,
                    "rule": {"said_to": s.get("said_to"), "band": s.get("band"), "confidence": s.get("confidence")}})
    return out


def rule_for_text(item: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The words-only rule (room_addressee.judge, no camera) on a Discord line. None when it cannot run here."""
    try:
        sys.path.insert(0, ROOT)
        import room_addressee as ra  # noqa: PLC0415
        lines = []
        j = ra.judge(item["text"], speaker=item.get("speaker"), face=None, now=item["at"], lines=lines,
                     present_names=[m for m in item.get("mentions") or []])
        return {"said_to": j.get("said_to"), "band": j.get("band"), "confidence": j.get("confidence")}
    except Exception:  # noqa: BLE001
        return None


def export(args) -> int:
    os.makedirs(OUT, exist_ok=True)
    inbox = _jsonl(os.path.join(ROOT, "astra_workspace", "discord", "inbox.jsonl"))
    seen, uniq = set(), []
    for r in inbox:
        if r.get("id") in seen:
            continue
        seen.add(r.get("id"))
        uniq.append(r)
    items = discord_items(uniq)
    for it in items:
        it["rule"] = rule_for_text(it)
    shadow = _jsonl(os.environ.get("ASTRA_ROOM_ADDRESSEE_PATH", os.path.join(ROOT, "room_addressee.jsonl")))
    convo = _jsonl(os.path.join(ROOT, "conversations.jsonl"))
    items += room_items(shadow, convo)
    try:   # fix178: each turn of a multi-speaker room utterance, from the voice map
        sys.path.insert(0, ROOT)
        import voice_map as _vm  # noqa: PLC0415
        _turns = _vm.label_items()
        for it in _turns:
            it["rule"] = rule_for_text(it)
        items += _turns
    except Exception:  # noqa: BLE001
        pass
    with open(ITEMS, "w", encoding="utf-8") as fh:
        for it in items:
            fh.write(json.dumps(it, ensure_ascii=False) + "\n")
    n_struct = sum(1 for i in items if i["structural"])
    print(f"{len(items)} items ({sum(1 for i in items if i['source'] == 'discord')} discord, "
          f"{n_struct} with a structural label; {sum(1 for i in items if i['source'] == 'room')} room) -> {ITEMS}")
    return 0


def _getkey() -> str:
    try:
        import msvcrt  # noqa: PLC0415
        ch = msvcrt.getwch()
        return ch.lower()
    except ImportError:
        s = input("> ").strip().lower()
        return s[:1] if s else ""


def _labels() -> List[Dict[str, Any]]:
    return _jsonl(LABELS)


def label(args, getkey=_getkey, write=print) -> int:
    items = [i for i in _jsonl(ITEMS) if args.source in ("all", i["source"])]
    done = {(l["key"], l.get("pass")) for l in _labels()}
    todo = [i for i in items if (i["key"], args.pass_) not in done and not (i["structural"] and args.source != "discord")]
    random.Random(176 + args.pass_).shuffle(todo)
    todo = todo[: args.limit] if args.limit else todo
    os.makedirs(OUT, exist_ok=True)
    i, history = 0, []
    while i < len(todo):
        it = todo[i]
        write("\n" + "-" * 60 + f"\n[{i + 1}/{len(todo)}] {it['where']}  {time.strftime('%d %b %H:%M', time.localtime(it['at']))}")
        for c in it["context"]:
            write("   " + c)
        write(f">> {it.get('speaker') or 'someone'}: {it['text']}")
        write("a = to Astra   n = not to her   ? = ambiguous   s = skip   b = back   q = quit")
        k = getkey()
        if k == "q":
            break
        if k == "b" and history:
            i = history.pop()
            continue
        if k == "s":
            history.append(i)
            i += 1
            continue
        if k not in KEYS:
            continue
        with open(LABELS, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"key": it["key"], "label": KEYS[k], "pass": args.pass_, "at": round(time.time(), 3)}) + "\n")
        history.append(i)
        i += 1
    write(f"labels saved to {LABELS}")
    return 0


def kappa(pairs: List[tuple]) -> Optional[float]:
    if not pairs:
        return None
    cats = sorted({a for a, _ in pairs} | {b for _, b in pairs})
    n = len(pairs)
    po = sum(1 for a, b in pairs if a == b) / n
    pe = sum((sum(1 for a, _ in pairs if a == c) / n) * (sum(1 for _, b in pairs if b == c) / n) for c in cats)
    return round((po - pe) / (1 - pe), 3) if pe < 1 else 1.0


def _rule_says(rule: Optional[Dict[str, Any]]) -> Optional[str]:
    if not rule or not rule.get("said_to"):
        return None
    st = str(rule["said_to"])
    if st == "me":
        return "a"
    if st == "unclear":
        return "?"
    return "n"


def score_items(items: List[Dict[str, Any]], labels: List[Dict[str, Any]]) -> Dict[str, Any]:
    p1 = {l["key"]: l["label"] for l in labels if l.get("pass") == 1}
    p2 = {l["key"]: l["label"] for l in labels if l.get("pass") == 2}
    both = [(p1[k], p2[k]) for k in p1 if k in p2]
    k12 = kappa(both)
    agree_only = k12 is not None and k12 < KAPPA_MIN
    report: Dict[str, Any] = {"at": round(time.time(), 3), "self_kappa": k12, "kappa_pairs": len(both),
                              "kappa_rule": (f"kappa {k12} < {KAPPA_MIN}: scoring only items where both passes agree; "
                                             "tighten definitions before relying on these numbers") if agree_only else None,
                              "false_speak_limit": FALSE_SPEAK_LIMIT, "sources": {}}
    for src in ("discord", "room"):
        conf: Dict[str, Dict[str, int]] = {}
        n = fs = miss = amb_ok = amb = to_her = not_her = 0
        for it in items:
            if it["source"] != src:
                continue
            truth, how = None, None
            if it.get("structural"):
                truth, how = it["structural"], "structural"
            elif it["key"] in p1:
                if agree_only and (it["key"] not in p2 or p2[it["key"]] != p1[it["key"]]):
                    continue
                truth, how = p1[it["key"]], "hand"
            said = _rule_says(it.get("rule"))
            if truth is None or said is None:
                continue
            n += 1
            conf.setdefault(truth, {}).setdefault(said, 0)
            conf[truth][said] += 1
            if truth == "n":
                not_her += 1
                fs += said == "a"
            elif truth == "a":
                to_her += 1
                miss += said != "a"
            else:
                amb += 1
                amb_ok += said in ("?", "n")    # staying quiet or 'was that for me?' is correct on ambiguous
        report["sources"][src] = {
            "scored": n, "confusion(label->rule)": conf,
            "false_speak_rate": round(fs / not_her, 3) if not_her else None,
            "false_speak_over_limit": (fs / not_her > FALSE_SPEAK_LIMIT) if not_her else None,
            "miss_rate": round(miss / to_her, 3) if to_her else None,
            "ambiguous_handled": round(amb_ok / amb, 3) if amb else None}
    return report


def score(args) -> int:
    rep = score_items(_jsonl(ITEMS), _labels())
    os.makedirs(OUT, exist_ok=True)
    with open(SCORE, "w", encoding="utf-8") as fh:
        json.dump(rep, fh, indent=1)
    print(json.dumps(rep, indent=1))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("export")
    lp = sub.add_parser("label")
    lp.add_argument("--pass", dest="pass_", type=int, choices=(1, 2), default=1)
    lp.add_argument("--source", choices=("room", "discord", "all"), default="all")
    lp.add_argument("--limit", type=int, default=0)
    sub.add_parser("score")
    a = ap.parse_args(argv)
    return {"export": export, "label": label, "score": score}[a.cmd](a)


if __name__ == "__main__":
    raise SystemExit(main())
