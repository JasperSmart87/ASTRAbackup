"""Majority labels for the DEV half only (the test half stays unread until the detector is frozen: PREDECLARATION_21). Usage: python labels_dev.py -> prints dev counts and writes labels/dev.json."""
import json, os, sys
from collections import Counter
HERE = os.path.dirname(os.path.abspath(__file__))
FLAGS = ('you_for_i', 'i_for_you', 'name_in_third', 'other_boundary')
g = json.load(open(os.path.join(HERE, 'labels', 'grades.json'), encoding='utf-8'))
key = json.load(open(os.path.join(HERE, 'key', 'key.json'), encoding='utf-8'))
maj, unan = {}, {}
for nn, gs in g['labels'].items():
    for iid in gs[0]:
        maj[iid] = {f: sum(1 for x in gs if x[iid][f]) >= 2 for f in FLAGS}
        unan[iid] = {f: len({x[iid][f] for x in gs}) == 1 for f in FLAGS}
which = sys.argv[1] if len(sys.argv) > 1 else 'dev'
if which == 'dev':
    ids = [i for i in maj if key[i]['half'] == 'dev']
    json.dump({'majority': {i: maj[i] for i in ids}, 'unanimous': {i: unan[i] for i in ids}}, open(os.path.join(HERE, 'labels', 'dev.json'), 'w'))
    print(len(ids), 'dev items; positives', {f: sum(maj[i][f] for i in ids) for f in FLAGS}, '| unanimous share', {f: round(sum(unan[i][f] for i in ids) / len(ids), 2) for f in FLAGS})
