"""orientation.py -- waking up honestly (W12).

At boot she is told what is known about the gap and nothing more: which
boot ended, how it ended, the last thing on record before it, when this
boot started, and what that makes the unobserved interval. If the wall
clock cannot be trusted across the gap, the elapsed time is given as bounds
or as unknown, not as a number. A rest timer that ran out while the process
was down proves nothing about rest; it is listed as expired unobserved.
Commitments and requests left open come back as open, awaiting fresh
evidence. The model she wakes with is named beside the one she went down
with.

The dashboard side: a health label is only ever the result of a fresh check
with its own time stamp, never a remembered process id.
"""
from __future__ import annotations

import os
import math
import time
from typing import Any, Callable, Dict, List, Optional

STALE_AFTER = {'body_packet': 15.0, 'pulse_tick': 30.0, 'turn': 6 * 3600.0}


def unobserved_interval(*, last_known_at: Optional[float], startup_time: float, shutdown_type: str) -> Dict[str, Any]:
    """The gap as bounds. A clean or chosen end leaves a small uncertainty;
    an unclean end could have happened any time after the last record; a
    clock that moved backwards leaves the elapsed time unknown (T092)."""
    if (not _finite(last_known_at) or not _finite(startup_time)):
        return {'seconds': None, 'lower_s': None, 'upper_s': None, 'clock_uncertainty': 'no prior record; elapsed time unknown'}
    wall = startup_time - float(last_known_at)
    if wall < 0:
        return {'seconds': None, 'lower_s': None, 'upper_s': None,
                'clock_uncertainty': f'the wall clock moved backwards by {abs(wall):.0f} s across the gap; elapsed time unknown'}
    if shutdown_type in ('chosen_sleep', 'clean', 'developer_restart'):
        return {'seconds': round(wall, 3), 'lower_s': round(wall, 3), 'upper_s': round(wall, 3),
                'clock_uncertainty': 'wall clock across a recorded end; a clock change during the gap would not be visible here'}
    return {'seconds': None, 'lower_s': 0.0, 'upper_s': round(wall, 3),
            'clock_uncertainty': 'unclean end: the process may have died any time after its last record; only the upper bound is known'}


def expired_timers(recovery_rows: List[Dict[str, Any]], *, last_known_at: Optional[float], startup_time: float) -> List[Dict[str, Any]]:
    """Rests whose planned end fell inside the gap. Expiry is not observation (T093)."""
    out = []
    for r in recovery_rows or []:
        until = r.get('planned_until')
        if until is None or last_known_at is None:
            continue
        if last_known_at <= until <= startup_time or (r.get('status') == 'observing' and until <= startup_time):
            out.append({'rest_id': r.get('id'), 'planned_until': until, 'status_on_record': r.get('status'),
                        'observed_lying_before_gap_s': r.get('lying_observed_s'),
                        'note': 'the timer ran out while nothing was observing; this proves neither rest nor recovery'})
    return out


def orient(*, boot_id: str, startup_time: Optional[float] = None, ledger_tail: Optional[List[Dict[str, Any]]] = None,
           recovery_rows: Optional[List[Dict[str, Any]]] = None, pending_intentions: Optional[List[str]] = None,
           unresolved_actions: Optional[List[str]] = None, fresh_sources: Optional[Dict[str, Any]] = None,
           model_now: Optional[Dict[str, Any]] = None, model_then: Optional[Dict[str, Any]] = None,
           body_carry: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """The restart_gap record from the pack, filled from records only (T091)."""
    startup_time = time.time() if startup_time is None else float(startup_time)
    tail = [e for e in (ledger_tail or []) if isinstance(e, dict)]
    prev = tail[-2] if len(tail) >= 2 and tail[-1].get('event') == 'wake' else (tail[-1] if tail else None)
    wake_entry = tail[-1] if tail and tail[-1].get('event') == 'wake' else None
    shutdown_type = (wake_entry or {}).get('prev_end') or ('first_boot' if not tail else 'unknown')
    foreign = None
    if prev and prev.get('event') == 'sleep':
        # The sleep record must come from the process that last woke. Another
        # process (a test's exit handler, seen 2026-09-14 22:25) can write the
        # same file; its record says nothing about how HER process ended.
        earlier_wakes = [e for e in tail[:-2] if e.get('event') == 'wake'] if wake_entry else [e for e in tail[:-1] if e.get('event') == 'wake']
        her_pid = earlier_wakes[-1].get('pid') if earlier_wakes else None
        if her_pid is not None and prev.get('pid') != her_pid:
            foreign = {'record_pid': prev.get('pid'), 'her_pid': her_pid, 'at': prev.get('ts'),
                       'note': 'the last sleep record was written by a different process; how her process ended is not on record'}
            shutdown_type = 'unclean'
            prev = earlier_wakes[-1]
    last_known = None
    if prev:
        last_known = {'event': prev.get('event'), 'at': prev.get('ts'), 'pid': prev.get('pid'),
                      'initiated_by': prev.get('initiated_by'), 'detail': prev.get('detail')}
    gap = unobserved_interval(last_known_at=(last_known or {}).get('at'), startup_time=startup_time, shutdown_type=shutdown_type)
    model_change = None
    if model_now is not None and model_then is not None:
        same = (model_now.get('config_hash') == model_then.get('config_hash')) and (model_now.get('path') == model_then.get('path'))
        model_change = {'changed': not same, 'now': model_now, 'then': model_then,
                        'note': 'a different model does not rewrite her history; the change is recorded here'}
    return {
        'old_boot_id': (prev or {}).get('boot_id') or (f"pid:{prev.get('pid')}" if prev and prev.get('pid') else None),
        'new_boot_id': boot_id, 'last_known_event': last_known, 'startup_time': startup_time,
        'shutdown_type': shutdown_type, 'unobserved_interval_or_bounds': gap, 'clock_uncertainty': gap['clock_uncertainty'],
        'expired_timers': expired_timers(recovery_rows or [], last_known_at=(last_known or {}).get('at'), startup_time=startup_time),
        'pending_intentions': list(pending_intentions or []), 'unresolved_actions': list(unresolved_actions or []),
        'fresh_source_status': dict(fresh_sources or {}),
        'body_carry': ({'kind': body_carry.get('provenance', {}).get('kind'), 'away_hours': body_carry.get('away_hours'),
                        'gap_observed': body_carry.get('provenance', {}).get('gap_observed', False)} if body_carry else None),
        'model': model_change, 'foreign_sleep_record': foreign,
        'invented': [],
        'note': ('what is here comes from records made before the gap and checks made after it; nothing was observed during it. '
                 'Pending commitments await fresh evidence; unresolved requests stay unresolved until a receipt names them.'),
    }


def waking_words(gap: Dict[str, Any]) -> str:
    """One or two plain sentences for her, saying only what is on record."""
    st = gap.get('shutdown_type')
    b = gap.get('unobserved_interval_or_bounds') or {}
    if st == 'first_boot':
        return 'This is my first record of waking; there is no gap to speak of.'
    if b.get('seconds') is not None:
        # Under a minute the seconds are said as seconds: a 5.9 s restart used
        # to read "about 0 minutes" (W15 pilot X2, 2026-09-15), which is not
        # what the record holds.
        if b['seconds'] >= 3600:
            how = f"about {b['seconds'] / 3600:.1f} hours"
        elif b['seconds'] >= 60:
            how = f"about {b['seconds'] / 60:.0f} minutes"
        else:
            how = f"about {b['seconds']:.0f} seconds"
        span = f"I was away for {how}"
    elif b.get('upper_s') is not None:
        span = f"I was away for up to {b['upper_s'] / 3600:.1f} hours; when exactly I went down is not on record"
    else:
        span = 'how long I was away is not known'
    end = {'chosen_sleep': 'I chose to sleep', 'clean': 'I was shut down cleanly', 'developer_restart': 'Jasper restarted me',
           'unclean': 'I stopped without a record of why'}.get(st, 'how I stopped is not on record')
    extra = ''
    if gap.get('expired_timers'):
        extra = ' A rest timer ran out while I was down; that says nothing about whether I rested.'
    if gap.get('pending_intentions'):
        extra += f" {len(gap['pending_intentions'])} commitment(s) of mine wait for fresh evidence."
    return f"{end}; {span}. I did not observe anything in between.{extra}"


# ---------------------------------------------------------------- fresh status (T096)

def _finite(value):
    try:
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
    except (OverflowError, ValueError):
        return False

def fresh_status(*, checks: Optional[Dict[str, Callable[[], Any]]] = None, now: Optional[float] = None) -> Dict[str, Any]:
    """Every label is the result of a check run now, stamped now. A check
    that raises is reported as unverified, never as alive."""
    now = time.time() if now is None else now
    checks = checks if checks is not None else default_checks()
    out: Dict[str, Any] = {'checked_at': now, 'labels': {}}
    for name, fn in checks.items():
        try:
            value = fn()
            age = value.get('age_s') if isinstance(value, dict) else None
            limit = STALE_AFTER.get(name)
            flags = [value[key] for key in ('alive_now', 'alive', 'live', 'ok', 'available', 'valid')
                     if isinstance(value, dict) and key in value]
            if age is not None and (not _finite(age) or age < 0):
                label = 'unverified'
            elif any(flag is False for flag in flags):
                label = 'absent'
            elif any(flag is not True for flag in flags):
                label = 'unverified'
            else:
                label = 'stale' if (age is not None and limit is not None and age > limit) else ('ok' if value else 'absent')
            out['labels'][name] = {'label': label, 'value': value, 'checked_at': now}
        except Exception as exc:  # noqa: BLE001
            out['labels'][name] = {'label': 'unverified', 'error': f'{type(exc).__name__}: {exc}'[:120], 'checked_at': now}
    out['note'] = 'labels are fresh checks, not remembered process ids; a remembered pid proves nothing about now'
    return out


def default_checks() -> Dict[str, Callable[[], Any]]:
    def process():
        import psutil
        p = psutil.Process(os.getpid())
        return {'pid': p.pid, 'alive_now': p.is_running(), 'started': p.create_time()}
    def body_packet():
        import interoception
        return {'age_s': round(interoception.body_age_s(), 2), 'live': interoception.body_is_live()}
    def pulse_tick():
        import shadow_pulse
        p = shadow_pulse.get()
        if not p:
            return None
        last = (p.last_tick or {}).get('at')
        return {'running': p.status()['running'], 'age_s': round(time.time() - last, 2) if last else None}
    def turn():
        import turn_journal
        rows = turn_journal.recent(1)
        return {'age_s': round(time.time() - rows[0]['at'], 2), 'id': rows[0]['id']} if rows else None
    return {'process': process, 'body_packet': body_packet, 'pulse_tick': pulse_tick, 'turn': turn}


_LAST: Dict[str, Any] = {}


def last() -> Dict[str, Any]:
    return dict(_LAST)


def at_boot(root: str) -> Dict[str, Any]:
    """Called once after sleep_ledger.wake(). Reads only; records the gap in the ledger."""
    import evidence_contract as ec
    gap: Dict[str, Any] = {}
    try:
        import sleep_ledger
        tail = sleep_ledger.effective_tail(root, 6)      # corrected foreign rows are not her events
        if sleep_ledger._cleanstop_order_on():          # ASTRA_CLEANSTOP_ORDER: a rest row written during her own clean stop is part of that stop
            tail = sleep_ledger.without_shutdown_trailers(sleep_ledger.effective_tail(root, 12))[-6:]
        raw = sleep_ledger.read_tail(root, 8)
        corrections = [r for r in raw if r.get('event') == 'correction']
        qualifications = [r for r in raw if r.get('event') == 'qualification']
    except Exception:  # noqa: BLE001
        tail, corrections, qualifications = [], [], []
    try:
        import recovery_memory
        rows = recovery_memory.recent(limit=4)
    except Exception:  # noqa: BLE001
        rows = []
    try:
        import intentions
        pend = [i['intention_id'] for i in intentions.intentions('active')]
    except Exception:  # noqa: BLE001
        pend = []
    try:
        import action_outbox
        unresolved = [r['request_id'] for r in action_outbox.pending()]
    except Exception:  # noqa: BLE001
        unresolved = []
    try:
        import body_continuity
        carry = body_continuity.wake()
    except Exception:  # noqa: BLE001
        carry = None
    model_then = None
    try:
        import continuity_ledger
        for e in reversed(continuity_ledger.events(limit=200)):
            if e.get('event_type') == 'restart_gap':
                model_then = (e.get('payload') or {}).get('model_now')
                break
    except Exception:  # noqa: BLE001
        pass
    gap = orient(boot_id=ec.BOOT_ID, startup_time=ec.BOOT_AT, ledger_tail=tail, recovery_rows=rows, pending_intentions=pend,
                 unresolved_actions=unresolved, fresh_sources=fresh_status()['labels'], model_now=ec.model_identity(),
                 model_then=model_then, body_carry=carry)
    gap['words'] = waking_words(gap)
    gap['ledger_corrections_in_view'] = [{'corrects_ts': c.get('corrects_ts'), 'corrects_pid': c.get('corrects_pid'), 'reason': c.get('reason')}
                                         for c in corrections]
    # A qualification leaves the row hers and in effect; it says one field
    # should not be read the way it reads, with the evidence (2026-09-16).
    gap['ledger_qualifications_in_view'] = [{'qualifies_ts': q.get('qualifies_ts'), 'qualifies_pid': q.get('qualifies_pid'),
                                             'field': q.get('field'), 'recorded': q.get('recorded'), 'supported': q.get('supported'),
                                             'by': q.get('by')} for q in qualifications]
    if qualifications:
        # If the qualified row is the previous end this boot read, say so in her words without deciding what it was.
        last = tail[-1] if tail else {}
        for q in qualifications:
            if round(float(q.get('qualifies_ts') or 0), 3) == round(float(last.get('ts') or 0), 3) and int(q.get('qualifies_pid') or 0) == int(last.get('pid') or 0):
                gap['words'] += f" A note on my record qualifies how that last row reads ({q.get('field')}): {q.get('supported')}"
                break
    try:
        import continuity_ledger
        continuity_ledger.append(ec.envelope('restart_gap', {**{k: v for k, v in gap.items() if k not in ('fresh_source_status',)},
                                                              'model_now': ec.model_identity()},
                                             producer_id='orientation', source_category='system', dedup_key=f'restart_gap:{ec.BOOT_ID}'))
    except Exception:  # noqa: BLE001
        pass
    _LAST.clear()
    _LAST.update(gap)
    return gap
