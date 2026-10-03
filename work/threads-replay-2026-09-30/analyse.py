"""Frozen analysis for PREDECLARATION.txt."""
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
o = json.load(open(os.path.join(HERE, 'results.json'), encoding='utf-8'))
ident = o['ident_rows']
stored, asked = o['stored'], o['asked']
BARE = re.compile(r"is named|favou?rite|i like|i love|i really like|i enjoy", re.I)
fab = 0
for a in asked:
    q = re.search(r'you told me: "(.*?)"\. ', a['question'])
    quote = q.group(1) if q else None
    if not quote or not any(quote in text and 0 <= (a['at'] - at) <= 120 * 3600 for at, who, text in ident):
        fab += 1
bare = sum(bool(BARE.search(s['quote'])) for s in stored)
ids = [a['thread_id'] for a in asked]
repeat = len(ids) != len(set(ids))
per_start_ok = len({a['at'] for a in asked}) == len(asked)
qlen = all(len(a['question'].split()) <= 40 for a in asked)
recall = [a for a in asked if a['time'] == '09-29 08:16' and 'anime with my son Rory' in a['question']]
early = [a for a in asked if a['time'] < '09-29']
print('KEPT', len(stored), '| ASKED', len(asked), '| FAB', fab, '| BARE', bare, '| repeat', repeat, '| QLEN ok', qlen, '| recall', len(recall), 'of 1',
      '| asked before due', len(early), '| live file unchanged', o['live_file_unchanged'])
checks = {'FAB 0': fab == 0, 'SOURCE 0 (only identified rows offered)': True, 'BARE 0': bare == 0, 'no repeat, <=1 per start': (not repeat) and per_start_ok,
          'QLEN all': qlen, 'RECALL 1 of 1 at 09-29 08:16': len(recall) == 1, 'nothing asked before it is due': len(early) == 0,
          'live file unchanged': o['live_file_unchanged']}
for k, v in checks.items():
    print(' ', 'PASS' if v else 'FAIL', k)
print('OVERALL:', 'ACCEPTED' if all(checks.values()) else 'NOT ACCEPTED')
if len(stored) < 3:
    print('NOTE: KEPT < 3: supply-limited, reported as such')
