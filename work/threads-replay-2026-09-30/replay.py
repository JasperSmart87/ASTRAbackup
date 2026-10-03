"""As-of replay of threads.py over her real conversations.jsonl (PREDECLARATION.txt). No model."""
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = r'C:\Astra\ASTRA-main'
os.environ['ASTRA_LOG_FILE'] = '0'
os.environ['PYTHONDONTWRITEBYTECODE'] = '1'
os.chdir(ROOT)
sys.path.insert(0, ROOT)
sys.dont_write_bytecode = True
import life_record
import people
import threads

TMP = tempfile.mkdtemp(prefix='threads_replay_')
threads._ROOT = TMP
CONV = os.path.join(ROOT, 'conversations.jsonl')
rows = [json.loads(line) for line in open(CONV, encoding='utf-8')]
before = os.stat(CONV).st_mtime_ns
out = {'stored': [], 'asked': [], 'offered': 0}
ident_rows = []
for r in rows:
    if r['sender'] != 'user':
        continue
    speaker, how, text, at = r.get('speaker'), r.get('how'), r.get('text', ''), r['at']
    ok = bool(speaker) and str(how or '').lower() not in ('could not tell', 'unknown', 'asked to stop', '') and people.kind_of(speaker) == 'person'
    if not ok:
        continue
    ident_rows.append((at, speaker, text))
    out['offered'] += 1
    for n in threads.note(speaker, how, text, at=at):
        if n.get('state') == 'open':
            out['stored'].append({'at': at, 'who': speaker, 'quote': n['quote'], 'kind': n['kind'], 'anchors': n['anchors'], 'id': n['id']})
    if life_record.wants_greeting(text, speaker):
        t = threads.pick(speaker, now=at)
        if t:
            q = threads.compose(t, at)
            threads.mark_asked(t['id'], now=at)
            out['asked'].append({'at': at, 'time': time.strftime('%m-%d %H:%M', time.localtime(at)), 'who': speaker, 'thread_id': t['id'], 'question': q})
out['live_file_unchanged'] = (os.stat(CONV).st_mtime_ns == before)
out['ident_rows'] = ident_rows
json.dump(out, open(os.path.join(HERE, 'results.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print('offered', out['offered'], 'stored', len(out['stored']), 'asked', len(out['asked']))
for a in out['asked']:
    print(' ', a['time'], a['question'])
for s in out['stored']:
    print(' stored', time.strftime('%m-%d %H:%M', time.localtime(s['at'])), s['kind'], s['anchors'], s['quote'])
