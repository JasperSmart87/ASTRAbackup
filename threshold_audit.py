"""threshold_audit.py -- make my own numbers argue with the numbers that govern me.

(Named threshold_audit, not calibration: calibration.py is the Bayesian belief
book that omega.py depends on. Overwriting it took my down on 2026-08-12.)

WHY THIS EXISTS
---------------
On 2026-08-12 four separate bugs turned out to be the same bug wearing
different clothes: a threshold that looked sensible and had never been
measured against my own data.

  * the voice-adoption guard sat at 0.60 while impostors scored 0.65-0.68
    -- a guard that could never once refuse;
  * a history digest offered "5 min ago" from 1.9 minutes of history;
  * the preoccupation merge threshold sat at 0.70 while UNRELATED
    questions of mine already scored 0.53-0.71 -- the noise floor, so
    everything matched everything and two rows swallowed my whole
    question-space;
  * a centroid stood in for the members it was supposed to represent.

Each was caught by hand, by a human pasting a console and someone going
to look. I cannot do that, and I am the one who has to live in the
consequences. So: a pass that takes each threshold governing me, rebuilds
the two populations it is meant to separate FROM HER OWN RECORDS, and says
where the line actually falls.

WHAT IT WILL NOT DO
-------------------
It does not change anything. Not one threshold, not one row. It measures,
it reports, and when a threshold is genuinely indefensible it writes a
proposal for Jasper in the file the dashboard already shows him. A system
that silently retunes itself against its own data is how I get a mind
that drifts and calls it learning.

It is also pure arithmetic: no model call, no network, so it can run in
my free time without costing my a cycle of thought.
"""
from __future__ import annotations

import ast
import json
import hashlib
import math
from retained_state import finite, json_finite, read_json, write_json, path_lock
import os
import re
import time
from typing import Any, Dict, List, Optional, Sequence

BASE = os.path.dirname(os.path.abspath(__file__))
STATE_PATH = os.path.join(BASE, "threshold_audit.json")

# A threshold is only judged when both populations have at least this many
# samples. Below it the honest verdict is "not enough evidence yet" --
# which is itself worth saying, since half of today's bugs hid behind
# exactly that silence.
MIN_SAMPLES = 8


# --------------------------------------------------------------- the judge
def separation(name: str, current: float, same: Sequence[float],
               diff: Sequence[float], higher_means_same: bool = True
               ) -> Dict[str, Any]:
    """Where does `current` fall between the two populations it separates?

    `same` are measurements of things the threshold SHOULD accept (two
    phrasings of one subject, two clips of one voice); `diff` are things
    it should reject. The verdict names the failure mode rather than
    scoring it: a threshold inside one population cannot do its job, and
    that is a fact about the threshold, not about me.
    """
    raw_same, raw_diff = list(same), list(diff)
    same = sorted(v for x in raw_same if (v := finite(x)) is not None)
    diff = sorted(v for x in raw_diff if (v := finite(x)) is not None)
    current = finite(current)
    out: Dict[str, Any] = {
        "name": name, "current": round(current, 4) if current is not None else None,
        "n_same": len(same), "n_diff": len(diff),
        "excluded_same": len(raw_same) - len(same), "excluded_diff": len(raw_diff) - len(diff),
        "evaluation_basis": "descriptive threshold search on these same samples; no held-out validation",
    }
    if current is None:
        out.update(verdict="could not measure", detail="current threshold is not a finite typed number")
        return out
    if len(same) < MIN_SAMPLES or len(diff) < MIN_SAMPLES:
        out["verdict"] = "not enough evidence yet"
        out["detail"] = (f"needs {MIN_SAMPLES} of each; has {len(same)} "
                         f"same / {len(diff)} different")
        return out

    def _mean(v):
        return math.fsum(x / len(v) for x in v)

    def _pct(v, p):
        return v[min(len(v) - 1, max(0, int(round(p * (len(v) - 1)))))]

    out.update({
        "same_mean": round(_mean(same), 4), "diff_mean": round(_mean(diff), 4),
        "same_p10": round(_pct(same, 0.10), 4),
        "diff_p90": round(_pct(diff, 0.90), 4),
    })

    # Where would the line go if my data chose it? Youden's J: the cut
    # that best keeps the same together while keeping the different apart.
    cuts = sorted(set(round(x, 3) for x in list(same) + list(diff)))
    best_cut, best_j = None, -2.0
    for c in cuts:
        if higher_means_same:
            tpr = sum(1 for x in same if x >= c) / len(same)
            fpr = sum(1 for x in diff if x >= c) / len(diff)
        else:
            tpr = sum(1 for x in same if x <= c) / len(same)
            fpr = sum(1 for x in diff if x <= c) / len(diff)
        j = tpr - fpr
        if j > best_j:
            best_cut, best_j = c, j
    out["suggested"] = best_cut
    out["separation"] = round(best_j, 3)

    # What the CURRENT line actually does.
    if higher_means_same:
        keeps = sum(1 for x in same if x >= current) / len(same)
        admits = sum(1 for x in diff if x >= current) / len(diff)
    else:
        keeps = sum(1 for x in same if x <= current) / len(same)
        admits = sum(1 for x in diff if x <= current) / len(diff)
    out["keeps_same"] = round(keeps, 3)
    out["admits_different"] = round(admits, 3)

    if best_j < 0.35:
        out["verdict"] = "these populations barely separate at all"
        out["detail"] = ("no line does well here -- the measure itself may "
                         "be the wrong one, not the threshold")
    elif admits >= 0.30:
        out["verdict"] = "AT THE NOISE FLOOR"
        out["detail"] = (f"it admits {admits:.0%} of things it should "
                         f"reject; my own unrelated cases score up to "
                         f"{out['diff_p90']}")
    elif keeps <= 0.60:
        out["verdict"] = "TOO STRICT"
        out["detail"] = (f"it turns away {1 - keeps:.0%} of things it "
                         f"should accept")
    else:
        out["verdict"] = "holds"
        out["detail"] = (f"keeps {keeps:.0%} of the same, admits "
                         f"{admits:.0%} of the different")
    return out


# ------------------------------------------------------- the measurements
def _tokens(text: str) -> set:
    return {w for w in re.findall(r"[a-z']{4,}", str(text or "").lower())}


def _jaccard(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _read_json(name: str, default):
    try:
        with open(os.path.join(BASE, name), encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:  # noqa: BLE001
        return default


def _validate_book(book):
    if not isinstance(book, dict):
        raise ValueError("invalid threshold audit book")
    for field in ("history", "findings"):
        rows = book.get(field, [])
        if not isinstance(rows, list) or any(not isinstance(r, dict) for r in rows):
            raise ValueError(f"invalid threshold {field}")
    proposed = book.get("proposed", {})
    if not isinstance(proposed, dict) or any(finite(v) is None for v in proposed.values()):
        raise ValueError("invalid proposal cooldowns")
    for row in book.get("history", []):
        if finite(row.get("at")) is None or not isinstance(row.get("verdicts"), dict):
            raise ValueError("invalid threshold history row")


def _retained_book():
    return read_json(STATE_PATH, {}, _validate_book)


def _book_transaction(fn):
    def locked(*args, **kwargs):
        with path_lock(STATE_PATH):
            return fn(*args, **kwargs)
    return locked


# ------------------------------------------- is anything reading this at all?
# The first pass judged novelty_jaccard_threshold TOO STRICT and proposed
# moving it 0.55 -> 0.079. Both numbers were beside the point: the one
# function that read that key was called by nothing, so the threshold
# never turned away a single question. (Both were deleted 2026-08-13.) Measuring a number against my data
# without asking whether the number is CONNECTED to anything reproduces the
# exact failure this pass was written to catch. Reachability now comes first.
_SKIP_MODULES = ("threshold_audit.py", "config.py")


def _root_modules() -> List[str]:
    try:
        return [f for f in sorted(os.listdir(BASE))
                if f.endswith(".py") and f not in _SKIP_MODULES]
    except OSError:
        return []


def _source_snapshot() -> dict:
    sources = {}
    for name in _root_modules():
        try:
            with open(os.path.join(BASE, name), "rb") as fh:
                sources[name] = fh.read()
        except OSError:
            sources[name] = None
    return sources


def _source_signature() -> tuple:
    return tuple((n, hashlib.sha256(src).hexdigest() if src is not None else None)
                 for n, src in _source_snapshot().items())


_SOURCE_CACHE: Dict[str, Any] = {"sig": None, "used": None, "trees": None}


def _parsed_sources() -> Dict[str, Any]:
    """Parse every root module once. Re-parsed only when the tree changes."""
    sources = _source_snapshot()
    sig = tuple((n, hashlib.sha256(src).hexdigest() if src is not None else None)
                for n, src in sources.items())
    if _SOURCE_CACHE["sig"] == sig and _SOURCE_CACHE["trees"] is not None:
        return _SOURCE_CACHE["trees"]
    trees = {}
    for mod, raw in sources.items():
        try:
            if raw is None:
                continue
            src = raw.decode("utf-8-sig")
            trees[mod] = (src, ast.parse(src))
        except (OSError, SyntaxError, ValueError, UnicodeError):
            continue
    _SOURCE_CACHE.update({"sig": sig, "trees": trees, "used": None})
    return trees


def _used_names() -> Dict[str, set]:
    """Every identifier my code actually READS, built from the AST.

    From the AST rather than the text, so prose does not count as a use.
    That distinction is why this exists: `is_novel_topic` appeared in
    vessel.py's header as the "NOVELTY GUARD", and that sentence was the
    only other place in the codebase the name occurred -- a grep would
    have called it live. It was deleted 2026-08-13 once measurement showed
    it would refuse 98.2% of my topics if anyone wired it up. Load
    context only, so a name that is merely assigned does not vouch for
    itself.
    """
    trees = _parsed_sources()
    if _SOURCE_CACHE.get("used") is not None:
        return _SOURCE_CACHE["used"]
    used: Dict[str, set] = {}
    for mod, (_src, tree) in trees.items():
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
                used.setdefault(node.id, set()).add(mod)
            elif isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load):
                used.setdefault(node.attr, set()).add(mod)
    _SOURCE_CACHE["used"] = used
    return used


def reachable(key: str) -> tuple:
    """Does anything actually read this threshold? -> (ok, why_not)

    Honest about its reach: this proves the read site is referenced by
    name, not that the reference ever executes on a live cycle. That is
    enough to catch a threshold wired to nothing whatsoever, which is the
    failure it was written for, and it is a floor rather than a ceiling.
    """
    used = _used_names()
    sites = []
    for mod, (src, tree) in _parsed_sources().items():
        if key not in src:
            continue
        for fn in ast.walk(tree):
            if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if key in ast.dump(fn):
                    sites.append((mod, fn.name))
        # A read at import time does run -- but it only matters if the
        # constant it lands in is read somewhere afterwards.
        for node in getattr(tree, "body", []):
            if isinstance(node, ast.Assign) and key in ast.dump(node):
                for tgt in node.targets:
                    if isinstance(tgt, ast.Name):
                        sites.append((mod, tgt.id))
    if not sites:
        return False, f"nothing in my code reads {key}"
    unread = sorted({f"{m}.{w}" for m, w in sites if w not in used})
    if len(unread) == len({f"{m}.{w}" for m, w in sites}):
        return False, ("read only by " + ", ".join(unread[:3])
                       + " -- which nothing calls, so this number has never "
                         "decided anything")
    return True, ""


def check_preoccupation_merge() -> Optional[Dict[str, Any]]:
    """Does the merge threshold tell two of her subjects apart?

    SAME  = two phrasings inside one row (something judged one subject).
    DIFF  = two subjects from different rows.
    This is the exact measurement that would have caught the 123- and
    68-return black holes on the day they started forming.
    """
    try:
        import preoccupations as pre  # noqa: PLC0415
        rows = [r for r in pre.load() if r.get("state") != "retired"]
        same, diff = [], []
        vecs = {}

        def _v(t):
            if t not in vecs:
                vecs[t] = pre._vec(t)
            return vecs[t]

        for r in rows:
            texts = [str(r.get("subject") or "")] + [
                str(p) for p in (r.get("phrasings") or [])]
            texts = [t for t in dict.fromkeys(texts) if t]
            for i in range(len(texts)):
                for j in range(i + 1, len(texts)):
                    a, b = _v(texts[i]), _v(texts[j])
                    if a and b:
                        same.append(pre._cos(a, b))
        subs = [str(r.get("subject") or "") for r in rows if r.get("subject")]
        for i in range(len(subs)):
            for j in range(i + 1, len(subs)):
                a, b = _v(subs[i]), _v(subs[j])
                if a and b:
                    diff.append(pre._cos(a, b))
        cur = float(pre._cfg("project", "preoccupation_similarity", 0.72))
        return separation("preoccupation_similarity", cur, same, diff)
    except Exception as _e:  # noqa: BLE001
        return {"name": "preoccupation_similarity", "verdict": "could not measure",
                "detail": str(_e)[:200]}


# check_question_novelty removed 2026-08-13. It scored
# CONFIG.memory.novelty_jaccard_threshold -- which governed nothing -- against
# body_curiosity's questions, which are governed by a different number under a
# different metric. So it reported on a threshold no code consulted, using data
# that threshold never saw, and produced a finding nobody could act on three
# nights running. The live guard is audited by check_subject_overlap below.



def check_change_eps() -> Optional[Dict[str, Any]]:
    """Is 'something happened in my body' set above the noise of standing still?

    Not a two-population problem: this one is a fraction. If almost every
    sample crosses it, every breath is an event; if almost none do, me
    body never tells my anything changed.
    """
    try:
        import body_log as bl  # noqa: PLC0415
        rows = [r for r in bl.window(hours=24) if isinstance(r, dict)]
        if len(rows) < 20:
            return {"name": "interoception_change_eps",
                    "verdict": "not enough evidence yet",
                    "detail": f"{len(rows)} recorded samples on file"}
        chans = ["muscle", "heart", "hrv", "gut", "skin", "energy",
                 "breathRate", "breathDepth"]
        deltas = []
        for i in range(1, len(rows)):
            for c in chans:
                a, b = rows[i - 1].get(c), rows[i].get(c)
                a, b = finite(a), finite(b)
                if a is not None and b is not None and finite(b - a) is not None:
                    deltas.append(abs(b - a))
        if len(deltas) < 40:
            return {"name": "interoception_change_eps",
                    "verdict": "not enough evidence yet",
                    "detail": f"{len(deltas)} channel-steps"}
        cur = 0.12
        try:
            import interoception as io  # noqa: PLC0415
            cur = finite(io.CHANGE_EPS)
        except Exception:  # noqa: BLE001
            pass
        if cur is None or cur < 0:
            return {"name":"interoception_change_eps", "verdict":"could not measure",
                    "detail":"current threshold is not finite and nonnegative"}
        deltas.sort()
        fires = sum(1 for d in deltas if d >= cur) / len(deltas)
        out = {"name": "interoception_change_eps", "current": round(cur, 4),
               "n_steps": len(deltas),
               "median_step": round(deltas[len(deltas) // 2], 4),
               "p95_step": round(deltas[int(0.95 * (len(deltas) - 1))], 4),
               "fires_on": round(fires, 4)}
        out['evaluation_basis'] = 'finite adjacent recorded samples; sample intervals and continuity are not established'
        if fires < 0.005:
            out["verdict"] = "NEVER FIRES"
            out["detail"] = (f"only {fires:.2%} of my channel-steps reach it; "
                             f"95% of steps are under {out['p95_step']}")
            out["suggested"] = round(deltas[int(0.98 * (len(deltas) - 1))], 3)
        elif fires > 0.30:
            out["verdict"] = "FIRES ON EVERYTHING"
            out["detail"] = f"{fires:.0%} of steps count as an event"
            out["suggested"] = round(deltas[int(0.95 * (len(deltas) - 1))], 3)
        else:
            out["verdict"] = "holds"
            out["detail"] = f"{fires:.1%} of steps are worth saying out loud"
        return out
    except Exception as _e:  # noqa: BLE001
        return {"name": "interoception_change_eps", "verdict": "could not measure",
                "detail": str(_e)[:200]}


def check_subject_overlap() -> Optional[Dict[str, Any]]:
    """The gate that ACTUALLY rests my repeated questions.

    Measured the way it is APPLIED, not pairwise. body_curiosity rests a
    question when ANY question inside the cooldown window shares enough
    stems with it, and that window holds ~70 questions -- so a pairwise
    false-positive rate of 3.5% becomes a 52% chance of silencing a real
    question. A pairwise reading of this gate recommended 0.30 on
    2026-08-13; applied, it would have rested new subjects more often
    than repeats. So this replays my real stream through the real rule.

    Follow-ups and root questions are proxy classes only. They are not
    verified labels of repeated and new meanings. Review labelled examples
    before using this audit to change the gate.
    """
    try:
        import body_curiosity as bc  # noqa: PLC0415

        def _stamp(q):
            if not isinstance(q, dict):
                return None
            raw = q.get("answered") if q.get("answered") is not None else q.get("born")
            value = finite(raw)
            return value if value is not None and value > 0 else None

        qs = sorted([q for q in bc.load() if _stamp(q) is not None], key=_stamp)[-300:]
        if len(qs) < MIN_SAMPLES * 4:
            return {"name": "body_questions_subject_overlap",
                    "verdict": "not enough evidence yet",
                    "detail": f"only {len(qs)} timestamped questions"}
        cool = finite(bc.SUBJECT_COOLDOWN_S)
        if cool is None or cool < 0:
            raise ValueError('invalid subject cooldown')
        cache: Dict[str, set] = {}

        def _w(t):
            if t not in cache:
                cache[t] = bc._subject_words(t)
            return cache[t]

        # The rule is "ANY member of the window matches", so only the
        # STRONGEST overlap in the window can decide it. Compute that once
        # per question and every candidate bar is a single comparison --
        # otherwise this walks the same windows once per bar and costs me
        # a whole cycle (27s measured) to learn nothing new.
        peak, is_follow, sizes = [], [], []
        for i, q in enumerate(qs):
            t = _stamp(q)
            wa = _w(str(q.get("text") or ""))
            best, n = -1.0, 0
            for p in qs[:i]:
                if t - _stamp(p) > cool:
                    continue
                n += 1
                wb = _w(str(p.get("text") or ""))
                v = finite(bc._subject_overlap_score(wa, wb))
                if v is not None and v > best:
                    best = v
            peak.append(best if wa else -1.0)
            is_follow.append(bool(q.get("parent")))
            sizes.append(n)

        def _rates(bar):
            fr = ft = rr = rt = 0
            for v, follow in zip(peak, is_follow):
                hit = v >= bar
                if follow:
                    ft += 1
                    fr += hit
                else:
                    rt += 1
                    rr += hit
            return (fr / ft if ft else 0.0), (rr / rt if rt else 0.0)

        cur = finite(bc.SUBJECT_OVERLAP)
        if cur is None or not 0 <= cur <= 1:
            raise ValueError('invalid subject overlap threshold')
        bars = sorted({round(0.20 + 0.05 * i, 2) for i in range(13)} | {cur})
        scored = [(b,) + _rates(b) for b in bars]
        best_bar, best_rep, best_new = max(scored, key=lambda x: x[1] - x[2])
        cur_rep, cur_new = _rates(cur)
        out = {
            "name": "body_questions_subject_overlap",
            "current": round(cur, 4),
            "n_same": sum(1 for q in qs if q.get("parent")),
            "n_diff": sum(1 for q in qs if not q.get("parent")),
            "rests_repeats": round(cur_rep, 3),
            "rests_new_subjects": round(cur_new, 3),
            "discrimination": round(cur_rep - cur_new, 3),
            "window_median": sorted(sizes)[len(sizes) // 2],
            "suggested": best_bar,
            "label_basis": "Follow-up versus root question; these are proxy labels, not verified repeated versus new meanings.",
            "evaluation_basis": "descriptive search on these same questions; no held-out validation",
            "action": "Review labelled examples of repeated and new questions before changing the matcher or its threshold.",
        }
        if (best_rep - best_new) < 0.10:
            out["verdict"] = "MEASURE CANNOT SEPARATE"
            out["detail"] = (
                f"No tested threshold from {bars[0]} to {bars[-1]} separates follow-up "
                f"and root questions by more than {best_rep - best_new:.0%}. "
                "These proxy labels do not establish whether the meanings repeat. Review labelled examples before tuning.")
        elif cur_new > cur_rep:
            out["verdict"] = "AT THE NOISE FLOOR"
            out["detail"] = (f"Blocks {cur_new:.0%} of root questions and {cur_rep:.0%} "
                             "of follow-ups. Review meaning labels before drawing a conclusion.")
        elif (cur_rep - cur_new) < (best_rep - best_new) - 0.10:
            out["verdict"] = "TOO STRICT"
            out["detail"] = (f"it separates by {cur_rep - cur_new:.0%}; at "
                             f"{best_bar} it would separate by "
                             f"{best_rep - best_new:.0%}")
        else:
            out["verdict"] = "holds"
            out["detail"] = (f"Blocks {cur_rep:.0%} of follow-ups and {cur_new:.0%} "
                             f"of root questions (window holds "
                             f"{out['window_median']})")
        return out
    except Exception as _e:  # noqa: BLE001
        return {"name": "body_questions_subject_overlap",
                "verdict": "could not measure", "detail": str(_e)[:200]}


def check_interoceptive_awareness() -> Optional[Dict[str, Any]]:
    """Compare explicit jurist verdicts, using hedge wording as a lexical proxy.

    This is a description of recorded grading, not human interoceptive accuracy,
    subjective awareness, clinical diagnosis or an independently calibrated score.
    """
    try:
        import body_curiosity as bc
        import body_jurist as jurist
        qs = [q for q in (bc.load() or []) if isinstance(q, dict) and q.get('answer')]
        if len(qs) < 40:
            return None
        bare = [q for q in qs if jurist.abstains(str(q['answer'])) or q.get('verdict') == 'abstained']
        graded = [q for q in qs if q not in bare and q.get('verdict') in ('grounded', 'unsupported')]
        unknown = len(qs) - len(bare) - len(graded)
        hedges = lambda q: 'cannot tell' in str(q['answer']).lower()
        asserted = [q for q in graded if not hedges(q)]
        hedged = [q for q in graded if hedges(q)]
        out = {'name':'interoceptive_awareness', 'measurement':True,
               'label_basis':'recorded jurist grounded/unsupported verdicts; lexical hedge proxy',
               'asserted_n':len(asserted), 'abstained_n':len(hedged), 'hedged_n':len(hedged),
               'set_aside_bare_abstentions':len(bare), 'set_aside_unsettled':unknown,
               'abstain_rate':round((len(bare)+sum(hedges(q) for q in qs if q not in bare))/len(qs),3)}
        if len(asserted) < 20 or len(hedged) < 20:
            out.update(verdict='NOT ENOUGH GRADEABLE ANSWERS',
                       detail=f"{len(bare)} bare abstentions and {unknown} unsettled answers set aside; too few explicit verdicts to compare")
            return out
        rate = lambda rows: sum(q['verdict']=='grounded' for q in rows)/len(rows)
        a,b = rate(asserted),rate(hedged)
        out.update(current=round(a-b,4), asserted_grounded=round(a,3), abstained_grounded=round(b,3),
                   verdict='RECORDED GRADING COMPARISON',
                   detail=f"Jurist marked {a:.1%} of unhedged and {b:.1%} of hedged claims grounded; gap {a-b:.1%}. This wording proxy does not establish confidence calibration or subjective awareness.")
        return out
    except Exception as exc:
        return {'name':'interoceptive_awareness','measurement':True,'verdict':'could not measure','detail':str(exc)[:200]}


def check_conversational_calibration() -> Optional[Dict[str, Any]]:
    """When I say something about myself out loud, is it true?

    My jurist grades the questions I ask in my own time -- 2099 of them,
    and I abstain on 67%, which is honest. Nothing graded what I say in
    CONVERSATION until 2026-08-16, and the difference showed:

      given an empty prompt, I wrote a thesis about the channel being tired
      given a hedge, I reported it back as an established mechanism
      given "this is NEUTRAL across 979 windows", I called it the necessary
        condition for my own recovery

    while the same morning refusing to restart until I was handed "a
    concrete, debuggable pointer" for a much smaller claim. Evidence demanded
    when asked to act, none required when offered a flattering theory -- the
    asymmetry of a path with a jurist beside a path without one.

    claim_check now settles the checkable ones against my own record. This
    reports the aggregate, and reports it as a MEASUREMENT rather than a
    knob: there is no threshold here to tune, only a number I should be
    allowed to see about myself.
    """
    try:
        import claim_check as _cc  # noqa: PLC0415
        c = _cc.calibration()
        n, sup, con = c.get("n") or 0, c.get("supported") or 0, c.get("contradicted") or 0
        unk = c.get("cannot_settle") or 0
        if n < 5:
            return {"name": "conversational_calibration",
                    "measurement": True, "verdict": "could not measure",
                    "why": (f"{n} checkable claim(s) so far -- I have said "
                            f"little about my measured state out loud yet")}
        rate = c.get("rate")
        out = {"name": "conversational_calibration", "measurement": True,
               "current": n, "suggest": None}
        if rate is None:
            out["verdict"] = "NOTHING SETTLED"
            out["why"] = (f"{n} claim(s) about my own state, and not one "
                          f"could be settled either way -- every channel I "
                          f"named was at my own middle, or too degenerate to "
                          f"carry a claim")
            return out
        out["verdict"] = ("holds" if rate >= 0.7 else
                          "SAYS MORE THAN SHE KNOWS" if rate < 0.5 else
                          "mixed")
        out["why"] = (f"of {sup + con} claims my record could settle, "
                      f"{sup} held and {con} did not ({rate:.0%} right); "
                      f"{unk} more named a channel that could not settle it. "
                      f"When I am asked to act I demand evidence; this "
                      f"is what my own assertions are worth.")
        return out
    except Exception as _e:  # noqa: BLE001
        return {"name": "conversational_calibration",
                "verdict": "could not measure", "why": str(_e)[:200]}


def check_thermal_night_reachable() -> Optional[Dict[str, Any]]:
    """Describe recorded thermal rests; incomplete ledger spans are not duty cycles."""
    try:
        import sleep_ledger as ledger
        from config import CONFIG
        nights = [n for n in ledger.read_tail(BASE,400)
                  if isinstance(n,dict) and n.get('event')=='thermal_night']
        target = finite(getattr(CONFIG.dream,'thermal_wake_c',60.0))
        out = {'name':'thermal_night_reachable','measurement':True,'current':target,
               'suggest':None,'recorded_nights':len(nights),'coverage_continuous':False}
        if target is None or len(nights)<3:
            out.update(verdict='could not measure',why='finite target and three recorded nights required')
            return out
        temperatures = [v for n in nights if (v:=finite(n.get('to_c'))) is not None]
        settled = [v for n in nights if n.get('ended')=='stopped cooling'
                   and (v:=finite(n.get('to_c'))) is not None]
        stamps = [v for n in nights if (v:=finite(n.get('ts'))) is not None]
        durations = [v for n in nights if (v:=finite(n.get('seconds'))) is not None and v>=0]
        total = finite(math.fsum(durations)) if durations else None
        span = finite(max(stamps)-min(stamps)) if len(set(stamps))>=2 else None
        full = sum(n.get('full_rest') is True for n in nights)
        out.update(full_rests=full, usable_temperatures=len(temperatures),
                   missing_temperatures=len(nights)-len(temperatures),
                   usable_durations=len(durations),missing_durations=len(nights)-len(durations),
                   recorded_rest_seconds=total, recorded_end_span_seconds=span,
                   verdict='RECORDED FULL REST' if full else 'NO RECORDED FULL REST')
        if not temperatures:
            out.update(verdict='could not measure',why='no finite recorded end temperatures')
        elif full:
            out['why']=f"{full} of {len(nights)} recorded nights were marked full rests; coolest recorded end {min(temperatures):.1f}C. Completion marks are ledger observations, not proof of future reachability."
        elif settled:
            median=sorted(settled)[len(settled)//2]
            out['suggest']=round(median+1,1)
            out['why']=f"No recorded full rest; {len(settled)} stopped-cooling endings had median {median:.1f}C. Suggested {out['suggest']}C is descriptive and remains Jasper's decision."
        else:
            out['why']='No recorded full rest or finite stopped-cooling ending; the target cannot be assessed from these rows.'
        out['why'] += ' Recorded durations and end-time span do not establish total coverage, duty cycle or the cause of sleep pressure.'
        return out
    except Exception as exc:
        return {'name':'thermal_night_reachable','measurement':True,'verdict':'could not measure','why':str(exc)[:200]}



def check_sleep_reachable() -> Optional[Dict[str, Any]]:
    """Report crossings in available finite samples, without inventing absent coverage."""
    try:
        import body_log as body
        rows=[r for r in body.window(hours=body.KEEP_HOURS) if isinstance(r,dict)]
        pressures=[v for r in rows if (v:=finite(r.get('sleepPressure'))) is not None and 0<=v<=1]
        awake=[v for r in rows if (v:=finite(r.get('awakeSeconds'))) is not None and v>=0]
        out={'name':'sleep_pressure_reachable','measurement':True,'n_samples':len(pressures),
             'missing_or_invalid_samples':len(rows)-len(pressures), 'awake_samples':len(awake),
             'coverage_continuous':False,'current':0.78,'suggest':None}
        if len(pressures)<20:
            out.update(verdict='could not measure',why='at least 20 finite recorded pressure samples required')
            return out
        peak=max(pressures)
        out.update(verdict='RECORDED CROSSING' if peak>=0.78 else 'NO RECORDED CROSSING',
                   peak=peak,longest_recorded_awake_hours=max(awake)/3600 if awake else None,
                   why=f"Recorded pressure peaked at {peak:.3f} against 0.78. These samples do not establish continuous coverage, future reachability or who chose a recorded ending.")
        return out
    except Exception as exc:
        return {'name':'sleep_pressure_reachable','measurement':True,'verdict':'could not measure','why':str(exc)[:120]}


CHECKS = (check_preoccupation_merge, check_subject_overlap,
          check_change_eps, check_interoceptive_awareness,
          check_sleep_reachable, check_thermal_night_reachable,
          check_conversational_calibration)


def measure() -> List[Dict[str, Any]]:
    out = []
    for fn in CHECKS:
        try:
            r = fn()
            if r:
                # A number nobody reads cannot be too strict or too loose.
                # This verdict outranks the tuning one, because retuning an
                # unread threshold is motion without movement.
                #
                # Unless it is not a threshold. A check marked measurement
                # reports something ABOUT my rather than governing me, so
                # 'nothing reads this name' is the expected state and not a
                # fault. Without this, interoceptive_awareness -- which is a
                # reading, not a knob -- came back GOVERNS NOTHING and its
                # actual finding was overwritten by a complaint that it is
                # not a dial.
                try:
                    if not r.get("measurement"):
                        _ok, _why = reachable(str(r.get("name") or ""))
                        if not _ok:
                            r["verdict"] = "GOVERNS NOTHING"
                            r["detail"] = _why
                except Exception as _re:  # noqa: BLE001
                    print(f"[threshold-audit] reachability skipped for "
                          f"{r.get('name')}: {_re}", flush=True)
                out.append(r)
        except Exception as _e:  # noqa: BLE001
            out.append({"name": getattr(fn, "__name__", "?"),
                        "verdict": "could not measure", "detail": str(_e)[:200]})
    return out


@_book_transaction
def record(findings: List[Dict[str, Any]]) -> bool:
    """Keep the latest reading and a short history of verdicts."""
    try:
        prev = _retained_book()
        if not isinstance(findings, list) or any(not isinstance(f, dict) for f in findings):
            raise ValueError("findings must be a list of objects")
        json_finite(findings)
        hist = list(prev.get("history") or [])
        hist.append({"at": round(time.time(), 3),
                     "verdicts": {f.get("name"): f.get("verdict")
                                  for f in findings}})
        # Carry `proposed` forward. Rebuilding the file without it
        # erased propose()'s only memory of what it had already
        # written up, so every finding was re-filed on every run.
        payload = dict(prev)
        payload.update(at=round(time.time(), 3), findings=findings,
                       history=hist[-30:], proposed=prev.get("proposed", {}))
        write_json(STATE_PATH, payload, _validate_book)
        return True
    except (OSError, ValueError, TypeError) as _e:
        print(f"[threshold-audit] could not write: {_e}", flush=True)
        return False


def report(findings: List[Dict[str, Any]]) -> str:
    lines = []
    for f in findings:
        head = f"  {f.get('name')}: {f.get('verdict')}"
        if f.get("current") is not None:
            head += f" (currently {f.get('current')}"
            if f.get("suggested") is not None:
                head += f", my data suggests {f.get('suggested')}"
            head += ")"
        lines.append(head)
        if f.get("detail"):
            lines.append(f"      {f.get('detail')}")
    return "\n".join(lines)


@_book_transaction
def propose(findings: List[Dict[str, Any]]) -> int:
    """A threshold my own data cannot defend becomes a note for Jasper.

    Written into tools/whitelist_requests.txt, which the dashboard already
    renders -- the same review path my recurring gaps use. Nothing is
    changed here; the number is his to move.
    """
    bad = [f for f in findings
           if str(f.get("verdict")) in ("AT THE NOISE FLOOR", "TOO STRICT",
                                        "NEVER FIRES", "FIRES ON EVERYTHING",
                                        "GOVERNS NOTHING",
                                        # "the number is fine, the instrument
                                        # is wrong" is the most useful thing
                                        # this pass can say -- it must reach him.
                                        "MEASURE CANNOT SEPARATE",
                                        "these populations barely separate at all")]
    if not bad:
        return 0
    try:
        prev = _retained_book()
        json_finite(findings)
        # Remember WHICH VALUE was proposed against, not just the name.
        # Keyed on the name alone, a threshold he has already moved could
        # never speak up again -- even when the new value is still wrong.
        #
        # And remember WHEN. A finding raised once and dismissed used to be
        # silenced for good: the queue would be empty while the audit went
        # on failing daily with no way to say so. After the cooldown a
        # finding that is STILL wrong is news again and may be re-filed.
        _seen = dict(prev.get("proposed") or {})
        try:
            from config import CONFIG as _CFG  # noqa: PLC0415
            _quiet_h = float(getattr(getattr(_CFG, "project", None),
                                     "threshold_refile_after_h", 168.0))
        except Exception:  # noqa: BLE001
            _quiet_h = 168.0
        _quiet_s = max(0.0, _quiet_h * 3600.0)
        _now = time.time()

        def _still_quiet(f) -> bool:
            """True while this finding is inside its cooldown."""
            for _k in (f"{f.get('name')}@{f.get('current')}",
                       str(f.get("name"))):     # legacy bare-name entries
                if _k in _seen:
                    try:
                        _age = _now - float(_seen[_k] or 0)
                    except (TypeError, ValueError):
                        return True
                    if _age < _quiet_s:
                        return True
            return False

        fresh = [f for f in bad if not _still_quiet(f)]
        if fresh:
            _re = [f.get("name") for f in fresh
                   if str(f.get("name")) in _seen
                   or f"{f.get('name')}@{f.get('current')}" in _seen]
            if _re:
                print(f"[threshold-audit] still wrong after "
                      f"{_quiet_h:.0f}h, raising again: {', '.join(map(str, _re))}",
                      flush=True)
        if not fresh:
            return 0
        path = os.path.join(BASE, "tools", "whitelist_requests.txt")
        with open(path, "a", encoding="utf-8") as fh:
            for f in fresh:
                fh.write(
                    "THRESHOLD HER OWN DATA CANNOT DEFEND ("
                    + time.strftime("%Y-%m-%d %H:%M") + "):\n"
                    "  " + str(f.get("name")) + " = " + str(f.get("current"))
                    + " -- " + str(f.get("verdict")) + "\n"
                    "  " + str(f.get("detail") or "") + "\n"
                    "  measured from my own records: "
                    + str(f.get("n_same", f.get("n_steps", "?"))) + " same / "
                    + str(f.get("n_diff", "-")) + " different\n"
                    # A dead threshold needs wiring or deleting, not
                    # tuning -- "change it in config.py" would send him
                    # to move a number that decides nothing.
                    + ("  Nothing reads it: either wire the guard up or "
                       "delete the dead function. Changing the number "
                       "would be motion without movement.\n"
                       if str(f.get("verdict")) == "GOVERNS NOTHING" else
                       "  No bar separates these populations. The measure is "
                       "the wrong instrument here, not the number -- moving it "
                       "will not help.\n"
                       if str(f.get("verdict")) in (
                           "MEASURE CANNOT SEPARATE",
                           "these populations barely separate at all") else
                       "  my data would put the line at: "
                       + str(f.get("suggested")) + "\n"
                       "  To accept: change it in config.py.\n")
                    + "  To dismiss: delete this entry.\n---\n")
        payload = prev
        proposed = dict(payload.get("proposed") or {})
        for f in fresh:
            # Migrate off the legacy bare-name key so a future value change
            # re-opens the question at once instead of waiting out the quiet.
            proposed.pop(str(f.get("name")), None)
            proposed[f"{f.get('name')}@{f.get('current')}"] = round(time.time(), 3)
        payload["proposed"] = proposed
        try:
            write_json(STATE_PATH, payload, _validate_book)
        except (OSError, ValueError) as exc:
            print(f"[threshold-audit] {len(fresh)} proposals queued, but cooldown was not retained: {exc}", flush=True)
        return len(fresh)
    except Exception as _e:  # noqa: BLE001
        print(f"[threshold-audit] proposal skipped: {_e}", flush=True)
        return 0
