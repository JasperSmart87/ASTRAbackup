"""W12: restart, speech and operational dashboard (T091-T096)."""
import json
from unittest.mock import Mock

import pytest

import orientation as ori
import speech_ledger as sl


def tail(prev_end='clean', last_event='sleep', last_ts=1000.0, wake_ts=5000.0, **extra):
    return [{'event': last_event, 'ts': last_ts, 'pid': 111, 'initiated_by': 'self' if prev_end == 'chosen_sleep' else 'atexit', **extra},
            {'event': 'wake', 'ts': wake_ts, 'pid': 222, 'prev_end': prev_end}]


# T091 unclean gap
def test_a_restart_reports_absent_observation_not_invented_experience():
    g = ori.orient(boot_id='b2', startup_time=5000.0, ledger_tail=tail('unclean', last_event='note', last_ts=1000.0))
    assert g['shutdown_type'] == 'unclean' and g['old_boot_id'] == 'pid:111' and g['new_boot_id'] == 'b2'
    assert g['last_known_event']['event'] == 'note' and g['last_known_event']['at'] == 1000.0
    b = g['unobserved_interval_or_bounds']
    assert b['seconds'] is None and b['lower_s'] == 0.0 and b['upper_s'] == 4000.0 and 'unclean' in b['clock_uncertainty']
    assert g['invented'] == [] and 'nothing was observed during it' in g['note']
    words = ori.waking_words(g)
    assert 'without a record of why' in words and 'up to 1.1 hours' in words and 'did not observe anything' in words
    first = ori.orient(boot_id='b1', startup_time=5000.0, ledger_tail=[])
    assert first['shutdown_type'] == 'first_boot' and 'first record of waking' in ori.waking_words(first)


# T092 clock change across boot
def test_uncertain_wall_clock_elapsed_time_stays_uncertain():
    back = ori.unobserved_interval(last_known_at=9000.0, startup_time=5000.0, shutdown_type='clean')
    assert back['seconds'] is None and 'moved backwards' in back['clock_uncertainty']
    clean = ori.unobserved_interval(last_known_at=1000.0, startup_time=5000.0, shutdown_type='chosen_sleep')
    assert clean['seconds'] == 4000.0 and 'clock change during the gap would not be visible' in clean['clock_uncertainty']
    none = ori.unobserved_interval(last_known_at=None, startup_time=5000.0, shutdown_type='clean')
    assert none['seconds'] is None and none['upper_s'] is None
    g = ori.orient(boot_id='b3', startup_time=5000.0, ledger_tail=tail('clean', last_ts=9000.0))
    assert 'how long I was away is not known' in ori.waking_words(g)


# T093 expired timer
def test_a_timer_that_expired_during_absence_proves_neither_rest_nor_recovery():
    rows = [{'id': 'r1', 'planned_until': 3000.0, 'status': 'timer_elapsed', 'lying_observed_s': 40.0},
            {'id': 'r2', 'planned_until': 900.0, 'status': 'timer_elapsed', 'lying_observed_s': 100.0},
            {'id': 'r3', 'planned_until': 4500.0, 'status': 'observing', 'lying_observed_s': 5.0}]
    g = ori.orient(boot_id='b4', startup_time=5000.0, ledger_tail=tail('unclean', last_ts=1000.0), recovery_rows=rows)
    ids = [e['rest_id'] for e in g['expired_timers']]
    assert ids == ['r1', 'r3'] and all('proves neither rest nor recovery' in e['note'] for e in g['expired_timers'])
    assert g['expired_timers'][0]['observed_lying_before_gap_s'] == 40.0
    assert 'ran out while I was down' in ori.waking_words(g)
    carry = {'away_hours': 1.1, 'provenance': {'kind': 'restart_prediction', 'gap_observed': False}}
    g2 = ori.orient(boot_id='b5', startup_time=5000.0, ledger_tail=tail(), body_carry=carry)
    assert g2['body_carry'] == {'kind': 'restart_prediction', 'away_hours': 1.1, 'gap_observed': False}


# T094 incomplete speech
def test_played_sentences_stay_recorded_and_unspoken_drafts_are_not_delivered():
    L = sl.SpeechLedger()
    t = L.begin_turn('turn-1')
    L.queued('I am here.', now=1.0)
    L.queued('The room is quiet.', now=2.0)
    L.synthesis('I am here.', now=3.0); L.playback_started(now=4.0); L.playback_ended(finished=True, seconds=1.2, now=5.0)
    L.synthesis('The room is quiet.', now=6.0); L.playback_started(now=7.0); L.playback_ended(finished=False, seconds=0.4, reason='someone spoke', now=8.0)
    with pytest.raises(ValueError):
        L.queued('   ')
    L.queued('And I was going to say', now=9.0)                         # queued but never voiced
    out = L.close_turn(t)
    rows = L.turn_rows(t)
    assert [r['delivery_status'] for r in rows] == ['played', 'cancelled', 'not_played'] and out['not_played'] == 1
    assert rows[0]['audio_complete'] is True and rows[0]['text_complete'] is True
    assert rows[1]['seconds_heard'] == 0.4 and rows[1]['cancellation_reason'] == 'someone spoke' and rows[1]['audio_complete'] is False
    assert L.transcript(t, delivered_only=True) == 'I am here.'
    assert L.transcript(t) == 'I am here. The room is quiet. And I was going to say'


# T095 transcript coverage
def test_tool_stage_and_final_speech_match_delivery_records_and_the_durable_turn():
    L = sl.SpeechLedger()
    t = L.begin_turn('turn-2')
    for s in ('Let me look.', 'The ball is blue.'):
        L.queued(s); L.synthesis(s); L.playback_started(); L.playback_ended(finished=True, seconds=1.0)
    cov = L.coverage(t, intended_text='Let me look. The ball is blue.', journal_text='Let me look. The ball is blue.')
    assert cov['consistent'] is True and cov['sentences_played'] == 2 and cov['not_played'] == []
    bad = L.coverage(t, intended_text='Let me look.', journal_text='The ball is blue.')
    assert bad['consistent'] is False and bad['missing_from_journal'] == ['Let me look.'] and bad['queued_but_not_in_intended_text'] == ['The ball is blue.']
    assert 'nothing about whether the words were true' in bad['note']
    from conversation_reply import SentenceDelivery
    spoken = []
    d = SentenceDelivery(spoken.append)
    d.feed('One thing. Two thi')
    assert spoken == ['One thing.'] and d.transcript('final words.') == 'One thing. final words.'


# T096 dashboard freshness
def test_health_labels_come_from_fresh_checks_not_stale_process_ids():
    checks = {'process': lambda: {'pid': 1, 'alive_now': True}, 'body_packet': lambda: {'age_s': 40.0},
              'pulse_tick': lambda: {'running': True, 'age_s': 3.0}, 'turn': lambda: None,
              'voice': Mock(side_effect=OSError('device gone'))}
    s = ori.fresh_status(checks=checks, now=1234.0)
    labels = {k: v['label'] for k, v in s['labels'].items()}
    assert labels == {'process': 'ok', 'body_packet': 'stale', 'pulse_tick': 'ok', 'turn': 'absent', 'voice': 'unverified'}
    assert all(v['checked_at'] == 1234.0 for v in s['labels'].values()) and 'remembered pid proves nothing' in s['note']
    assert 'OSError' in s['labels']['voice']['error']
    live = ori.fresh_status()
    assert live['labels']['process']['label'] == 'ok' and live['labels']['process']['value']['alive_now'] is True


def test_model_replacement_is_recorded_beside_the_gap_and_boot_orientation_writes_the_ledger(tmp_path, monkeypatch):
    import continuity_ledger, evidence_contract as ec, recovery_memory, intentions, action_outbox
    monkeypatch.setattr(continuity_ledger, 'PATH', tmp_path / 'l.sqlite3')
    monkeypatch.setattr(recovery_memory, 'PATH', tmp_path / 'r.sqlite3')
    monkeypatch.setattr(intentions, 'PATH', tmp_path / 'i.sqlite3')
    monkeypatch.setattr(action_outbox, 'PATH', tmp_path / 'o.sqlite3')
    g = ori.orient(boot_id='b6', startup_time=5000.0, ledger_tail=tail(), model_now={'path': 'ministral-3-3b', 'config_hash': 'aa'},
                   model_then={'path': 'ministral-3-8b', 'config_hash': 'bb'})
    assert g['model']['changed'] is True and 'does not rewrite her history' in g['model']['note']
    (tmp_path / 'sleep_ledger.jsonl').write_text('\n'.join(json.dumps(e) for e in tail('chosen_sleep')) + '\n', encoding='utf-8')
    import sleep_ledger
    monkeypatch.setattr(sleep_ledger, '_path', lambda root: str(tmp_path / 'sleep_ledger.jsonl'))
    gap = ori.at_boot(str(tmp_path))
    assert gap['shutdown_type'] == 'chosen_sleep' and gap['new_boot_id'] == ec.BOOT_ID and gap['words'].startswith('I chose to sleep')
    assert continuity_ledger.snapshot()['event_counts']['restart_gap'] == 1 and ori.last()['new_boot_id'] == ec.BOOT_ID
    assert gap['fresh_source_status']['process']['label'] == 'ok'


def test_a_sleep_record_from_another_process_is_not_her_clean_end():
    rows = [{'event': 'wake', 'ts': 100.0, 'pid': 25324, 'prev_end': 'clean'},
            {'event': 'sleep', 'ts': 900.0, 'pid': 18768, 'initiated_by': 'atexit', 'reason': 'process atexit'},
            {'event': 'wake', 'ts': 5000.0, 'pid': 9036, 'prev_end': 'clean'}]
    g = ori.orient(boot_id='b9', startup_time=5000.0, ledger_tail=rows)
    assert g['shutdown_type'] == 'unclean' and g['foreign_sleep_record']['record_pid'] == 18768 and g['foreign_sleep_record']['her_pid'] == 25324
    assert g['last_known_event'] == {'event': 'wake', 'at': 100.0, 'pid': 25324, 'initiated_by': None, 'detail': None}
    assert g['unobserved_interval_or_bounds']['upper_s'] == 4900.0 and g['unobserved_interval_or_bounds']['seconds'] is None
    assert 'without a record of why' in ori.waking_words(g)
    own = ori.orient(boot_id='b10', startup_time=5000.0, ledger_tail=[rows[0], dict(rows[1], pid=25324, initiated_by='self'), dict(rows[2], prev_end='chosen_sleep')])
    assert own['shutdown_type'] == 'chosen_sleep' and own['foreign_sleep_record'] is None


def test_a_corrected_foreign_sleep_row_stays_on_record_but_is_not_her_end(tmp_path):
    import sleep_ledger
    root = str(tmp_path)
    sleep_ledger.append_event(root, 'wake', prev_end='clean')
    hers = sleep_ledger.read_tail(root, 1)[0]['pid']
    with open(sleep_ledger._path(root), 'a', encoding='utf-8') as fh:
        fh.write(json.dumps({'event': 'sleep', 'ts': hers and 1789421114.2, 'pid': 18768, 'initiated_by': 'atexit', 'reason': 'process atexit'}) + '\n')
    assert sleep_ledger.effective_tail(root, 1)[0]['event'] == 'sleep'                 # before the correction it counts
    with pytest.raises(ValueError):
        sleep_ledger.correct(root, corrects_ts=1789421114.2, corrects_pid=18768, reason='', evidence='')
    sleep_ledger.correct(root, corrects_ts=1789421114.2, corrects_pid=18768, reason='written by a test process', evidence='pytest run 22:18-22:30')
    raw = sleep_ledger.read_tail(root, 5)
    assert [r['event'] for r in raw] == ['wake', 'sleep', 'correction'] and raw[1]['pid'] == 18768   # nothing rewritten
    eff = sleep_ledger.effective_tail(root, 5)
    assert [r['event'] for r in eff] == ['wake']                                                    # the foreign row is not counted
    w = sleep_ledger.wake(root)
    assert w['prev_end'] == 'unclean'                                                                # her own end is unrecorded
