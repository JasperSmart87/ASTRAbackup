"""Indicators over solo turns (turn_journal origin in solo activity continuation / self-directed quiet choice).

K1  failure-repeat across turns: for solo turn T with previous solo turn P: share of T's her-choice failures (tool, error class) that already
    failed in P.  K1s = same, but only for T whose prompt SHOWED the failure block ('Its failures are data') and the listed pair recurs.
K1w failure-repeat within a turn: share of her-choice failures whose (tool, error class) already failed earlier in the same turn.
K3  step-not-advanced: share of turns that saved a next_step with word-set Jaccard >= .7 to the next_step listed in the prompt for the focal activity.
N1  target novelty: share of the last W=15 solo turns' (tool, inner, target-kind) signatures absent from the 15 turns before.
Q1  recomputation: share of successful `calculate` calls whose normalised expression, or whose exact result, was already computed in the last 50 calls.
E1  end-reason mix: native_stop / rest_chosen / incomplete / withdrawn per period.
"""
from common import *

HARNESS = ('model_generation', 'decision_budget', 'solo_decision')
FAIL_BLOCK = re.compile(r'Its failures are data: (\[.*?\])\s*(?:\n|$)', re.S)
LISTING = re.compile(r'These are your saved solo activities: (\[.*?\])\n', re.S)

def err_class(e):
    e = norm_err(e)
    return e[:60]

def id_kind(x):
    if not x:
        return None
    return 'uuid' if re.match(r'[0-9a-f]{8}-', str(x)) else str(x)

def facts(t):
    req = t['request'] or ''
    shown = []
    mf = FAIL_BLOCK.search(req)
    if mf:
        try:
            shown = [(d.get('tool'), err_class(d.get('error'))) for d in json.loads(mf.group(1)) if d.get('tool') not in HARNESS]
        except Exception:
            shown = []
    prompt_next = {}
    m = LISTING.search(req)
    if m:
        try:
            for d in json.loads(m.group(1)):
                prompt_next[d['id']] = d.get('next_step', '')
        except Exception:
            pass
    fails, sigs, calc_ok, nexts, finish_attempts = [], [], [], [], 0
    for r in t['receipts']:
        sg = call_sig(r)
        if r.get('success') is False:
            if sg[0] not in HARNESS:
                fails.append((sg[0], err_class(r.get('error'))))
        else:
            sigs.append((sg[0], sg[1], id_kind(sg[2])))
        if sg[0] == 'calculate' and r.get('success') and isinstance(r.get('result'), dict):
            calc_ok.append((norm_expr(r['result'].get('expression')), r['result'].get('exact')))
        args = (r.get('tool_arguments') or r.get('arguments') or {}) if 'call' not in r else parse_args((r.get('call') or {}).get('arguments'))
        if sg[0] == 'update_activity':
            if args.get('next_step'):
                nexts.append((args.get('identity'), args['next_step']))
            if args.get('action') == 'finish' or sg[1] == 'finish':
                finish_attempts += 1
    return dict(shown=shown, prompt_next=prompt_next, fails=fails, sigs=sigs, calc=calc_ok, nexts=nexts,
                finish_attempts=finish_attempts, has_block=bool(mf), end=t.get('end_reason'),
                harness=sum(1 for r in t['receipts'] if r.get('success') is False and call_sig(r)[0] in HARNESS))

def norm_expr(e):
    return re.sub(r'\s+', '', str(e or ''))

def run(verbose=True):
    solo = solo_turns()
    F = [facts(t) for t in solo]
    rows = []
    calc_hist = []   # (expr, exact)
    for i, (t, f) in enumerate(zip(solo, F)):
        prev = F[i - 1] if i else None
        row = dict(at=t['_at'], period=period_of(t['_at']), day=day(t['_at']), end=f['end'], n_fail=len(f['fails']),
                   has_block=f['has_block'])
        # K1 cross-turn
        if f['fails'] and prev is not None:
            pset = set(prev['fails'])
            row['k1'] = sum(1 for x in f['fails'] if x in pset) / len(f['fails'])
            row['k1_any'] = any(x in pset for x in f['fails'])
        else:
            row['k1'] = row['k1_any'] = None
        # K1 shown
        if f['shown']:
            fs = set(f['fails'])
            row['k1s_any'] = any(x in fs for x in f['shown'])
            row['k1s_share'] = sum(1 for x in set(f['shown']) if x in fs) / len(set(f['shown']))
        else:
            row['k1s_any'] = row['k1s_share'] = None
        # K1 within
        seen = set(); rep = 0
        for x in f['fails']:
            if x in seen:
                rep += 1
            seen.add(x)
        row['k1w'] = (rep / len(f['fails'])) if f['fails'] else None
        row['k1w_n'] = rep
        # K3
        k3 = []
        for ident, ns in f['nexts']:
            base = f['prompt_next'].get(ident)
            if base:
                j = jaccard(set(words(ns)), set(words(base)))
                k3.append(j is not None and j >= 0.7)
        row['k3'] = (sum(k3) / len(k3)) if k3 else None
        row['k3_n'] = len(k3)
        # Q1
        rec = []
        for expr, exact in f['calc']:
            hist = calc_hist[-50:]
            rec.append((expr in [h[0] for h in hist]) or (exact is not None and exact in [h[1] for h in hist]))
            calc_hist.append((expr, exact))
        row['q1_n'] = len(rec); row['q1_rep'] = sum(rec)
        row['finish_attempts'] = f['finish_attempts']
        rows.append(row)
    # N1 rolling windows of 15
    W = 15
    for i in range(len(rows)):
        if i >= 2 * W - 1:
            cur = set(s for f in F[i - W + 1:i + 1] for s in f['sigs'])
            old = set(s for f in F[i - 2 * W + 1:i - W + 1] for s in f['sigs'])
            rows[i]['n1'] = (len(cur - old) / len(cur)) if cur else None
        else:
            rows[i]['n1'] = None
    return solo, F, rows

def mean(xs):
    xs = [x for x in xs if x is not None]
    return (sum(xs) / len(xs)) if xs else None

def fmt(x, nd=2):
    return 'NA' if x is None else (f'{x:.{nd}f}' if isinstance(x, float) else str(x))

def summarise(rows, label):
    n = len(rows)
    if not n:
        print(f'{label}: n=0'); return
    ends = collections.Counter(r['end'] for r in rows)
    fail_turns = [r for r in rows if r['n_fail']]
    k1 = [r for r in rows if r['k1_any'] is not None]
    k1s = [r for r in rows if r['k1s_any'] is not None]
    k1w = [r for r in rows if r['k1w'] is not None]
    k3 = [r for r in rows if r['k3'] is not None]
    q_n = sum(r['q1_n'] for r in rows); q_r = sum(r['q1_rep'] for r in rows)
    n1 = [r['n1'] for r in rows if r['n1'] is not None]
    print(f'{label}: solo turns n={n}  ends={dict(ends)}')
    print(f'    turns with her-choice failure: {len(fail_turns)}/{n};  K1 (failed turn repeats a failure of the previous turn): '
          f'{sum(1 for r in k1 if r["k1_any"])}/{len(k1)};  K1 share-mean={fmt(mean(r["k1"] for r in k1))}')
    print(f'    K1s (turn whose prompt SHOWED failures re-fails one of the shown pairs): {sum(1 for r in k1s if r["k1s_any"])}/{len(k1s)}; '
          f'K1w within-turn repeated failures: {sum(r["k1w_n"] for r in k1w)} repeats over {sum(r["n_fail"] for r in k1w)} failures in {len(k1w)} turns')
    print(f'    K3 (saved next_step ~ the next_step shown in prompt, J>=.7): {sum(r["k3"]*r["k3_n"] for r in k3):.0f}/{sum(r["k3_n"] for r in k3)} saves in {len(k3)} turns')
    print(f'    Q1 recomputation (expr or result already in last 50 calc): {q_r}/{q_n} = {fmt(q_r/q_n if q_n else None)}')
    print(f'    N1 target novelty (last15 vs prior15) mean={fmt(mean(n1))} over {len(n1)} turns')
    print(f'    finish attempts (update_activity finish): {sum(r["finish_attempts"] for r in rows)}')

if __name__ == '__main__':
    solo, F, rows = run()
    first_block = next((r for r in rows if r['has_block']), None)
    print('failure block present in', sum(1 for r in rows if r['has_block']), 'of', len(rows), 'solo prompts; first at',
          datetime.datetime.fromtimestamp(first_block['at']) if first_block else None)
    print()
    for pname, a, b in PERIODS:
        summarise([r for r in rows if a <= r['day'] <= b], pname)
    print()
    summarise(rows, 'ALL')
    print()
    print('-- P3 by day')
    for d in sorted(set(r['day'] for r in rows)):
        summarise([r for r in rows if r['day'] == d], d)
