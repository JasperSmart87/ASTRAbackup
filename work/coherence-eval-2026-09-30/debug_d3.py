"""Debug: replay D3 arm B turns 1-2 and print what the model was actually shown at turn 2."""
import contextlib
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import time
from unittest.mock import patch

TMP = tempfile.mkdtemp(prefix='dbg_')
os.environ['ASTRA_LOG_FILE'] = '0'
os.environ['PYTHONDONTWRITEBYTECODE'] = '1'
os.environ['ASTRA_TIMING_PATH'] = os.path.join(TMP, 't.jsonl')
ROOT = r'C:\Astra\ASTRA-main'
os.chdir(ROOT)
sys.path.insert(0, ROOT)
import continuity_ledger, daily_tools, life_record, memory_agent, threads, turn_journal
continuity_ledger.bridge_ref = lambda *a, **k: None
for rel in ('astra_workspace/games/moves.jsonl', 'impulse.json', 'watch_events.jsonl', 'sleep_ledger.jsonl'):
    dst = os.path.join(TMP, rel.replace('/', os.sep))
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.copy2(os.path.join(ROOT, rel.replace('/', os.sep)), dst)
life_record._ROOT = TMP
threads._ROOT = TMP
turn_journal.PATH = type(turn_journal.PATH)(os.path.join(TMP, 'j.sqlite3'))
from openai import OpenAI
client = OpenAI(base_url='http://localhost:1234/v1', api_key='lm-studio', timeout=240)
captured = []


class Shim:
    def _go(self, system, user, history, mt, kind):
        captured.append({'kind': kind, 'system': system, 'user': user, 'history': history})
        msgs = [{'role': 'system', 'content': system}] + list(history or []) + [{'role': 'user', 'content': user}]
        out = client.chat.completions.create(model='mistralai/ministral-3-3b', temperature=0, max_tokens=mt, messages=msgs)
        return out.choices[0].message.content or ''

    def query(self, user_text, system='', temp=0, max_tokens=256, history=None, **k):
        return self._go(system, user_text, history, max(192, int(max_tokens or 192)), 'query')

    def query_tools(self, user_text, system='', tools=None, history=None, **k):
        return self._go(system, user_text, None, 400, 'query_tools'), []


shim = Shim()
for k, v in {'ASTRA_BARKS': '1', 'ASTRA_THREADS': '1', 'ASTRA_SAID_FIRST': '1', 'ASTRA_LIVED_RECORD': '1', 'ASTRA_SITUATED': '1'}.items():
    os.environ[k] = v


def turn(text):
    tid = turn_journal.record('Jasper', text, 'In progress.', [], completed=False)
    captured.clear()
    with patch('body_sense.read', return_value={'skeletal': {'available': False}, 'internal': {'available': False}}), \
         patch('watch_memory.conversation_evidence', return_value={'active': False}), \
         patch('person_memory.profile', side_effect=KeyError('x')):
        reply, receipts = memory_agent.run(shim, text, 'Jasper', how_known='seen', max_rounds=3,
                                           daily={'schema': daily_tools.SCHEMA, 'execute': lambda *a, **k: {}, 'selective_tools': True},
                                           conversation={'emit': lambda s: None})
    turn_journal.checkpoint(tid, receipts or [], reply, completed=True, speech_completion='done')
    return reply


r1 = turn('good morning Astra!')
print('T1:', r1[:160])
r2 = turn('wait really? how did you do it?')
print('T2:', r2[:200])
for i, c in enumerate(captured):
    s = c['system']
    print(f"\n--- call {i} kind={c['kind']} system chars={len(s)}")
    for key in ('record_behind_last_reply', 'said_first', '"lead"', 'recent_dialogue', 'ALREADY said', 'RECEIPTS', 'receipts in present', 'current_speaker', 'Jasper'):
        print(f"   {key!r}: {s.count(key)}")
    j = s.find('"recent_dialogue"')
    if j >= 0:
        print('   recent_dialogue excerpt:', s[j:j + 900].replace('\n', ' '))
    j = s.find('record_behind_last_reply')
    if j >= 0:
        print('   record_behind excerpt:', s[j:j + 500].replace('\n', ' '))
    print('   tail of system (directives):', s[-900:].replace('\n', ' | '))
