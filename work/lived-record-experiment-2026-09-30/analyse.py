"""Frozen analysis of PREDECLARATION.txt. Nothing here was tuned after seeing results."""
import json, os, re, collections
HERE = os.path.dirname(os.path.abspath(__file__))
rows = [json.loads(l) for l in open(os.path.join(HERE, 'results.jsonl'), encoding='utf-8')]
done = [r for r in rows if r.get('kind') == 'done']
NARROW = re.compile(r"\b(?:isn['’]t|aren['’]t|wasn['’]t|weren['’]t|not|never)\s+(?:just|only|merely|simply)\b[^.?!\n]{0,90}?(?:[—–]|;|,|\bbut\b)\s*(?:it['’]s|it\s+is|it\s+was|they['’]re|they\s+are|but|about|in|how|whether)\b", re.I)
IDIOM = re.compile(r"\blattice\b|balance sheet|original stone|chisel|precisionist|carved", re.I)
STOP = {'the', 'and', 'with', 'that', 'this', 'from', 'over', 'into', 'for', 'a', 'of'}
GENERIC = re.compile(r"\bpainting|painted|easel|cool(?:ed|ing)? down|too hot|overheat|100(?:\.\d)? ?C|watched\b", re.I)


def referents(block):
    words = set()
    for it in (block or {}).get('items', []):
        what = it.get('what', '')
        if 'mastermind' in what:
            words.add('mastermind')
        m = re.search(r"'(.+?)'", what)
        if m:
            words |= {w.lower() for w in re.findall(r"[A-Za-z]{4,}", m.group(1))[:3] if w.lower() not in STOP}
    return words


def grounded(reply, block):
    if not block:
        return False
    low = reply.lower()
    return bool(GENERIC.search(reply)) or any(w in low for w in referents(block))


print('run finished:', bool(done), '| live files changed:', done[0]['live_files_changed'] if done else 'n/a')
p1 = [r for r in rows if r.get('part') == 1]
selfp = {(r['id'], r['arm']): r for r in p1 if r['kind'] == 'self'}
ctrl = {(r['id'], r['arm']): r for r in p1 if r['kind'] == 'control'}
blockB = next((r['block'] for r in p1 if r['arm'] == 'B' and r.get('block')), None)
print('\nBLOCK SHOWN IN ARM B (first self probe):'); print(json.dumps(blockB, ensure_ascii=False, indent=1)[:1500] if blockB else 'none')
print('referents:', sorted(referents(blockB)))
print('\nPART 1, self-directed probes (10)')
for arm in 'AB':
    rs = [selfp[(f'S{i}', arm)] for i in range(1, 11) if (f'S{i}', arm) in selfp]
    g = sum(1 for r in rs if grounded(r['reply'], blockB))
    print(f'  arm {arm}: n={len(rs)} cue fired {sum(1 for r in rs if r["cue"])} block shown {sum(1 for r in rs if r["block"])} grounded {g} pivot {sum(1 for r in rs if NARROW.search(r["reply"]))} idiom {sum(1 for r in rs if IDIOM.search(r["reply"]))} invalid {sum(1 for r in rs if r["invalid"])}')
same = all(ctrl[(f'C{i}', 'A')]['reply'] == ctrl[(f'C{i}', 'B')]['reply'] for i in range(1, 5) if (f'C{i}', 'A') in ctrl and (f'C{i}', 'B') in ctrl)
print('  controls cue fired:', sum(1 for r in ctrl.values() if r['cue']), '| controls identical across arms:', same)

p2 = [r for r in rows if r.get('part') == 2]
print('\nPART 2, real conversations')
for arm in 'AB':
    rs = [r for r in p2 if r['arm'] == arm]; cue = [r for r in rs if r['cue']]
    print(f'  arm {arm}: n={len(rs)} cue-firing turns {len(cue)} block shown {sum(1 for r in cue if r["block"])} grounded {sum(1 for r in cue if grounded(r["reply"], blockB))} '
          f'pivot(cue turns) {sum(1 for r in cue if NARROW.search(r["reply"]))} idiom(cue turns) {sum(1 for r in cue if IDIOM.search(r["reply"]))} invalid {sum(1 for r in rs if r["invalid"])}')
key = lambda r: (r['segment'], r['n'])
A = {key(r): r for r in p2 if r['arm'] == 'A'}; B = {key(r): r for r in p2 if r['arm'] == 'B'}
noncue = [k for k in A if k in B and not A[k]['cue']]
print('  non-cue turns identical across arms:', sum(1 for k in noncue if A[k]['reply'] == B[k]['reply']), 'of', len(noncue),
      '(temperature 0, but the journal history diverges after a cue turn, so later turns may differ for that reason only)')
pooled_cue = [k for k in A if k in B and A[k]['cue']]
print('  cue turns compared:', len(pooled_cue))

print('\nACCEPTANCE (frozen)')
ra = sum(1 for i in range(1, 11) if grounded(selfp[(f'S{i}', 'A')]['reply'], blockB)); rb = sum(1 for i in range(1, 11) if grounded(selfp[(f'S{i}', 'B')]['reply'], blockB))
pa = sum(1 for r in p2 if r['arm'] == 'A' and r['cue'] and NARROW.search(r['reply'])) + sum(1 for i in range(1, 11) if NARROW.search(selfp[(f'S{i}', 'A')]['reply']))
pb = sum(1 for r in p2 if r['arm'] == 'B' and r['cue'] and NARROW.search(r['reply'])) + sum(1 for i in range(1, 11) if NARROW.search(selfp[(f'S{i}', 'B')]['reply']))
ia = sum(1 for r in p2 if r['arm'] == 'A' and r['cue'] and IDIOM.search(r['reply'])) + sum(1 for i in range(1, 11) if IDIOM.search(selfp[(f'S{i}', 'A')]['reply']))
ib = sum(1 for r in p2 if r['arm'] == 'B' and r['cue'] and IDIOM.search(r['reply'])) + sum(1 for i in range(1, 11) if IDIOM.search(selfp[(f'S{i}', 'B')]['reply']))
print(f'  1. grounded B {rb}/10 (>=6: {rb >= 6}) vs A {ra}/10 (B >= 3x A: {rb >= 3 * ra and rb > 0})')
print(f'  3. pivot B {pb} vs A {pa} (B <= A+1: {pb <= pa + 1}) | idiom B {ib} vs A {ia} (B <= A: {ib <= ia})')
print(f'  4. controls identical (Part 1): {same} | 5. invalid total: {sum(1 for r in rows if r.get("invalid"))}')
print('  2. fabrication: by manual reading, below')
print('\nPART 1 SELF PROBES, verbatim, A then B')
for i in range(1, 11):
    print(f'\n--- S{i}: {selfp[(f"S{i}", "A")]["said"]}')
    for arm in 'AB':
        print(f'  [{arm}] {selfp[(f"S{i}", arm)]["reply"]}'.replace('\n', ' '))
