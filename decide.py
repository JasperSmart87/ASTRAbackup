"""decide.py -- a fast yes/no read from her own 8B, on llama-server slot 1 (Wren, 27 Oct 2026).

ASTRA_DECIDE_SHADOW (default off; only "1" turns it on) AND ASTRA_SLOT_PIN=1 (her calls on slot 0, slot 1 free).
Off, or the pin off: ask() returns None at once and shadow() does nothing.

ask(state, question) -> P(yes) in [0, 1], or None. One token (max_tokens 1, temperature 0, top_logprobs 10),
text only, id_slot 1, prompt capped at MAX_PROMPT_TOKENS by her server's own /tokenize, TIMEOUT_S wall
clock. Never raises. None when: off, slot 1 busy or unknown, the server is not hers, timeout, any error,
or Yes+No carry too little probability (< MIN_MASS).

shadow(kind, state, question, ...) only QUEUES a question for one background worker and returns at once;
the worker asks and appends one JSON line to logs/decide/shadow-YYYYMMDD.jsonl. A full queue drops the item.
Nothing here changes any return value, prompt, choice or timing of hers. The wording is fixed system wording,
never hers. Values are kept in a small in-memory table (peek) that later packages may READ without waiting.
"""
from __future__ import annotations

import collections
import hashlib
import json
import math
import os
import queue
import threading
import time
import urllib.request
from typing import Any, Dict, Optional

SWITCH = "ASTRA_DECIDE_SHADOW"
SYS = "You answer yes/no questions about a text. Reply with exactly one word: Yes or No."
MAX_PROMPT_TOKENS = 900          # whole prompt incl. system + template; slot 1 has 1024 spare tokens
TEMPLATE_MARGIN = 48             # [SYSTEM_PROMPT]...[INST]... wrapper tokens, measured ~30 on b11580
TIMEOUT_S = 2.0
MIN_MASS = 0.5                   # P(Yes)+P(No) below this: the model did not answer yes/no
QUEUE_MAX = 64
DEDUPE_S = 120.0
WAIT_SWITCH = "ASTRA_DECIDE_WAIT"   # shadow worker waits for a free slot instead of dropping (only "1")
WAIT_S = 20.0                    # ASTRA_DECIDE_WAIT: longest one queued read waits for the helper slot
MAX_AGE_S = 45.0                 # ASTRA_DECIDE_WAIT: a read older than this gets one plain try, as before
POLL_S = 0.25
ROOT = os.path.dirname(os.path.abspath(__file__))
LOG_DIR = os.path.join(ROOT, "logs", "decide")

_q: "queue.Queue" = queue.Queue(maxsize=QUEUE_MAX)
_worker: Optional[threading.Thread] = None
_lock = threading.Lock()
_seen: "collections.OrderedDict[str, float]" = collections.OrderedDict()
_values: "collections.OrderedDict[str, Dict[str, Any]]" = collections.OrderedDict()
_sys_tokens: Optional[int] = None
stats = {"queued": 0, "dropped": 0, "asked": 0, "none": 0, "dupes": 0}


def on() -> bool:
    if os.environ.get(SWITCH, "0").strip() != "1":
        return False
    try:
        import slot_pin  # noqa: PLC0415
        return slot_pin.on()
    except Exception:  # noqa: BLE001
        return False


def _server():
    """(base http url, slot id) of HER llama-server, or None."""
    try:
        import model_server  # noqa: PLC0415
        import slot_pin  # noqa: PLC0415
        if not model_server.enabled():
            return None
        return "http://127.0.0.1:%d" % model_server.port(), slot_pin.HELPER_SLOT
    except Exception:  # noqa: BLE001
        return None


def _http(url, body=None, timeout=1.0):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def slot_busy(base, slot, timeout=0.5) -> bool:
    """True when slot `slot` is processing, or when that cannot be read (unknown counts as busy)."""
    try:
        for s in _http(base + "/slots", timeout=timeout) or []:
            if int(s.get("id", -1)) == int(slot):
                return bool(s.get("is_processing"))
        return True    # no such slot: the server is single-slot, so asking would queue behind her
    except Exception:  # noqa: BLE001
        return True


def wait_on() -> bool:
    return os.environ.get(WAIT_SWITCH, "0").strip() == "1"


def _hold(base, slot) -> Optional[str]:
    """ASTRA_DECIDE_WAIT: why the helper should not ask right now, or None. "helper busy": its own slot is still
    processing (e.g. a timed-out request the server has not dropped yet). "her prefill": her slot is reading a
    prompt (processing, nothing generated yet); a 1-token read batched behind that misses its 2 s, so it waits
    and lets her go first. Unknown counts as "unknown" (wait, as slot_busy counts it busy)."""
    try:
        import slot_pin  # noqa: PLC0415
        her = int(slot_pin.HER_SLOT)
    except Exception:  # noqa: BLE001
        her = 0
    try:
        slots = _http(base + "/slots", timeout=0.5) or []
    except Exception:  # noqa: BLE001
        return "unknown"
    mine = [x for x in slots if int(x.get("id", -1)) == int(slot)]
    if not mine:
        return "helper busy"
    if mine[0].get("is_processing"):
        return "helper busy"
    for x in slots:
        if int(x.get("id", -1)) == her and x.get("is_processing"):
            nt = (x.get("next_token") or [{}])[0] or {}
            if "n_decoded" in nt and int(nt.get("n_decoded") or 0) == 0:
                return "her prefill"
    return None


def ask_patient(state, question, queued_at, timeout: float = TIMEOUT_S, wait_s: float = WAIT_S,
                max_age_s: float = MAX_AGE_S, sleep=time.sleep) -> Dict[str, Any]:
    """ASTRA_DECIDE_WAIT: ask_full, but wait (polling /slots every POLL_S) while the helper slot is busy or her
    slot is mid-prefill, and try again after a "slot busy"/"timeout", until wait_s from now or max_age_s from
    queued_at, whichever is first. A read already older than max_age_s gets one plain ask_full. Adds
    "wait_ms", "tries", "held" to the result; "ms" is the last ask's own time. Never raises; only this helper
    thread waits."""
    t0 = time.monotonic()
    tries, held = 0, {}
    res: Dict[str, Any] = {"p": None, "mass": None, "ms": 0.0, "status": "off", "prompt_n": None}
    try:
        if not on():
            return res
        srv = _server()
        stop = t0 + max(0.0, min(float(wait_s), float(queued_at) + float(max_age_s) - time.time()))
        while True:
            why = _hold(srv[0], srv[1]) if srv else None
            if why and time.monotonic() + POLL_S < stop:
                held[why] = held.get(why, 0) + 1
                sleep(POLL_S)
                continue
            a0 = time.monotonic()
            res = ask_full(state, question, timeout)
            tries += 1
            if not res.get("ms"):
                res["ms"] = round((time.monotonic() - a0) * 1000.0, 1)
            if res.get("status") in ("slot busy", "timeout") and time.monotonic() + POLL_S < stop:
                sleep(POLL_S)
                continue
            break
    except Exception as exc:  # noqa: BLE001
        res["status"] = "error: %s" % type(exc).__name__
    res["wait_ms"] = round((time.monotonic() - t0) * 1000.0 - float(res.get("ms") or 0), 1)
    res["tries"] = tries
    res["held"] = held
    return res


def _ntok(base, text, timeout):
    return len(_http(base + "/tokenize", {"content": text}, timeout=timeout).get("tokens") or [])


def _user_text(state, question):
    return "Text:\n%s\n\nQuestion: %s" % (state, question)


def fit(base, state, question, deadline):
    """The user text, with `state` trimmed (head kept, then tail) until the whole prompt fits."""
    state = str(state or "")
    question = " ".join(str(question or "").split())[:400]
    global _sys_tokens
    if _sys_tokens is None:
        _sys_tokens = _ntok(base, SYS, max(0.05, deadline - time.monotonic()))
    budget = MAX_PROMPT_TOKENS - TEMPLATE_MARGIN - _sys_tokens
    text = _user_text(state, question)
    for _ in range(6):
        n = _ntok(base, text, max(0.05, deadline - time.monotonic()))
        if n <= budget:
            return text
        keep = max(0, int(len(state) * (budget / float(n)) * 0.92) - 8)
        head = keep * 2 // 3
        state = state[:head] + " ... " + state[len(state) - (keep - head):] if keep > 0 else ""
        text = _user_text(state, question)
    raise ValueError("prompt does not fit")


def ask_full(state, question, timeout: float = TIMEOUT_S) -> Dict[str, Any]:
    """{"p": float|None, "mass", "ms", "status", "prompt_n"}. Never raises."""
    t0 = time.monotonic()
    out: Dict[str, Any] = {"p": None, "mass": None, "ms": 0.0, "status": "off", "prompt_n": None}
    try:
        if not on():
            return out
        srv = _server()
        if srv is None:
            out["status"] = "not her server"
            return out
        base, slot = srv
        deadline = t0 + float(timeout)
        if slot_busy(base, slot, timeout=min(0.5, timeout)):
            out["status"] = "slot busy"
            return out
        text = fit(base, state, question, deadline)
        left = deadline - time.monotonic()
        if left <= 0.05:
            out["status"] = "timeout"
            return out
        body = {"model": "decide", "temperature": 0, "max_tokens": 1, "logprobs": True, "top_logprobs": 10,
                "id_slot": slot, "cache_prompt": True,
                "messages": [{"role": "system", "content": SYS}, {"role": "user", "content": text}]}
        r = _http(base + "/v1/chat/completions", body, timeout=left)
        lp = r["choices"][0]["logprobs"]["content"][0]["top_logprobs"]
        py = sum(math.exp(x["logprob"]) for x in lp if str(x.get("token", "")).strip().lower() == "yes")
        pn = sum(math.exp(x["logprob"]) for x in lp if str(x.get("token", "")).strip().lower() == "no")
        out["mass"] = round(py + pn, 4)
        out["prompt_n"] = (r.get("timings") or {}).get("prompt_n")
        if py + pn < MIN_MASS:
            out["status"] = "not yes/no"
        else:
            out["p"] = py / (py + pn)
            out["status"] = "ok"
    except Exception as exc:  # noqa: BLE001 -- a helper must never raise into her path
        out["status"] = "timeout" if "timed out" in str(exc).lower() else ("error: %s" % type(exc).__name__)
    out["ms"] = round((time.monotonic() - t0) * 1000.0, 1)
    return out


def ask(state, question, timeout: float = TIMEOUT_S) -> Optional[float]:
    return ask_full(state, question, timeout).get("p")


# ----------------------------------------------------------------- shadow (log only)
def sha(text) -> str:
    return hashlib.sha1(str(text or "").encode("utf-8", "replace")).hexdigest()[:16]


def _log(rec):
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        path = os.path.join(LOG_DIR, "shadow-%s.jsonl" % time.strftime("%Y%m%d"))
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
    except Exception:  # noqa: BLE001
        pass


def note(kind, data) -> None:
    """A plain log line, no model call (e.g. which tools a turn used, for proxy labels)."""
    if on():
        _log({"ts": time.time(), "kind": kind, "note": data})


def peek(key) -> Optional[Dict[str, Any]]:
    """The finished record for `key`, if there is one. Never waits."""
    with _lock:
        v = _values.get(str(key))
        return dict(v) if v else None


def shadow(kind, state, question, *, code=None, key=None, meta=None) -> bool:
    """Queue one question; True when queued. Returns at once. Never raises."""
    try:
        if not on():
            return False
        key = str(key or "%s|%s|%s" % (kind, sha(state), sha(question)))
        now = time.time()
        with _lock:
            t = _seen.get(key)
            if t is not None and now - t < DEDUPE_S:
                stats["dupes"] += 1
                return False
            _seen[key] = now
            _seen.move_to_end(key)
            while len(_seen) > 2000:
                _seen.popitem(last=False)
        try:
            _q.put_nowait({"ts": now, "kind": kind, "state": str(state or ""), "question": question,
                           "code": code, "key": key, "meta": meta})
            stats["queued"] += 1
        except queue.Full:
            stats["dropped"] += 1
            return False
        _ensure_worker()
        return True
    except Exception:  # noqa: BLE001
        return False


def _ensure_worker():
    global _worker
    with _lock:
        if _worker is None or not _worker.is_alive():
            _worker = threading.Thread(target=_run, name="astra-decide-shadow", daemon=True)
            _worker.start()


def _run():
    while True:
        item = _q.get()
        try:
            if wait_on():
                res = ask_patient(item["state"], item["question"], item["ts"])
            else:
                res = ask_full(item["state"], item["question"])
            stats["asked"] += 1
            if res.get("p") is None:
                stats["none"] += 1
            rec = {"ts": item["ts"], "kind": item["kind"], "key": item["key"], "question": item["question"],
                   "state": item["state"][:1500], "state_sha": sha(item["state"]), "code": item["code"],
                   "meta": item["meta"], "lag_ms": round((time.time() - item["ts"]) * 1000.0, 1), **res}
            with _lock:
                _values[item["key"]] = {"p": res.get("p"), "status": res.get("status"),
                                        "question": item["question"], "kind": item["kind"], "at": time.time()}
                _values.move_to_end(item["key"])
                while len(_values) > 2000:
                    _values.popitem(last=False)
            _log(rec)
        except Exception:  # noqa: BLE001
            pass
        finally:
            _q.task_done()


# ----------------------------------------------------------------- fixed questions (system wording)
Q_WEB = "Does this message ask for information that needs a web search or a look-up online?"
TOOL_QUESTIONS = {   # group (memory_agent.TOOL_GROUPS key) -> what the tool does
    "web": "searching the web or reading a web page",
    "paint": "painting on her canvas or looking at it",
    "notebooks": "reading or writing her notebooks",
    "game": "playing one of her games",
    "interests": "reading or updating her list of interests",
    "learning": "reading her training and adapter status",
    "camera": "looking through the room camera",
}
Q_TOOL = "Would a tool for {what} help answer this message?"
Q_PAPER = "Is this paper about what the search asks for?"
Q_RECEIPT = "Did this tool step succeed?"
Q_ADDR = "Is the last message addressed to {name}?"


def tool_key(text, group):
    return "tool|%s|%s" % (sha(text), group)


def paper_key(query, paper):
    pid = str(paper.get("doi") or paper.get("id") or paper.get("title") or "")
    return "paper|%s|%s" % (sha(query), sha(pid))


def addr_key(msg_id, name):
    return "addr|%s|%s" % (msg_id, str(name).strip().lower())


# hooks: each returns None, never raises, never waits
def shadow_web(text, result):
    shadow("web", str(text or "")[:3000], Q_WEB, code=bool(result))


_reach_noted: "collections.OrderedDict[str, float]" = collections.OrderedDict()


def shadow_tools(text, names):
    """names: the tool names in reach by the rules. None = a prefetch before the rules ran (code unknown)."""
    if not on():
        return
    known = names is not None
    names = set(names or ())
    try:
        import memory_agent as _ma  # noqa: PLC0415
        groups = getattr(_ma, "TOOL_GROUPS", {})
    except Exception:  # noqa: BLE001
        groups = {}
    for group, what in TOOL_QUESTIONS.items():
        in_reach = bool(names & set(groups.get(group) or ()))
        shadow("tool", str(text or "")[:3000], Q_TOOL.format(what=what),
               code=in_reach if known else None, key=tool_key(text, group), meta={"group": group})
    if known:   # the rules' reach, once per text, so a prefetched record can still be joined to it
        k = sha(text)
        with _lock:
            fresh = k not in _reach_noted
            _reach_noted[k] = time.time()
            while len(_reach_noted) > 500:
                _reach_noted.popitem(last=False)
        if fresh:
            note("tool_reach", {"text_sha": k, "groups": sorted(g for g in TOOL_QUESTIONS
                                                                 if names & set(groups.get(g) or ()))})


def shadow_papers(query, merged, kept):
    if not on():
        return
    kept_ids = {id(p) for p in (kept or [])}
    for p in list(merged or [])[:8]:
        state = "Search: %s\nPaper title: %s\nAbstract: %s" % (query, p.get("title") or "", str(p.get("abstract") or "")[:1500])
        shadow("paper", state, Q_PAPER, code=id(p) in kept_ids, key=paper_key(query, p),
               meta={"title": str(p.get("title") or "")[:200], "doi": p.get("doi")})


def shadow_receipts(user_text, receipts):
    if not on():
        return
    used = []
    for r in list(receipts or [])[:12]:
        if not isinstance(r, dict):
            continue
        try:
            import memory_agent as _ma  # noqa: PLC0415
            name = str(_ma._tool_name(r) or "?")
        except Exception:  # noqa: BLE001
            name = str((r.get("arguments") or {}).get("action") or "?")
        if r.get("success"):
            used.append(name)
        body = r.get("result") if r.get("success") else r.get("error")
        try:
            body = json.dumps(body, ensure_ascii=False, default=str)
        except Exception:  # noqa: BLE001
            body = str(body)
        shadow("receipt", "Tool: %s\nResult: %s" % (name, body[:1500]), Q_RECEIPT,
               code=bool(r.get("success")), meta={"tool": name})
    note("turn_tools", {"text_sha": sha(user_text), "used": used})


def shadow_addressee(lines, msg_id, author, text, candidates, *, meta=None):
    if not on():
        return
    state = "Conversation, oldest first:\n%s\nLast message, from %s: %s" % ("\n".join(lines[-6:]), author, text)
    for name in list(dict.fromkeys(c for c in candidates if c))[:4]:
        shadow("addr", state, Q_ADDR.format(name=name), key=addr_key(msg_id, name),
               meta={"name": name, "author": author, **(meta or {})})
