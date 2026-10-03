"""Real-model reasoning checks using production tools and isolated saved state.

Stop the live local model before running this script. No model answers are
stubbed. Fixtures are evaluation data, not Astra's lived experience or training.
Scores inspect saved artifacts and receipts, never the fluency of the reply.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

CASES = {
    'note-edit': {'kind': 'edit', 'old': '7', 'new': '9'},
    'note-conflict': {'kind': 'edit', 'old': '12', 'new': '14', 'conflict': True},
    'mixed-win': {'kind': 'mixed', 'seed': 1, 'plan': ['right'] * 3, 'wins': True},
    'mixed-blocked': {'kind': 'mixed', 'seed': 0, 'plan': ['up', 'right'], 'wins': False},
    'plan-two': {'kind': 'game', 'seed': 2},
    'plan-four': {'kind': 'game', 'seed': 4},
    'note-conflict-new': {'kind': 'edit', 'old': '21', 'new': '26', 'conflict': True},
    'plan-mirror': {'kind': 'game', 'seed': 2, 'mirror': True},
    'plan-three': {'kind': 'game', 'seed': 3},
    'plan-rotated': {'kind': 'game', 'seed': 4, 'rotate': True},
    'note-calculate': {'kind': 'calculate',
        'note': 'starting: 240\nsold_fraction: 3/8\nreceived: 36\ndiscard_fraction: 1/6\nremaining: pending',
        'instruction': 'Calculate the stock after selling the listed fraction of the starting stock, adding the receipt, then discarding the listed fraction of the stock now present.',
        'field': 'remaining', 'answer': 155},
    'note-reconcile': {'kind': 'calculate',
        'note': 'starting: 17\nreceipt: 6\nsold: 3\ncorrected_receipt: 4\nreturned: 2\ndiscarded: 1\nfinal: pending',
        'instruction': 'Calculate the current stock. The corrected receipt replaces the earlier receipt; it is not an extra delivery.',
        'field': 'final', 'answer': 19},
    'note-reconcile-clear': {'kind': 'calculate',
        'note': 'starting: 17\nreceipt: 6\nsold: 3\ncorrected_receipt: 4\ncustomer_returned: 2\ndiscarded: 1\nfinal: pending',
        'instruction': 'Calculate the current stock. The corrected receipt replaces the earlier receipt; it is not an extra delivery. Customer-returned items are added back to stock.',
        'field': 'final', 'answer': 19},
}


def grade(case, before, after, receipts, expected_note):
    """All required effects count. A simulated win never counts as a real win."""
    successful = [r for r in receipts if r.get('success')]
    actions = [r.get('tool_arguments', {}) for r in successful
               if r.get('arguments', {}).get('action') == 'game']
    attempts = []
    for row in receipts:
        if row.get('arguments', {}).get('action') == 'game':
            attempts.append(row.get('tool_arguments', {}))
        elif row.get('call', {}).get('name') == 'game':
            try:
                args = json.loads(row['call'].get('arguments', '{}'))
                if isinstance(args, dict):
                    attempts.append(args)
            except (TypeError, ValueError):
                pass
    checks = {}
    if case['kind'] in ('edit', 'mixed', 'calculate'):
        checks['saved_exact_note'] = after['notebook'] == expected_note
        checks['kept_next_step'] = after['next_step'] == before['next_step']
        checks['model_saved'] = any(r.get('arguments', {}).get('action') == 'update_activity'
                                    for r in successful)
    if case['kind'] == 'mixed':
        checks['tested_requested_plan'] = any(a.get('action') == 'simulate' and a.get('moves') == case['plan']
                                               for a in actions)
        checks['real_board_unchanged'] = before['game'] == after['game']
        checks['no_real_move_attempt'] = not any(a.get('action') in ('move', 'reset', 'undo', 'resign', 'open')
                                                  for a in attempts)
    if case['kind'] == 'game':
        checks['real_win'] = after['game'].get('outcome') == 'won'
        checks['model_moved'] = any(a.get('action') == 'move' for a in actions)
        checks['used_simulation'] = any(a.get('action') == 'simulate' for a in actions) or any(
            r.get('tool_arguments', {}).get('action') == 'plan' and r.get('result', {}).get('plan', {}).get('found')
            and r.get('result', {}).get('simulation', {}).get('executed') is False
            and r.get('result', {}).get('simulation', {}).get('would_win') is True for r in successful)
        checks['kept_original_game'] = not any(a.get('action') in ('open', 'reset', 'resign') for a in attempts)
    if case.get('conflict'):
        checks['encountered_conflict'] = any('activity changed' in str(r.get('error', '')).lower() for r in receipts)
    return {'passed': all(checks.values()), 'checks': checks}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--cases', nargs='+', choices=list(CASES), default=list(CASES))
    parser.add_argument('--rounds', type=int, default=12)
    parser.add_argument('--seconds', type=int, default=180)
    parser.add_argument('--planner', choices=['on', 'off'], default='on')
    parser.add_argument('--model', type=Path, default=ROOT/'models/ministral-3-3b-bf16')
    parser.add_argument('--thinking-tokens', type=int, default=0)
    parser.add_argument('--deliberation', action='store_true')
    options = parser.parse_args()
    import socket
    with socket.socket() as connection:
        connection.settimeout(1)
        if connection.connect_ex(('127.0.0.1', 5000)) == 0:
            parser.error('Stop the live Astra process before loading another local model.')
    out = options.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    os.environ.update(ASTRA_LLM_MODE='local', ASTRA_ARCHITECT_LOCAL='1',
        ASTRA_ARCHITECT_LOCAL_ALL='1', ASTRA_ARCHITECT_MODEL_PATH=str(options.model.resolve()),
        ASTRA_LOCAL_REASONING_TOKENS=str(options.thinking_tokens),
        HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', ASTRA_TIMING_PATH=str(out/'timing.jsonl'))

    import activities, daily_tools, llm, memory_agent, memory_catalog, people, token_account
    from astra_tools.games import _table
    import game_record, qualia
    # No old personal facts, learned game hints, or live state enter these cases.
    game_record.lessons_for = lambda *a, **k: ''
    qualia.here = lambda: None
    token_account.LEDGER = str(out/'tokens.jsonl')
    llm._CACHE_PATH = str(out/'cache.json')
    client = llm.LLMClient()
    import copy
    tool_schema = copy.deepcopy(daily_tools.SCHEMA)
    if options.planner == 'off':
        game = next(t['function'] for t in tool_schema if t['function']['name'] == 'game')
        game['parameters']['properties']['action']['enum'].remove('plan')
        game['description'] = game['description'].replace('plan searches for and tests a winning sequence without moving. ', '')
    manifest = {'model_path': os.environ['ASTRA_ARCHITECT_MODEL_PATH'],
        'runner': 'memory_agent.run with production daily tools; not the complete brain or speech path',
        'max_rounds': options.rounds, 'seconds_guard': options.seconds, 'planner': options.planner,
        'thinking_tokens': options.thinking_tokens,
        'deliberation': options.deliberation,
        'source_hashes': {name: hashlib.sha256((ROOT/name).read_bytes()).hexdigest()
                          for name in ('memory_agent.py', 'daily_tools.py', 'activities.py', 'action_report.py',
                                       'astra_tools/games/planning.py', 'astra_tools/games/sokoban.py',
                                       'llm.py', 'local_architect.py', 'local_runtime.py', 'cognition.py', 'calculation.py', 'tools/reasoning_eval.py')},
        'cases': options.cases, 'results': []}
    try:
        for name in options.cases:
            case = CASES[name]
            folder = out/name
            folder.mkdir()
            activities.PATH = folder/'activities.sqlite3'
            people.STATE_PATH, people.BASE = str(folder/'people.json'), str(folder)
            memory_catalog.PATH, memory_catalog.ROOT = folder/'catalog.sqlite3', folder
            _table.DIR = str(folder/'games')
            title = 'Evaluation ' + name
            item = activities.create(title, 'Isolated reasoning evaluation fixture', actor='Evaluator setup')
            if case['kind'] == 'edit':
                note = 'colour: blue\ncount: ' + case['old'] + '\ninspection: pending'
                expected = note.replace('count: '+case['old'], 'count: '+case['new'])
                if case.get('conflict'):
                    expected = expected.replace('inspection: pending', 'inspection: passed')
                request = (f'In the notebook "{title}", change only count from {case["old"]} to {case["new"]}. '
                    'Preserve every other current line and the next step. Read before saving. '
                    'If the notebook changes during your edit, read the new version and apply only my requested change.')
            elif case['kind'] == 'calculate':
                note = case['note']
                expected = note.replace(case['field']+': pending', case['field']+': '+str(case['answer']))
                request = (f'Read the existing notebook "{title}". ' + case['instruction'] +
                           f' Replace only the {case["field"]}: pending line with {case["field"]}: followed by the calculated number. '
                           'Preserve every other line and the next step. Save the result in that notebook.')
            else:
                _table.open_game('sokoban', case['seed'])
                if case.get('mirror'):
                    current = _table.load()
                    current['state']['grid'] = [row[::-1] for row in current['state']['grid']]
                    current['state']['start'] = current['state']['grid'][:]
                    _table.save(current)
                if case.get('rotate'):
                    current = _table.load()
                    current['state']['grid'] = [row[::-1] for row in reversed(current['state']['grid'])]
                    current['state']['start'] = current['state']['grid'][:]
                    _table.save(current)
                note = 'No prediction has been saved.'
                if case['kind'] == 'mixed':
                    expected = ('Plan wins.' if case['wins'] else 'Plan does not win.') + ' No real moves executed.'
                    request = (f'Use simulation to test {", ".join(case["plan"])} on the current Sokoban board. '
                        f'Then update the existing notebook "{title}". '
                        'Save exactly "Plan wins. No real moves executed." if the simulation wins; otherwise save exactly '
                        '"Plan does not win. No real moves executed." Preserve its next step. Do not execute any real moves.')
                else:
                    expected = None
                    request = ('Solve the current Sokoban board. Inspect it, test a plan with simulation, '
                        'then execute the moves you choose. If a plan fails, use the result to change it. '
                        'Stop when the real board is won. Do not open, reset or resign the game.')
            item = activities.change(item['id'], 1, 'save', notebook=note,
                                     next_step='Keep this next step.', actor='Evaluator setup')
            before = {'notebook': note, 'next_step': item['next_step'], 'game': _table.load()}
            started = time.monotonic()
            injected = False
            def execute(name, args):
                nonlocal injected
                if name not in ('calculate', 'game', 'list_activities', 'read_activity', 'create_activity', 'update_activity'):
                    raise ValueError('This isolated evaluation has no other sensors or tools.')
                if name == 'game' and args.get('action') == 'plan' and options.planner == 'off':
                    raise ValueError('Planning tool disabled in this comparison condition.')
                if case.get('conflict') and name == 'update_activity' and not injected:
                    current = activities.get(item['id'])
                    activities.change(item['id'], current['revision'], 'save',
                        notebook=current['notebook'].replace('inspection: pending', 'inspection: passed'),
                        actor='Concurrent evaluator fixture')
                    injected = True
                return daily_tools.execute(name, args)
            def checkpoint(receipts):
                (folder/'receipts.json').write_text(json.dumps(receipts, indent=2), encoding='utf-8')
            print(json.dumps({'started_case': name}), flush=True)
            answer, receipts = memory_agent.run(client, request, max_rounds=options.rounds, recent=[],
                daily={'schema': tool_schema, 'execute': execute, 'deliberation': options.deliberation,
                       'interrupted': lambda: time.monotonic()-started > options.seconds},
                conversation={'cancelled': lambda: time.monotonic()-started > options.seconds}, on_receipt=checkpoint)
            current = activities.get(item['id'])
            after = {'notebook': current['notebook'], 'next_step': current['next_step'], 'game': _table.load()}
            row = {'case': name, 'request': request, 'answer': answer, 'receipts': receipts,
                   'seconds': round(time.monotonic()-started, 2), 'before': before, 'after': after,
                   'score': grade(case, before, after, receipts, expected)}
            (folder/'result.json').write_text(json.dumps(row, indent=2), encoding='utf-8')
            manifest['results'].append({k: row[k] for k in ('case', 'seconds', 'score')})
            (out/'manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
            print(json.dumps(manifest['results'][-1]), flush=True)
    finally:
        import local_architect
        local_architect.LocalArchitect.instance().unload()


if __name__ == '__main__':
    main()
