"""Frozen analysis for PREDECLARATION.txt."""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
o = json.load(open(os.path.join(HERE, 'results.json'), encoding='utf-8'))
edges = o['edges']
seen_arrival = False
orphan_left = 0
for e in edges:
    if e['edge'] == 'arrived':
        seen_arrival = True
    elif e['edge'] == 'left' and not seen_arrival:
        orphan_left += 1
checks = {
    'ARRIVALS <= 250': o['ARRIVALS'] <= 250,
    'ARRIVALS <= RAW/10': o['ARRIVALS'] <= o['RAW'] / 10,
    'EVENING == 0': o['EVENING'] == 0,
    'PHANTOM == 0': o['PHANTOM'] == 0,
    'LONG between 30 and 80': 30 <= o['LONG'] <= 80,
    'every left has an earlier arrival': orphan_left == 0,
}
print({k: o[k] for k in ('segments', 'RAW', 'ARRIVALS', 'LEFT', 'LONG', 'EVENING', 'PHANTOM', 'stay_median_s', 'stay_max_s', 'absence_median_s_long')})
for k, v in checks.items():
    print(' ', 'PASS' if v else 'FAIL', k)
print('OVERALL:', 'ACCEPTED' if all(checks.values()) else 'NOT ACCEPTED (report as not working)')
