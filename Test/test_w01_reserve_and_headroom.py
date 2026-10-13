"""W01: reserve and lying-coverage semantics in the recovery view, and exact generation headroom.

T007 reserve increase is more available reserve, not expenditure.
T008 decrease and unchanged carry no recovery narrative.
T009 measured zero stays a measurement; missing stays unknown.
T010 counted lying seconds stay distinct from last posture, span and planned time.
T011 an earlier fatigue comparison stays valid while the endpoint stays unknown.
T012/T013/T014 the rendered prompt plus the answer allowance plus a margin fits the working context, on every call.
"""
import copy
import json
from pathlib import Path

import pytest

import recovery_memory as memory
import local_architect
import token_account

FIXTURE = Path(__file__).resolve().parents[1] / 'work' / 'body-sense-20260908' / 'body56-recovery-final.json'


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(memory, 'PATH', tmp_path / 'recovery.sqlite3')


def body(at, energy=.1, posture='lying', version=3):
    return {'skeletal': {'available': True, 'sampled_at': at, 'publisher_id': 'renderer',
                         'posture': {'name': posture}, 'fatigue': {'rightShoulder': .5},
                         'learning': {'measurement_version': version}},
            'internal': {'available': True, 'sampled_at': at, 'publisher_id': 'renderer', 'levels': {'energy': energy}}}


def rest(start=100, until=160):
    return {'asleep': True, 'asleep_at': start, 'chosen_until': until, 'rest_reason': 'recover'}


def _load_fixture():
    row = json.loads(FIXTURE.read_text(encoding='utf-8'))
    from contextlib import closing
    with closing(memory._connect()) as db, db:
        memory._save(db, row)
    return row


@pytest.mark.skipif(not FIXTURE.exists(), reason='body56 fixture not present')
def test_body56_fixture_reserve_rise_is_available_reserve_not_expenditure_and_lying_stays_distinct():
    saved = _load_fixture()
    rows = memory.recent(now=saved['planned_until'] + 100)
    view = memory.model_view(rows)[0]
    reserve = view['available_simulated_reserve']
    assert reserve['quantity'] == 'available simulated reserve'
    assert reserve['baseline'] == {'value': 0, 'measured': True}          # T009: zero is a measurement
    assert reserve['last_observed'] == {'value': .677, 'measured': True}
    assert reserve['change'] == .677 and reserve['direction'] == 'increased'
    assert 'more simulated reserve became available' in reserve['meaning']  # T007
    for word in ('expenditure', 'metabolic', 'stress'):
        assert f'not expenditure' in reserve['meaning'] or word in reserve['meaning']
    lying = view['lying_coverage']
    assert lying['counted_seconds'] == 111.17                                # T010
    assert lying['planned_seconds'] == 120
    assert lying['observed_span_seconds'] == round(saved['latest']['at'] - saved['baseline']['at'], 2)
    assert lying['seconds_in_span_not_counted_as_lying'] == round(lying['observed_span_seconds'] - 111.17, 2)
    assert lying['latest_posture_sample']['posture'] == 'lying'
    assert lying['end_sample_gap_seconds'] == 4.0
    assert 'not the planned duration' in lying['meaning']
    # T011: the 1 -> 0.0472 decline is an earlier comparison; the endpoint stays unknown.
    shoulder = next(r for r in view['fatigue_observations'] if 'leftShoulder' in r['joints'])
    assert shoulder['baseline'] == 1 and shoulder['last_value_during_rest'] == .0472
    assert shoulder['change'] == -.9528 and shoulder['reported_in_latest_sample'] is False
    assert shoulder['seconds_after_rest_start'] == pytest.approx(52.27, abs=.01)
    # The compact table carries the same fields, and the receipt is untouched.
    original = copy.deepcopy(rows)
    compact = memory.model_view(rows, compact_tables=True)[0]
    assert compact['available_simulated_reserve'] == reserve and compact['lying_coverage'] == lying
    assert rows == original


@pytest.mark.parametrize('after, direction, phrase', [
    (.3, 'increased', 'more simulated reserve became available'),
    (.1, 'decreased', 'less simulated reserve was available'),
    (.2, 'unchanged at reported precision', 'no change in available simulated reserve'),
])
def test_reserve_direction_carries_its_own_meaning_without_a_recovery_story(after, direction, phrase):
    memory.start(rest(), body(99, .2, 'standing'), now=100)
    memory.observe(body(105, after), rest(), now=105)
    reserve = memory.model_view(memory.recent(now=106))[0]['available_simulated_reserve']
    assert reserve['direction'] == direction
    assert phrase in reserve['meaning']
    assert 'recover' not in reserve['meaning'] and 'rested' not in reserve['meaning']   # T008


def test_missing_reserve_is_unknown_not_zero_and_not_compared():
    memory.start(rest(), body(99, .2, 'standing'), now=100)
    later = body(105, .3)
    later['internal']['levels'] = {}
    memory.observe(later, rest(), now=105)
    reserve = memory.model_view(memory.recent(now=106))[0]['available_simulated_reserve']
    assert reserve['last_observed'] == {'value': None, 'measured': False}          # T009
    assert reserve['change'] is None and reserve['direction'] == 'unavailable'
    assert reserve['meaning'].startswith('not comparable')


def test_lying_coverage_separates_counted_seconds_from_span_last_posture_and_plan():
    memory.start(rest(), body(99, .1, 'standing'), now=100)
    memory.observe(body(102, .12), rest(), now=102)       # standing -> lying pair: not counted
    memory.observe(body(106, .2), rest(), now=106)        # 4 s lying pair: counted
    memory.observe(body(130, .3), rest(), now=130)        # 24 s gap: not counted
    memory.observe(body(133, .3, 'standing'), rest(), now=133)
    lying = memory.model_view(memory.recent(now=134))[0]['lying_coverage']
    assert lying['counted_seconds'] == 4
    assert lying['planned_seconds'] == 60
    assert lying['observed_span_seconds'] == 34
    assert lying['seconds_in_span_not_counted_as_lying'] == 30
    assert lying['latest_posture_sample'] == {'posture': 'standing', 'seconds_after_rest_start': 33}


# ------------------------------------------------------------------ headroom (T012-T014)

def test_prompt_plus_answer_plus_margin_must_fit_the_working_context(monkeypatch):
    monkeypatch.delenv('ASTRA_LOCAL_BUDGET_MARGIN', raising=False)
    plan = local_architect.plan_budget(3000, 512, working=8192, margin=256, max_in=8192)
    assert plan['allowed_out'] == 512 and plan['refused'] is None
    # A prompt that fits the input cap can still leave no room to answer.
    plan = local_architect.plan_budget(7900, 512, working=8192, margin=256, max_in=8192)
    assert plan['refused'] and 'leaves 36 tokens' in plan['refused']
    # Room below the ask clips the ask; the margin is never spent.
    plan = local_architect.plan_budget(7000, 2048, working=8192, margin=256, max_in=8192)
    assert plan['allowed_out'] == 8192 - 7000 - 256
    # The input cap still holds on its own.
    plan = local_architect.plan_budget(9000, 16, working=16000, margin=0, max_in=8192)
    assert 'exceeds the input cap' in plan['refused']


def test_reasoning_tokens_count_against_the_answer_allowance():
    plan = local_architect.plan_budget(7000, 512, reasoning_tokens=1024, marker_tokens=8, working=8192, margin=256, max_in=8192)
    assert plan['asked'] == 512 + 1024 + 8
    assert plan['allowed_out'] == 8192 - 7000 - 256 < plan['asked']
    assert plan['refused'] and plan['answer_out'] is None  # No final answer fits after reasoning.
    plan = local_architect.plan_budget(6000, 512, reasoning_tokens=1024, marker_tokens=8, working=8192, margin=256, max_in=8192)
    assert plan['allowed_out'] == plan['asked']   # room 1936 covers the whole ask


def test_the_budget_reads_the_configured_working_context_and_reserve_minimum(monkeypatch):
    monkeypatch.setenv('ASTRA_LOCAL_BUDGET_MARGIN', '100')
    monkeypatch.setenv('ASTRA_ARCHITECT_MAX_INPUT_TOKENS', '8192')
    plan = local_architect.plan_budget(token_account.WORKING - 100 - token_account.RESERVE_MIN, 64)
    assert plan['refused'] is None and plan['allowed_out'] == 64 and plan['margin'] == 100
    plan = local_architect.plan_budget(token_account.WORKING - 100 - token_account.RESERVE_MIN + 1, 64)
    assert plan['refused']
