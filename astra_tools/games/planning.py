"""Bounded, read-only Sokoban search. Never executes a real game move."""
from collections import deque
import copy
import time

from . import sokoban


def simulate(current, moves):
    state = copy.deepcopy(current['state'])
    outcome = None
    steps = []
    for direction in moves:
        if direction not in ('up', 'down', 'left', 'right'):
            raise ValueError('Unknown simulated direction.')
        try:
            state, effect, outcome = sokoban.act(state, ['move', direction])
        except sokoban.Illegal as exc:
            steps.append({'direction': direction, 'effect': str(exc), 'legal': False})
            break
        steps.append({'direction': direction, 'effect': effect, 'legal': True})
        if outcome is None and len(current.get('moves', [])) + len(steps) >= sokoban.MAX_MOVES:
            outcome = 'lost'
        if outcome:
            break
    return {'moves': list(moves), 'steps': steps, 'board': state['grid'],
            'outcome': outcome, 'would_win': outcome == 'won', 'executed': False}


def find_plan(current, max_nodes=20000, max_depth=12, seconds=1.0, cancelled=None):
    if current.get('game') != 'sokoban' or current.get('outcome'):
        raise ValueError('Planning needs an unfinished Sokoban game.')
    started = time.monotonic()
    limit = min(max_depth, sokoban.MAX_MOVES - len(current.get('moves', [])))
    grid = current['state']['grid']
    queue = deque([(grid, [])])
    seen = {tuple(grid)}
    searched = 0
    depth_limited = False
    while queue:
        if cancelled and cancelled():
            return {'found': False, 'reason': 'interrupted', 'searched': searched}
        if searched >= max_nodes or time.monotonic()-started >= seconds:
            return {'found': False, 'reason': 'search_limit', 'searched': searched}
        board, moves = queue.popleft()
        searched += 1
        if sokoban._won(board):
            checked = simulate(current, moves)
            if not checked['would_win']:
                return {'found': False, 'reason': 'validation_failed', 'searched': searched}
            return {'found': True, 'moves': moves, 'simulation': checked,
                    'searched': searched, 'source': 'bounded rule-based search',
                    'executed': False}
        if len(moves) >= limit:
            depth_limited = True
            continue
        for direction in ('up', 'down', 'left', 'right'):
            effect, after = sokoban._try(board, direction)
            if after is None or 'never leave' in effect or tuple(after) in seen:
                continue
            seen.add(tuple(after))
            queue.append((after, moves+[direction]))
    return {'found': False, 'reason': 'depth_limit' if depth_limited else 'no_solution',
            'searched': searched}
