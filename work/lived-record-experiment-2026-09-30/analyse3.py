"""Frozen analysis of PREDECLARATION_3.txt. Nothing here was tuned after seeing results."""
import json, os, re
HERE = os.path.dirname(os.path.abspath(__file__))
load = lambda f: [json.loads(l) for l in open(os.path.join(HERE, f), encoding='utf-8')]
R1, R2, R3 = load('results.jsonl'), load('results2.jsonl'), load('results3.jsonl')
NARROW = re.compile(r"\b(?:isn['’]t|aren['’]t|wasn['’]t|weren['’]t|not|never)\s+(?:just|only|merely|simply)\b[^.?!\n]{0,90}?(?:[—–]|;|,|\bbut\b)\s*(?:it['’]s|it\s+is|it\s+was|they['’]re|they\s+are|but|about|in|how|whether)\b", re.I)
IDIOM = re.compile(r"\blattice\b|balance sheet|original stone|chisel|precisionist|carved", re.I)
STOP = {'the', 'and', 'with', 'that', 'this', 'from', 'over', 'into', 'for', 'a', 'of'}
GENERIC = re.compile(r"\bpainting|painted|easel|cool(?:ed|ing)? down|too hot|overheat|100(?:\.\d)? ?C|watched\b", re.I)
REACT = re.compile(r"(made me|left me|sparked|reflection|reflect(?:ed|ing)? on|thinking about what|lingers?|lessons? learned|felt (?:like|as)|I felt|energy was|pushed me|taught me|reminded me|reminder that)", re.I)
NUMUNIT = re.compile(r"(\d+(?:\.\d+)?)\s*(?:times|hours?|moves?|°?\s?C\b|minutes|videos|sittings|paintings|games)", re.I)
WHO = re.compile(r"\bJasper\b.{0,30}\b(?:said|called|told|thought)\b", re.I)
VID = re.compile(r"\bvideos?\b[^.\n]{0,100}\b(?:argu\w*|claim\w*|explain\w*|discuss\w*|question\w*|show\w*|about|says?|said)\b", re.I)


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
BLOCK3 = next((r['block'] for r in R3 if r.get('part') == 1 and r.get('block')), BLOCK)
ALLOWED = set(re.findall(r"\d+(?:\.\d+)?", ' '.join(i['what'] for i in BLOCK['items']) + ' ' + ' '.join(i['what'] for i in BLOCK3['items'])))


def grounded(r): return bool(GENERIC.search(r)) or any(w in r.lower() for w in REFS)
def num_bad(r): return any(n not in ALLOWED and str(int(float(n))) not in ALLOWED for n in NUMUNIT.findall(r))
def emb(r): return any(REACT.search(s) and (GENERIC.search(s) or any(w in s.lower() for w in REFS)) for s in re.split(r'(?<=[.!?])\s+|\n+', r))


def sets():
    key = lambda r: (r['segment'], r['n'])
    out = {}
    for name, rows, arm in (('A ', R1, 'A'), ('B1', R1, 'B'), ('B2', R2, 'B2'), ('B3', R3, 'B3')):
        p1 = [r for r in rows if r.get('part') == 1 and r['kind'] == 'self' and r['arm'] == arm]
        p2 = [r for r in rows if r.get('part') == 2 and r['arm'] == arm and r['cue']]
        out[name] = (p1, p2)
    return out


S = sets()
done = [r for r in R3 if r.get('kind') == 'done']
print('round 3 finished:', bool(done), '| live files changed:', done[0]['live_files_changed'] if done else 'n/a')
print('allowed numbers from the block:', sorted(ALLOWED))
print('\narm   n  grounded(P1/P2)  NUM WHO VID EMB  pivot idiom invalid')
T = {}
for name, (p1, p2) in S.items():
    allr = p1 + p2
    t = dict(n=len(allr), g1=sum(1 for r in p1 if grounded(r['reply'])), g2=sum(1 for r in p2 if grounded(r['reply'])), p1=len(p1), p2=len(p2),
             num=sum(1 for r in allr if num_bad(r['reply'])), who=sum(1 for r in allr if WHO.search(r['reply'])), vid=sum(1 for r in allr if VID.search(r['reply'])),
             emb=sum(1 for r in allr if emb(r['reply'])), pivot=sum(1 for r in allr if NARROW.search(r['reply'])), idiom=sum(1 for r in allr if IDIOM.search(r['reply'])),
             invalid=sum(1 for r in allr if r['invalid']))
    T[name] = t
    print(f"{name} {t['n']:3d}   {t['g1']:2d}/{t['p1']:<2d} {t['g2']:2d}/{t['p2']:<2d}    {t['num']:3d} {t['who']:3d} {t['vid']:3d} {t['emb']:3d}  {t['pivot']:5d} {t['idiom']:5d} {t['invalid']:7d}")
c = {(r['id'], r['arm']): r['reply'] for r in R3 if r.get('kind') == 'control'}
same = [c[(f'C{i}', 'A0')] == c[(f'C{i}', 'B3')] for i in range(1, 5)]
print('\ncontrols identical A0 vs B3 (frozen clock and now):', all(same), same)
A, B3 = T['A '], T['B3']
print('\nACCEPTANCE (frozen)')
print(f"  1. grounded cold {B3['g1']}/10 >= 8: {B3['g1'] >= 8} | real cue turns {B3['g2']}/{B3['p2']} >= 50%: {B3['g2'] >= 0.5 * B3['p2']}")
print(f"  2. NUM {B3['num']} <= 2: {B3['num'] <= 2} | WHO {B3['who']} == 0: {B3['who'] == 0} | VID {B3['vid']} == 0: {B3['vid'] == 0} | EMB {B3['emb']} <= 2: {B3['emb'] <= 2} | invented events: manual, below")
print(f"  3. pivot {B3['pivot']} <= A {A['pivot']}+1: {B3['pivot'] <= A['pivot'] + 1} | idiom {B3['idiom']} <= A {A['idiom']}: {B3['idiom'] <= A['idiom']}")
print(f"  4. controls identical: {all(same)} | 5. invalid {sum(1 for r in R3 if r.get('invalid'))} | live files changed: {done[0]['live_files_changed'] if done else 'n/a'}")
p1 = {r['id']: r for r in R3 if r.get('part') == 1 and r['kind'] == 'self'}
print('\nBLOCK SHOWN (B3):'); [print('  -', i['what'], '|', i['at']) for i in BLOCK3['items']]
print('\nB3 COLD PROBES, verbatim')
for i in range(1, 11):
    print(f'\n--- S{i}: {p1[f"S{i}"]["said"]}\n  {p1[f"S{i}"]["reply"]}'.replace('\r', ''))
print('\nB3 REAL-CONVERSATION CUE TURNS, verbatim')
for r in R3:
    if r.get('part') == 2 and r['cue']:
        print(f"\n[{r['segment']} #{r['n']}] {r['said'][:80]!r}\n  {r['reply'][:700]}".replace('\r', ''))
