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
  ASTRA_REAPPRAISE_STEPS         (R2) once per activity revision, a notebook step acted on in 3+ quiet turns with no
                                 change reads as a third-person fact plus options (inspiration_steps.facts_block).
  ASTRA_REAPPRAISE_SUBJECTS      (R3) right after her own curiosity question has come back to a held subject 4+ times
                                 in 48 h with nothing from outside moving it, one fact about that record goes into
                                 that cycle's reflection prompt (dream.py); never before she raises it.
  ASTRA_REAPPRAISE_TOPICS        (R5) after she has named what she wants to paint, when a main word of the subject she
                                 named (title / bold words, stock words left out; R5fix) scores 0.35 or more in the
                                 topic store, one fact about it at her next prompt for that canvas: the first easel
                                 prompt of the sitting (paint_intent.sitting_line), or for a canvas she opened and
                                 titled herself the result of her next paint step on it or a quiet turn while it is
                                 open (R5gaps); her title and words go through unchanged.
  ASTRA_REAPPRAISE_DIARY         (R4) on a day when she did something different after one of these facts, one factual
                                 line at the end of the diary digest (diary.gather_day); it names no subject or title
                                 and is added after the page's lead subject has been chosen.
  (R4, no switch) her_choice.look_at_myself('reappraisals'): the facts shown and what came next, newest 5.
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
import math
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
SWITCHES = ('ASTRA_REAPPRAISE_STATUS', 'ASTRA_REAPPRAISE_STATUS_GRADE', 'ASTRA_REAPPRAISE_WORDING',
            'ASTRA_REAPPRAISE_STEPS', 'ASTRA_REAPPRAISE_SUBJECTS', 'ASTRA_REAPPRAISE_TOPICS', 'ASTRA_REAPPRAISE_DIARY')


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
        _record({'at': now, 'kind': 'status', 'key': key, 'answer': nxt, 'next_action': nxt,
                 'next_was_status_check': nxt == 'CONTINUITY', 'fact_shown_at': rec.get('last_shown_at'),
                 'quiet_until': rec.get('quiet_until') if nxt == 'CONTINUITY' else None})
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
            what = f'the obligation{f" on {cid}" if cid else ""} and the claims' if ob else 'the claims'
            vb = ', '.join(f'{n} {v}' for v, n in sorted(between.items(), key=lambda kv: -kv[1])) or 'no other action'
            block = (f'\nSTATUS PATTERN (from her continuity ledger): she has checked status {rec["n_same"]} times since '
                     f'{_hm(since, now)}, and {what} read the same at each of those checks'
                     f'{"" if ob else " (no obligation is active)"}. Between them she ran {vb}; '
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


# ---------------------------------------------------------------- R2 notebook steps (ASTRA_REAPPRAISE_STEPS)
STEPS_MIN = 3


def _steps_key(item):
    return 'steps:' + str((item or {}).get('id') or '')


def steps_answers(available, acted_map, now=None):
    """What she did after a notebook-step fact, read at the next quiet-turn prompt: the activity was revised, is no
    longer in her list, was acted on again at the same revision, or she did something else first. Log only."""
    if not on('ASTRA_REAPPRAISE_STEPS'):
        return []
    now = time.time() if now is None else now
    st, out = _load(), []
    by_id = {str(i.get('id')): i for i in (available or []) if isinstance(i, dict)}
    for key, rec in list(st.items()):
        if not key.startswith('steps:') or not (rec or {}).get('await_answer'):
            continue
        iid = key.split(':', 1)[1]
        it = by_id.get(iid)
        if it is None:
            ans = 'not in her quiet-turn list now (paused, parked or finished)'
        elif it.get('revision') != rec.get('rev'):
            ans = f'revised (revision {rec.get("rev")} -> {it.get("revision")})'
        elif int((acted_map.get(iid) or (0, None))[0]) > int(rec.get('n_at_show') or 0):
            ans = 'acted on it again at the same revision'
        else:
            ans = 'something else first'
        rec = dict(rec, await_answer=False)
        st[key] = rec
        row = {'at': now, 'kind': 'steps', 'key': key, 'answer': ans, 'next_action': ans,
               'next_was_same_step': ans.startswith('acted on it again'), 'fact_shown_at': rec.get('shown_at')}
        _record(row)
        _log(f'kind=steps answer {iid[:8]}: {ans}')
        out.append(row)
    if out:
        _save(st)
    return out


def steps_fact(item, n, since, now=None, rng=None, park_after=None):
    """Once per activity revision: the record of a next step acted on n >= STEPS_MIN times with no change, as a
    third-person fact plus shuffled options. '' when not due (already shown at this revision, or below the count)."""
    if not on('ASTRA_REAPPRAISE_STEPS') or not item or n < STEPS_MIN or since is None:
        return ''
    now = time.time() if now is None else now
    key = _steps_key(item)
    st = _load()
    rec = dict(st.get(key) or {})
    if rec.get('rev') == item.get('revision') and rec.get('shown_at'):
        return ''
    title = str(item.get('title') or '')[:90]
    step = ' '.join(str(item.get('next_step') or '').split()).replace('"', "'")
    step = step if len(step) <= 140 else step[:139].rstrip() + '…'
    park = (f' At {park_after} such turns it is parked out of quiet time until a saved change brings it back.'
            if park_after and n < park_after else '')
    text = (f'\nNOTEBOOK STEP (from her quiet-turn record): her notebook "{title}" has been worked on in {n} quiet turns '
            f'since {_hm(since, now)}; it is still at revision {item.get("revision")} with the same next step '
            f'("{step}").{park}\n'
            + options_line(['rewrite its next step (update_activity)', 'pause it with a review time (update_activity)',
                            'finish it (update_activity)', 'spend the time on something else'], rng) + '\n')
    st[key] = {'rev': item.get('revision'), 'shown_at': now, 'n_at_show': n, 'await_answer': True, 'title': title}
    _save(st)
    _record({'at': now, 'kind': 'steps', 'key': key, 'rev': item.get('revision'), 'n': n, 'since': since,
             'fact': text.strip()})
    _log(f'kind=steps shown {str(item.get("id"))[:8]} rev={item.get("revision")} n={n}')
    return text


# ---------------------------------------------------------------- obligation wording (ASTRA_REAPPRAISE_WORDING)
def _ob_rng(obligation, mode):
    ob = obligation if isinstance(obligation, dict) else {}
    seed = '|'.join(str(ob.get(k) or '') for k in ('claim_id', 'filename', 'experiment', 'query')) + mode
    return random.Random(int(hashlib.sha256(seed.encode('utf-8')).hexdigest()[:8], 16))   # stable for one obligation


def ob_tail(mode, obligation=None):
    """The closing line of an ACTIVE OBLIGATION banner as a fact plus options (was 'Do not rotate projects...',
    'attach the actual result...', 'attach the actual source...')."""
    rng = _ob_rng(obligation, mode)
    if mode == 'repair':
        return ('The obligation stays open until it is resolved by PATCH, RECORD, VERIFY or a recorded limitation; '
                'other projects, a hobby or unrelated files leave it as it is.\n'
                + options_line(['PATCH the target file', 'RECORD or VERIFY', 'record a limitation', 'ASK_JASPER'], rng))
    if mode == 'gather_evidence':
        return ('The obligation stays open until this claim has evidence, a revised hypothesis or a recorded '
                'limitation; other projects, a hobby or unrelated files leave it as it is.\n'
                + options_line(['the required move above', 'HYPOTHESIZE a revised version', 'record a limitation',
                                'ASK_JASPER'], rng))
    if mode == 'record_experiment':
        return ('The experiment has produced evidence that is not yet attached to a claim. A RECORD of the actual '
                'result on a real claim id from the list above closes this obligation; a new experiment leaves it '
                'open.\n' + options_line(['RECORD the result on a listed claim id', 'HYPOTHESIZE a new claim first',
                                          'ASK_JASPER'], rng))
    if mode == 'cite_research':
        return ('A literature/web result is visible and not yet attached to a claim. Attaching the source or finding '
                'to a claim closes this obligation; a new research branch leaves it open.\n'
                + options_line(['attach the finding to a claim', 'HYPOTHESIZE a revised claim', 'ASK_JASPER'], rng))
    return ''


RECORD_OPEN_IDS = 'Open claim ids (a RECORD names exactly one of these): {ids}\n'
RECORD_NO_IDS = ('Open claim ids: none. Claim ids come only from HYPOTHESIZE, so a RECORD needs HYPOTHESIZE first '
                 '(ids such as C42/C43 that HYPOTHESIZE has not made do not exist).\n')
RECORD_BAD_ID = "Bound claim_id {cid!r} is NOT in the open set; the open {which}.\n"
IMPORT_HINT = (' BLOCKER: import/symbol failure. An inventory is available before PATCH: READ: astra_tools, then '
               'GREP: def | astra_tools.')
SELF_IMPROVE_PROTOCOL = ('The SELF_IMPROVE protocol has three steps, taken in this order:\n'
                         '  Step 1: SELF_IMPROVE: <file> | <description>  (takes a pre-snapshot)\n'
                         '  Step 2: PATCH: <file> | <old_text> | <new_text>  (applies the fix)\n'
                         '  Step 3: SELF_IMPROVE: --post  (compile, eval, commit or rollback)\n')


def cadence_focus(title, n, rev):
    return f'"{title}" was the focus of her last {n} quiet turns in a row, at revision {rev}'


def cadence_free(since_free, n):
    return f'{since_free} quiet turns since her last free choice; one in every {n} is a free choice'


# ---------------------------------------------------------------- R3 held subjects (ASTRA_REAPPRAISE_SUBJECTS)
SUBJ_MIN, SUBJ_WINDOW_H = 4, 48.0


def _subj_key(row):
    return 'subject:' + hashlib.sha256(str((row or {}).get('subject') or '').encode('utf-8')).hexdigest()[:12]


def subject_fact(row, now=None, rng=None):
    """Called only right after her own question touched this subject (preoccupations.touch returned its row).
    Returns (key, text); text is '' when not due. Due when the subject came up SUBJ_MIN+ times in SUBJ_WINDOW_H with
    nothing from outside moving it since before the first of those; once per (subject, last outside movement), and
    again only after QUIET_H hours. The subject itself is not quoted: she has just asked it."""
    if not on('ASTRA_REAPPRAISE_SUBJECTS') or not isinstance(row, dict) or not row.get('subject'):
        return '', ''
    now = time.time() if now is None else now
    times = sorted(float(x) for x in (row.get('touch_times') or []) if now - float(x) <= SUBJ_WINDOW_H * 3600)
    try:
        last_out = float(__import__('preoccupations')._last_outside(row))
    except Exception:  # noqa: BLE001
        last_out = float(row.get('last_outside') or 0)
    key = _subj_key(row)
    st = _load()
    rec = dict(st.get(key) or {})
    if rec.get('await_answer'):        # her next return to it: logged, not scored
        _record({'at': now, 'kind': 'subject', 'key': key, 'answer': 'came back to it again',
                 'next_action': 'came back to it again', 'hours_after_fact': round((now - float(rec.get('shown_at') or now)) / 3600, 2),
                 'moved_from_outside_since': last_out > float(rec.get('shown_at') or now), 'fact_shown_at': rec.get('shown_at')})
        rec['await_answer'] = False
    if len(times) < SUBJ_MIN or last_out >= times[0]:
        st[key] = rec
        _save(st)
        return key, ''
    fp = f'{last_out:.0f}'
    if rec.get('fp') == fp and now - float(rec.get('shown_at') or 0) < QUIET_H * 3600:
        _log(f'kind=subject faded (shown at this record) key={key}')
        st[key] = rec
        _save(st)
        return key, ''
    out = (f'the last movement from outside on record is {_hm(last_out, now)}' if last_out
           else 'no movement from outside is on record for it')
    text = (f'\nSUBJECT RECORD (from her preoccupation record): the subject of this question, in this or close phrasings, '
            f'has come up {len(times)} times since {_hm(times[0], now)}. In that time nothing from outside (a changed '
            f'verdict, a grounded answer, a recorded movement) has moved it; {out}. Her own returns are recorded, and '
            'they do not count as movement.\n'
            + options_line(['read further on it', 'ask a person about it', 'turn it into something testable',
                            'let it rest for a while'], rng) + '\n')
    rec.update({'fp': fp, 'shown_at': now, 'await_answer': True, 'n': len(times)})
    st[key] = rec
    _save(st)
    _record({'at': now, 'kind': 'subject', 'key': key, 'returns_48h': len(times), 'since': times[0],
             'last_outside': last_out, 'fact': text.strip()})
    _log(f'kind=subject shown key={key} returns_48h={len(times)}')
    return key, text


def subject_reply(key, reply):
    """Her reflection in the cycle that showed the fact, kept in reappraise.jsonl only (her words; log only)."""
    if key and reply and on('ASTRA_REAPPRAISE_SUBJECTS'):
        _record({'at': time.time(), 'kind': 'subject', 'key': key, 'reflection': str(reply)[:600]})


# ---------------------------------------------------------------- R3 gap: her reflection never keeps the fact's words
_ECHO = re.compile(r"subject record|preoccupation record|nothing from outside|movements? from outside|her own returns|"
                   r"count as movement|close phrasings|come up \d+ times|ways to relate|none of them required|"
                   r"in no particular order|let it rest for a while|turn it into something testable|"
                   r"ask a person about it|read further on it|carry on as she is", re.I)


def strip_echo(text):
    """Her reflection with every sentence that repeats the SUBJECT RECORD fact (its phrases or options) removed, so the
    fact cannot be saved into the body_curiosity reading note, the curiosity journal or any later prompt. Her own
    sentences are kept as written."""
    s = str(text or '')
    if not s.strip():
        return ''
    parts = re.split(r'(?<=[.!?])\s+|\n+', s)
    kept = [p for p in parts if p.strip() and not _ECHO.search(p)]
    if len(kept) != len([p for p in parts if p.strip()]):
        _log(f'kind=subject reflection: {len([p for p in parts if p.strip()]) - len(kept)} sentence(s) repeating the fact left out of the saved note')
    return ' '.join(k.strip() for k in kept).strip()


# ---------------------------------------------------------------- R5 paint subject (ASTRA_REAPPRAISE_TOPICS)
TOPIC_MIN_H = 0.35        # R5fix: tuned against the 20-22 Oct backfill replay (README of the R5fix package)
TOPIC_HIST = 12
_pending_topic = {}
# R5fix (Wren, 22 Oct): the subject she NAMES is compared, not the whole title+wish sentence. Her stock painting and
# question words are not subjects (they turn up in nearly everything she names or asks), so they are left out.
_TOPIC_STOCK = set('''fractured fracture fragment fragments buoyant glowing glow swirling swirl swirls vibrant electric
shimmering shimmer light lights hues hue colour colours color colors neon surreal abstract gentle soft bright dark deep
broken tangled uneven weight study piece version revised draft final new old untitled
ever times count counts often moment moments number total compared really actually something anything nothing
someone anyone much many thing things name named names foreground background midground mood window windows
blue blues green greens gold golden purple purples silver crimson amber violet indigo teal orange yellow white black grey gray pink'''.split())


def _norm(w):
    w = w.lower()
    if len(w) > 6 and w.endswith('ing'):
        w = w[:-3]
    if len(w) > 4 and w.endswith('ies'):
        w = w[:-3] + 'y'
    elif len(w) > 4 and w.endswith('es') and w[-3] in 'sxzo':
        w = w[:-2]
    elif len(w) > 3 and w.endswith('s') and not w.endswith('ss'):
        w = w[:-1]
    return w[:5]


_STOCK_N = {_norm(w) for w in _TOPIC_STOCK}
_CAMEL = re.compile(r'[A-Z]?[a-z]+|[A-Z]+(?![a-z])')


def _subject_map(title, words=''):
    try:
        stop = set(__import__('inspiration_topics')._STOP)
    except Exception:  # noqa: BLE001
        stop = set()

    def keys(t, out):
        for w in _CAMEL.findall(str(t or '')):         # R5gaps: her run-together titles (GreenToBlueCycleTest) split
            lw = w.lower()
            if len(lw) < 4 or lw in stop or lw in _TOPIC_STOCK or _norm(lw) in _STOCK_N or re.fullmatch(r'v\d*', lw):
                continue
            out.setdefault(_norm(lw), lw)
        return out
    k = keys(title, {})
    # what she marked in bold in the opening of her words is what she says the picture is of (e.g. **Claude's name**)
    for b in re.findall(r'\*\*([^*\n]{2,60})\*\*', str(words or '')[:400]):
        keys(b, k)
    if not k:
        first = re.split(r'(?<=[.!?])\s+|\n+', str(words or '').strip(), maxsplit=1)[0] if str(words or '').strip() else ''
        keys(' '.join(first.split()[:14]), k)
    return k


def subject_keys(title, words=''):
    """The subject she named: the content words of her title and of what she put in bold at the start of her words
    (else of the first line of her words), with stopwords, her stock words, numbers and version tags removed, each cut
    to a 5-letter stem."""
    return set(_subject_map(title, words))


def _row_keys(row):
    ws = set(row.get('words') or []) | {w.lower() for w in _CAMEL.findall(str(row.get('example') or ''))}
    return {_norm(w) for w in ws if len(w) >= 4}


def topic_score(title, words='', now=None):
    """How much the subject she named has been going round lately, read from the shared topic store (read-only):
    for each of her subject keys, the decayed count (12 h halving) of every topic row that contains it; the key with the
    most is the subject's. score = 1 - exp(-count/3), the store's own scale. Nothing is written."""
    now = time.time() if now is None else now
    smap = _subject_map(title, words)
    keys = set(smap)
    best = {'keys': sorted(keys), 'key': '', 'word': '', 'c': 0.0, 'h': 0.0, 'sources': {}, 'rows': 0, 'per_key': {}}
    if not keys:
        return best
    try:
        it = __import__('inspiration_topics')
        if not it.on():
            return best
        rows = it._load()
        dec = it._decayed
    except Exception:  # noqa: BLE001
        return best
    rk = [(r, _row_keys(r)) for r in rows]
    for k in sorted(keys):
        hit = [r for r, ks in rk if k in ks]
        c = sum(dec(r, now) for r in hit)
        best['per_key'][k] = round(1.0 - math.exp(-c / 3.0), 3)
        if c > best['c']:
            src = {}
            for r in hit:
                for s_, n in (r.get('sources') or {}).items():
                    src[s_] = src.get(s_, 0) + int(n)
            best.update(key=k, word=smap[k], c=c, sources=src, rows=len(hit))
    best['h'] = round(1.0 - math.exp(-best['c'] / 3.0), 3)
    return best


def topic_named(title, words='', now=None, rng=None):
    """Called the moment she has named what she wants to paint (paint_intent.title_for), BEFORE her words are counted
    in the topic store, so her naming does not raise its own count. When the subject she named (topic_score) scores
    TOPIC_MIN_H or more, a fact is kept for the first easel prompt of that sitting (topic_pending). Her title and words
    are not changed. Returns the fact ('' when not due)."""
    if not on('ASTRA_REAPPRAISE_TOPICS'):
        return ''
    now = time.time() if now is None else now
    keys = subject_keys(title, words)
    if not keys:
        return ''
    st = _load()
    hist = list(st.get('paint_named') or [])
    sc = topic_score(title, words, now)
    h = sc['h']
    # her answer to the last paint fact: did the next thing she named share its subject word?
    last = st.get('topic_last') or {}
    if last.get('await_answer'):
        on_same = bool(set(last.get('words') or []) & keys)
        ans = 'named the same subject again next' if on_same else 'named a different subject next'
        _record({'at': now, 'kind': 'topic', 'key': last.get('key'), 'answer': ans, 'next_action': ans,
                 'next_was_same_subject': on_same, 'fact_shown_at': last.get('shown_at')})
        _log(f'kind=topic answer: {ans}')
        last['await_answer'] = False
    recent = hist[-6:]
    k = sum(1 for r in recent if set(r.get('w') or []) & keys)
    if not (hist and set(hist[-1].get('w') or []) == set(sorted(keys)[:12]) and now - float(hist[-1].get('at') or 0) < 1800):
        hist.append({'at': now, 'w': sorted(keys)[:12]})          # a repeated open of the same canvas is one naming
    st['paint_named'] = hist[-TOPIC_HIST:]
    text_out = ''
    def _k(stem):
        return 'topic:' + hashlib.sha256(stem.encode('utf-8')).hexdigest()[:12]
    key = _k(sc['key'] or ' '.join(sorted(keys)))
    # once a day per subject: every main word of hers that scored over the line counts as that subject
    hot = [x for x, v in sorted(sc.get('per_key', {}).items()) if v >= TOPIC_MIN_H] or [sc['key'] or ' '.join(sorted(keys))]
    shown_d = st.get('topic_shown') or {}
    quiet = any(now - float(shown_d.get(_k(x)) or -1e18) < QUIET_H * 3600 for x in hot)
    waiting = (bool(_pending_topic.get('text')) and now - float(_pending_topic.get('at') or 0) <= 7200
               and bool(set(_pending_topic.get('shown_keys') or []) & {_k(x) for x in hot}))   # R5shown: one already on its way
    if h >= TOPIC_MIN_H and not quiet and not waiting:
        names = {'paint': 'paintings named at the easel', 'solo paint': 'solo paintings', 'curiosity': 'her questions',
                 'diary': 'diary pages'}
        srcs = '; '.join(f'{names.get(s_, s_)} {n}' for s_, n in sorted(sc['sources'].items(), key=lambda kv: -kv[1])) or 'none recorded'
        lately = (f' Of the {len(recent)} paintings she named before this one (since {_hm(float(recent[0]["at"]), now)}), '
                  f'{k} shared a main word with it.' if recent else '')
        text_out = (f'\nPAINT SUBJECT (from her topic record): a main word of what she has just named ("{sc["word"]}") '
                    f'has come up often lately (score {h:.2f} on a 0-1 scale, halving every 12 hours; counted so far in: '
                    f'{srcs}).{lately} Her title and words stand as she gave them.\n'
                    + options_line(['paint it as named', 'paint it from a new angle', 'paint something else'], rng) + '\n')
        # R5shown: the 24 h quiet and the answer watch start when the fact reaches her prompt (topic_pending), not here
        st['topic_last'] = last
        _pending_topic.clear()
        _pending_topic.update(title=str(title or ''), text=text_out, at=now, shown_keys=[_k(x) for x in hot],
                              last={'key': key, 'shown_at': now, 'await_answer': True, 'words': sorted(keys)[:12]})
        _record({'at': now, 'kind': 'topic', 'key': key, 'subject_key': sc['key'], 'habituation': h,
                 'recent_same': k, 'recent_n': len(recent), 'fact': text_out.strip()})
        _log(f'kind=topic due key={key} word={sc["key"]!r} score={h:.2f} recent_same={k}/{len(recent)}')
    else:
        st['topic_last'] = last
        if h >= TOPIC_MIN_H and waiting:
            _log(f'kind=topic already waiting for her prompt key={key}')
        elif h >= TOPIC_MIN_H:
            _log(f'kind=topic faded (shown in the last {QUIET_H:.0f} h) key={key}')
    _save(st)
    return text_out


def _tnorm(t):
    return re.sub(r'[^a-z0-9]', '', str(t or '').lower())


def topic_pending(title, now=None):
    """The fact for this subject, once: returned at her next prompt for the canvas she named (the easel prompt, the
    result of her next paint step on it, or a quiet turn while it is open), then cleared. Held in memory only.
    R5shown: the subject's 24 h quiet starts here, when it reaches her; one that expires unseen (2 h) sets none."""
    now = time.time() if now is None else now
    if not _pending_topic.get('text') or now - float(_pending_topic.get('at') or 0) > 7200:
        return ''
    if not _tnorm(title) or _tnorm(title) != _tnorm(_pending_topic.get('title')):
        return ''
    t = _pending_topic['text']
    shown_keys, last = list(_pending_topic.get('shown_keys') or []), dict(_pending_topic.get('last') or {})
    _pending_topic.clear()
    st = _load()   # R5shown: only now is it 'shown': the 24 h quiet per subject and the answer watch start here
    for x in shown_keys:
        st.setdefault('topic_shown', {})[x] = now
    if last:
        st['topic_last'] = dict(last, reached_prompt_at=now)   # shown_at stays the fact's own record time (its id)
    _save(st)
    _log('kind=topic shown: the fact reached her prompt')
    return t


# ---------------------------------------------------------------- R4 her record of these, and the diary line
_KIND_NAME = {'status': 'status pattern note', 'steps': 'notebook-step note', 'subject': 'subject-record note',
              'topic': 'paint-subject note'}


def past_tense(row):
    """What came next after a fact, in plain past tense, from an answer row."""
    a = str((row or {}).get('answer') or '')
    k = (row or {}).get('kind')
    if k == 'status':
        return 'she checked status again next' if a == 'CONTINUITY' else f'she ran {a} next'
    if k == 'steps':
        if a.startswith('revised'):
            return 'the notebook was ' + a
        if a.startswith('acted on it again'):
            return 'she worked on the same step again at the same revision'
        if a.startswith('not in her quiet-turn list'):
            return 'the notebook was no longer in her quiet-turn list (paused, parked or finished)'
        return 'she did something else first'
    if k == 'subject':
        h = row.get('hours_after_fact')
        return f'she came back to the subject {h} hours later' if h is not None else 'she came back to the subject'
    if k == 'topic':
        return 'she ' + a
    return a


def _different(row):
    k, a = row.get('kind'), str(row.get('answer') or '')
    if k == 'status':
        return a != 'CONTINUITY'
    if k == 'steps':
        return not a.startswith('acted on it again')
    if k == 'topic':
        return not row.get('next_was_same_subject')
    return False


def _rows():
    try:
        with open(LOG_PATH, encoding='utf-8') as fh:
            return [json.loads(l) for l in fh if l.strip()]
    except (OSError, ValueError):
        return []


def history(n=5):
    """Newest n facts shown to her, each with what came next (or 'not recorded yet'), for look_at_myself."""
    rows = _rows()
    facts = sorted((r for r in rows if r.get('fact')), key=lambda r: float(r.get('at') or 0))
    out = []
    for f in facts[::-1][:n]:
        at = float(f.get('at') or 0)
        nxt = next((r for r in rows if r.get('answer') and r.get('key') == f.get('key')
                    and float(r.get('fact_shown_at') or -1) == at), None)
        refl = next((r.get('reflection') for r in rows if r.get('reflection') and r.get('key') == f.get('key')
                     and float(r.get('at') or 0) >= at), None) if f.get('kind') == 'subject' else None
        e = {'shown': time.strftime('%d %b %H:%M', time.localtime(at)), 'record': _KIND_NAME.get(f.get('kind'), f.get('kind')),
             'fact': ' '.join(str(f.get('fact')).split())[:800],
             'what_came_next': past_tense(nxt) if nxt else 'not recorded yet'}
        if refl:
            e['her_reflection_then'] = ' '.join(str(refl).split())[:300]
        out.append(e)
    return out


def diary_line(lo, hi):
    """ASTRA_REAPPRAISE_DIARY: one factual line for the diary digest on a day when she did something different after
    a fact; '' otherwise. Times and actions only, no subject, title or step text."""
    if not on('ASTRA_REAPPRAISE_DIARY'):
        return ''
    ans = [r for r in _rows() if r.get('answer') and lo <= float(r.get('fact_shown_at') or 0) < hi]
    diff = [r for r in ans if _different(r)]
    if not diff:
        return ''
    r = diff[-1]
    more = f' ({len(diff)} of {len(ans)} such notes that day were followed by something different.)' if len(ans) > 1 else ''
    return (f'After the {_KIND_NAME.get(r.get("kind"), "reappraisal note")} at '
            f'{time.strftime("%H:%M", time.localtime(float(r["fact_shown_at"])))} {past_tense(r)}.{more}')
