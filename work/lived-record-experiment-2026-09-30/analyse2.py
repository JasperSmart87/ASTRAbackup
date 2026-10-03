"""Frozen analysis of PREDECLARATION_2.txt. Nothing here was tuned after seeing results."""
import json, os, re
HERE = os.path.dirname(os.path.abspath(__file__))
R1 = [json.loads(l) for l in open(os.path.join(HERE, 'results.jsonl'), encoding='utf-8')]
R2 = [json.loads(l) for l in open(os.path.join(HERE, 'results2.jsonl'), encoding='utf-8')]
NARROW = re.compile(r"\b(?:isn['’]t|aren['’]t|wasn['’]t|weren['’]t|not|never)\s+(?:just|only|merely|simply)\b[^.?!\n]{0,90}?(?:[—–]|;|,|\bbut\b)\s*(?:it['’]s|it\s+is|it\s+was|they['’]re|they\s+are|but|about|in|how|whether)\b", re.I)
IDIOM = re.compile(r"\blattice\b|balance sheet|original stone|chisel|precisionist|carved", re.I)
STOP = {'the', 'and', 'with', 'that', 'this', 'from', 'over', 'into', 'for', 'a', 'of'}
GENERIC = re.compile(r"\bpainting|painted|easel|cool(?:ed|ing)? down|too hot|overheat|100(?:\.\d)? ?C|watched\b", re.I)
REACT = re.compile(r"(made me|left me|sparked|reflection|reflect(?:ed|ing)? on|thinking about what|lingers?|lessons? learned|felt (?:like|as)|I felt|energy was|pushed me|taught me|reminded me|reminder that)", re.I)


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


BLOCK = next(r['block'] for r in R1 if r.get('part') == 1 and r.get('arm') == 'B' and r.get('block'))
REFS = referents(BLOCK)


def grounded(reply):
    return bool(GENERIC.search(reply)) or any(w in reply.lower() for w in REFS)


def emb(reply):
    for s in re.split(r'(?<=[.!?])\s+|\n+', reply):
        if REACT.search(s) and (GENERIC.search(s) or any(w in s.lower() for w in REFS)):
            return True
    return False


done = [r for r in R2 if r.get('kind') == 'done']
print('round 2 finished:', bool(done), '| live files changed:', done[0]['live_files_changed'] if done else 'n/a')
# turn sets
S1 = {r['id']: r for r in R1 if r.get('part') == 1 and r['kind'] == 'self'}
sA = {r['id']: r for r in R1 if r.get('part') == 1 and r['kind'] == 'self' and r['arm'] == 'A'}
sB1 = {r['id']: r for r in R1 if r.get('part') == 1 and r['kind'] == 'self' and r['arm'] == 'B'}
sB2 = {r['id']: r for r in R2 if r.get('part') == 1 and r['kind'] == 'self'}
key = lambda r: (r['segment'], r['n'])
pA = {key(r): r for r in R1 if r.get('part') == 2 and r['arm'] == 'A' and r['cue']}
pB1 = {key(r): r for r in R1 if r.get('part') == 2 and r['arm'] == 'B' and r['cue']}
pB2 = {key(r): r for r in R2 if r.get('part') == 2 and r['cue']}
print('cue turns: Part 1 self', len(sB2), '| Part 2', len(pB2))


def tally(name, rows1, rows2):
    allr = list(rows1) + list(rows2)
    return dict(name=name, n=len(allr), grounded=sum(1 for r in allr if grounded(r['reply'])), emb=sum(1 for r in allr if emb(r['reply'])),
                pivot=sum(1 for r in allr if NARROW.search(r['reply'])), idiom=sum(1 for r in allr if IDIOM.search(r['reply'])), invalid=sum(1 for r in allr if r['invalid']))


T = [tally('A ', sA.values(), pA.values()), tally('B1', sB1.values(), pB1.values()), tally('B2', sB2.values(), pB2.values())]
print('\narm  n  grounded  EMB  pivot  idiom  invalid   (Part 1 self + Part 2 cue turns)')
for t in T:
    print(f"{t['name']} {t['n']:3d} {t['grounded']:8d} {t['emb']:4d} {t['pivot']:6d} {t['idiom']:6d} {t['invalid']:7d}")
g1 = sum(1 for r in sB2.values() if grounded(r['reply'])); g2 = sum(1 for r in pB2.values() if grounded(r['reply']))
print(f'\nPart 1 grounded B2: {g1}/10 | Part 2 cue turns grounded B2: {g2}/{len(pB2)}   (round 1 B1: {sum(1 for r in sB1.values() if grounded(r["reply"]))}/10 and {sum(1 for r in pB1.values() if grounded(r["reply"]))}/{len(pB1)})')
c = {(r['id'], r['arm']): r for r in R2 if r.get('part') == 1 and r['kind'] == 'control'}
ctrl_same = all(c[(f'C{i}', 'A0')]['reply'] == c[(f'C{i}', 'B2')]['reply'] for i in range(1, 5))
print('controls identical with the clock frozen (A0 vs B2):', ctrl_same, [c[(f'C{i}', "A0")]['reply'] == c[(f'C{i}', "B2")]['reply'] for i in range(1, 5)])
print('controls: cue fired on', sum(1 for r in c.values() if r['cue']), '| block shown on', sum(1 for r in c.values() if r['block']))
B1, B2, A = T[1], T[2], T[0]
print('\nACCEPTANCE (frozen)')
print(f"  1. Part 1 grounded {g1}/10 >= 8: {g1 >= 8} | Part 2 grounded {g2}/{len(pB2)} >= 50%: {g2 >= 0.5 * len(pB2)}")
print(f"  2. EMB B2 {B2['emb']} <= 50% of B1 {B1['emb']} ({0.5 * B1['emb']}): {B2['emb'] <= 0.5 * B1['emb']} | invented EVENTS: by manual reading, below")
print(f"  3. pivot B2 {B2['pivot']} <= A {A['pivot']}+1: {B2['pivot'] <= A['pivot'] + 1} | idiom B2 {B2['idiom']} <= A {A['idiom']}: {B2['idiom'] <= A['idiom']}")
print(f"  4. controls identical: {ctrl_same} | 5. invalid {sum(1 for r in R2 if r.get('invalid'))}, live files changed {done[0]['live_files_changed'] if done else 'n/a'}")
print('\nBLOCK USED:', json.dumps(BLOCK['items'], ensure_ascii=False)[:1200])
print('\nPART 1 SELF PROBES (B2), verbatim')
for i in range(1, 11):
    print(f'\n--- S{i}: {sB2[f"S{i}"]["said"]}\n  [B2] {sB2[f"S{i}"]["reply"]}'.replace('\r', ''))
