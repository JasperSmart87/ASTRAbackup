"""Bounded records of body observations during native timed rest."""
from contextlib import closing
import json
import math
from pathlib import Path
import sqlite3
import sqlite_conn  # sqlitewal_pkg
import time
import uuid

PATH = Path(__file__).with_name('recovery_memory.sqlite3')
MODEL_MEANING = ('Missing channels are unknown, not zero; timer expiry is not full recovery. '
                 'Cross-record measurement comparisons require matching known calibration versions. '
                 'Sparse body posts do not establish posture between samples, even if both snapshots say lying.')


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


def _baseline_provenance(body, now, since, baseline):
    """Why a rest-start sample was or was not admitted; no inferred reading."""
    motor, internal = body.get('skeletal', {}), body.get('internal', {})
    ages = {}
    for key, channel in (('skeletal', motor), ('internal', internal)):
        stamp = channel.get('sampled_at')
        ages[key] = round(now - stamp, 2) if _finite(stamp) else None
    if baseline is not None:
        reason = 'fresh synchronized sample at or before the saved rest start'
    elif any(_finite(channel.get('sampled_at')) and now - channel['sampled_at'] > 10
             for channel in (motor, internal)):
        reason = 'a body channel was more than ten seconds old when rest started'
    elif not motor.get('available') or not internal.get('available'):
        reason = 'skeletal or internal channel unavailable when rest started'
    elif any(not _finite(channel.get('sampled_at')) for channel in (motor, internal)):
        reason = 'a body channel had no sample time at rest start'
    elif max(motor['sampled_at'], internal['sampled_at']) > since:
        reason = 'a body channel postdated the saved rest start'
    else:
        reason = 'body channels were not synchronized or otherwise comparable at rest start'
    return {'available': baseline is not None, 'reason': reason, 'sample_ages_s': ages}


def _init_schema(db):   # sqlitewal_pkg: once per process (ASTRA_SQLITE_WAL); every open when off
    db.execute('CREATE TABLE IF NOT EXISTS episodes (id TEXT PRIMARY KEY, started REAL, data TEXT)')


def _connect():
    PATH.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite_conn.connect(PATH, timeout=5, init=_init_schema)   # sqlitewal_pkg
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
    if baseline and (baseline['fatigue_at'] > since or baseline['energy_at'] > since):
        baseline = None
    provenance = _baseline_provenance(body, now, since, baseline)
    row = {'id': str(uuid.uuid4()), 'started_at': since, 'planned_until': until,
           'source': 'astra_choice', 'reason': str(state.get('rest_reason', ''))[:200],
           'status': 'observing', 'baseline': baseline, 'baseline_provenance': provenance, 'latest': None,
           'sample_count': 0, 'missing_samples': 0, 'version_changed': False, 'publisher_changed':False,
           'lying_observed_s': 0, 'max_sample_gap_s': None, 'uncounted_long_gaps': 0,
           'cause_established': False}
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
    # W03: the ledger points at this episode by id. Authority stays here.
    try:
        import continuity_ledger
        continuity_ledger.bridge_ref('recovery_memory', row['id'], note='timed rest episode opened', producer_id='recovery_memory')
    except Exception:  # noqa: BLE001
        pass
    # W10: a prediction written before the outcome, from her own rest history.
    try:
        import predictions
        predictions.predict_rest(row)
    except Exception:  # noqa: BLE001
        pass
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
                anchor = previous or baseline
                if anchor and sample['at'] > anchor['at']:
                    gap = sample['at'] - anchor['at']
                    row['max_sample_gap_s'] = max(row.get('max_sample_gap_s') or 0, gap)
                    if gap > 6:
                        row['uncounted_long_gaps'] = row.get('uncounted_long_gaps', 0) + 1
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


def model_view(rows, compact_tables=False):
    """Small, explicit evidence view. Full observations remain in the journal."""
    def energy(sample):
        value = (sample or {}).get('energy')
        return {'value': value, 'measured': value is not None}

    def direction(delta):
        return ('unavailable' if delta is None else 'increased' if delta > 0 else
                'decreased' if delta < 0 else 'unchanged at reported precision')

    def reserve_meaning(delta):
        # The quantity is available simulated reserve on a 0-to-1 scale. A rise is
        # more reserve available in the simulation; it is not expenditure, metabolic
        # activity, stress or pleasure. A fall is less available; it is not proof of
        # effort. Unchanged is unchanged. Missing is unmeasured, not zero.
        if delta is None:
            return 'not comparable: reserve was not measured at one or both ends, or the samples are not comparable'
        if delta > 0:
            return 'more simulated reserve became available during the observed span; this is not expenditure, metabolic activity, stress or pleasure'
        if delta < 0:
            return 'less simulated reserve was available at the latest sample than at baseline; this is not a measurement of effort or stress'
        return 'no change in available simulated reserve at reported precision'

    def fatigue(row):
        groups = {}
        for joint, r in row.get('fatigue_observations', {}).items():
            trend = direction(r['delta_from_baseline'])
            if r['delta_from_baseline'] is None:
                if r['baseline'] is None:
                    trend = 'unknown: no baseline for this joint'
                elif not r['observed_during_rest']:
                    trend = 'unknown: no later rest reading for this joint'
                else:
                    trend = 'unknown: readings are not comparable'
            reading = {
                'baseline': r['baseline'],
                'last_value_during_rest': r['last_observed'] if r['observed_during_rest'] else None,
                'seconds_after_rest_start': round(r['last_observed_at']-row['started_at'], 2) if r['observed_during_rest'] else None,
                'change': r['delta_from_baseline'], 'direction': trend,
                'reported_in_latest_sample': r['in_latest_sample'],
                'seconds_before_latest_sample': r['seconds_before_latest_sample'] if r['observed_during_rest'] else None}
            # Only identical measurements and times share a row. No averaging.
            key = tuple(reading.values())
            groups.setdefault(key, {'joints': [], **reading})['joints'].append(joint)
        readings = list(groups.values())
        if compact_tables and readings:
            columns = list(readings[0])
            return {'columns': columns, 'rows': [[reading[key] for key in columns] for reading in readings]}
        return readings

    return [{
        'id': row['id'], 'record_type': 'historical rest observations',
        'observation_source': 'Astra body simulation', 'time_unit': 'seconds',
        'status': row['status'], 'started_at': row['started_at'],
        'baseline_provenance': row.get('baseline_provenance', {
            'available': row.get('baseline') is not None,
            'reason': 'rest-start admission detail was not retained in this older record'}),
        'measurement_versions': {
            'baseline': (row.get('baseline') or {}).get('measurement_version'),
            'last_observed': (row.get('latest') or {}).get('measurement_version')},
        'planned_duration_seconds': round(row['planned_until']-row['started_at'], 2),
        'planned_duration_minutes': round((row['planned_until']-row['started_at'])/60, 4),
        'available_simulated_reserve': {
            'quantity': 'available simulated reserve',
            'scale': '0 is none available, 1 is the simulation maximum; dimensionless',
            'baseline': energy(row.get('baseline')),
            'last_observed': energy(row.get('latest')),
            'change': row.get('energy_change'),
            'direction': direction(row.get('energy_change')),
            'meaning': reserve_meaning(row.get('energy_change'))},
        'posture_during_record': {'baseline': (row.get('baseline') or {}).get('posture'),
                                  'last_observed': (row.get('latest') or {}).get('posture')},
        'comparison': row.get('comparison', _comparison(row)),
        'fatigue_observations': fatigue(row),
        'fatigue_history_coverage': ('per-channel observations retained from rest start'
            if row.get('fatigue_tracking_since') == row['started_at'] else 'intermediate observation coverage not established'),
        'lying_coverage': {'counted_seconds': row['lying_observed_s'],
            'method': 'sum of lying sample pairs at most 6 seconds apart; gaps excluded',
            'planned_seconds': round(row['planned_until']-row['started_at'], 2),
            'observed_span_seconds': row.get('observed_span_s'),
            'seconds_in_span_not_counted_as_lying': (round(row['observed_span_s']-row['lying_observed_s'], 2)
                if row.get('observed_span_s') is not None else None),
            'samples_missing': row.get('missing_samples'),
            'largest_observed_sample_gap_seconds': (round(row['max_sample_gap_s'], 2)
                if row.get('max_sample_gap_s') is not None else None),
            'gaps_too_long_to_count_as_lying': row.get('uncounted_long_gaps'),
            'end_sample_gap_seconds': row.get('end_sample_gap_s'),
            'latest_posture_sample': {'posture': (row.get('latest') or {}).get('posture'),
                'seconds_after_rest_start': (round(row['latest']['at']-row['started_at'], 2) if row.get('latest') else None)},
            'meaning': ('counted_seconds is interval evidence of lying within the observed span. It is not the latest posture, '
                        'not the planned duration, and not proof of uninterrupted observation. Seconds not counted were other '
                        'postures, sampling gaps over 6 seconds, or excluded samples.')},
        'sample_count': row['sample_count'],
        'baseline_to_latest_sample_seconds': row.get('observed_span_s'),
        'end_sample_gap_s': row.get('end_sample_gap_s'),
        'cause_of_changes_established': row['cause_established'],
    } for row in rows]
