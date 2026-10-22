"""Reappraisal, stage R1 (Wren, 22 Oct 2026; Jasper approved 18:55 BST: 'Build all five in stages, and reword the
instruction lines').

Rumination is coming back to the same thing with no new information; reappraisal is stepping back to see it
differently or to decide what to do. This module supplies the step back as plain facts from her own records, in the
third person ('she'), with an open, shuffled set of ways to relate to them. 'nothing' is always one of them. The code
never picks for her, never writes a want for her, never names a subject she has not raised herself, and never calls a
tool for her.

Switches (default 1; 0 = the old behaviour exactly):
  ASTRA_REAPPRAISE_STATUS        the status pattern fact on an unchanged CONTINUITY check; the oracle no longer
                                 predicts GOAL_ADVANCED for a status check; the free-mode line is a fact, not an order.
  ASTRA_REAPPRAISE_STATUS_GRADE  a status check that finds nothing new since the previous check is left ungraded by the
                                 critic (neither rewarded nor punished).
  ASTRA_REAPPRAISE_WORDING       the existing instruction lines (status nudge, stuck check, status cap note, carry
                                 choice, notebook stall, tiredness/unchanged records) read as third-person facts plus
                                 options.

Fading (so the fact does not become a new loop; Xu et al. 2022 self-reinforcement): one weight per key, +1 per show,
halving every HALF_LIFE_H hours; shown only while the weight is below THRESHOLD, at most once per run of consecutive
status checks, and not for QUIET_H hours after she checks status again straight after seeing it ('carry on').
Nothing here is written into the topic, preoccupation or diary stores.
State: reappraise_state.json; record: reappraise.jsonl (fact shown, and the verb she used next). Log tag [REAPPRAISE].
"""
import hashlib
import json
import os
import random
import re
import time
from pathlib import Path

BASE = Path(__file__).parent
STATE_PATH = BASE / 'reappraise_state.json'
LOG_PATH = BASE / 'reappraise.jsonl'
HALF_LIFE_H = 6.0
THRESHOLD = 1.5
QUIET_H = 24.0
MIN_SAME = 2            # the fact needs at least this many checks with the same reading
SAME_MARK = 'UNCHANGED SINCE THE PREVIOUS STATUS CHECK'
SWITCHES = ('ASTRA_REAPPRAISE_STATUS', 'ASTRA_REAPPRAISE_STATUS_GRADE', 'ASTRA_REAPPRAISE_WORDING')


def on(name):
    return os.environ.get(name, '1').strip().lower() not in ('0', 'off', 'false', 'no')


def _log(msg):
    try:
        from log import get_logger  # noqa: PLC0415
        get_logger('REAPPRAISE').info('[REAPPRAISE] ' + msg)
    except Exception:  # noqa: BLE001
        pass


def _hm(ts, now=None):
    now = time.time() if now is None else now
    if now - ts > 20 * 3600:
        return time.strftime('%a %d %b %H:%M', time.localtime(ts))
    return time.strftime('%H:%M', time.localtime(ts))


def _load():
    try:
        with open(STATE_PATH, encoding='utf-8') as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(d):
    try:
        tmp = str(STATE_PATH) + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as fh:
            json.dump(d, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, STATE_PATH)
    except OSError:
        pass


def _record(row):
    try:
        with open(LOG_PATH, 'a', encoding='utf-8') as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + '\n')
    except OSError:
        pass


def weight_now(rec, now):
    w = float((rec or {}).get('weight') or 0.0)
    at = (rec or {}).get('weight_at')
    at = now if at is None else float(at)
    return w * 0.5 ** (max(0.0, now - at) / (HALF_LIFE_H * 3600.0))


def options(items, rng=None):
    """Shuffled, 'nothing' always present (last-but-random is still random: it is shuffled with the rest)."""
    opts = [o for o in dict.fromkeys(x.strip() for x in (items or []) if x and x.strip())]
    if 'carry on as she is' not in opts:
        opts.append('carry on as she is')
    if 'nothing' not in opts:
        opts.append('nothing')
    (rng or random).shuffle(opts)
    return opts


def options_line(items, rng=None):
    return 'Possible ways to relate to this, none of them required, in no particular order: ' + '; '.join(options(items, rng)) + '.'


# ---------------------------------------------------------------- status (CONTINUITY)
def status_fingerprint(obligation, claims=None):
    """What a status check could tell her that is new: the obligation's identity and named move, and the claims'
    contents. Cycle counters and timestamps are left out (they change every cycle and carry no news)."""
    ob = obligation if isinstance(obligation, dict) else {}
    keep = {k: str(ob.get(k) or '') for k in ('mode', 'claim_id', 'required_next_move', 'error_type', 'filename',
                                               'experiment', 'result_ref', 'exception')}
    cl = []
    for c in claims or []:
        if not isinstance(c, dict):
            continue
        try:
            import continuity  # noqa: PLC0415
            sig = continuity.claim_signature(c)
        except Exception:  # noqa: BLE001
            sig = json.dumps({k: c.get(k) for k in ('status', 'evidence', 'verdict', 'text')}, sort_keys=True, default=str)
        cl.append((str(c.get('id') or ''), str(sig)))
    raw = json.dumps([keep, sorted(cl)], sort_keys=True, default=str)
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()[:16]


def status_key(workspace):
    return 'status:' + hashlib.sha256(str(workspace or '').encode('utf-8')).hexdigest()[:10]


def _verbs_between(events, since):
    counts = {}
    for ev in events or []:
        try:
            if float(ev.get('ts') or 0) < since:
                continue
        except (TypeError, ValueError):
            continue
        v = str(ev.get('verb') or '').upper()
        if v and v != 'CONTINUITY':
            counts[v] = counts.get(v, 0) + 1
    return counts


def status_options(obligation):
    ob = obligation if isinstance(obligation, dict) else {}
    cid = str(ob.get('claim_id') or '').strip()
    req = str(ob.get('required_next_move') or '').strip()
    items = []
    if ob:
        items.append(f'look at the obligation from another angle (HYPOTHESIZE a sharper version of {cid})' if cid
                     else 'look at the obligation from another angle (HYPOTHESIZE)')
        if req and not req.upper().startswith('CONTINUITY'):
            items.append(f'take the move the obligation names ({req[:140]})')
        items.append('ask Jasper about it (ASK_JASPER)')
        items.append('leave it be: an obligation that does not change parks as stuck after its cycles run out')
    else:
        items.append('something of her own choosing')
    return items


def status_check(workspace, obligation, claims, events, now=None, rng=None):
    """Called once per CONTINUITY call, before its reply is built. Returns (same_line, pattern_block).
    same_line is the short fact that this reading matches the previous check (ASTRA_REAPPRAISE_STATUS_GRADE uses it to
    leave the check ungraded); pattern_block is the faded third-person pattern fact plus options (ASTRA_REAPPRAISE_STATUS).
    Either may be ''. events are the ledger events before this call."""
    grade, status = on('ASTRA_REAPPRAISE_STATUS_GRADE'), on('ASTRA_REAPPRAISE_STATUS')
    if not (grade or status):
        return '', ''
    now = time.time() if now is None else now
    fp = status_fingerprint(obligation, claims)
    key = status_key(workspace)
    st = _load()
    rec = dict(st.get(key) or {})
    evs = list(events or [])
    prev_verb = str((evs[-1] or {}).get('verb') or '').upper() if evs else ''
    # her answer to the last fact: the verb she used next ('carry on' when that was another status check)
    if rec.get('await_answer'):
        # events after the fact was shown; the first is the check that showed it, the next is what she did after
        after = [e for e in evs if float((e or {}).get('ts') or 0) >= float(rec.get('last_shown_at') or 0)][1:]
        nxt = str(after[0].get('verb') or '').upper() if after else 'CONTINUITY'
        if nxt == 'CONTINUITY':
            rec['quiet_until'] = now + QUIET_H * 3600
        _record({'at': now, 'kind': 'status', 'key': key, 'answer': nxt})
        _log(f'kind=status answer next_verb={nxt}' + (' -> quiet 24 h (carry on)' if nxt == 'CONTINUITY' else ''))
        rec['await_answer'] = False
    same = rec.get('fp') == fp and rec.get('last_check_at') is not None
    if same:
        rec['n_same'] = int(rec.get('n_same') or 1) + 1
    else:
        rec.update({'fp': fp, 'n_same': 1, 'first_same_at': now, 'quiet_until': 0})
    prev_check = rec.get('last_check_at')
    rec['last_check_at'] = now
    same_line = ''
    if same and grade:
        same_line = (f'{SAME_MARK} at {_hm(float(prev_check), now)}: the obligation and claims read the same as then.')
    block = ''
    if status and same and rec['n_same'] >= MIN_SAME:
        w = weight_now(rec, now)
        in_run = prev_verb == 'CONTINUITY' and rec.get('shown_in_run')
        if in_run:
            why = 'once per run'
        elif now < float(rec.get('quiet_until') or 0):
            why = 'quiet after carry on'
        elif w >= THRESHOLD:
            why = f'weight {w:.2f}'
        else:
            why = ''
        if why:
            _log(f'kind=status faded ({why}) fp={fp} checks_same={rec["n_same"]}')
        else:
            since = float(rec.get('first_same_at') or now)
            between = _verbs_between(evs, since)
            ob = obligation if isinstance(obligation, dict) else {}
            cid = str(ob.get('claim_id') or '').strip()
            what = (f'the obligation{f" on {cid}" if cid else ""} and the claims' if ob else 'no obligation is active, and the claims')
            vb = ', '.join(f'{n} {v}' for v, n in sorted(between.items(), key=lambda kv: -kv[1])) or 'no other action'
            block = (f'\nSTATUS PATTERN (from her continuity ledger): she has checked status {rec["n_same"]} times since '
                     f'{_hm(since, now)}, and {what} read the same at each of those checks. Between them she ran {vb}; '
                     'those results are in the ledger whether or not status is checked.\n'
                     + options_line(status_options(obligation), rng))
            rec['weight'] = w + 1.0
            rec['weight_at'] = now
            rec['last_shown_at'] = now
            rec['await_answer'] = True
            rec['shown_in_run'] = True
            _record({'at': now, 'kind': 'status', 'key': key, 'fp': fp, 'checks_same': rec['n_same'],
                     'since': since, 'between': between, 'fact': block.strip()})
            _log(f'kind=status shown fp={fp} checks_same={rec["n_same"]} weight={w + 1.0:.2f}')
    if prev_verb != 'CONTINUITY' and not block:
        rec['shown_in_run'] = False
    st[key] = rec
    _save(st)
    return same_line, block


def ungraded_status(action_log):
    """ASTRA_REAPPRAISE_STATUS_GRADE: True when this cycle was a status check that found nothing new (the reply
    carries SAME_MARK, or the receipt is CONTINUITY_RECHECKED). The critic then skips the cycle."""
    if not on('ASTRA_REAPPRAISE_STATUS_GRADE'):
        return False
    text = str(action_log or '')
    if 'CONTINUITY' not in text.upper():
        return False
    receipts = re.findall(r'(?m)^\s*\[OUTCOME\]:\s*([A-Z_]+)\s*\(', text)
    if receipts:
        if receipts[-1] == 'CONTINUITY_RECHECKED':
            return True
        if receipts[-1] != 'CONTINUITY_REPORTED':
            return False
    return SAME_MARK in text


# ---------------------------------------------------------------- reworded instruction lines (ASTRA_REAPPRAISE_WORDING)
FREE_MODE = ('No obligation is active. Her open questions, claims and notebooks are on record; what she does next, '
             'including nothing, is open.')
FREE_CONTINUITY = ('No continuity obligation is active. The paper, the roadmap and the current evidence are on record; '
                   'the next move is open, including nothing.')


def status_nudge_text(streak, obligation, research_refused=False):
    ob = obligation if isinstance(obligation, dict) else {}
    cid = str(ob.get('claim_id') or '').strip()
    req = str(ob.get('required_next_move') or '').strip()
    items = []
    if ob:
        if research_refused:
            items.append(f'EXPERIMENT: <name>@{cid or "<claim>"} with one named value per quantity, then RECORD the result '
                         '(RESEARCH is closed: nobody requested it, so it would be refused)')
        elif req:
            items.append(f'the move the obligation names ({req[:140]})')
        items.append(f'HYPOTHESIZE a sharper version of {cid}' if cid else 'HYPOTHESIZE')
        items.append('ASK_JASPER')
    else:
        items.append('something of her own choosing (no obligation is active)')
    return (f'\nSTATUS UNCHANGED: this is her status check {streak + 1} in a row, and nothing changed in between; '
            'another check reads the same.\n' + options_line(items))


def stuck_text(cid, n, k):
    return (f'\nSTUCK CHECK: {cid} has held this obligation for {n} of {k} cycles with nothing changing. At {k} it parks '
            'as stuck (not done) and stops holding her free time. '
            + options_line([f'HYPOTHESIZE a sharper, measurable version of {cid}', 'ASK_JASPER for help', 'leave it']))


def cap_text(streak, req):
    return (f'\n>>> CONTINUITY is not offered this cycle: she has checked status {streak} times in a row and nothing '
            'changed in between. It comes back after any other action.'
            + (f' The move her obligation names is available as a tool: {req}.' if req else '') + '\n')


def carry_prompt(listing, subject):
    return ('She carries three subjects now, the most she carries at once:\n' + listing + '\n\n'
            'A fourth has come up in her own question:\n  ' + subject[:200] + '\n\n'
            'Possible, none of them required: put one of the three down to make room for it (a line '
            '"PUT DOWN <number> -- <her reason>"); keep all three and leave the new one aside ("KEEP ALL THREE -- <her '
            'reason>"); or nothing. Any other reply leaves things as they are.')


CARRY_SYSTEM = 'A choice about what she carries; hers to make, or not.'

STALL = ('Notebook note not saved: three consecutive saved notes kept the same next step while the notebook text changed. '
         'update_activity can change next_step, pause with a review time, or finish the activity; leaving it as it is '
         'is also possible.')


def notebook_header():
    return '\nHER OWN RECORD, MEASURED (notebook steps):\n'
