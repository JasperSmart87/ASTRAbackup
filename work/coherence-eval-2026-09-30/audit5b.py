"""Removal audit, version 2 (written AFTER the run, stated as such in RESULT_SUMMARY_5.txt). The audit printed by analyse5.py (frozen) compared every raw generation of a turn with the
delivered reply, but a turn can have several generations of which only the last (or a continuation) is delivered (a repaired or regenerated reply), and it did not strip markdown
emphasis, so most of what it printed was a discarded generation or a bold marker, not a removal. This version looks only at generations that were delivered (at least 60% of their
sentences are in the delivered reply) and ignores emphasis markers. It changes no gate: every gate and metric is analyse5.py's, unchanged.
Usage: python audit5b.py [results file]"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
rows = [json.loads(l) for l in open(os.path.join(HERE, sys.argv[1] if len(sys.argv) > 1 else 'results_offers_8b.jsonl'), encoding='utf-8')]
norm = lambda s: s.replace('’', "'").replace('‘', "'")


def flat(s):
    s = norm(s).replace('*', '').replace('`', '').replace('—', ', ').replace('–', ', ').replace(' ,', ',')
    return re.sub(r'\s+', ' ', s).strip().lower().replace(',', '')


def sentences(text):
    return [s.strip() for s in re.split(r'(?<=[.!?])\s+', norm(text).strip()) if s.strip()]


total = 0
for r in rows:
    if r.get('arm') not in ('P', 'Q', 'R') or not r.get('raw_outputs'):
        continue
    delivered = flat(r['reply'])
    for i, raw in enumerate(r['raw_outputs']):
        raw = re.sub(r'(?m)^\s*(?:MORE|DONE)\b\.?\s*$', '', raw)
        raw = re.sub(r'^\s*(?:MORE|DONE)\b[:.\-\s]*', '', raw).strip()
        sents = [s for s in sentences(raw) if flat(s)]
        if not sents:
            continue
        present = [flat(s) in delivered for s in sents]
        if sum(present) < 0.6 * len(sents):
            continue                                              # a discarded generation
        for s, ok in zip(sents, present):
            if not ok:
                total += 1
                print(f"{r['arm']} {r['dialogue']}.T{r['turn']} (raw {i + 1} of {len(r['raw_outputs'])})  REMOVED: {s}")
print(f'total removed sentences from delivered generations: {total}')
