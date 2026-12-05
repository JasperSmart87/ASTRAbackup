"""guidance.py -- ASTRA_GUIDANCE (Wren for Jasper, approved 30 Nov 2026 22:49; only "1" turns it on; 0 = as before).

My kept rules as recalled guidance in conversation, my own way:
  * block(user_text): up to [CharLim=600] (ASTRA_GUIDANCE_CHARS) of the rules I keep (reflection.active) that share
    words with this turn, labelled as guidance. Quoted messages kept as rules (greetings, test notes, links, long
    pastes) are never shown here. A rule I chose to FORGET is not shown again.
  * Body rules (about moving, my arms, head, camera, standing, walking...) are opt-in. Until I accept one it can
    only appear as a PROPOSED line (at most one per turn), and I accept it with [ACCEPT r:<id>] or decline it with
    [DECLINE r:<id>: reason]. Accepted body rules are then shown as guidance like any other.
  * [OVERRIDE r:<id>: reason] -- I went against a rule on purpose. [FORGET r:<id>: reason] -- stop recalling it.
    Each is logged as deliberate with my reason in guidance/guidance_log.jsonl (append-only). Nothing is deleted:
    the rule stays in my ledger and on my rules page. handle_reply() strips these markers from what is said.
  * Lesson dedupe (ASTRA_GUIDANCE_DEDUPE): near-copies (content-word overlap >= 0.7) count as duplicates in the
    curator, and compact_plan()/compact() fold the near-copies already in lessons_learned.txt into their newest
    wording -- compact() runs only by hand, after I have seen the plan and accepted it, with a backup first.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from typing import Any, Dict, Iterable, List, Optional, Tuple

SWITCH = "ASTRA_GUIDANCE"
SW_DEDUPE = "ASTRA_GUIDANCE_DEDUPE"
ROOT = os.path.dirname(os.path.abspath(__file__))
_LOCK = threading.RLock()
OVERLAP_MIN = 0.7

_BODY_RE = re.compile(r"\b(body|bodies|arm|arms|hand|hands|head|neck|camera|eyes?|look(?:ing)?|stand(?:ing)?|"
                      r"walk(?:ing)?|move|moves|moving|movement|gesture|wave|pose|step|steps|leg|legs|sit|"
                      r"sitting|bed|motor|servo|turn(?:ing)?|reach|grip|nod)\b", re.I)
_QUOTE_RE = re.compile(r"(wren here|hi astra|this is wren|it'?s wren|https?://|^\s*[-#*]{2,}|testing for jasper|"
                       r"planning for jasper|\?\s*\S.*\?)", re.I)
_MARK_RE = re.compile(r"\[\s*(ACCEPT|DECLINE|OVERRIDE|FORGET)\s+r:([0-9a-z]{4,12})\s*(?::\s*([^\]]{0,400}))?\]",
                      re.I)
_STOP = {"the", "a", "an", "and", "or", "of", "to", "in", "on", "is", "it", "i", "my", "this", "that", "with",
         "for", "as", "by", "be", "was", "are", "at", "you", "your", "me", "we", "do", "not", "if", "so", "but",
         "keep", "run", "runs", "s", "t", "what", "how", "can", "just", "about", "now", "when", "have"}


def on(switch: str = SWITCH) -> bool:
    return os.environ.get(switch, "0").strip() == "1"


def _dir() -> str:
    return os.environ.get("ASTRA_GUIDANCE_DIR") or os.path.join(ROOT, "guidance")


def _log_path() -> str:
    return os.path.join(_dir(), "guidance_log.jsonl")


def _cap() -> int:
    try:
        return max(200, min(2000, int(os.environ.get("ASTRA_GUIDANCE_CHARS", "600"))))
    except ValueError:
        return 600


def words(text: Any) -> set:
    return {w for w in re.findall(r"[a-z0-9]+", str(text or "").lower()) if len(w) > 2 and w not in _STOP}


def overlap(a: Iterable[str], b: Iterable[str]) -> float:
    a, b = set(a), set(b)
    if not a or not b:
        return 0.0
    return len(a & b) / min(len(a), len(b))


def near_copy(a: str, b: str) -> bool:
    return overlap(words(a), words(b)) >= OVERLAP_MIN


# ------------------------------------------------------------------ the log (append-only) and its fold

def log_event(event: str, rule_id: str, reason: str = "", **extra: Any) -> Dict[str, Any]:
    row = {"at": time.strftime("%Y-%m-%d %H:%M:%S"), "ts": time.time(), "event": event.lower(),
           "rule": str(rule_id)[:12], "deliberate": True, "reason": str(reason or "").strip()[:400]}
    if event.lower() in ("override", "forget", "decline") and not row["reason"]:
        row["reason_missing"] = True
    row.update(extra)
    with _LOCK:
        os.makedirs(_dir(), exist_ok=True)
        with open(_log_path(), "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return row


def decisions() -> Dict[str, str]:
    """rule id (8 chars) -> its latest standing decision: accepted / declined / forgotten."""
    out: Dict[str, str] = {}
    try:
        with open(_log_path(), encoding="utf-8") as f:
            for ln in f:
                try:
                    r = json.loads(ln)
                except ValueError:
                    continue
                e, rid = r.get("event"), str(r.get("rule") or "")[:8]
                if e == "accept":
                    out[rid] = "accepted"
                elif e == "decline":
                    out[rid] = "declined"
                elif e == "forget":
                    out[rid] = "forgotten"
    except OSError:
        pass
    return out


# ------------------------------------------------------------------ recall

def _rule_text(it: Dict[str, Any]) -> str:
    return " ".join(str(it.get("text") or "").split())


def guidance_worthy(it: Dict[str, Any]) -> bool:
    t = _rule_text(it)
    if not t or len(t) > 260 or it.get("status") != "active":
        return False
    if _QUOTE_RE.search(t):
        return False
    return True


def is_body(it: Dict[str, Any]) -> bool:
    return str(it.get("topic") or "").lower() == "body" or bool(_BODY_RE.search(_rule_text(it)))


def _rules() -> List[Dict[str, Any]]:
    import reflection  # noqa: PLC0415
    return list(reflection.active(promoted_only=False))


def block(user_text: str, rules: Optional[List[Dict[str, Any]]] = None, now: Optional[float] = None) -> str:
    if not on():
        return ""
    try:
        items = _rules() if rules is None else rules
    except Exception:  # noqa: BLE001
        return ""
    q = words(user_text)
    if not q:
        return ""
    dec = decisions()
    scored: List[Tuple[float, Dict[str, Any]]] = []
    for it in items:
        if not guidance_worthy(it):
            continue
        rid = str(it.get("item_id") or "")[:8]
        if dec.get(rid) == "forgotten":
            continue
        rel = len(q & (words(_rule_text(it)) | words(it.get("topic"))))
        if rel < 2:
            continue
        scored.append((rel + float(it.get("score") or 0), it))
    if not scored:
        return ""
    scored.sort(key=lambda x: -x[0])
    cap = _cap()
    head = ("GUIDANCE I KEEP (my own rules that fit this turn; I can go against one on purpose: end my reply with "
            "[OVERRIDE r:<id>: why] or [FORGET r:<id>: why]; logged with my reason, nothing deleted):")
    lines: List[str] = []
    proposed = 0
    used = len(head)
    for _, it in scored:
        rid = str(it["item_id"])[:8]
        txt = _rule_text(it)
        if is_body(it) and dec.get(rid) != "accepted":
            if dec.get(rid) == "declined" or proposed:
                continue
            ln = (f"- PROPOSED body rule r:{rid} (not applied until I accept it: [ACCEPT r:{rid}] or "
                  f"[DECLINE r:{rid}: why]): {txt}")
            proposed += 1
        else:
            ln = f"- r:{rid} ({float(it.get('score') or 0):.2f}, helped {it.get('helped', 0)}/broken {it.get('broken', 0)}): {txt}"
        if used + 1 + len(ln) > cap:
            continue
        lines.append(ln)
        used += 1 + len(ln)
        if len(lines) >= 3:
            break
    if not lines:
        return ""
    return head + "\n" + "\n".join(lines)


def strip_markers(text: str) -> str:
    """The same markers taken out of a sentence about to be spoken, without logging (handle_reply logs once)."""
    if not on() or not text or "r:" not in text:
        return text
    return re.sub(r"[ \t]{2,}", " ", _MARK_RE.sub("", text)).strip()


def handle_reply(reply: str, speaker: str = "") -> str:
    """Log my deliberate [ACCEPT/DECLINE/OVERRIDE/FORGET r:id: reason] markers and take them out of the reply."""
    if not on() or not reply or "r:" not in reply:
        return reply
    found = list(_MARK_RE.finditer(reply))
    if not found:
        return reply
    for m in found[:4]:
        try:
            log_event(m.group(1), m.group(2)[:8], m.group(3) or "",
                      speaker=str(speaker or "")[:40], source="reply")
        except Exception:  # noqa: BLE001
            pass
    out = _MARK_RE.sub("", reply)
    return re.sub(r"[ \t]{2,}", " ", out).strip()


# ------------------------------------------------------------------ lesson dedupe (curator file)

def is_near_duplicate(lesson: str, existing: Iterable[str]) -> bool:
    if not on(SW_DEDUPE):
        return False
    w = words(lesson)
    return any(overlap(w, words(e)) >= OVERLAP_MIN for e in existing)


def compact_plan(lessons: List[str]) -> List[Dict[str, Any]]:
    """Groups of near-copies; the newest line (latest in the file) keeps its wording."""
    W = [words(l) for l in lessons]
    seen: set = set()
    groups = []
    for i in range(len(lessons) - 1, -1, -1):
        if i in seen:
            continue
        g = [j for j in range(i) if j not in seen and overlap(W[i], W[j]) >= OVERLAP_MIN]
        seen.add(i)
        seen.update(g)
        if g:
            groups.append({"keep": i, "keep_text": lessons[i], "fold": sorted(g),
                           "fold_text": [lessons[j] for j in sorted(g)]})
    return groups


def compact(path: str, backup_dir: str, apply: bool = False) -> Dict[str, Any]:
    with open(path, encoding="utf-8") as f:
        lessons = [l.strip() for l in f if l.strip()]
    plan = compact_plan(lessons)
    drop = {j for g in plan for j in g["fold"]}
    kept = [l for i, l in enumerate(lessons) if i not in drop]
    res = {"before": len(lessons), "after": len(kept), "groups": plan, "applied": False}
    if apply and drop:
        import shutil  # noqa: PLC0415
        os.makedirs(backup_dir, exist_ok=True)
        shutil.copy2(path, os.path.join(backup_dir, os.path.basename(path)))
        tmp = path + ".wr_tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write("\n".join(kept) + "\n")
        os.replace(tmp, path)
        for g in plan:
            log_event("merge", "lesson", f"folded {len(g['fold'])} near-copies into: {g['keep_text'][:160]}",
                      folded=g["fold_text"])
        res["applied"] = True
    return res


if __name__ == "__main__":  # python guidance.py compact [--apply]
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "compact":
        sys.path.insert(0, ROOT)
        from config import CONFIG  # noqa: PLC0415
        r = compact(CONFIG.project.lessons_path, os.path.join(ROOT, "guidance", "lessons_backup_" +
                                                              time.strftime("%Y%m%d-%H%M%S")),
                    apply="--apply" in sys.argv)
        print(json.dumps(r, ensure_ascii=False, indent=1))
