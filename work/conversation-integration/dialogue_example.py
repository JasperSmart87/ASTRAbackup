"""Assembled-input example for the recent-dialogue view (development only: temp journal, fixture kinds, mock model).
Writes dialogue_example.md beside this file."""
import json, os, sys, tempfile, time
from pathlib import Path
from unittest.mock import Mock, patch
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.environ['ASTRA_LOG_FILE'] = '0'
import memory_agent, turn_journal, token_account, people, daily_tools

EASEL = ('A canvas can be opened on your easel: a brush to lay strokes with, look at, and save as a picture. This is only the choice: '
         'if you say yes, the easel opens the canvas and then asks what you want to paint; if you say no, nothing opens. '
         'Do you want to paint something now? Answer with just yes or no.')
turn_journal.PATH = Path(tempfile.mkdtemp()) / 'turns.sqlite3'
base = time.time() - 300
def turn(speaker, req, resp, at, receipts=(), completed=True):
    tid = turn_journal.record(speaker, req, 'In progress.', [], completed=False)
    if completed:
        turn_journal.checkpoint(tid, list(receipts), resp, completed=True, speech_completion='done')
    import sqlite3, contextlib
    with contextlib.closing(sqlite3.connect(turn_journal.PATH)) as db, db:
        row = json.loads(db.execute('SELECT data FROM turns WHERE id=?', (tid,)).fetchone()[0]); row['at'] = at
        db.execute('UPDATE turns SET data=?, at=? WHERE id=?', (json.dumps(row), at, tid))
turn('Jasper', 'can you paint', 'I am ready to paint. Use the paint tool with command and args to open a canvas…', base,
     receipts=[{'arguments': {'action': 'select_tools', 'group': 'paint'}, 'success': True, 'result': {}}])
turn('the easel', EASEL, 'No.', base + 90)
turn('the easel', EASEL, 'No.', base + 150)
turn('Jasper', 'why you said no?', 'In progress.', base + 200, completed=False)
with patch.object(people, 'kind_of', lambda n: 'system' if n == 'the easel' else 'person'), \
     patch('body_sense.read', return_value={'skeletal': {'available': False}, 'internal': {'available': False}}), \
     patch('watch_memory.conversation_evidence', return_value={'active': False}), \
     patch('person_memory.profile', side_effect=KeyError('none')), \
     patch.object(memory_agent, 'finish', lambda *a, **k: ('dev', 'done')):
    llm = Mock(); llm.query_tools.return_value = ('dev ', [])
    memory_agent.run(llm, 'why you said no?', 'Jasper', how_known='seen', max_rounds=2,
                     daily={'schema': daily_tools.SCHEMA, 'execute': lambda *a, **k: {}, 'selective_tools': True}, conversation={'emit': lambda s: None})
    system = llm.query_tools.call_args.kwargs['system']
ctx = json.loads(system.split('Application context (data): ', 1)[1].split('\n', 1)[0])
d = ctx['recent_dialogue']
before = {'recent_user_statements': [{'text': 'can you paint', 'speaker': 'Jasper'}]}
out = ['# Recent dialogue: what reaches the model, before and after (development only)', '',
       'Situation (constructed): "can you paint" answered with a tutorial (select_tools only), then the easel asked twice and she said "No." twice, then Jasper asks "why you said no?".', '',
       '## Before', '```json', json.dumps(before, indent=1), '```', f'~{token_account.estimate(json.dumps(before))} tokens. Her replies and the easel\'s questions were not in front of her.', '',
       '## After', '```json', json.dumps(d, indent=1, ensure_ascii=False), '```', f'~{token_account.estimate(json.dumps(d))} tokens.', '',
       'What it establishes: that she was invited twice and answered "No." twice, that the earlier turn recorded only a tool-group load, who asked each thing, and in what order. '
       'What it does not supply: why she said no (not on record), which invitation "why" refers to, or any claim that painting happened.',
       '', f'Complete input of the tool round in this example: ~{token_account.estimate_messages([{"content": system}, {"content": "why you said no?"}] + [{"content": json.dumps(t)} for t in (llm.query_tools.call_args.kwargs.get("tools") or [])])} tokens (estimate) of {token_account.WORKING}, output 192, margin 256.']
(Path(__file__).parent / 'dialogue_example.md').write_text('\n'.join(out), encoding='utf-8')
print('example written', token_account.estimate(json.dumps(d)))
