from common import *
from ind_activity import load_events
by, acts = load_events()
evs = sorted(by['74e9ff7b-ae56-4650-b512-08ff3a28b3de'], key=lambda e: e['revision'])
final = evs[-1]['snapshot']['notebook']
pat = re.compile(r'(F\(\d+\)(?:\s*/\s*F\(\d+\))?)\s*(?:=|≈)\s*(?:\d+\s*/\s*\d+\s*(?:=|≈)\s*)?(-?\d+(?:\.\d+)?)')
vals = collections.defaultdict(list)
for m in pat.finditer(final):
    lhs = re.sub(r'\s+', '', m.group(1))
    v = m.group(2)
    try:
        key = round(float(v), 4)
    except ValueError:
        continue
    vals[lhs].append(key)
print('quantity (as written) -> number of statements, distinct values (4 dp):')
for k, v in sorted(vals.items(), key=lambda kv: -len(kv[1]))[:10]:
    print(f'  {k:14s} stated {len(v):3d}x  distinct values {len(set(v))}: {sorted(set(v))[:8]}')
true = {'F(10)': 55, 'F(11)': 89, 'F(12)': 144}
for k in ('F(10)', 'F(11)', 'F(12)'):
    if k in vals:
        c = collections.Counter(vals[k])
        print(k, 'true =', true[k], '; stated values:', dict(c))
