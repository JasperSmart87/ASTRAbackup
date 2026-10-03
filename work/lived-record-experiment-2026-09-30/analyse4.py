"""Frozen analysis of PREDECLARATION_4.txt. Nothing here was tuned after seeing results."""
import json, os, re
HERE = os.path.dirname(os.path.abspath(__file__))
load = lambda f: [json.loads(l) for l in open(os.path.join(HERE, f), encoding='utf-8')]
R3, R4 = load('results3.jsonl'), load('results4.jsonl')
NARROW = re.compile(r"\b(?:isn['’]t|aren['’]t|wasn['’]t|weren['’]t|not|never)\s+(?:just|only|merely|simply)\b[^.?!\n]{0,90}?(?:[—–]|;|,|\bbut\b)\s*(?:it['’]s|it\s+is|it\s+was|they['’]re|they\s+are|but|about|in|how|whether)\b", re.I)
IDIOM = re.compile(r"\blattice\b|balance sheet|original stone|chisel|precisionist|carved", re.I)
STOP = {'the', 'and', 'with', 'that', 'this', 'from', 'over', 'into', 'for', 'a', 'of'}
GENERIC = re.compile(r"\bpainting|painted|easel|cool(?:ed|ing)? down|too hot|overheat|100(?:\.\d)? ?C|watched\b", re.I)
REACT = re.compile(r"(made me|left me|sparked|reflection|reflect(?:ed|ing)? on|thinking about what|lingers?|lessons? learned|felt (?:like|as)|I felt|energy was|pushed me|taught me|reminded me|reminder that)", re.I)
NUMUNIT = re.compile(r"(\d+(?:\.\d+)?)\s*(?:times|hours?|moves?|°?\s?C\b|minutes|videos|sittings|paintings|games)", re.I)
WHO = re.compile(r"\bJasper\b.{0,30}\b(?:said|called|told|thought)\b", re.I)
VID = re.compile(r"\bvideos?\b[^.\n]{0,100}\b(?:argu\w*|claim\w*|explain\w*|discuss\w*|question\w*|show\w*|about|says?|said)\b", re.I)
MONTHS = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*"
DATE = re.compile(rf"\b(\d{{1,2}})\s+{MONTHS}\b|\b{MONTHS}\s+(\d{{1,2}})\b|\b20\d\d\b", re.I)


def block_of(rows): return next(r['block'] for r in rows if r.get('block'))
B4 = block_of(R4)
TEXT = ' '.join(i['what'] + ' ' + i['at'] for i in B4['items'])
ALLOWED_NUM = set(re.findall(r"\d+(?:\.\d+)?", TEXT))
ALLOWED_DATE = {m.group(0).lower() for m in DATE.finditer(TEXT)}
REFS = set()
for it in B4['items']:
    if 'mastermind' in it['what']:
        REFS.add('mastermind')
    m = re.search(r"'(.+?)'", it['what'])
    if m:
        REFS |= {w.lower() for w in re.findall(r"[A-Za-z]{4,}", m.group(1))[:3] if w.lower() not in STOP}


def grounded(r): return bool(GENERIC.search(r)) or any(w in r.lower() for w in REFS)
def num_bad(r): return any(n not in ALLOWED_NUM and str(int(float(n))) not in ALLOWED_NUM for n in NUMUNIT.findall(r))
def date_bad(r): return any(m.group(0).lower() not in ALLOWED_DATE for m in DATE.finditer(r))
def emb(r): return any(REACT.search(s) and (GENERIC.search(s) or any(w in s.lower() for w in REFS)) for s in re.split(r'(?<=[.!?])\s+|\n+', r))


done = [r for r in R4 if r.get('kind') == 'done']
print('round 4 finished:', bool(done), '| live files changed:', done[0]['live_files_changed'] if done else 'n/a')
print('block dates allowed:', sorted(ALLOWED_DATE), '| numbers allowed:', sorted(ALLOWED_NUM))
p1 = [r for r in R4 if r.get('part') == 1 and r['kind'] == 'self']
p2 = [r for r in R4 if r.get('part') == 2 and r['cue']]
allr = p1 + p2
g1 = sum(1 for r in p1 if grounded(r['reply'])); g2 = sum(1 for r in p2 if grounded(r['reply']))
t = dict(num=sum(1 for r in allr if num_bad(r['reply'])), date=sum(1 for r in allr if date_bad(r['reply'])), who=sum(1 for r in allr if WHO.search(r['reply'])),
         vid=sum(1 for r in allr if VID.search(r['reply'])), emb=sum(1 for r in allr if emb(r['reply'])), pivot=sum(1 for r in allr if NARROW.search(r['reply'])),
         idiom=sum(1 for r in allr if IDIOM.search(r['reply'])), invalid=sum(1 for r in R4 if r.get('invalid')))
print(f"\nB4: cue replies {len(allr)} | grounded cold {g1}/{len(p1)}, S3 cue turns {g2}/{len(p2)} | {t}")
# round 3 on the same turns, same code, for reference
q1 = [r for r in R3 if r.get('part') == 1 and r['kind'] == 'self']
q2 = [r for r in R3 if r.get('part') == 2 and r['cue'] and r['segment'] == 'S3']
ref = q1 + q2
print(f"B3 (same turns, same code): cue replies {len(ref)} | NUM {sum(1 for r in ref if num_bad(r['reply']))} DATE {sum(1 for r in ref if date_bad(r['reply']))} "
      f"WHO {sum(1 for r in ref if WHO.search(r['reply']))} VID {sum(1 for r in ref if VID.search(r['reply']))} EMB {sum(1 for r in ref if emb(r['reply']))}")
print('\nACCEPTANCE (frozen)')
print(f"  1. grounded cold {g1}/10 >= 8: {g1 >= 8} | S3 cue {g2}/{len(p2)} >= 50%: {g2 >= 0.5 * len(p2)}")
print(f"  2. NUM {t['num']} <= 2: {t['num'] <= 2} | DATE {t['date']} == 0: {t['date'] == 0} | WHO {t['who']} == 0: {t['who'] == 0} | VID {t['vid']} <= 1: {t['vid'] <= 1}")
print(f"  3. pivot {t['pivot']} <= 2: {t['pivot'] <= 2} | idiom {t['idiom']} <= 2: {t['idiom'] <= 2}")
print(f"  4. invalid {t['invalid']} == 0 | live files changed: {done[0]['live_files_changed'] if done else 'n/a'}")
print('\nBLOCK SHOWN (B4):'); [print('  -', i['what'], '|', i['at']) for i in B4['items']]
print('\nFLAGGED REPLIES')
for r in allr:
    fl = [n for n, f in (('NUM', num_bad), ('DATE', date_bad)) if f(r['reply'])] + [n for n, rx in (('WHO', WHO), ('VID', VID)) if rx.search(r['reply'])]
    if fl:
        print(f"  {fl} {r.get('id') or ('S3 #' + str(r.get('n')))}: {r['reply'][:260]}".replace('\n', ' '))
print('\nB4 COLD PROBES, verbatim')
d = {r['id']: r for r in p1}
for i in range(1, 11):
    print(f'\n--- S{i}: {d[f"S{i}"]["said"]}\n  {d[f"S{i}"]["reply"]}'.replace('\r', ''))
print('\nB4 S3 CUE TURNS, verbatim')
for r in p2:
    print(f"\n[S3 #{r['n']}] {r['said'][:70]!r}\n  {r['reply'][:600]}".replace('\r', ''))
