"""frustration_repeats (Wren, staged 29 Oct 2026; Jasper asked 29 Oct: "id rather repeats or laziness was what
drives frustration, i dont want trying to cost and wrong to be punished").

ASTRA_FRUSTRATION_REPEATS (default off; only "1" turns it on). One number, `level()`, in [0, 1]. It rests at 0
and decays back to 0 (half-life about 10 minutes). It goes up a little for these only:

  repeats   - the same EXPERIMENT code run again unchanged (the name does not count), the same name-only EXPERIMENT
              run again on an unchanged file, or the same RECORD / VERIFY / PATCH / FORGE / DEBUG text sent again
              unchanged - unchanged from her last command of that verb that actually ran (within 24 h); more when it also gives the same error as before;
              the same failing action sent 3 times in a row with only spacing / quotes / markdown changed.
  laziness  - 4 commands in a row that are not work (not EXPERIMENT / RECORD / VERIFY / PATCH / FORGE / DEBUG,
              and not READ / SEARCH / CITE / SLEEP, which can be part of the work) while an obligation is open in
              continuity/ledger.json; a failed experiment of hers (crash or timeout) followed by 3 commands with
              no attempt at a fix.

It never goes up for a first try, a new attempt, a changed fix, a wrong result, a refused claim that she then
changes, a critic grade, a preflight or static-check abort, a [SIGNATURE] refusal, a refusal that is not about
her code, or anything in curiosity's own retries (curiosity never re-runs unchanged code).

It is numbers only. No words in her voice, no labels on her choices. It never blocks, changes or delays a
command: observe() is called after the command has run and returns nothing. Each rise is logged as
[FRUSTRATION] +x -> level (reason: ...). State: data/frustration_repeats.json.
"""
import hashlib
import json
import math
import os
import re
import threading
import time

SW = "ASTRA_FRUSTRATION_REPEATS"
_LOCK = threading.Lock()

HALF_LIFE_S = 600.0          # back to rest: 0.20 -> 0.10 in 10 min -> 0.025 in 30 min
STEP_REPEAT = 0.10           # same command re-run unchanged
STEP_SAME_ERROR = 0.15       # ... and it gave the same error again
STEP_LOOP = 0.15             # same failing action, 3 in a row, only cosmetic changes
STEP_LAZY = 0.08             # 4 non-work commands in a row with an obligation open
STEP_UNFIXED = 0.08          # a failed experiment, then 3 commands with no fix tried
CAP = 0.6                    # never above this
WINDOW_S = 24 * 3600         # repeats are looked for in the last 24 hours ...
KEEP = 60                    # ... and the last 60 attempts
LOOP_N = 3
LAZY_N = 4
UNFIXED_K = 3

ATTEMPT = ("EXPERIMENT", "RECORD", "VERIFY", "PATCH", "FORGE", "DEBUG")
FIX = ("EXPERIMENT", "PATCH", "DEBUG", "FORGE")
NEUTRAL = ("READ", "SEARCH", "CITE", "SLEEP", "")
SIDE = ("curio", "friction_")   # curiosity's and friction's own experiments: scheduled for her, never counted
OPEN_MODES = ("gather_evidence", "verify_claim", "record_experiment", "repair", "cite_research")
RAN = ("success", "crash", "timeout", "hold", "record_refused", "record_experiment", "record_reasoning",
       "record_literature", "verify_ok", "verify_use", "ran")
ERRORS = ("crash", "timeout", "record_refused")

_EXC = re.compile(r"^\s*([A-Za-z_][\w.]*(?:Error|Exception|Exit|Interrupt|Warning))\b(.*)$")
_TIMEOUT = re.compile(r"ERROR: RUN '[^']*' timed out at \d+(?:\.\d+)?s\. Process killed\.")
_STATIC = re.compile(r"^(?:ERROR: )?(?:My|This) EXPERIMENT has \d+ problems?\. Fix them together:")
_RECORDED = re.compile(r"^SUCCESS: recorded (experiment|reasoning|literature) evidence on ")


def on() -> bool:
    return os.environ.get(SW) == "1"


def _dir() -> str:
    d = os.environ.get("ASTRA_FRUSTRATION_DIR")
    return d or os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")


def _path() -> str:
    return os.path.join(_dir(), "frustration_repeats.json")


def verb_of(command) -> str:
    m = re.match(r"\s*\**\s*([A-Z_]+)\s*\**\s*:", str(command or ""))
    return m.group(1) if m else ""


def _args(command) -> str:
    s = str(command or "")
    return s.split(":", 1)[1] if ":" in s else ""


def _ws(s) -> str:
    return " ".join(str(s or "").replace("**", " ").split())


def _loose(s) -> str:
    return re.sub(r"[\s`'\"*_|>\-]+", "", str(s or "").lower())


def _h(s) -> str:
    return hashlib.sha1(s.encode("utf-8", "replace")).hexdigest()[:16]


def exp_parts(command):
    """(name, body) of an EXPERIMENT command; body '' when it is name-only."""
    a = _args(command).strip()
    if "|" in a:
        name, body = a.split("|", 1)
    else:
        name, body = a, ""
    return name.split("@")[0].strip().strip("*` ")[:120], body.strip()


def _exp_file(workspace, name) -> str:
    if not workspace or not name:
        return ""
    s = re.sub(r"[^A-Za-z0-9_]+", "_", name).strip("_").lower()
    s = s[4:] if s.startswith("exp_") else s
    for cand in (f"exp_{s}.py", f"{name}.py", f"{s}.py"):
        p = os.path.join(workspace, "paper", "experiments", cand)
        if os.path.isfile(p):
            return p
    return ""


def command_key(command, workspace="") -> str:
    """What 'the same command' means. EXPERIMENT: the code with spacing normalised, the name left out; a
    name-only EXPERIMENT: its name plus the file's content. Other verbs: the text with spacing normalised."""
    verb = verb_of(command)
    if verb == "EXPERIMENT":
        name, body = exp_parts(command)
        if body:
            return "EXPERIMENT|" + _h(_ws(body))
        p = _exp_file(workspace, name)
        try:
            with open(p, "rb") as f:
                fh = hashlib.sha1(f.read()).hexdigest()[:16]
        except Exception:  # noqa: BLE001
            fh = "nofile"
        return "EXPERIMENT@" + name.lower() + "|" + fh
    return verb + "|" + _h(_ws(_args(command)))


def target_of(command) -> str:
    verb = verb_of(command)
    if verb == "EXPERIMENT":
        return "EXPERIMENT:" + exp_parts(command)[0].lower()
    m = re.search(r"\b(C\d+)\b", _args(command))
    return verb + ":" + (m.group(1) if m else _ws(_args(command))[:40].lower())


def _label(command) -> str:
    return target_of(command).split(":", 1)[-1]


def classify(command, result) -> str:
    """The outcome, from the reply text. '' = not her command's own result (left out entirely)."""
    verb = verb_of(command)
    head = str(result or "").lstrip()
    if head.startswith("ABORTED BY PREFLIGHT") or head.startswith("[SIGNATURE]") or _STATIC.match(head):
        return ""
    if verb == "EXPERIMENT":
        if head.startswith("SUCCESS"):
            return "success"
        if "failed (attempt" in head.split("\n", 1)[0]:
            return "timeout" if _TIMEOUT.search(head) else "crash"
        if ("so it is NOT recorded as a result" in head.split("RUN OUTPUT:", 1)[0]
                or head.startswith("EXPERIMENT DOWNGRADED")):
            return "hold"
        return ""
    if verb == "RECORD":
        m = _RECORDED.match(head)
        return ("record_" + m.group(1)) if m else "record_refused"
    if verb == "VERIFY":
        return "verify_ok" if head.startswith("SUCCESS: verified") else "verify_use"
    return "ran"


def error_fp(result) -> str:
    """The error, with numbers, paths and ids taken out, so 'the same error' means the same kind and message."""
    text = str(result or "")
    if _TIMEOUT.search(text):
        return "timeout"
    run = text.split("RUN OUTPUT:", 1)[1] if "RUN OUTPUT:" in text else text
    run = run.split("DEBUG OUTPUT:", 1)[0]
    exc = [m for m in map(_EXC.match, run.splitlines()) if m]
    s = (exc[-1].group(1) + exc[-1].group(2)) if exc else text.strip().split("\n", 1)[0]
    s = re.sub(r"[0-9a-f]{8,}", "#", s.lower())
    s = re.sub(r"\d+(\.\d+)?", "#", s)
    s = re.sub(r"[\\/][^\s'\"]+", "/p", s)
    return _h(_ws(s)[:300])


def _empty() -> dict:
    return {"level": 0.0, "ts": 0.0, "recent": [], "filler": 0, "unfixed": None, "last": ""}


def _load() -> dict:
    try:
        with open(_path(), encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict):
            e = _empty()
            e.update(d)
            return e
    except Exception:  # noqa: BLE001
        pass
    return _empty()


def _save(d: dict) -> None:
    os.makedirs(_dir(), exist_ok=True)
    tmp = _path() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=1)
    os.replace(tmp, _path())


def _decayed(level: float, since: float, now: float) -> float:
    if level <= 0 or since <= 0:
        return 0.0
    return level * math.pow(0.5, max(0.0, now - since) / HALF_LIFE_S)


def level(now=None) -> float:
    """The current number (0 when off, unread, or rested)."""
    if not on():
        return 0.0
    now = time.time() if now is None else now
    with _LOCK:
        d = _load()
    return round(_decayed(float(d.get("level") or 0), float(d.get("ts") or 0), now), 3)


def last_reason() -> str:
    with _LOCK:
        return str(_load().get("last") or "")


def _obligation_open(workspace) -> bool:
    if not workspace:
        return False
    try:
        with open(os.path.join(os.path.abspath(workspace), "continuity", "ledger.json"),
                  encoding="utf-8", errors="replace") as f:
            ob = (json.load(f) or {}).get("active_obligation")
        return isinstance(ob, dict) and str(ob.get("mode") or "") in OPEN_MODES
    except Exception:  # noqa: BLE001
        return False


def decide(state: dict, command, result, workspace="", now=None, obligation_open=None):
    """Pure step: returns (rises, new_state) where rises is a list of (amount, reason). No file, no log."""
    now = time.time() if now is None else now
    d = json.loads(json.dumps(state))
    verb = verb_of(command)
    outcome = classify(command, result)
    rises = []
    if verb in ATTEMPT and outcome:
        name = exp_parts(command)[0] if verb == "EXPERIMENT" else ""
        curio = name.lower().startswith(SIDE)
        key = command_key(command, workspace)
        err = error_fp(result) if outcome in ERRORS else ""
        recent = [r for r in d["recent"] if now - float(r.get("ts") or 0) <= WINDOW_S][-KEEP:]
        # "unchanged" means unchanged from her last command of this verb that actually ran: going back to
        # code that ran hours ago, after a different try in between, is a change and does not count.
        last = next((r for r in reversed(recent) if r.get("verb") == verb and r.get("outcome") in RAN
                     and not str(r.get("name") or "").lower().startswith(SIDE)), None)
        prev = last if (last is not None and last.get("key") == key) else None
        if prev is not None and not curio:
            if err and prev.get("err") == err:
                rises.append((STEP_SAME_ERROR, f"the same error after an unchanged retry of {verb} "
                                               f"{name or _label(command)} (first sent {_clock(prev['ts'])})"))
            else:
                rises.append((STEP_REPEAT, f"the same {verb} re-run unchanged "
                                           f"({name or _label(command)}; first sent {_clock(prev['ts'])})"))
        entry = {"ts": now, "verb": verb, "name": name, "key": key, "loose": _h(_loose(_args(command))),
                 "target": target_of(command), "outcome": outcome, "err": err}
        recent.append(entry)
        d["recent"] = recent[-KEEP:]
        tail = d["recent"][-LOOP_N:]
        if (not rises and not curio and err and len(tail) == LOOP_N
                and all(r.get("err") == err and r.get("loose") == entry["loose"]
                        and r.get("target") == entry["target"] for r in tail)):
            rises.append((STEP_LOOP, f"the same failing {verb} sent {LOOP_N} times in a row with only "
                                     f"spacing or quotes changed ({target_of(command)})"))
        # a failed experiment of hers: wait for a fix
        if verb == "EXPERIMENT" and outcome in ("crash", "timeout") and not curio:
            d["unfixed"] = {"name": name, "ts": now, "k": 0}
        elif verb in FIX:
            d["unfixed"] = None
        d["filler"] = 0
    elif verb in ATTEMPT:
        # aborted or refused before it was hers to own: neutral, but she did try, so not idle
        d["filler"] = 0
        if verb in FIX:
            d["unfixed"] = None
    elif verb not in NEUTRAL:
        open_ = _obligation_open(workspace) if obligation_open is None else bool(obligation_open)
        d["filler"] = int(d.get("filler") or 0) + 1 if open_ else 0
        if open_ and d["filler"] % LAZY_N == 0:
            rises.append((STEP_LAZY, f"{d['filler']} commands in a row that were not work while an "
                                     f"obligation was open (last: {verb})"))
        u = d.get("unfixed")
        if isinstance(u, dict):
            u["k"] = int(u.get("k") or 0) + 1
            if u["k"] == UNFIXED_K:
                rises.append((STEP_UNFIXED, f"experiment {u.get('name')} failed at {_clock(u.get('ts'))} and "
                                            f"{UNFIXED_K} commands followed with no fix tried"))
                d["unfixed"] = None
    return rises, d


def _clock(ts) -> str:
    try:
        return time.strftime("%H:%M", time.localtime(float(ts)))
    except Exception:  # noqa: BLE001
        return "?"


def observe(command, result, workspace="", log=None, now=None) -> None:
    """Called after a command ran. Off: does nothing at all. Never raises into the caller's path (the caller
    wraps it too), never returns anything that could change her command or its reply."""
    if not on():
        return
    now = time.time() if now is None else now
    with _LOCK:
        d = _load()
        lvl = _decayed(float(d.get("level") or 0), float(d.get("ts") or 0), now)
        rises, d = decide(d, command, result, workspace=workspace, now=now)
        for amount, reason in rises:
            new = min(CAP, lvl + amount)
            if log is not None:
                log.info(f"[FRUSTRATION] +{new - lvl:.2f} -> {new:.2f} (reason: {reason})")
            lvl = new
            d["last"] = f"{reason} at {_clock(now)}"
        d["level"] = round(lvl, 4)
        d["ts"] = now
        _save(d)


def plain_fact(now=None) -> str:
    """For affect.describe() only, only when on and above 0.01: a number and what raised it, nothing more."""
    if not on():
        return ""
    lv = level(now)
    if lv < 0.01:
        return ""
    return f" Repeats/avoidance count: {lv:.2f} (last rise: {last_reason()})."
