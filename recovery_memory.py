"""Bounded records of body observations during native timed rest."""
from contextlib import closing
import json
import math
from pathlib import Path
import sqlite3
import time
import uuid

PATH = Path(__file__).with_name('recovery_memory.sqlite3')
MODEL_MEANING = ('Rest records describe historical observations. Lying is a rest posture. '
                 'Missing channels are unknown, not zero. A completed timer does not prove full recovery or cause.')


def _finite(value):
    return isinstance(value, (float, int)) and not isinstance(value, bool) and math.isfinite(value)


def _sample(body, now):
    motor, internal = body.get('skeletal', {}), body.get('internal', {})
    if not motor.get('available') or not internal.get('available'):
        return None
    stamps = [motor.get('sampled_at'), internal.get('sampled_at')]
    if not all(_finite(t) and 0 <= now-t <= 10 for t in stamps) or abs(stamps[0]-stamps[1]) > 3:
        return None
    version = motor.get('learning', {}).get('measurement_version')
    if motor.get('publisher_id') != internal.get('publisher_id'):
        return None
    energy = internal.get('levels', {}).get('energy')
    fatigue = {k: v for k, v in motor.get('fatigue', {}).items()
               if _finite(v) and 0 <= v <= 1}
    return {'at': min(stamps), 'fatigue_at': stamps[0], 'energy_at': stamps[1],
            'measurement_version': version if _finite(version) else None,
            'publisher_id':motor.get('publisher_id'),
            'posture': str(motor.get('posture', {}).get('name', 'unknown'))[:40],
            'energy': energy if _finite(energy) and 0 <= energy <= 1 else None,
            'fatigue_reported': dict(list(fatigue.items())[:12])}


def _connect():
    PATH.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(PATH, timeout=5)
    db.execute('CREATE TABLE IF NOT EXISTS episodes (id TEXT PRIMARY KEY, started REAL, data TEXT)')
    return db


def _save(db, row):
    db.execute('INSERT OR REPLACE INTO episodes VALUES (?,?,?)',
               (row['id'], row['started_at'], json.dumps(row, allow_nan=False)))


def _remember_fatigue(row, sample):
    if not sample:
        return
    retained = row.setdefault('fatigue_last_observed', {})
    for joint, value in sample.get('fatigue_reported', {}).items():
        if joint not in retained and len(retained) >= 12:
            continue
        stamp = sample.get('fatigue_at', sample['at'])
        if joint not in retained or stamp > retained[joint]['at']:
            retained[joint] = {'value': value, 'at': stamp,
                               'publisher_id': sample.get('publisher_id'),
                               'measurement_version': sample.get('measurement_version')}


def _comparison(row):
    before, after = row.get('baseline'), row.get('latest')
    reasons = []
    if not before:
        reasons.append('baseline unavailable')
    if not after:
        reasons.append('later sample unavailable')
    if before and after:
        if before.get('measurement_version') is None or after.get('measurement_version') is None:
            reasons.append('measurement version unavailable')
        elif row.get('version_changed') or before['measurement_version'] != after['measurement_version']:
            reasons.append('measurement version changed')
        if not before.get('publisher_id') or not after.get('publisher_id'):
            reasons.append('publisher identity unavailable')
        elif row.get('publisher_changed') or before['publisher_id'] != after['publisher_id']:
            reasons.append('publisher changed')
        if after['at'] <= before['at']:
            reasons.append('no sample after baseline')
    energy_reasons = list(reasons)
    if before and after and (before.get('energy') is None or after.get('energy') is None):
        energy_reasons.append('energy value unavailable')
    return {'samples_comparable': not reasons, 'sample_limits': reasons,
            'energy_comparable': not energy_reasons, 'energy_limits': energy_reasons}


def start(state, body, now=None):
    now = time.time() if now is None else now
    since, until = state.get('asleep_at'), state.get('chosen_until')
    if not all(_finite(v) for v in (since, until, now)) or not since <= now < until <= since+7200:
        raise ValueError('A current saved timed rest is required.')
    baseline = _sample(body, now)
    if baseline and baseline['at'] > since:
        baseline = None
    row = {'id': str(uuid.uuid4()), 'started_at': since, 'planned_until': until,
           'source': 'astra_choice', 'reason': str(state.get('rest_reason', ''))[:200],
           'status': 'observing', 'baseline': baseline, 'latest': None,
           'sample_count': 0, 'missing_samples': 0, 'version_changed': False, 'publisher_changed':False,
           'lying_observed_s': 0, 'cause_established': False}
    row['fatigue_tracking_since'] = since
    _remember_fatigue(row, baseline)
    with closing(_connect()) as db, db:
        db.execute('BEGIN IMMEDIATE')
        for (raw,) in db.execute('SELECT data FROM episodes').fetchall():
            previous = json.loads(raw)
            if previous['status'] == 'observing':
                previous.update(status='replaced', ended_at=now)
                _save(db, previous)
        _save(db, row)
        db.execute('DELETE FROM episodes WHERE id NOT IN (SELECT id FROM episodes ORDER BY started DESC LIMIT 24)')
    return row['id']


def observe(body, rest_state, now=None):
    """Called by body updates. It never starts, extends, or ends actual rest."""
    if not PATH.exists():
        return
    now = time.time() if now is None else now
    with closing(_connect()) as db, db:
        db.execute('BEGIN IMMEDIATE')
        raw = db.execute('SELECT data FROM episodes ORDER BY started DESC LIMIT 1').fetchone()
        if not raw:
            return
        row = json.loads(raw[0])
        if row['status'] != 'observing':
            return
        same_rest = rest_state.get('asleep') and rest_state.get('asleep_at') == row['started_at']
        if now >= row['planned_until']:
            row.update(status='timer_elapsed', ended_at=row['planned_until'])
        elif not same_rest:
            row.update(status='interrupted', ended_at=now)
        else:
            if callable(body):
                body = body()
            sample = _sample(body, now)
            previous = row['latest']
            if sample is None:
                row['missing_samples'] += 1
            elif sample['at'] >= row['started_at'] and (not previous or sample['at'] > previous['at']):
                baseline = row['baseline']
                if any(old and old.get('publisher_id') != sample.get('publisher_id') for old in (baseline,previous)):
                    row['publisher_changed'] = True
                if baseline and sample['measurement_version'] != baseline['measurement_version']:
                    row['version_changed'] = True
                if previous and sample['measurement_version'] != previous['measurement_version']:
                    row['version_changed'] = True
                if (previous and not row['version_changed'] and not row.get('publisher_changed') and sample['posture'] == previous['posture'] == 'lying'
                        and 0 < sample['at']-previous['at'] <= 6):
                    row['lying_observed_s'] += sample['at']-previous['at']
                row['latest'] = sample
                row['sample_count'] += 1
                if 'fatigue_tracking_since' not in row:
                    row['fatigue_tracking_since'] = now
                    _remember_fatigue(row, baseline)
                    _remember_fatigue(row, previous)
                _remember_fatigue(row, sample)
        _save(db, row)


def recent(limit=3, now=None):
    if not PATH.exists():
        return []
    now = time.time() if now is None else now
    with closing(_connect()) as db:
        rows = [json.loads(r[0]) for r in db.execute('SELECT data FROM episodes ORDER BY started DESC LIMIT ?',
                                                   (max(1, min(8, int(limit))),))]
    for row in rows:
        before, after = row['baseline'], row['latest']
        row['comparison'] = _comparison(row)
        comparable = row['comparison']['samples_comparable']
        row['energy_change'] = (round(after['energy']-before['energy'], 4)
                                if comparable and before['energy'] is not None and after['energy'] is not None else None)
        row['fatigue_changes_reported'] = ({joint:round(value-before['fatigue_reported'][joint],4)
            for joint,value in after['fatigue_reported'].items() if joint in before['fatigue_reported']}
            if comparable else None)
        row['observed_span_s'] = round(after['at']-before['at'], 2) if comparable else None
        row['lying_observed_s'] = round(row['lying_observed_s'], 2)
        row['timer_elapsed'] = now >= row['planned_until']
        # The timer can finish while the renderer sends nothing. Reading the
        # record must not imply continued observation or invent an endpoint.
        if row['status']=='observing' and row['timer_elapsed']:
            row.update(status='timer_elapsed', ended_at=row['planned_until'])
        row['observation_age_s'] = round(now-after['at'],2) if after else None
        row['observations_current'] = bool(after and 0 <= now-after['at'] <= 10)
        row['end_sample_gap_s'] = (round(row.get('ended_at', now)-after['at'], 2) if after else None)
        # Legacy records have no intermediate channel history. Read their two
        # stored samples without claiming to reconstruct the missing interval.
        _remember_fatigue(row, before)
        _remember_fatigue(row, after)
        row['fatigue_observations'] = {}
        for joint, reading in row.get('fatigue_last_observed', {}).items():
            baseline_value = (before or {}).get('fatigue_reported', {}).get(joint)
            observed_in_rest = reading['at'] >= row['started_at']
            can_compare = (comparable and observed_in_rest and baseline_value is not None
                           and reading['at'] > before.get('fatigue_at', before['at'])
                           and reading.get('publisher_id') == before.get('publisher_id')
                           and reading.get('measurement_version') == before.get('measurement_version'))
            row['fatigue_observations'][joint] = {
                'baseline': baseline_value, 'last_observed': reading['value'],
                'last_observed_at': reading['at'], 'observed_during_rest': observed_in_rest,
                'in_latest_sample': bool(after and joint in after['fatigue_reported']),
                'seconds_before_latest_sample': round(after.get('fatigue_at', after['at'])-reading['at'], 2) if after else None,
                'delta_from_baseline': round(reading['value']-baseline_value, 4) if can_compare else None}
        row['meaning'] = ('Historical observations, not current state or proof of cause. timer_elapsed means elapsed time, not full recovery. '
                          'lying_observed_s counts only consecutive lying samples no more than 6 seconds apart. '
                          'Lying is a rest posture, not evidence of fatigue increasing. '
                          'Missing fatigue keys are unreported, not measured zero. Per-channel last observations can precede the latest sample.')
    return rows


def model_view(rows):
    """Small, explicit evidence view. Full observations remain in the journal."""
    def energy(sample):
        value = (sample or {}).get('energy')
        return {'value': value, 'measured': value is not None}

    def direction(delta):
        return ('unavailable' if delta is None else 'increased' if delta > 0 else
                'decreased' if delta < 0 else 'unchanged at reported precision')

    def fatigue(row):
        groups = {}
        for joint, r in row.get('fatigue_observations', {}).items():
            reading = {
                'baseline': r['baseline'],
                'last_value_during_rest': r['last_observed'] if r['observed_during_rest'] else None,
                'seconds_after_rest_start': round(r['last_observed_at']-row['started_at'], 2) if r['observed_during_rest'] else None,
                'change': r['delta_from_baseline'], 'direction': direction(r['delta_from_baseline']),
                'reported_in_latest_sample': r['in_latest_sample'],
                'seconds_before_latest_sample': r['seconds_before_latest_sample'] if r['observed_during_rest'] else None}
            # Only identical measurements and times share a row. No averaging.
            key = tuple(reading.values())
            groups.setdefault(key, {'joints': [], **reading})['joints'].append(joint)
        return list(groups.values())

    return [{
        'id': row['id'], 'record_type': 'historical rest observations',
        'observation_source': 'Astra body simulation', 'time_unit': 'seconds',
        'status': row['status'], 'started_at': row['started_at'],
        'planned_duration_seconds': round(row['planned_until']-row['started_at'], 2),
        'baseline_energy': energy(row.get('baseline')),
        'last_observed_energy': energy(row.get('latest')),
        'posture_during_record': {'baseline': (row.get('baseline') or {}).get('posture'),
                                  'last_observed': (row.get('latest') or {}).get('posture')},
        'comparison': row.get('comparison', _comparison(row)),
        'fatigue_observations': fatigue(row),
        'fatigue_history_coverage': ('per-channel observations retained from rest start'
            if row.get('fatigue_tracking_since') == row['started_at'] else 'intermediate observation coverage not established'),
        'energy_change': row.get('energy_change'),
        'energy_change_direction': direction(row.get('energy_change')),
        'lying_observed_s': row['lying_observed_s'],
        'sample_count': row['sample_count'],
        'observed_span_s': row.get('observed_span_s'),
        'end_sample_gap_s': row.get('end_sample_gap_s'),
        'cause_established': row['cause_established'],
    } for row in rows]
