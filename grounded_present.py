"""One grounded present (Milestone A, 2026-09-16).

A compact projection of evidence that is already on record, rendered for the
model before every generation of a conversation turn. It binds each fact to
its subject, its time and freshness, its measurement status, the action and
actor it belongs to, and the scope of any retrieval, and it lists what the
evidence leaves unknown. It owns no state: the body packet, the receipts and
the journal stay authoritative, and a snapshot is a frozen copy of what one
generation was shown.

It establishes relationships ("this reading is of Astra's simulated body",
"this event belongs to an automatic controller command", "this search covered
one window of one record"). It never supplies a conclusion, a decision, a
reason or a sentence for her to say.

Reversal: ASTRA_GROUNDED_PRESENT=0 removes the projection from every path and
restores the earlier body_now/body_at_turn_start fields; nothing it referenced
is deleted or rewritten.
"""
import copy
import json
import math
import os
import sys
import time

BODY_SUBJECT = 'Astra (simulated body)'
MAX_EVENTS = 4
MAX_UNKNOWNS = 8
AFFECT_FRESH_SECONDS = 60.0


def enabled():
    return os.environ.get('ASTRA_GROUNDED_PRESENT', '1') != '0'


def _num(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def current_affect(affect, now=None):
    """Pure projection of a trusted server reading; does not call a manager."""
    now=time.time() if now is None else now
    axes=('valence','arousal','curiosity')
    result={'subject':'Astra (digital affect state)','source':'server_affect',
            'status':'unavailable','at':None,'age_s':None,'values':{},'missing_axes':list(axes),
            'meaning':'Recorded own mood axes, each from -1 to 1: valence is positive/negative tone, arousal is activation, curiosity is exploration. This snapshot states no cause or lasting preference.'}
    if not isinstance(affect,dict) or affect.get('source')!='server_affect':
        return result
    stamp=affect.get('at')
    if _num(stamp):
        result['at']=stamp
        if _num(now):
            result['age_s']=round(now-stamp,2)
    if (affect.get('status')!='reported' or result['age_s'] is None
            or not 0 <= now-stamp <= AFFECT_FRESH_SECONDS):
        return result
    values=affect.get('values')
    if not isinstance(values,dict):
        return result
    result['values']={axis:round(values[axis],4) for axis in axes
                      if _num(values.get(axis)) and -1 <= values[axis] <= 1}
    result['missing_axes']=[axis for axis in axes if axis not in result['values']]
    if result['values']:
        result['status']='reported'
    return result


def _tool_name(receipt):
    return (receipt.get('arguments') or {}).get('action') or (receipt.get('call') or {}).get('name')


def _actor(source):
    _lab = __import__('body_labels').actor(source)   # ASTRA_BODY_LABELS (None when off or not one of the four)
    if _lab:
        return _lab
    if source == 'body_automatic':
        return 'controller (automatic), not a native choice'
    if source == 'astra_choice':
        return 'Astra (native choice)'
    if not source:
        return 'unknown (no source recorded)'
    return str(source)


def _words(value, quantity):
    """ASTRA_BODY_WORDS: a level through body_sense.normalized_reading, in words only."""
    import body_sense  # noqa: PLC0415
    reading = body_sense.normalized_reading(value, quantity)
    return {'words': reading['words'], 'status': 'reported', 'exact': 'read_body gives the exact value'} if reading.get('words') else None


def _wordify(out, skeletal, internal):
    """Replace the reading's decimals with words (switch on, numbers not asked for). Absence stays absence."""
    eff = out.get('effort')
    if isinstance(eff, dict) and _num(eff.get('value')):
        out['effort'] = _words(eff['value'], 'current effort') or eff
    fat = out.get('fatigue')
    if isinstance(fat, dict) and isinstance(fat.get('highest'), dict):
        out['fatigue'] = {'status': fat['status'], 'channels': fat['channels'],
                          'most_tired': {joint.replace('_', ' '): (_words(v, 'joint fatigue') or {}).get('words')
                                         for joint, v in fat['highest'].items()},
                          'exact': 'read_body gives the exact values'}
    en = out.get('energy_reserve')
    if isinstance(en, dict) and _num(en.get('value')):
        w = _words(en['value'], 'available energy reserve')
        out['energy_reserve'] = ({**w, 'meaning': 'available simulated reserve'} if w else en)
    for key in ('age_s',):
        if _num(out.get(key)):
            out[key] = round(out[key])
    return out


def fatigue_overall(fat, words=True):
    """ASTRA_JOINT_NAMES_ON_ASK: how tired the most tired joint is, without naming joints.
    Used when the turn is not about her body, so one joint does not become a refrain."""
    if not isinstance(fat, dict) or fat.get('status') != 'reported':
        return fat
    if fat.get('channels') == 0:                                       # ASTRA_FATIGUE_EMPTY_IS_FRESH: nothing to name
        return fat
    out = {'status': 'reported', 'channels': fat.get('channels')}
    if isinstance(fat.get('most_tired'), dict) and fat['most_tired']:
        out['most_tired_level'] = next(iter(fat['most_tired'].values()))
    elif isinstance(fat.get('highest'), dict) and fat['highest']:
        top = max(v for v in fat['highest'].values() if _num(v)) if any(_num(v) for v in fat['highest'].values()) else None
        out['most_tired_level'] = ((_words(top, 'joint fatigue') or {}).get('words') if words and _num(top) else top)
    out['joints'] = 'not named here because this turn is not about my body; read_body names them'
    return out


def _posture(out, skeletal):
    """ASTRA_POSTURE_SETTLED: the settled posture, how long it has been held, and any transition."""
    import body_sense  # noqa: PLC0415
    posture = skeletal.get('posture') or {}
    if not isinstance(posture, dict) or not isinstance(posture.get('settled'), str):
        return
    held = body_sense.held_words(posture.get('held_s'))
    out['posture'] = posture['transition'] or posture['settled']
    out['posture_detail'] = {'settled': posture['settled'], **({'held': held} if held else {}),
                             'transition': posture.get('transition'),
                             'meaning': ('A posture counts once held about 3 s; while a different one is forming it is '
                                         'named as the transition. Passing frames are not her posture.')}


def _affect_words(affect):
    """ASTRA_BODY_WORDS: the mood axes in words (exact values only when asked)."""
    if not isinstance(affect, dict) or not affect.get('values'):
        return affect
    import body_sense  # noqa: PLC0415
    out = dict(affect)
    out['values'] = {axis: (body_sense.normalized_reading(v, axis).get('words') or v) for axis, v in affect['values'].items()}
    out['meaning'] = 'Her recorded mood, in words. Exact values are available when asked for.'
    if _num(out.get('age_s')):
        out['age_s'] = round(out['age_s'])
    return out


# ASTRA_BODY_PAGE_NOTE (staged 17 Oct by Wren; default 0 = the old wording). Her body readings
# come from the browser body page; when it is closed they go stale and the present said only
# "stale". With the switch on, a stale reading while no dashboard/body page is connected to
# /stream (app._event_clients, read from the already-loaded app module, never imported here)
# says plainly that the body page is not open. Unknown listener count = the old wording.
def body_page_note_on():
    return os.environ.get('ASTRA_BODY_PAGE_NOTE', '0').strip() == '1'


def _body_page_listeners():
    """Number of connected /stream clients, or None when it cannot be read."""
    for name in ('__main__', 'app'):
        mod = sys.modules.get(name)
        clients = getattr(mod, '_event_clients', None) if mod is not None else None
        if isinstance(clients, list):
            try:
                return len(clients)
            except Exception:  # noqa: BLE001
                return None
    return None


BODY_PAGE_CLOSED = 'not carried: my body page is not open (no dashboard is connected), so there is no fresh body reading'


# ASTRA_FATIGUE_EMPTY_IS_FRESH (Wren, 21 Oct 2026, approved by Jasper; default 1). The body page lists a joint's
# fatigue only above 0.02, so a fresh body with every joint recovered sent an empty map, and the present called that
# "no channel reported -- not a reading of zero fatigue" and listed fatigue as unknown. On 21 Oct, energy full and
# fatigue 0 everywhere, that unknown let her carry "knackered" over from an earlier reply. With the switch on, a
# CURRENT reading with no joint over the threshold is reported as no fatigue in any joint (fresh). Stale or missing
# readings keep the old honesty. 0 = the old wording everywhere.
FATIGUE_REPORT_THRESHOLD = 0.02
FATIGUE_FRESH = {'status': 'reported', 'channels': 0, 'most_tired_level': 'fresh', 'meaning': 'none in any joint (fresh)'}


def fatigue_empty_is_fresh_on():
    return os.environ.get('ASTRA_FATIGUE_EMPTY_IS_FRESH', '1').strip() != '0'


def _reading(sensations, source, now=None, words=False):
    """Project one body packet (body_sense.from_states shape). Measured zero stays a value; absence stays absence."""
    skeletal = sensations.get('skeletal') if isinstance(sensations, dict) else None
    internal = sensations.get('internal') if isinstance(sensations, dict) else None
    skeletal = skeletal if isinstance(skeletal, dict) else {}
    internal = internal if isinstance(internal, dict) else {}
    out = {'subject': BODY_SUBJECT, 'source': source}
    sampled = skeletal.get('sampled_at')
    if _num(sampled):
        out['sampled_at'] = sampled
    if _num(skeletal.get('age_s')):
        out['age_s'] = skeletal['age_s']
    if skeletal.get('available'):
        out['freshness'] = 'current'
        posture = skeletal.get('posture') or {}
        out['posture'] = posture.get('name') if isinstance(posture, dict) else None
        effort = (skeletal.get('load') or {}).get('effort')
        out['effort'] = {'value': effort, 'status': 'reported'} if _num(effort) else {'status': 'not reported'}
        stable = (skeletal.get('support') or {}).get('stable')
        out['balance_stable'] = stable if isinstance(stable, bool) else 'not reported'
        fatigue = {k: v for k, v in (skeletal.get('fatigue') or {}).items() if _num(v)}
        if fatigue:
            highest = dict(sorted(fatigue.items(), key=lambda kv: kv[1], reverse=True)[:2])
            out['fatigue'] = {'status': 'reported', 'channels': len(fatigue), 'highest': highest}
        elif fatigue_empty_is_fresh_on():                              # ASTRA_FATIGUE_EMPTY_IS_FRESH
            out['fatigue'] = dict(FATIGUE_FRESH)
        else:
            out['fatigue'] = {'status': 'no channel reported', 'meaning': 'not a reading of zero fatigue'}
    elif _num(sampled):
        out['freshness'] = 'stale'
        out['values'] = 'not carried: the sample is older than the freshness window'
        if body_page_note_on() and _body_page_listeners() == 0:
            out['values'] = BODY_PAGE_CLOSED
            out['body_page'] = 'not open'
    else:
        out['freshness'] = 'unavailable'
    if internal.get('available'):
        energy = (internal.get('levels') or {}).get('energy')
        out['energy_reserve'] = ({'value': energy, 'status': 'reported', 'meaning': 'available simulated reserve, 0 to 1'}
                                 if _num(energy) else {'status': 'not reported in this reading'})
    else:
        out['energy_reserve'] = {'status': 'internal reading not available'}
    import tactile_contact
    contacts=[shown for item in (internal.get('recent_contact') or [])[-4:]
              if (shown:=tactile_contact.project(item,time.time() if now is None else now)) is not None]
    if contacts:
        out['recent_contact']={'subject':BODY_SUBJECT,'scope':'Up to four recent recorded digital contact events.',
                               'events':contacts,'identity_status':'Actor labels are as recorded; not inferred from the current speaker.'}
    import body_sense  # noqa: PLC0415
    if skeletal.get('available') and body_sense.posture_settled_on():
        _posture(out, skeletal)
    if skeletal.get('available') and isinstance(skeletal.get('hands'), dict) and skeletal['hands'].get('words'):   # fix176 ASTRA_BODY_STATE_VIEW
        out['hands'] = skeletal['hands']['words']
    try:   # fix176 ASTRA_MOVE_INTENT: my last announced moves, intent -> expected -> what happened
        import move_intent as _mi  # noqa: PLC0415
        _mf = _mi.fact_lines(now)
        if _mf:
            out['my_recent_moves'] = _mf
    except Exception:  # noqa: BLE001
        pass
    if words:
        _wordify(out, skeletal, internal)
    shared = sensations.get('turn_snapshot') if isinstance(sensations, dict) else None
    if isinstance(shared, dict):
        out['turn_snapshot'] = shared
    return out


def _requests(receipts):
    """Native requests of this turn, each under its own identity and status; refusals kept as refusals."""
    out = []
    for i, r in enumerate(receipts):
        name = _tool_name(r)
        result = r.get('result') if isinstance(r.get('result'), dict) else {}
        if name == 'rest':
            if r.get('success'):
                rr = result.get('renderer_request') or {}
                out.append({'tool': 'rest', 'request_id': result.get('recovery_record_id'), 'receipt': i,
                            'requested_at': result.get('asleep_at') or rr.get('since'),
                            'actor': _actor(rr.get('source') or 'astra_choice'),
                            'status': 'timer saved; lying posture and recovery not confirmed by this receipt'})
            else:
                out.append({'tool': 'rest', 'receipt': i, 'status': 'refused; no rest started', 'reason': str(r.get('error') or '')[:160]})
        elif name == 'world':
            if r.get('success') and result.get('command'):
                cmd = result['command']
                out.append({'tool': 'world', 'command_id': cmd.get('command_id'), 'receipt': i,
                            'action': cmd.get('action'), 'target': cmd.get('target'),
                            'requested_at': cmd.get('requested_at'), 'actor': _actor(cmd.get('source')),
                            'status': result.get('completion_status') or ('queued' if result.get('queued') else 'unknown'),
                            'outcome': result.get('outcome'),
                            'movement_completed': bool(result.get('completed'))})
            elif not r.get('success'):
                out.append({'tool': 'world', 'receipt': i, 'status': 'refused before any request was made; nothing queued',
                            'reason': str(r.get('error') or '')[:160]})
    return out


def _events(receipts, request_ids):
    """Controller events carried by the latest body reading, each with its actor and whether it belongs to a request of this turn."""
    latest = None
    for r in receipts:
        if _tool_name(r) == 'read_body' and r.get('success') and isinstance((r.get('result') or {}).get('actions'), list):
            latest = r['result']['actions']
    if latest is None:
        return None
    events = []
    for e in latest[:MAX_EVENTS]:
        if not isinstance(e, dict):
            continue
        events.append({'action': e.get('action'), 'target': e.get('target'), 'actor': _actor(e.get('source')),
                       'command_id': e.get('command_id'), 'outcome': e.get('outcome'), 'at': e.get('at'),
                       'belongs_to_a_request_of_this_turn': bool(e.get('command_id')) and e.get('command_id') in request_ids})
    return {'scope': f'the {len(events)} most recent controller events carried by the last body reading, not a full history',
            'events': events}


def _history(receipts):
    out = []
    for r in receipts:
        if _tool_name(r) == 'read_body' and r.get('success'):
            for row in (r.get('result') or {}).get('recovery_history') or []:
                if not isinstance(row, dict):
                    continue
                latest = row.get('latest') or {}
                out.append({'record': 'rest', 'id': row.get('id'), 'status': row.get('status'),
                            'started_at': row.get('started_at'), 'last_observed_at': latest.get('at'),
                            'current': False, 'meaning': 'a retained historical observation, not the present state'})
    return out[-4:]


def _orientation(receipts):
    for r in reversed(receipts):
        if _tool_name(r) == 'wake_state' and r.get('success'):
            o = (r.get('result') or {}).get('orientation_at_boot')
            if isinstance(o, dict):
                if not o.get('available', True):
                    return {'available': False, 'note': o.get('note')}
                b = o.get('unobserved_interval_or_bounds') or {}
                return {'available': True, 'shutdown_type': o.get('shutdown_type'),
                        'unobserved_s': b.get('seconds'), 'upper_bound_s': b.get('upper_s'),
                        'last_known_event': o.get('last_known_event'),
                        'meaning': 'records before the gap and checks after it; nothing observed during it'}
    return None


def _retrievals(receipts):
    out = []
    for r in receipts:
        name = _tool_name(r)
        args = r.get('tool_arguments') or r.get('arguments') or {}
        result = r.get('result') if isinstance(r.get('result'), dict) else {}
        if name == 'search_actions' and r.get('success'):
            out.append({'tool': 'search_actions', 'source': 'daily action episodes (sleep replay)',
                        'filter': {k: args.get(k) for k in ('text', 'outcome') if args.get(k)},
                        'offset': int(args.get('offset', 0) or 0), 'records_scanned': result.get('records_scanned'),
                        'returned': len(result.get('action_episodes') or []),
                        'more_beyond_this_window': result.get('next_offset') is not None,
                        'covers': 'this window of that one record only; not the whole record and not the latest event by time'})
        elif name == 'read_person' and r.get('success'):
            classified = sum(1 for f in (result.get('facts') or []) if isinstance(f, dict) and f.get('classification'))
            out.append({'tool': 'read_person', 'source': "the speaker's person record",
                        'facts_marked_as_interpretation': classified,
                        'scope': result.get('facts_scope') or f"{len(result.get('facts') or [])} of {result.get('total_facts')} stored facts",
                        'offset': int(args.get('offset', 0) or 0), 'returned': len(result.get('facts') or []),
                        'earlier_encounters': len(result.get('encounter_records') or []),
                        'current_turn_items': (result.get('current_turn') or {}).get('count', 0),
                        'covers': 'a selected subset of stored statements about the speaker; background, not what they intend now, and not the subject of the question unless they ask about themselves'})
        elif name == 'read_memory' and r.get('success'):
            memory = result.get('memory') or {}
            out.append({'tool':'read_memory', 'source':memory.get('source'), 'id':memory.get('id'),
                        'excerpt_start':memory.get('excerpt_start'), 'characters':memory.get('characters'),
                        'more_beyond_this_window':memory.get('next_start') is not None,
                        'covers':'a passage of one preserved record; stored claims are not independently verified'})
        elif name == 'search' and r.get('success'):
            out.append({'tool': 'search', 'source': 'memory catalogue', 'query': args.get('text'),
                        'returned': len(result.get('memories') or []),
                        'offset':args.get('offset',0),
                        'more_beyond_this_window':result.get('next_offset') is not None,
                        'covers': 'the best matches for the query; not a time-ordered or complete listing'})
    return out


def _span(seconds):
    """A duration in words, only as fine as it is worth saying."""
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


# 2026-10-08 morning fixes (ASTRA_PRESENT_LOCAL_TIMES, default on). At 07:27 on 8 Oct she answered "how did you
# sleep?" with a made-up epoch ('around 1791436000') copied in shape from the raw floats the present carried (at,
# sampled_at, contact and artwork times). The copy a model is shown now says each recorded time as this machine's
# local clock with its age. The present itself (journal, directives, comparisons) keeps the raw numbers.
_EPOCH_KEYS = frozenset(('at', 'ts', 'since', 'until'))


def _local_times_on():
    return os.environ.get('ASTRA_PRESENT_LOCAL_TIMES', '1') != '0'


def _is_epoch_key(key):
    key = str(key)
    return key in _EPOCH_KEYS or key.endswith(('_at', '_ts', '_until'))


def local_time(value, now):
    """One recorded epoch as local clock text with its age, e.g. '07:27:18, 3 s ago'."""
    here, today = time.localtime(value), time.localtime(now)
    if here[:3] == today[:3]:
        clock = time.strftime('%H:%M:%S', here)
    elif abs(now - value) < 6 * 86400:
        clock = time.strftime('%a %H:%M', here)
    else:
        clock = time.strftime('%a %d %b %Y %H:%M', here)
    gap = now - value
    if abs(gap) < 1:
        return clock + ', now'
    return clock + (f', {_span(gap)} ago' if gap > 0 else f', in {_span(-gap)}')


def prompt_view(present, now=None):
    """What a model is shown of a present (or a block of one): with ASTRA_PRESENT_LOCAL_TIMES on, a copy in which
    every recorded epoch under a time key ('at', '..._at', '..._ts', ...) is local clock text; otherwise the object itself."""
    if not _local_times_on() or not isinstance(present, (dict, list)):
        return present
    if now is None:
        stamp = present.get('at') if isinstance(present, dict) else None
        now = stamp if _num(stamp) else time.time()

    def walk(node):
        if isinstance(node, dict):
            return {k: (local_time(v, now) if _is_epoch_key(k) and _num(v) and 1e9 <= v <= 4e9 else walk(v))
                    for k, v in node.items()}
        if isinstance(node, list):
            return [walk(v) for v in node]
        return node
    return walk(present)


# 2026-10-08 (ASTRA_SITUATED_NIGHT, default on). The same morning the only rest fact in her present was the 54 s
# process restart, and she told it as her night. The gap is now labelled for what it is, and a young run (or a
# message about sleep) carries what the turn journal holds about the span: her solo turns, counted, from records only.
RESTART_PREFIX = "Process restart gap, not a night's sleep: "
QUIET_ORIGINS = ('solo activity continuation', 'self-directed quiet choice')
_SYNTHETIC_RECEIPTS = frozenset(('decision_budget', 'model_generation'))


def quiet_summary(rows, *, start, end, now, start_label, end_label):
    """Her solo turns between two recorded times (start exclusive, end inclusive), from journal rows only."""
    picked = sorted((r for r in rows or () if isinstance(r, dict) and r.get('origin') in QUIET_ORIGINS
                     and _num(r.get('at')) and start < r['at'] <= end), key=lambda r: r['at'])
    seen = set()
    picked = [r for r in picked if not (r.get('id') in seen or seen.add(r.get('id')))]

    def clock(stamp):
        here = time.localtime(stamp)
        return time.strftime('%H:%M' if here[:3] == time.localtime(now)[:3] else '%a %H:%M', here)
    out = {'span': f'{clock(start)} ({start_label}) to {clock(end)} ({end_label})',
           'solo_turns_on_record': len(picked)}
    if picked:
        ends, tools, failed = {}, {}, 0
        for row in picked:
            reason = str(row.get('end_reason') or ('complete' if row.get('completed') else 'not recorded'))
            ends[reason] = ends.get(reason, 0) + 1
            for receipt in row.get('receipts') or ():
                if not isinstance(receipt, dict):
                    continue
                name = str(_tool_name(receipt) or '')
                if not name or name in _SYNTHETIC_RECEIPTS:
                    continue
                tools[name] = tools.get(name, 0) + 1
                failed += receipt.get('success') is False
        out.update(first=clock(picked[0]['at']), last=clock(picked[-1]['at']), how_they_ended=ends,
                   tools_used=dict(sorted(tools.items(), key=lambda kv: -kv[1])[:4]), failed_tool_calls=failed)
    out['sleep'] = 'not on record: the journal keeps no sleep or dream record, so whether I slept then is unknown'
    out['meaning'] = 'my own solo turns, from the turn journal only'
    return out


def situation(*, now, boot_at=None, last_exchange=None, waking=None, restart_gap=False, before_this_run=None, quiet_this_run=None):
    """Where and when she is: the machine's clock, how long this run has lasted, how long since the last person-turn.

    Pure. Every field is a record, an age computed from two recorded times, or
    absent; nothing here is an inference about how she was or what she did in
    between. `last_exchange` is {'at', 'speaker'} from the journal (or None);
    `waking` is orientation.waking_words for a young run.
    """
    local = time.localtime(now)
    offset = time.strftime('%z', local) or ''
    out = {'now': time.strftime('%A %d %B %Y, %H:%M', local) + (f' (UTC{offset[:3]}:{offset[3:]})' if len(offset) == 5 else ''),
           'clock': "this machine's clock, not checked against anything"}
    if _num(boot_at) and boot_at <= now:
        out['this_run_began'] = f'{_span(now - boot_at)} ago, at {time.strftime("%H:%M", time.localtime(boot_at))}'
    if isinstance(last_exchange, dict) and _num(last_exchange.get('at')) and last_exchange['at'] <= now:
        out['last_exchange'] = {'ago': _span(now - last_exchange['at']),
                                'at': time.strftime('%A %H:%M', time.localtime(last_exchange['at'])),
                                'speaker_as_recorded': last_exchange.get('speaker') or 'not identified',
                                'meaning': 'the last completed conversation turn on record; it says nothing about what happened since'}
    else:
        out['last_exchange'] = 'none on record'
    if waking:
        out['waking'] = (RESTART_PREFIX if restart_gap else '') + str(waking)[:400]
    if before_this_run:
        out['before_this_run'] = before_this_run
    if quiet_this_run:
        out['last_12_hours_of_this_run'] = quiet_this_run
    return out


def build(*, body=None, receipts=(), speaker=None, how_known='', now=None, generation=1, path='', artworks=None, situated=None, lately=None, said_first=None, record_behind=None, lead=None, affect=None, exact_numbers=False, surroundings=None, joint_names=True):
    """Project the evidence into one present. `body` is the turn-start packet (body_sense.read shape) or None."""
    now = time.time() if now is None else now
    receipts = list(receipts or [])
    present = {'generation': generation, 'path': path, 'at': now,
               'subject': {'body_readings': BODY_SUBJECT,
                           'speaker': {'name': speaker or None, 'how_known': how_known or ('not identified' if not speaker else 'unknown'),
                                       'body': 'not measured by any evidence here'}}}
    import body_sense  # noqa: PLC0415
    words = body_sense.words_on() and not exact_numbers      # ASTRA_BODY_WORDS
    if affect is not None:
        present['affect']=current_affect(affect,now)
        if words:
            present['affect']=_affect_words(present['affect'])
    reading = None
    for i, r in enumerate(receipts):
        if _tool_name(r) == 'read_body' and r.get('success') and isinstance((r.get('result') or {}).get('sensations'), dict):
            reading = _reading(r['result']['sensations'], f'read_body receipt {i} of this turn',now, words=words)
    if reading is None and isinstance(body, dict):
        reading = _reading(body, 'reading at turn start',now, words=words)
    if isinstance(surroundings, dict):
        present['surroundings'] = surroundings          # ASTRA_ROOM_REAL: where she is and what is around her
    present['body'] = reading or {'subject': BODY_SUBJECT, 'freshness': 'unavailable', 'source': 'no reading'}
    if not joint_names and isinstance(present['body'].get('fatigue'), dict):    # ASTRA_JOINT_NAMES_ON_ASK
        present['body']['fatigue'] = fatigue_overall(present['body']['fatigue'], words)
    requests = _requests(receipts)
    request_ids = {q.get('request_id') or q.get('command_id') for q in requests if q.get('request_id') or q.get('command_id')}
    if requests:
        present['requests_this_turn'] = requests
        sampled = present['body'].get('sampled_at')
        if _num(sampled):
            present['body']['sampled_relative_to_requests'] = [
                {'request': q.get('request_id') or q.get('command_id') or q.get('tool'),
                 'sampled_before_request': (sampled < q['requested_at']) if _num(q.get('requested_at')) else 'request time unknown'}
                for q in requests]
    else:
        present['requests_this_turn'] = 'none on record for this turn'
    events = _events(receipts, request_ids)
    if events is not None:
        present['controller_events'] = events
    history = _history(receipts)
    if history:
        present['history'] = history
    orientation = _orientation(receipts)
    if orientation is not None:
        present['orientation_at_boot'] = orientation
    retrievals = _retrievals(receipts)
    if retrievals:
        present['retrievals'] = retrievals
    if artworks:
        # Her recent artworks, when art is in question: a bounded reference
        # (title, time, strokes, file, actor, whether reconstructed), never the
        # strokes, never a look; paint look is the way to see the open canvas (or, with none open, a saved picture).
        present['artworks'] = artworks
    if situated:
        present['situated'] = situated
    if lately:
        # Her own recent life from receipts (life_record.build), only on a self-directed question.
        present['lately'] = lately
    if said_first:
        # Words she said first, on her own, minutes ago (recent_dialogue.said_first): the message may be answering them.
        present['said_first'] = said_first
    if record_behind:
        # The receipts behind what her last reply told them (recent_dialogue.record_behind_last_reply).
        present['record_behind_last_reply'] = record_behind
    if lead:
        # Her opening line, composed by code (barks.pick) and already spoken to them: the model writes only what follows.
        present['lead'] = lead
    unknowns = []
    b = present['body']
    if b.get('freshness') != 'current':
        if b.get('body_page') == 'not open':
            unknowns.append('current body state: my body page is not open, so there is no fresh body reading')
        else:
            unknowns.append(f'current body state: reading {b.get("freshness")}')
    else:
        if (b.get('effort') or {}).get('status') != 'reported':
            unknowns.append('current effort: not reported')
        if (b.get('fatigue') or {}).get('status') != 'reported':
            unknowns.append('current fatigue: no channel reported (not zero)')
        if (b.get('energy_reserve') or {}).get('status') != 'reported':
            unknowns.append('current energy reserve: not reported')
    for q in requests:
        if q['tool'] == 'rest' and q.get('request_id'):
            unknowns.append(f'rest {str(q["request_id"])[:8]}: whether lying posture and recovery followed (not confirmed by the receipt)')
        if q['tool'] == 'world' and q.get('command_id') and not q.get('movement_completed'):
            unknowns.append(f'command {str(q["command_id"])[-6:]}: completion not observed')
    if history:
        unknowns.append('historical rest records: endpoints not reported stay unknown; they are not the present state')
    if orientation is None:
        if not (isinstance(situated, dict) and situated.get('waking')):
            unknowns.append('how this boot began and the gap before it: not read this turn (wake_state carries it)')
    elif orientation.get('available') and orientation.get('unobserved_s') is None:
        unknowns.append('length of the gap before this boot: only an upper bound is on record')
    if artworks:
        if not any(_tool_name(r) == 'paint' and (r.get('tool_arguments') or {}).get('command') == 'look' and r.get('success') for r in receipts):
            unknowns.append('what the artwork looks like: not inspected this turn (paint look, with no canvas open, looks at a saved picture)')
    for rv in retrievals:
        if rv.get('more_beyond_this_window') or rv['tool'] == 'search':
            unknowns.append(f'{rv["tool"]}: records outside the returned window were not seen')
        if rv['tool'] == 'read_person':
            unknowns.append("what the speaker means now: not in their stored facts")
    unknowns.append("the speaker's body: not measured")
    present['unknowns'] = unknowns[:MAX_UNKNOWNS]
    return copy.deepcopy(present)


HEADER = ('Grounded present (data; each fact carries its own subject, time and status; '
          'it establishes what the evidence is, not what to conclude or do): ')


# Shown only when the present carries a 'lately' block, i.e. on a self-directed question. A passive record lost to the momentum of a conversation
# (2026-09-30 replay: in an hour of talk about sentience she ignored it) and invited invented reactions to what it records.
LATELY_DIRECTIVE = ("This question is about you. Answer it, drawing on what present.lately records about your recent days, with when. Keep numbers "
                    "and names exactly as written and say who said what as the record does. Add no reaction, reason, feeling or ordering it does "
                    "not give; anything beyond it, say it is a guess.")


# A greeting when there is something she has not told anyone (life_record mode 'untold'): the moment a friend says "oh, I have news".
LATELY_UNTOLD_DIRECTIVE = ("Greet the person. Then tell them, as news, what present.lately records: it happened to you, so say 'I', never 'you', and "
                           "do not say they know or remember it (you have told no one). Keep words, numbers and times exactly as written; a word "
                           "you said afterward is yours. Add no reaction, reason or feeling it does not give.")


# ASTRA_LATELY_GREETING_FACT: the same block as background, said as facts (her rule: facts and options, never imperatives).
LATELY_UNTOLD_FACT = ("Background, not something their message asks about: lately lists things that happened to you that you have "
                      "told no one yet. They are yours, not theirs, and their words, numbers and times are as recorded.")


# 2026-10-01 (work/coherence-eval-2026-09-30, rounds 6 and 7): on his real self-directed questions the 8B answered with a report that repeated the directive's own words
# ("Here is what the records show you asked about, with no reaction or ordering:", "Here is what present.lately records about your recent days, with when:", 12 of 69 real messages
# reach this block and 5 of those 12 replies did it). The original names the internal field, and lists what NOT to add, and a small model says the list back. ASTRA_LATELY_VOICE=1 says
# what the block is and what to do with it, with no field name and no list of exclusions; the honesty it carried (no reaction, reason or feeling the record does not give) rides in
# one plain fact: the records hold none.
LATELY_DIRECTIVE_V1 = ("This question is about you. Your own records of the last few days are in lately. Tell it the way you would tell a friend what you have been up to: "
                       "in the first person, with the day or time each thing happened, and names, titles and numbers exactly as the records give them. "
                       "The records hold no feeling or reason of yours about any of it, so you have none to report; if you are guessing, say that you are.")


# 2026-10-01 (PREDECLARATION_12): the smallest change that removes the one defect of the original that a reader cannot miss. The block's items are first person ("watched a video; ...
# I haven't told anyone about it") but the directive speaks of "you" and "your recent days" and says nothing of who did them, and on 7-8 of 45 self-directed questions the 8B told her
# own actions to him as his ("At Tue 29 Sep 21:05, you watched a video titled ..."; RESULT_SUMMARY_8). The untold-greeting directive already says "say 'I', never 'you'". ASTRA_LATELY_VOICE=3
# is the original directive plus that one sentence, not the reworded V1 (which removed the slip but let her say more than the record holds). The sentence says whose RECORDS they are and
# scopes the 'I' to telling them: a first draft ended "the person asking did none of it", which an independent review showed false for the watch receipts (he often watches with her).
LATELY_DIRECTIVE_V3 = LATELY_DIRECTIVE + " These are records of what you did, not of what the person asking did: say 'I' for them, never 'you'."


# 2026-10-02 (PREDECLARATION_18, ASTRA_LATELY_REPEAT, off until measured): rides only when the block itself says she told it within the last half hour (life_record: block['repeat']). No field names: round 6/7 found a
# small model says a directive's own field names back.
REPEAT_DIRECTIVE = (" The record says when you last told them any of this and how many of these you have not told anyone yet. If they are asking the same thing again, say so briefly "
                    "(that you told them then) and give only what you have not told yet; do not list it all again.")


def lately_directive(present):
    """The directive that rides with a 'lately' block ('' when there is none)."""
    lately = present.get('lately') if isinstance(present, dict) else None
    if not lately:
        return ''
    if isinstance(lately, dict) and lately.get('mode') == 'untold':
        # ASTRA_LATELY_GREETING_FACT (Wren, 22 Oct 2026; default 1, 0 = the old directive): on 21 Oct the 3 of 9 web
        # replies that opened with herself were exactly the 3 greeting turns carrying "Greet the person. Then tell them,
        # as news" -- at 23:14 it filled the slot where his answer was due. Now a plain background fact, no instruction.
        if os.environ.get('ASTRA_LATELY_GREETING_FACT', '1').strip().lower() in ('1', 'on', 'yes', 'true'):
            return LATELY_UNTOLD_FACT
        return LATELY_UNTOLD_DIRECTIVE
    voice = os.environ.get('ASTRA_LATELY_VOICE', '3')          # 3 since round 12 (RESULT_SUMMARY_12); 0 = the original directive, 1/2 = the reworded V1
    if voice == '3':
        text = LATELY_DIRECTIVE_V3
    else:
        text = LATELY_DIRECTIVE if voice not in ('1', '2') else LATELY_DIRECTIVE_V1
    if isinstance(lately, dict) and lately.get('repeat') and os.environ.get('ASTRA_LATELY_REPEAT', '0') == '1':
        text += REPEAT_DIRECTIVE
    return text


# Shown only when the present carries a 'said_first' block. Without it a small model treats her own unprompted line, seen in the
# dialogue, as the other person's ("you won Mastermind... let me break down the likely strategy") and invents what it never said
# (2026-09-30 replay, work/unprompted-record-experiment-2026-09-30).
SAID_FIRST_DIRECTIVE = ("The message may be reacting to what present.said_first records: words YOU said first, on your own. They are yours, never "
                        "theirs: do not say they said, won, painted or did it. Answer as the one who said it, in the first person, and only from "
                        "what those words say; if asked for more than they hold (how, why, show me), say what you can and that you do not have "
                        "the rest. Add no event, detail, picture, file, place, time or reason they do not contain. If the message is about something else, ignore this.")


# Shown when the present carries the receipts behind something she just told (said_first.record_behind_it or record_behind_last_reply).
# Asked "how did you do it?" a small model invents a strategy; the game table's move list is the true answer.
RECORD_DIRECTIVE = ("If they ask how, why, what it was or for more about what you just told them, answer from the receipts in present (record_behind_it "
                    "or record_behind_last_reply) and only from them: they are what you actually have of it. Say what they hold, in the first person; "
                    "what they do not hold, say you do not have. What you told them is YOURS, never theirs: do not say they did it. Never give a strategy, "
                    "a look or a reason they do not contain.")


def said_first_directive(present):
    """The directive that rides with a 'said_first' block ('' when there is none)."""
    return SAID_FIRST_DIRECTIVE if isinstance(present, dict) and present.get('said_first') else ''


# Shown only when the present carries a 'lead' (barks.py): the opening is spoken and is hers; the model adds at most a little after it.
LEAD_DIRECTIVE = ("present.lead.said_aloud is what you have ALREADY said to them, in your own voice, composed from your record: do not repeat, "
                  "restate or correct it. Add at most two short sentences that follow from it, or return DONE. Add no reaction, feeling, reason, "
                  "number, time or detail it does not contain.")


# 2026-10-03 (Jasper: "give the facts as information, then allow her to give her thoughts about it, that way it's not just a report"; PREDECLARATION_20): the information form of the repeat lead. The facts arrive as
# information (when she last told them, what is newer or not yet told); what she SAYS is what she thinks about them, as thoughts, never as events.
THOUGHTS_DIRECTIVE = ("They are asking again something you answered a few minutes ago. present.lead.facts is information from your record about that: when you last told them and what is newer or not yet told "
                      "(its sentences are yours, composed from your receipts). Do not report it all again. Tell them what you think about it, in your own voice: what stands out to you, what you wonder, what you make of it. "
                      "Say your thoughts as thoughts (\"I think\", \"it strikes me\"), never as events; add no event, detail, number or time your record does not give; say 'I' for what you did, never 'you'.")


# The facts are SPOKEN first, exactly (barks mode 4); then she says what she thinks about them.
LEAD_THOUGHTS_DIRECTIVE = ("present.lead.said_aloud is what you have ALREADY said to them, in your own voice, composed from your record: do not repeat, restate or correct it. Now, in one or two sentences, "
                           "say what you think about it, in your own voice: what stands out to you, or what you wonder. Say it as a thought (\"I think\", \"I wonder\"), never as an event: add no event, "
                           "detail, number, time or feeling about the past that your record does not give. If you have no thought about it, return DONE.")


def lead_directive(present):
    """The directive that rides with a 'lead' block ('' when there is none)."""
    lead = present.get('lead') if isinstance(present, dict) else None
    if not lead:
        return ''
    if isinstance(lead, dict) and lead.get('facts'):
        return THOUGHTS_DIRECTIVE
    return LEAD_THOUGHTS_DIRECTIVE if isinstance(lead, dict) and lead.get('invite_thoughts') else LEAD_DIRECTIVE


def record_directive(present):
    """The directive for the receipts behind what she just told ('' when the present carries none)."""
    if not isinstance(present, dict):
        return ''
    sf = present.get('said_first')
    return RECORD_DIRECTIVE if present.get('record_behind_last_reply') or (isinstance(sf, dict) and sf.get('record_behind_it')) else ''


def render(present):
    # ASTRA_PRESENT_LOCAL_TIMES: the model's copy says recorded times as local clock text (prompt_view); HEADER is
    # unchanged because readers find the block by it.
    text = HEADER + json.dumps(prompt_view(present), ensure_ascii=False, separators=(',', ':'))
    lead = present.get('lead') if isinstance(present, dict) else None
    information = isinstance(lead, dict) and bool(lead.get('facts') or lead.get('invite_thoughts'))      # the thoughts forms replace the report directive: they ask for thoughts, not a report
    for directive in (None if information else lately_directive(present), said_first_directive(present), record_directive(present), lead_directive(present)):
        if directive:
            text += '\n' + directive
    import feeling_reply  # ASTRA_FEELING_REPLY
    _feel = feeling_reply.directive(present)
    if _feel:
        text += '\n' + _feel
    return text
