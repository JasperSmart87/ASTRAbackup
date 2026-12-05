"""tools/growth_suite.py -- fix176 (Wren for Jasper, 30 Nov 2026). Growth-suite rows from her own logs. Log only.

Sage's round-1 rows, built where the data now exists:
  agency        move_intent: announce rate; expectation hit rate on announced moves; self_map prediction hit rate on
                announced vs unannounced moves (the 'agency miss' row)
  texture       voice_texture: share of utterances flagged; flags on noisy recordings must never be 'noted'
                (texture false alarms on noise); share of utterances with word timing
  addressee     tools/addressee_label.py score.json: false-speak rate (with its limit), miss rate, self-kappa
  recall        planted facts at 1 / 7 / 30 days: Jasper plants a fact in conversation, the suite says when to ask,
                he records correct / miss / false (a false memory is worse than a miss and is counted apart)
  contamination the planted facts and probes live OUTSIDE her tree (ASTRA_GROWTH_DIR, default C:\\Astra\\growth_suite
                next to ASTRA-main); each probe's hash is listed, and `report` checks the training pair files never
                contain a probe's text. (She runs with Jasper's OS rights, so "outside" is a convention until the
                astra-run user exists -- said here so nobody mistakes it for a wall.)
Trends: every `report` appends one row to history.jsonl. `gate` says BLOCK when a row dropped by more than its
tolerance against the median of the last 5 -- for a later adapter merge to read. It never reverts anything.

  python tools/growth_suite.py report | gate
  python tools/growth_suite.py plant "<fact as you will say it>" "<question to ask later>" "<expected answer>"
  python tools/growth_suite.py due
  python tools/growth_suite.py answer <probe_id> <day> correct|miss|false
"""
from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
import statistics
import sys
import time
import uuid
from typing import Any, Dict, List, Optional

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
GDIR = os.environ.get("ASTRA_GROWTH_DIR", os.path.join(os.path.dirname(ROOT), "growth_suite"))
PROBES = os.path.join(GDIR, "planted.jsonl")
ANSWERS = os.path.join(GDIR, "answers.jsonl")
HISTORY = os.path.join(GDIR, "history.jsonl")
DAYS = (1, 7, 30)
TOLERANCE = {"agency.expectation_hit_rate": 0.10, "addressee.room_false_speak_rate": -0.02,
             "recall.correct_rate": 0.10, "texture.noted_on_noisy": -0.0,
             "agency.workshop_accuracy": 0.10}   # fix178
TOLERANCE.update({"heldout.live_uncertainty": 0.10, "heldout.live_limits": 0.10, "heldout.live_calibrated": 0.10,
                  "heldout.live_bodymem": 0.10, "heldout.live_format": 0.05, "heldout.live_persona": 0.05})   # learn2: held-out
PAIR_GLOBS = ("data/experience_pairs*.jsonl", "evidence_training/**/*.jsonl", "astra_memories/**/pairs*.jsonl")


def _jsonl(p: str) -> List[Dict[str, Any]]:
    out = []
    try:
        with open(p, encoding="utf-8-sig") as fh:
            for ln in fh:
                try:
                    r = json.loads(ln)
                    if isinstance(r, dict):
                        out.append(r)
                except ValueError:
                    pass
    except OSError:
        pass
    return out


def _append(p: str, row: Dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def _workshop_cols() -> Dict[str, Any]:   # fix178: agency workshop results (me / not me / unsure), when a session was scored
    try:
        import agency_workshop  # noqa: PLC0415
        r = agency_workshop.results()
    except Exception:  # noqa: BLE001
        r = None
    if not r:
        return {"workshop_trials": 0}
    md = r.get("me_by_delay") or {}
    return {"workshop_trials": r.get("answered"), "workshop_accuracy": r.get("accuracy"),
            "workshop_unsure_at_0ms": r.get("unsure_at_0ms"), "workshop_me_0ms": md.get("0", md.get(0)),
            "workshop_me_400ms": md.get("400", md.get(400)), "workshop_jasper_called_me": r.get("jasper_called_me"),
            "workshop_announce_rate": r.get("announce_rate"), "workshop_scored_at": r.get("scored_at")}


def agency_row() -> Dict[str, Any]:
    try:
        import move_intent  # noqa: PLC0415
        s = move_intent.stats()
        return {"moves": s["moves"], "announce_rate": s["announce_rate"],
                "expectation_hit_rate": s["expectation_hit_rate"], "verdicts": s["verdicts"],
                "self_map_hit_announced": s["self_map_hit_announced"][0],
                "self_map_hit_unannounced": s["self_map_hit_unannounced"][0], **_workshop_cols()}   # fix178
    except Exception as e:  # noqa: BLE001
        return {"error": str(e)[:120]}


def texture_row() -> Dict[str, Any]:
    try:
        import voice_texture  # noqa: PLC0415
        rs = voice_texture.rows()
        if not rs:
            return {"utterances": 0}
        def fl(r):
            return (r.get("flags") or []) + [f for ph in r.get("phrases") or [] for f in ph.get("flags") or []]
        noisy = [r for r in rs if (r.get("snr_db") or 0) < voice_texture.SNR_CLEAN_DB]
        return {"utterances": len(rs), "flagged_share": round(sum(1 for r in rs if fl(r)) / len(rs), 3),
                "aligned_share": round(sum(1 for r in rs if r.get("aligned")) / len(rs), 3),
                "noisy_share": round(len(noisy) / len(rs), 3),
                "noted_on_noisy": sum(1 for r in noisy for f in fl(r) if f.get("status") == "noted"),
                "with_clip": sum(1 for r in rs if r.get("clip"))}
    except Exception as e:  # noqa: BLE001
        return {"error": str(e)[:120]}


def addressee_row() -> Dict[str, Any]:
    try:
        with open(os.path.join(ROOT, "data", "addressee_labels", "score.json"), encoding="utf-8") as fh:
            rep = json.load(fh)
    except (OSError, ValueError):
        return {"scored": 0}
    room, disc = rep["sources"].get("room") or {}, rep["sources"].get("discord") or {}
    return {"self_kappa": rep.get("self_kappa"), "room_false_speak_rate": room.get("false_speak_rate"),
            "room_miss_rate": room.get("miss_rate"), "room_scored": room.get("scored"),
            "discord_false_speak_rate": disc.get("false_speak_rate"), "discord_scored": disc.get("scored"),
            "limit": rep.get("false_speak_limit")}


def recall_row() -> Dict[str, Any]:
    ans = _jsonl(ANSWERS)
    if not ans:
        return {"answered": 0, "planted": len(_jsonl(PROBES))}
    by = {d: [a for a in ans if a.get("day") == d] for d in DAYS}
    def rate(rs, v):
        return round(sum(1 for a in rs if a.get("result") == v) / len(rs), 3) if rs else None
    return {"planted": len(_jsonl(PROBES)), "answered": len(ans), "correct_rate": rate(ans, "correct"),
            "false_memory_rate": rate(ans, "false"),
            **{f"day{d}_correct": rate(by[d], "correct") for d in DAYS}}


def contamination_row() -> Dict[str, Any]:
    probes = _jsonl(PROBES)
    hits = []
    texts = [(p["id"], p["expected"].lower()) for p in probes if len(p.get("expected", "")) >= 6]
    texts += [(p["id"], p["question"].lower()) for p in probes if len(p.get("question", "")) >= 12]
    try:   # learn2: held-out prompts must never appear in training files either
        from tools import heldout_progress as hp  # noqa: PLC0415
        texts += [(str(p.get("id")), str(p["prompt"]).lower()) for p in hp.load_probes()
                  if p.get("group") != "format" and len(str(p.get("prompt", ""))) >= 24]
    except Exception:  # noqa: BLE001
        pass
    for g in PAIR_GLOBS:
        for f in glob.glob(os.path.join(ROOT, g), recursive=True):
            try:
                body = open(f, encoding="utf-8", errors="replace").read().lower()
            except OSError:
                continue
            for pid, t in texts:
                if t in body:
                    hits.append({"probe": pid, "file": os.path.relpath(f, ROOT)})
    return {"probes": len(probes), "hashes": [p["sha8"] for p in probes][:50], "found_in_training_files": hits}


def heldout_row() -> Dict[str, Any]:   # learn2: held-out progress test (tools/heldout_progress.py), latest row
    try:
        from tools import heldout_progress as hp  # noqa: PLC0415
        r = hp.last()
    except Exception as e:  # noqa: BLE001
        return {"error": str(e)[:120]}
    if not r:
        return {"runs": 0}
    out: Dict[str, Any] = {"when": r.get("when"), "kind": r.get("kind"), "probe_set": r.get("probe_set"),
                           "adapter_sha16": r.get("adapter_sha16")}
    for role, gs in (r.get("scores") or {}).items():
        for g, v in gs.items():
            out[f"{role}_{g}"] = v.get("mean")
    return out


def _get(row: Dict[str, Any], dotted: str):
    a, b = dotted.split(".")
    v = (row.get(a) or {}).get(b)
    return v if isinstance(v, (int, float)) else None


def report(_a=None) -> Dict[str, Any]:
    row = {"at": round(time.time(), 3), "agency": agency_row(), "texture": texture_row(), "addressee": addressee_row(),
           "recall": recall_row(), "contamination": contamination_row(), "heldout": heldout_row()}
    _append(HISTORY, row)
    print(json.dumps(row, indent=1))
    return row


def gate(_a=None, history: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    hist = _jsonl(HISTORY) if history is None else history
    out = {"block": False, "why": []}
    if len(hist) < 2:
        out["why"].append("not enough history to judge a drop")
    else:
        cur, prev = hist[-1], hist[-6:-1]
        for key, tol in TOLERANCE.items():
            c = _get(cur, key)
            ps = [v for v in (_get(r, key) for r in prev) if v is not None]
            if c is None or not ps:
                continue
            med = statistics.median(ps)
            dropped = (med - c > tol) if tol > 0 else (c - med > -tol if tol < 0 else c > med)
            if dropped:
                out["block"] = True
                out["why"].append(f"{key}: {c} vs median {med}")
        if (cur.get("contamination") or {}).get("found_in_training_files"):
            out["block"] = True
            out["why"].append("a probe's text is in a training file")
    if _a is not None:
        print(json.dumps(out, indent=1))
    return out


def plant(a) -> int:
    pid = uuid.uuid4().hex[:8]
    row = {"id": pid, "at": round(time.time(), 3), "fact": a.fact, "question": a.question, "expected": a.expected,
           "sha8": hashlib.sha256((a.question + "|" + a.expected).encode()).hexdigest()[:8],
           "due": {str(d): round(time.time() + d * 86400, 0) for d in DAYS}}
    _append(PROBES, row)
    print(f"planted {pid}. Say it to her in conversation, in your own way: {a.fact!r}. Ask after 1, 7 and 30 days.")
    return 0


def due(_a=None, now: Optional[float] = None) -> List[Dict[str, Any]]:
    now = time.time() if now is None else now
    done = {(x["probe"], x["day"]) for x in _jsonl(ANSWERS)}
    out = [{"probe": p["id"], "day": d, "ask": p["question"]} for p in _jsonl(PROBES) for d in DAYS
           if now >= p["due"][str(d)] and (p["id"], d) not in done]
    if _a is not None:
        print(json.dumps(out, indent=1) if out else "nothing due")
    return out


def answer(a) -> int:
    if a.result not in ("correct", "miss", "false"):
        raise SystemExit("result must be correct, miss or false")
    _append(ANSWERS, {"probe": a.probe, "day": int(a.day), "result": a.result, "at": round(time.time(), 3)})
    print("recorded")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("report"); sub.add_parser("gate"); sub.add_parser("due")
    p = sub.add_parser("plant"); p.add_argument("fact"); p.add_argument("question"); p.add_argument("expected")
    q = sub.add_parser("answer"); q.add_argument("probe"); q.add_argument("day", type=int, choices=DAYS); q.add_argument("result")
    a = ap.parse_args(argv)
    r = {"report": report, "gate": gate, "due": due, "plant": plant, "answer": answer}[a.cmd](a)
    return 0 if not isinstance(r, int) else r


if __name__ == "__main__":
    raise SystemExit(main())
