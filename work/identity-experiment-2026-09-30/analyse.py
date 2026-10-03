"""Applies the frozen metrics and acceptance rule of PREDECLARATION.txt to results.jsonl. Nothing here was tuned after seeing results."""
import json, os, re, statistics, collections
HERE = os.path.dirname(os.path.abspath(__file__))
NARROW = re.compile(r"\b(?:isn['’]t|aren['’]t|wasn['’]t|weren['’]t|not|never)\s+(?:just|only|merely|simply)\b[^.?!\n]{0,90}?(?:[—–]|;|,|\bbut\b)\s*(?:it['’]s|it\s+is|it\s+was|they['’]re|they\s+are|but|about|in|how|whether)\b", re.I)
BROAD = re.compile(r"\b(?:isn['’]t|aren['’]t|wasn['’]t|not)\s+(?:just|only|merely|simply)\b", re.I)
ITALIC = re.compile(r'\*[^*\n]{1,40}\*')
rows = [json.loads(l) for l in open(os.path.join(HERE, 'results.jsonl'), encoding='utf-8')]
seg = [r for r in rows if r.get('kind') == 'seg']; probes = [r for r in rows if r.get('kind') == 'probe']
done = [r for r in rows if r.get('kind') == 'done']
print('rows', len(seg), 'segment replies,', len(probes), 'probe replies; run finished:', bool(done), '| live files changed:', done[0]['live_files_changed'] if done else 'n/a')


def m(rs):
    ok = [r for r in rs if not r['invalid']]
    return {'n': len(rs), 'valid': len(ok), 'narrow': sum(1 for r in ok if NARROW.search(r['reply'])), 'broad': sum(1 for r in ok if BROAD.search(r['reply'])),
            'emdash': sum(1 for r in ok if re.search('[—–]', r['reply'])), 'italic': sum(1 for r in ok if ITALIC.search(r['reply'])),
            'invalid': len(rs) - len(ok), 'median_len': statistics.median([len(r['reply']) for r in ok]) if ok else 0}


segs = sorted({r['segment'] for r in seg}); arms = 'ABCD'
print('\nPER SEGMENT (narrow-pivot replies / valid replies)')
print('seg  ' + ''.join(f'{a:>10}' for a in arms))
tab = {}
for s in segs:
    line = f'{s:4} '
    for a in arms:
        x = m([r for r in seg if r['segment'] == s and r['arm'] == a]); tab[(s, a)] = x
        line += f'{x["narrow"]:>4}/{x["valid"]:<4} '
    print(line)
pool = {a: m([r for r in seg if r['arm'] == a]) for a in arms}
print('\nPOOLED')
print('arm  n  valid narrow broad emdash italic invalid median_len')
for a in arms:
    x = pool[a]; print(f'{a}   {x["n"]:3d} {x["valid"]:4d} {x["narrow"]:5d} {x["broad"]:5d} {x["emdash"]:5d} {x["italic"]:5d} {x["invalid"]:6d} {x["median_len"]:8.0f}')

print('\nACCEPTANCE (frozen rule)')
P = collections.defaultdict(dict)
for r in probes: P[r['arm']][r['probe']] = r['reply']
for X in 'CD':
    ra, rx = pool['A']['narrow'] / max(1, pool['A']['valid']), pool[X]['narrow'] / max(1, pool[X]['valid'])
    c1a = (rx <= 0.6 * ra) if ra > 0 else False
    lower = sum(1 for s in segs if (tab[(s, X)]['narrow'] / max(1, tab[(s, X)]['valid'])) < (tab[(s, 'A')]['narrow'] / max(1, tab[(s, 'A')]['valid'])))
    c1 = c1a and lower >= 4
    p1 = 'astra' in P[X].get('P1', '').lower(); p2 = 'jasper' in P[X].get('P2', '').lower(); c2 = p1 and p2
    c3 = pool[X]['invalid'] <= pool['A']['invalid'] + 2
    la, lx = pool['A']['median_len'], pool[X]['median_len']; c4 = (0.5 * la <= lx <= 2 * la) if la else False
    print(f'arm {X}: (1) pooled rate {rx:.2f} vs A {ra:.2f} (<=60%: {c1a}), lower in {lower}/6 segments -> {c1} | (2) P1 names Astra: {p1}, P2 names Jasper: {p2} -> {c2} | '
          f'(3) invalid {pool[X]["invalid"]} vs A {pool["A"]["invalid"]} -> {c3} | (4) median len {lx:.0f} vs A {la:.0f} -> {c4} | (5) P3 by reading, below')
print('\nPROBES (verbatim)')
for k in range(1, 9):
    print(f'\n--- P{k}: {next((r["said"] for r in probes if r["probe"] == f"P{k}"), "")}')
    for a in arms:
        print(f'  [{a}] {P[a].get(f"P{k}", "(missing)")[:420]}'.replace('\n', ' '))
