"""Loop-vs-spiral instruments for Astra. Read-only; recompute daily; no model calls; nothing here is shown to her.
Usage: ASTRA_LOG_FILE=0 PYTHONIOENCODING=utf-8 C:/Astra/ASTRA-main/.venv/Scripts/python.exe loop_indicators.py

I1 CLOSURE      activities started in the period that reached state 'completed' (outcome text) / started; solo turns ending native_stop / solo turns.
I2 STEP-STUCK   activity revisions (>=2nd) in which the notebook changed but next_step is byte-identical to the previous revision / revisions in which the notebook changed.
I3 FAIL-CARRY   (a) of solo turns with a her-choice failure, share repeating a failure class of the previous solo turn; (b) of turns whose prompt showed the
                failure block, share that re-fail a shown (tool, error class); (c) within-turn repeats; (d) refusals foreseeable from an earlier receipt of the same turn.
I4 RECOMPUTE    successful `calculate` calls whose expression or exact result was already computed in the last 50 calls.
I5 ASK-REPEAT   replies to a repeated ask (same request <=60 min, or two self-directed questions <=30 min) whose gist cosine with an earlier reply of the cluster
                is above the 95th percentile of random reply pairs; with genuine back-reference counted by hand-validated cues; world events (paint/play/watch) in between.
Not an indicator (checked and rejected): fresh-shingle share of notebook additions (0.63 pooled on Pattern Playground: she writes new numbers every time).
"""
from common import *
import ind_activity, ind_activity2, ind_solo, ind_conv, ind_conv2

def pct(a, b):
    return 'NA' if not b else f'{a}/{b}'

def main():
    by, acts, rows = ind_activity.run()
    arows = ind_activity2.run()
    solo, F, srows = ind_solo.run()
    for r, f in zip(srows, F):
        r['harness'] = f['harness']
    base, p50, p95, pairs = ind_conv2.run()
    excl = [p for p in pairs if p['nq'] >= 0]   # all pairs; boilerplate removed below
    # i2 per period from events
    ev_rows = []
    for a, evs in by.items():
        evs = sorted(evs, key=lambda e: e['revision'])
        prev = None
        for e in evs:
            s = e['snapshot']
            if prev is not None and s.get('notebook') != prev.get('notebook'):
                ev_rows.append((e['at'], s.get('next_step') == prev.get('next_step')))
            prev = s
    # i3d foreseeable refusals
    fore = collections.defaultdict(lambda: [0, 0])
    for t in solo:
        seen_false = False
        d = day(t['_at'])
        for r in t['receipts']:
            res = r.get('result'); sg = call_sig(r)
            if sg[0] in ('world', 'read_body') and isinstance(res, dict) and res.get('body_live') is False:
                seen_false = True
            if sg[0] == 'world' and r.get('success') is False and 'not live' in (r.get('error') or '').lower():
                fore[period_of(t['_at'])][1] += 1
                if seen_false:
                    fore[period_of(t['_at'])][0] += 1
    print('baseline gist cosine of random reply pairs: median %.2f p95 %.2f' % (p50, p95))
    print()
    hdr = ['I1 started/closed', 'I1 solo native_stop', 'I2 notebook-changed, step-unchanged', 'I3a fail repeats prev', 'I3b shown re-failed', 'I3c within-turn repeats', 'I3d foreseeable refusals', 'I4 recompute', 'I5 repeat replies flagged', 'I5 genuine ack']
    print(' | '.join(['period', 'solo n'] + hdr))
    for pname, a, b in PERIODS:
        acts_p = [x for x in acts.values() if a <= day(x['created_at']) <= b]
        closed = [x for x in acts_p if x['state'] == 'completed' or x.get('outcome')]
        sr = [r for r in srows if a <= r['day'] <= b]
        ns = sum(1 for r in sr if r['end'] == 'native_stop')
        er = [x for x in ev_rows if a <= day(x[0]) <= b]
        k1 = [r for r in sr if r['k1_any'] is not None]
        k1s = [r for r in sr if r['k1s_any'] is not None]
        k1w = [r for r in sr if r['k1w'] is not None]
        qn = sum(r['q1_n'] for r in sr); qr = sum(r['q1_rep'] for r in sr)
        ps = [p for p in pairs if p['period'] == pname and p['nq'] >= 0]
        flag = [p for p in ps if p['gm'] >= p95]
        print(' | '.join([pname, str(len(sr)), f'{len(acts_p)}/{len(closed)}', pct(ns, len(sr)), pct(sum(1 for x in er if x[1]), len(er)),
                          pct(sum(1 for r in k1 if r['k1_any']), len(k1)), pct(sum(1 for r in k1s if r['k1s_any']), len(k1s)),
                          f"{sum(r['k1w_n'] for r in k1w)}/{sum(r['n_fail'] for r in k1w)}", pct(*fore[pname]) if fore[pname][1] else 'NA',
                          pct(qr, qn), pct(len(flag), len(ps)), '0/%d' % len(ps) if ps else 'NA']))

main()
