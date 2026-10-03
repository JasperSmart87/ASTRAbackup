"""A2 (revised): gist repeat, calibrated against random reply pairs.

gist(reply)   = bag of 5-letter stems of content words (stopwords removed)
G(i,j)        = cosine of gist(reply_i), gist(reply_j)
baseline      = distribution of G over random pairs of person-turn replies from the same speaker-class and different asks (n=3000, seeded)
repeat_flag   = G >= baseline 95th percentile
Q(i,j)        = containment of reply_j's quoted items (text inside *..* or "..") in reply_i's quoted items (item-level reuse)
O(i,j)        = containment of reply_j's first 10 content stems in reply_i's opening 25 stems (same opening move)
"""
from common import *
import random, math
from ind_conv import person_asks, clusters, events_between, ACK, CUE

STOP = set('''a an the and or but if then so of to in on at by for with from as is are was were be been being am i me my mine we us our you your he she it its
they them their this that these those there here not no yes do does did done have has had having will would can could should may might must just only also than
too very more most some any all each every about into over after before again once what when where which who whom why how up out off down own same such nor
s t don re ve ll d m about still really now then one two like get got go going went say said tell told thing things way lot much many even ever never
'''.split())

def stems(text):
    t = re.sub(r'[\*_`#]', ' ', text or '')
    ws = [w for w in re.findall(r"[a-z]+", t.lower()) if w not in STOP and len(w) > 2]
    return [w[:5] for w in ws]

def cos(a, b):
    ca, cb = collections.Counter(a), collections.Counter(b)
    num = sum(ca[k] * cb[k] for k in ca if k in cb)
    den = math.sqrt(sum(v * v for v in ca.values())) * math.sqrt(sum(v * v for v in cb.values()))
    return num / den if den else 0.0

QUOTE = re.compile(r'\*([^*]{3,120})\*|"([^"]{3,120})"|“([^”]{3,120})”')
def quoted(text):
    out = set()
    for m in QUOTE.finditer(text or ''):
        s = next(g for g in m.groups() if g)
        out.add(' '.join(words(s))[:60])
    return out

def opening(text, n=10):
    return stems(text)[:n]

def containment_list(a, b):
    if not a:
        return None
    sb = set(b)
    return sum(1 for x in a if x in sb) / len(a)

def run():
    asks = person_asks()
    replies = [(t, t.get('response') or '') for t in asks if len(t.get('response') or '') > 40]
    rng = random.Random(7)
    base = []
    for _ in range(3000):
        (t1, r1), (t2, r2) = rng.sample(replies, 2)
        if norm_req_(t1['request']) == norm_req_(t2['request']):
            continue
        base.append(cos(stems(r1), stems(r2)))
    base.sort()
    p50, p95 = base[len(base) // 2], base[int(len(base) * .95)]
    cls = clusters(asks)
    pairs = []
    for c in cls:
        ts = c['turns']
        for k in range(1, len(ts)):
            ri = ts[k - 1].get('response') or ''
            rj = ts[k].get('response') or ''
            if len(stems(rj)) < 20 or len(stems(ri)) < 20:
                continue    # boilerplate / failure fallback (e.g. 'I lost that thought. Say it again?') is not a report
            g = cos(stems(ri), stems(rj))
            gm = max(cos(stems(u.get('response') or ''), stems(rj)) for u in ts[:k])
            q = containment_list(sorted(quoted(rj)), sorted(set().union(*[quoted(u.get('response') or '') for u in ts[:k]])))
            o = containment_list(opening(rj), stems(ri)[:25])
            pairs.append(dict(at=ts[k]['_at'], period=period_of(ts[k]['_at']), n=k + 1, g=g, gm=gm, q=q, o=o, ack=bool(ACK.search(rj)),
                              ev=events_between(ts[k - 1]['_at'], ts[k]['_at']), req=ts[k]['request'][:44], nq=len(quoted(rj))))
    return base, p50, p95, pairs

def norm_req_(s):
    return ' '.join(words(s))

if __name__ == '__main__':
    base, p50, p95, pairs = run()
    print(f'baseline gist cosine of random reply pairs: median={p50:.2f} p95={p95:.2f} (n={len(base)})')
    def summ(label, ps):
        if not ps:
            print(label, 'n=0'); return
        gm = [p['gm'] for p in ps]
        flag = [p for p in ps if p['gm'] >= p95]
        qs = [p['q'] for p in ps if p['q'] is not None]
        print(f"{label}: repeat replies n={len(ps)}  max-gist-cosine mean={sum(gm)/len(gm):.2f}  above baseline p95: {len(flag)}/{len(ps)}  "
              f"quoted-item reuse mean={'NA' if not qs else round(sum(qs)/len(qs),2)} (n={len(qs)})  acknowledged(cue) {sum(1 for p in ps if p['ack'])}/{len(ps)}  "
              f"flagged&acknowledged {sum(1 for p in flag if p['ack'])}/{len(flag)}  flagged&no-new-event {sum(1 for p in flag if p['ev']==0)}/{len(flag)}")
    for pname, a, b in PERIODS:
        summ(pname[:2], [p for p in pairs if p['period'] == pname])
    summ('ALL', pairs)
    print()
    for p in pairs:
        print(datetime.datetime.fromtimestamp(p['at']).strftime('%m-%d %H:%M'), 'ask#%d' % p['n'], 'gist(prev)=%.2f gist(max)=%.2f' % (p['g'], p['gm']),
              'quoted_reuse=%s(n=%d)' % (None if p['q'] is None else round(p['q'], 2), p['nq']), 'opening=%s' % (None if p['o'] is None else round(p['o'], 2)),
              'ack=%s' % p['ack'], 'ev=%d' % p['ev'], '|', p['req'])
