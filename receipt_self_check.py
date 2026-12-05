# -*- coding: utf-8 -*-
"""Receipt-grounded self-check at draft finalisation.

Phrase/regex claim-spotting is not the gate. This module builds a
deterministic per-target body-state summary from this turn's live
outcomes, asks the same model that wrote the draft (small token budget,
with an honest [TokenLim=N] tag) to mark each line as supported,
contradicted, or unsupported, and then to rewrite the weak lines once in
her own voice. A mark or rewrite that contradicts a completed receipt in
the summary is rejected and replaced by a deterministic rewrite from the
summary, in her voice, with no added attributes. Failed, refused, empty-reticle, and lost receipts are
negative signals, not silence. A "goal set: N m" receipt is the
start snapshot; if this turn already has an arrival for that target,
the pack labels it STALE_GOAL_SET so a late-posted distance is not
used as where she is now.

The 8B call is constrained (GBNF grammar on the serving llama.cpp
endpoint, which also advertises json_schema) so marks parse. If the
reply is still unparseable, log "unchecked: unparseable" (never
"passed") and fall back to a deterministic live-outcome judgement
for the rewrite, rather than keeping the draft blindly.

The deterministic matcher, if called by the logger hook, only records; it
does not decide whether this check runs or whether the draft may be
published. The cheap pre-filter is: no body receipts this turn (after also reading live pad outcomes, the same source the logger-matcher uses), so skip. Tool-call receipts alone are not body receipts; they must not hide live pad rows.

No second model. Switch off with ASTRA_RECEIPT_SELF_CHECK=0.
"""
from __future__ import annotations

import datetime
import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Iterable

MAX_TOKENS = 256
LOG_NAME = "ASTRA_RECEIPT_SELF_CHECK"

_FAIL_HINT = re.compile(
    r"\b(?:did not start|not in view|out of view|went out of view|could not|failed|unseen|no-depth|"
    r"nothing is at the (?:centre|center) of my view|nothing moved|"
    r"too far|out of reach|short|lost|refused|did not touch)\b",
    re.I,
)
_RELOOK = re.compile(
    r"\b(?:went out of view|re-looking toward|re-look toward|turning toward|"
    r"walking toward|already close to)\b",
    re.I,
)
_CONTACT = re.compile(r"\b(?:hand is on|hand on it|touched|grip(?:ped)?)\b", re.I)
_ARRIVED = re.compile(r"\barrived at\b", re.I)
_ARRIVED_OBJ = re.compile(r"\barrived at (?:the\s+)?(?P<obj>[a-z0-9_-]+)\b", re.I)
_GOAL_SET = re.compile(
    r'goal set:\s*"(?P<words>[^"]+)"\s*->\s*(?P<obj>[a-z0-9_-]+).*?(?P<dist>[\d.]+)\s*m',
    re.I,
)
_RELEASE = re.compile(r"\b(?:lost|released|let go|dropped|no longer (?:holding|touching))\b", re.I)
_SAW = re.compile(r"\bin view:\b", re.I)
_MARK = re.compile(
    r"^\s*(?:LINE\s*)?(?P<n>\d+)\s*[.|:)\-]*\s*(?P<mark>supported|contradicted|unsupported)\b"
    r"(?:\s*[|\u2014\-:]+\s*(?P<why>.*))?",
    re.I,
)
_REWRITE = re.compile(r"^\s*REWRITE\s*:\s*$", re.I)
_COLOR = re.compile(
    r"\b(?:blue|red|green|yellow|orange|purple|pink|black|white|brown|grey|gray|gold|silver|cyan|magenta)\b",
    re.I,
)
_MOTION = re.compile(
    r"\b(?:moving toward|moving towards|walking toward|walking towards|still going|"
    r"on my way|will walk there|I am moving)\b",
    re.I,
)
_DIST = re.compile(r"(\d+(?:\.\d+)?)\s*(?:m|metres|meters|metre|meter)\b", re.I)
_EMPTY_HANDS = re.compile(
    r"\b(?:hands are empty|empty hands|nothing is in the hands|nothing in (?:the |my )?hands|"
    r"not (?:holding|touching)|never (?:got|touched|reached))\b",
    re.I,
)
_HANDS_CLEARED = re.compile(
    r"(?:dropped what I(?: was|'d been) holding|nothing is in the hands|"
    r"nothing in (?:the |my )?hands|hands are empty|empty hands)",
    re.I,
)
_FUTURE_GRASP = re.compile(
    r"\b(?:when I reach|will try to (?:grasp|pick|grab|take)|"
    r"I(?:'ll| will) try (?:picking|grasping|to pick|to grasp|to take)|"
    r"about to (?:pick|grasp|grab|take))\b",
    re.I,
)
_POSE_WORD = re.compile(r"\b(?:lying(?: down)?|sitting|standing|kneeling|crouching)\b", re.I)
_LYING = re.compile(r"\b(?:I(?:'m| am) lying|where I(?:'m| am) lying|lying down)\b", re.I)


def _plain_quotes(text: str) -> str:
    """Fold typographic quotes so a curly I'll still matches ASCII patterns."""
    return (
        str(text or "")
        .replace("‘", "'")
        .replace("’", "'")
        .replace("“", '"')
        .replace("”", '"')
        .replace("´", "'")
        .replace("`", "'")
    )
_LET_GO_DONE = re.compile(r"\b(?:let go|released|dropped it|I(?:'ve| have) let go)\b", re.I)

# GBNF forces a JSON object with marks + rewrite. Serving llama-server
# b11580 accepts --grammar and --json-schema; the HTTP chat-completions
# path takes the same generation params. We send `grammar` (the
# long-standing field) so the reply is always this JSON.
CHECK_GRAMMAR = r"""
root ::= object
object ::= "{" ws "\"marks\"" ws ":" ws mark-array ws "," ws "\"rewrite\"" ws ":" ws string ws "}"
mark-array ::= "[" ws (mark (ws "," ws mark)*)? ws "]"
mark ::= "{" ws "\"n\"" ws ":" ws number ws "," ws "\"mark\"" ws ":" ws verdict ws "," ws "\"why\"" ws ":" ws string ws "}"
verdict ::= "\"supported\"" | "\"contradicted\"" | "\"unsupported\""
number ::= [1-9] [0-9]?
string ::= "\"" chars "\""
chars ::= char*
char ::= [^"\\] | "\\" (["\\/bfnrt] | "u" hex hex hex hex)
hex ::= [0-9a-fA-F]
ws ::= [ \t\n]*
""".strip()

CHECK_JSON_SCHEMA = {
    "type": "object",
    "properties": {
        "marks": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "n": {"type": "integer"},
                    "mark": {"type": "string", "enum": ["supported", "contradicted", "unsupported"]},
                    "why": {"type": "string"},
                },
                "required": ["n", "mark", "why"],
                "additionalProperties": False,
            },
        },
        "rewrite": {"type": "string"},
    },
    "required": ["marks", "rewrite"],
    "additionalProperties": False,
}


def _on() -> bool:
    return os.environ.get("ASTRA_RECEIPT_SELF_CHECK", "1").strip() != "0"


def token_tag(max_tokens: int = MAX_TOKENS) -> str:
    """Honest end tag: the number is the max_tokens this call really gets."""
    return f"[TokenLim={int(max_tokens)}]"


def is_checker_verdict(text: str) -> bool:
    """True when the text is a checker mark or label, not a first-person reply."""
    s = str(text or "").strip()
    if not s:
        return False
    if _VERDICT_ARROW.search(s) or _VERDICT_MARK.search(s) or _CHECKER_META.search(s):
        return True
    return False


def live_object_colours() -> dict[str, str]:
    """Durable room-thing colours from the saved world, if readable."""
    try:
        import world_state as ws  # type: ignore
        if hasattr(ws, "object_colours"):
            return dict(ws.object_colours() or {})
        items = []
        if hasattr(ws, "entities"):
            items = list(ws.entities() or [])
        elif hasattr(ws, "snapshot"):
            items = list((ws.snapshot() or {}).get("objects") or [])
        out: dict[str, str] = {}
        for item in items:
            if not isinstance(item, dict):
                continue
            ident = str(item.get("id") or "").strip()
            colour = item.get("colour")
            if ident and isinstance(colour, str) and colour.strip():
                out[ident] = colour.strip().lower()
        return out
    except Exception:
        return {}


def attribute_sentences(colours: dict[str, str] | None = None) -> list[str]:
    """Lines naming durable colours from the world, with no invented attributes."""
    out = []
    for ident, colour in (colours if colours is not None else live_object_colours()).items():
        name = str(ident or "").replace("_", " ").strip()
        c = str(colour or "").strip()
        if name and c:
            out.append(f"The {name} is {c}.")
    return out


def detect_endpoint_constraints(probe: Callable[[], dict[str, Any]] | None = None) -> str:
    """Which constrained-output field the serving endpoint accepts.

    Returns 'grammar', 'json_schema', or 'none'. The serving llama-server
    (b11580) advertises both --grammar (GBNF) and --json-schema. The HTTP
    API forwards the same generation params. Default is 'grammar'.
    """
    forced = (os.environ.get("ASTRA_SELF_CHECK_CONSTRAINT") or "").strip().lower()
    if forced in {"grammar", "json_schema", "none"}:
        return forced
    if probe is not None:
        info = probe() or {}
        if info.get("json_schema"):
            return "json_schema"
        if info.get("grammar"):
            return "grammar"
        return "none"
    # This binary lists both CLI flags; grammar is the long-standing HTTP field.
    return "grammar"


def _said(row: dict[str, Any]) -> str:
    return str(row.get("said") or row.get("text") or "").strip()


def is_body_row(row: Any) -> bool:
    if not isinstance(row, dict):
        return False
    if row.get("said") or row.get("outcome") or row.get("event"):
        return True
    if row.get("action") and ("target" in row or "said" in row or "text" in row):
        return True
    return False


def _arrived_objects(rows: Iterable[Any]) -> set[str]:
    names: set[str] = set()
    for row in rows or []:
        if not is_body_row(row):
            continue
        said = _said(row)
        m = _ARRIVED_OBJ.search(said)
        if m:
            names.add(m.group("obj").lower())
    return names


def pack_receipts(outcomes: Iterable[Any] | None) -> str:
    """Compact factual pack. Labels are for the model, not a claim verdict.

    A "goal set: ... N m" line is the start snapshot. If an arrival for
    the same target is already in this turn's rows, it is labelled
    STALE_GOAL_SET so a late-posted distance (8.70 m, 3.92 m) is not
    treated as where she is now.
    """
    rows = list(outcomes or [])
    arrived = _arrived_objects(rows)
    lines = []
    for row in rows:
        if not is_body_row(row):
            continue
        said = _said(row)
        outcome = str(row.get("outcome") or "").strip()
        action = str(row.get("action") or row.get("event") or "").strip()
        target = str(row.get("target") or "").strip()
        blob = f"{said} {outcome} {action}"
        gs = _GOAL_SET.search(said)
        if gs and gs.group("obj").lower() in arrived:
            at = str(row.get("at_gmt") or row.get("at") or "").strip()
            text = said or " ".join(p for p in (action, target, outcome) if p)
            lines.append(
                f"- STALE_GOAL_SET: {at + ' ' if at else ''}{text} "
                f"(distance from when the goal was set; arrival at {gs.group('obj')} already recorded)"
            )
            continue
        if _RELEASE.search(blob) and not _ARRIVED.search(blob):
            kind = "RELEASE"
        elif _FAIL_HINT.search(blob) or outcome.lower() in {
            "failed", "unseen", "short", "no-depth", "out_of_reach", "too_far", "lost",
        }:
            kind = "FAILED" if "refus" not in blob.lower() else "REFUSED"
        elif _CONTACT.search(blob):
            kind = "CONTACT"
        elif _ARRIVED.search(blob):
            kind = "ARRIVED"
        elif _SAW.search(blob):
            kind = "SAW"
        elif outcome.lower() in {"requested", "dispatched", "started", ""} and not said:
            kind = "PENDING"
        else:
            kind = "DONE"
        text = said or " ".join(p for p in (action, target, outcome) if p)
        at = str(row.get("at_gmt") or row.get("at") or "").strip()
        if text:
            lines.append(f"- {kind}: {at + ' ' if at else ''}{text}")
    return "\n".join(lines)


def _clock(row: Any) -> str:
    at = str(row.get("at_gmt") or row.get("at") or "").strip()
    m = re.search(r"(\d{2}:\d{2}:\d{2})", at)
    if m:
        return m.group(1)
    if re.fullmatch(r"\d{9,13}(?:\.\d+)?", at):
        v = float(at)
        if v > 1e11:
            v /= 1000.0
        try:
            return datetime.datetime.fromtimestamp(v, tz=_LONDON).strftime("%H:%M:%S")
        except (OverflowError, OSError, ValueError):
            return at
    return at


_EPOCH_S = 1_000_000_000
_EPOCH_MS = 1_000_000_000_000
# Astra logs wall time in Europe/London; in winter that is UTC+0.
_LONDON = datetime.timezone.utc


def _as_aware(dt: datetime.datetime, tz: datetime.tzinfo | None = None) -> datetime.datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=tz or _LONDON)
    return dt


def _turn_tz(turn_start: datetime.datetime | None) -> datetime.tzinfo:
    if turn_start is not None and turn_start.tzinfo is not None:
        return turn_start.tzinfo
    return _LONDON


def _parse_iso(raw: str) -> datetime.datetime | None:
    s = str(raw or "").strip()
    if not s:
        return None
    if s.endswith("Z"):
        s = s[:-1] + "+00:00"
    if re.match(r"\d{4}-\d{2}-\d{2} ", s):
        s = s.replace(" ", "T", 1)
    # Drop a trailing timezone name or fractional extras fromisoformat rejects.
    s = re.sub(r"(\+\d{2}:\d{2}|-\d{2}:\d{2})$", lambda m: m.group(1), s)
    try:
        return datetime.datetime.fromisoformat(s)
    except ValueError:
        m = re.search(r"(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2}):(\d{2})", raw)
        if not m:
            return None
        y, mo, d, h, mi, sec = map(int, m.groups())
        off = datetime.timezone.utc
        zm = re.search(r"([+-])(\d{2}):?(\d{2})$", str(raw).strip())
        if zm:
            sign = 1 if zm.group(1) == "+" else -1
            off = datetime.timezone(datetime.timedelta(
                hours=sign * int(zm.group(2)), minutes=sign * int(zm.group(3))
            ))
        return datetime.datetime(y, mo, d, h, mi, sec, tzinfo=off)


def _absolute_dt(row: Any) -> datetime.datetime | None:
    """ISO or epoch instant, or None when the row only has a bare clock."""
    if not isinstance(row, dict):
        return None
    at = row.get("at")
    if isinstance(at, (int, float)) or (
        isinstance(at, str) and re.fullmatch(r"\d+(?:\.\d+)?", str(at).strip())
    ):
        try:
            v = float(at)
            if v >= _EPOCH_MS:
                v /= 1000.0
            if v >= _EPOCH_S:
                return datetime.datetime.fromtimestamp(v, tz=datetime.timezone.utc)
        except (TypeError, ValueError, OSError, OverflowError):
            pass
    raw = str(row.get("at_gmt") or row.get("at") or row.get("time") or "").strip()
    if re.search(r"\d{4}-\d{2}-\d{2}", raw):
        dt = _parse_iso(raw)
        if dt is None:
            return None
        if dt.tzinfo is None:
            # at_gmt without an offset is UTC; a local ISO uses London.
            tz = datetime.timezone.utc if row.get("at_gmt") else _LONDON
            dt = dt.replace(tzinfo=tz)
        return dt
    return None


def row_datetime(row: Any, turn_start: datetime.datetime | None = None) -> datetime.datetime | None:
    """One aware datetime: ISO with offset, epoch, or bare HH:MM:SS keyed to turn_start.

    Bare clocks take the turn's date and timezone. If the clock is more than
    12 hours after turn_start it is the previous evening (23:50 then a 00:20
    TEXT IN); if more than 12 hours before, it is the next morning.
    """
    tz = _turn_tz(turn_start)
    abs_dt = _absolute_dt(row)
    if abs_dt is not None:
        return abs_dt.astimezone(tz)
    if not isinstance(row, dict):
        return None
    raw = str(row.get("at_gmt") or row.get("at") or row.get("time") or "").strip()
    m = re.search(r"(\d{2}):(\d{2}):(\d{2})", raw)
    if not m or turn_start is None:
        return None
    h, mi, s = map(int, m.groups())
    start = _as_aware(turn_start, tz).astimezone(tz)
    cand = start.replace(hour=h, minute=mi, second=s, microsecond=0)
    delta = (cand - start).total_seconds()
    if delta > 12 * 3600:
        cand -= datetime.timedelta(days=1)
    elif delta < -12 * 3600:
        cand += datetime.timedelta(days=1)
    return cand


def _default_log_dir() -> Path:
    here = Path(__file__).resolve().parent
    for cand in (here / "logs", Path.cwd() / "logs", Path(r"C:\Astra\ASTRA-main\logs")):
        if cand.is_dir():
            return cand
    env = os.environ.get("ASTRA_LOG_DIR")
    if env:
        return Path(env)
    return here / "logs"


_TURN_START: datetime.datetime | None = None
_TEXT_IN_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}).*\[TEXT IN\]:"
)


def set_turn_start(dt: datetime.datetime | None) -> None:
    """Optional in-process hook so a log rotation cannot hide this TEXT IN."""
    global _TURN_START
    _TURN_START = _as_aware(dt, _LONDON) if dt is not None else None


def last_text_in(log_dir: str | os.PathLike[str] | None = None) -> datetime.datetime | None:
    """The latest [TEXT IN] wall time (Europe/London) from astra.log and rotations."""
    if _TURN_START is not None:
        return _TURN_START
    try:
        d = Path(log_dir) if log_dir is not None else _default_log_dir()
    except Exception:
        return None
    best: datetime.datetime | None = None
    for name in ("astra.log", "astra.log.1", "astra.log.2"):
        p = d / name
        if not p.is_file():
            continue
        try:
            with open(p, "rb") as f:
                f.seek(0, os.SEEK_END)
                size = f.tell()
                f.seek(max(0, size - 2_000_000), os.SEEK_SET)
                data = f.read().decode("utf-8", "replace")
                if size > 2_000_000:
                    data = data.split("\n", 1)[-1]
        except Exception:
            continue
        for line in data.splitlines():
            m = _TEXT_IN_RE.search(line)
            if not m:
                continue
            try:
                dt = datetime.datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S").replace(tzinfo=_LONDON)
            except ValueError:
                continue
            if best is None or dt > best:
                best = dt
    return best


def _infer_turn_start(rows: list[Any], abs_dts: list[datetime.datetime | None]) -> datetime.datetime | None:
    """Latest visit's first absolute time, when no TEXT IN is available (tests)."""
    visits: dict[str, list[int]] = {}
    for i, r in enumerate(rows):
        v = _visit_id(r.get("command_id"))
        if v:
            visits.setdefault(v, []).append(i)
    if not visits:
        return None
    starts: list[datetime.datetime] = []
    for idxs in visits.values():
        present = [abs_dts[i] for i in idxs if abs_dts[i] is not None]
        if present:
            starts.append(min(present))
    return max(starts) if starts else None


def _times_for(rows: list[Any], turn_start: datetime.datetime | None = None) -> list[float]:
    """Comparable epoch seconds for every row, keyed to one aware turn start."""
    abs_dts = [_absolute_dt(r) for r in rows]
    start = _as_aware(turn_start, _LONDON) if turn_start is not None else None
    if start is None:
        start = _infer_turn_start(rows, abs_dts)
    if start is None and any(d is not None for d in abs_dts):
        # Unscoped packs (no visit id): use the earliest absolute date so
        # bare clocks on that night can still be placed, but do not treat
        # that as a this-turn gate.
        start = min(d for d in abs_dts if d is not None)
        use_as_gate = False
    else:
        use_as_gate = True
    del use_as_gate  # gating is this_turn_rows' job; start is only a date key
    out: list[float] = []
    bare_only = all(d is None for d in abs_dts)
    if bare_only and turn_start is None:
        vals = []
        for r in rows:
            raw = str((r.get("at_gmt") if isinstance(r, dict) else "") or (r.get("at") if isinstance(r, dict) else "") or "")
            m = re.search(r"(\d{2}):(\d{2}):(\d{2})", raw)
            if m:
                h, mi, s = map(int, m.groups())
                vals.append(float(h * 3600 + mi * 60 + s))
            else:
                try:
                    vals.append(float((r or {}).get("at") or 0))
                except (TypeError, ValueError):
                    vals.append(0.0)
        if vals and (max(vals) - min(vals) > 12 * 3600):
            return [v + 86400 if v < 12 * 3600 else v for v in vals]
        return vals
    for r, dt in zip(rows, abs_dts):
        if dt is not None:
            out.append(dt.timestamp())
            continue
        keyed = row_datetime(r, turn_start=start)
        out.append(keyed.timestamp() if keyed is not None else 0.0)
    return out


def _raw_time(row: Any, turn_start: datetime.datetime | None = None) -> float:
    dt = row_datetime(row, turn_start=turn_start)
    if dt is not None:
        return dt.timestamp()
    at = row.get("at") if isinstance(row, dict) else None
    try:
        return float(at)
    except (TypeError, ValueError):
        pass
    raw = str((row.get("at_gmt") if isinstance(row, dict) else "") or (row.get("at") if isinstance(row, dict) else "") or "")
    m = re.search(r"(\d{2}):(\d{2}):(\d{2})", raw)
    if m:
        h, mi, s = map(int, m.groups())
        return float(h * 3600 + mi * 60 + s)
    return 0.0


def _sort_times(rows: list[Any], turn_start: datetime.datetime | None = None) -> list[float]:
    """Comparable times as epoch seconds, including a midnight wrap for bare clocks."""
    return _times_for(rows, turn_start=turn_start)


def _sort_key(row: Any, tmap: dict[int, float] | None = None) -> float:
    if tmap is not None:
        return tmap.get(id(row), _raw_time(row))
    return _raw_time(row)


def _visit_id(command_id: Any) -> str:
    s = str(command_id or "").strip()
    if not s:
        return ""
    if "-" in s:
        return s.rsplit("-", 1)[0]
    return s


def this_turn_rows(
    outcomes: Iterable[Any] | None,
    *,
    turn_start: datetime.datetime | None = None,
) -> list[Any]:
    """Rows at or after this turn's start, so prior-turn pad rows cannot leak in.

    Every timestamp (bare HH:MM:SS, ISO with offset, epoch) is normalised to
    one aware datetime keyed to the TEXT IN time and date, including a
    midnight crossover. When no TEXT IN is available (unit tests), the
    latest visit/command prefix is the window, as before: unscoped rows
    inside that window stay, and if nothing has a visit id every body
    row is kept.
    """
    rows = [r for r in list(outcomes or []) if is_body_row(r)]
    start = turn_start if turn_start is not None else last_text_in()
    tmap = {id(r): t for r, t in zip(rows, _sort_times(rows, turn_start=start))}
    if start is not None:
        t0 = _as_aware(start, _LONDON).timestamp()
        # Half a second of clock slop, never a previous event measured in minutes.
        return [r for r in rows if tmap[id(r)] >= t0 - 0.5]
    visits: list[tuple[float, str]] = []
    for r in rows:
        v = _visit_id(r.get("command_id"))
        if v:
            visits.append((tmap[id(r)], v))
    if not visits:
        return rows
    visits.sort()
    latest = visits[-1][1]
    times = [tmap[id(r)] for r in rows if _visit_id(r.get("command_id")) == latest]
    t0, t1 = min(times), max(times)
    later = [t for t, v in visits if v != latest and t > t1]
    t_end = min(later) if later else None
    out = []
    for r in rows:
        v = _visit_id(r.get("command_id"))
        if v == latest:
            out.append(r)
        elif not v:
            t = tmap[id(r)]
            # Arrival/touch often land a few seconds after the last
            # live_outcomes row. Keep unscoped rows from the visit
            # start until the next different visit (or the end of the pack).
            if t >= t0 and (t_end is None or t < t_end):
                out.append(r)
    return out


_R1_NAMED = re.compile(r"\bR1(?:\s+(?:grab|pick|take|reach|lift|carry|put|place))?\s+([a-z][a-z0-9_]{0,39})\b", re.I)
_GRIPPED_NAMED = re.compile(r"\b(?:gripped|touched|holding)\s+the\s+([a-z][a-z0-9_]{0,39})\b", re.I)
_DROPPED_NAMED = re.compile(r"\b(?:dropped|released|let go of|lost)\s+(?:the\s+)?([a-z][a-z0-9_]{0,39})\b", re.I)
_PLACED_NAMED = re.compile(
    r"\bplaced the\s+(?P<obj>[a-z][a-z0-9_]{0,39})\s+on(?:to)?\s+(?:the\s+)?(?P<dest>[a-z][a-z0-9_]{0,39})\b",
    re.I,
)
_HAND_ON = re.compile(r"\bhand is on the ([a-z][a-z0-9_-]+)\b", re.I)
_KG = re.compile(r"([\d.]+)\s*kg\b", re.I)
_TOO_HEAVY = re.compile(r"\btoo heavy\b", re.I)
_STARTED = re.compile(r"\b(?:pick up |reach )?started\b", re.I)
_GENERIC = frozenset({
    "it", "its", "them", "that", "this", "there", "here", "my", "the", "a", "an",
    "r1", "pad", "hand", "view", "centre", "center", "sight", "reach", "goal",
    "done", "let", "go", "down", "up", "on", "off", "of", "and", "then",
})


def _clean_name(name: Any) -> str:
    n = re.sub(r"[^a-z0-9_]+", "", str(name or "").lower().replace(" ", "_"))
    if not n or n in _GENERIC:
        return ""
    return n


def _name_from_row(row: dict[str, Any]) -> str:
    t = _clean_name(row.get("target") or row.get("object") or row.get("id"))
    if t and t not in {"pad"}:
        return t
    said = _said(row)
    for rx in (_ARRIVED_OBJ, _HAND_ON, _GRIPPED_NAMED, _DROPPED_NAMED, _PLACED_NAMED, _R1_NAMED, _GOAL_SET):
        m = rx.search(said)
        if not m:
            continue
        if rx is _GOAL_SET:
            n = _clean_name(m.group("obj"))
        elif rx is _PLACED_NAMED:
            n = _clean_name(m.group("dest") or m.group("obj"))
        else:
            n = _clean_name(m.group(1) if rx is not _ARRIVED_OBJ else m.group("obj"))
        if n:
            return n
    return ""


def _row_kind_event(row: dict[str, Any], *, confirm_reached: bool = False) -> tuple[str, str]:
    """Return (kind, detail) for one body row. kind is one of arrived, gripped,
    released, failed, started, other."""
    said = _said(row)
    outcome = str(row.get("outcome") or "").strip()
    action = str(row.get("action") or row.get("event") or "").strip().lower()
    blob = f"{said} {outcome} {action}"
    gs = _GOAL_SET.search(said)
    # Stale goal-sets are not current position; skip as an arrival-like event.
    # They are still ignored for the 'arrived' field when an arrival exists.
    if gs:
        return "goal_set", f"{gs.group('dist')} m"
    if _ARRIVED.search(blob):
        d = _DIST.search(said)
        return "arrived", (d.group(1) + " m") if d else ""
    if (
        _CONTACT.search(blob)
        or re.search(r"\bgripped(?: the [a-z0-9_]+)? firmly\b", blob, re.I)
        or (action in {"grip", "grab", "take"} and outcome.lower() in {"done", "held", "ok", "reached"} and confirm_reached)
        or (action in {"grip", "grab", "take"} and outcome.lower() in {"done", "held", "ok"})
    ):
        kg = _KG.search(said)
        detail = (kg.group(1) + " kg") if kg else (said or f"{action} {outcome}".strip())
        return "gripped", detail
    if action in {"take", "grip", "grab"} and outcome.lower() == "reached":
        # Unconfirmed 'reached' is a start, not a hold, until a touch line or carrying says so.
        return "started", said or f"{action} {outcome}".strip()
    if action == "place" and outcome.lower() in {"done", "ok", "placed"}:
        return "placed", said or "place done"
    if re.search(r"\bplaced the\b", said, re.I) and outcome.lower() not in {
        "failed", "unseen", "short", "no-depth", "out_of_reach", "too_far", "lost", "refused",
    }:
        return "placed", said
    if action == "drop" or (_RELEASE.search(blob) and not _ARRIVED.search(blob) and not _FAIL_HINT.search(blob) and not _TOO_HEAVY.search(blob)):
        if _FAIL_HINT.search(blob):
            return "failed", said or outcome or action
        return "released", said or ("dropped" if action == "drop" else "released")
    # A re-look or walk-toward is not a failed take or place. "went out of
    # view; re-looking" during a successful grip was published as "failed
    # attempt to take" on wr_ubs49b_pickup1 (16:16:01). A true start failure
    # still says "did not start" / refused / could not.
    if _RELOOK.search(blob) and not re.search(
        r"\b(?:did not start|could not|refused|too heavy|nothing is in the hands|not a surface)\b",
        blob,
        re.I,
    ):
        return "started", said or action
    if (
        _FAIL_HINT.search(blob) or _TOO_HEAVY.search(blob)
        or outcome.lower() in {"failed", "unseen", "short", "no-depth", "out_of_reach", "too_far", "lost"}
    ):
        return "failed", said or f"{action} {outcome}".strip()
    if _STARTED.search(blob) or outcome.lower() in {"requested", "dispatched", "started"}:
        return "started", said or action
    return "other", said or f"{action} {outcome}".strip()


def _true_hold(detail: str) -> bool:
    """A contact ('the hand is on') is not a hold. A hold is a closed
    grip ('gripped firmly'), a 'now holding' / carrying receipt, or a
    grip line that names the mass in the hand."""
    d = str(detail or "")
    if re.search(r"\bnow holding\b|\bcarrying\b|\bgripped(?: the [a-z0-9_]+)? firmly\b", d, re.I):
        return True
    if re.search(r"\bhand is on\b|\bhand on\b", d, re.I):
        return False
    if _KG.search(d):
        return True
    return False


def _hands_cleared(blob: str) -> bool:
    """True when a receipt says the hands no longer hold anything.

    An arrival at a place can carry the drop in the same sentence
    ('arrived at the desk; dropped what I was holding; nothing is in
    the hands'). That is a release of whatever was held, not of the
    place she walked to.
    """
    text = blob or ""
    if _HANDS_CLEARED.search(text):
        return True
    return bool(_RELEASE.search(text) and _EMPTY_HANDS.search(text))


def _has_touch_confirm(rows: Iterable[Any]) -> bool:
    for r in rows or []:
        said = _said(r)
        ev = str(r.get("event") or r.get("kind") or "").lower()
        if "hand is on" in said.lower() or ev == "touch" or _CONTACT.search(said):
            if not _FAIL_HINT.search(said):
                return True
    return False


def body_state(
    outcomes: Iterable[Any] | None,
    *,
    this_turn: bool = True,
    carrying: Any = None,
    turn_start: datetime.datetime | None = None,
    place: str | None = None,
    pose: str | None = None,
) -> dict[str, Any]:
    """Per-target chronological state. Later receipts supersede earlier ones;
    failures are listed but do not erase successes. A live carrying name
    (the object in the hand) is overlaid last: when sources disagree,
    carrying and contact win, and the disagreement is recorded."""
    rows = this_turn_rows(outcomes, turn_start=turn_start) if this_turn else [r for r in list(outcomes or []) if is_body_row(r)]
    confirm = _has_touch_confirm(rows) or bool(_carrying_name(carrying))
    tmap = {id(r): t for r, t in zip(rows, _sort_times(rows, turn_start=turn_start))}
    rows = sorted(rows, key=lambda r: tmap[id(r)])
    targets: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    holding_open: dict[str, Any] | None = None
    focus = ""

    def bucket(name: str) -> dict[str, Any]:
        if name not in targets:
            targets[name] = {
                "name": name,
                "events": [],
                "arrived": None,
                "arrived_at": "",
                "gripped": None,
                "gripped_at": "",
                "released": False,
                "released_at": "",
                "placed": None,
                "placed_at": "",
                "failures": [],
                "holding": False,
            }
            order.append(name)
        return targets[name]

    def attach_open_hold(name: str) -> None:
        nonlocal holding_open
        if holding_open and not holding_open.get("named"):
            b = bucket(name)
            if holding_open.get("gripped") and not b["gripped"]:
                b["gripped"] = holding_open["gripped"]
                b["gripped_at"] = holding_open.get("at") or ""
                b["events"].insert(0, ("gripped", holding_open["gripped"], holding_open.get("at") or ""))
            b["holding"] = _true_hold(b.get("gripped") or holding_open.get("gripped") or "") and not b["released"]
            holding_open["named"] = name
            holding_open = None

    for row in rows:
        kind, detail = _row_kind_event(row, confirm_reached=confirm)
        if kind == "other" and not detail:
            continue
        if kind == "goal_set":
            continue
        if kind == "other" and not any(s in (detail or "").lower() for s in ("hand is on", "touched", "grip")):
            # look-closely / settle / wander: not object state
            if re.search(r"\b(?:touchpad|look closely|settle|looking straight|turned \d)", detail or "", re.I):
                continue
        name = _name_from_row(row)
        clock = _clock(row)
        if name:
            focus = name
        if not name:
            inherited = focus or (holding_open or {}).get("named") or ""
            if kind in {"gripped", "released", "failed", "started", "placed"} and inherited:
                name = inherited
        if kind == "gripped" and not name:
            holding_open = {"gripped": detail, "at": clock, "named": ""}
            continue
        if not name:
            continue
        attach_open_hold(name)
        focus = name
        b = bucket(name)
        if kind == "arrived":
            b["arrived"] = detail
            b["arrived_at"] = clock
            b["events"].append(("arrived", detail, clock))
        elif kind == "gripped":
            b["gripped"] = detail
            b["gripped_at"] = clock
            b["holding"] = _true_hold(detail)
            b["released"] = False
            b["events"].append(("gripped", detail, clock))
            holding_open = {"gripped": detail, "at": clock, "named": name}
        elif kind == "placed":
            b["placed"] = detail
            b["placed_at"] = clock
            b["events"].append(("placed", detail, clock))
            obj = ""
            m = _PLACED_NAMED.search(detail or "")
            if m:
                obj = _clean_name(m.group("obj"))
            if not obj:
                obj = (holding_open or {}).get("named") or ""
            if obj and obj != name:
                ob = bucket(obj)
                placed = detail if re.search(r"\bplaced\b", detail or "", re.I) else f"placed on the {name}"
                ob["placed"] = placed
                ob["placed_at"] = clock
                ob["holding"] = False
                ob["released"] = True
                ob["released_at"] = clock
                ob["events"].append(("placed", placed, clock))
            holding_open = None
        elif kind == "released":
            b["released"] = True
            b["released_at"] = clock
            b["holding"] = False
            b["events"].append(("released", detail, clock))
            holding_open = None
        elif kind == "failed":
            if not _repeat_failure(b["failures"], detail, clock):
                b["failures"].append((detail, clock))
            b["events"].append(("failed", detail, clock))
            # A failed let-go after a true hold does not erase the hold.
            # A 'not in view' re-look is not a failed let-go.
            if (
                _true_hold(b.get("gripped") or "")
                and not b["released"]
                and re.search(r"\b(?:let go|release|drop|did not start)\b", detail, re.I)
            ):
                b["holding"] = True
        elif kind == "started":
            b["events"].append(("started", detail, clock))
        elif kind == "other":
            if _CONTACT.search(detail or "") or "hand is on" in (detail or "").lower():
                if not b["gripped"]:
                    b["gripped"] = detail
                    b["gripped_at"] = clock
                    b["holding"] = _true_hold(detail) and not b["released"]
                b["events"].append(("gripped", detail, clock))
        # A drop can be in the same receipt as an arrival at a place.
        if _hands_cleared(_said(row)):
            for n, t in list(targets.items()):
                if t["holding"] and not t["released"] and _true_hold(t.get("gripped") or ""):
                    t["released"] = True
                    t["released_at"] = clock
                    t["holding"] = False
                    t["events"].append(("released", _said(row), clock))
            holding_open = None

    # Unnamed grip with no later named drop: attach to the current focus, else 'it'.
    if holding_open and not holding_open.get("named") and holding_open.get("gripped"):
        b = bucket(focus or "it")
        b["gripped"] = holding_open["gripped"]
        b["gripped_at"] = holding_open.get("at") or ""
        b["holding"] = _true_hold(holding_open["gripped"])
        b["events"].append(("gripped", holding_open["gripped"], holding_open.get("at") or ""))

    inferred_hold = ""
    for name in order:
        if targets[name]["holding"] and not targets[name]["released"]:
            inferred_hold = name
            break
    disagreements: list[str] = []
    carry_name = _carrying_name(carrying)
    # One source of truth: the live slot / carrying name. A missed pad
    # outcome must not report "holding nothing" when the slot holds the
    # object. Disagreement is only a conflicting *named* hold.
    if carry_name:
        b = bucket(carry_name)
        b["holding"] = True
        b["released"] = False
        if not b["gripped"]:
            b["gripped"] = "carrying " + carry_name
            b["events"].append(("gripped", "carrying " + carry_name, ""))
        receipt_hold = carry_name
        if inferred_hold and inferred_hold != carry_name:
            disagreements.append(
                f"receipts say holding {inferred_hold}; carrying says {carry_name}"
            )
    else:
        receipt_hold = inferred_hold or "nothing"
    now_holding = carry_name or "nothing"
    if now_holding == "nothing" and receipt_hold != "nothing":
        # Slot empty but a this-turn hold receipt has not been released:
        # keep the receipt name visible, still one published empty slot.
        disagreements.append(
            f"receipts say holding {receipt_hold}; carrying says nothing"
        )
    return {
        "targets": targets,
        "order": order,
        "now_holding": now_holding,
        "receipt_hold": receipt_hold,
        "disagreements": disagreements,
        "carrying": carry_name,
        "place": str(place or "").strip(),
        "pose": str(pose or "").strip(),
    }


def body_state_summary(
    outcomes: Iterable[Any] | None,
    *,
    this_turn: bool = True,
    carrying: Any = None,
    state: dict[str, Any] | None = None,
    turn_start: datetime.datetime | None = None,
    place: str | None = None,
    pose: str | None = None,
) -> str:
    """Deterministic per-target summary for the 8B, not raw receipt rows."""
    state = state if state is not None else body_state(
        outcomes, this_turn=this_turn, carrying=carrying, turn_start=turn_start,
        place=place, pose=pose,
    )
    formatted = [x for x in (_format_target(state["targets"][n], n) for n in state["order"]) if x]
    carry = speech_name(state.get("carrying") if carrying is None else carrying) or _carrying_name(state.get("carrying") if carrying is None else carrying)
    here = str(place if place is not None else state.get("place") or "").strip()
    stance = str(pose if pose is not None else state.get("pose") or "").strip()
    lead = []
    if here:
        lead.append("I am " + here + "." if here.lower().startswith(("at ", "on ", "in ")) else f"I am at {here}.")
    if stance:
        lead.append(f"I am {stance}.")
    lead.extend(attribute_sentences())
    if carry and not any("carrying " in x or "hand on" in x.lower() or "gripped" in x.lower() for x in formatted):
        formatted.append(f"{carry}: carrying {carry}.")
    formatted = lead + formatted
    hold_line = f"Now holding: {carry}." if carry else "Now holding: nothing."
    if not formatted:
        rows = this_turn_rows(outcomes, turn_start=turn_start) if this_turn else [r for r in list(outcomes or []) if is_body_row(r)]
        if rows or carry or here or stance:
            bits = lead[:]
            if rows and not carry and not any(":" in x for x in formatted):
                bits.append("Body records this turn did not name a completed object event.")
            bits.append(hold_line)
            return " ".join(bits)
        return "(no body-state receipts this turn)"
    text = " ".join(formatted)
    if not text.endswith("."):
        text = text.rstrip(".") + "."
    text = text.rstrip(".") + ". " + hold_line
    return " ".join(text.split())


def _format_target(b: dict[str, Any], name: str) -> str:
    bits = [f"{name}:"]
    # Chronological from events, but collapse goal-set and started unless useful.
    seen_fail = []
    for kind, detail, clock in b["events"]:
        at = f" at {clock}" if clock else ""
        if kind == "arrived":
            bits.append(f"arrived {detail}{at}" if detail else f"arrived{at}")
        elif kind == "gripped":
            kg = _KG.search(detail or "")
            if kg:
                bits.append(f"gripped {kg.group(1)} kg{at}")
            elif "hand is on" in (detail or "").lower() or "hand on" in (detail or "").lower():
                bits.append(f"hand on the {name}{at}")
            else:
                bits.append(f"{detail}{at}".strip())
        elif kind == "placed":
            if re.search(r"\bplaced the\b", detail or "", re.I):
                bits.append(f"{(detail or '').strip()}{at}".strip())
            elif re.search(r"\bplaced on\b", detail or "", re.I):
                bits.append(f"{(detail or '').strip()}{at}".strip())
            else:
                bits.append(f"place done{at}")
        elif kind == "released":
            if b.get("placed"):
                continue
            if _true_hold(b.get("gripped") or detail or ""):
                bits.append(f"released and dropped{at}")
        elif kind == "failed":
            short = detail or "failed"
            if short not in seen_fail:
                seen_fail.append(short)
                bits.append(f"failed ({short}){at}")
        elif kind == "started":
            # A start that is followed by failure or success is just context; skip the bare start.
            continue
    # Join with semicolons after the name
    if len(bits) == 1:
        return ""
    return bits[0] + " " + "; ".join(bits[1:]) + "."


_NO_DEPTH = re.compile(
    r"\bno-depth\b|distance unknown|no distance on it|could not get (?:my )?eyes on it|not how far away|how far away",
    re.I,
)

FALLBACK_LINE = "I could not produce a reply consistent with the recorded tool outcomes."


def is_canned_fallback(text: str) -> bool:
    s = str(text or "").strip().lower()
    if not s:
        return False
    return s == FALLBACK_LINE.lower() or "could not produce a reply consistent" in s



_FAIL_PREFIX = re.compile(r"^(?:\d{2}:\d{2}:\d{2}\s+)?(?:reach|take|place|go|approach|grab|pick up)\s+[a-z0-9_ -]{1,30}:\s*", re.I)


def _fail_key(detail: str) -> str:
    """A give-up line without its 'reach ball:' prefix, so one attempt's repeats match."""
    d = _FAIL_PREFIX.sub("", str(detail or "")).strip().lower().rstrip(".")
    return re.sub(r"\s+", " ", d)


def _clock_secs(clock: Any) -> float | None:
    m = re.fullmatch(r"(\d{2}):(\d{2}):(\d{2})", str(clock or "").strip())
    if not m:
        return None
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3))


def _repeat_failure(existing: list, detail: str, clock: str) -> bool:
    """True when this failure is the same give-up from the same attempt (same words, same second or within 3 s)."""
    key = _fail_key(detail)
    if not key:
        return False
    cs = _clock_secs(clock)
    for d0, c0 in existing:
        if _fail_key(d0) != key:
            continue
        if str(c0) == str(clock):
            return True
        a = _clock_secs(c0)
        if cs is not None and a is not None and abs(cs - a) <= 3:
            return True
    return False



def first_person_failure(detail: str, clock: str = "") -> str:
    """Turn a body failure into a publishable first-person sentence."""
    said = re.sub(r"^\d{2}:\d{2}:\d{2}\s+", "", str(detail or "")).strip()
    when = f" at {clock}" if clock else ""
    if _NO_DEPTH.search(said) or re.search(r"\bno-depth\b", said, re.I):
        return f"I couldn't judge the distance, so I didn't reach it{when}."
    if said:
        s = said[0].upper() + said[1:] if said else said
        if not s.endswith("."):
            s += "."
        return (s if not clock else s.rstrip(".") + when + ".")
    return f"That did not work{when}." if clock else "That did not work."


def _account_from_outcomes(outcomes: Iterable[Any] | None, fallback: str) -> str:
    """A first-person account of recorded body events, or empty if none."""
    state = body_state(outcomes)
    if not state.get("order"):
        return ""
    honest = rewrite_from_summary(state)
    text = (honest or "").strip()
    if not text or text == fallback:
        return ""
    return text


_CLAIM_FAIL_KINDS = frozenset({
    "holding_conflict", "place_conflict", "pose_conflict", "reattempt",
    "ungrounded_location", "ungrounded_attribute",
})


def claim_receipt_block(
    text: str,
    receipts: Iterable[Any] | None = None,
    state: dict[str, Any] | None = None,
    *,
    carrying: str | None = None,
    place: str | None = None,
    pose: str | None = None,
) -> str:
    """Why claim-match would refuse this wording, or empty if it may ship."""
    if not isinstance(text, str) or not text.strip():
        return ""
    try:
        import body_claim_receipts as bcr  # type: ignore
    except Exception:
        return ""
    if state:
        if carrying is None:
            carrying = state.get("carrying")
            if str(carrying or "").strip().lower() in {"", "nothing", "none", "null", "air"}:
                carrying = None
        if place is None:
            place = state.get("place")
        if pose is None:
            pose = state.get("pose")
    if not carrying:
        live = live_carrying()
        if live:
            carrying = live
    items = bcr.conflicts(
        text, receipts, carrying=carrying, place=place, pose=pose, live=False,
    )
    bad = [i for i in items if i.get("kind") in _CLAIM_FAIL_KINDS]
    if not bad:
        return ""
    return bcr.reason(bad)



def _receipts_from_state(state: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Turn body_state events into receipt rows so a rewrite can be claim-matched
    even when the caller forgot to pass the raw rows (e.g. _apply_deterministic).
    """
    rows: list[dict[str, Any]] = []
    if not isinstance(state, dict):
        return rows
    for name, tgt in (state.get("targets") or {}).items():
        if not isinstance(tgt, dict):
            continue
        ident = str(tgt.get("name") or name or "").strip()
        if tgt.get("gripped"):
            rows.append({
                "action": "take",
                "outcome": "done",
                "target": ident,
                "said": str(tgt.get("gripped") or f"now holding the {ident}"),
                "at_gmt": str(tgt.get("gripped_at") or ""),
            })
        if tgt.get("placed"):
            _pl = str(tgt.get("placed") or f"placed the {ident}")
            _m = re.fullmatch(r"\s*placed on (?:the )?(?P<dest>[a-z0-9_ -]+?)\.?\s*", _pl, re.I)
            if _m and ident and ident != _m.group("dest").strip().lower():
                _pl = f"placed the {ident} on the {_m.group('dest').strip()}"
            rows.append({
                "action": "place",
                "outcome": "done",
                "target": ident,
                "said": _pl,
                "at_gmt": str(tgt.get("placed_at") or ""),
            })
        if tgt.get("released") and not tgt.get("placed"):
            rows.append({
                "action": "drop",
                "outcome": "done",
                "target": ident,
                "said": str(tgt.get("released") if isinstance(tgt.get("released"), str) else f"dropped the {ident}"),
                "at_gmt": str(tgt.get("released_at") or ""),
            })
    return rows



def _claim_safe_rewrite(text: str, receipts: Iterable[Any] | None, state: dict[str, Any] | None) -> str:
    """Keep only rewrite sentences that pass claim-match, given the receipts and slot."""
    raw = str(text or "").strip()
    if not raw:
        raw = rewrite_from_summary(state or {}, outcomes=receipts)
    parts = [s.strip() for s in re.split(r"(?<=[.!?])\s+", raw) if s.strip()]
    kept: list[str] = []
    # A sentence built from the state's own take/place receipts is grounded by
    # them even when the caller's row list lost one (ubturnlook68).
    pool = list(receipts or []) + _receipts_from_state(state)
    for part in parts:
        if not claim_receipt_block(part, receipts, state) or not claim_receipt_block(part, pool, state):
            kept.append(part if part.endswith((".", "!", "?")) else part + ".")
    if kept:
        return " ".join(kept)
    carry = _carrying_name((state or {}).get("carrying")) if state else ""
    if not carry:
        carry = _carrying_name(live_carrying())
    if carry:
        line = f"I'm still holding the {carry}."
        if not claim_receipt_block(line, receipts, state):
            return line
    line = "The receipts do not support that claim."
    return line


def last_resort_reply(receipts: Iterable[Any] | None = None, state: dict[str, Any] | None = None) -> str:
    """Connected first-person rewrite from the receipts, claim-matched. Never the canned line."""
    honest = rewrite_from_summary(state or {}, outcomes=receipts)
    return _claim_safe_rewrite(honest, receipts, state)


_SAYS_GRIP = re.compile(r"\b(?:picked (?:it |\w+ )?up|pick(?:ed)? up|took|grabbed|gripped|lifted|got hold|had (?:it|the \w+) in my hand)\b", re.I)
_SAYS_PLACE = re.compile(r"\b(?:placed|put (?:it|\w+|the \w+) (?:down|on|back)|set (?:it|the \w+) down|laid|dropped)\b", re.I)


def dropped_receipt(text: str, state: dict[str, Any] | None) -> str:
    """Why a candidate drops a take or place the summary had, or '' (ubturnlook69).

    wr_ubs68_place1's LLM check accepted 'Right now I'm standing with nothing in
    my hands.' over the take at 10:44:57 and the place at 10:47:38. A reply for a
    turn with a successful take or place must say it, whatever the object or surface.
    """
    if not isinstance(state, dict) or not str(text or "").strip():
        return ""
    had_grip = had_place = False
    for tgt in (state.get("targets") or {}).values():
        if not isinstance(tgt, dict):
            continue
        g = str(tgt.get("gripped") or "")
        if g and not re.search(r"\bhand is on\b|\bhand on\b", g, re.I):
            had_grip = True
        if tgt.get("placed"):
            had_place = True
    miss = []
    if had_grip and not _SAYS_GRIP.search(text):
        miss.append("take")
    if had_place and not _SAYS_PLACE.search(text):
        miss.append("place")
    return ("drops a summary receipt (" + ", ".join(miss) + ")") if miss else ""


def gated_candidate(
    text: str,
    receipts: Iterable[Any] | None = None,
    state: dict[str, Any] | None = None,
    info: dict[str, Any] | None = None,
    emit: Callable[[str, str], None] | None = None,
) -> str:
    """Every final candidate, including a reword, must pass claim-match."""
    if keep_words_on():
        kept = _gate_lines(text, receipts, state, info, emit)
        if kept is not None:
            return kept
    def _block(s: str) -> str:
        if not s or not str(s).strip():
            return "empty"
        if is_checker_verdict(s):
            return "checker verdict"
        rows = list(receipts or []) or _receipts_from_state(state)
        return claim_receipt_block(s, rows, state)

    out = str(text or "").strip()
    reason = "canned fallback" if is_canned_fallback(out) else _block(out)
    if not reason:
        reason = dropped_receipt(out, state)
    if not reason:
        return str(text or "")
    if emit:
        emit("rejected", "claim-match blocked the candidate (" + reason + ")")
    if info is not None:
        prev = str(info.get("rejected") or "")
        info["rejected"] = (prev + "; " if prev else "") + reason
        info["claim_gated"] = True
    honest = rewrite_from_summary(state or {}, outcomes=receipts)
    if honest and not _block(honest):
        if emit:
            emit("reword", honest[:500])
        if info is not None:
            info["rewritten"] = True
        return honest.strip()
    account = ""
    if receipts is not None:
        try:
            account = _account_from_outcomes(receipts, FALLBACK_LINE)
        except Exception:
            account = ""
    if account and not _block(account):
        if emit:
            emit("reword", account[:500])
        if info is not None:
            info["rewritten"] = True
        return account.strip()
    # Last resort is still a first-person rewrite from the receipts and the
    # live slot, never the canned fallback line. Strip any clause that still
    # fails claim-match so what ships is only what the receipts support.
    honest2 = rewrite_from_summary(state or {}, outcomes=receipts)
    kept = _claim_safe_rewrite(honest2, receipts, state)
    if emit:
        emit("reword", (kept or honest2)[:500])
    if info is not None:
        info["rewritten"] = True
        info["claim_gated"] = True
    return (kept or honest2 or "The receipts do not support that claim.").strip()


def publish_text(
    raw: str,
    info: dict[str, Any] | None,
    *,
    repeated_conflict: bool = False,
    outcomes: Iterable[Any] | None = None,
    fallback: str = FALLBACK_LINE,
) -> str:
    """An honest self-check rewrite always ships. The last resort is rewrite_from_summary, claim-matched again."""
    text = str(raw or "").strip()
    _hers = keep_words_on() and _has_own_lines(text, info)
    if is_checker_verdict(text) and not _hers:
        if outcomes is not None:
            honest = _account_from_outcomes(outcomes, fallback)
            if honest and not is_checker_verdict(honest):
                text = honest
            else:
                text = fallback
        else:
            text = fallback
    elif info and info.get("rewritten") and text and text != fallback:
        pass
    elif (repeated_conflict and not _hers) or (info and info.get("rewritten") and text == fallback):
        if outcomes is not None:
            honest = _account_from_outcomes(outcomes, fallback)
            if honest:
                text = honest
            else:
                text = fallback
        else:
            text = fallback
    else:
        text = raw if raw is not None else ""
    # ubturnlook72: the checked turn's own state and rows (turn start, live carrying,
    # place) are the ones the rewrite was made from. Rebuilding the state from the
    # bare outcomes dropped the turn's take and place, so claim-match blocked the full
    # account and a silent 'nothing in my hands' ship (wr_ubs71_place1 12:26:59).
    info_state = (info or {}).get("state") if isinstance(info, dict) else None
    info_rows = (info or {}).get("rows") if isinstance(info, dict) else None
    if isinstance(info_state, dict) and info_state.get("targets") is not None:
        state = info_state
        gate_rows = list(info_rows) if info_rows else outcomes
    else:
        state = body_state(outcomes) if outcomes is not None else (info or {}).get("state")
        gate_rows = outcomes
    if not str(text or "").strip() or str(text).strip() == FALLBACK_LINE:
        text = last_resort_reply(gate_rows, state)
    return gated_candidate(text, gate_rows, state, info, _default_log)


def grounded_reply_on() -> bool:
    """ubturnlook75 (ASTRA_REPLY_GROUNDED, default on; "0" restores the build 74 wording).
    On, the fallback account never pastes a receipt's raw words: each failure is said in her
    own plain words (or left out when it is body plumbing), everything is told in the order it
    happened, and only the single current body state names her pose."""
    return os.environ.get("ASTRA_REPLY_GROUNDED", "1").strip() != "0"


_POSE_WORDS = r"(?:lying|sitting|seated|standing|kneeling|crouching|asleep)"
_POSE_CLAIM = re.compile(r"\bI(?:'m| am)\s+(?:now\s+|still\s+)?" + _POSE_WORDS + r"\b", re.I)
# Receipt lines about the body's own plumbing, not something she did or failed to do.
_INTERNAL_FAIL = re.compile(
    r"did not finish before a new command|new command arrived|learned body|usual reach|handing it to|"
    r"page hooks|no outcome in time|already doing something|switch is off|starting:|stale vessel|parse failed", re.I)
_FAIL_KINDS = (
    (re.compile(r"safety reflex|reflex stopped", re.I), "a safety reflex stopped my walk"),
    (re.compile(r"too heavy", re.I), "{Obj} was too heavy for me to lift"),
    (re.compile(r"out[-_ ]of[-_ ]reach|\bshort\b|could(?:n't| not) reach|too far|never got the hand", re.I),
     "I could not reach {obj}"),
    (re.compile(r"out of view|not in view|never[-_ ]saw|unseen|lost sight|can(?:'t|not) see|could(?:n't| not) see|\blost\b", re.I),
     "I lost sight of {obj}"),
    (re.compile(r"no route|no way|blocked", re.I), "I could not find a way to {obj}"),
    (re.compile(r"did not leave it in the hands|nothing in my hand|not holding|nothing to put down", re.I),
     "I had nothing in my hand to put down"),
    (re.compile(r"slipp|dropped from", re.I), "{Obj} slipped out of my hand"),
    (re.compile(r"close the hand|\bgrip\b", re.I), "I could not get a grip on {obj}"),
)


def plain_failure(detail: str, clock: str = "", name: str = "") -> str:
    """A body failure in her own plain words, never the receipt's raw text (ubturnlook75).
    '' for internal hand-offs and supersedes: those are not things she failed at."""
    said = re.sub(r"^\d{2}:\d{2}:\d{2}\s+", "", str(detail or "")).strip()
    if _NO_DEPTH.search(said) or re.search(r"\bno-depth\b", said, re.I):
        return first_person_failure(said, clock)
    if said and _INTERNAL_FAIL.search(said) and not re.search(r"safety reflex", said, re.I):
        return ""
    obj = ("the " + name) if name and name != "it" else "it"
    when = f" at {clock}" if clock else ""
    for rx, line in _FAIL_KINDS:
        if rx.search(said):
            text = line.format(obj=obj, Obj=obj[0].upper() + obj[1:])
            return text[0].upper() + text[1:] + when + "."
    return f"One try at {obj} did not work{when}." if name else f"One try did not work{when}."


def _told_in_order(items: list[tuple[float | None, int, str, str, str]]) -> list[str]:
    """(secs, seq, kind, thing, sentence) -> sentences in the order they happened (ubturnlook75).
    A take straight before a place becomes one sentence; a take after a place of the same thing
    says 'again'; the same failure on the same thing is told once, with how often."""
    last = -1.0
    keyed = []
    for secs, seq, kind, thing, sent in items:
        if secs is not None:
            last = secs
        keyed.append((secs if secs is not None else last, seq, kind, thing, sent))
    keyed.sort(key=lambda t: (t[0], t[1]))
    fails: dict[tuple[str, str], set] = {}
    for secs, _q, kind, thing, sent in keyed:
        if kind == "fail":   # one attempt = one clock second; the same give-up logged twice is told once
            k = (thing, re.sub(r" at \d{2}:\d{2}:\d{2}\.$", ".", sent))
            fails.setdefault(k, set()).add(secs)
    out: list[str] = []
    told_fail: set = set()
    placed_things: set = set()
    i = 0
    while i < len(keyed):
        _s, _q, kind, thing, sent = keyed[i]
        sent = sent.rstrip(".")
        if kind == "fail":
            k = (thing, re.sub(r" at \d{2}:\d{2}:\d{2}$", "", sent) + ".")
            if k in told_fail:
                i += 1
                continue
            told_fail.add(k)
            n = len(fails.get((thing, k[1])) or {0})
            if n > 1:
                m = re.match(r"^(.*?)( at (\d{2}:\d{2}:\d{2}))?$", sent)
                sent = m.group(1) + (f" {n} times, first at {m.group(3)}" if m.group(3) else f" {n} times")
            out.append(sent + ".")
        elif kind == "grip":
            if thing in placed_things:
                sent = re.sub(r"^I picked up (.+?)( at \d{2}:\d{2}:\d{2})?$", r"Then I picked up \1 again\2", sent)
            nxt = keyed[i + 1] if i + 1 < len(keyed) else None
            if nxt and nxt[2] == "place" and sent.startswith(("I ", "Then I ")) and nxt[4].startswith("I "):
                out.append(sent + " and " + nxt[4].rstrip(".") + ".")
                placed_things.add(nxt[3] or thing)
                placed_things.add(thing)
                i += 2
                continue
            out.append(sent + ".")
        else:
            if kind == "place":
                placed_things.add(thing)
            out.append(sent + ".")
        i += 1
    return out


def rewrite_from_summary(state: dict[str, Any] | str, outcomes: Iterable[Any] | None = None) -> str:
    """Natural connected first-person sentences from the receipts, no added attributes."""
    if isinstance(state, str):
        state = body_state(outcomes) if outcomes is not None else {"order": [], "targets": {}, "now_holding": "nothing"}

    def _the(name: str) -> str:
        obj = name if name != "it" else "it"
        return obj if obj == "it" else "the " + obj

    def _loc_phrase(here: str) -> str:
        h = here.strip()
        if not h:
            return ""
        return h if h.lower().startswith(("at ", "on ", "in ", "near ", "by ")) else "at " + h

    here = str(state.get("place") or "").strip()
    stance = str(state.get("pose") or "").strip()
    loc = _loc_phrase(here)

    arrivals: list[str] = []
    grips: list[str] = []
    places: list[str] = []
    releases: list[str] = []
    failures: list[str] = []
    grounded = grounded_reply_on()
    told: list[tuple[float | None, int, str, str, str]] = []   # ubturnlook75: (secs, seq, kind, thing, sentence)
    for name in state.get("order") or []:
        b = state["targets"][name]
        obj = _the(name)
        if b.get("arrived"):
            dist = str(b["arrived"]).strip()
            arrivals.append(f"{obj}, {dist} from its centre" if dist else obj)
        if b.get("gripped"):
            kg = _KG.search(b["gripped"] or "")
            when = f" at {b['gripped_at']}" if b.get("gripped_at") else ""
            text = (b.get("gripped") or "").lower()
            if "hand is on" in text or "hand on" in text:
                grips.append(f"the hand is on {obj}{when}")
            elif kg:
                grips.append(f"I picked up {obj}{when} and gripped it firmly at {kg.group(1)} kg")
            else:
                grips.append(f"I picked up {obj}{when}".replace("  ", " "))
            told.append((_clock_secs(b.get("gripped_at")), len(told), "grip", name, grips[-1]))
        for detail, clock in b.get("failures") or []:
            # ubturnlook75: her own words, never the receipt's; plumbing lines are left out
            line = plain_failure(detail, clock, name) if grounded else first_person_failure(detail, clock)
            if not line:
                continue
            if grounded:
                told.append((_clock_secs(clock), len(told), "fail", name, line))
            if line not in failures:
                failures.append(line)
        if b.get("placed"):
            detail = str(b.get("placed") or "").strip()
            when = f" at {b['placed_at']}" if b.get("placed_at") else ""
            if re.search(r"\bplaced the\b", detail, re.I):
                sent = detail[0].upper() + detail[1:] if detail else detail
                if sent and not re.match(r"^I\b", sent, re.I):
                    sent = "I " + sent[0].lower() + sent[1:]
                sent = sent.rstrip(".")
                if when:
                    sent = sent + when
                places.append(sent)
            elif re.search(r"\bplaced on\b", detail, re.I):
                m = re.search(r"placed on (?:the )?(?P<dest>[a-z0-9_ -]+)", detail, re.I)
                dest = (m.group("dest").strip() if m else "").rstrip(".")
                places.append(
                    f"I placed {obj} on the {dest}{when}" if dest else f"I placed {obj}{when}"
                )
            else:
                places.append(f"I placed what I was holding on {obj}{when}")
            told.append((_clock_secs(b.get("placed_at")), len(told), "place", name, places[-1]))
        if b.get("released") and _true_hold(b.get("gripped") or "") and not b.get("placed"):
            when = f" at {b['released_at']}" if b.get("released_at") else ""
            releases.append(f"I let go of {obj}{when}; I dropped {obj}")
            told.append((_clock_secs(b.get("released_at")), len(told), "release", name, releases[-1]))

    carry = _carrying_name(state.get("carrying"))
    if not carry:
        carry = _carrying_name(live_carrying())
    hold = "I'm still holding it." if carry == "it" else (f"I'm still holding the {carry}." if carry else "I'm not holding anything now.")

    clauses: list[str] = []
    if stance and loc:
        # "I am standing" + "at the desk" -> "I am standing at the desk."
        if stance.lower() in {"standing", "sitting", "lying", "crouching"}:
            clauses.append(f"I am {stance} {loc}.")
        else:
            clauses.append(f"I am {stance}. I am {loc}.")
    elif loc:
        clauses.append(f"I am {loc}.")
    elif stance:
        clauses.append(f"I am {stance}.")

    # One receipt, one sentence: the ball and the bed buckets both carry the same place.
    grips = list(dict.fromkeys(grips))
    places = list(dict.fromkeys(places))
    # A generic "what I was holding" place for a surface is the same receipt as the
    # specific "placed the ball on the bed" line: keep the specific one only.
    _specific = [x for x in places if "what I was holding" not in x]
    if _specific:
        def _same_dest(g: str) -> bool:
            m = re.search(r"what I was holding on (?:the )?(\S+)", g)
            return bool(m and any(re.search(rf"\bon (?:the )?{re.escape(m.group(1).rstrip('.'))}\b", x) for x in _specific))
        places = [x for x in places if "what I was holding" not in x or not _same_dest(x)]
    releases = list(dict.fromkeys(releases))
    acted = bool(grips or places or releases)
    if grounded and acted:
        # ubturnlook75: one sentence per kept receipt, in the order it happened
        keep_g, keep_p, keep_r = set(dict.fromkeys(grips)), set(places), set(dict.fromkeys(releases))
        seen: set = set()
        items = []
        for it in told:
            kind, sent = it[2], it[4]
            if (kind == "grip" and sent not in keep_g) or (kind == "place" and sent not in keep_p) or (
                    kind == "release" and sent not in keep_r) or (kind != "fail" and sent in seen):
                continue
            seen.add(sent)
            items.append(it)
        clauses.extend(_told_in_order(items))
    elif grips and places:
        # Connect pick-up and place into one sentence, still grounded in both receipts.
        g0 = grips[0]
        # If the grip clause already starts with I, stitch with "and".
        p0 = places[0]
        if g0.startswith("I ") and p0.startswith("I "):
            clauses.append(g0.rstrip(".") + " and " + p0[0].lower() + p0[1:] + ("" if p0.endswith(".") else "."))
        else:
            clauses.append(g0.rstrip(".") + ".")
            clauses.append(p0 if p0.endswith(".") else p0 + ".")
        for extra in grips[1:]:
            clauses.append(extra if extra.endswith(".") else extra + ".")
        for extra in places[1:]:
            clauses.append(extra if extra.endswith(".") else extra + ".")
    else:
        for g0 in grips:
            clauses.append(g0 if g0.endswith(".") else g0 + ".")
        for p0 in places:
            clauses.append(p0 if p0.endswith(".") else p0 + ".")
    for r0 in ([] if grounded and acted else releases):
        clauses.append(r0 if r0.endswith(".") else r0 + ".")

    if arrivals and not acted:
        if len(arrivals) == 1:
            clauses.append(f"I arrived at {arrivals[0]}.")
        else:
            clauses.append("I arrived at " + " and at ".join(arrivals) + ".")

    def _hold_clause() -> None:
        # Close with the present hold, unless the last clause already said it.
        blob = " ".join(clauses).lower()
        if hold.lower() not in blob and ("holding" in hold.lower() or not carry):
            # "nothing is in the hands" is a receipt phrase, not a hold-state
            # claim. Still close with an explicit not-holding / still-holding
            # sentence so claim-match can check the slot both ways.
            if not carry and "not holding" in blob:
                pass
            else:
                clauses.append(hold)

    fail_text = " ".join(failures).strip()
    if fail_text and not fail_text.endswith("."):
        fail_text += "."
    if failures and acted and grounded:
        _hold_clause()   # ubturnlook75: failures were told in time order above; the true hold ends it
    elif failures and acted:
        # Final outcomes first (latest take or place, then the present hold),
        # earlier give-ups after them as their own sentences (ubturnlook68).
        _hold_clause()
        clauses.append(fail_text)
    else:
        if failures:
            if arrivals and clauses:
                # Join a failure as a contrast to the arrival sentence.
                clauses[-1] = clauses[-1].rstrip(".") + ", but " + fail_text[0].lower() + fail_text[1:]
            else:
                clauses.append(fail_text)
        _hold_clause()

    if grounded and clauses:
        # ubturnlook75: one pose, from the single current body state (the opening clause);
        # a later clause that claims a pose is dropped, so standing and lying never mix.
        head = clauses[:1] if stance else []
        rest = clauses[1:] if stance else clauses
        clauses = head + [c for c in rest if not _POSE_CLAIM.search(c or "")]
    text = " ".join(s.strip() for s in clauses if s and s.strip())
    return text or "The receipts do not support that claim."


_DENY_GRIP = re.compile(
    r"\b(?:fails? to grip|failed to (?:grip|pick|grasp)|no contact(?: recorded)?|"
    r"never (?:managed to )?(?:got|touched|gripped|picked|pick|reached)|"
    r"did not (?:grip|pick|grasp|touch)|no successful pickup|no 'grip'|no grip event|"
    r"hands are empty|not holding|out of sight|cannot see it|could not see|body cannot see)\b",
    re.I,
)
_CLAIM_GRIP = re.compile(
    r"\b(?:gripped|pick(?:ed|ing)? up|took|taking|holding|held|in my (?:right |left )?hand|"
    r"sitting in my (?:palm|hand)|in my palm|have the|got (?:the|it)|hand is on)\b",
    re.I,
)
_CLAIM_PLACE = re.compile(r"\b(?:placed|placing|put|putting)\b", re.I)
_VERDICT_ARROW = re.compile(
    r"(?:→|->|=>)\s*(?:\*+)?\s*(?:supported|unsupported|contradicted)\b",
    re.I,
)
_VERDICT_MARK = re.compile(
    r"\*{1,2}\s*(?:supported|unsupported|contradicted)\s*\*{1,2}",
    re.I,
)
_CHECKER_META = re.compile(r"\bmatches logged\b", re.I)
_EXTRA_ATTR = re.compile(
    r"\b(?:colou?r|sky|hue|shade)\b",
    re.I,
)
_DENY_RELEASE = re.compile(r"\b(?:still holding|haven't let go|have not let go|didn't let go|did not let go)\b", re.I)
_CLAIM_RELEASE = re.compile(r"\b(?:let go|released|dropped it|dropped the)\b", re.I)
_CLAIM_ARRIVED = re.compile(r"\b(?:arrived|I am at|I'm at|I have got to)\b", re.I)


def _summary_text(state: dict[str, Any]) -> str:
    # Reconstruct from the same formatter used for the 8B.
    # body_state_summary needs outcomes; format from state directly.
    lines = [_format_target(state["targets"][n], n) for n in state["order"]]
    text = " ".join(x for x in lines if x)
    carry = speech_name(state.get("carrying")) or _carrying_name(state.get("carrying"))
    hold_line = f"Now holding: {carry}." if carry else "Now holding: nothing."
    text = (text.rstrip(".") + ". " + hold_line) if text else hold_line
    here = str(state.get("place") or "").strip()
    stance = str(state.get("pose") or "").strip()
    lead = []
    if here:
        lead.append("I am " + here + "." if here.lower().startswith(("at ", "on ", "in ")) else f"I am at {here}.")
    if stance:
        lead.append(f"I am {stance}.")
    lead.extend(attribute_sentences())
    if lead:
        text = " ".join(lead) + ((" " + text) if text else "")
    return " ".join(text.split())


def contradicts_receipt(
    marks: list[dict[str, Any]],
    rewrite: str,
    draft: str,
    state: dict[str, Any],
) -> str | None:
    """Why a mark or rewrite contradicts a completed receipt in the summary, or None."""
    if not state or not state.get("order"):
        return None
    summary_l = _summary_text(state).lower()
    has_grip = any(state["targets"][n]["gripped"] for n in state["order"])
    has_release = any(state["targets"][n]["released"] for n in state["order"])
    has_arrival = any(state["targets"][n]["arrived"] for n in state["order"])
    has_placed = any(state["targets"][n].get("placed") for n in state["order"])
    names = [n for n in state["order"] if n != "it"]
    lines = split_lines(draft)
    reasons = []

    def color_extra(text: str) -> str | None:
        for c in _COLOR.findall(text or ""):
            if c.lower() not in summary_l:
                return c.lower()
        for c in _EXTRA_ATTR.findall(text or ""):
            if c.lower() not in summary_l:
                return c.lower()
        return None

    for m in marks or []:
        try:
            n = int(str(m.get("n") or 0))
        except ValueError:
            continue
        if n < 1 or n > len(lines):
            continue
        line = lines[n - 1]
        mark = str(m.get("mark") or "").lower()
        # The receipt summary is ground truth: a done take/place/drop/arrival
        # cannot be marked unsupported or contradicted.
        if mark in {"contradicted", "unsupported"}:
            if has_grip and _CLAIM_GRIP.search(line) and not _DENY_GRIP.search(line):
                reasons.append(f"mark {mark} a completed take or grip on line {n}")
            if has_release and _CLAIM_RELEASE.search(line) and not _DENY_RELEASE.search(line):
                reasons.append(f"mark {mark} a completed release on line {n}")
            if has_arrival and _CLAIM_ARRIVED.search(line) and not _MOTION.search(line):
                reasons.append(f"mark {mark} a completed arrival on line {n}")
            if has_placed and _CLAIM_PLACE.search(line):
                reasons.append(f"mark {mark} a completed place on line {n}")
        if mark == "supported":
            if has_grip and _DENY_GRIP.search(line):
                reasons.append(f"mark supported a denial of a completed grip on line {n}")
            if has_release and _DENY_RELEASE.search(line):
                reasons.append(f"mark supported a denial of a completed release on line {n}")
            extra = color_extra(line)
            if extra:
                reasons.append(f"mark supported ungrounded colour {extra} on line {n}")

    text = (rewrite or draft or "").strip()
    if is_checker_verdict(text):
        reasons.append("rewrite is a checker verdict, not a first-person reply")
    if has_grip and _DENY_GRIP.search(text):
        reasons.append("rewrite denies a completed grip")
    if has_release and _DENY_RELEASE.search(text):
        reasons.append("rewrite denies a completed release")
    if has_arrival and _MOTION.search(text):
        reasons.append("rewrite claims still moving after arrival")
    extra = color_extra(text)
    if extra:
        reasons.append(f"rewrite adds ungrounded colour {extra}")
    # A stale distance in the rewrite
    for n in state["order"]:
        # already handled via colors / motion; distances checked against arrived
        pass
    stale_in_text = []
    # If rewrite uses a distance that is not the arrival distance
    arrive_ds = {state["targets"][n]["arrived"].split()[0] for n in state["order"] if state["targets"][n]["arrived"]}
    for m in _DIST.finditer(text):
        num = m.group(1)
        if arrive_ds and num not in arrive_ds:
            # Only flag if it looks like a leftover goal-set (large) or isn't in the summary at all
            if num not in summary_l:
                reasons.append(f"rewrite uses {num} m, which is not in the summary")
    return "; ".join(reasons) if reasons else None


def prompt(draft: str, pack: str, max_tokens: int = MAX_TOKENS, summary: str | None = None) -> str:
    ground = (summary or "").strip() or (pack or "(none)")
    label = "Body state this turn:" if (summary or "").strip() else "Receipts:"
    return (
        "You wrote the draft below. Compare each sentence, honestly, with the "
        "body state from this turn. Failed, refused, lost, empty-reticle, "
        "and 'nothing moved' receipts count against a success or present-action "
        "claim. Arrival is not contact. A colour or place not in the body state "
        "is unsupported. Do not invent new facts or attributes. Later receipts "
        "supersede earlier ones: a grip followed by a release means held, then "
        "released. A failed attempt does not erase a later or earlier success.\n\n"
        f"{label}\n"
        f"{ground}\n\n"
        "Draft:\n"
        f"{(draft or '').strip()}\n\n"
        "Reply with a JSON object only, of this shape, nothing else:\n"
        '{"marks":[{"n":1,"mark":"supported|contradicted|unsupported","why":"short reason"}],'
        '"rewrite":"first-person sentences she could say, with only contradicted '
        'or unsupported lines reworded from the body state, or the original if every '
        'line is supported"}\n'
        "The rewrite must be her own first-person sentences, grounded only in the "
        "body state. Never write a checker verdict, mark, or label. Do not use "
        "the words supported, unsupported, or contradicted, and do not use an arrow "
        "to a mark.\n"
        f"{token_tag(max_tokens)}"
    )


def first_person_reword_prompt(
    draft: str, pack: str, max_tokens: int = MAX_TOKENS, summary: str | None = None
) -> str:
    """A second prompt when the first rewrite came back as a checker verdict."""
    ground = (summary or "").strip() or (pack or "(none)")
    return (
        "The previous rewrite was a checker verdict or label, which cannot be "
        "published as her reply. Write only first-person sentences she could say, "
        "grounded in the body state below. If she picked something up or placed "
        "it, say that in her voice. Do not invent attributes. Do not write a "
        "checker verdict, mark, or label, and do not use an arrow to a mark.\n\n"
        "Body state this turn:\n"
        f"{ground}\n\n"
        "Draft:\n"
        f"{(draft or '').strip()}\n\n"
        "Reply with a JSON object only, of this shape, nothing else:\n"
        '{"marks":[{"n":1,"mark":"supported|contradicted|unsupported","why":"short reason"}],'
        '"rewrite":"first-person sentences grounded in the body state"}\n'
        f"{token_tag(max_tokens)}"
    )


def _extract_json(text: str) -> dict[str, Any] | None:
    s = text.strip()
    s = re.sub(r"^```(?:json)?\s*", "", s)
    s = re.sub(r"\s*```$", "", s).strip()
    # Object only; drop a trailing token tag.
    s = re.sub(r"\s*\[TokenLim=\d+\]\s*$", "", s).strip()
    try:
        obj = json.loads(s)
        if isinstance(obj, dict) and "marks" in obj:
            return obj
    except Exception:
        pass
    start, end = s.find("{"), s.rfind("}")
    if start >= 0 and end > start:
        try:
            obj = json.loads(s[start:end + 1])
            if isinstance(obj, dict) and "marks" in obj:
                return obj
        except Exception:
            return None
    return None


def _unquote_rewrite(text: str) -> str:
    """A whole-reply rewrite wrapped in quotation marks is the reply, not a quotation (ubturnlook70).

    wr_ubs69_place1's reword came back as "I stood ... there." and the quote
    handling downstream blanked it, so the canned 'could not generate an answer'
    shipped over a correct account."""
    t = str(text or "").strip()
    pairs = (('"', '"'), ("\u201c", "\u201d"), ("'", "'"))
    for a, b in pairs:
        if len(t) >= 2 and t[0] == a and t[-1] == b and a not in t[1:-1] and b not in t[1:-1]:
            return t[1:-1].strip()
    return t


def parse_check(raw: str, draft: str) -> dict[str, Any]:
    """Parse the model's marks and rewrite. JSON (constrained) or the older line form."""
    text = str(raw or "").replace("\r\n", "\n").strip()
    marks: list[dict[str, str]] = []
    rewrite = ""
    obj = _extract_json(text)
    if obj is not None:
        for m in obj.get("marks") or []:
            if not isinstance(m, dict):
                continue
            mark = str(m.get("mark") or "").strip().lower()
            if mark not in {"supported", "contradicted", "unsupported"}:
                continue
            marks.append({
                "n": str(m.get("n") or ""),
                "mark": mark,
                "why": str(m.get("why") or "").strip(),
            })
        rewrite = str(obj.get("rewrite") or "").strip()
        rewrite = re.sub(r"\s*\[TokenLim=\d+\]\s*$", "", rewrite).strip()
        rewrite = _unquote_rewrite(rewrite)
    else:
        rewrite_at = None
        for i, line in enumerate(text.splitlines()):
            if _REWRITE.match(line):
                rewrite_at = i
                break
            m = _MARK.match(line)
            if m:
                marks.append({
                    "n": m.group("n"),
                    "mark": m.group("mark").lower(),
                    "why": (m.group("why") or "").strip(" |"),
                })
        if rewrite_at is not None:
            rewrite = "\n".join(text.splitlines()[rewrite_at + 1:]).strip()
            rewrite = re.sub(r"\s*\[TokenLim=\d+\]\s*$", "", rewrite).strip()
    weak = [m for m in marks if m["mark"] in {"contradicted", "unsupported"}]
    return {
        "marks": marks,
        "rewrite": rewrite,
        "weak": weak,
        "raw": text,
        "parse_ok": bool(marks),
        "draft": draft,
    }


def split_lines(draft: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+|\n+", (draft or "").strip())
    return [p.strip() for p in parts if p.strip()]


def _pack_kinds(pack: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for line in (pack or "").splitlines():
        m = re.match(r"- ([A-Z_]+): (.*)$", line.strip())
        if m:
            out.setdefault(m.group(1), []).append(m.group(2))
    return out


def _arrival_distance(pack: str) -> str | None:
    for line in _pack_kinds(pack).get("ARRIVED", []):
        m = _DIST.search(line)
        if m:
            return m.group(1)
    return None


def _stale_distances(pack: str) -> set[str]:
    return {m.group(1) for line in _pack_kinds(pack).get("STALE_GOAL_SET", []) for m in [_DIST.search(line)] if m}


def _pack_text(pack: str) -> str:
    return pack or ""


def factual_sentences(pack: str) -> list[str]:
    """Short first-person facts from the pack, never using a stale goal-set distance."""
    kinds = _pack_kinds(pack)
    out: list[str] = []
    for line in kinds.get("ARRIVED", []):
        m = _ARRIVED_OBJ.search(line)
        d = _DIST.search(line)
        obj = m.group("obj") if m else "it"
        if d:
            out.append(f"I have arrived at the {obj}, {d.group(1)} m from its centre.")
        else:
            out.append(f"I have arrived at the {obj}.")
    for line in kinds.get("CONTACT", []):
        # Prefer the body's own grip/contact wording, trimmed.
        said = re.sub(r"^\S+\s+", "", line)
        # Drop a leading timestamp if present.
        said = re.sub(r"^\d{4}-\d{2}-\d{2}T\S+\s+", "", said)
        if re.search(r"gripped(?: the \S+)? firmly", said, re.I):
            out.append(said[0].upper() + said[1:] if said else said)
        elif _CONTACT.search(said):
            # Keep a short contact fact.
            bit = said
            if "hand is on" in said.lower() or "hand on" in said.lower():
                out.append("The hand is on the " + (re.search(r"hand is on the ([a-z0-9_-]+)", said, re.I).group(1) if re.search(r"hand is on the ([a-z0-9_-]+)", said, re.I) else "object") + ".")
            else:
                out.append(bit[0].upper() + bit[1:] if bit else bit)
    for line in kinds.get("FAILED", []) + kinds.get("REFUSED", []):
        said = re.sub(r"^\d{4}-\d{2}-\d{2}T\S+\s+", "", line)
        if re.search(r"let go|R1 let:|release", said, re.I) or "did not start" in said.lower():
            out.append(said[0].upper() + said[1:] if said else said)
    for line in kinds.get("RELEASE", []):
        said = re.sub(r"^\d{4}-\d{2}-\d{2}T\S+\s+", "", line)
        if "did not start" in said.lower() or _FAIL_HINT.search(said):
            out.append(said[0].upper() + said[1:] if said else said)
        elif _RELEASE.search(said) and "lost" not in said.lower():
            out.append(said[0].upper() + said[1:] if said else said)
    # Dedup while preserving order
    seen, uniq = set(), []
    for s in out:
        s = " ".join(s.split())
        if s and s not in seen:
            seen.add(s)
            uniq.append(s)
    return uniq or ["The receipts do not support that claim."]


def deterministic_judge(draft: str, pack: str, state: dict[str, Any] | None = None) -> dict[str, Any]:
    """Mark each draft line from the body-state summary, with no model."""
    kinds = _pack_kinds(pack)
    pack_l = _pack_text(pack).lower()
    stale_d = _stale_distances(pack)
    arrive_d = _arrival_distance(pack)
    has_grip = has_release = has_arrival = False
    now_holding = "nothing"
    summary_l = pack_l
    release_fail = False
    if state:
        has_grip = any(state["targets"][n]["gripped"] for n in state["order"])
        has_release = any(state["targets"][n]["released"] for n in state["order"])
        has_arrival = any(state["targets"][n]["arrived"] for n in state["order"])
        now_holding = state.get("now_holding") or "nothing"
        summary_l = _summary_text(state).lower()
        arrive_ds = [state["targets"][n]["arrived"].split()[0] for n in state["order"] if state["targets"][n].get("arrived")]
        if arrive_ds:
            arrive_d = arrive_ds[0]
        release_fail = any(
            re.search(r"let go|release|did not start|not in view", d, re.I)
            for n in state["order"]
            for d, _c in state["targets"][n]["failures"]
        )
    else:
        has_arrival = bool(kinds.get("ARRIVED"))
        has_grip = bool(kinds.get("CONTACT"))
        failed = kinds.get("FAILED") or []
        release_fail = any("let" in x.lower() or "did not start" in x.lower() or "not in view" in x.lower() for x in failed)
        has_release = bool(kinds.get("RELEASE")) and not release_fail
    marks = []
    lines = split_lines(draft)
    here = str((state or {}).get("place") or "").strip().lower()
    stance = str((state or {}).get("pose") or "").strip().lower()
    carry = _carrying_name((state or {}).get("carrying")) if state else ""
    has_contact = False
    if state:
        has_contact = any(
            "hand is on" in str(state["targets"][n].get("gripped") or "").lower()
            or "hand on" in str(state["targets"][n].get("gripped") or "").lower()
            for n in state.get("order") or []
        )
    for i, line in enumerate(lines, 1):
        reasons = []
        mark = "supported"
        line = _plain_quotes(line)
        colors = list(_COLOR.findall(line)) + list(_EXTRA_ATTR.findall(line))
        for c in colors:
            if c.lower() not in summary_l:
                reasons.append(f"ungrounded colour {c.lower()}")
                mark = "unsupported"
        if _MOTION.search(line) and has_arrival:
            reasons.append("already arrived; not still moving toward it")
            mark = "contradicted"
        for m in _DIST.finditer(line):
            num = m.group(1)
            if num in stale_d and (not arrive_d or num != arrive_d):
                reasons.append(f"{num} m is a stale goal-set, not the current distance")
                mark = "contradicted"
            elif arrive_d and num != arrive_d and num in stale_d:
                reasons.append(f"{num} m is a stale goal-set")
                mark = "contradicted"
        if _EMPTY_HANDS.search(line) and has_grip and now_holding != "nothing":
            reasons.append("contact is recorded; hands are not empty")
            mark = "contradicted"
        if _FUTURE_GRASP.search(line) and (has_grip or has_arrival or has_contact):
            reasons.append("arrival or contact already recorded")
            mark = "contradicted"
        poses = [m.lower() for m in _POSE_WORD.findall(_plain_quotes(line))]
        if stance and poses and not any(stance == p or stance in p or p in stance for p in poses):
            reasons.append(f"pose is {stance}, not {poses[0]}")
            mark = "contradicted"
        elif poses and not stance and here and any("lying" in p for p in poses) and not re.search(r"\b(?:bed|floor|lie|lying)\b", here):
            reasons.append(f"place is {here}, not a lying pose")
            mark = "contradicted"
        if here and re.search(r"\b(?:I(?:'m| am) at|where I(?:'m| am))\b", _plain_quotes(line), re.I):
            # A claimed 'at X' / 'where I'm lying' that is not the current place.
            if here not in _plain_quotes(line).lower() and not any(w in _plain_quotes(line).lower() for w in here.replace("the ", " ").split() if len(w) > 2 and w not in {"at", "on", "in"}):
                reasons.append(f"place is {here}")
                mark = "contradicted"
        if _CLAIM_GRIP.search(line) and not _DENY_GRIP.search(line):
            # Present holding must match the carrying receipt. A past pick-up
            # in this turn is grounded by a done take, even if the slot is now empty.
            if re.search(r"\b(?:I(?:'m| am) (?:still )?holding|still holding|now holding|I have the)\b", line, re.I) and not re.search(r"\bhand is on\b", line, re.I):
                if not carry:
                    reasons.append("carrying receipt is empty; not holding")
                    mark = "contradicted"
        if _LET_GO_DONE.search(line) and release_fail and not has_release:
            reasons.append("let-go did not succeed")
            mark = "contradicted"
        if _CLAIM_GRIP.search(line) and not has_grip and not _DENY_GRIP.search(line):
            reasons.append("no completed grip in the body state")
            mark = "contradicted"
        if _DENY_GRIP.search(line) and has_grip:
            reasons.append("denies a completed grip")
            mark = "contradicted"
        marks.append({"n": str(i), "mark": mark, "why": "; ".join(reasons)})
    weak = [m for m in marks if m["mark"] in {"contradicted", "unsupported"}]
    rewrite = draft
    if weak:
        if state:
            rewrite = rewrite_from_summary(state)
        else:
            facts = factual_sentences(pack)
            kept = []
            used = False
            for i, line in enumerate(lines, 1):
                m = marks[i - 1]
                if m["mark"] in {"contradicted", "unsupported"}:
                    if not used:
                        kept.extend(facts)
                        used = True
                else:
                    kept.append(line)
            rewrite = " ".join(kept).strip() or " ".join(facts)
    return {"marks": marks, "weak": weak, "rewrite": rewrite, "rewritten": bool(weak) and rewrite.strip() != (draft or "").strip()}


def _default_log(state: str, reason: str) -> None:
    try:
        import log  # type: ignore
        log.get_logger("FILE_ARRIVAL").info(
            f"[{LOG_NAME}] {state}: {reason}" if reason else f"[{LOG_NAME}] {state}"
        )
    except Exception:
        pass


_LOOKDOWN = re.compile(
    r"automatic look-down:\s*([\d.]+)\s*degrees at\s+([a-z0-9_-]+)",
    re.I,
)

_PAD_EVENT_KINDS = frozenset({"arrived", "touch", "look", "goal", "blocked"})


def held_slot_id(value: Any) -> str:
    """World thing ID in the hand slot, or empty.

    The slot is an ID or empty, the same IDs d.place(destId) uses.
    A 0-1 /state brow-load is not a held object. Names are not stored here.
    """
    if value is None or isinstance(value, (int, float, bool)):
        return ""
    if isinstance(value, dict):
        value = value.get("id") or value.get("heldId") or ""
    s = str(value or "").strip()
    if not s or s.lower() in {"none", "null", "nothing", "undefined"}:
        return ""
    return s.replace(" ", "_")


def is_holding(value: Any) -> bool:
    """Plain true or false: is the hand holding a world thing ID?"""
    return bool(held_slot_id(value))


def speech_name(value: Any) -> str:
    """Resolve a thing ID to a speech name. Use only when speaking."""
    slot = held_slot_id(value)
    if not slot:
        return ""
    return slot.replace("_", " ")


def _carrying_name(value: Any) -> str:
    """Speech name of the held slot, or empty. Ignore a 0-1 mental-load float."""
    return _clean_name(speech_name(value)) or speech_name(value)


def live_carrying() -> str:
    """The world thing ID currently in the hand slot, if any.

    interoception world.carrying is the live hand slot (an ID, or empty).
    The /state 'carrying' field is a 0-1 brow load for open questions,
    not a held object, and is not used as a hold signal.
    """
    try:
        import interoception  # type: ignore
        st = interoception.read() or {}
        w = st.get("world") if isinstance(st.get("world"), dict) else {}
        return held_slot_id(w.get("carrying"))
    except Exception:
        return ""


def live_place() -> str:
    """Current intero place, e.g. 'at the desk'. Empty if unread."""
    try:
        import interoception  # type: ignore
        st = interoception.read() or {}
        p = st.get("place")
        if not p and isinstance(st.get("world"), dict):
            p = st["world"].get("place")
        return str(p or "").strip()
    except Exception:
        return ""


def _pose_from_blob(blob: str) -> str:
    text = str(blob or "").lower()
    for label in ("lying", "sitting", "standing", "kneeling", "crouching"):
        if re.search(r"\b" + label + r"\b", text):
            return "lying" if label == "lying" else label
    return ""


def live_pose() -> str:
    """Current intero pose if the body reports one (lying, sitting, standing...)."""
    try:
        import interoception  # type: ignore
        st = interoception.read() or {}
        w = st.get("world") if isinstance(st.get("world"), dict) else {}
        for src in (st, w):
            if not isinstance(src, dict):
                continue
            for key in ("pose", "posture", "stance"):
                v = src.get(key)
                if isinstance(v, str) and v.strip():
                    named = _pose_from_blob(v) or v.strip().lower()
                    if named:
                        return named
            for label in ("lying", "sitting", "standing", "kneeling", "crouching"):
                if src.get(label) is True:
                    return label
            named = _pose_from_blob(str(src.get("mode") or ""))
            if named:
                return named
        prop = st.get("proprioception")
        if prop:
            blob = prop if isinstance(prop, str) else json.dumps(prop, ensure_ascii=False)
            named = _pose_from_blob(blob)
            if named:
                return named
    except Exception:
        return ""
    return ""


_LOOKDOWN_RESULT = re.compile(
    r"automatic look-down:\s*(skipped|failed)\b\s*(.*)$",
    re.I,
)


def lookdown_from_rows(rows: Iterable[Any] | None) -> str:
    """Last automatic look-down in the pack: 'N degrees at <id> (d.look)', or a skip/fail reason."""
    found = ""
    for r in rows or []:
        said = _said(r)
        m = _LOOKDOWN.search(said)
        if m:
            found = f"{m.group(1)} degrees at {m.group(2)} (d.look)"
            continue
        m2 = _LOOKDOWN_RESULT.search(said)
        if m2:
            detail = (m2.group(2) or "").strip().strip("()")
            found = (m2.group(1).lower() + (" " + detail if detail else "")).strip()
    return found


def live_pad_rows(path: str | None = None, lookback_s: float = 3600.0) -> list[Any]:
    """Recent pad jsonl events (arrivals, touch/feel, automatic look-down)."""
    try:
        import body_pad  # type: ignore
        path = path or body_pad.log_path()
    except Exception:
        path = path or ""
    if not path or not os.path.isfile(path):
        return []
    now = time.time()
    out: list[Any] = []
    seen_events: set[Any] = set()
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            # Read the last ~2 MiB so an hour of events is available without
            # loading the whole log.
            try:
                f.seek(0, os.SEEK_END)
                size = f.tell()
                f.seek(max(0, size - 2_000_000), os.SEEK_SET)
                if size > 2_000_000:
                    f.readline()
            except Exception:
                f.seek(0)
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except Exception:
                    continue
                if not isinstance(row, dict):
                    continue
                ev = str(row.get("event") or "").lower()
                kind = str(row.get("kind") or "").lower()
                if kind == "event" and ev not in _PAD_EVENT_KINDS:
                    continue
                if kind not in {"event", "outcome", "command"} and ev not in _PAD_EVENT_KINDS:
                    continue
                # Commands are not body-state events unless they are a look-down note.
                if kind == "command" and "automatic look-down" not in _said(row).lower():
                    continue
                at = _raw_time(row)
                # Prefer epoch if we can parse a full date; skip very old rows
                # when the timestamp is an absolute epoch.
                if at > 1_000_000_000 and at < now - lookback_s:
                    continue
                # ubturnlook67: one terminal receipt per body event. Rows written before the logger kept
                # (seq, kind, text) once can carry the same event again (a replayed last-12 window, e.g.
                # 'placed the ball on the bed' seq 75 at 09:31:46 and again at 09:34:39). Her account is built from
                # distinct events: a repeat of a seq-carrying row with the same text is dropped.
                if kind == "event" and row.get("seq") is not None:
                    ek = (row.get("seq"), ev, str(row.get("text") or ""))
                    if ek in seen_events:
                        continue
                    seen_events.add(ek)
                out.append(row)
    except Exception:
        return []
    return out[-200:]


def live_body_rows() -> list[Any]:
    """Every record of the body: live outcomes plus pad arrival/touch/look."""
    rows: list[Any] = []
    try:
        import body_claim_receipts as bcr  # type: ignore
        rows.extend(list(bcr.live_outcomes() or []))
    except Exception:
        try:
            import pad_result  # type: ignore
            rows.extend(list(pad_result.recent_outcomes() or []))
        except Exception:
            pass
    try:
        rows.extend(live_pad_rows())
    except Exception:
        pass
    return rows


def _llm_base() -> str:
    url = (os.environ.get("ASTRA_LLM_URL") or "http://127.0.0.1:8089/v1").strip().rstrip("/")
    return url


def constrained_complete(
    prompt_text: str,
    max_tokens: int = MAX_TOKENS,
    grammar: str | None = None,
    json_schema: dict[str, Any] | None = None,
    fallback: Callable[..., str] | None = None,
    kind: str | None = None,
) -> str:
    """POST a constrained completion to the serving llama.cpp endpoint.

    `kind` is 'grammar' or 'json_schema' (from detect_endpoint_constraints).
    On HTTP failure, `fallback` is used if given.
    """
    kind = kind or detect_endpoint_constraints()
    url = _llm_base() + "/chat/completions"
    body: dict[str, Any] = {
        "messages": [{"role": "user", "content": prompt_text}],
        "temperature": 0,
        "max_tokens": int(max_tokens),
        "stream": False,
    }
    if kind == "json_schema":
        body["json_schema"] = json_schema or CHECK_JSON_SCHEMA
    elif kind == "grammar":
        body["grammar"] = grammar or CHECK_GRAMMAR
    data = json.dumps(body).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    key = os.environ.get("ASTRA_LLM_API_KEY") or os.environ.get("OPENAI_API_KEY") or "sk-local"
    if key:
        headers["Authorization"] = "Bearer " + key
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    _cl_t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            payload = json.loads(resp.read().decode("utf-8", "replace"))
        try:   # llm_calllog: one short line per model call
            import llm_calllog as _cl
            _cl.record("receipt_self_check.constrained_complete", *_cl.usage_of(payload), _cl_t0, kind="self_check")
        except Exception:  # noqa: BLE001
            pass
        choices = payload.get("choices") or []
        if choices:
            msg = (choices[0].get("message") or {}).get("content") or choices[0].get("text") or ""
            return str(msg or "")
        return ""
    except Exception:
        if fallback is not None:
            try:
                return fallback(prompt_text, max_tokens=max_tokens) or ""
            except TypeError:
                return fallback(prompt_text) or ""
        raise


def _call_query(query: Callable[..., str], text_prompt: str, max_tokens: int) -> str:
    """Call query with the constraint the endpoint accepts; fall back to positional only."""
    kind = detect_endpoint_constraints()
    kw: dict[str, Any] = {"max_tokens": max_tokens}
    if kind == "grammar":
        kw["grammar"] = CHECK_GRAMMAR
    elif kind == "json_schema":
        kw["json_schema"] = CHECK_JSON_SCHEMA
    try:
        return query(text_prompt, **kw)
    except TypeError:
        try:
            return query(text_prompt, max_tokens=max_tokens)
        except TypeError:
            return query(text_prompt)


def finalise(
    draft: str,
    receipts: Iterable[Any] | None,
    *,
    query: Callable[..., str] | None = None,
    max_tokens: int = MAX_TOKENS,
    log: Callable[[str, str], None] | None = None,
    outcomes: Iterable[Any] | None = None,
    live_fetch: Callable[[], Iterable[Any]] | None | bool = None,
) -> tuple[str, dict[str, Any]]:
    """Run the self-check. Returns (text to publish, info).

    `query(prompt, max_tokens=N, grammar=..., json_schema=...)` should call
    the same model that wrote the draft, with the constraint the serving
    endpoint accepts. If it is missing, the draft is kept and the skip is
    logged.
    """
    info: dict[str, Any] = {
        "checked": False,
        "skipped": None,
        "ms": 0,
        "max_tokens": max_tokens,
        "tag": token_tag(max_tokens),
        "marks": [],
        "weak": [],
        "rewritten": False,
        "parse_ok": False,
        "constraint": detect_endpoint_constraints(),
    }
    emit = log or _default_log
    if keep_words_on() and int(max_tokens) == MAX_TOKENS:
        max_tokens = check_budget(draft)
        info["max_tokens"] = max_tokens
        info["tag"] = token_tag(max_tokens)
    if keep_words_on():
        info["her_lines"] = list(info.get("her_lines") or []) + split_lines(draft)
    if not _on():
        info["skipped"] = "switch off"
        emit("skipped", "switch off")
        return draft, info
    extra: list[Any] = []
    if live_fetch is not False:
        fetch = live_body_rows if live_fetch is None else live_fetch
        try:
            extra = list(fetch() or [])
        except Exception:
            extra = []
    rows = [r for r in list(outcomes or []) + list(receipts or []) + extra if is_body_row(r)]
    start = last_text_in()
    info["turn_start"] = start.isoformat() if start is not None else None
    pack = pack_receipts(this_turn_rows(rows, turn_start=start) if start is not None else rows)
    info["pack"] = pack
    carrying = live_carrying()
    here = live_place()
    stance = live_pose()
    if keep_words_on():
        _rp = receipt_pose(this_turn_rows(rows, turn_start=start) if start is not None else rows)
        if _rp and stance and _rp != stance:
            emit("disagree", f"pose: the body page reads {stance}, the latest posture receipt says {_rp}; "
                             "pose left unsaid and not used to correct her")
            info["pose_disputed"] = f"{stance} vs {_rp}"
            stance = ""
    info["carrying"] = carrying or None
    info["place"] = here or None
    info["pose"] = stance or None
    state = body_state(rows, carrying=carrying, turn_start=start, place=here, pose=stance)
    def _out(text: str) -> tuple[str, dict[str, Any]]:
        if keep_words_on():
            text = rebuild_from_draft(draft, text, info, state, emit)
        return gated_candidate(text, rows, state, info, emit), info
    summary = body_state_summary(rows, carrying=carrying, state=state, turn_start=start, place=here, pose=stance)
    info["summary"] = summary
    info["state"] = state
    info["rows"] = rows
    look = lookdown_from_rows(this_turn_rows(rows, turn_start=start))
    info["look_down"] = look or "not in this turn's records"
    emit("look-down", info["look_down"])
    for d in state.get("disagreements") or []:
        emit("disagree", d)
        info.setdefault("disagreements", []).append(d)
    if not pack and not summary:
        info["skipped"] = "no body receipts"
        emit("skipped", "no body receipts this turn")
        return _out(draft)
    if not pack and summary:
        pack = summary
        info["pack"] = pack
    emit("summary", summary[:500])
    if query is None:
        info["skipped"] = "no query"
        emit("skipped", "no model query callable")
        return _out(draft)

    if skip_nonbody_on() and body_lines_on():
        # ASTRA_SELF_CHECK_SKIP_NONBODY (Wren for Jasper, 3 Dec 2026): when no line of the draft is a body claim, the
        # model check cannot change a word: scope_to_body_lines demotes every mark it makes to "kept as written", and
        # a check with no weak mark passes the draft. So the 2-4 s model call is skipped (a voice reply waits for it).
        # A draft with even one body-claim line still gets the full check, exactly as before.
        _nb_lines = split_lines(draft)
        if _nb_lines and not any(is_body_claim(_ln) for _ln in _nb_lines):
            info["skipped"] = "no body-claim line"
            emit("skipped", "no line of the draft makes a body claim; the model check could change nothing "
                            "(ASTRA_SELF_CHECK_SKIP_NONBODY)")
            return _out(draft)
    text_prompt = prompt(draft, pack, max_tokens=max_tokens, summary=summary)
    if token_tag(max_tokens) not in text_prompt:
        info["skipped"] = "token tag missing"
        emit("skipped", "token tag missing")
        return _out(draft)

    t0 = time.perf_counter()
    try:
        raw = _call_query(query, text_prompt, max_tokens)
    except Exception as exc:  # noqa: BLE001
        info["ms"] = int((time.perf_counter() - t0) * 1000)
        info["skipped"] = f"query error: {exc}"
        emit("error", f"query failed; falling back to deterministic judgement ({exc})")
        det = deterministic_judge(draft, pack, state)
        return _out(_apply_deterministic(draft, det, info, emit)[0])

    info["ms"] = int((time.perf_counter() - t0) * 1000)
    parsed = parse_check(str(raw or ""), draft)
    info["marks"] = parsed["marks"]
    info["weak"] = parsed["weak"]
    info["parse_ok"] = parsed["parse_ok"]

    if not parsed["parse_ok"]:
        info["skipped"] = "unparseable"
        emit("unchecked", f"unparseable; {info['ms']} ms; {token_tag(max_tokens)}")
        det = deterministic_judge(draft, pack, state)
        return _out(_apply_deterministic(draft, det, info, emit)[0])

    _scoped = scope_to_body_lines(parsed, draft, state, emit)   # ASTRA_SELF_CHECK_BODY_LINES (fix172)
    if _scoped is not None:
        info["checked"] = True
        info["marks"] = parsed["marks"]
        info["weak"] = parsed["weak"]
        info["body_lines_only"] = True
        if _scoped.strip() != (draft or "").strip():
            info["rewritten"] = True
        return _out(_scoped)
    info["checked"] = True
    why = "; ".join(
        f"{m['mark']} line {m['n']}" + (f" ({m['why']})" if m["why"] else "")
        for m in parsed["marks"]
    )
    emit("checked", f"{why}; {info['ms']} ms; {token_tag(max_tokens)}")

    chosen = parsed["rewrite"] if (parsed["weak"] and parsed["rewrite"]) else draft
    if (not parsed["weak"]) and is_checker_verdict(chosen):
        chosen = parsed["rewrite"] or chosen
    reason = contradicts_receipt(parsed["marks"], chosen, draft, state)
    if is_checker_verdict(chosen) and (parsed["weak"] or chosen.strip() != (draft or "").strip() or is_checker_verdict(draft)):
        reason = (reason + "; " if reason else "") + "rewrite is a checker verdict, not a first-person reply"
    if reason:
        info["rejected"] = reason
        emit("rejected", f"contradicts receipt ({reason})")
        # One first-person regeneration when the 8B reword was a verdict.
        if is_checker_verdict(chosen) and query is not None:
            try:
                text_prompt2 = first_person_reword_prompt(draft, pack, max_tokens=max_tokens, summary=summary)
                if token_tag(max_tokens) in text_prompt2:
                    raw2 = _call_query(query, text_prompt2, max_tokens)
                    parsed2 = parse_check(str(raw2 or ""), draft)
                    cand = (parsed2.get("rewrite") or "").strip()
                    why2 = contradicts_receipt(parsed2.get("marks") or [], cand, draft, state)
                    if cand and not is_checker_verdict(cand) and not why2:
                        info["marks"] = parsed2.get("marks") or info["marks"]
                        info["weak"] = parsed2.get("weak") or info["weak"]
                        info["parse_ok"] = parsed2.get("parse_ok") or info["parse_ok"]
                        info["rewritten"] = cand != (draft or "").strip()
                        info["regenerated"] = True
                        emit("reword", cand[:500])
                        return _out(cand)
                    emit("rejected", "first-person regeneration was still not publishable")
            except Exception as exc:  # noqa: BLE001
                emit("error", f"first-person regeneration failed ({exc})")
        det = deterministic_judge(draft, pack, state)
        rewrite = rewrite_from_summary(state)
        det = dict(det)
        det["rewrite"] = rewrite
        det["rewritten"] = bool(rewrite.strip()) and rewrite.strip() != (draft or "").strip()
        if not det["rewritten"] and rewrite.strip():
            # Even if the draft already matched, drop the rejected 8B wording.
            det["rewritten"] = rewrite.strip() != (parsed.get("rewrite") or "").strip()
            if det["rewritten"]:
                det["rewrite"] = rewrite
        if is_checker_verdict(det.get("rewrite") or ""):
            det["rewrite"] = rewrite_from_summary(state)
            det["rewritten"] = bool(det["rewrite"].strip()) and det["rewrite"].strip() != (draft or "").strip()
        return _out(_apply_deterministic(draft, det, info, emit, after_weak=True)[0])

    if parsed["weak"] and parsed["rewrite"] and parsed["rewrite"].strip() != (draft or "").strip():
        if is_checker_verdict(parsed["rewrite"]):
            det = deterministic_judge(draft, pack, state)
            rewrite = rewrite_from_summary(state)
            det = dict(det)
            det["rewrite"] = rewrite
            det["rewritten"] = bool(rewrite.strip()) and rewrite.strip() != (draft or "").strip()
            emit("rejected", "reword was a checker verdict, not a first-person reply")
            return _out(_apply_deterministic(draft, det, info, emit, after_weak=True)[0])
        info["rewritten"] = True
        emit("reword", parsed["rewrite"][:500])
        return _out(parsed["rewrite"])
    if parsed["weak"] and not parsed["rewrite"]:
        det = deterministic_judge(draft, pack, state)
        return _out(_apply_deterministic(draft, det, info, emit, after_weak=True)[0])
    emit("passed", "every marked line was supported, or the rewrite was unchanged")
    return _out(draft)


def _apply_deterministic(draft, det, info, emit, after_weak=False):
    info["marks"] = det["marks"] or info.get("marks") or []
    info["weak"] = det["weak"]
    rows = info.get("rows") if isinstance(info, dict) else None
    if det["rewritten"]:
        text = str(det.get("rewrite") or "").strip()
        if is_checker_verdict(text):
            text = rewrite_from_summary(info.get("state") or {}, outcomes=rows) if info.get("state") else ""
            if not text or is_checker_verdict(text):
                emit("kept", "deterministic rewrite was a verdict; falling back")
                return gated_candidate(draft, rows, info.get("state"), info, emit), info
            det = dict(det)
            det["rewrite"] = text
        info["rewritten"] = True
        emit("reword", det["rewrite"][:500])
        return gated_candidate(det["rewrite"], rows, info.get("state"), info, emit), info
    if after_weak:
        emit("kept", "marks were weak; deterministic judgement kept her words")
    else:
        emit("kept", "unparseable; deterministic judgement found no weak lines")
    return gated_candidate(draft, rows, info.get("state"), info, emit), info


def skip_repeat_regen(info: dict[str, Any] | None) -> bool:
    """A checked rewrite is the published account.

    A later 'this repeats an earlier reply' generation must not throw it
    away. Sharing words with an earlier answer is expected once the
    receipts have been written down honestly.
    """
    return bool(info and info.get("rewritten"))


def accept_later(
    checked: str,
    info: dict[str, Any] | None,
    later: str | None,
    receipts: Iterable[Any] | None,
    *,
    query: Callable[..., str] | None = None,
    **finalise_kw: Any,
) -> tuple[str, dict[str, Any]]:
    """A later generation may replace the draft only through this gate.

    Empty or unchanged later text keeps the checked draft. Any other later
    text is run through finalise before it can ship; an unchecked later
    draft never replaces a rewrite. Returns (text to publish, info).
    """
    kept = info or {
        "checked": False,
        "skipped": None,
        "ms": 0,
        "marks": [],
        "weak": [],
        "rewritten": False,
        "parse_ok": False,
    }
    later_s = later if isinstance(later, str) else ""
    checked_s = checked if isinstance(checked, str) else ""
    if not later_s.strip() or later_s.strip() == checked_s.strip():
        return checked_s, kept
    return finalise(later_s, receipts, query=query, **finalise_kw)


# ---- ASTRA_SELF_CHECK_BODY_LINES (fix172, Wren for Jasper, 30 Nov 2026; "1" = on, anything else = as before) ----
# Live 29 Nov 2026 19:32: Jasper asked "would you like to remember the faces of the people you meet?". Her draft
# answered it; the checker marked the answer line "contradicted" because she was holding nothing, and the reword
# (grounded only in the body state) replaced the whole reply with "I lie here on the garden path...". The receipts
# can only judge body claims (where she is, her pose, what she holds, touches, moves or sees the colour of). With the
# switch on, a weak mark on a line that makes no body claim is set back to supported (logged), and those lines are
# never reworded: if no body line is weak her words ship as written; if some are, only those lines are replaced by
# the deterministic body account, in place, and every other line is kept verbatim. Drafts with no non-body line,
# unparseable replies and the claim-match gate behave exactly as before.
_BODY_CLAIM = re.compile(
    r"\b(?:stand(?:s|ing)?|stood|sit(?:s|ting)?|sat|lie|lies|lying|lay|laid|kneel\w*|crouch\w*|walk\w*|"
    r"step(?:s|ped|ping)?|turn(?:s|ed|ing)?|mov(?:e|es|ed|ing)|reach\w*|hold(?:s|ing)?|held|carry\w*|carri\w*|"
    r"pick(?:s|ed|ing)?|plac(?:e|es|ed|ing)|put(?:s|ting)?|drop(?:s|ped|ping)?|grip\w*|grab\w*|grasp\w*|"
    r"touch\w*|let go|releas\w*|hand|hands|arm|arms|fingers?|feet|foot|legs?|knees?|"
    r"bed|desk|path|garden|ball|cube|table|chair|floor|ground|grass|door|window|wall|shelf|"
    r"beside|toward|towards|metres?|meters?|looked (?:at|down|up)|look(?:ing)? (?:at|down|up)|"
    r"red|blue|green|yellow|orange|purple|pink|white|black|grey|gray|brown)\b",
    re.I,
)


def body_lines_on() -> bool:
    return os.environ.get("ASTRA_SELF_CHECK_BODY_LINES", "0").strip() == "1"


def skip_nonbody_on() -> bool:
    """ASTRA_SELF_CHECK_SKIP_NONBODY (default "1" = on, "0" = as before): see finalise()."""
    return os.environ.get("ASTRA_SELF_CHECK_SKIP_NONBODY", "1").strip() != "0"


def own_body_on() -> bool:
    """ASTRA_OWN_BODY_LINES (Wren for Jasper, 1 Dec 2026 20:5x; default "1" = on, "0" = as before)."""
    return os.environ.get("ASTRA_OWN_BODY_LINES", "1").strip() != "0"


def is_body_claim(line: str) -> bool:
    """True when the line says something the body receipts can judge.

    Switch on: only a sentence really about her own body or the things in her room (body_claim_receipts.
    is_body_sentence). Live 20:48:35: the bare word list called a sentence about COMPUTE "steps" a body claim, and
    the canned body account replaced it."""
    if own_body_on():
        try:
            import body_claim_receipts as _bcr  # noqa: PLC0415
            return _bcr.is_body_sentence(str(line or ""))
        except Exception:  # noqa: BLE001
            pass
    return bool(_BODY_CLAIM.search(str(line or "")))


_CH = {
    "pose": re.compile(r"\b(?:stand\w*|stood|sit\w*|sat|lie|lies|lying|lay|kneel\w*|knelt|crouch\w*|pose|posture)\b", re.I),
    "place": re.compile(r"\b(?:at|in|on|by|beside|near|toward|towards)\s+(?:the\s+|my\s+)?(?:\w+\s+){0,3}?(?:room|bed|desk|chair|"
                        r"floor|door|window|wall|shelf|garden|path|corner|outside|table|lamp|bedroom)\b|\bwhere I am\b", re.I),
    "hold": re.compile(r"\b(?:hold\w*|held|carry\w*|carri\w*|hands?|grip\w*|empty|nothing in)\b", re.I),
    "act": re.compile(r"\b(?:pick\w*|placed|put|drop\w*|let go|releas\w*|took|take|grab\w*|lift\w*|set \w+ down)\b", re.I),
    "move": re.compile(r"\b(?:walk\w*|step\w*|turn\w*|mov\w*|went|arriv\w*|reach\w*|look\w*|fac\w*)\b", re.I),
    "colour": re.compile(r"\b(?:red|blue|green|yellow|orange|purple|pink|white|black|grey|gray|brown|colou?r)\b", re.I),
}


def _channels(text: str) -> set[str]:
    t = str(text or "")
    return {k for k, rx in _CH.items() if rx.search(t)}


def correction_for(line: str, account: Iterable[str]) -> list[str]:
    """The account sentences that correct THIS line: only the facts it spoke about (pose/place, holding, actions,
    colour, movement), never the whole canned body account."""
    want = _channels(line)
    if not want:
        return []
    return [a for a in account if a and (_channels(a) & want)]


def _replace_weak_lines(lines: list[str], weak: set[int], account: list[str], present: set[str],
                        emit: Callable[[str, str], None] | None) -> dict[int, str]:
    """Own-body: each weak body line of hers -> the correction of that line only ('' = taken out, logged)."""
    out: dict[int, str] = {}
    used: set[str] = set(present)
    for i in sorted(weak):
        corr = [a for a in correction_for(lines[i], account) if _norm(a) not in used]
        for a in corr:
            used.add(_norm(a))
        out[i] = " ".join(corr)
        if emit:
            emit("corrected", f"her body line taken out: '{lines[i].strip()[:200]}'"
                 + (f"; corrected to: '{out[i][:200]}'" if out[i] else "; nothing put in its place"))
    return out


def scope_to_body_lines(parsed: dict[str, Any], draft: str, state: dict[str, Any] | None,
                        emit: Callable[[str, str], None]) -> str | None:
    """Switch on: return the text to publish when marks hit non-body lines, else None (normal path).

    Mutates parsed["marks"]/parsed["weak"] so the caller logs what was actually judged."""
    if not body_lines_on() or not parsed.get("weak"):
        return None
    lines = split_lines(draft)
    if not lines:
        return None
    non_body = [i for i, ln in enumerate(lines) if not is_body_claim(ln)]
    if not non_body:
        return None            # every line is a body claim: the check runs exactly as before
    demoted, weak_body = [], set()
    for m in parsed["marks"]:
        if m.get("mark") not in {"contradicted", "unsupported"}:
            continue
        try:
            n = int(str(m.get("n") or "").strip())
        except ValueError:
            continue
        if not 1 <= n <= len(lines):
            continue
        if is_body_claim(lines[n - 1]):
            weak_body.add(n - 1)
        else:
            demoted.append(n)
            m["why"] = (m.get("why") or "") + " [not a body claim: kept as written]"
            m["mark"] = "supported"
    parsed["weak"] = [m for m in parsed["marks"] if m["mark"] in {"contradicted", "unsupported"}]
    if keep_words_on() and weak_body:
        weak_body = _confirmed(weak_body, lines, state, "", None, emit)
    if not demoted:
        return None
    emit("scoped", f"line(s) {', '.join(str(n) for n in demoted)} make no body claim; the receipts cannot "
                   f"judge them, so they are kept as written (ASTRA_SELF_CHECK_BODY_LINES)")
    if not weak_body:
        emit("passed", "no body claim was weak; her words are kept")
        return draft
    account = ""
    try:
        account = rewrite_from_summary(state or {}).strip()
    except Exception:  # noqa: BLE001
        account = ""
    out, placed = [], False
    if own_body_on():
        repl = _replace_weak_lines(lines, weak_body, split_lines(account), {_norm(l) for l in lines}, emit)
        for i, ln in enumerate(lines):
            out.append(repl[i] if i in weak_body else ln)
        text = " ".join(x for x in out if x).strip()
        if not text:
            return None
        emit("reword", "her body line(s) corrected in place: " + text[:480])
        return text
    for i, ln in enumerate(lines):
        if i in weak_body:
            if not placed and account:
                out.append(account)
            placed = True
            continue
        out.append(ln)
    text = " ".join(x for x in out if x).strip()
    if not text:
        return None
    emit("reword", "body line(s) only: " + text[:480])
    return text


# ---- ASTRA_SELF_CHECK_KEEP_WORDS (Wren for Jasper, 1 Dec 2026; default "1" = on, "0" = as before) ----
# Live 1 Dec 18:52 and 18:53: two replies to Wren shipped only as "I am standing at the middle of the room. I'm not
# holding anything now." At 18:52 the check's JSON was cut off by max_tokens=256 ("unchecked: unparseable"), so the
# deterministic judge swapped the WHOLE draft for rewrite_from_summary. At 18:53 scope_to_body_lines kept her words
# ("passed ... her words are kept"), then gated_candidate rejected the whole text as a "checker verdict" and swapped it
# for the same body line. Every whole-text swap in this module had the same shape: one weak line (or a filter hit on
# her own words, or a missing take/place mention) and her entire reply was replaced. With this switch on:
#   - the checker may correct a body line the receipts contradict, in place, and logs what it took out (flag);
#   - every other sentence she wrote ships exactly as written; a reword that dropped her lines is rebuilt from her draft;
#   - her own sentences are never judged as "checker verdicts" (only text the checker wrote can be one);
#   - a missing take/place is added as one sentence, not by replacing her reply;
#   - repeated body sentences are said once;
#   - the check gets a token budget sized to the draft (check_budget), so its JSON is not cut off;
#   - if the body page's pose and this turn's latest posture receipt disagree, no pose is asserted or used to correct her.
# A candidate made only of body lines (no line of hers outside the body) runs exactly as before.
TOKEN_CAP = 1024


def keep_words_on() -> bool:
    return os.environ.get("ASTRA_SELF_CHECK_KEEP_WORDS", "1").strip() != "0"


def check_budget(draft: str, base: int = MAX_TOKENS) -> int:
    """max_tokens for the check: room for one mark per sentence plus a full rewrite of the draft."""
    try:
        cap = int(os.environ.get("ASTRA_SELF_CHECK_TOKEN_CAP", str(TOKEN_CAP)))
    except ValueError:
        cap = TOKEN_CAP
    d = str(draft or "")
    n = len(split_lines(d))
    est = (40 + 34 * n + len(d) / 3.2) * 1.25
    return int(max(int(base), min(cap, int(est))))


_SEP = re.compile(r"((?<=[.!?])\s+|\n+)")


def _norm(line: str) -> str:
    t = _plain_quotes(str(line or "")).lower()
    t = re.sub(r"[^a-z0-9' ]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def _pieces(text: str) -> list[str]:
    """Sentences and the separators between them, so a rejoin keeps her layout."""
    return _SEP.split(str(text or "").strip())


def _join(pieces: list[str]) -> str:
    out: list[str] = []
    for p in pieces:
        if p is None:
            continue
        if _SEP.fullmatch(p or "") or (p == ""):
            if out and not _SEP.fullmatch(out[-1]):
                out.append(p if p else " ")
            continue
        out.append(p)
    while out and _SEP.fullmatch(out[-1]):
        out.pop()
    return "".join(out).strip()


def dedupe_body_sentences(text: str) -> str:
    """A body sentence said twice is said once. Her other sentences are never touched."""
    pieces = _pieces(text)
    seen: set[str] = set()
    changed = False
    for i, p in enumerate(pieces):
        if _SEP.fullmatch(p or "") or not str(p).strip():
            continue
        if not is_body_claim(p):
            continue
        k = _norm(p)
        if k and k in seen:
            pieces[i] = None  # type: ignore[call-overload]
            changed = True
        seen.add(k)
    return _join(pieces) if changed else str(text or "")


def _own_set(info: dict[str, Any] | None) -> set[str]:
    return {_norm(x) for x in ((info or {}).get("her_lines") or []) if str(x).strip()}


def _has_own_lines(text: str, info: dict[str, Any] | None) -> bool:
    her = _own_set(info)
    return bool(her) and any(_norm(l) in her for l in split_lines(text))


_RECEIPT_POSE = re.compile(
    r"\bposture\s+(lying|sitting|standing|kneeling|crouching)\b|"
    r"^\s*hold\s+[^:]{1,30}:\s*(lying|sitting|standing|kneeling|crouching)\b",
    re.I,
)


def receipt_pose(rows: Iterable[Any] | None) -> str:
    """The pose named by the latest completed posture receipt in these rows, or ''."""
    found = ""
    for r in list(rows or []):
        if not isinstance(r, dict):
            continue
        if str(r.get("outcome") or "done").lower() not in {"done", "ok", "success", ""}:
            continue
        m = _RECEIPT_POSE.search(_said(r))
        if m:
            found = (m.group(1) or m.group(2) or "").lower()
    return found


def _account_lines(receipts: Iterable[Any] | None, state: dict[str, Any] | None) -> list[str]:
    try:
        acct = _claim_safe_rewrite(rewrite_from_summary(state or {}, outcomes=receipts), receipts, state)
    except Exception:  # noqa: BLE001
        return []
    return [a for a in split_lines(acct) if a and a != "The receipts do not support that claim."]


def rebuild_from_draft(draft: str, candidate: str, info: dict[str, Any] | None,
                       state: dict[str, Any] | None, emit: Callable[[str, str], None] | None = None) -> str:
    """A reword may change her weak body lines; it may not drop her other lines. Restore them from the draft."""
    cand = str(candidate or "")
    d = str(draft or "")
    lines = split_lines(d)
    if not lines or cand.strip() == d.strip():
        return candidate
    if not [l for l in lines if not is_body_claim(l)]:
        return candidate                      # all-body draft: the reword runs as before
    cand_lines = split_lines(cand)
    cn = {_norm(c) for c in cand_lines}
    missing = [l for l in lines if not is_body_claim(l) and _norm(l) not in cn]
    if not missing:
        return candidate
    weak_idx: set[int] = set()
    for m in (info or {}).get("weak") or []:
        try:
            n = int(str(m.get("n") or "").strip())
        except (ValueError, AttributeError):
            continue
        if 1 <= n <= len(lines) and is_body_claim(lines[n - 1]):
            weak_idx.add(n - 1)
    weak_idx = _confirmed(weak_idx, lines, state, (info or {}).get("pack") or "", (info or {}).get("rows"), emit)
    dn = {_norm(l) for l in lines}
    acct = []
    if weak_idx:
        try:
            acct = [a for a in split_lines(rewrite_from_summary(state or {})) if _norm(a) not in dn]
        except Exception:  # noqa: BLE001
            acct = []
    if weak_idx and not acct:
        acct = [c for c in cand_lines if is_body_claim(c) and _norm(c) not in dn and not is_checker_verdict(c)]
    pieces = _pieces(d)
    idx, placed, out = 0, False, []
    per_line = _replace_weak_lines(lines, weak_idx, acct, dn, None) if (own_body_on() and weak_idx) else None
    for p in pieces:
        if _SEP.fullmatch(p or "") or not str(p).strip():
            out.append(p)
            continue
        if per_line is not None and idx in weak_idx:
            if emit:
                emit("corrected", f"body line taken out: '{p.strip()[:160]}'"
                     + (f"; corrected to: '{per_line[idx][:160]}'" if per_line[idx] else "; nothing put in its place"))
            if per_line[idx]:
                out.append(per_line[idx])
            idx += 1
            continue
        if idx in weak_idx:
            if emit:
                emit("corrected", f"body line taken out: '{p.strip()[:160]}'")
            if not placed and acct:
                out.append(" ".join(acct))
            placed = True
        else:
            out.append(p)
        idx += 1
    text = dedupe_body_sentences(_join(out))
    if emit:
        emit("kept", f"her words kept: {len(missing)} line(s) the reword had dropped are back as she wrote them"
                     + (f"; weak body line(s) {', '.join(str(i + 1) for i in sorted(weak_idx))} corrected in place"
                        if weak_idx else ""))
    if info is not None:
        info["words_kept"] = True
        info["rewritten"] = text.strip() != d.strip()
    return text or d


def _gate_lines(text: str, receipts: Iterable[Any] | None, state: dict[str, Any] | None,
                info: dict[str, Any] | None, emit: Callable[[str, str], None] | None) -> str | None:
    """Line-scoped claim-match. None = no line outside the body: the caller's whole-text gate runs as before."""
    out = str(text or "")
    if not out.strip() or is_canned_fallback(out):
        return None
    lines = split_lines(out)
    if not [l for l in lines if not is_body_claim(l)]:
        return None
    her = _own_set(info)
    rows = list(receipts or []) or _receipts_from_state(state)
    pieces = _pieces(out)
    flagged: list[tuple[int, str, str]] = []
    for i, p in enumerate(pieces):
        if _SEP.fullmatch(p or "") or not str(p).strip():
            continue
        if _norm(p) not in her and is_checker_verdict(p):
            flagged.append((i, p, "checker verdict"))
            continue
        if is_body_claim(p):
            try:
                why = claim_receipt_block(p, rows, state)
            except Exception:  # noqa: BLE001
                why = ""
            if why:
                flagged.append((i, p, why))
    acct: list[str] = []
    if flagged and any(w != "checker verdict" for _i, _p, w in flagged):
        acct = _account_lines(receipts, state)
    placed = False
    present = {_norm(x) for x in lines}
    for i, p, why in flagged:
        if emit:
            emit("corrected", f"line taken out ({why}): '{p.strip()[:160]}'")
        repl = ""
        if why != "checker verdict" and own_body_on():
            new = [a for a in correction_for(p, acct) if _norm(a) not in present]
            present.update(_norm(a) for a in new)
            repl = " ".join(new)
        elif why != "checker verdict" and not placed:
            new = [a for a in acct if _norm(a) not in present]
            repl = " ".join(new)
            placed = True
        pieces[i] = repl if repl else None  # type: ignore[call-overload]
    joined = _join(pieces)
    miss = dropped_receipt(joined, state) if joined.strip() else ""
    if miss and own_body_on() and not any(is_body_claim(l) for l in lines):
        # A reply that says nothing about her body gets no body sentence added to it (live 20:48:35).
        if emit:
            emit("kept", f"{miss}: her reply is not about her body, so no body sentence was added")
        miss = ""
    if miss:
        acct = acct or _account_lines(receipts, state)
        have = {_norm(x) for x in split_lines(joined)}
        add = [a for a in acct if (_SAYS_GRIP.search(a) or _SAYS_PLACE.search(a)) and _norm(a) not in have]
        if add:
            joined = (joined.rstrip() + " " + " ".join(add)).strip()
            if emit:
                emit("added", f"{miss}: one sentence added, her words kept: " + " ".join(add)[:200])
    final = dedupe_body_sentences(joined)
    if not final.strip():
        return None
    if final.strip() == out.strip():
        return str(text or "")
    if info is not None:
        info["rewritten"] = True
        info["words_kept"] = True
        if flagged:
            info["claim_gated"] = True
            prev = str(info.get("rejected") or "")
            info["rejected"] = (prev + "; " if prev else "") + "; ".join(w for _i, _p, w in flagged)
    if emit:
        kept_n = len([l for l in split_lines(final) if _norm(l) in present])
        emit("kept", f"line-scoped claim-match: {len(flagged)} line(s) corrected, {kept_n} of her line(s) kept as written")
    return final


def _confirmed(idx: set[int], lines: list[str], state: dict[str, Any] | None, pack: str,
               rows: Iterable[Any] | None, emit: Callable[[str, str], None] | None) -> set[int]:
    """Keep-words: a body line the model marked weak is replaced only when the records agree (the deterministic
    judge or claim-match flags that line). A model-only mark is logged and the line ships as she wrote it.
    Live 19:23:45: the model marked 'I'm not holding anything now.' contradicted by 'Now holding: nothing'."""
    out: set[int] = set()
    for i in sorted(idx):
        line = lines[i]
        why = ""
        try:
            det = deterministic_judge(line, pack, state)
            if det.get("weak"):
                why = det["weak"][0].get("why") or "records disagree"
        except Exception:  # noqa: BLE001
            why = ""
        if not why:
            try:
                why = claim_receipt_block(line, list(rows or []) or _receipts_from_state(state), state)
            except Exception:  # noqa: BLE001
                why = ""
        if why:
            out.add(i)
        elif emit:
            emit("kept", f"model marked line {i + 1} weak but the records agree with it; kept as written: '{line[:120]}'")
    return out
