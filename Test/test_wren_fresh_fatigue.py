"""Wren 21 Oct 2026: ASTRA_FATIGUE_EMPTY_IS_FRESH (grounded_present) and ASTRA_BODY_READING_NEWER (memory_agent)."""
import json

import grounded_present as gp
import memory_agent

NOW = 2_000_000.0


def packet(*, age=2.0, fatigue=None, energy=1.0, present=True):
    sk = {'available': present and age <= 10, 'sampled_at': NOW - age if present else None, 'age_s': age if present else None}
    if sk['available']:
        sk.update(posture={'name': 'lying'}, load={'effort': 0.05}, support={'stable': True}, fatigue=fatigue or {})
    inn = {'available': present and age <= 10, 'sampled_at': NOW - age if present else None, 'age_s': age}
    if inn['available']:
        inn['levels'] = {'energy': energy}
    return {'skeletal': sk, 'internal': inn}


def test_fresh_reading_with_no_joint_over_threshold_is_fresh(monkeypatch):
    monkeypatch.delenv('ASTRA_FATIGUE_EMPTY_IS_FRESH', raising=False)
    for exact, joints in ((False, True), (True, True), (False, False)):
        p = gp.build(body=packet(fatigue={}), now=NOW, exact_numbers=exact, joint_names=joints)
        f = p['body']['fatigue']
        assert f['status'] == 'reported' and f['channels'] == 0 and f['most_tired_level'] == 'fresh'
        assert 'none in any joint (fresh)' in f['meaning']
        assert not any('fatigue' in u for u in p['unknowns']), p['unknowns']
        assert 'not zero' not in json.dumps(p)


def test_stale_and_missing_readings_are_unchanged(monkeypatch):
    monkeypatch.delenv('ASTRA_FATIGUE_EMPTY_IS_FRESH', raising=False)
    stale = gp.build(body=packet(age=40.0), now=NOW)
    assert stale['body']['freshness'] == 'stale' and 'fatigue' not in stale['body']
    assert 'current body state: reading stale' in stale['unknowns']
    absent = gp.build(body=packet(present=False), now=NOW)
    assert absent['body']['freshness'] == 'unavailable' and 'fatigue' not in absent['body']


def test_joints_present_are_unchanged(monkeypatch):
    monkeypatch.delenv('ASTRA_FATIGUE_EMPTY_IS_FRESH', raising=False)
    on = gp.build(body=packet(fatigue={'neck': 0.6, 'trunk': 0.1}), now=NOW)['body']['fatigue']
    monkeypatch.setenv('ASTRA_FATIGUE_EMPTY_IS_FRESH', '0')
    off = gp.build(body=packet(fatigue={'neck': 0.6, 'trunk': 0.1}), now=NOW)['body']['fatigue']
    assert on == off and on['status'] == 'reported' and on['channels'] == 2


def test_switch_off_gives_the_old_text(monkeypatch):
    monkeypatch.setenv('ASTRA_FATIGUE_EMPTY_IS_FRESH', '0')
    p = gp.build(body=packet(fatigue={}), now=NOW)
    assert p['body']['fatigue'] == {'status': 'no channel reported', 'meaning': 'not a reading of zero fatigue'}
    assert 'current fatigue: no channel reported (not zero)' in p['unknowns']


def test_body_reading_newer_fact(monkeypatch):
    monkeypatch.delenv('ASTRA_BODY_READING_NEWER', raising=False)
    line = 'My current body reading is newer than anything I said earlier about my body.'
    assert memory_agent.body_reading_newer('hey did it work? are you feeling more rested and more energetic?').strip() == line
    assert memory_agent.body_reading_newer('how is your neck?').strip() == line
    assert memory_agent.body_reading_newer('tell me what matters the most to you Astra?') == ''
    monkeypatch.setenv('ASTRA_BODY_READING_NEWER', '0')
    assert memory_agent.body_reading_newer('are you tired?') == ''
