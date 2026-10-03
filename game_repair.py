"""One bounded self-repair surface, with independent simulation checks."""
import ast
import copy
import hashlib
import json
from pathlib import Path
import re
import time
import uuid
import subprocess
import sys
from atomic_io import replace_with_retry

TARGET = Path(__file__).parent/'astra_tools/games/sokoban.py'
EVIDENCE = Path(__file__).parent/'work/plan-continuation/self-repair'


def _function(source):
    node = next(n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name == 'consider')
    lines = source.splitlines(keepends=True)
    return node, ''.join(lines[node.lineno-1:node.end_lineno])


def _cases():
    from astra_tools.games import sokoban
    seen = set()
    cases = []
    queue = [sokoban.new(seed) for seed in range(len(sokoban.LEVELS))]
    while queue and len(cases) < 80:
        state = queue.pop(0)
        key = tuple(state['grid'])
        if key in seen:
            continue
        seen.add(key)
        cases.append(state)
        for direction in ('up', 'down', 'left', 'right'):
            _, after = sokoban._try(state['grid'], direction)
            if after is not None:
                queue.append(dict(state, grid=after))
    return cases


def evaluate(source):
    from astra_tools.games import sokoban
    node, function = _function(source)
    # The candidate may change only this pure description function. No imports,
    # global writes, dynamic execution, or unbounded loops belong in it.
    for part in ast.walk(node):
        if isinstance(part, (ast.Import, ast.ImportFrom, ast.Global, ast.Nonlocal, ast.While, ast.With)):
            raise ValueError('Candidate is not a pure game-description function.')
        if isinstance(part, ast.Call):
            allowed = (isinstance(part.func, ast.Name) and part.func.id in
                       ('_try', 'sum', 'len', 'str', 'sorted', 'enumerate', 'set', 'list', 'tuple')) or (
                       isinstance(part.func, ast.Attribute) and part.func.attr in ('append', 'extend', 'format', 'join', 'count', 'get'))
            if not allowed:
                raise ValueError('Candidate calls something outside the description contract.')
    namespace = dict(sokoban.__dict__)
    exec(compile(function, '<Astra candidate consider>', 'exec'), namespace)
    passed = 0
    cases = _cases()
    failures = []
    for index, state in enumerate(cases):
        before = copy.deepcopy(state)
        expected = set()
        for direction in ('up', 'down', 'left', 'right'):
            effect, after = sokoban._try(state['grid'], direction)
            if after is not None and 'never leave' not in effect:
                expected.add(direction)
        answer = namespace['consider'](state, [])
        offered = set(re.findall(r'PLAY:\s*move\s+(up|down|left|right)', answer))
        okay = offered == expected and state == before
        passed += int(okay)
        if not okay and len(failures) < 3:
            failures.append({'board': before['grid'], 'expected_moves': sorted(expected), 'offered_moves': sorted(offered)})
    return {'passed': passed, 'total': len(cases), 'score': passed/len(cases), 'examples': failures}


def tool(action='inspect', old_text='', new_text=''):
    source = TARGET.read_text(encoding='utf-8')
    before = evaluate(source)
    node, function = _function(source)
    if action == 'inspect':
        return {'target': str(TARGET), 'function': function, 'independent_checks': before,
                'contract': 'Every safe move must have a PLAY: move example. No unsafe move may have one. Do not change state or choose a move for Astra.'}
    if action != 'propose':
        raise ValueError('Choose inspect or propose.')
    if not old_text or function.count(old_text) != 1 or source.count(old_text) != 1:
        raise ValueError('old_text must occur exactly once within the inspected consider function.')
    if not isinstance(new_text, str) or len(new_text) > 4000:
        raise ValueError('Keep the candidate change within 4000 characters.')
    changed = source.replace(old_text, new_text, 1)
    compile(changed, str(TARGET), 'exec')
    original_tree, candidate_tree = ast.parse(source), ast.parse(changed)
    original_function = next(n for n in original_tree.body if isinstance(n, ast.FunctionDef) and n.name == 'consider')
    candidate_function = next(n for n in candidate_tree.body if isinstance(n, ast.FunctionDef) and n.name == 'consider')
    if candidate_function.decorator_list or ast.dump(original_function.args) != ast.dump(candidate_function.args):
        raise ValueError('The public function signature must stay unchanged.')
    original_tree.body.remove(original_function)
    candidate_tree.body.remove(candidate_function)
    if ast.dump(original_tree) != ast.dump(candidate_tree):
        raise ValueError('The candidate changed code outside consider.')
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    identity = str(uuid.uuid4())
    candidate_path = EVIDENCE/(identity+'.candidate.py')
    candidate_path.write_text(changed, encoding='utf-8')
    try:
        result = subprocess.run([sys.executable, str(Path(__file__).resolve()), '--evaluate', str(candidate_path)],
                                capture_output=True, text=True, timeout=10)
    except subprocess.TimeoutExpired as error:
        raise ValueError('Candidate evaluation exceeded ten seconds. No source was changed.') from error
    if result.returncode:
        raise ValueError('Candidate evaluation failed: ' + result.stderr[-1000:])
    after = json.loads(result.stdout)
    record = {'id': identity, 'at': time.time(), 'author': 'Astra model native tool call',
              'target': str(TARGET), 'old_text': old_text, 'new_text': new_text,
              'before': before, 'after': after, 'applied': False}
    (EVIDENCE/(identity+'.before.py')).write_text(source, encoding='utf-8')
    (EVIDENCE/(identity+'.candidate.py')).write_text(changed, encoding='utf-8')
    if after['score'] == 1 and after['score'] > before['score']:
        if TARGET.read_text(encoding='utf-8') != source:
            raise ValueError('Source changed during evaluation; candidate was not applied.')
        temporary = TARGET.with_suffix('.candidate.tmp')
        temporary.write_text(changed, encoding='utf-8')
        replace_with_retry(temporary, TARGET)
        import importlib
        from astra_tools.games import sokoban, _table
        with _table._LOCK:
            importlib.reload(sokoban)
        record['applied'] = True
        record['sha256'] = hashlib.sha256(TARGET.read_bytes()).hexdigest()
    (EVIDENCE/(identity+'.json')).write_text(json.dumps(record, indent=2), encoding='utf-8')
    return record


if __name__ == '__main__':
    if len(sys.argv) == 3 and sys.argv[1] == '--evaluate':
        print(json.dumps(evaluate(Path(sys.argv[2]).read_text(encoding='utf-8'))))
