import copy
import pytest
from astra_tools.games import planning, sokoban


@pytest.mark.parametrize('seed', range(5))
@pytest.mark.parametrize('mirror', [False, True])
def test_plan_is_read_only_and_each_returned_move_reaches_real_win(seed, mirror):
    state = sokoban.new(seed)
    if mirror:
        state['grid'] = [row[::-1] for row in state['grid']]
        state['start'] = state['grid'][:]
    current = {'game': 'sokoban', 'state': state, 'moves': [], 'outcome': None}
    before = copy.deepcopy(current)
    result = planning.find_plan(current)
    assert current == before
    assert result['found'], result
    assert result['simulation']['executed'] is False
    outcome = None
    for direction in result['moves']:
        state, _, outcome = sokoban.act(state, ['move', direction])
    assert outcome == 'won'


def test_budget_exhaustion_does_not_claim_unsolvable():
    current = {'game': 'sokoban', 'state': sokoban.new(2), 'moves': [], 'outcome': None}
    assert planning.find_plan(current, max_nodes=0)['reason'] == 'search_limit'
    assert planning.find_plan(current, seconds=0)['reason'] == 'search_limit'
    assert planning.find_plan(current, max_depth=1)['reason'] == 'depth_limit'
    assert planning.find_plan(current, cancelled=lambda: True)['reason'] == 'interrupted'


def test_remaining_move_budget_is_respected():
    current = {'game': 'sokoban', 'state': sokoban.new(2), 'moves': ['right'] * 39, 'outcome': None}
    assert not planning.find_plan(current)['found']


def test_blocked_sequence_never_counts_as_completed_or_executed():
    current = {'game': 'sokoban', 'state': sokoban.new(0), 'moves': [], 'outcome': None}
    result = planning.simulate(current, ['up', 'right'])
    assert not result['steps'][0]['legal']
    assert not result['would_win']
    assert result['executed'] is False
