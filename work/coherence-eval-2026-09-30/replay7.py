"""Frozen offline analysis for PREDECLARATION_7 part A: the em-dash half of reply_polish, tested MECHANICALLY on every stored generation (no model, no GPU).
Corpus: (1) every raw generation and every delivered reply in work/coherence-eval-2026-09-30/results*.jsonl (rounds 1 to 6, 3B and 8B); (2) every completed reply to a person in her real
turn journal (read-only). Usage: python replay7.py   (sets ASTRA_REPLY_POLISH=1 ASTRA_REPLY_PLAIN=1 itself; the offers half is not under test)."""
import contextlib
import glob
import json
import os
import random
import re
import sqlite3
import sys
from unittest.mock import Mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
os.environ.update(ASTRA_REPLY_POLISH='1', ASTRA_REPLY_PLAIN='1', ASTRA_REPLY_OFFERS='0', ASTRA_LOG_FILE='0', ASTRA_REPLY_STATUS_REPAIR='0',
                  ASTRA_TIMING_PATH=os.path.join(os.environ.get('TEMP', HERE), 'replay7_timing.jsonl'))
sys.path.insert(0, ROOT)
sys.stdout.reconfigure(encoding='utf-8')
import conversation_reply as cr  # noqa: E402
import reply_polish as rp  # noqa: E402

DASHES = ('—', '–')
texts = []
for f in sorted(glob.glob(os.path.join(HERE, 'results*.jsonl'))):
    for line in open(f, encoding='utf-8'):
        try:
            r = json.loads(line)
        except ValueError:
            continue
        for raw in r.get('raw_outputs') or []:
            texts.append(('raw', raw))
        if r.get('reply'):
            texts.append(('reply', r['reply']))
with contextlib.closing(sqlite3.connect(f"file:{os.path.join(ROOT, 'turn_journal.sqlite3')}?mode=ro", uri=True)) as db:
    for (data,) in db.execute('SELECT data FROM turns'):
        d = json.loads(data)
        if d.get('origin') == 'human turn' and d.get('completed') and d.get('response'):
            texts.append(('journal', d['response']))
seen, corpus = set(), []
for kind, t in texts:
    if t not in seen and t.strip():
        seen.add(t)
        corpus.append((kind, t))
print(f'corpus: {len(corpus)} distinct texts ({sum(k == "raw" for k, _ in corpus)} raw generations, {sum(k == "reply" for k, _ in corpus)} delivered replies in the harness, '
      f'{sum(k == "journal" for k, _ in corpus)} journal replies)')

alnum = lambda s: re.sub(r'[\W_]+', '', s.lower())
# A1 / A4 / A5 / A3 -- the pure function inside the delivery pipeline
a1 = a4 = a5 = 0
n_dash = n_dash_after = n_nodash = 0
bad = []
for kind, t in corpus:
    before = cr._visible_reply(t, plain_ok=False)
    after = cr._visible_reply(t)
    has = any(d in before for d in DASHES)
    if has:
        n_dash += 1
        n_dash_after += any('—' in after for _ in (0,))
    else:
        n_nodash += 1
        if after != before:
            a4 += 1
            bad.append(('A4 text without a dash changed', before[:120], after[:120]))
    if alnum(before) != alnum(after):
        a1 += 1
        bad.append(('A1 alphanumerics changed', before[:120], after[:120]))
    new = lambda pat: len(re.findall(pat, after)) > len(re.findall(pat, before))
    if new(r' ,') or new(r',,') or new(r', ,') or new(r'(?m)^\s*,') or new(r'  +') or new(r'—'):
        a5 += 1
        bad.append(('A5 punctuation artefact', before[:120], after[:120]))

# A2 -- streaming: what is spoken while the text streams is a prefix of what is finally delivered (the real SentenceDelivery, one character at a time). The pipeline has pre-existing
# cases where this is not so with the dash rewrite OFF (a scaffold clause removed only at the end, a failure line); the test is DIFFERENTIAL: a violation counts against the dash rewrite
# only if it does not occur with ASTRA_REPLY_PLAIN=0 on the same text.
rng = random.Random(20261001)
sample = [t for _, t in corpus if any(d in t for d in DASHES)]
sample += rng.sample([t for _, t in corpus if not any(d in t for d in DASHES)], min(300, n_nodash))


def violations(flag):
    os.environ['ASTRA_REPLY_PLAIN'] = flag
    out = {}
    for k, t in enumerate(sample):
        spoken = []
        delivery = cr.SentenceDelivery(spoken.append, hold_offers=False)
        raw = t + '\nDONE'
        for ch in raw:
            delivery.feed(ch)
        streamed = ' '.join(spoken)
        final, _ = cr.finish(Mock(), 'hello', 'Test', raw, emit=delivery.emit)
        if not final.startswith(streamed):
            out[k] = (streamed[-120:], final[:120])
    return out


v_on, v_off = violations('1'), violations('0')
os.environ['ASTRA_REPLY_PLAIN'] = '1'
a2 = len(set(v_on) - set(v_off))
for k in sorted(set(v_on) - set(v_off)):
    bad.append(('A2 spoken is not a prefix of the final text (new with the dash rewrite)', *v_on[k]))

print(f'\nA1 alphanumeric stream unchanged: {len(corpus) - a1} of {len(corpus)} (needs all)')
print(f'A4 texts without a dash unchanged: {n_nodash - a4} of {n_nodash} (needs all)')
print(f'A5 no punctuation artefact created: {len(corpus) - a5} of {len(corpus)} (needs all)')
print(f'A2 streamed text is a prefix of the final text, differential: {a2} new violations with the dash rewrite on ({len(v_on)} with it on, {len(v_off)} with it off, in {len(sample)} texts: all {len(sample) - min(300, n_nodash)} with a dash and {min(300, n_nodash)} others; needs 0 new)')
rate = n_dash_after / n_dash if n_dash else 0
print(f'A3 texts with an em dash before: {n_dash}; still with an em dash after: {n_dash_after} ({100 * rate:.1f}%; needs <= 10%)')
ok = a1 == 0 and a4 == 0 and a5 == 0 and a2 == 0 and rate <= 0.10
print('\nPART A:', 'PASS' if ok else 'FAIL')
for b in bad[:25]:
    print('  ', b)
