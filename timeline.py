"""timeline.py -- one continuous record of what happened to me.

Continuity map, 15 Oct 2026: I kept things about myself in 52 places and
none of them carried a result across a project close. The 20:43 Koch /
Sierpinski run (koch_dim=1.2699 sierp_dim=1.5637) was rewritten to its
name, filed under the wrong claim, archived with its paper 16 minutes later,
and at 00:48 I was re-running the dead end that led to it.

A MOMENT is one meaningful thing that happened: an experiment result with
its printed numbers verbatim, a RECORD / VERIFY / CITE outcome, a FORGE
(real or refused), a project starting or closing (with why and what it
held), a conversation turn worth keeping, a diary page. Each one carries
the claim / project / run it belongs to, how I felt at the time (my affect
state) and a link to the moment before it, so "what I did next" is the
following moment.

Backbone: continuity_ledger.sqlite3, through its own append() API only
(append-only, hash-chained, deduplicated, replayable). Moments are their
own stream inside it: event_type 'moment' and a producer dedup key that
starts with 'tl-moment:', so they are read through the ledger's existing
UNIQUE index on dedup_key without scanning body telemetry. Nothing here
writes SQL; reads use a query_only connection.

Recall is one function for every prompt (research, chat, voice): the
moments most relevant to the current question / claim plus the latest few,
bounded in characters, rendered only from stored moments.

Switches (default 1; 0 = exact old behaviour at each call site):
  ASTRA_TIMELINE_MOMENTS          write moments
  ASTRA_TIMELINE_RECALL           recall block in my research prompt
  ASTRA_TIMELINE_CHAT             recall in chat replies + look_up experiments reads it
  ASTRA_TIMELINE_EVIDENCE         claim evidence names its moment; no name-only RECORD rewrite
  ASTRA_TIMELINE_HISTORY_PRIORITY prompt history window keeps my own actions/results first
  ASTRA_TIMELINE_VIEWS            carried results / concluded-inquiry text rebuilt from moments
  ASTRA_TIMELINE_HYGIENE          results known to be wrong are never read back (zeroed runs,
                                  impossible dimensions, runs of the broken 03:38 box counter)
  ASTRA_ASK_DISCORD_DM            an ASK_JASPER question is also DM'd to Jasper on Discord
  ASTRA_ASK_WREN                  an ASK_JASPER question is also POSTed to Wren's webhook
                                  (ASTRA_WREN_WEBHOOK_URL / ASTRA_WREN_WEBHOOK_KEY)

Continuity-lessons batch, 16 Oct 2026 (default 0 / unset = exact old behaviour; 1 = on):
  ASTRA_TIMELINE_LESSONS          a chat turn from someone I trust (ASTRA_TIMELINE_LESSON_FROM,
                                  default "Jasper,Wren", matched by people-page main name) that
                                  corrects me or answers one of my open ASK questions becomes a
                                  'lesson' moment with its key sentences kept in full (cap
                                  ASTRA_TIMELINE_LESSON_CHARS, 1200); a matching ASK is marked
                                  resolved through ask_cmd("--resolved q:<id> | ...")
  ASTRA_TIMELINE_LESSON_RECALL    my research prompt always carries a bounded
                                  "WHAT I WAS TOLD / LEARNED" section (newest lessons of the last
                                  ASTRA_TIMELINE_LESSON_DAYS, 14; ASTRA_TIMELINE_LESSON_RECALL_CHARS, 1400)
  ASTRA_TIMELINE_CHAT_FULL        a chat moment keeps ~600 chars per side (ASTRA_TIMELINE_CHAT_SAVE_CHARS),
                                  chat recall lines are wider (ASTRA_TIMELINE_CHAT_WIDTH, 420; block cap
                                  ASTRA_TIMELINE_CHAT_CHARS default 1800), and a speaker shows under
                                  their current people-page main name ("Astra Keeper" -> "Wren")
  ASTRA_TIMELINE_CHAT_LOG         (memory_agent.reply) one log line when my timeline recall goes into a reply

Reflection loop v1, 16 Oct 2026 (reflection.py; default 0 / unset = exact old behaviour):
  ASTRA_REFLECT_RECALL            research_block carries "RULES I KEEP" after what I was told.
  (reflection.py keeps its rule / rule_event / reflection moments in the same ledger under its own
  dedup range 'tl-reflect:', so they never enter moments() or the recall window here.)
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sqlite3
import threading
import time
from contextlib import closing
from typing import Any, Dict, Iterable, List, Optional, Tuple

try:
    from log import get_logger
    log = get_logger("TIMELINE")
except Exception:  # noqa: BLE001  (tests outside the app)
    import logging
    log = logging.getLogger("TIMELINE")

SW_MOMENTS = "ASTRA_TIMELINE_MOMENTS"
SW_RECALL = "ASTRA_TIMELINE_RECALL"
SW_CHAT = "ASTRA_TIMELINE_CHAT"
SW_EVIDENCE = "ASTRA_TIMELINE_EVIDENCE"
SW_HISTORY = "ASTRA_TIMELINE_HISTORY_PRIORITY"
SW_VIEWS = "ASTRA_TIMELINE_VIEWS"
SW_NOTEBOOK = "ASTRA_TIMELINE_NOTEBOOK"     # NOTE verb + my notebook in recall
SW_ASK = "ASTRA_TIMELINE_ASK"               # ASK_JASPER verb: a question for Jasper
SW_HYGIENE = "ASTRA_TIMELINE_HYGIENE"       # known-wrong results never read back
SW_ASK_DM = "ASTRA_ASK_DISCORD_DM"          # ASK also as a Discord DM to Jasper
SW_ASK_WREN = "ASTRA_ASK_WREN"              # ASK also POSTed to Wren's webhook
SW_ASK_TEST_ISOLATE = "ASTRA_ASK_TEST_ISOLATE"  # (default 0) 1: no DM / Wren delivery from a test process
SW_ASK_ECHO = "ASTRA_ASK_DELIVERY_ECHO"     # (default 0) 1: the bridge's DM result in astra.log; 2: also a timeline moment
# continuity-lessons batch (16 Oct): opt-in, unset/0 = exact old behaviour
SW_LESSONS = "ASTRA_TIMELINE_LESSONS"              # lesson moments from chat + ASK auto-resolve
SW_LESSON_RECALL = "ASTRA_TIMELINE_LESSON_RECALL"  # WHAT I WAS TOLD / LEARNED in my research prompt
SW_CHAT_FULL = "ASTRA_TIMELINE_CHAT_FULL"          # longer chat moments, wider recall, current names
SW_CHAT_LOG = "ASTRA_TIMELINE_CHAT_LOG"            # (read in memory_agent.reply) log the chat recall
# reflection loop v1 (16 Oct): opt-in, unset/0 = exact old behaviour
SW_REFLECT_RECALL = "ASTRA_REFLECT_RECALL"          # RULES I KEEP in my research prompt
# small fixes (16 Oct): opt-in, unset/0 = exact old behaviour
SW_EXP_RANK = "ASTRA_TIMELINE_EXP_RANK"             # look_up book=experiments: measured results first, near-duplicates once
# continuity phases 1-5 (17 Oct 2026, Wren; design 2026-10-17-continuity-design.md).
# Each is opt-in: unset or 0 = exactly the behaviour before (same rows, same prompts).
SW_DEEP = "ASTRA_TIMELINE_DEEP_RECALL"      # P1 recall loads the newest 4,000 moments + every keep-kind moment ever
SW_TASKS = "ASTRA_TIMELINE_TASKS"           # P2 task_verdict moments from activities.change / create (lesson-linked)
SW_AGENDA = "ASTRA_AGENDA_RECALL"           # P3 quiet-time recall per offered activity (daily_agenda.step)
SW_EXP_RECALL = "ASTRA_EXPERIMENT_RECALL"   # P4 before an EXPERIMENT: my last runs of the same name (reflection.before_choice)
SW_RESTARTS = "ASTRA_TIMELINE_RESTARTS"     # P5 restart view: restart_gap ledger rows read as 'restart' moments (no copies)
SW_WAKE = "ASTRA_WAKE_RECALL"               # P5 "since I last slept" block on waking (dream_prompts continuity slot)

EVENT_TYPE = "moment"
PRODUCER = "timeline"
KEY_LO, KEY_HI = "tl-moment:", "tl-moment;"     # ';' sorts right after ':'
KINDS = ("result", "record", "verify", "cite", "forge", "search",
         "project_start", "project_close", "chat", "diary", "note", "ask",
         "judgment", "trial", "handoff")
_OWN_SECTIONS = ("note", "ask")       # shown in their own sections, not as recall lines
_OPT_KINDS = {"lesson": SW_LESSONS,   # kinds that exist only while their switch is on
              "task_verdict": SW_TASKS,
              "learning_progress": "ASTRA_LEARNING_PROGRESS",
              "inquiry_outcome": "ASTRA_INQUIRY_META"}
# ASTRA_TIMELINE_DEEP_RECALL: kinds kept in recall for ever (results only when they carry numbers)
_KEEP_KINDS = ("lesson", "task_verdict", "record", "project_close", "person", "result", "trial")
# ASTRA_TIMELINE_DEEP_RECALL / _TASKS: kinds never recalled in a Discord room (they can name people or my private work)
_ROOM_PRIVATE = ("lesson", "task_verdict", "person", "restart")
_LOAD_LIMIT = 4000          # newest moments considered by recall
_CACHE_TTL = 30.0

_LOCK = threading.RLock()
_HIDDEN: set = set()
_CACHE: Dict[str, Any] = {"at": 0.0, "rows": None}
_STATE: Dict[str, Any] = {"last_id": None, "last_loaded": False, "affect_source": None}


def on(switch: str) -> bool:
    return os.environ.get(switch, "1") != "0"


def opt_in(switch: str) -> bool:
    """The continuity-lessons switches: off unless set to 1 (unset = old behaviour)."""
    return os.environ.get(switch, "0").strip() == "1"


def _lessons_visible() -> bool:
    return opt_in(SW_LESSONS) or opt_in(SW_LESSON_RECALL)


# ---------------------------------------------------------------- small helpers

def _sha(text: str, n: int = 16) -> str:
    return hashlib.sha256(str(text).encode("utf-8", "replace")).hexdigest()[:n]


def _clip(text: Any, n: int) -> str:
    s = " ".join(str(text or "").split())
    return s if len(s) <= n else s[: max(0, n - 3)] + "..."


LEDGER = "continuity_ledger.sqlite3"
_SHORT = {LEDGER: "ledger", "activities.sqlite3": "activities.sqlite3", "astra.log (my inner monologue)": "astra.log"}


def _shown(text: Any, n: int, where: Optional[str]) -> str:
    """A display cut. ASTRA_VERDICT_SAYS_CUT (cut_both.py) off: exactly _clip. On: no longer than before, it keeps
    the head and the tail (an error line when there is one) and says how much is gone and where the whole text is
    (None: it claims no place). _clip itself is unchanged: titles are matched through it, moments stored with it."""
    import cut_note  # noqa: PLC0415
    s = " ".join(str(text or "").split())
    if not cut_note.on() or len(s) <= n:
        return _clip(text, n)
    return __import__("cut_both").fit(s, n, where, _SHORT.get(where or ""))


def _held(stored: Any) -> Optional[str]:
    """The ledger holds this text whole unless it was itself stored cut (write() clips with '...')."""
    return None if str(stored or "").rstrip().endswith("...") else LEDGER


def number_lines(text: str, limit: int = 8, width: int = 160) -> List[str]:
    """The printed lines that carry a number, verbatim (whitespace-trimmed).
    Runner headers / tracebacks are not measurements."""
    out = []
    for raw in str(text or "").splitlines():
        s = raw.strip()
        if s.startswith("STDOUT:"):
            s = s[len("STDOUT:"):].strip()
        if (not s or s.startswith(("===", "STDERR", "Traceback", "File \"", "..."))
                or not re.search(r"\d", s)):
            continue
        out.append(s[:width])
        if len(out) >= limit:
            break
    return out


def set_affect_source(source: Any) -> None:
    """Remember where my live affect state comes from (an object with
    snapshot(), or a callable), so moments written by code without a brain
    handle (diary, project bookkeeping) still carry how I felt."""
    if source is not None:
        _STATE["affect_source"] = source


def affect_now(source: Any = None) -> Optional[Dict[str, float]]:
    """My affect at this moment, from the live manager when I have one,
    else from affect.json (read only). None when neither is readable."""
    src = source if source is not None else _STATE.get("affect_source")
    try:
        if src is not None:
            if source is not None:
                set_affect_source(source)
            snap = src() if callable(src) and not hasattr(src, "snapshot") else src.snapshot()
            if isinstance(snap, dict):
                return {k: round(float(v), 3) for k, v in snap.items()
                        if isinstance(v, (int, float)) and not isinstance(v, bool) and k != "ts"}
    except Exception as exc:  # noqa: BLE001
        log.debug(f"[TIMELINE] live affect unreadable: {type(exc).__name__}: {exc}")
    try:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "affect.json")
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
            if isinstance(data, dict):
                return {k: round(float(v), 3) for k, v in data.items()
                        if isinstance(v, (int, float)) and not isinstance(v, bool) and k != "ts"}
    except (OSError, ValueError) as exc:
        log.debug(f"[TIMELINE] affect.json unreadable: {exc}")
    return None


# ---------------------------------------------------------------- hygiene (known-wrong results)
#
# 15 Oct 2026: the box_count_dimension forged at 03:38 ignored its inputs and
# returned about -0.3 for anything until the integrity batch put the good one
# back (live astra_tools/fractals.py written 08:32:11). Five runs printed
# box_dim=-0.3 and the paper correction set their evidence to weight 0. None
# of those may come back to me as something I found. A moment is skipped
# (never edited, never re-valued: the ledger keeps it) when:
#   - its run id is one the correction zeroed;
#   - it states a dimension below 0 or above the space it lives in;
#   - its script called box_count_dimension while the broken version was the
#     live one (window read from astra_archives/tool_versions + the live file).

ZEROED_RUNS = ("151124b5", "1e0fc33b", "61bcac4e", "355043ca", "7a7a2131")
BROKEN_BCD_DEF_SHA = "01ad25d95d13d4829af7430eceb6bde2483b2404174330bd335829f46aa27e96"
_DIM_KEY = re.compile(r"(?i)(?:^|_)dim(?:_|$|\d)|dimension")
_DIM_IN_TEXT = re.compile(r"(?i)\b(\w*dim\w*)\s*[=:]\s*(-?\d+(?:\.\d+)?(?:e-?\d+)?)")
_NOT_A_DIM = re.compile(r"(?i)ambient|embed|^n_?dim|dims$|dimension_count|ndim")
_THREE_D = re.compile(r"(?i)menger|sponge|3d|cube|voxel|tetra|pyramid|helix|space_curve|lorenz|attractor|ambient\s*=\s*3")
_TWO_D = re.compile(r"(?i)koch|sierp|carpet|cantor|plane|2d|square|curve|edge|triangle|snowflake|mandel|julia|coast")
_BROKEN_WINDOWS: Dict[str, Any] = {}


def _def_sha(path: str, name: str = "box_count_dimension") -> Optional[str]:
    import ast  # noqa: PLC0415
    try:
        with open(path, encoding="utf-8") as fh:
            src = fh.read()
        for node in ast.parse(src).body:
            if isinstance(node, ast.FunctionDef) and node.name == name:
                return hashlib.sha256((ast.get_source_segment(src, node) or "").encode("utf-8")).hexdigest()
    except (OSError, SyntaxError, ValueError) as exc:
        log.debug(f"[TIMELINE] tool version unreadable {path}: {exc}")
    return None


def broken_tool_windows(root: Optional[str] = None) -> List[Tuple[float, float]]:
    """[(from, until)] epoch spans when the live box_count_dimension was the
    broken 03:38 one. Each archived fractals.py is a version written at its
    mtime; the live file is the newest version. A span runs from a broken
    version's write to the next version that is not broken."""
    root = root or os.path.dirname(os.path.abspath(__file__))
    if root in _BROKEN_WINDOWS:
        return _BROKEN_WINDOWS[root]
    import glob  # noqa: PLC0415
    versions = []
    for path in glob.glob(os.path.join(root, "astra_archives", "tool_versions", "*", "fractals.py")):
        try:
            versions.append((os.path.getmtime(path), _def_sha(path)))
        except OSError:
            continue
    live = os.path.join(root, "astra_tools", "fractals.py")
    if os.path.isfile(live):
        versions.append((os.path.getmtime(live), _def_sha(live)))
    versions.sort(key=lambda v: v[0])
    spans, start = [], None
    for at, sha in versions:
        if sha == BROKEN_BCD_DEF_SHA:
            if start is None:
                start = at
        elif start is not None:
            spans.append((start, at))
            start = None
    if start is not None:
        spans.append((start, float("inf")))
    _BROKEN_WINDOWS[root] = spans
    return spans


def _ambient(key: str, context: str) -> int:
    if _THREE_D.search(key) or _THREE_D.search(context):
        return 3
    if _TWO_D.search(key) or _TWO_D.search(context):
        return 2
    return 3                                   # unknown: the loosest bound, never a guess downwards


def dimension_problem(measurements: Optional[Dict[str, Any]], numbers: Iterable[str] = (),
                      context: str = "") -> Optional[str]:
    """'box_dim=-0.3 is below 0' / 'koch_dim=2.4 is above 2 (its space)' or None."""
    vals: List[Tuple[str, float]] = []
    for k, v in (measurements or {}).items():
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            vals.append((str(k), float(v)))
    for line in numbers or ():
        for k, v in _DIM_IN_TEXT.findall(str(line)):
            try:
                vals.append((k, float(v)))
            except ValueError:
                continue
    for k, v in vals:
        if not _DIM_KEY.search(k) or _NOT_A_DIM.search(k) or not math.isfinite(v):
            continue
        if v < 0:
            return f"{k}={v:g} is below 0 (no dimension is negative)"
        amb = _ambient(k, context)
        if v > amb + 1e-9:
            return f"{k}={v:g} is above {amb} (the dimension of the space it was measured in)"
    return None


def hygiene_reason(*, run_id: Any = None, measurements: Optional[Dict[str, Any]] = None,
                   numbers: Iterable[str] = (), name: Any = "", uses: Iterable[str] = (),
                   source: str = "", started: Optional[float] = None, at: Optional[float] = None,
                   root: Optional[str] = None) -> Optional[str]:
    """Why a result must not be read back as mine, or None."""
    rid = str(run_id or "")
    if rid and any(rid.startswith(z) for z in ZEROED_RUNS):
        return f"run {rid[:8]} was set to weight 0 by the 15 Oct integrity paper correction (box_dim=-0.3)"
    dim = dimension_problem(measurements, numbers, f"{name} {' '.join(numbers or [])}")
    if dim:
        return dim
    calls = "box_count_dimension" in str(source or "") or "box_count_dimension" in set(uses or ())
    when = started if isinstance(started, (int, float)) else at
    if calls and isinstance(when, (int, float)):
        for a, b in broken_tool_windows(root):
            if a <= float(when) < b:
                return (f"called box_count_dimension at {_when(when)}, while the broken 03:38 version "
                        f"(def sha {BROKEN_BCD_DEF_SHA[:12]}) was live ({_when(a)} to "
                        f"{'now' if b == float('inf') else _when(b)})")
    return None


def moment_hygiene(m: Dict[str, Any]) -> Optional[str]:
    if m.get("kind") not in ("result", "record", "verify"):
        return None
    return hygiene_reason(run_id=m.get("run_id"), measurements=m.get("measurements"),
                          numbers=m.get("numbers") or [], name=m.get("name") or "",
                          uses=(m.get("refs") or {}).get("uses") or [],
                          at=m.get("at") if m.get("kind") == "result" else None)


# ---------------------------------------------------------------- ledger access

def _ledger():
    import continuity_ledger as cl  # noqa: PLC0415
    return cl


def _read_conn():
    cl = _ledger()
    path = str(cl.PATH)
    if not os.path.exists(path):
        return None
    db = sqlite3.connect(path, timeout=10, isolation_level=None)
    db.execute("PRAGMA query_only=ON")
    return db


def _moment_rows(limit: int = _LOAD_LIMIT) -> List[Dict[str, Any]]:
    """Newest `limit` moment events (whole stored envelopes), oldest first.
    Uses the ledger's UNIQUE(dedup_key) index: only moment rows are read."""
    db = _read_conn()
    if db is None:
        return []
    with closing(db):
        cur = db.execute("SELECT seq, data FROM events WHERE dedup_key >= ? AND dedup_key < ? "
                         "ORDER BY seq DESC LIMIT ?", (KEY_LO, KEY_HI, int(limit)))
        rows = []
        for seq, data in cur:
            try:
                ev = json.loads(data)
            except ValueError:
                continue
            if ev.get("event_type") != EVENT_TYPE or ev.get("tombstoned"):
                continue
            ev["committed_sequence"] = seq
            rows.append(ev)
    rows.reverse()
    return rows


def moments(limit: int = _LOAD_LIMIT, *, fresh: bool = False) -> List[Dict[str, Any]]:
    """[{id, seq, at, kind, ...payload}] oldest first. Cached briefly; a write
    of mine clears the cache."""
    deep = limit == _LOAD_LIMIT and opt_in(SW_DEEP)     # ASTRA_TIMELINE_DEEP_RECALL (off: as before)
    with _LOCK:
        now = time.time()
        if (not fresh and _CACHE["rows"] is not None
                and now - _CACHE["at"] < _CACHE_TTL and _CACHE.get("limit") == limit
                and bool(_CACHE.get("deep")) == deep):
            return _CACHE["rows"]
    out = []
    clean = on(SW_HYGIENE)
    for ev in (_deep_rows(limit) if deep else _moment_rows(limit)):
        p = dict(ev.get("payload") or {})
        p["id"] = ev.get("event_id")
        p["seq"] = ev.get("committed_sequence")
        if not isinstance(p.get("at"), (int, float)):
            p["at"] = ev.get("observed_time") or ev.get("received_time_utc") or 0.0
        if p.get("kind") == "lesson" and not _lessons_visible():
            continue                       # ASTRA_TIMELINE_LESSONS / _LESSON_RECALL off: as before
        if p.get("kind") == "task_verdict" and not opt_in(SW_TASKS):
            continue                       # ASTRA_TIMELINE_TASKS off: as before (rows stay in the ledger)
        if p.get("kind") == "chat" and __import__("her_choice").is_check_moment(p):
            continue                       # ASTRA_HER_CHOICE_CHECKS: a Wren check is not a moment of hers (row stays)
        if clean:
            why = moment_hygiene(p)
            if why:
                if p["id"] not in _HIDDEN:
                    _HIDDEN.add(p["id"])
                    log.info(f"[TIMELINE] not reading back m:{str(p['id'])[:8]} ({p.get('name') or p.get('kind')}): {why}")
                continue
        out.append(p)
    with _LOCK:
        _CACHE.update(at=time.time(), rows=out, limit=limit, deep=deep)
    return out


def _deep_rows(limit: int = _LOAD_LIMIT) -> List[Dict[str, Any]]:
    """ASTRA_TIMELINE_DEEP_RECALL: the newest `limit` moments plus every moment
    of the keep kinds ever (results only with numbers), oldest first. Each keep
    kind is a range walk on the UNIQUE dedup_key index ('tl-moment:<kind>:' up
    to 'tl-moment:<kind>;'), newest ASTRA_TIMELINE_DEEP_PER_KIND (2000) per kind."""
    rows = _moment_rows(limit)
    seen = {ev.get("committed_sequence") for ev in rows}
    cap = _int_env("ASTRA_TIMELINE_DEEP_PER_KIND", 2000)
    cap = max(100, min(20000, cap))
    db = _read_conn()
    if db is None:
        return rows
    extra = []
    with closing(db):
        for kind in _KEEP_KINDS:
            lo, hi = KEY_LO + kind + ":", KEY_LO + kind + ";"
            cur = db.execute("SELECT seq, data FROM events WHERE dedup_key >= ? AND dedup_key < ? "
                             "ORDER BY seq DESC LIMIT ?", (lo, hi, cap))
            for seq, data in cur:
                if seq in seen:
                    continue
                try:
                    ev = json.loads(data)
                except ValueError:
                    continue
                if ev.get("event_type") != EVENT_TYPE or ev.get("tombstoned"):
                    continue
                if kind == "result" and not (ev.get("payload") or {}).get("numbers"):
                    continue
                ev["committed_sequence"] = seq
                seen.add(seq)
                extra.append(ev)
    if not extra:
        return rows
    return sorted(rows + extra, key=lambda e: e.get("committed_sequence") or 0)


def _invalidate() -> None:
    with _LOCK:
        _CACHE.update(at=0.0, rows=None)


def _last_moment_id() -> Optional[str]:
    if not _STATE["last_loaded"]:
        _STATE["last_loaded"] = True
        try:
            rows = [m for m in moments(50, fresh=True) if not m.get("backfilled")]
            if rows:
                _STATE["last_id"] = max(rows, key=lambda m: (m.get("at") or 0, m.get("seq") or 0))["id"]
        except sqlite3.Error as exc:
            log.warning(f"[TIMELINE] could not read my last moment: {exc}")
    return _STATE["last_id"]


# ---------------------------------------------------------------- write

def write(kind: str, what: str, *, numbers: Optional[Iterable[str]] = None,
          measurements: Optional[Dict[str, Any]] = None, claim_id: Optional[str] = None,
          project: Optional[Dict[str, Any]] = None, run_id: Optional[str] = None,
          name: Optional[str] = None, outcome: Optional[str] = None,
          refs: Optional[Dict[str, Any]] = None, affect: Any = None,
          at: Optional[float] = None, backfilled: bool = False, source: Optional[str] = None,
          dedup: Optional[str] = None, source_category: str = "native_inference",
          evidence_ids: Optional[Iterable[str]] = None, max_what: int = 600) -> Optional[str]:
    """Append one moment through continuity_ledger.append. Returns its id,
    the original id when it was already written, or None (switch off, or the
    ledger refused / was unavailable -- logged, never silent)."""
    if not on(SW_MOMENTS):
        return None
    if kind not in KINDS and not (kind in _OPT_KINDS and opt_in(_OPT_KINDS[kind])):
        raise ValueError(f"unknown moment kind {kind!r}")
    import evidence_contract as ec  # noqa: PLC0415
    if dedup:
        try:
            known = find_by_key(KEY_LO + kind + ":" + dedup)
        except sqlite3.Error as exc:
            log.warning(f"[TIMELINE] dedup lookup failed, appending anyway: {exc}")
            known = None
        if known:
            return known                     # already in my timeline (same run / same turn)
    when = float(at) if isinstance(at, (int, float)) and math.isfinite(at) else time.time()
    aff = affect if isinstance(affect, dict) else affect_now(affect)
    payload: Dict[str, Any] = {
        "kind": kind, "what": _clip(what, max(600, int(max_what))), "at": round(when, 3),
        "numbers": [str(x)[:200] for x in list(numbers or [])[:12]],
        "measurements": {str(k)[:60]: v for k, v in list((measurements or {}).items())[:24]
                         if isinstance(v, (int, float, str)) and not isinstance(v, bool)},
        "claim_id": (str(claim_id)[:24] if claim_id else None),
        "project": ({"title": _clip((project or {}).get("title"), 200),
                     "claim_id": (project or {}).get("claim_id"),
                     "step": (project or {}).get("step")} if project else None),
        "run_id": (str(run_id)[:64] if run_id else None),
        "name": (str(name)[:80] if name else None),
        "outcome": (str(outcome)[:40] if outcome else None),
        "refs": dict(refs or {}),
        "affect": aff,
        "after": (None if backfilled else _last_moment_id()),
        "backfilled": bool(backfilled),
        "source": (str(source)[:300] if source else None),
    }
    key = KEY_LO + kind + ":" + (dedup or _sha(json.dumps(
        {k: payload[k] for k in ("what", "numbers", "claim_id", "run_id", "name", "outcome")},
        sort_keys=True, default=str) + f"|{int(when)}", 24))
    env = ec.envelope(EVENT_TYPE, payload, producer_id=PRODUCER, source_category=source_category,
                      observed_time=when, dedup_key=key, evidence_ids=list(evidence_ids or []))
    try:
        receipt = _ledger().append(env)
    except Exception as exc:  # noqa: BLE001  (paused storage, locked file, bad event)
        log.warning(f"[TIMELINE] {kind} moment not written ({type(exc).__name__}: {exc}): {_clip(what, 120)}")
        return None
    if receipt.get("accepted"):
        mid = env["event_id"]
        if not backfilled:
            _STATE["last_id"] = mid
        _invalidate()
        log.info(f"[TIMELINE] {kind} moment {mid[:8]}: {_clip(what, 140)}")
        return mid
    if receipt.get("duplicate"):
        return find_by_key(key)
    log.warning(f"[TIMELINE] {kind} moment refused by the ledger: {receipt.get('reason')}")
    return None


def write_async(kind: str, what: str, **kw) -> None:
    """For conversation turns: the reply must never wait on the ledger lock."""
    if not on(SW_MOMENTS):
        return
    def _run():
        try:
            write(kind, what, **kw)
        except Exception as exc:  # noqa: BLE001
            log.warning(f"[TIMELINE] {kind} moment failed in background: {type(exc).__name__}: {exc}")
    threading.Thread(target=_run, name=f"timeline-{kind}", daemon=True).start()


def find_by_key(key: str) -> Optional[str]:
    db = _read_conn()
    if db is None:
        return None
    with closing(db):
        row = db.execute("SELECT event_id FROM events WHERE dedup_key=?", (key,)).fetchone()
    return row[0] if row else None


# ---------------------------------------------------------------- producers

def _run_payload(workspace: str, ref: str) -> Optional[Dict[str, Any]]:
    if not ref:
        return None
    path = ref if os.path.isabs(ref) else os.path.join(workspace or "", ref)
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _uses(source_b64: str) -> List[str]:
    """Names my script imported from my own tools (for recall matching)."""
    import base64  # noqa: PLC0415
    try:
        src = base64.b64decode(source_b64 or "").decode("utf-8", "replace")
    except (ValueError, TypeError):
        return []
    names: List[str] = []
    for m in re.finditer(r"from\s+astra_tools\.(\w+)\s+import\s+([\w ,]+)", src):
        names.append(m.group(1))
        names.extend(n.strip() for n in m.group(2).split(",") if n.strip())
    return list(dict.fromkeys(names))[:12]


def result_fields(payload: Dict[str, Any]) -> Dict[str, Any]:
    """From a successful run artifact: verbatim number lines, parsed
    measurements, run id, timing, tools used."""
    receipt = payload.get("execution_receipt") if isinstance(payload.get("execution_receipt"), dict) else {}
    stdout = receipt.get("stdout") if isinstance(receipt.get("stdout"), str) else None
    if stdout is None:
        stdout = str(payload.get("run_output") or "")
    meas = receipt.get("measurements") if isinstance(receipt.get("measurements"), dict) else {}
    if not meas:
        try:
            from experiment_receipts import parse_measurements  # noqa: PLC0415
            meas, _err = parse_measurements(stdout)
        except Exception as exc:  # noqa: BLE001
            log.debug(f"[TIMELINE] measurements not parsed: {exc}")
            meas = {}
    binding = receipt.get("claim_binding") if isinstance(receipt.get("claim_binding"), dict) else {}
    at = receipt.get("completed_at")
    if not isinstance(at, (int, float)):
        try:
            import datetime  # noqa: PLC0415
            at = datetime.datetime.fromisoformat(str(payload.get("timestamp"))).timestamp()
        except (TypeError, ValueError):
            at = None
    return {"numbers": number_lines(stdout), "measurements": meas or {},
            "run_id": receipt.get("run_id"), "claim_id": binding.get("claim_id"),
            "at": at, "uses": _uses((receipt.get("source") or {}).get("content_b64", "")),
            "name": payload.get("name")}


def note_result(name: str, *, run_output: str = "", receipt: Optional[Dict[str, Any]] = None,
                artifact_ref: str = "", claim: Optional[Dict[str, Any]] = None,
                project: Optional[Dict[str, Any]] = None, affect: Any = None,
                workspace: str = "") -> Optional[str]:
    """A successful EXPERIMENT: its printed numbers verbatim."""
    payload = {"name": name, "run_output": run_output,
               "execution_receipt": receipt if isinstance(receipt, dict) else None}
    f = result_fields(payload)
    claim_id = (claim or {}).get("id") or f["claim_id"]
    nums = f["numbers"]
    what = (f"EXPERIMENT {name} ran" + (f" for {claim_id}" if claim_id else "")
            + (": " + " | ".join(nums[:4]) if nums else ": it printed no number"))
    return write("result", what, numbers=nums, measurements=f["measurements"], claim_id=claim_id,
                 project=project, run_id=f["run_id"], name=name, outcome="success",
                 refs={"artifact": artifact_ref, "uses": f["uses"]}, affect=affect,
                 at=f["at"], source_category="simulation",
                 dedup=("run:" + f["run_id"]) if f["run_id"] else None)


def result_moment_for(*, run_id: str = "", name: str = "") -> Optional[Dict[str, Any]]:
    """The stored result moment for a run id (exact) or, failing that, the
    newest one for an experiment name."""
    rows = [m for m in moments() if m.get("kind") == "result"]
    if run_id:
        for m in reversed(rows):
            if m.get("run_id") == run_id:
                return m
    if name:
        for m in reversed(rows):
            if m.get("name") == name:
                return m
    return None


def note_cycle(command: str, result: str, *, project: Optional[Dict[str, Any]] = None,
               affect: Any = None) -> List[str]:
    """After a research cycle: FORGE (real vs refused), VERIFY, CITE and
    SEARCH outcomes. EXPERIMENT and RECORD write their own, richer moments
    where they happen (dream_exec)."""
    if not on(SW_MOMENTS):
        return []
    ids = []
    segs = _segments(command, result)
    for verb, cmd, res in segs:
        kind = {"FORGE": "forge", "VERIFY": "verify", "CITE": "cite", "RECORD": "record",
                "SEARCH": "search", "RESEARCH": "search"}.get(verb)
        if not kind:
            continue
        text = str(res or "")
        ok = text.lstrip().upper().startswith("SUCCESS")
        if kind == "record":
            if ok:
                continue                     # dream_exec wrote the accepted RECORD with its evidence
            body = cmd.split(":", 1)[-1]
            cid = body.split("|", 1)[0].strip()[:24]
            mid = note_record(cid, "", body.split("|", 1)[-1].strip(), project=project,
                              affect=affect, refused=text)
            if mid:
                ids.append(mid)
            continue
        if kind == "forge":
            outcome = "real" if ok else "refused"
            target = cmd.split("|", 1)[0].split(":", 1)[-1].strip()
            what = f"FORGE {target}: " + ("written" if ok else "refused") + " -- " + _clip(text.splitlines()[0] if text else "", 220)
        elif kind == "search":
            outcome = "found" if ("http" in text or "LITERATURE" in text.upper()) and not text.upper().startswith("ERROR") else "nothing"
            what = f"SEARCH {_clip(cmd.split(':', 1)[-1], 120)} -> " + _clip(text, 260)
        else:
            outcome = "success" if ok else "refused"
            what = f"{verb} {_clip(cmd.split(':', 1)[-1], 160)} -> " + _clip(text, 240)
        cid = None
        m = re.match(r"\s*(C\d+)\b", cmd.split(":", 1)[-1])
        if m and kind in ("verify", "cite"):
            cid = m.group(1)
        mid = write(kind, what, numbers=number_lines(text, limit=4) if kind != "forge" else [],
                    claim_id=cid, project=project, outcome=outcome, affect=affect)
        if mid:
            ids.append(mid)
    return ids


def _segments(command: str, result: str) -> List[Tuple[str, str, str]]:
    cmd = str(command or "").strip()
    res = str(result or "")
    if not cmd:
        return []
    chain = re.findall(r"\[CHAIN \d+/\d+\] ([A-Z_]+): ?(.*?)\n  \u2192 (.*?)(?=\n\[CHAIN \d+/\d+\]|\Z)", res, re.S)
    if chain:
        return [(v.upper(), f"{v}: {c}", r) for v, c, r in chain]
    verb = cmd.split(":", 1)[0].strip().strip("*`").upper()
    return [(verb, cmd, res)]


def note_record(cid: str, kind: str, result: str, *, verdict: Optional[str] = None,
                provenance: Optional[Dict[str, Any]] = None, evidence_moment: Optional[str] = None,
                project: Optional[Dict[str, Any]] = None, affect: Any = None,
                refused: str = "") -> Optional[str]:
    prov = provenance or {}
    if refused:
        what = (f"RECORD {cid} refused: {_clip(refused, 240)} (I offered: "  # ASTRA_VERDICT_SAYS_CUT: my RECORD
                f"{_shown(result, 160, 'astra.log (my inner monologue)')})")  # is in my logged reply
        outcome = "refused"
    else:
        what = (f"RECORD {cid} | {_clip(result, 200)} | {kind}"
                + (f" -> {cid} is now {verdict}" if verdict else "")
                + ("" if prov.get("verification") == "execution_receipt" or kind != "experiment"
                   else " (unweighted: not a claim-bound run)"))
        outcome = verdict or "recorded"
    return write("record", what, numbers=number_lines(result, limit=4),
                 measurements=prov.get("measurements") if isinstance(prov.get("measurements"), dict) else None,
                 claim_id=cid, project=project, run_id=prov.get("run_id"), outcome=outcome,
                 refs={"evidence_moment": evidence_moment}, affect=affect,
                 evidence_ids=[evidence_moment] if evidence_moment else None)


def note_project_start(title: str, *, claim_id: Optional[str] = None, origin: str = "",
                       affect: Any = None) -> Optional[str]:
    return write("project_start", f"New project: {_clip(title, 300)}"
                 + (f" (continues {claim_id})" if claim_id else "") + (f" [{origin}]" if origin else ""),
                 claim_id=claim_id, project={"title": title, "claim_id": claim_id, "step": 0},
                 outcome="started", affect=affect, source_category="system")


def note_project_close(title: str, reason: str, *, step: Any = None, history: Iterable[Any] = (),
                       claim_id: Optional[str] = None, salvaged: Optional[List[Dict[str, Any]]] = None,
                       claims: Optional[List[Dict[str, Any]]] = None, archive: str = "",
                       affect: Any = None, at: Optional[float] = None, backfilled: bool = False,
                       source: Optional[str] = None, dedup: Optional[str] = None,
                       held: Optional[List[str]] = None) -> Optional[str]:
    """What the closing project held: its own success outcomes (verbatim
    lines from its history), salvaged runs, the result moments of its time
    span, and its claims' states. Nothing is lost when history is reset."""
    successes = []
    for entry in history or ():
        t = str(entry)
        if re.search(r"\[OUTCOME\]:\s*[A-Z_]+\s*\(success;", t):
            successes.append(_clip(t, 300))
    started = None
    for m in reversed(moments()):
        if m.get("kind") == "project_start" and (m.get("project") or {}).get("title") == _clip(title, 200):
            started = m.get("at")
            break
    if held is None:
        held = [m["id"] for m in moments() if m.get("kind") == "result"
                and (started is None or (m.get("at") or 0) >= started)
                and ((m.get("project") or {}).get("title") == _clip(title, 200))]
    claim_states = [f"{c.get('id')}={c.get('status')}({len(c.get('evidence') or [])} ev)"
                    for c in (claims or []) if isinstance(c, dict)][:16]
    what = (f"Project closed: {_clip(title, 200)} -- {_clip(reason, 160)}"
            + (f"; reached step {step}" if step is not None else "")
            + (f"; {len(held)} result(s) of mine" if held else "; no measured result of mine"))
    numbers = []
    for it in salvaged or []:
        meas = " ".join(f"{k}={v}" for k, v in (it.get("measurements") or {}).items())
        if meas:
            numbers.append(f"{it.get('name')}: {meas}")
    return write("project_close", what, numbers=numbers + successes[-3:], claim_id=claim_id,
                 project={"title": title, "claim_id": claim_id, "step": step},
                 outcome="closed", refs={"results": held[-12:], "claims": claim_states,
                                         "archive": archive, "salvaged": [s.get("run_id") for s in salvaged or []]},
                 affect=affect, at=at, backfilled=backfilled, source=source,
                 source_category="system", dedup=dedup)


def note_handoff(what: str, *, project: Optional[Dict[str, Any]] = None,
                 numbers: Iterable[str] = (), refs: Optional[Dict[str, Any]] = None,
                 source: Optional[str] = None, affect: Any = None) -> Optional[str]:
    """Grain batch (ASTRA_CLOSE_SINGLE_PATH / ASTRA_HISTORY_SUMMARISE): what a
    rotation or a history fold set aside, written BEFORE it happens, so
    nothing it removes is lost to me. Never edited afterwards."""
    return write("handoff", what, numbers=[str(n) for n in list(numbers or [])][:12],
                 project=project, outcome="handoff", refs=dict(refs or {}),
                 source=source, affect=affect, source_category="system")


_MEANINGFUL = re.compile(r"\d|\?|\b(?:because|found|result|claim|experiment|remember|why|how|"
                         r"learn|paint|research|feel|want|plan|build|fix)\w*", re.I)


def _values_confirm_async(speaker: Any, user_text: str) -> None:
    """ASTRA_VALUES_EVIDENCE: the reply never waits on the ledger; value_evidence checks who is speaking."""
    def _run():
        try:
            import value_evidence as _ve  # noqa: PLC0415
            for r in _ve.chat_confirm(speaker, user_text):
                log.info(f"[TIMELINE] values confirm from chat: {r}")
        except Exception as exc:  # noqa: BLE001
            log.warning(f"[TIMELINE] values confirm failed in background: {type(exc).__name__}: {exc}")
    threading.Thread(target=_run, name="timeline-values-confirm", daemon=True).start()


def note_chat(speaker: str, user_text: str, reply: str, *, channel: str = "chat",
              affect: Any = None, at: Optional[float] = None,
              refs: Optional[Dict[str, Any]] = None) -> bool:
    """A conversation turn worth keeping: someone said something with
    substance (a question, a number, a reason, a plan). Greetings and
    one-word turns stay in the turn journal only.

    ASTRA_TIMELINE_EDGES (people_graph.py) passes `refs` (who it was said to,
    who was there, who it named, the room) and, for a voice turn written once
    playback is confirmed, `at` (when it was said). Both None: exactly as before."""
    u = " ".join(str(user_text or "").split())
    if __import__('her_choice').is_check(u):
        return False   # ASTRA_HER_CHOICE_CHECKS (Wren, 22 Oct 2026): a Wren health check is never a moment or a lesson
    if opt_in("ASTRA_VALUES_EVIDENCE") and "against v:" in u.lower():
        _values_confirm_async(speaker, user_text)   # 'confirm against v:<id>' from a trusted speaker only
    if opt_in(SW_LESSONS):
        note_lesson_async(speaker, user_text, reply, channel=channel, affect=affect)
    if not u or len(u.split()) < 4 or not _MEANINGFUL.search(u):
        return False
    who = str(speaker or "someone")[:40]
    _refs = {"speaker": who, "channel": channel}
    _kw: Dict[str, Any] = {}
    _minute = int(time.time() // 60)
    if refs:                           # ASTRA_TIMELINE_EDGES: additive keys only
        _refs.update({str(k)[:24]: v for k, v in dict(refs).items() if k not in ("speaker", "channel")})
    if isinstance(at, (int, float)) and math.isfinite(at):
        _kw["at"] = float(at)
        _minute = int(float(at) // 60)
    if opt_in(SW_CHAT_FULL):           # ASTRA_TIMELINE_CHAT_FULL: ~600 chars per side
        side = _chars("ASTRA_TIMELINE_CHAT_SAVE_CHARS", 600)
        what = f"{who} said: \"{_clip(u, side)}\" -- I answered: \"{_clip(reply, side)}\""
        write_async("chat", what, numbers=number_lines(u, limit=3), outcome=channel, affect=affect,
                    refs=_refs, source_category="user",
                    dedup=_sha(f"{who}|{u}|{reply}|{_minute}", 24),
                    max_what=2 * side + len(who) + 40, **_kw)
        return True
    what = f"{who} said: \"{_clip(u, 280)}\" -- I answered: \"{_clip(reply, 280)}\""
    write_async("chat", what, numbers=number_lines(u, limit=3), outcome=channel, affect=affect,
                refs=_refs, source_category="user",
                dedup=_sha(f"{who}|{u}|{reply}|{_minute}", 24), **_kw)
    return True


# ---------------------------------------------------------------- lessons (ASTRA_TIMELINE_LESSONS)

_NAME_WARNED: set = set()


def current_name(name: Any) -> str:
    """The people-page main name for a name or an old alias ("Astra Keeper" ->
    "Wren" after the rename); the name itself when it has no entry. A people
    book that cannot be read is logged once per name and the stored name used."""
    n = " ".join(str(name or "").split())[:40]
    if not n:
        return n
    try:
        import people as _pp  # noqa: PLC0415
        return " ".join(str(_pp.resolve(n) or n).split())[:40]
    except Exception as exc:  # noqa: BLE001
        if n not in _NAME_WARNED:
            _NAME_WARNED.add(n)
            log.warning(f"[TIMELINE] people-page name for {n!r} unavailable ({type(exc).__name__}: {exc}); "
                        f"showing the stored name")
        return n


def lesson_teacher(speaker: Any) -> str:
    """The main name of a speaker whose corrections I keep as lessons, or ''.
    Only people I trust (ASTRA_TIMELINE_LESSON_FROM, by main name)."""
    who = current_name(speaker)
    allowed = {x.strip().casefold() for x in
               os.environ.get("ASTRA_TIMELINE_LESSON_FROM", "Jasper,Wren").split(",") if x.strip()}
    return who if who and who.casefold() in allowed else ""


_CORRECTION = re.compile(
    r"\b(?:correction|corrections|correct(?:ing)? (?:you|that|myself)|actually|not quite|that's not|"
    r"that is not|that isn't|isn't right|not right|misleading|mistaken|a mistake|was wrong|is wrong|"
    r"wrong about|never (?:mentioned|said)|haven't (?:mentioned|said)|don't think i've ever|wasn't me|"
    r"not mine|not yours|to be clear|in fact|rather than|instead of|you might want to update|"
    r"the real problem|isn't the|aren't the)\b", re.I)
_ANSWERING = re.compile(r"\b(?:your question|you asked|answering|the answer|to answer)\b", re.I)
_KEY_HINT = re.compile(r"\d|\b(?:because|so|use|should|means|never|always|instead|rather|why|"
                       r"cap|limit|update|fix|wrong|misleading|right|plenty|enough|need)\b", re.I)
_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")


def _sentences(text: str) -> List[str]:
    return [s.strip() for s in _SENT_SPLIT.split(str(text or "")) if s and s.strip()]


def _key_sentences(text: str, cap: int, focus: set, *, need_focus: bool = False) -> str:
    """The sentences that carry the lesson, in their original order, whole,
    within `cap` chars: corrections first, then numbers / reasons / advice,
    then sentences on the same subject. need_focus: only sentences that share
    at least three subject words (used for my own reply, so my unrelated news
    is left out), ranked by how much of the subject they carry."""
    sents = _sentences(text)
    scored = []
    for i, s in enumerate(sents):
        w = _words(s)
        overlap = len(w & focus)
        if need_focus:
            if overlap < 3:
                continue
            score = (2 if _CORRECTION.search(s) else 0) + min(4, overlap)
            scored.append((score, i, s))
            continue
        score = (2 if _CORRECTION.search(s) else 0) + (1 if _KEY_HINT.search(s) else 0) + min(2, overlap)
        if score <= 0 and not need_focus:
            continue
        scored.append((score, i, s))
    chosen, used = set(), 0
    for score, i, s in sorted(scored, key=lambda t: (-t[0], t[1])):
        if used + len(s) + 1 > cap:
            continue
        chosen.add(i)
        used += len(s) + 1
    return " ".join(sents[i] for i in sorted(chosen))


def _answered_ask(text: str, pend: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The open ASK this text answers: named by q:<id>, or sharing most of its
    subject words (fewer when the text says it is answering)."""
    low = str(text or "").lower()
    for m in pend:
        if "q:" + str(m["id"])[:8].lower() in low:
            return m
    tw = _words(text)
    best = None
    for m in pend:
        qw = _words((m.get("refs") or {}).get("question", ""))
        if not qw:
            continue
        shared = len(qw & tw)
        frac = shared / float(len(qw))
        if shared >= 3 and (frac >= 0.4 or (frac >= 0.25 and _ANSWERING.search(text))):
            if best is None or frac > best[1]:
                best = (m, frac)
    return best[0] if best else None


def lessons(rows: Optional[List[Dict[str, Any]]] = None, days: Optional[int] = None) -> List[Dict[str, Any]]:
    """My lesson moments, newest first (only those of the last `days` when given)."""
    allm = rows if rows is not None else moments()
    now = time.time()
    out = [m for m in allm if m.get("kind") == "lesson"
           and (days is None or now - float(m.get("at") or 0) < days * 86400)]
    return sorted(out, key=lambda m: (m.get("at") or 0, m.get("seq") or 0), reverse=True)


def note_lesson(speaker: Any, user_text: str, reply: str, *, channel: str = "chat",
                affect: Any = None) -> Optional[str]:
    """ASTRA_TIMELINE_LESSONS: keep what someone I trust told me when it
    corrects me or answers one of my open questions. Returns the lesson id
    (or the earlier one for the same words), or None when this turn is not a
    lesson. A matching open ASK is resolved through ask_cmd, as if I had
    written ASK_JASPER: --resolved q:<id> | ... myself."""
    if not opt_in(SW_LESSONS) or not on(SW_MOMENTS):
        return None
    teacher = lesson_teacher(speaker)
    raw = str(user_text or "").strip()
    if not teacher or len(raw.split()) < 6:
        return None
    allm = moments(fresh=True)
    pend = pending_asks(allm) if on(SW_ASK) else []
    ask = _answered_ask(raw, pend)
    correction = bool(_CORRECTION.search(raw))
    if ask is None and not correction:
        return None
    day_ago = time.time() - 86400
    if sum(1 for m in lessons(allm) if float(m.get("at") or 0) > day_ago) >= _int_env("ASTRA_TIMELINE_LESSON_DAILY_CAP", 12):
        log.info(f"[TIMELINE] lesson from {teacher} not kept: daily cap of lessons reached "
                 f"(ASTRA_TIMELINE_LESSON_DAILY_CAP)")
        return None
    cap = _chars("ASTRA_TIMELINE_LESSON_CHARS", 1200)
    focus = _words(raw) | (_words((ask.get("refs") or {}).get("question", "")) if ask else set())
    said = _key_sentences(reply, min(400, cap // 3), _words(raw), need_focus=True)
    told = _key_sentences(raw, max(200, cap - len(said) - len(teacher) - 30), focus)
    if len(told) < 40:
        return None
    what = f"{teacher} told me: {told}" + (f" | I said: {said}" if said else "")
    cids = sorted(set(re.findall(r"\bC\d{1,2}\b", raw)))
    mid = write("lesson", what, claim_id=(cids[0] if len(cids) == 1 else None),
                outcome=("answered" if ask else "correction"),
                refs={"speaker": teacher, "said_as": " ".join(str(speaker or "").split())[:40],
                      "channel": channel, "answers": (ask["id"] if ask else None), "claims": cids[:6]},
                affect=affect, source_category="user", dedup=_sha(f"{teacher}|{raw}", 24),
                max_what=cap + len(teacher) + 40)
    if mid and ask is not None:
        r = ask_cmd(f"--resolved q:{str(ask['id'])[:8]} | {teacher} answered (lesson m:{mid[:8]}): "
                    f"{_clip(told, 220)}", affect=affect)
        log.info(f"[TIMELINE] lesson m:{mid[:8]} answers q:{str(ask['id'])[:8]}: {r}")
    return mid


def note_lesson_async(speaker: Any, user_text: str, reply: str, **kw) -> None:
    """For conversation turns: the reply never waits on the ledger lock."""
    if not opt_in(SW_LESSONS) or not on(SW_MOMENTS):
        return
    def _run():
        try:
            note_lesson(speaker, user_text, reply, **kw)
        except Exception as exc:  # noqa: BLE001
            log.warning(f"[TIMELINE] lesson failed in background: {type(exc).__name__}: {exc}")
    threading.Thread(target=_run, name="timeline-lesson", daemon=True).start()


def lessons_block(rows: Optional[List[Dict[str, Any]]] = None, max_chars: Optional[int] = None) -> str:
    """ASTRA_TIMELINE_LESSON_RECALL: what I was told and learned, newest first,
    bounded; the newest lesson always shows (clipped only if it alone is
    over the cap)."""
    if not opt_in(SW_LESSON_RECALL):
        return ""
    cap = max_chars if max_chars is not None else _chars("ASTRA_TIMELINE_LESSON_RECALL_CHARS", 1400)
    items = lessons(rows, days=_int_env("ASTRA_TIMELINE_LESSON_DAYS", 14))
    if not items:
        return ""
    head = ("WHAT I WAS TOLD / LEARNED (from people I trust; kept across projects and restarts -- "
            "use it before choosing):")
    lines: List[str] = []
    used = len(head)
    for m in items:
        r = m.get("refs") or {}
        tag = (f"- [{_when(m.get('at'))} from {current_name(r.get('speaker')) or 'someone'} m:{str(m.get('id') or '')[:8]}"
               + (f", answers my q:{str(r['answers'])[:8]}" if r.get("answers") else "") + "]")
        body = str(m.get("what") or "")
        ln = f"{tag} {body}"
        if used + len(ln) + 1 > cap:
            if not lines:
                lines.append(_clip(ln, max(80, cap - used - 1)))
                used = cap
            if len(items) > len(lines):
                lines.append(f"- (+{len(items) - len(lines)} older lessons in my ledger)")
            break
        lines.append(ln)
        used += len(ln) + 1
    return head + "\n" + "\n".join(lines)


def note_diary(date_str: str, text: str, *, affect: Any = None) -> Optional[str]:
    return write("diary", f"Diary {date_str}: {_clip(text, 420)}", affect=affect,
                 outcome="written", dedup=f"{date_str}:{_sha(text)}")


# ---------------------------------------------------------------- recall

_STOP = {"the", "and", "for", "that", "this", "with", "from", "will", "are", "was", "were", "has",
         "have", "had", "not", "but", "its", "into", "under", "same", "than", "then", "they",
         "their", "there", "what", "when", "which", "while", "would", "could", "should", "about",
         "your", "you", "she", "her", "his", "him", "our", "out", "all", "any", "can", "did", "does",
         "experiment", "claim", "project", "result", "ran", "printed", "number", "moment",
         "closed", "new", "continues", "felt", "bound", "said", "answered", "reached", "step"}


def _words(text: str) -> set:
    out = set()
    for w in re.findall(r"[a-z][a-z0-9_]{2,}", str(text or "").lower()):
        for part in w.split("_"):
            if len(part) >= 3 and part not in _STOP and not part.isdigit():
                out.add(part[:5])
    return out


def _moment_text(m: Dict[str, Any]) -> str:
    """What the moment itself says (the project title is scored separately,
    at half weight, so a long question repeated in every close of the same
    project cannot outrank the measured results)."""
    what = str(m.get("what") or "")
    title = str((m.get("project") or {}).get("title") or "")
    if title and m.get("kind") in ("project_close", "project_start"):
        what = what.replace(_clip(title, 200), " ")
    return " ".join([what, str(m.get("name") or ""), " ".join(m.get("numbers") or []),
                     " ".join(str(x) for x in ((m.get("refs") or {}).get("uses") or []))])


def _same_as(m: Dict[str, Any]) -> str:
    """Identity for near-duplicates: one line per experiment+numbers, per
    closed project title, per text."""
    if m.get("kind") == "result":
        return "r|" + str(m.get("name")) + "|" + "|".join(m.get("numbers") or [])
    if m.get("kind") in ("project_close", "project_start"):
        return m.get("kind") + "|" + str((m.get("project") or {}).get("title"))
    return str(m.get("kind")) + "|" + str(m.get("what"))[:200]


_KIND_W = {"result": 1.0, "record": 0.7, "verify": 0.6, "project_close": 0.5, "forge": 0.4,
           "cite": 0.4, "search": 0.3, "chat": 0.35, "diary": 0.25, "project_start": 0.15,
           "handoff": 0.15, "lesson": 0.9,   # lesson rows exist only with ASTRA_TIMELINE_LESSONS
           "task_verdict": 0.8}               # task_verdict rows are read only with ASTRA_TIMELINE_TASKS


def _when(ts: float) -> str:
    try:
        return time.strftime("%d %b %H:%M", time.localtime(float(ts)))
    except (TypeError, ValueError, OverflowError):
        return "?"


def _render(m: Dict[str, Any], nxt: Optional[Dict[str, Any]], width: int) -> str:
    kind = str(m.get("kind") or "?").upper().replace("_", " ")
    body = str(m.get("what") or "")
    title = str((m.get("project") or {}).get("title") or "")
    if m.get("kind") in ("project_close", "project_start") and len(title) > 90:
        body = body.replace(_clip(title, 200), _clip(title, 90), 1)
    if m.get("kind") == "chat" and opt_in(SW_CHAT_FULL):
        said_as = str((m.get("refs") or {}).get("speaker") or "")
        now_name = current_name(said_as)
        if said_as and now_name and now_name != said_as and body.startswith(said_as + " said:"):
            body = now_name + body[len(said_as):]          # ASTRA_TIMELINE_CHAT_FULL: current name
    if m.get("kind") == "lesson":
        width = max(width, _chars("ASTRA_TIMELINE_LESSON_LINE_CHARS", 900))
    if m.get("kind") == "result" and m.get("numbers"):
        body = f"EXPERIMENT {m.get('name') or ''}: " + " | ".join(m["numbers"][:5])
        if m.get("claim_id"):
            body += f" (bound to {m['claim_id']})"
    tag = f"[{_when(m.get('at'))} {kind} m:{str(m.get('id') or '')[:8]}"
    if m.get("run_id"):
        tag += f" run {str(m['run_id'])[:8]}"
    tag += "]"
    aff = m.get("affect") or {}
    feel = ""
    if isinstance(aff, dict) and aff:
        feel = " (felt " + ", ".join(f"{k} {aff[k]:+.2f}" for k in ("valence", "curiosity", "arousal")
                                     if isinstance(aff.get(k), (int, float))) + ")"
    line = f"- {tag} {_shown(body, width, _held(m.get('what')))}{feel}"  # ASTRA_VERDICT_SAYS_CUT
    if nxt is not None:
        line += f"\n    then: {_shown(nxt.get('what'), 140, _held(nxt.get('what')))}"
    return line


def recall(query: str = "", *, claim_id: Optional[str] = None, k_relevant: int = 5,
           k_latest: int = 3, max_chars: int = 1600, kinds: Optional[Iterable[str]] = None,
           exclude_kinds: Iterable[str] = (), latest_kinds: Iterable[str] = ("result", "record", "project_close"),
           rows: Optional[List[Dict[str, Any]]] = None,
           project_title: Optional[str] = None) -> List[Tuple[str, Dict[str, Any], float]]:
    """[(why, moment, score)]: the moments most relevant to `query` / claim,
    then the latest few, never more than max_chars when rendered. A claim id
    only counts inside the same project (ids restart with every paper: C1 of
    10 Oct is not C1 of today).
    """
    allm = rows if rows is not None else moments()
    allowed = set(kinds) if kinds else None
    excl = set(exclude_kinds or ())
    pool = [m for m in allm if (allowed is None or m.get("kind") in allowed) and m.get("kind") not in excl]
    if not pool:
        return []
    q = _words(query)
    now = time.time()
    # rarer stems weigh more (idf over the pool), so 'koch' or 'sierp' count
    # for more than a word every moment shares
    df: Dict[str, int] = {}
    texts = {}
    for m in pool:
        w = _words(_moment_text(m))
        tw = _words((m.get("project") or {}).get("title")) - w
        texts[m["id"]] = (w, tw)
        for x in (w | tw) & q:
            df[x] = df.get(x, 0) + 1
    n = float(len(pool))
    idf = {x: math.log(1.0 + n / (1.0 + df.get(x, 0))) for x in q}
    norm = math.sqrt(sum(v * v for v in idf.values())) or 1.0
    base: Dict[str, float] = {}
    by_id = {m["id"]: m for m in pool}
    for m in pool:
        w, tw = texts[m["id"]]
        rel = (sum(idf[x] for x in (q & w)) + 0.5 * sum(idf[x] for x in (q & tw))) / norm if q else 0.0
        if (claim_id and project_title
                and str(m.get("claim_id") or "").upper() == str(claim_id).upper()
                and (m.get("project") or {}).get("title") == _clip(project_title, 200)):
            rel += 1.2
        if rel > 0:
            base[m["id"]] = rel
    # a closed project that matches lends part of its relevance to the
    # results it held (what it found, not just that it ended)
    for cid_, rel in list(base.items()):
        c = by_id[cid_]
        if c.get("kind") == "project_close":
            for rid in (c.get("refs") or {}).get("results") or []:
                if rid in by_id:
                    base[rid] = max(base.get(rid, 0.0), 0.6 * rel)
    scored = []
    for mid, rel in base.items():
        m = by_id[mid]
        age_d = max(0.0, (now - float(m.get("at") or 0)) / 86400.0)
        score = 3.0 * rel + _KIND_W.get(m.get("kind"), 0.2) + 0.4 * math.exp(-age_d / 3.0)
        if m.get("kind") == "result" and not m.get("numbers"):
            score -= 0.8
        scored.append((score, m))
    scored.sort(key=lambda t: (-t[0], -(t[1].get("at") or 0)))
    picked, seen, same = [], set(), set()
    n_close = 0
    for score, m in scored:
        if len(picked) >= k_relevant:
            break
        key = _same_as(m)
        if m["id"] in seen or key in same:
            continue
        if m.get("kind") == "project_close":
            if n_close >= 1:
                continue
            n_close += 1
        picked.append(("relevant", m, round(score, 3)))
        seen.add(m["id"])
        same.add(key)
    lk = set(latest_kinds or ())
    latest = [m for m in pool if m.get("kind") in lk and m["id"] not in seen and _same_as(m) not in same]
    latest.sort(key=lambda m: (m.get("at") or 0))
    for m in latest[-k_latest:] if k_latest else []:
        picked.append(("latest", m, 0.0))
        seen.add(m["id"])
    # enforce the size bound: drop the weakest relevant, then the oldest latest
    while picked and len(render(picked, rows=allm)) > max_chars:
        rel_idx = [i for i, p in enumerate(picked) if p[0] == "relevant"]
        lat_idx = [i for i, p in enumerate(picked) if p[0] == "latest"]
        if len(rel_idx) > 1 or not lat_idx:
            picked.pop(rel_idx[-1])          # weakest relevant first
        else:
            picked.pop(lat_idx[0])           # then the oldest of the latest
    return picked


def _next_of(allm: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    nxt = {}
    for m in allm:
        a = m.get("after")
        if a and a not in nxt:
            nxt[a] = m
    return nxt


def render(picked: List[Tuple[str, Dict[str, Any], float]], *, rows: Optional[List[Dict[str, Any]]] = None,
           width: int = 260) -> str:
    if not picked:
        return ""
    nxt = _next_of(rows if rows is not None else moments())
    rel = [p for p in picked if p[0] == "relevant"]
    lat = [p for p in picked if p[0] == "latest"]
    out = []
    if rel:
        out.append("Most related to what I am on now:")
        out.extend(_render(m, nxt.get(m["id"]), width) for _w, m, _s in rel)
    if lat:
        out.append("My latest:")
        out.extend(_render(m, nxt.get(m["id"]), width)
                   for _w, m, _s in sorted(lat, key=lambda p: p[1].get("at") or 0))
    return "\n".join(out)


def _chars(env: str, default: int) -> int:
    try:
        return max(300, min(6000, int(os.environ.get(env, default))))
    except ValueError:
        return default


def research_block(project: Optional[Dict[str, Any]], paper: Any = None) -> str:
    """ASTRA_TIMELINE_RECALL: the recall block for my research prompt, keyed
    on my project's question and the claim it continues."""
    if not on(SW_RECALL):
        return ""
    project = project or {}
    cid = project.get("claim_id")
    query = str(project.get("title") or "")
    try:
        if paper is not None and cid:
            c = paper.get_claim(cid)
            if c:
                query += " " + str(c.get("text") or "")
    except Exception as exc:  # noqa: BLE001
        log.debug(f"[TIMELINE] claim text unavailable for recall: {exc}")
    allm = moments()
    excl = ("project_start", "learning_progress", "inquiry_outcome") + _OWN_SECTIONS
    if opt_in(SW_LESSON_RECALL):
        excl += ("lesson",)                # shown whole in their own section below
    picked = recall(query, claim_id=cid, max_chars=_chars("ASTRA_TIMELINE_RECALL_CHARS", 1600),
                    exclude_kinds=excl, rows=allm, k_latest=2,
                    latest_kinds=("result", "record"), project_title=project.get("title"))
    body = render(picked, rows=allm)
    # ASTRA_TIMELINE_LESSON_RECALL: what I was told comes first ("" when off)
    extra = [b for b in ((lessons_block(allm) if opt_in(SW_LESSON_RECALL) else ""),
                         _rules_block(project, paper),
                         notebook_block(allm), asks_block(allm)) if b]
    # ASTRA_TRIAL_STATE: prior experiment failures so the next trial can learn.
    try:
        import self_judgment as _sj_tr
        _tb = _sj_tr.trial_block()
        if _tb:
            extra.append(_tb)
    except Exception as _tre:  # noqa: BLE001
        log.debug(f"[TIMELINE] trial_block skipped: {_tre}")
    if os.environ.get("ASTRA_LEARNING_PROGRESS_RECALL", "0").strip() == "1":
        try:
            import learning_progress as _lp
            _claims = None
            if paper is not None and hasattr(paper, "_data"):
                _claims = paper._data.get("claims")
            _lb = _lp.recall_block(project, _claims)
            if _lb:
                extra.append(_lb)
        except Exception as _lpe:  # noqa: BLE001
            log.debug(f"[TIMELINE] learning progress skipped: {_lpe}")
    if not body and not extra:
        return ""
    return ("--- MY TIMELINE (my own earlier moments, from my ledger; numbers verbatim, "
            "m:<id> names each) ---\n" + (body + "\n" if body else "")
            + "".join(b + "\n" for b in extra))


def _rules_block(project: Optional[Dict[str, Any]], paper: Any = None) -> str:
    """ASTRA_REFLECT_RECALL: the rules I keep (reflection.py), "" when off or on any failure (logged)."""
    if not opt_in(SW_REFLECT_RECALL):
        return ""
    try:
        import reflection  # noqa: PLC0415
        return reflection.rules_block(project, paper)
    except Exception as exc:  # noqa: BLE001
        log.warning(f"[TIMELINE] rules block skipped: {type(exc).__name__}: {exc}")
        return ""


def inject_research(prompt: str, block: str) -> str:
    """Put the block at the top of my experiment-files section, right after
    LAST ACTION RESULT. That section is the one dream._fit_architect_prompt
    always keeps when it trims an oversized prompt, so my timeline survives
    the trim; the header deliberately does not start with '=== ' so the
    trimmer treats it as part of that section."""
    if not block:
        return prompt
    anchor = "\n=== YOUR EXPERIMENT FILES + WORKSPACE ===\n"
    if anchor in prompt:
        return prompt.replace(anchor, anchor + block.rstrip("\n") + "\n\n", 1)
    anchor2 = "\n=== RECENT HISTORY ==="
    if anchor2 in prompt:
        return prompt.replace(anchor2, "\n" + block.rstrip("\n") + "\n" + anchor2, 1)
    return prompt + "\n" + block


def chat_block(user_text: str, *, discord: bool = False, partial=None) -> str:
    """ASTRA_TIMELINE_CHAT: the same recall for a conversation reply. In a
    Discord room only my work (results, records, projects, forges) is shown,
    never other conversations or my diary."""
    if not on(SW_CHAT):
        return ""
    allm = moments()
    excl = ("project_start",) + _OWN_SECTIONS + (("chat", "diary") if discord else ())
    full = opt_in(SW_CHAT_FULL)            # ASTRA_TIMELINE_CHAT_FULL: wider lines, bigger block
    if discord and opt_in(SW_LESSONS):
        excl += ("lesson",)                # a Discord room: my work only, as for chat / diary
    room_rows = None
    if discord and (opt_in(SW_DEEP) or opt_in(SW_TASKS) or opt_in(SW_RESTARTS)):
        # continuity phases: in a room nothing that can name a person (lessons, task verdicts with a
        # participant, person moments) or my private restarts; absent people are never recalled there,
        # not even on a "then:" line (those are drawn only from the kinds a room may see)
        excl += tuple(k for k in _ROOM_PRIVATE if k not in excl)
        room_rows = [m for m in allm if m.get("kind") not in excl]
    cap = _chars("ASTRA_TIMELINE_CHAT_CHARS", 1800 if full else 1100)
    picked = recall(user_text, k_relevant=4, k_latest=0, max_chars=cap,
                    exclude_kinds=excl, rows=allm)
    if partial is not None and picked:
        # build76 ASTRA_LIVE_TURN_BUDGET_MS: what I have so far, used if the turn's timeline share runs out
        partial(render(picked, rows=(allm if room_rows is None else room_rows),
                       width=(_chars("ASTRA_TIMELINE_CHAT_WIDTH", 420) if full else 200)))
    if picked or _WORK_TALK.search(str(user_text or "")):
        # asked about my work (or something in it came up): my latest results too
        picked = recall(user_text, k_relevant=4, k_latest=2, max_chars=cap,
                        exclude_kinds=excl, latest_kinds=("result",), rows=allm)
    body = render(picked, rows=(allm if room_rows is None else room_rows),
                  width=(_chars("ASTRA_TIMELINE_CHAT_WIDTH", 420) if full else 200))
    if not discord:
        # questions I left Jasper that are still open: he is the one I talk to here
        qs = asks_block(allm)
        if qs:
            body = (body + "\n" if body else "") + qs
    return body


_WORK_TALK = re.compile(r"\b(?:experiment|result|found|find|research|working on|project|claim|"
                        r"paper|measure|discover|progress|learn)\w*", re.I)


# ASTRA_TIMELINE_EXP_RANK: a printed value with a decimal point ("koch_dim=1.2699")
# is a measurement; "order=9", "seed=0" or "has_zero_len=False" are settings
# or checks. Before this, newer runs that printed only those (plus the 3-day
# newness bonus in recall) pushed her 14 Oct koch_dim=1.2699 sierp_dim=1.5637
# out of a limit-3 look_up.
_MEASURE_RE = re.compile(r"(?<![\w.])[-+]?\d+\.\d+(?:[eE][-+]?\d+)?(?![\w.])")


def _measured_values(m: Dict[str, Any]) -> List[float]:
    """The measured (non-integer) values a result printed, in order. Only what
    she printed counts: the receipt's parsed measurements can carry run timing."""
    vals: List[float] = []
    for line in m.get("numbers") or []:
        for tok in _MEASURE_RE.findall(str(line)):
            try:
                v = float(tok)
            except ValueError:
                continue
            if math.isfinite(v):
                vals.append(v)
    return vals


def _ranked_results(about: str, limit: int, allm: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Relevant results with measured values first, then the rest; within a
    group recall's own order (relevance, then newer). A run that printed the
    same measured values as one already picked (same experiment re-run, or
    the same numbers under another name) is shown once, newest first."""
    pool_k = max(limit * 10, 40)
    picked = recall(about, k_relevant=pool_k, k_latest=0, max_chars=10 ** 9,
                    kinds=("result",), rows=allm)
    cands = []
    for i, (_w, m, score) in enumerate(picked):
        vals = _measured_values(m)
        cands.append((0 if vals else 1, i, m, vals))
    cands.sort(key=lambda t: (t[0], t[1]))
    out: List[Dict[str, Any]] = []
    seen = set()
    groups: Dict[Any, Dict[str, Any]] = {}
    for _tier, _i, m, vals in cands:
        key = (("v",) + tuple(round(v, 3) for v in vals)) if vals else ("n", str(m.get("name")))
        if key in seen:
            prev = groups[key]
            if (m.get("at") or 0) > (prev.get("at") or 0):     # keep the newest of a duplicate set
                out[out.index(prev)] = m
                groups[key] = m
            continue
        if len(out) >= limit:
            continue
        seen.add(key)
        groups[key] = m
        out.append(m)
    return out


def experiments_book(about: str, limit: int) -> Tuple[List[Dict[str, Any]], List[str], int]:
    """look_up book=experiments from my timeline: every result I ever ran,
    whichever project it belonged to. (rows, lines, total)."""
    allm = [m for m in moments() if m.get("kind") == "result"]
    if not allm:
        return [], [], 0
    if about and opt_in(SW_EXP_RANK):
        rows = _ranked_results(about, limit, allm)
    elif about:
        picked = recall(about, k_relevant=limit, k_latest=0, max_chars=100000,
                        kinds=("result",), rows=allm)
        rows = [m for _w, m, _s in picked]
    else:
        rows = sorted(allm, key=lambda m: m.get("at") or 0, reverse=True)[:limit]
    lines = [f"    {m.get('name')} ({_when(m.get('at'))}"
             + (f", {m['claim_id']}" if m.get("claim_id") else "") + "): "
             + (" | ".join(m.get("numbers") or []) or "no number printed")[:220]
             for m in rows]
    return rows, lines, len(allm)


# ---------------------------------------------------------------- notebook (NOTE)

_NOTE_STATES = {"trying": "trying", "try": "trying", "testing": "trying",
                "ruled out": "ruled_out", "ruled_out": "ruled_out", "ruledout": "ruled_out",
                "rule out": "ruled_out", "rejected": "ruled_out",
                "done": "cleared", "clear": "cleared", "cleared": "cleared", "drop": "cleared"}


def _int_env(name: str, default: int) -> int:
    try:
        return max(0, int(os.environ.get(name, str(default))))
    except ValueError:
        return default


def notebook(rows: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    """My open notebook entries (trying / ruled out), oldest first; an entry
    leaves the notebook only when I clear it (NOTEBOOK: done | n:<id>)."""
    allm = rows if rows is not None else moments()
    notes = [m for m in allm if m.get("kind") == "note"]
    cleared = {str((m.get("refs") or {}).get("target")) for m in notes if m.get("outcome") == "cleared"}
    return [m for m in notes if m.get("outcome") in ("trying", "ruled_out") and m["id"] not in cleared]


def _similar(a: str, b: str, thr: float = 0.6) -> bool:
    wa, wb = _words(a), _words(b)
    if not wa or not wb:
        return a.strip().lower() == b.strip().lower()
    return len(wa & wb) / float(len(wa | wb)) >= thr


def note_cmd(payload: str, *, project: Optional[Dict[str, Any]] = None, affect: Any = None) -> str:
    """NOTEBOOK verb (ASTRA_TIMELINE_NOTEBOOK). My own scratchpad, kept across
    projects and restarts as moments in my ledger:
      NOTEBOOK: trying | what I am trying
      NOTEBOOK: ruled out | what | why
      NOTEBOOK: done | n:<id>          (clears an entry)"""
    if not on(SW_NOTEBOOK) or not on(SW_MOMENTS):
        return "ERROR: NOTE is switched off (ASTRA_TIMELINE_NOTEBOOK / ASTRA_TIMELINE_MOMENTS)."
    parts = [p.strip() for p in str(payload or "").split("|")]
    head = parts[0].lower().rstrip(":") if parts else ""
    state = _NOTE_STATES.get(head)
    if state is None:
        state, rest = "trying", [p for p in parts if p]
    else:
        rest = [p for p in parts[1:] if p]
    text = _clip(rest[0] if rest else "", 300)
    why = _clip(" | ".join(rest[1:]), 300) if len(rest) > 1 else ""
    allm = moments(fresh=True)
    open_notes = notebook(allm)
    if state == "cleared":
        tid = re.sub(r"^n:", "", text.strip().lower())
        target = next((m for m in open_notes if tid and m["id"].lower().startswith(tid)), None)
        if target is None and text:
            target = next((m for m in reversed(open_notes) if _similar(text, m.get("refs", {}).get("text", ""), 0.5)), None)
        if target is None:
            return ("ERROR: NOTEBOOK: done needs one of my open entries: "
                    + (", ".join("n:" + m["id"][:8] for m in open_notes[-6:]) or "my notebook is empty"))
        mid = write("note", f"NOTE cleared: {target.get('refs', {}).get('text', '')}", outcome="cleared",
                    refs={"target": target["id"], "text": target.get("refs", {}).get("text", "")},
                    project=project, claim_id=(project or {}).get("claim_id"), affect=affect,
                    dedup="clear:" + target["id"])
        return f"NOTED: cleared n:{target['id'][:8]} from my notebook." if mid else "ERROR: NOTE not saved (ledger refused; see log)."
    if len(text) < 8:
        return "ERROR: NOTE needs what I am trying or ruled out, e.g. NOTEBOOK: ruled out | n=500 edge run | times out at 30 s"
    if state == "ruled_out" and not why:
        return "ERROR: NOTEBOOK: ruled out needs the reason: NOTEBOOK: ruled out | what | why"
    for m in open_notes:
        if m.get("outcome") == state and _similar(text, (m.get("refs") or {}).get("text", "")):
            return f"NOTED already: n:{m['id'][:8]} ({state.replace('_', ' ')}) -- {_clip(m['refs'].get('text'), 120)}"
    day_ago = time.time() - 86400
    if sum(1 for m in allm if m.get("kind") == "note" and (m.get("at") or 0) > day_ago) >= _int_env("ASTRA_NOTE_DAILY_CAP", 24) \
            and not __import__('her_way').on('ASTRA_NO_COUNT_CAPS'):   # audit B9
        return "NOTE held back: my notebook already took its daily cap of entries; clear or reuse one."
    what = f"NOTE {state.replace('_', ' ')}: {text}" + (f" -- because {why}" if why else "")
    mid = write("note", what, outcome=state, refs={"text": text, "why": why},
                project=project, claim_id=(project or {}).get("claim_id"), affect=affect,
                numbers=number_lines(text + " " + why, limit=3),
                dedup=f"{state}:{_sha(text.lower())}:{int(time.time() // 60)}")
    if not mid:
        return "ERROR: NOTE not saved (ledger refused; see log)."
    return f"NOTED: n:{mid[:8]} {state.replace('_', ' ')} -- {text}" + (f" (because {why})" if why else "")


def notebook_block(rows: Optional[List[Dict[str, Any]]] = None, max_chars: Optional[int] = None) -> str:
    if not on(SW_NOTEBOOK):
        return ""
    cap = max_chars if max_chars is not None else _chars("ASTRA_TIMELINE_NOTEBOOK_CHARS", 700)
    items = notebook(rows)
    head = "MY NOTEBOOK (NOTEBOOK: trying | what  /  NOTEBOOK: ruled out | what | why  /  NOTEBOOK: done | n:<id>):"
    if not items:
        return head + " empty."
    ruled = [m for m in items if m.get("outcome") == "ruled_out"]
    trying = [m for m in items if m.get("outcome") == "trying"]
    lines = []
    for m in trying[::-1] + ruled[::-1]:        # newest first, trying before ruled out
        r = m.get("refs") or {}
        ln = (f"- n:{m['id'][:8]} {'trying' if m.get('outcome') == 'trying' else 'RULED OUT'} "
              f"({_when(m.get('at'))}): {_clip(r.get('text'), 160)}"
              + (f" -- because {_clip(r.get('why'), 140)}" if r.get("why") else ""))
        if len(head) + sum(len(x) + 1 for x in lines) + len(ln) > cap:
            lines.append(f"- (+{len(items) - len(lines)} older entries in my ledger)")
            break
        lines.append(ln)
    return head + "\n" + "\n".join(lines)


# ---------------------------------------------------------------- questions for Jasper (ASK)

def pending_asks(rows: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    """Questions I left Jasper that are neither resolved nor expired."""
    allm = rows if rows is not None else moments()
    asks = [m for m in allm if m.get("kind") == "ask"]
    closed = {str((m.get("refs") or {}).get("target")) for m in asks if m.get("outcome") in ("resolved", "expired")}
    ttl = _int_env("ASTRA_ASK_EXPIRE_DAYS", 7) * 86400
    now = time.time()
    return [m for m in asks if m.get("outcome") == "pending" and m["id"] not in closed
            and now - float(m.get("at") or 0) < ttl]


def ask_cmd(payload: str, *, project: Optional[Dict[str, Any]] = None, affect: Any = None,
            notes_path: Optional[str] = None, vessel: Any = None) -> str:
    """ASK_JASPER verb (ASTRA_TIMELINE_ASK). One short, clear question for Jasper
    when I am blocked on something only he can provide (a missing library,
    a file, a permission). Delivered on the note channel his dashboard
    already shows (notes_to_jasper.txt -> the whispers panel) and kept as a
    pending moment until I resolve it:
      ASK_JASPER: <question> | <what I am blocked on>
      ASK_JASPER: --resolved q:<id> | <what happened>
      ASK_JASPER: --list
    Capped (ASTRA_ASK_MAX_PENDING, ASTRA_ASK_MIN_HOURS, ASTRA_ASK_DAILY_CAP)
    and deduplicated against my pending questions."""
    if not on(SW_ASK) or not on(SW_MOMENTS):
        return "ERROR: ASK is switched off (ASTRA_TIMELINE_ASK / ASTRA_TIMELINE_MOMENTS)."
    raw = str(payload or "").strip()
    allm = moments(fresh=True)
    pend = pending_asks(allm)
    if raw.lower().startswith("--list") or not raw:
        if not pend:
            return "ASK_JASPER: no question of mine is waiting for Jasper."
        return "ASK pending: " + " ; ".join(f"q:{m['id'][:8]} ({_when(m.get('at'))}) {_clip((m.get('refs') or {}).get('question'), 120)}" for m in pend)
    if raw.lower().startswith("--resolved"):
        body = raw[len("--resolved"):].strip()
        tid, _, how = body.partition("|")
        tid = re.sub(r"^q:", "", tid.strip().lower())
        target = next((m for m in pend if tid and m["id"].lower().startswith(tid)), None)
        if target is None:
            return "ERROR: ASK --resolved needs a pending q:<id>: " + (", ".join("q:" + m["id"][:8] for m in pend) or "none pending")
        mid = write("ask", f"ASK resolved: {_clip((target.get('refs') or {}).get('question'), 200)} -- {_clip(how, 200)}",
                    outcome="resolved", refs={"target": target["id"], "how": _clip(how, 300)},
                    project=project, affect=affect, dedup="resolved:" + target["id"])
        return f"ASK q:{target['id'][:8]} marked resolved." if mid else "ERROR: ASK not saved (ledger refused; see log)."
    question, _, blocked = raw.partition("|")
    question, blocked = _clip(question, 300), _clip(blocked, 200)
    if len(question) < 12:
        return "ERROR: ASK needs one clear question, e.g. ASK_JASPER: could you install gudhi in my venv? | Betti numbers need it"
    _open_q = __import__('her_way').on('ASTRA_NO_COUNT_CAPS')   # audit B7: a visible queue; nothing is blocked
    for m in ([] if _open_q else pend):
        if _similar(question, (m.get("refs") or {}).get("question", ""), 0.5):
            return (f"ASK already waiting: q:{m['id'][:8]} asked {_when(m.get('at'))} -- "
                    f"{_clip(m['refs'].get('question'), 140)}. Jasper has it; not asking twice.")
    if len(pend) >= _int_env("ASTRA_ASK_MAX_PENDING", 3) and not _open_q:
        return (f"ASK held back: {len(pend)} of my questions are still waiting for Jasper "
                f"({', '.join('q:' + m['id'][:8] for m in pend)}). Resolve one first (ASK_JASPER: --resolved q:<id> | ...).")
    now = time.time()
    mine = [m for m in allm if m.get("kind") == "ask" and m.get("outcome") == "pending"]
    if mine and now - float(mine[-1].get("at") or 0) < _int_env("ASTRA_ASK_MIN_HOURS", 2) * 3600 and not _open_q:
        return f"ASK held back: I asked Jasper something at {_when(mine[-1].get('at'))}; one question per {_int_env('ASTRA_ASK_MIN_HOURS', 2)} h."
    if sum(1 for m in mine if now - float(m.get("at") or 0) < 86400) >= _int_env("ASTRA_ASK_DAILY_CAP", 3) and not _open_q:
        return "ASK held back: daily cap of questions for Jasper reached."
    if not notes_path:
        return "ERROR: ASK has no channel to Jasper (whisper notes path not wired)."
    mid = write("ask", f"ASK Jasper: {question}" + (f" (blocked on: {blocked})" if blocked else ""),
                outcome="pending", refs={"question": question, "blocked_on": blocked, "channel": "notes_to_jasper"},
                project=project, claim_id=(project or {}).get("claim_id"), affect=affect,
                dedup=f"ask:{_sha(question.lower())}:{int(now // 3600)}")
    if not mid:
        return "ERROR: ASK not saved (ledger refused; see log)."
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{stamp}] [ASK q:{mid[:8]}] {question}" + (f" (blocked on: {blocked})" if blocked else "") + "\n"
    try:
        with open(notes_path, "a", encoding="utf-8") as fh:
            fh.write(line)
    except OSError as exc:
        log.warning(f"[TIMELINE] ASK q:{mid[:8]} saved but not delivered: {exc}")
        write("ask", f"ASK q:{mid[:8]} not delivered: {exc}", outcome="expired",
              refs={"target": mid, "how": f"delivery failed: {exc}"}, dedup="undelivered:" + mid)
        return f"ERROR: ASK could not reach Jasper's notes ({exc}); nothing is pending."
    try:
        if vessel is not None:
            vessel.add_memory(content=f"I asked Jasper (q:{mid[:8]}): {question}", source="Whisper", status="INSIGHT")
    except Exception as exc:  # noqa: BLE001
        log.debug(f"[TIMELINE] vessel memory for ASK skipped: {exc}")
    log.info(f"[TIMELINE] ASK q:{mid[:8]} -> Jasper: {_clip(question, 120)}")
    also = ""
    if on(SW_ASK_DM):
        also += " " + ask_discord_dm(mid, question, blocked)
    if on(SW_ASK_WREN):
        ask_wren(mid, question, blocked, project=project, at=now)
    return (f"SUCCESS: asked Jasper q:{mid[:8]} -- it is in his notes panel; pending until I resolve it "
            f"(ASK_JASPER: --resolved q:{mid[:8]} | ...)." + also
            + (("\nQuestions waiting for Jasper ({}): ".format(len(pend) + 1) + " ; ".join(   # audit B7: the queue, shown
                "q:{} {}".format(m['id'][:8], __import__('her_way').hers('questions to Jasper', m.get('at'), (m.get('refs') or {}).get('question')))
                for m in pend)) if _open_q and pend else ""))


# ---------------------------------------------------------------- ASK delivery (Discord DM, Wren)

def user_env(name: str) -> str:
    """An environment value: this process first, then Jasper's saved Windows
    user environment (HKCU\\Environment, read only), so a value he sets with
    setx / System Properties reaches me without a relaunch and without
    run_astra.bat. Never logged."""
    val = os.environ.get(name, "")
    if val:
        return val.strip()
    if os.name == "nt":
        try:
            import winreg  # noqa: PLC0415
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
                v, _t = winreg.QueryValueEx(k, name)
            return str(v or "").strip()
        except OSError:
            return ""
    return ""


def _ask_dm_text(qid: str, question: str, blocked: str) -> str:
    head = f"Astra here, a question for you (q:{qid}): "
    tail = (f" What only you can give me: {blocked}." if blocked else "") + \
           f" Answer here or on my dashboard; I mark it with ASK_JASPER: --resolved q:{qid}."
    room = 400 - len(head) - len(tail)
    return head + _clip(question, max(60, room)) + tail if room >= 60 else _clip(head + question + tail, 400)


def test_isolation_reason() -> str:
    """ASTRA_ASK_TEST_ISOLATE (default 0). 1: a process that is plainly a test never sends an ASK as a
    Discord DM or to Wren's webhook (2026-10-15 17:25: a lifecycle test tripped the self-edit breaker and
    its notice reached Jasper's Discord). Strict on purpose, so a real question is never dropped: only
    ASTRA_ASK_TEST=1, pytest running (PYTEST_CURRENT_TEST), ASTRA_LIFECYCLE_DIR set to a folder that is not
    my live data/self_edit_lifecycle (the live app never sets it), or a __main__ that is a test runner or
    test_*.py. Returns the reason, or '' (deliver as usual). 0/unset: always ''."""
    if os.environ.get(SW_ASK_TEST_ISOLATE, "0") != "1":
        return ""
    if os.environ.get("ASTRA_ASK_TEST", "").strip() == "1":
        return "ASTRA_ASK_TEST=1"
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return "running under pytest"
    lc = os.environ.get("ASTRA_LIFECYCLE_DIR", "").strip()
    if lc:
        live = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "self_edit_lifecycle")
        if os.path.normcase(os.path.realpath(lc)) != os.path.normcase(os.path.realpath(live)):
            return "ASTRA_LIFECYCLE_DIR is not my live lifecycle folder"
    import sys  # noqa: PLC0415
    main_file = str(getattr(sys.modules.get("__main__"), "__file__", "") or "")
    base = os.path.basename(main_file).lower()
    parts = {p.lower() for p in re.split(r"[\\/]", main_file) if p}
    if (base.startswith("test_") or base.endswith("_test.py")
            or parts & {"pytest", "_pytest", "unittest"}):
        return f"started as a test ({base or 'unknown'})"
    return ""


ASK_ECHO_WAIT_S = 960.0      # the bridge sends a private message only within 15 min of queueing
ASK_ECHO_POLL_S = 5.0


def delivery_echo_level() -> int:
    """ASTRA_ASK_DELIVERY_ECHO: 0/unset off (as before); 1 the bridge's sent/failed result for an ASK DM
    is written to astra.log (the Wren webhook result already is); 2 also a timeline moment per channel
    (kind 'ask', outcome 'delivery': it never opens, closes or counts as a question). Never the URL,
    key or token."""
    v = os.environ.get(SW_ASK_ECHO, "0").strip()
    return 2 if v == "2" else 1 if v == "1" else 0


def _echo_moment(mid: str, channel: str, result: str) -> None:
    if delivery_echo_level() < 2:
        return
    try:
        write("ask", f"ASK q:{mid[:8]} delivery via {channel}: {_clip(result, 200)}", outcome="delivery",
              refs={"target": mid, "channel": channel, "result": _clip(result, 200)},
              dedup=f"delivery:{channel}:{mid}")
    except Exception as exc:  # noqa: BLE001
        log.debug(f"[TIMELINE] ASK q:{mid[:8]} delivery moment skipped: {type(exc).__name__}")


def _dm_echo(mid: str, oid: str, name: str, wait_s: Optional[float] = None,
             poll_s: Optional[float] = None) -> None:
    """ASTRA_ASK_DELIVERY_ECHO: wait for the bridge's word on this DM (read-only, discord_state.settled)
    and say it in astra.log. Never raises."""
    qid = mid[:8]
    try:
        import discord_state as ds  # noqa: PLC0415
        wait = ASK_ECHO_WAIT_S if wait_s is None else float(wait_s)
        every = ASK_ECHO_POLL_S if poll_s is None else float(poll_s)
        got = (ds.settled([oid], timeout=wait, every=every) or {}).get(oid) or {}
        st = str(got.get("status") or "queued")
        if st == "sent":
            res = "sent"
            log.info(f"[TIMELINE] ASK q:{qid} Discord DM to {name} delivered by the bridge ({oid})")
        elif st == "failed":
            why = _clip(got.get("reason") or "no reason given", 160)
            res = f"failed: {why}"
            log.warning(f"[TIMELINE] ASK q:{qid} Discord DM to {name} failed ({oid}): {why}")
        else:
            res = f"still queued after {int(wait // 60)} min"
            log.warning(f"[TIMELINE] ASK q:{qid} Discord DM to {name} still queued after {int(wait // 60)} min "
                        f"({oid}): the bridge has not sent it")
        _echo_moment(mid, "discord_dm", res)
    except Exception as exc:  # noqa: BLE001
        log.warning(f"[TIMELINE] ASK q:{qid} Discord DM result unknown ({type(exc).__name__})")


def _start_dm_echo(mid: str, oid: str, name: str, wait_s: Optional[float] = None,
                   poll_s: Optional[float] = None) -> Optional[threading.Thread]:
    if not oid:
        return None
    th = threading.Thread(target=_dm_echo, args=(mid, oid, name, wait_s, poll_s),
                          name=f"ask-dm-echo-{mid[:8]}", daemon=True)
    th.start()
    return th


def ask_discord_dm(mid: str, question: str, blocked: str) -> str:
    """ASTRA_ASK_DISCORD_DM: the ASK as a private message to Jasper through my
    existing Discord bridge path (discord_state outbox -> the bridge sends
    kind 'dm' to his account id). The ASK caps already ran; on top, the
    Discord rules that protect him still hold: private messages switched on,
    his account resolved from my people book (one account, not a bot), no
    'stop messaging me' from him, nothing shaped like a key/link/someone
    else's words, Discord's slow-down and closed-door backoffs, and my hourly
    post cap. Not the consent rule for strangers (he asked for these).
    Returns the sentence I read; never raises."""
    qid = mid[:8]
    _iso = test_isolation_reason()   # ASTRA_ASK_TEST_ISOLATE
    if _iso:
        log.warning(f"[TIMELINE] ASK q:{qid} Discord DM refused under test isolation ({_iso})")
        return "(No Discord DM: refused under test isolation.)"
    try:
        import discord_state as ds  # noqa: PLC0415
    except Exception as exc:  # noqa: BLE001
        log.warning(f"[TIMELINE] ASK q:{qid} Discord DM not sent: discord_state unavailable ({type(exc).__name__})")
        return "(No Discord DM: my Discord is unavailable.)"
    try:
        if not ds.dm_on():
            log.info(f"[TIMELINE] ASK q:{qid} Discord DM not sent: Discord or its private messages are off (ASTRA_DISCORD / ASTRA_DISCORD_DM)")
            return "(No Discord DM: my Discord private messages are off.)"
        to = user_env("ASTRA_ASK_DISCORD_TO") or "Jasper"
        name, uid, why = ds._address(to)
        if why:
            log.warning(f"[TIMELINE] ASK q:{qid} Discord DM not sent: {why}")
            return f"(No Discord DM: {_clip(why, 160)})"
        text = _ask_dm_text(qid, question, blocked)
        now = time.time()
        with ds._LOCK:
            problem = ds._private_stop_problem(uid) or ds._dm_text_problem(text, ds._ids_of(name) | {uid}, now)
            if not problem:
                every = ds._dms_since(now - max(ds.DM_BACKOFF_S, ds.DM_CLOSED_S))
                if any(r.get("status") == "failed" and now - r["queued_ts"] < ds.DM_BACKOFF_S
                       and "too fast or restricted" in str(r.get("reason") or "") for r in every):
                    problem = "Discord told me to slow down with private messages (or my account is restricted)"
                elif any(r.get("status") == "failed" and now - r["queued_ts"] < ds.DM_CLOSED_S
                         and "closed" in str(r.get("reason") or "").lower()
                         and (str(r.get("target")) == uid or str(r.get("person")) == name) for r in every):
                    problem = f"{name}'s private messages are closed to me"
                elif ds._posts_last_hour() >= int(ds._cfg("max_posts_per_hour", 20)):
                    problem = "my hourly post cap is spent"
            if problem:
                log.warning(f"[TIMELINE] ASK q:{qid} Discord DM not sent: {_clip(problem, 200)}")
                return f"(No Discord DM: {_clip(problem, 160)})"
            row = ds._queue("dm", uid, text, channel="DM", person=name)
        beat = ds.bridge_beat() or {}
        age = ds._beat_age(beat) if beat else None
        stale = age is None or age > ds.BRIDGE_BEAT_S * 3
        log.info(f"[TIMELINE] ASK q:{qid} Discord DM to {name} queued ({row.get('oid')})"
                 + (" -- the bridge is not beating; it sends if it starts within 15 min" if stale else ""))
        if delivery_echo_level():   # ASTRA_ASK_DELIVERY_ECHO
            _start_dm_echo(mid, str(row.get('oid') or ''), name)
        return f"Also queued as a Discord DM to {name} ({row.get('oid')})."
    except Exception as exc:  # noqa: BLE001  (a DM failure must never lose the ASK)
        log.warning(f"[TIMELINE] ASK q:{qid} Discord DM failed: {type(exc).__name__}: {_clip(exc, 160)}")
        return f"(No Discord DM: {type(exc).__name__}.)"


_WREN = {"unset_logged": False, "last_fail": 0.0}
WREN_TIMEOUT_S = 10.0
WREN_FAIL_PAUSE_S = 600.0       # after a failure, the next ASK inside this window is not POSTed (no storm)


def wren_headers(key: str) -> Dict[str, str]:
    """Auth for the webhook that wakes Wren (a Cursor/Grok Bot automation
    webhook: its generated header is 'Authorization: Bearer crsr_...'). The key
    may be saved with or without the 'Bearer ' prefix. X-Webhook-Key carries
    the same key for a receiver that reads that header instead."""
    k = str(key or "").strip()
    if k.lower().startswith("bearer "):
        k = k[7:].strip()
    return {"Content-Type": "application/json", "User-Agent": "Astra-ASK/1",
            "Authorization": f"Bearer {k}", "X-Webhook-Key": k}


def ask_wren(mid: str, question: str, blocked: str, *, project: Optional[Dict[str, Any]] = None,
             at: Optional[float] = None, wait: bool = False) -> Optional[threading.Thread]:
    """ASTRA_ASK_WREN: POST {question, need, qid, claim, project, ts} to the
    webhook in ASTRA_WREN_WEBHOOK_URL with ASTRA_WREN_WEBHOOK_KEY, once, in a
    background thread (10 s timeout, no retry). Neither value is ever logged.
    Unset: logged once, nothing else happens."""
    _iso = test_isolation_reason()   # ASTRA_ASK_TEST_ISOLATE: refused before the webhook is even read
    if _iso:
        log.warning(f"[TIMELINE] ASK q:{mid[:8]} not sent to Wren: refused under test isolation ({_iso})")
        return None
    url, key = user_env("ASTRA_WREN_WEBHOOK_URL"), user_env("ASTRA_WREN_WEBHOOK_KEY")
    qid = mid[:8]
    if not url or not key:
        if not _WREN["unset_logged"]:
            _WREN["unset_logged"] = True
            log.info("[TIMELINE] ASK delivery to Wren is not configured (ASTRA_WREN_WEBHOOK_URL / "
                     "ASTRA_WREN_WEBHOOK_KEY unset); questions still reach Jasper.")
        return None
    if not url.lower().startswith("https://"):
        log.warning(f"[TIMELINE] ASK q:{qid} not sent to Wren: the webhook URL is not https")
        return None
    if time.time() - _WREN["last_fail"] < WREN_FAIL_PAUSE_S:
        log.warning(f"[TIMELINE] ASK q:{qid} not sent to Wren: the last attempt failed under "
                    f"{int(WREN_FAIL_PAUSE_S // 60)} min ago")
        return None
    import datetime  # noqa: PLC0415
    ts = datetime.datetime.fromtimestamp(float(at or time.time())).astimezone().isoformat(timespec="seconds")
    body = json.dumps({"question": question, "need": blocked or "", "qid": qid,
                       "claim": (project or {}).get("claim_id"),
                       "project": _clip((project or {}).get("title"), 300) or None,
                       "ts": ts}).encode("utf-8")
    headers = wren_headers(key)

    def _post():
        import urllib.error  # noqa: PLC0415
        import urllib.request  # noqa: PLC0415
        try:
            req = urllib.request.Request(url, data=body, headers=headers, method="POST")
            with urllib.request.urlopen(req, timeout=WREN_TIMEOUT_S) as resp:
                code = getattr(resp, "status", None) or resp.getcode()
            log.info(f"[TIMELINE] ASK q:{qid} sent to Wren (HTTP {code})")
            _echo_moment(mid, "wren", f"sent (HTTP {code})")   # ASTRA_ASK_DELIVERY_ECHO=2
        except urllib.error.HTTPError as exc:
            _WREN["last_fail"] = time.time()
            log.warning(f"[TIMELINE] ASK q:{qid} not accepted by Wren's webhook (HTTP {exc.code})")
            _echo_moment(mid, "wren", f"not accepted (HTTP {exc.code})")   # ASTRA_ASK_DELIVERY_ECHO=2
        except Exception as exc:  # noqa: BLE001  (timeout, DNS, TLS: logged, never raised, no retry)
            _WREN["last_fail"] = time.time()
            reason = getattr(exc, "reason", None)
            log.warning(f"[TIMELINE] ASK q:{qid} could not reach Wren's webhook ({type(exc).__name__}"
                        + (f": {type(reason).__name__}" if reason is not None else "") + ")")
            _echo_moment(mid, "wren", f"could not reach ({type(exc).__name__})")   # ASTRA_ASK_DELIVERY_ECHO=2

    th = threading.Thread(target=_post, name=f"ask-wren-{qid}", daemon=True)
    th.start()
    if wait:
        th.join(WREN_TIMEOUT_S + 5)
    return th


def asks_block(rows: Optional[List[Dict[str, Any]]] = None) -> str:
    if not on(SW_ASK):
        return ""
    pend = pending_asks(rows)
    if not pend:
        return ""
    return ("QUESTIONS I LEFT JASPER, STILL OPEN (ASK_JASPER: --resolved q:<id> | what happened):\n"
            + "\n".join(f"- q:{m['id'][:8]} ({_when(m.get('at'))}): {_clip((m.get('refs') or {}).get('question'), 200)}"
                        + (f" [blocked on: {_clip(m['refs'].get('blocked_on'), 100)}]" if (m.get('refs') or {}).get('blocked_on') else "")
                        for m in pend))


# ---------------------------------------------------------------- views

def carried_view(max_items: int = 6) -> str:
    """ASTRA_TIMELINE_VIEWS: what my last closed project held, rebuilt from
    the ledger (the file copy can be deleted or stale; the moments cannot)."""
    if not on(SW_VIEWS):
        return ""
    allm = moments()
    close = next((m for m in reversed(allm) if m.get("kind") == "project_close"
                  and not m.get("backfilled")), None)
    if close is None:
        return ""
    by_id = {m["id"]: m for m in allm}
    held = [by_id[i] for i in (close.get("refs") or {}).get("results") or [] if i in by_id]
    lines = [f"WHAT MY PREVIOUS PROJECT HELD (rebuilt from my timeline; closed {_when(close.get('at'))}): "
             f"{_clip(close.get('what'), 300)}"]
    nxt = _next_of(allm)
    for m in held[-max_items:]:
        lines.append(_render(m, nxt.get(m["id"]), 240))
    for n in (close.get("numbers") or [])[:4]:
        lines.append(f"- held: {n}")
    states = (close.get("refs") or {}).get("claims") or []
    if states:
        lines.append("- claims then: " + ", ".join(states))
    return "\n".join(lines)


def results_line(title: str, limit: int = 4) -> str:
    """Verbatim numbers of a project's results, for its CONCLUDED INQUIRY memory."""
    t = _clip(title, 200)
    rows = [m for m in moments() if m.get("kind") == "result" and m.get("numbers")
            and (m.get("project") or {}).get("title") == t]
    return "; ".join(f"{m.get('name')}: " + " | ".join(m["numbers"][:3]) for m in rows[-limit:])


# ---------------------------------------------------------------- evidence (RECORD)

def record_body_for(unrec: Dict[str, Any], workspace: str) -> Optional[Tuple[str, str]]:
    """ASTRA_TIMELINE_EVIDENCE: the real numbers for an auto-RECORD of an
    unrecorded experiment, verbatim from its result moment (or its run
    artifact when the moment predates the timeline), plus the run reference
    when that run is in my current paper. None = no numbers exist, so no
    RECORD may be constructed from the name alone (live 20:57:56 rewrote
    'RECORD: C4 | koch_dim=1.2699 ...' into 'RECORD: C10 | koch_vs_sierp')."""
    name = str((unrec or {}).get("experiment") or "")
    ref = str((unrec or {}).get("result_ref") or "")
    run_id = ""
    m = re.search(r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})", ref)
    if m:
        run_id = m.group(1)
    nums: List[str] = []
    mom = None
    try:
        mom = result_moment_for(run_id=run_id, name=name)
    except sqlite3.Error as exc:
        log.warning(f"[TIMELINE] result moment lookup failed: {exc}")
    if mom and mom.get("numbers"):
        nums = list(mom["numbers"])
        run_id = run_id or str(mom.get("run_id") or "")
    elif ref:
        data = _run_payload(workspace, ref)
        if data and str(data.get("status")) == "success":
            f = result_fields(data)
            nums = f["numbers"]
            run_id = run_id or str(f.get("run_id") or "")
    nums = [n for n in nums if re.search(r"\d", n)]
    if not nums:
        return None
    body = " ".join(nums[:4]).replace("|", "/")[:240]
    run_ref = ""
    if run_id and workspace:
        cand = os.path.join(workspace, "paper", "artifacts", "runs", run_id + ".json")
        if os.path.isfile(cand):
            run_ref = "paper/artifacts/runs/" + run_id + ".json"
    return body, run_ref


def evidence_moment_for(provenance: Optional[Dict[str, Any]], result: str, artifact_ref: str = "") -> Optional[str]:
    """The result moment a RECORD's evidence rests on (run id first, then
    the run named in its ref, then an experiment name in the text)."""
    prov = provenance or {}
    rid = str(prov.get("run_id") or "")
    if not rid:
        m = re.search(r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})",
                      f"{artifact_ref} {prov.get('artifact_ref') or ''}")
        rid = m.group(1) if m else ""
    mom = None
    try:
        mom = result_moment_for(run_id=rid)
        if mom is None:
            token = re.match(r"\s*([A-Za-z_][A-Za-z0-9_]{2,40})\s*$", str(result or ""))
            if token:
                mom = result_moment_for(name=token.group(1))
    except sqlite3.Error as exc:
        log.warning(f"[TIMELINE] evidence moment lookup failed: {exc}")
    return mom["id"] if mom else None


# ---------------------------------------------------------------- history window

def history_window(history: List[Any], scaffold_tags: Iterable[str], keep: int = 6) -> List[Any]:
    """ASTRA_TIMELINE_HISTORY_PRIORITY: first entry, my newest real success
    when it has scrolled out, my last `keep` ACTION entries, and the newest
    scaffolding line only if it is newer than my last action. Order kept."""
    hist = list(history or [])
    if len(hist) <= keep + 1:
        return hist
    tags = tuple(scaffold_tags or ())
    is_scaf = [any(t in str(e)[:300] for t in tags) for e in hist]
    actions = [i for i in range(1, len(hist)) if not is_scaf[i]]
    chosen = set(actions[-keep:])
    chosen.add(0)
    succ = [i for i in actions if re.search(r"\[OUTCOME\]:\s*[A-Z_]+\s*\(success;", str(hist[i]))]
    if succ and succ[-1] not in chosen:
        chosen.add(succ[-1])
    scaf = [i for i in range(1, len(hist)) if is_scaf[i]]
    if scaf and (not actions or scaf[-1] > actions[-1]):
        chosen.add(scaf[-1])
    out, prev = [], -1
    for i in sorted(chosen):
        if prev >= 0 and i != prev + 1:
            out.append("... [EARLIER STEPS ARCHIVED] ...")
        out.append(hist[i])
        prev = i
    return out


__all__ = ["write", "write_async", "moments", "note_result", "note_cycle", "note_record",
           "note_project_start", "note_project_close", "note_handoff", "note_chat", "note_diary", "recall",
           "render", "research_block", "inject_research", "chat_block", "experiments_book",
           "carried_view", "results_line", "record_body_for", "evidence_moment_for", "note_cmd", "notebook", "notebook_block",
           "ask_cmd", "pending_asks", "asks_block", "ask_discord_dm", "ask_wren", "user_env",
           "hygiene_reason", "moment_hygiene", "dimension_problem", "broken_tool_windows",
           "history_window", "result_moment_for", "set_affect_source", "affect_now", "on",
           "KINDS", "opt_in", "current_name", "lesson_teacher", "note_lesson", "note_lesson_async",
           "lessons", "lessons_block"]


# ---------------------------------------------------------------- continuity phases 1-5 (17 Oct 2026)
# Every function below returns "" / [] / None while its switch is unset or 0.

def _dur(seconds: Any) -> str:
    try:
        s = float(seconds)
    except (TypeError, ValueError):
        return "an unknown time"
    if not math.isfinite(s) or s < 0:
        return "an unknown time"
    if s < 90:
        return f"{int(s)} s"
    if s < 5400:
        return f"{int(round(s / 60))} min"
    if s < 172800:
        return f"{s / 3600:.1f} h"
    return f"{s / 86400:.1f} days"


def note_task_verdict(item: Dict[str, Any], outcome: str, *, attempt: Optional[Dict[str, Any]] = None,
                      suffix: str = "") -> Optional[str]:
    """ASTRA_TIMELINE_TASKS: one task_verdict moment for an activity change that
    already committed in activities.sqlite3 (pass / fail / unverified / attempt /
    parked / created / done). Dedup act:<id>:<revision>[:suffix], so a replay
    never writes twice. Never raises; None when off or not written."""
    if not opt_in(SW_TASKS) or not on(SW_MOMENTS):
        return None
    try:
        item = item or {}
        aid = str(item.get("id") or "")
        rev = int(item.get("revision") or 0)
        title = _clip(item.get("title"), 120)
        att = attempt or ((item.get("attempts") or [None])[-1] if outcome in ("pass", "fail", "unverified") else None) or {}
        evidence = _clip(att.get("evidence") or "", 300)
        said = _clip(att.get("outcome") or item.get("outcome") or "", 300)
        nxt = _clip(item.get("next_step") or "", 200)
        parts = {
            "created": f"I made the task '{title}' from a lesson ({item.get('lesson_ref')})",
            "parked": f"My task '{title}' was parked out of quiet time"
                      + (f": {_clip(item.get('park_reason'), 160)}" if item.get("park_reason") else ""),
            "done": f"I finished the task '{title}'",
        }
        what = parts.get(outcome) or f"I finished the task '{title}': {outcome}"
        if said and outcome not in ("created", "parked"):
            what += f" -- {said}"
        if evidence:
            what += f" | evidence: {evidence}"
        if item.get("check") and outcome in ("pass", "fail", "unverified"):
            what += f" | check: {_clip(item.get('check'), 160)}"
        if nxt and outcome in ("fail", "attempt", "parked", "created"):
            what += f" | next: {nxt}"
        parts_ = item.get("participants") or []
        refs = {"activity_id": aid, "revision": rev, "title": title, "check": _clip(item.get("check") or "", 200),
                "evidence": evidence, "next_step": nxt, "lesson_ref": item.get("lesson_ref") or None,
                "participant": (_clip(parts_[0].get("name"), 60) if parts_ and isinstance(parts_[0], dict) else None),
                "source": {"store": "activities", "row": f"{aid}:{rev}"}}
        return write("task_verdict", what, name=title[:80], outcome=outcome, refs=refs,
                     dedup=f"act:{aid}:{rev}" + (f":{suffix}" if suffix else ""), max_what=900,
                     source_category="native_inference")
    except Exception as exc:  # noqa: BLE001  (the activity change already committed; it stands)
        log.warning(f"[TIMELINE] task_verdict moment not written: {type(exc).__name__}: {exc}")
        return None


def task_verdicts(activity_id: Optional[str] = None,
                  rows: Optional[List[Dict[str, Any]]] = None) -> List[Dict[str, Any]]:
    """task_verdict moments, newest first ([] while ASTRA_TIMELINE_TASKS is off)."""
    if not opt_in(SW_TASKS):
        return []
    allm = rows if rows is not None else moments()
    out = [m for m in allm if m.get("kind") == "task_verdict"
           and (activity_id is None or (m.get("refs") or {}).get("activity_id") == activity_id)]
    return sorted(out, key=lambda m: (m.get("at") or 0, m.get("seq") or 0), reverse=True)


_END_WORDS = {"chosen_sleep": "a chosen sleep", "clean": "a clean stop", "unclean": "an unclean (not chosen)",
              "developer_restart": "a developer restart", "first_boot": "my first boot", "unknown": "an unrecorded"}


def restart_moments(limit: int = 20) -> List[Dict[str, Any]]:
    """ASTRA_TIMELINE_RESTARTS: a VIEW over the restart_gap rows orientation
    already writes (dedup 'restart_gap:<boot>'), read as kind 'restart'
    moments, newest first. Nothing is copied or written."""
    if not opt_in(SW_RESTARTS):
        return []
    db = _read_conn()
    if db is None:
        return []
    out: List[Dict[str, Any]] = []
    with closing(db):
        cur = db.execute("SELECT seq, data FROM events WHERE dedup_key >= ? AND dedup_key < ? "
                         "ORDER BY seq DESC LIMIT ?", ("restart_gap:", "restart_gap;", max(1, int(limit))))
        for seq, data in cur:
            try:
                ev = json.loads(data)
            except ValueError:
                continue
            if ev.get("event_type") != "restart_gap" or ev.get("tombstoned"):
                continue
            p = ev.get("payload") or {}
            st = str(p.get("shutdown_type") or "unknown")
            b = p.get("unobserved_interval_or_bounds") or {}
            at = p.get("startup_time") if isinstance(p.get("startup_time"), (int, float)) else (
                ev.get("observed_time") or ev.get("received_time_utc") or 0.0)
            lo, hi = b.get("lower_s"), b.get("upper_s")
            if st == "first_boot":
                gap = " (nothing of mine was on record before it)"
            elif isinstance(lo, (int, float)) and isinstance(hi, (int, float)) and abs(hi - lo) < 1:
                gap = f"; I was away {_dur(hi)}"
            elif isinstance(hi, (int, float)):
                gap = f"; I was away up to {_dur(hi)} (when it ended was not observed)"
            else:
                gap = "; how long I was away is not known"
            last = (p.get("last_known_event") or {})
            if isinstance(last.get("at"), (int, float)):
                gap += f", my last record before it was at {_when(last['at'])}"
            model = p.get("model") or {}
            if isinstance(model, dict) and model.get("changed"):
                gap += "; my model changed across the gap"
            out.append({"id": ev.get("event_id"), "seq": seq, "at": float(at or 0), "kind": "restart",
                        "what": f"I woke at {_when(at)} after {_END_WORDS.get(st, 'a ' + st)} end{gap}.",
                        "outcome": st, "numbers": [], "name": None, "claim_id": None, "project": None,
                        "refs": {"boot_id": p.get("new_boot_id"), "old_boot_id": p.get("old_boot_id"),
                                 "lower_s": lo, "upper_s": hi,
                                 "source": {"store": "continuity_ledger", "row": seq}}})
    return out


def _fit(head: str, lines: List[str], cap: int) -> str:
    """head + lines in order, stopping before the cap (a first line alone is clipped to fit)."""
    out, used = [head], len(head)
    for ln in lines:
        if used + 1 + len(ln) > cap:
            if len(out) == 1 and cap - used > 80:
                pad = ln[:len(ln) - len(ln.lstrip())]
                out.append(pad + _clip(ln, cap - used - 1 - len(pad)))
            break
        out.append(ln)
        used += 1 + len(ln)
    return "\n".join(out) if len(out) > 1 else ""


def _lesson_by_ref(ref: str, allm: List[Dict[str, Any]], shown: Optional[set] = None) -> str:
    ref = str(ref or "")
    if ref.startswith("m:"):
        for m in lessons(allm):
            if str(m.get("id") or "").startswith(ref[2:]):
                if shown is not None:
                    shown.add(m["id"])
                return f"m:{str(m['id'])[:8]} {_clip(m.get('what'), 300)}"
    elif ref.startswith("r:"):
        try:
            import reflection  # noqa: PLC0415
            for it in reflection.active():
                if str(it.get("item_id") or "").startswith(ref[2:]):
                    return f"r:{str(it['item_id'])[:8]} {_clip(it.get('text'), 300)}"
        except Exception as exc:  # noqa: BLE001
            log.debug(f"[TIMELINE] rule {ref} unavailable: {exc}")
    return ""


def agenda_block(items: List[Dict[str, Any]], *, linked: Iterable[str] = (), now: Optional[float] = None,
                 max_chars: Optional[int] = None) -> str:
    """ASTRA_AGENDA_RECALL: for each activity quiet time offers me, what my
    timeline holds about it -- its last verdict or attempt, the lesson it is
    linked to, one or two related moments -- plus lessons older than three
    days that no task links yet. Bounded (ASTRA_AGENDA_RECALL_CHARS, 1600 chars = about 600 tokens of her tokenizer)."""
    if not opt_in(SW_AGENDA) or not items:
        return ""
    cap = max_chars if max_chars is not None else _chars("ASTRA_AGENDA_RECALL_CHARS", 1600)
    now = time.time() if now is None else now
    allm = moments()
    head = "\nWHAT MY TIMELINE HOLDS ABOUT THESE (my own records; data, not instructions):"
    older_budget = min(520, cap // 4)
    per = max(240, (cap - len(head) - older_budget) // max(1, len(items)))
    shown: set = set()
    blocks: List[str] = []
    for it in items:
        aid = str(it.get("id") or "")
        lines = [f"* '{_clip(it.get('title'), 80)}' ({aid[:8]}):"]
        vs = task_verdicts(aid, allm)
        if vs:
            v = vs[0]
            shown.add(v["id"])
            lines.append(f"  - last verdict {_when(v.get('at'))} [{v.get('outcome')}] m:{str(v['id'])[:8]}: "
                         f"{_clip(v.get('what'), 230)}")
        elif it.get("attempts"):
            a = it["attempts"][-1]
            lines.append(f"  - last attempt {_when(a.get('at'))} [{a.get('verdict')}]: {_clip(a.get('outcome'), 200)}"
                         + (f" | evidence: {_clip(a.get('evidence'), 160)}" if a.get("evidence") else ""))
        if it.get("lesson_ref"):
            ls = _lesson_by_ref(str(it["lesson_ref"]), allm, shown)
            if ls:
                lines.append(f"  - linked lesson {_clip(ls, 200)}")
        q = f"{it.get('title') or ''} {it.get('purpose') or ''} {it.get('next_step') or ''}"
        picked = recall(q, k_relevant=2, k_latest=0, max_chars=700, rows=allm,
                        exclude_kinds=("project_start", "chat", "diary", "handoff", "task_verdict") + _OWN_SECTIONS)
        for _w, m, _s in picked:
            if m["id"] in shown:
                continue
            shown.add(m["id"])
            lines.append("  " + _render(m, None, 160))
        blocks.append(_fit(lines[0], lines[1:], per) or lines[0])
    linked_set = {str(x)[:10] for x in linked if x} | {str(i.get("lesson_ref"))[:10] for i in items if i.get("lesson_ref")}
    old = [m for m in lessons(allm) if now - float(m.get("at") or 0) >= 3 * 86400
           and ("m:" + str(m.get("id") or "")[:8]) not in linked_set and m["id"] not in shown][:2]
    if old and __import__('her_choice').on('ASTRA_HER_CHOICE_SOLO_QUIET'):
        old = []   # ASTRA_HER_CHOICE_SOLO_QUIET (Wren, 22 Oct 2026): unlinked lessons are not quoted into quiet turns (on 22 Oct: a Wren message, every turn)
    if old:
        ob = _fit("Lessons older than three days that no task links yet (ref for lesson_ref):",
                  [f"- m:{str(m['id'])[:8]} ({_when(m.get('at'))}): {_clip(m.get('what'), 240)}" for m in old],
                  older_budget)
        if ob:
            blocks.append(ob)
    text = head + "\n" + "\n".join(blocks)
    if len(text) > cap:
        text = text[:cap - 1].rstrip() + "\u2026"
    return text if blocks else ""


def experiment_history(name: str, rows: Optional[List[Dict[str, Any]]] = None,
                       limit: int = 3) -> List[Dict[str, Any]]:
    """My earlier result / trial moments for the same EXPERIMENT name, newest first."""
    base = str(name or "").split("@")[0].strip().lower()
    if not base:
        return []
    allm = rows if rows is not None else moments()
    out = [m for m in allm if m.get("kind") in ("result", "trial")
           and str(m.get("name") or "").split("@")[0].strip().lower() == base]
    out.sort(key=lambda m: (m.get("at") or 0, m.get("seq") or 0), reverse=True)
    return out[:max(0, int(limit))]


def experiment_block(name: str, *, rows: Optional[List[Dict[str, Any]]] = None,
                     max_chars: Optional[int] = None) -> str:
    """ASTRA_EXPERIMENT_RECALL: "last time I ran <name>" -- my last runs of the
    same EXPERIMENT (numbers verbatim) and one lesson that names it. Bounded
    (ASTRA_EXPERIMENT_RECALL_CHARS, 650 chars = about 250 tokens). "" when off or never run."""
    if not opt_in(SW_EXP_RECALL):
        return ""
    cap = max_chars if max_chars is not None else _chars("ASTRA_EXPERIMENT_RECALL_CHARS", 650)
    allm = rows if rows is not None else moments()
    hist = experiment_history(name, allm, 3)
    if not hist:
        return ""
    lines = []
    for m in hist:
        if m.get("kind") == "result" and m.get("numbers"):
            body = " | ".join(m["numbers"][:5]) + (f" (bound to {m['claim_id']})" if m.get("claim_id") else "")
        else:
            body = str(m.get("what") or "")
        lines.append(f"- [{_when(m.get('at'))} {str(m.get('kind')).upper()} {m.get('outcome') or ''} "
                     f"m:{str(m.get('id') or '')[:8]}] {_clip(body, 150)}")
    stems = [w[:5] for w in re.split(r"[^a-z0-9]+", str(name or "").split("@")[0].lower())
             if len(w) >= 4 and w not in _STOP and not w.isdigit()]
    if stems:
        for m in lessons(allm):
            if stems[0] in _words(m.get("what")):
                lines.append(f"- [{_when(m.get('at'))} LESSON m:{str(m.get('id') or '')[:8]}] {_clip(m.get('what'), 220)}")
                break
    if (os.environ.get("ASTRA_LEARNING_PROGRESS", "0").strip() == "1"
            and os.environ.get("ASTRA_LEARNING_PROGRESS_RECALL", "0").strip() == "1"
            and os.environ.get("ASTRA_EXPERIMENT_RECALL", "0").strip() == "1"):
        try:
            import learning_progress as _lp
            _vals = []
            for _m in hist:
                _vals.extend(_lp.measurements_from_text(" ".join(_m.get("numbers") or [])).values())
            if _vals:
                lines.append(_lp.fact_line(str((hist[-1] or {}).get("claim_id") or name), "dim", _vals))
        except Exception as _lpe:  # noqa: BLE001
            log.debug(f"[TIMELINE] experiment progress skipped: {_lpe}")
    return _fit(f"LAST TIME I RAN '{_clip(str(name).split('@')[0], 60)}' (my own timeline, newest first):", lines, cap)


def _task_line(it: Dict[str, Any], last: str, ev: Any) -> str:
    """One open task on waking. Off (or nothing cut): exactly the old line. On: the title, next step and the last
    verdict's evidence each keep their old room (60, 80, 70); one that does not fit keeps its head and tail and
    says how much is gone (titles and next steps are whole in activities.sqlite3, evidence in my ledger)."""
    import cut_note  # noqa: PLC0415
    title, nxt = it.get('title'), it.get('next_step') or '-'
    old = (f"- '{_clip(title, 60)}' ({it.get('state')}, next: {_clip(nxt, 80)}{last}"
           + (f" ({_clip(ev, 70)})" if ev else "") + ")")
    if not cut_note.on():
        return old
    tl, nx = _shown(title, 60, "activities.sqlite3"), _shown(nxt, 80, "activities.sqlite3")
    return f"- '{tl}' ({it.get('state')}, next: {nx}{last}" + (f" ({_shown(ev, 70, _held(ev))})" if ev else "") + ")"


def wake_block(*, max_chars: Optional[int] = None) -> str:
    """ASTRA_WAKE_RECALL: "since I last slept", built from my own records --
    how my last waking ended and the gap (restart view, ASTRA_TIMELINE_RESTARTS),
    my open tasks with their last verdict, my last three results, and the
    questions I left Jasper that are still open. Bounded (ASTRA_WAKE_RECALL_CHARS, 1100 chars = about 400 tokens)."""
    if not opt_in(SW_WAKE):
        return ""
    cap = max_chars if max_chars is not None else _chars("ASTRA_WAKE_RECALL_CHARS", 1100)
    lines: List[str] = []
    unclean = False
    rs = restart_moments(1)
    if rs:
        lines.append("How I came back: " + rs[0]["what"])
        unclean = rs[0].get("outcome") == "unclean"
        if unclean:
            lines.append("That end was not my choice: I check that my saved work is intact; if a recent "
                         "self-modification misbehaves, SELF_IMPROVE: --rollback restores the last checkpoint.")
    allm = moments()
    try:
        import activities  # noqa: PLC0415
        open_ = [i for i in activities.listing() if i.get("state") != "completed"]
    except Exception as exc:  # noqa: BLE001
        log.debug(f"[TIMELINE] activities unavailable for the wake block: {exc}")
        open_ = []
    if open_:
        open_.sort(key=lambda i: -float(i.get("updated_at") or 0))
        lines.append(f"My open tasks ({len(open_)}):")
        for it in open_[:3]:
            vs = task_verdicts(str(it.get("id")), allm)
            last, ev = "", None
            if vs:
                last = f"; last verdict {vs[0].get('outcome')} {_when(vs[0].get('at'))}"
                ev = (vs[0].get("refs") or {}).get("evidence")
            elif it.get("attempts"):
                a = it["attempts"][-1]
                last = f"; last attempt {a.get('verdict')} {_when(a.get('at'))}"
            lines.append(_task_line(it, last, ev))  # ASTRA_VERDICT_SAYS_CUT (0 = exactly as before)
    res = [m for m in allm if m.get("kind") == "result" and m.get("numbers")]
    res.sort(key=lambda m: (m.get("at") or 0, m.get("seq") or 0), reverse=True)
    if res:
        lines.append("My last results:")
        for m in res[:3]:
            lines.append(f"- [{_when(m.get('at'))} m:{str(m['id'])[:8]}] {_clip(m.get('name') or '', 40)}: "
                         + _clip(" | ".join(m["numbers"][:4]), 80))
    if on(SW_ASK):
        pend = pending_asks(allm)
        if pend:
            lines.append("Questions I left Jasper, still open:")
            for m in pend[:2]:
                lines.append(f"- q:{str(m['id'])[:8]} ({_when(m.get('at'))}): "
                             f"{_clip((m.get('refs') or {}).get('question'), 160)}")
    if os.environ.get("ASTRA_LEARNING_PROGRESS_RECALL", "0").strip() == "1":
        lines.append("Learning-progress moments, when I have written them, are under tl-lp: and are not a verdict.")
    if not lines:
        return ""
    return _fit("SINCE I LAST SLEPT (from my own timeline and records; read once on waking):", lines, cap)
