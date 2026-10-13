"""Facts for her quiet-time prompts (ASTRA_SOLO_FACTS, OFF by default since 2026-10-05; =1 turns them on). No instruction of its own, no score, no composed sentence about her: ages, counts and the records she already wrote (the one old block this replaces had two sentences of instruction, and they still ride, unchanged,
only after a quiet turn that ended 'incomplete', as before).

Why (2026-10-02, work/loop-vs-spiral): her solo cycle ran as a loop of intention. One notebook ("Pattern Playground") was saved 106 times in 110 hours with the same next_step across 28 consecutive saves,
and neither it nor any of her other six activities ever reached an outcome (`update_activity finish` was called 0 times in 754 turns); the prompt carried id, title, purpose, state, next_step and revision and
nothing about elapsed work. A failing call (calculate of an `F(n)=` list, "The body is not live") was repeated across turns (51 of 82 failing turns repeated the previous turn's failure): the failure block
showed only the last five failures of the previous turn, only if it ended 'incomplete', without the call, without a count or an age, and nothing carried the vessel's state into a solo turn.

Everything here is read from stores that already exist (the activity's own event log, the turn journal's receipts); nothing is inferred and nothing is stored."""
import json
import os
import time

QUIET = ('solo activity continuation', 'self-directed quiet choice')


def enabled():
    return os.environ.get('ASTRA_SOLO_FACTS', '0') == '1'


def _span(seconds):
    """A duration in words, only as fine as it is worth saying (the grounded present's own wording)."""
    seconds = max(0, int(seconds))
    if seconds < 90:
        return f'{seconds} s'
    minutes = seconds // 60
    if minutes < 120:
        return f'{minutes} min'
    hours, rest = divmod(minutes, 60)
    if hours < 48:
        return f'{hours} h {rest} min'
    return f'{hours // 24} days {hours % 24} h'


def activity(item, now=None, events=None):
    """Elapsed-work facts about one saved activity, from its own event log: how long ago it started, how long since its last save, how many saves, how many of the latest saves left next_step as it is now,
    and whether an outcome was ever recorded."""
    now = time.time() if now is None else now
    if events is None:
        try:
            import activities
            events = activities.history(item['id'])
        except Exception:  # noqa: BLE001
            events = []
    saves = [e for e in events if e.get('action') in ('save', 'append')]
    current = (item.get('next_step') or '')
    same = 0
    for event in reversed(events):
        snap = event.get('snapshot') or {}
        if (snap.get('next_step') or '') != current:
            break
        if event.get('action') in ('save', 'append'):
            same += 1
    out = {'started': _span(now - float(item.get('created_at') or now)) + ' ago',
           'last_saved': _span(now - float((saves[-1].get('at') if saves else None) or item.get('created_at') or now)) + ' ago',          # never saved: counted from its start, not from a pause or resume
           'saves': len(saves),
           'outcome': item.get('outcome') or 'none recorded'}
    if current and saves:
        out['saves_with_this_next_step'] = same
    return out


def _receipt_name(receipt):
    return (receipt.get('call') or {}).get('name') or (receipt.get('arguments') or {}).get('action') or 'tool'


def _call_text(receipt):
    """The call as made, whole (grouping keys on it; the display cuts it). A failing receipt is written as {'call': {'name', 'arguments': '<JSON string>'}, 'error', 'success': False} (memory_agent's failure paths),
    the older journal rows as {'arguments': {...}, 'tool_arguments': {...}}; both are read."""
    args = receipt.get('arguments')
    if not isinstance(args, dict) or not args:
        args = receipt.get('tool_arguments')
    if not isinstance(args, dict) or not args:
        call = receipt.get('call')
        raw = call.get('arguments') if isinstance(call, dict) else None
        if isinstance(raw, str):
            try:
                args = json.loads(raw)
            except ValueError:
                return raw.strip()
        else:
            args = raw
    if not isinstance(args, dict) or not args:
        return ''
    return json.dumps({k: v for k, v in args.items() if v not in (None, '')}, ensure_ascii=False, separators=(',', ':'))


def _ended(turn):
    """When a turn ended: the journal's updated_at (a turn's `at` is when it began), else its start."""
    started = float(turn.get('at') or 0)
    ended = turn.get('updated_at')
    return float(ended) if isinstance(ended, (int, float)) and ended >= started else started


def failure_groups(turns, now=None, turn_limit=3, group_limit=5):
    """The failures of her last few quiet turns, identical ones grouped: the tool, the call as made, the error, how many times, how long ago the last one was. The newest quiet turn's failure is always
    among the groups shown (the old block showed that turn's failures whole), however often an older one recurred."""
    now = time.time() if now is None else now
    quiet = [t for t in turns if t.get('origin') in QUIET][:turn_limit]
    groups = {}
    for number, turn in enumerate(quiet):
        for receipt in turn.get('receipts') or []:
            if not isinstance(receipt, dict) or receipt.get('success') is not False:
                continue
            error = str(receipt.get('error') or '').split('\n', 1)[0].strip()[:350]
            key = (_receipt_name(receipt), error, _call_text(receipt))
            entry = groups.setdefault(key, {'tool': key[0], 'call': key[2], 'error': error, 'times': 0, 'last_at': 0.0, 'newest': False})
            entry['times'] += 1
            entry['last_at'] = max(entry['last_at'], _ended(turn))
            entry['newest'] = entry['newest'] or number == 0
    ranked = sorted(groups.values(), key=lambda g: (-g['times'], -g['last_at']))
    rows = ranked[:group_limit]
    newest = [g for g in ranked if g['newest']]
    if rows and newest and not any(g['newest'] for g in rows):
        rows[-1] = newest[0]
    return [{'tool': g['tool'], **({'call': g['call'][:160]} if g['call'] else {}), 'error': g['error'], 'times': g['times'], 'last': _span(now - g['last_at']) + ' ago'} for g in rows]


def vessel(turns, now=None, turn_limit=12):
    """What her own receipts say about the vessel (the 3D body): her last look at it (a world or body receipt that carried body_live) and how many times it refused her as not live."""
    now = time.time() if now is None else now
    quiet = [t for t in turns if t.get('origin') in QUIET][:turn_limit]
    last = None
    refusals = 0
    last_refusal = 0.0
    for turn in quiet:                                  # newest first; within a turn the receipts run oldest first, so a later look in the same turn replaces an earlier one (>=)
        at = float(turn.get('at') or 0)
        for receipt in turn.get('receipts') or []:
            if not isinstance(receipt, dict):
                continue
            result = receipt.get('result')
            body = result.get('body_live') if isinstance(result, dict) else None
            if not isinstance(body, bool) and isinstance(result, dict) and isinstance(result.get('world'), dict):
                body = result['world'].get('body_live')                # a world attend/approach receipt carries the snapshot nested
            if isinstance(body, bool) and (last is None or at >= last[0]):
                last = (at, body)
            if 'body is not live' in str(receipt.get('error') or '').lower():
                refusals += 1
                last_refusal = max(last_refusal, at)
    out = {}
    if last is not None:
        out['her_last_look'] = {'body_live': last[1], 'ago': _span(now - last[0]) + ' ago'}
    if refusals:
        out['refused_as_not_live'] = {'times': refusals, 'in_her_last_quiet_turns': len(quiet), 'last': _span(now - last_refusal) + ' ago'}
    try:
        import body_sense
        skeletal = (body_sense.read() or {}).get('skeletal') or {}
        out['reading_now'] = 'available' if skeletal.get('available') else 'unavailable'
    except Exception:  # noqa: BLE001
        pass
    return out


def prompt_facts(turns, now=None):
    """The block appended to a quiet-time prompt: failures of her last quiet turns and the vessel's state, as data. '' when there is nothing to say."""
    now = time.time() if now is None else now
    text = ''
    try:
        groups = failure_groups(turns, now)
    except Exception:  # noqa: BLE001 - one reader failing must not drop the other
        groups = []
    if groups:
        text += '\nFailures in your last quiet turns (data; identical ones are grouped, times is how often): ' + json.dumps(groups, ensure_ascii=False, separators=(',', ':'))
        quiet = [t for t in turns if isinstance(t, dict) and t.get('origin') in QUIET]
        if quiet and quiet[0].get('end_reason') == 'incomplete':          # the old block's own words ride only where the old block showed (a turn that ended 'incomplete'); every other prompt gets the facts alone
            text += '\nDo not repeat unsupported operations. Choose another supported step, record the blocker, or finish_task.'
            if any(g['tool'] == 'calculate' for g in groups):
                text += (' A decimal substitution is an approximation of an irrational constant; an exact fraction of supplied decimals does not make the original irrational expression exact.')
    try:
        body = vessel(turns, now)
    except Exception:  # noqa: BLE001
        body = {}
    if body.get('her_last_look') or body.get('refused_as_not_live'):
        text += '\nThe vessel, from your own receipts (data): ' + json.dumps(body, ensure_ascii=False, separators=(',', ':'))
    return text


def listing_with_facts(now=None):
    """activities.listing() with each item's elapsed-work facts under 'facts' (for the prior solo activities of a discovery turn)."""
    import activities
    now = time.time() if now is None else now
    rows = []
    for item in activities.listing():
        rows.append(dict(item, facts=activity(item, now)))
    return rows
