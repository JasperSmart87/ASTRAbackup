"""Clock, identity, goal, and observed-source preservation using isolated state."""
import ast
from copy import deepcopy
from pathlib import Path
import sys
import threading
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parents[1]


def load(name, tmp_path):
    path = ROOT / (name + '.py')
    tree = ast.parse(path.read_text(encoding='utf-8-sig'))
    tree.body = [n for n in tree.body if not (isinstance(n, ast.ImportFrom) and n.module == 'log')
                 and not (isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'log' for t in n.targets))]
    scope = {'__name__': 'snag_' + name, '__file__': str(path), 'log': Mock()}
    exec(compile(tree, str(path), 'exec'), scope)
    scope['PATH'] = tmp_path / (name + '.sqlite3')
    scope['_ledger'] = Mock()
    return SimpleNamespace(**scope), scope


@pytest.mark.parametrize('reading', [{'alive_now': False}, {'live': False, 'age_s': 0},
                                     {'alive': None}, {'age_s': float('nan')}, {'age_s': -1}])
def test_health_dictionary_does_not_override_failed_check(tmp_path, reading):
    api, _ = load('orientation', tmp_path)
    label = api.fresh_status(checks={'body_packet': lambda: reading}, now=1)['labels']['body_packet']['label']
    assert label in ('absent', 'unverified')


@pytest.mark.parametrize('stamp', [True, float('nan'), float('inf'), 'unknown'])
def test_unreadable_boot_clock_has_no_invented_gap(tmp_path, stamp):
    api, _ = load('orientation', tmp_path)
    assert api.unobserved_interval(last_known_at=stamp, startup_time=100, shutdown_type='clean')['seconds'] is None


@pytest.mark.parametrize('kind', ['agent', 'system', 'self', 'discord'])
def test_nonphysical_identities_do_not_acquire_camera_rhythms(tmp_path, kind):
    api, scope = load('people', tmp_path)
    book = {'entity': {'kind': kind, 'hours': {'1': 100}, 'days_seen': ['a', 'b', 'c']}}
    before = deepcopy(book)
    scope['_load'] = lambda: book
    scope['_save'] = Mock()
    assert api.saw('entity') == 0
    assert api.rhythm('entity') == ''
    assert book == before and not scope['_save'].called


def test_zero_fact_budget_does_not_send_every_fact(tmp_path, monkeypatch):
    api, scope = load('people', tmp_path)
    scope['_load'] = lambda: {'person': {'facts': [{'text': 'PRIVATE FACT', 'source': 'observed'}]}}
    scope['resolve'] = lambda name: name
    scope['shared_memories'] = lambda *a, **k: []
    monkeypatch.setitem(sys.modules, 'tone', SimpleNamespace(describe=lambda _: ''))
    assert 'PRIVATE FACT' not in api.biography('person', max_facts=0)


def test_agent_or_system_turn_does_not_count_as_a_person_answer(tmp_path):
    api, scope = load('conversation_log', tmp_path)
    scope['_rows'] = lambda: [{'at': 101, 'sender': 'agent'}, {'at': 102, 'sender': 'system'}]
    scope['time'] = SimpleNamespace(time=lambda: 200)
    assert api.was_answered(100, within_s=5) == (False, None)
    scope['_rows'] = lambda: [{'at': float('nan'), 'sender': 'user'}, {'at': 103, 'sender': 'user'}]
    assert api.was_answered(100, within_s=5) == (True, 3)


def test_missing_attribution_method_does_not_prove_named_speaker(tmp_path):
    api, _ = load('conversation_log', tmp_path)
    assert api.human_turns([{'sender': 'user', 'speaker': 'Jasper'}], attributed_only=True) == []


def test_active_status_cannot_bypass_adoption_or_capacity(tmp_path):
    api, scope = load('intentions', tmp_path)
    scope['MAX_ACTIVE'] = 1
    first = api.propose('first', origin='user')
    second = api.propose('second', origin='user')
    with pytest.raises(api.IntentionError):
        api.set_goal_status(first['goal_id'], 'active', reason='plain prose')
    api.adopt(first['goal_id'], decision_id='one')
    api.adopt(second['goal_id'], decision_id='two', activate=False)
    with pytest.raises(api.IntentionError):
        api.set_goal_status(second['goal_id'], 'active', reason='resume')
    assert api.capacity()['active'] == 1


def test_concurrent_adoptions_observe_the_same_capacity_transaction(tmp_path):
    api, scope = load('intentions', tmp_path)
    scope['MAX_ACTIVE'] = 1
    goals = [api.propose(str(i), origin='user') for i in range(3)]
    barrier = threading.Barrier(3)
    outcomes, errors = [], []
    def adopt(goal):
        try:
            barrier.wait(timeout=2)
            outcomes.append(api.adopt(goal['goal_id'], decision_id='fixture'))
        except Exception as error:
            errors.append(error)
    threads = [threading.Thread(target=adopt, args=(goal,)) for goal in goals]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(3)
    assert not errors and all(not thread.is_alive() for thread in threads)
    assert api.capacity()['active'] == 1
    assert sum(result.get('review_required') is True for result in outcomes) == 2


@pytest.mark.parametrize('stamp', [101, True, float('nan'), float('inf'), 10 ** 1000])
def test_future_or_invalid_prerequisite_does_not_fire(tmp_path, stamp):
    api, _ = load('intentions', tmp_path)
    goal = api.propose('fixture', origin='user')
    api.adopt(goal['goal_id'], decision_id='native')
    intention = api.commit(goal['goal_id'], trigger={'kind': 'time_after', 'seconds': 5},
                           decision_id='native', prerequisites=['body_live'])
    result = api.verify_prerequisites(intention['intention_id'], facts={
        'boot_at': 50, 'body_live': {'observed_time': stamp, 'value': True}}, now=100)
    assert result['prerequisites'][0]['verified'] is False


def test_episode_update_keeps_prior_observations(tmp_path):
    api, _ = load('episodes', tmp_path)
    original = {'episode_id': 'one', 'source_category': 'simulation', 'kind': 'command',
                'started': 100, 'interpretation_revisions': [], 'outcome': 'pending'}
    api.save(original)
    updated = api.save(dict(original, outcome='measured'))
    assert updated['observation_revision'] == 2
    versions = api.observation_versions('one')
    assert [row['episode']['outcome'] for row in versions] == ['pending', 'measured']
    api.save(dict(original, outcome='measured'))
    assert len(api.observation_versions('one')) == 2


@pytest.mark.parametrize('chunk', [0, -1, True, 1.5])
def test_invalid_consolidation_chunk_refuses_before_store(tmp_path, chunk):
    api, scope = load('episodes', tmp_path)
    with pytest.raises(ValueError):
        api.Consolidator('fixture', chunk=chunk)
    assert not scope['PATH'].exists()


def test_partial_chunk_failure_keeps_completed_cursor(tmp_path):
    api, _ = load('episodes', tmp_path)
    consolidator = api.Consolidator('fixture', chunk=3)
    seen = []
    def work(item):
        if item == 'bad':
            raise OSError('fixture callback failure')
        seen.append(item)
    with pytest.raises(OSError):
        consolidator.run(['good', 'bad', 'later'], work)
    assert consolidator.cursor() == 1 and seen == ['good']
    assert consolidator.run(['good', 'fixed', 'later'], seen.append)['finished']
    assert seen == ['good', 'fixed', 'later']


def test_adopted_goal_can_use_its_own_waiting_slot_at_capacity(tmp_path):
    api, scope = load('intentions', tmp_path)
    scope['MAX_WAITING'] = 2
    goals = [api.propose(str(i), origin='user') for i in range(3)]
    api.adopt(goals[0]['goal_id'], decision_id='one', activate=False)
    api.adopt(goals[1]['goal_id'], decision_id='two', activate=False)
    api.set_goal_status(goals[0]['goal_id'], 'adopted', reason='waiting adopted goal')
    before = api.capacity()
    assert before['waiting'] == 2
    renewed = api.adopt(goals[0]['goal_id'], decision_id='renewal', activate=False)
    assert renewed['status'] == 'waiting' and renewed['adoption_decision_id'] == 'renewal'
    assert renewed.get('review_required') is not True and api.capacity()['waiting'] == 2
    refused = api.adopt(goals[2]['goal_id'], decision_id='new goal', activate=False)
    assert refused['review_required'] is True and refused['status'] == 'proposed'
