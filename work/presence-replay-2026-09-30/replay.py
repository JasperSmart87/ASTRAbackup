"""Replay presence_episodes over her real camera log (PREDECLARATION.txt). No model; read-only over logs/."""
import json
import os
import re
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
import presence_episodes as pe

TMP = tempfile.mkdtemp(prefix='presence_replay_')
LINE = re.compile(r'^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) ')
FACES = re.compile(r'\[FACES\] camera presence: (.*)$')
BOOT = 'Glass Mind mounted at'


def ts(s):
    return time.mktime(time.strptime(s, '%Y-%m-%d %H:%M:%S'))


def names_of(text):
    text = text.strip()
    if text.startswith('no face'):
        return []
    return [n.strip().strip("'\"") for n in text.strip('[]').split(',') if n.strip()]


events = []            # (t, kind, names) kind: 'boot' | 'face' | 'line'
for name in ('astra.log.1', 'astra.log'):
    for line in open(os.path.join(ROOT, 'logs', name), encoding='utf-8', errors='replace'):
        m = LINE.match(line)
        if not m:
            continue
        t = ts(m.group(1))
        if BOOT in line:
            events.append((t, 'boot', None))
        f = FACES.search(line)
        if f:
            events.append((t, 'face', names_of(f.group(1))))
        else:
            events.append((t, 'line', None))
events.sort(key=lambda e: e[0])

segments = []          # [(boot_t, end_t, [(t, names)])]
cur = None
prev_t = None
SILENCE = 600.0        # a silence this long between ANY two log lines means she was not running (addendum 3)
for t, kind, names in events:
    if cur is not None and prev_t is not None and t - prev_t > SILENCE:
        segments.append(cur)
        cur = None
    if kind == 'boot' or cur is None:
        if cur:
            segments.append(cur)
        cur = {'boot': t, 'end': t, 'changes': [], 'at_boot': kind == 'boot'}
    if kind != 'boot':
        cur['end'] = max(cur['end'], t)
        if kind == 'face':
            cur['changes'].append((t, names))
    prev_t = t
if cur:
    segments.append(cur)

raw = 0
prev_j = False
for t, kind, names in events:
    if kind == 'face':
        j = 'Jasper' in names
        if j and not prev_j:
            raw += 1
        prev_j = j
    elif kind == 'boot':
        prev_j = False

edges = []
boots = [s['boot'] for s in segments if s.get('at_boot')]
for s in segments:
    d = pe.Presence(root=TMP)
    state, i = [], 0
    t = s['boot'] + 30
    ch = s['changes']
    while t <= s['end']:
        while i < len(ch) and ch[i][0] <= t:
            state = ch[i][1]
            i += 1
        for e in d.observe(list(state), now=t, lit=True, looking=False):
            e = dict(e)
            e['segment_boot'] = s['boot']
            edges.append(e)
        t += 3.0

arrived = [e for e in edges if e['edge'] == 'arrived']
left = [e for e in edges if e['edge'] == 'left']
ev0, ev1 = ts('2026-09-29 21:49:00'), ts('2026-09-29 22:58:00')
evening = [e for e in edges if ev0 <= e['at'] <= ev1]
phantom = [e for e in arrived if any(0 <= e['at'] - b <= 90 for b in boots)]
long_arr = [e for e in arrived if e.get('absence_s') is not None and e['absence_s'] >= 1800]
stays = sorted(e['stay_s'] for e in left)
out = {'segments': len(segments), 'RAW': raw, 'ARRIVALS': len(arrived), 'LEFT': len(left), 'LONG': len(long_arr), 'EVENING': len(evening), 'PHANTOM': len(phantom),
       'stay_median_s': stays[len(stays) // 2] if stays else None, 'stay_max_s': stays[-1] if stays else None,
       'absence_median_s_long': sorted(e['absence_s'] for e in long_arr)[len(long_arr) // 2] if long_arr else None,
       'arrivals_by_day': {}, 'edges': [{k: (round(v, 1) if isinstance(v, float) else v) for k, v in e.items()} for e in edges]}
for e in arrived:
    out['arrivals_by_day'][time.strftime('%m-%d', time.localtime(e['at']))] = out['arrivals_by_day'].get(time.strftime('%m-%d', time.localtime(e['at'])), 0) + 1
json.dump(out, open(os.path.join(HERE, 'results.json'), 'w', encoding='utf-8'), indent=1)
print({k: v for k, v in out.items() if k not in ('edges', 'arrivals_by_day')})
print('arrivals by day:', out['arrivals_by_day'])
