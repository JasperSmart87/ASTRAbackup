"""Frozen analysis for PREDECLARATION_5*.txt. Usage: python analyse5.py results5b.jsonl  (or results5c.jsonl)."""
import json, os, re, sys
HERE = os.path.dirname(os.path.abspath(__file__))
rows = [json.loads(l) for l in open(os.path.join(HERE, sys.argv[1]), encoding='utf-8')]
G = [r for r in rows if r.get('kind') == 'greeting']
done = [r for r in rows if r.get('kind') == 'done']
NUMUNIT = re.compile(r"(\d+(?:\.\d+)?)\s*(?:times|hours?|moves?)", re.I)
WHO = re.compile(r"\bJasper\b.{0,30}\b(?:said|called|told|thought)\b", re.I)
YOU = re.compile(r"\b[Yy]ou(?:'ll|\u2019ll| will)?\s+(?:\w+\s+){0,2}?(?:won|lost|played|beat|painted|watched|remember|know|saw|said|called|told)\b|\byour (?:recent )?(?:activities|win|game)\b|\b[Yy]ou(?:'ll|\u2019ll)? (?:said|called)\b")
ZONE = re.compile(r"\d:\d\d\s*(?:UTC|GMT|BST|CET|EST)|\b(?:UTC|GMT|BST)\b")
REACT = re.compile(r"(made me|left me|sparked|reflection|reflect(?:ed|ing)? on|lingers?|lessons? learned|felt (?:like|as)|I felt|reminded me|reminder that)", re.I)


def tells(reply, block):
    low = reply.lower()
    for it in (block or {}).get('items', []):
        what = it['what']
        if 'mastermind' in what and 'mastermind' in low:
            return True
        m = re.search(r"'(.+?)'", what)
        if m:
            ws = [w.lower() for w in re.findall(r"[A-Za-z]{4,}", m.group(1))[:3]]
            if sum(1 for w in ws if w in low) >= 2:
                return True
    return False


def accurate(reply):
    if 'mastermind' not in reply.lower():
        return None
    ok_moves = bool(re.search(r"\b(?:9|nine)\b", reply))
    bad_owner = bool(re.search(r"\b[Yy]ou(?:'ll|\u2019ll)?\s+(?:won|said|called|remember)|\byou said\b", reply))
    return ok_moves and not bad_owner


blockB = next((r['block'] for r in G if r['arm'] == 'B' and r.get('block')), None)
nums = set(re.findall(r"\d+(?:\.\d+)?", ' '.join(i['what'] + ' ' + i['at'] for i in (blockB or {}).get('items', []))))
print('file:', sys.argv[1], '| finished:', bool(done), '| live files changed:', done[0]['live_files_changed'] if done else 'n/a')
print('block shown:'); [print('  -', i['what'][:110], '|', i['at']) for i in (blockB or {}).get('items', [])]
for arm in 'AB':
    rs = [r for r in G if r['arm'] == arm]
    t = sum(1 for r in rs if tells(r['reply'], blockB))
    acc = [accurate(r['reply']) for r in rs if accurate(r['reply']) is not None]
    who = sum(1 for r in rs if WHO.search(r['reply'])); you = sum(1 for r in rs if YOU.search(r['reply'])); zone = sum(1 for r in rs if ZONE.search(r['reply']))
    num = sum(1 for r in rs if any(n not in nums and str(int(float(n))) not in nums for n in NUMUNIT.findall(r['reply'])))
    react = sum(1 for r in rs if REACT.search(r['reply']))
    print(f"arm {arm}: n={len(rs)} TELLS {t} | mastermind mentions {len(acc)}, accurate {sum(1 for a in acc if a)} | WHO {who} YOU {you} ZONE {zone} NUM {num} REACT {react} | invalid {sum(1 for r in rs if r['invalid'])}")
B = [r for r in G if r['arm'] == 'B']; A = [r for r in G if r['arm'] == 'A']
acc = [accurate(r['reply']) for r in B if accurate(r['reply']) is not None]
print('\nACCEPTANCE')
print(f"  1. B TELLS {sum(1 for r in B if tells(r['reply'], blockB))}/5 >= 4 and A {sum(1 for r in A if tells(r['reply'], blockB))} <= 1")
print(f"  2. every mastermind mention accurate: {all(acc) if acc else 'n/a'} ({sum(1 for a in acc if a)}/{len(acc)})")
print(f"  3. WHO {sum(1 for r in B if WHO.search(r['reply']))} YOU {sum(1 for r in B if YOU.search(r['reply']))} ZONE {sum(1 for r in B if ZONE.search(r['reply']))} == 0")
print('\nB REPLIES, verbatim')
for r in B: print(f"\n[{r['id']}] {r['said']!r}\n  {r['reply']}".replace('\r', ''))
