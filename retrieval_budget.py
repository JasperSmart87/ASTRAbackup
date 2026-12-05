"""retrieval_budget.py -- fix177 (Wren for Jasper, 30 Nov 2026). What reaches her prompt from memory, on a budget.

Astra, 30 Nov 2026 02:51 (worry): she needs tools to organise memory, "e.g. tags for urgency or topics, so I'm not
drowning in old data". Sage (round 1): a retrieval budget -- relevance + recency + importance (Park et al. 2023,
Generative Agents), a cap per turn, an urgency queue separate from the archive, fade by weight and never delete.

ASTRA_RETRIEVAL_BUDGET (OFF unless exactly "1"):
  memory_bundle.build_memory_bundle takes a wider pool (verified facts + prior dialogue, POOL each), scores every
  candidate by relevance (vector distance), recency (half-life RECENCY_HALF_LIFE_H) and importance (the vessel's own
  salience, which already fades in sleep and climbs when used; her topic tags; fix177 texture boosts land here too),
  each min-max normalised in the pool and weighted equally, and keeps the best until the per-turn cap
  [CharLim=1400 total, ASTRA_RETRIEVAL_BUDGET_CHARS] or MAX_ITEMS. Only memories actually shown are reinforced.
  A plain line says how many matched and were left out, so she knows to search when she needs more.
  Her urgency queue (data/memory_urgent.json) is shown first, up to URGENT_MAX, until done or expired. Separate
  from the archive: finishing an item marks it done, it is never deleted.
  Tools (offered only when on): memory_queue (add / list / done) and memory_tag (topic tags on a memory id, kept
  in data/memory_tags.json beside the vessel, which is not written).
Nothing is deleted anywhere here. Off: the bundle is exactly as before.
"""
from __future__ import annotations

import json
import math
import os
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

SW = "ASTRA_RETRIEVAL_BUDGET"
POOL = 12
MAX_ITEMS = 6
ITEM_CHARS = 300               # [CharLim=300] one memory as shown
URGENT_MAX = 2
URGENT_CHARS = 200             # [CharLim=200] one urgent item
RECENCY_HALF_LIFE_H = 72.0
W_REL, W_REC, W_IMP = 1.0, 1.0, 1.0
TAG_BOOST = 0.25               # a topic tag named in the query (added to the normalised importance)
ROOT = Path(__file__).resolve().parent
_LOCK = threading.RLock()


def on() -> bool:
    return os.environ.get(SW, "0") == "1"


def budget_chars() -> int:
    try:
        return max(300, min(6000, int(os.environ.get("ASTRA_RETRIEVAL_BUDGET_CHARS", "1400"))))
    except ValueError:
        return 1400


def _dir() -> Path:
    p = os.environ.get("ASTRA_RETRIEVAL_BUDGET_DIR")
    return Path(p) if p else ROOT / "data"


def _read(name: str, default):
    try:
        return json.loads((_dir() / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write(name: str, obj) -> None:
    d = _dir()
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / (name + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, d / name)


def _tokens(s: Any) -> set:
    return {w for w in re.findall(r"[a-z0-9']+", str(s or "").lower()) if len(w) > 2}


# ------------------------------------------------------------------ urgency queue and tags
def queue_add(text: str, until_h: Optional[float] = None, topic: str = "") -> Dict[str, Any]:
    text = " ".join(str(text or "").split())[:URGENT_CHARS]
    if not text:
        raise ValueError("an urgent item needs words")
    with _LOCK:
        q = _read("memory_urgent.json", [])
        item = {"id": uuid.uuid4().hex[:8], "text": text, "topic": str(topic or "")[:40], "added": round(time.time(), 1),
                "until": round(time.time() + float(until_h) * 3600, 1) if until_h else None, "done": None}
        q.append(item)
        _write("memory_urgent.json", q)
    return item


def queue_open(now: Optional[float] = None) -> List[Dict[str, Any]]:
    now = time.time() if now is None else now
    return [i for i in _read("memory_urgent.json", []) if not i.get("done") and (not i.get("until") or i["until"] > now)]


def queue_done(item_id: str) -> bool:
    with _LOCK:
        q = _read("memory_urgent.json", [])
        hit = False
        for i in q:
            if i.get("id") == item_id and not i.get("done"):
                i["done"] = round(time.time(), 1)
                hit = True
        if hit:
            _write("memory_urgent.json", q)
    return hit


def tag(memory_id: str, tags: Any) -> List[str]:
    tl = [t for t in (re.findall(r"[a-z0-9][a-z0-9 _-]{0,30}", str(tags).lower()) if isinstance(tags, str)
                      else [str(t).lower()[:30] for t in tags or []]) if t.strip()][:8]
    with _LOCK:
        all_t = _read("memory_tags.json", {})
        cur = list(dict.fromkeys((all_t.get(memory_id) or []) + [t.strip() for t in tl]))[:12]
        all_t[str(memory_id)[:64]] = cur
        _write("memory_tags.json", all_t)
    return cur


def tags_of(memory_id: str, all_t: Optional[Dict[str, List[str]]] = None) -> List[str]:
    return list((all_t if all_t is not None else _read("memory_tags.json", {})).get(memory_id) or [])


# ------------------------------------------------------------------ candidates and scoring
def candidates(vessel: Any, query: str, pool: int = POOL) -> List[Dict[str, Any]]:
    col = getattr(vessel, "collection", None)
    if col is None:
        return []
    out: List[Dict[str, Any]] = []
    for kind, where in (("fact", {"status": "TRUE"}), ("dialogue", {"source": "Conversation"})):
        try:
            r = col.query(query_texts=[query or ""], n_results=pool, where=where,
                          include=["documents", "metadatas", "distances"])
        except Exception:  # noqa: BLE001
            continue
        ids = (r.get("ids") or [[]])[0]
        docs = (r.get("documents") or [[]])[0]
        metas = (r.get("metadatas") or [[]])[0]
        dists = (r.get("distances") or [[]])[0]
        for i, mid in enumerate(ids):
            if any(c["id"] == mid for c in out):
                continue
            out.append({"id": mid, "kind": kind, "text": str(docs[i] if i < len(docs) else ""),
                        "meta": dict(metas[i] or {}) if i < len(metas) else {},
                        "dist": float(dists[i]) if i < len(dists) and dists[i] is not None else None})
    return out


def _norm(vals: List[float]) -> List[float]:
    if not vals:
        return []
    lo, hi = min(vals), max(vals)
    return [0.5 if hi - lo < 1e-9 else (v - lo) / (hi - lo) for v in vals]


def score(cands: List[Dict[str, Any]], query: str, now: Optional[float] = None, cap: float = 3.0) -> List[Dict[str, Any]]:
    now = time.time() if now is None else now
    all_t = _read("memory_tags.json", {})
    q = _tokens(query)
    rel = [1.0 / (1.0 + c["dist"]) if c.get("dist") is not None else 0.0 for c in cands]
    rec = []
    for c in cands:
        ts = c["meta"].get("timestamp")
        age_h = max(0.0, (now - float(ts)) / 3600.0) if isinstance(ts, (int, float)) else 24 * 365
        rec.append(0.5 ** (age_h / RECENCY_HALF_LIFE_H))
    imp = [min(1.0, float(c["meta"].get("salience", 1.0) or 0.0) / cap) for c in cands]
    nrel, nrec, nimp = _norm(rel), _norm(rec), _norm(imp)
    out = []
    for i, c in enumerate(cands):
        tg = tags_of(c["id"], all_t)
        tb = TAG_BOOST if tg and any(_tokens(t) & q for t in tg) else 0.0
        s = W_REL * nrel[i] + W_REC * nrec[i] + W_IMP * (nimp[i] + tb)
        out.append({**c, "tags": tg, "parts": {"relevance": round(nrel[i], 3), "recency": round(nrec[i], 3),
                                               "importance": round(nimp[i] + tb, 3)}, "score": round(s, 4)})
    out.sort(key=lambda c: c["score"], reverse=True)
    return out


def select(scored: List[Dict[str, Any]], chars: int, max_items: int = MAX_ITEMS) -> Tuple[List[Dict[str, Any]], int]:
    shown, used = [], 0
    for c in scored:
        if len(shown) >= max_items:
            break
        line = _line(c)
        if used + len(line) > chars and shown:
            continue
        shown.append({**c, "line": line})
        used += len(line) + 1
    return shown, len(scored) - len(shown)


def _label(source: str) -> str:
    if source == "User":
        return "[Jasper]"
    if source in ("ASTRA", "astra", "Architect", "dream", "Dream", "System"):
        return "[ASTRA]"
    return f"[{source}]"


def _line(c: Dict[str, Any]) -> str:
    t = " ".join(c["text"].split())
    t = t if len(t) <= ITEM_CHARS else t[:ITEM_CHARS - 3] + "..."
    ts = c["meta"].get("timestamp")
    when = time.strftime("%d %b", time.localtime(ts)) if isinstance(ts, (int, float)) else "undated"
    tg = f" [tags: {', '.join(c['tags'][:3])}]" if c.get("tags") else ""
    return f"{_label(c['meta'].get('source', 'System'))} [memory_id: {c['id']}] ({when}){tg} {t}"


def _log(row: Dict[str, Any]) -> None:
    try:
        d = _dir()
        d.mkdir(parents=True, exist_ok=True)
        with (d / "retrieval_budget.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row) + "\n")
    except OSError:
        pass


def build_bundle(vessel: Any, state: Any, query: str, *, limit: int = 3) -> str:
    """Same sections as memory_bundle.build_memory_bundle, chosen on the budget, with the urgent queue first."""
    import memory_bundle as mb  # noqa: PLC0415
    cap = float(getattr(getattr(vessel, "cfg", None), "salience_cap", 3.0) or 3.0)
    scored = score(candidates(vessel, query), query, cap=cap)
    shown, left = select(scored, budget_chars())
    ids = [c["id"] for c in shown]
    if ids and hasattr(vessel, "_reinforce"):
        try:
            vessel._reinforce(ids)          # only what she was shown climbs; the rest keeps fading
        except Exception:  # noqa: BLE001
            pass
    urgent = queue_open()[:URGENT_MAX]
    facts = [c["line"] for c in shown if c["kind"] == "fact"]
    dia = [c["line"] for c in shown if c["kind"] == "dialogue"]
    project = mb._safe(lambda: state.load_project(), {})
    recent = mb._safe(lambda: vessel.get_recent_buffer(limit=limit), "")
    sections = []
    if urgent:
        sections += ["My urgent queue (mine; I mark items done with memory_queue):",
                     mb._indent("\n".join(f"[{u['id']}] {u['text']}" for u in urgent)), ""]
    sections += [
        "Verified facts:", mb._indent("\n".join(facts) or "No verified facts retrieved."), "",
        "Prior dialogue records:", mb._indent("\n".join(dia) or "No matching prior dialogue retrieved."), "",
        "Current project:", mb._indent(mb._format_project(project)), "",
        "Recent working memory:", mb._indent(recent or "No recent working memory."),
    ]
    if left > 0:
        sections += ["", f"({left} more matching memories were left out by my retrieval budget; recall_memory finds them.)"]
    _log({"at": round(time.time(), 3), "pool": len(scored), "shown": len(shown), "left": left, "urgent": len(urgent),
          "chars": sum(len(c["line"]) for c in shown), "budget": budget_chars()})
    return "\n".join(sections)


# ------------------------------------------------------------------ tools
def tool_schemas() -> List[Dict[str, Any]]:
    return [
        {"type": "function", "function": {
            "name": "memory_queue",
            "description": "My urgent queue, kept apart from my archive and shown first in my memory until done. "
                           "add an item (optionally for until_hours), list, or mark one done. Nothing is deleted.",
            "parameters": {"type": "object", "properties": {
                "action": {"type": "string", "enum": ["add", "list", "done"]},
                "text": {"type": "string"}, "until_hours": {"type": "number", "minimum": 0.1, "maximum": 720},
                "topic": {"type": "string"}, "item_id": {"type": "string"}},
                "required": ["action"], "additionalProperties": False}}},
        {"type": "function", "function": {
            "name": "memory_tag",
            "description": "Tag one of my memories (its memory_id) with topics. A topic I name later helps it surface.",
            "parameters": {"type": "object", "properties": {
                "memory_id": {"type": "string"}, "tags": {"type": "string", "description": "comma-separated topics"}},
                "required": ["memory_id", "tags"], "additionalProperties": False}}},
    ]


def tool(name: str, args: Dict[str, Any]) -> Dict[str, Any]:
    a = dict(args or {})
    if name == "memory_queue":
        act = a.get("action")
        if act == "add":
            return {"added": queue_add(a.get("text", ""), a.get("until_hours"), a.get("topic", ""))}
        if act == "done":
            return {"done": queue_done(str(a.get("item_id") or ""))}
        return {"open": queue_open()}
    if name == "memory_tag":
        return {"memory_id": a.get("memory_id"), "tags": tag(str(a.get("memory_id") or ""), a.get("tags", ""))}
    raise ValueError("unknown memory tool")
