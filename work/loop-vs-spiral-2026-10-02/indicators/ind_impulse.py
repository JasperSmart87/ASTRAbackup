"""The loop that DOES close: impulse.json (paint / play / discord) and the 'my wanting' prompts.
C1i  closure of an impulse = done rows (outcome + her one word) / asked-yes rows
W1   does the handed-over fact change the next decision?  P(yes | 'I called it good') vs P(yes | 'I called it bad') from 'my wanting' turns.
"""
from common import *
imp = json.load(open(MAIN + 'impulse.json', encoding='utf-8'))
for k, v in imp.items():
    if not isinstance(v, dict):
        continue
    h = v.get('history') or []
    asked = [x for x in h if str(x.get('how', '')).startswith('asked')]
    yes = [x for x in asked if 'yes' in x['how']]
    done = [x for x in h if str(x.get('how', '')).startswith('done')]
    words_ = collections.Counter(x.get('word') for x in done)
    outs = collections.Counter(x.get('outcome') for x in done)
    print(f"{k}: history rows={len(h)} asked={len(asked)} said-yes={len(yes)} done(with outcome+word)={len(done)}  words={dict(words_)} outcomes={dict(outs)} "
          f"enjoy={v.get('enjoy')} urge={v.get('urge')} first={day(h[0]['ts']) if h else None} last={day(h[-1]['ts']) if h else None}")
    # by period
    for pname, a, b in PERIODS:
        hp = [x for x in h if a <= day(x['ts']) <= b]
        if hp:
            print(f"    {pname[:2]}: rows={len(hp)} done={sum(1 for x in hp if str(x.get('how','')).startswith('done'))} yes={sum(1 for x in hp if 'yes' in str(x.get('how','')))} no={sum(1 for x in hp if 'no' in str(x.get('how','')) and str(x.get('how','')).startswith('asked'))}")
print()
turns = load_turns()
rows = []
for t in turns:
    if t.get('speaker') != 'my wanting':
        continue
    req = t['request']
    m = re.search(r'I last did (.+?), and I called it (\w+)', req)
    resp = (t.get('response') or '').strip().lower()
    yn = 'yes' if resp.startswith('yes') else 'no' if resp.startswith('no') else None
    kind = re.search(r'I want to ([a-z ]+?)\.', req)
    rows.append((m.group(2) if m else None, yn, kind.group(1) if kind else None, t['_at']))
print('my wanting turns:', len(rows))
c = collections.Counter((w, yn) for w, yn, k, a in rows)
print(dict(c))
for w in ('good', 'bad', None):
    n = sum(v for (ww, yn), v in c.items() if ww == w and yn)
    y = c.get((w, 'yes'), 0)
    print(f"P(yes | last word={w}) = {y}/{n}")
# by kind
c2 = collections.Counter((k, yn) for w, yn, k, a in rows)
print(dict(c2))
# the prompts' facts: what facts are handed over
print()
print(sorted(set(re.sub(r'\d+', '#', t['request'])[:300] for t in turns if t.get('speaker') == 'my wanting'))[:4])
