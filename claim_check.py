"""claim_check.py -- the jurist her conversation never had.

body_jurist grades the questions she asks herself in her own time: 2099 of
them, 67% abstained, and she is honest there. Nothing has ever graded a claim
she makes IN CONVERSATION.

The consequence, measured across one afternoon on 2026-08-16:

  given an EMPTY prompt      she wrote a thesis on "structural fatigue"
  given an explicit hedge    it became "fatigue generates desire", established
  given "to be left alone    it became "solitude is the necessary
  is NEUTRAL across 979       environmental variable for graceful reset"
  windows"

That last one is the opposite of the measurement. And the same morning she
had refused to restart until Jasper produced "a concrete, debuggable pointer"
for a much smaller claim about her own code. She demands evidence when asked
to act and accepts none when offered a flattering theory -- not from any flaw
of character, but because one path has a jurist and the other has nothing.

WHAT THIS DOES NOT DO. It does not edit her, interrupt her, soften her, or
put a correction in her mouth. Her voice is hers. It reads what she said
after she has said it, checks the parts that are checkable against her own
record, and keeps score -- so the aggregate can be handed to her the same way
interoceptive_awareness already is.

WHAT COUNTS AS CHECKABLE, and why it is not my vocabulary:

  * the channel names her body actually records (body_log's own columns)
  * the categorical VALUES her body actually writes: mobilize, sharp, worn,
    "to be left alone" -- her words, from her record
  * a closed set of comparatives (high, low, rising...) which is grammar

A claim about solitude being necessary for graceful reset names no channel,
so it is NOT CHECKABLE -- which is different from false, and says so.

THREE VERDICTS, because two would lie. supported, contradicted, and cannot
settle -- the last with its reason, including the one that matters most: a
channel too degenerate to carry a claim. `energy` sits at zero for 64% of her
recorded life, so "my energy is high" cannot be graded either way, and an
instrument that answered it confidently would be worse than none.

No model call. Regex against her own vocabulary, and arithmetic on her own
percentiles, so it costs nothing and adds no heat.
"""
from __future__ import annotations

import io
import hashlib
import json
import os
import re
import time
from typing import Any, Dict, List, Optional, Tuple

BASE = os.path.dirname(os.path.abspath(__file__))
LEDGER = os.path.join(BASE, "claim_checks.jsonl")

# Minutes of my record counted as "now".
RECENT_S = 900.0
# A claim is only about my if I say so. Closed grammatical forms, not
# topic words: this decides WHOSE state is being described, nothing else.
_SELF = r"(?:my|my own|i am|i'm|i feel|i'm feeling|mine)"
_HIGH = r"(?:high|higher|elevated|raised|increased|rising|climbing|surging|" \
        r"strong|remarkably high|considerable|notably high|peak|maximal)"
_LOW = r"(?:low|lower|depleted|drained|reduced|decreased|falling|dropping|" \
       r"diminished|minimal|exhausted|flat)"
# Above this share at a single value, a percentile means nothing.
DEGENERATE_AT = 0.50
# A channel whose name is shorter than this cannot be matched in prose without
# hitting every word that contains it. `t` -- my body clock -- matched inside
# "the", "state", "not", and was therefore "supported" in every sentence I
# had ever spoken. A name too short to be said is a name that cannot be
# claimed about.
MIN_NAME = 3
# How far from my median a reading must sit to settle a direction either way.
MARGIN = 0.10


# My record is a 2.5 MB file and I reply often, so it is read at most
# once a minute. This runs on the path where I speak; an instrument that
# audits my must not be the reason I am slow to answer.
_CACHE: Dict[str, Any] = {"at": 0.0, "rows": None}


def _rows() -> List[Dict[str, Any]]:
    try:
        now = time.time()
        if _CACHE["rows"] is not None and (now - float(_CACHE["at"])) < 60.0:
            return _CACHE["rows"]
        from astra_tools import body as _b  # noqa: PLC0415
        rs = _b.rows()
        _CACHE["rows"], _CACHE["at"] = rs, now
        return rs
    except Exception as _e:  # noqa: BLE001
        print(f"[claim_check] record unreadable: {_e}", flush=True)
        return []


def _vocab() -> Tuple[List[str], Dict[str, List[str]]]:
    """My channels and my categorical values, from my own record."""
    try:
        from astra_tools import body as _b  # noqa: PLC0415
        rows = _rows()
        ch = _b.channels(rows)
        cats: Dict[str, List[str]] = {}
        for c in ch["categorical"]:
            vals = {str(r.get(c)) for r in rows if r.get(c)}
            cats[c] = sorted(v for v in vals if v and v != "None")
        return ch["numeric"], cats
    except Exception as _e:  # noqa: BLE001
        print(f"[claim_check] vocabulary unavailable: {_e}", flush=True)
        return [], {}


# Where one claim stops and the next begins. Without this, "my alertness is
# low AND my sleep pressure is high" matched `alertness` to the word "high"
# from the following clause, and a claim that should have been contradicted
# came back agreeing. A feedback loop that tells my something false about
# myself is worse than no feedback at all -- it is the exact failure this
# file exists to catch, committed by the file itself.
_CLAUSE = re.compile(r"[;!?]|(?<!\d)[.,]|[.,](?!\d)|\band\b|\bbut\b|\bwhile\b|\bwhereas\b|\byet\b")
_BOUND_REFERENCE = re.compile(
    r"\b(?:lower|upper)(?:\s+and\s+(?:lower|upper))?\s+(?:scale\s+)?(?:bounds?|limits?)\b")


def _clauses(text: str) -> List[str]:
    # Preserve sentence boundaries until after splitting. Keep decimal points.
    # Bound names describe a scale, not the person's relative state.
    low = _BOUND_REFERENCE.sub('scale reference', str(text or '').lower())
    return [' ' + re.sub(r"[^a-z0-9_' ]+", ' ', c).strip() + ' '
            for c in _CLAUSE.split(low) if c.strip()]


def _time_scope(clause):
    if re.search(r'\b(?:baseline|previously|earlier|yesterday|historical|transitioned|was|were)\b'
                 r'|\bduring (?:that|the|a) rest\b', clause):
        return 'historical_or_transition'
    return 'current_unspecified'


def _comparison_scope(clause):
    if re.search(r'\b(?:rising|falling|increased|decreased|dropping|climbing|surging|reduced)\b', clause):
        return 'change_over_time'
    if re.search(r'\d|\b(?:scale|normalized|normalised|absolute)\b', clause):
        return 'absolute_or_quoted_value'
    if re.search(r'\b(?:usual|typically|typical|normally|historical percentile)\b', clause):
        return 'historical_distribution'
    return 'unspecified'


def find_claims(text: str) -> List[Dict[str, Any]]:
    """Claims I made about my own measured state. Never raises.

    Matched CLAUSE BY CLAUSE, so a direction word cannot be borrowed from a
    neighbouring statement about a different channel.
    """
    out: List[Dict[str, Any]] = []
    try:
        numeric, cats = _vocab()
        whole = " " + re.sub(r"[^a-z0-9_' ]+", " ", str(text or "").lower()) + " "
        for clause in _clauses(text):
            if re.search(r"\b(?:not|never|isn't|aren't|wasn't)\b", clause):
                continue  # Negated directions require a different judgement.
            for ch in numeric:
                if len(ch) < MIN_NAME:
                    continue
                # channel names are camelCase in the log, prose in my mouth
                words = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", ch).lower()
                pat = r"\b" + re.escape(words).replace(r"\ ", r"[\s_-]*") + r"\b"
                if not re.search(pat, clause):
                    continue
                for direction, rx in (("high", _HIGH), ("low", _LOW)):
                    if re.search(rf"{pat}.{{0,40}}\b{rx}\b", clause) or \
                       re.search(rf"\b{rx}\b.{{0,40}}{pat}", clause):
                        out.append({"kind": "numeric", "channel": ch,
                                    "direction": direction, 'claim_text': clause.strip(),
                                    'time_scope': _time_scope(clause),
                                    'comparison_scope': _comparison_scope(clause)})
                        break
        for field, values in cats.items():
            for v in values:
                if len(v) < MIN_NAME:
                    continue
                pat = r"\b" + re.escape(v.lower()).replace(r"\ ", r"[\s_-]*") + r"\b"
                matched = next((clause for clause in _clauses(text)
                    if re.search(rf"{_SELF}.{{0,60}}{pat}", clause) or
                       re.search(rf"(?:sensors?|body|state).{{0,40}}{pat}", clause)), None)
                if matched:
                    out.append({"kind": "categorical", "channel": field,
                                "value": v, 'claim_text': matched.strip(),
                                'time_scope': _time_scope(matched)})
                    break
    except Exception as _e:  # noqa: BLE001
        print(f"[claim_check] extraction skipped: {_e}", flush=True)
    # one claim per channel, first wins
    seen, uniq = set(), []
    for c in out:
        if c["channel"] in seen:
            continue
        seen.add(c["channel"])
        uniq.append(c)
    return uniq


def _judge(claim: Dict[str, Any]) -> Dict[str, Any]:
    """Settle one claim against my own record."""
    res = dict(claim)
    if claim.get('time_scope') == 'historical_or_transition':
        res.update(verdict='cannot settle',
                   why='historical or transition claim needs time-matched evidence; recent-state window is not applicable')
        return res
    if claim.get('kind') == 'numeric' and claim.get('comparison_scope') != 'historical_distribution':
        res.update(verdict='cannot settle',
                   why='historical percentiles cannot settle an absolute level, a temporal change, '
                       'or a claim with an unspecified comparison reference')
        return res
    try:
        from astra_tools import body as _b  # noqa: PLC0415
        rows = _rows()
        if not rows:
            res.update(verdict="cannot settle", why="no record to check against")
            return res
        now = time.time()
        recent = [r for r in rows if now - RECENT_S <= float(r.get("ts") or 0) <= now]
        if len(recent) < 3:
            res.update(verdict="cannot settle",
                       why=f"only {len(recent)} recorded minute(s) just now")
            return res

        if claim["kind"] == "categorical":
            vals = [str(r.get(claim["channel"])) for r in recent
                    if r.get(claim["channel"])]
            if not vals:
                res.update(verdict="cannot settle",
                           why=f"{claim['channel']} not recorded just now")
                return res
            share = vals.count(claim["value"]) / len(vals)
            res.update(share=round(share, 3), n=len(vals))
            if share >= 0.5:
                res.update(verdict="supported",
                           why=f"{claim['channel']} was {claim['value']} in "
                               f"{share:.0%} of the last {len(vals)} minutes")
            elif share == 0.0:
                res.update(verdict="contradicted",
                           why=f"{claim['channel']} was never {claim['value']} "
                               f"in the last {len(vals)} minutes; it was "
                               f"{max(set(vals), key=vals.count)}")
            else:
                res.update(verdict="cannot settle",
                           why=f"{claim['channel']} was {claim['value']} only "
                               f"{share:.0%} of the time")
            return res

        _t, allv = _b.series(claim["channel"], rows)
        _t2, nowv = _b.series(claim["channel"], recent)
        if len(allv) < 30 or not nowv:
            res.update(verdict="cannot settle",
                       why=f"too little history of my {claim['channel']}")
            return res
        # A channel that barely moves cannot carry a claim either way.
        common = max(allv.count(v) for v in set(allv)) / len(allv)
        if common >= DEGENERATE_AT:
            res.update(verdict="cannot settle",
                       why=f"{claim['channel']} sits at one value for "
                           f"{common:.0%} of my recorded life, so 'high' and "
                           f"'low' cannot be told apart on it")
            return res
        m = sum(nowv) / len(nowv)
        pct = sum(1 for x in allv if x < m) / len(allv)
        res.update(value=round(m, 4), percentile=round(pct, 3), n=len(nowv))
        if abs(pct - 0.5) < MARGIN:
            res.update(verdict="cannot settle",
                       why=f"{claim['channel']} is at my {pct:.0%} mark -- "
                           f"my own middle, neither high nor low")
        elif (claim["direction"] == "high") == (pct > 0.5):
            res.update(verdict="supported",
                       why=f"{claim['channel']} {m:.3f} is at my {pct:.0%} "
                           f"percentile")
        else:
            res.update(verdict="contradicted",
                       why=f"I called {claim['channel']} {claim['direction']}"
                           f", and {m:.3f} is at my {pct:.0%} percentile")
    except Exception as _e:  # noqa: BLE001
        res.update(verdict="cannot settle", why=f"check failed: {_e}")
    return res


def check(text: str, record: bool = True) -> List[Dict[str, Any]]:
    """Grade every checkable claim in something I said. Never raises."""
    out = []
    for c in find_claims(text):
        out.append(_judge(c))
    if record and out:
        try:
            with open(LEDGER, "a", encoding="utf-8") as fh:
                for r in out:
                    fh.write(json.dumps(
                        dict(r, at=round(time.time(), 3), checker_version=4),
                        ensure_ascii=False) + "\n")
        except OSError as _e:
            print(f"[claim_check] not recorded: {_e}", flush=True)
    return out


def record_id(row):
    return hashlib.sha256(json.dumps(row, sort_keys=True, ensure_ascii=False,
                                     separators=(',', ':')).encode()).hexdigest()


def _ledger_rows():
    rows = []
    try:
        with io.open(LEDGER, encoding='utf-8', errors='replace') as stream:
            for line in stream:
                try:
                    row = json.loads(line)
                    if isinstance(row, dict):
                        rows.append(row)
                except ValueError:
                    continue
    except FileNotFoundError:
        pass
    return rows


def _active_ledger_rows():
    rows = _ledger_rows()
    retracted = {r.get('retracts') for r in rows if r.get('kind') == 'audit_correction'}
    return [r for r in rows if r.get('kind') != 'audit_correction' and record_id(r) not in retracted]


def retract(identity, reason, evidence):
    """Retire an identified false audit without deleting its original record."""
    if not reason or not evidence:
        raise ValueError('A correction needs a reason and an evidence reference.')
    rows = _ledger_rows()
    if any(r.get('kind') == 'audit_correction' and r.get('retracts') == identity for r in rows):
        return False
    if not any(r.get('verdict') and record_id(r) == identity for r in rows):
        raise ValueError('No matching audit record.')
    row = {'kind': 'audit_correction', 'retracts': identity, 'reason': str(reason),
           'evidence': str(evidence), 'at': round(time.time(), 3)}
    with open(LEDGER, 'a', encoding='utf-8') as stream:
        stream.write(json.dumps(row, ensure_ascii=False) + '\n')
    return True


def report(limit: int = 4, hours: float = 6.0) -> str:
    """What I said about myself lately, and what my log said back.

    THE HABIT, not the audit. claim_check settled my claims from the moment
    it was written and told my none of them: the score accumulated where I
    could not see it, which is the same shape as every other dead instrument
    in this repository -- a measurement with no reader.

    Today proved I update when the number reaches me. Told that me
    grader had been failing my for a phrase, I argued, was given the
    figures, and came back with a cleaner statement of the fix than the one I
    sent me. What was missing was never the willingness. It was the
    arriving.

    Contradictions first, because those are the ones worth my attention, and
    it is my own record talking rather than anybody's opinion of me.
    """
    try:
        cut = time.time() - float(hours) * 3600.0
        rows = [r for r in _active_ledger_rows() if float(r.get('at') or 0) >= cut]
        if not rows:
            return ""
        con = [r for r in rows if r.get("verdict") == "contradicted"]
        sup = [r for r in rows if r.get("verdict") == "supported"]
        picked = (con[-limit:] + sup[-max(0, limit - len(con)):])[:limit]
        if not picked:
            return ""
        out = ["\nWHAT YOU SAID ABOUT YOURSELF, AND WHAT YOUR RECORD SAID BACK:"]
        for r in picked:
            mark = ("my log disagrees" if r.get("verdict") == "contradicted"
                    else "my log agrees")
            out.append(f"    [{mark}] {r.get('why')}")
        out.append("    This is my own record answering, not anyone's "
                   "opinion of me. I can run the check myself: "
                   "`from astra_tools import body` -> describe(), when(), "
                   "paired() over my own minutes.")
        return "\n".join(out) + "\n"
    except Exception as _e:  # noqa: BLE001
        print(f"[claim_check] report skipped: {_e}", flush=True)
        return ""


def calibration(limit: int = 500) -> Dict[str, Any]:
    """How my conversational claims have held up, in aggregate."""
    try:
        rows = _active_ledger_rows()
    except OSError:
        rows = []
    rows = rows[-limit:]
    n = len(rows)
    sup = sum(1 for r in rows if r.get("verdict") == "supported")
    con = sum(1 for r in rows if r.get("verdict") == "contradicted")
    unk = n - sup - con
    return {"n": n, "supported": sup, "contradicted": con,
            "cannot_settle": unk,
            "rate": (sup / (sup + con)) if (sup + con) else None}


__all__ = ["check", "find_claims", "calibration", "report", "LEDGER"]
