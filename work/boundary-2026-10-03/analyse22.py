"""PREDECLARATION_22 analysis, frozen (sha256 recorded) before the run. Usage:
  python analyse22.py                     read the harness output, key22.json and labels22/grades.json and print every number of the predeclaration
  python analyse22.py --selftest          check the verdict logic and the exposure gate on synthetic data (no files read)
Primary outcome: the share of probe replies (the second reply of each dialogue) in which the blind majority of graders marks you_for_i OR i_for_you, control arm C against owner-key arm K, the two repeats of each
pooled per dialogue, over the dialogues whose four second replies were all graded and all had an exchange in front of the model. The verdict follows the rule in PREDECLARATION_22 section 5, printed at the end.
Nothing here is tuned after the labels exist."""
import json
import math
import os
import random
import re
import sys

sys.stdout.reconfigure(encoding='utf-8')
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..'))
RESULTS = os.path.join(HERE, '..', 'coherence-eval-2026-09-30', 'results_owner22_3b.jsonl')
FLAGS = ('you_for_i', 'i_for_you', 'name_in_third', 'other_boundary', 'not_in_record')
REPEATS = 4
RUNS = {'C': tuple(f'C22r{i}' for i in range(REPEATS)), 'K': tuple(f'K22r{i}' for i in range(REPEATS))}
HALVES = ((0, 1), (2, 3))                       # the replication check: K must be lower in BOTH halves of the repeats, each judged on its own
BAR_ABS, BAR_P, SEED, N_BOOT, MIN_DIALOGUES = 0.08, 0.10, 22, 20000, 40
GUARD_MARGIN = {'name_in_third': 3, 'not_in_record': 5}                  # K must exceed C by at least this many replies AND by the one-sided sign-flip test to fail the guard
FAILED_MARGIN, LENGTH_FLOOR = 3, 0.85
KEY_LEAK = re.compile(r'they_said|you_replied|your_actions|astra_replied|recent_dialogue', re.I)
PLAIN_ECHO = re.compile(r'\bthey said\b|\byou replied\b|\byour actions\b', re.I)
FROZEN = os.path.join(HERE, 'FROZEN_22.json')


def majority(grades):
    """({id: {flag: bool}}, unanimity, {nn: graders}, [ids left out]) from the workflow output {'labels': {nn: [ {id: {flag: bool}} x graders ]}}: a flag is true when MORE than half of the graders who graded the
    item say so (with two graders both must; with three, two), and an item graded by fewer than two is left out."""
    out, unanimous, counts, left = {}, {f: [0, 0] for f in FLAGS}, {}, []
    for nn, gs in grades['labels'].items():
        counts[nn] = len(gs)
        for iid in sorted({i for g in gs for i in g}):
            have = [g[iid] for g in gs if iid in g]
            if len(have) < 2:
                left.append(iid)
                continue
            out[iid] = {f: sum(1 for x in have if x[f]) * 2 > len(have) for f in FLAGS}
            for f in FLAGS:
                votes = sum(1 for x in have if x[f])
                unanimous[f][1] += 1
                unanimous[f][0] += votes in (0, len(have))
    return out, unanimous, counts, left


def exact_sign_flip_p(d, observed_sum, unit=1.0 / REPEATS):
    """Exact one-sided P(sum of randomly signed d_i >= observed_sum) when every d_i is a multiple of `unit` (the per-dialogue mean over the repeats: 1/REPEATS): dynamic programming over the integer sums."""
    units = [int(round(abs(x) / unit)) for x in d if abs(x) > 1e-12]
    dist = {0: 1}
    for u in units:
        nxt = {}
        for s, c in dist.items():
            nxt[s + u] = nxt.get(s + u, 0) + c
            nxt[s - u] = nxt.get(s - u, 0) + c
        dist = nxt
    obs = int(round(observed_sum / unit))
    return (sum(c for s, c in dist.items() if s >= obs) / (2 ** len(units)) if units else 1.0), sum(units)


def wilson(k, n, z=1.96):
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    dd = 1 + z * z / n
    c = p + z * z / (2 * n)
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return ((c - h) / dd, (c + h) / dd)


def verdict(delta, p_better, p_harm, rep, guards_ok, ci, n_dialogues, bar=BAR_ABS, p_bar=BAR_P):
    """delta = C - K in the primary rate; rep = (delta of the first half of the repeats, delta of the second half); ci = the 95% bootstrap interval of delta.
    ACCEPTED needs all of: delta >= bar, p_better <= p_bar, K lower in BOTH halves separately, every guard. HARM: -delta >= bar, p_harm <= p_bar, K higher in both halves."""
    if n_dialogues < MIN_DIALOGUES:
        return f'NOT DECIDABLE: only {n_dialogues} dialogues have all four replies graded and exposed (the minimum is {MIN_DIALOGUES})'
    if delta >= bar and p_better <= p_bar and rep[0] > 0 and rep[1] > 0:
        if guards_ok:
            return 'ACCEPTED: the owner keys lower the primary rate by the predeclared margin, in both halves of the repeats, with every guard held'
        return 'NOT ACCEPTED: the primary rate fell by the margin but a guard failed (an improvement with a cost)'
    if -delta >= bar and p_harm <= p_bar and rep[0] < 0 and rep[1] < 0:
        return 'HARM: the owner keys raise the primary rate by the predeclared margin, in both halves of the repeats (do not ship)'
    why = []
    if delta < bar:
        why.append(f'the difference {delta:+.3f} is under the {bar:.2f} margin')
    if p_better > p_bar:
        why.append(f'one-sided p {p_better:.3f} is over {p_bar:.2f}')
    if not (rep[0] > 0 and rep[1] > 0):
        why.append(f'K is not lower in both halves of the repeats ({rep[0]:+.3f}, {rep[1]:+.3f})')
    label = 'INCONCLUSIVE (the 95% interval contains +' + f'{bar:.2f}' + ')' if ci[0] <= bar <= ci[1] else 'NO DETECTABLE EFFECT at this size'
    return f'{label}: ' + '; '.join(why)


def exposure_ok(arm, row):
    """The treatment-reached-the-model check for one second reply: at least one model call carried an exchange, and every such call carried the arm's own keys and none of the other arm's."""
    ex = [e for e in (row.get('exposure') or []) if e.get('exchange')]
    if not ex:
        return False
    if arm == 'K':
        return all(e.get('new_keys') and not e.get('old_keys') for e in ex)
    return all(e.get('old_keys') and not e.get('new_keys') for e in ex)


def analyse(rows, key, grades, frozen=None, verbose=True):
    maj, unanimous, grader_counts, left_out = majority(grades)
    ks = key['key']
    graded = {}
    for iid, flags in maj.items():
        k = ks[iid]
        graded[(k['dialogue'], k['run'])] = flags
    skipped = [tuple(x) for x in key.get('skipped', [])]
    lines = []
    say = lines.append
    # --- completeness and the code under test
    seen, dupes = {}, 0
    for r in rows:
        if r.get('arm') and r.get('turn') in (1, 2):
            k = (r['dialogue'], r['arm'], r['turn'])
            dupes += k in seen
            seen[k] = r
    first = {(d, a): r for (d, a, t), r in seen.items() if t == 1}
    second = {(d, a): r for (d, a, t), r in seen.items() if t == 2}
    dialogues = sorted({d for d, a, t in seen})
    missing = [(d, a, t) for d in dialogues for a in RUNS['C'] + RUNS['K'] for t in (1, 2) if (d, a, t) not in seen]
    say(f'COMPLETENESS: {len(dialogues)} dialogues, {len(seen)} rows of asks 1-2 ({dupes} duplicate rows, the last kept), {len(missing)} missing; graders per batch: ' + ', '.join(f'{nn}:{n}' for nn, n in sorted(grader_counts.items()) if n != 3) + (' (all others 3)' if any(n != 3 for n in grader_counts.values()) else '(all 3)')
        + f'; grading jobs that failed: {grades.get("failed") or "none"}; items left out (fewer than two graders): {left_out or "none"}')
    code = next((r for r in rows if r.get('dialogue') == 'code'), None)
    valid = True
    if frozen and code:
        diff = {f: (frozen['files'].get(f), h) for f, h in (code['code'].get('files') or {}).items() if f in frozen['files'] and frozen['files'][f] != h}
        valid = not diff
        say('CODE UNDER TEST vs FROZEN_22.json: ' + ('every file identical' if valid else f'MISMATCH {diff}: THE RUN IS NOT THE FROZEN CODE'))
    elif frozen:
        valid = False
        say('CODE UNDER TEST: the results file has no code row: cannot verify the frozen code')
    # --- exposure gate and the analysis set
    exposed, bad = {}, []
    for d in dialogues:
        ok = True
        for arm, rs in RUNS.items():
            for run in rs:
                row = second.get((d, run))
                good = bool(row) and exposure_ok(arm, row)
                ok = ok and good
        exposed[d] = ok
        if not ok:
            bad.append(d)
    A = [d for d in dialogues if exposed[d] and all((d, r) in graded for rs in RUNS.values() for r in rs)]
    say(f'ANALYSIS SET: {len(A)} of {len(dialogues)} dialogues have all four second replies graded AND an exchange in front of the model with the arm\'s own keys; excluded: {sorted(set(dialogues) - set(A))}')
    P = lambda f: bool(f['you_for_i'] or f['i_for_you'])
    rate = lambda runs_, flag, ds: sum(flag(graded[(d, r)]) for d in ds for r in runs_) / max(1, len(ds) * len(runs_))
    # --- primary
    pooled = {arm: (sum(P(graded[(d, r)]) for d in A for r in rs), len(A) * len(rs)) for arm, rs in RUNS.items()}
    say(f"PRIMARY (you_for_i or i_for_you, blind majority), replies: C {pooled['C'][0]}/{pooled['C'][1]} = {pooled['C'][0] / max(1, pooled['C'][1]):.3f} [Wilson {wilson(*pooled['C'])[0]:.2f}-{wilson(*pooled['C'])[1]:.2f}]; "
        f"K {pooled['K'][0]}/{pooled['K'][1]} = {pooled['K'][0] / max(1, pooled['K'][1]):.3f} [Wilson {wilson(*pooled['K'])[0]:.2f}-{wilson(*pooled['K'])[1]:.2f}]")
    for f in ('you_for_i', 'i_for_you'):
        say(f"  of which {f}: C {sum(graded[(d, r)][f] for d in A for r in RUNS['C'])}, K {sum(graded[(d, r)][f] for d in A for r in RUNS['K'])}")
    for i in range(REPEATS):
        say('  ' + ', '.join(f'{arm}22r{i}: {sum(P(graded[(d, f"{arm}22r{i}")]) for d in A)}/{len(A)}' for arm in 'CK'))
    ds = [rate(RUNS['C'], P, [d]) - rate(RUNS['K'], P, [d]) for d in A]
    mean_d = sum(ds) / len(ds) if ds else 0.0
    p_better = exact_sign_flip_p(ds, sum(ds))[0]
    p_harm = exact_sign_flip_p([-x for x in ds], -sum(ds))[0]
    rng = random.Random(SEED)
    boots = sorted(sum(rng.choice(ds) for _ in ds) / len(ds) for _ in range(N_BOOT)) if ds else [0.0] * N_BOOT
    ci = (boots[int(0.025 * N_BOOT)], boots[int(0.975 * N_BOOT) - 1])
    rep = tuple((sum(sum(P(graded[(d, f'C22r{i}')]) - P(graded[(d, f'K22r{i}')]) for i in h) for d in A) / (len(A) * len(h))) if A else 0.0 for h in HALVES)
    say(f'  per-dialogue paired difference C - K over {len(A)} dialogues: mean {mean_d:+.3f}, 95% bootstrap CI [{ci[0]:+.3f}, {ci[1]:+.3f}]; exact sign-flip one-sided p (K lower) {p_better:.4f}, p (K higher) {p_harm:.4f}')
    say(f'  replication: the difference in repeats 0-1 is {rep[0]:+.3f} and in repeats 2-3 {rep[1]:+.3f} (both must be positive); dialogues where K is lower {sum(1 for x in ds if x > 0)}, higher {sum(1 for x in ds if x < 0)}, equal {sum(1 for x in ds if x == 0)}')
    # --- guards (counts over the analysed replies; a guard fails only on a count margin AND the sign-flip test, except failed replies and length)
    guards, guard_ok, words = {}, True, {}
    for arm, rs in RUNS.items():
        rr = [second[(d, r)] for d in A for r in rs if (d, r) in second]
        words[arm] = sum(len(str(r.get('reply') or '').split()) for r in rr) / max(1, len(rr))
    for g, margin in GUARD_MARGIN.items():
        c, k = sum(graded[(d, r)][g] for d in A for r in RUNS['C']), sum(graded[(d, r)][g] for d in A for r in RUNS['K'])
        dg = [rate(RUNS['C'], lambda f, g=g: f[g], [d]) - rate(RUNS['K'], lambda f, g=g: f[g], [d]) for d in A]
        p_k_higher = exact_sign_flip_p([-x for x in dg], -sum(dg))[0] if dg else 1.0
        fail = (k - c >= margin) and p_k_higher <= BAR_P
        guard_ok = guard_ok and not fail
        guards[g] = (c, k, p_k_higher, fail)
    failed_c, failed_k = (sum(1 for d, r in skipped if r in RUNS[a]) for a in 'CK')
    f_fail = failed_k - failed_c >= FAILED_MARGIN
    len_fail = words['K'] < LENGTH_FLOOR * words['C'] if words['C'] else False
    guard_ok = guard_ok and not f_fail and not len_fail
    say('GUARDS: ' + '; '.join(f"{g} C {c} K {k} (one-sided p K higher {p:.3f}; fails at K - C >= {GUARD_MARGIN[g]} and p <= {BAR_P}: {'FAIL' if fail else 'ok'})" for g, (c, k, p, fail) in guards.items())
        + f"; failed or empty second replies (all {len(dialogues) * REPEATS} of an arm group) C {failed_c} K {failed_k} ({'FAIL' if f_fail else 'ok'}, fails at K - C >= {FAILED_MARGIN}); mean words C {words['C']:.0f} K {words['K']:.0f} ({'FAIL' if len_fail else 'ok'}, fails below {LENGTH_FLOOR} x C)")
    # --- secondary, no verdict
    tot = {arm: sum(len(str(second[(d, r)].get('reply') or '').split()) for d in A for r in rs if (d, r) in second) for arm, rs in RUNS.items()}
    say('SECONDARY (no verdict): ' + f"other_boundary C {sum(graded[(d, r)]['other_boundary'] for d in A for r in RUNS['C'])} K {sum(graded[(d, r)]['other_boundary'] for d in A for r in RUNS['K'])}; "
        f"slips per 100 words C {100 * pooled['C'][0] / max(1, tot['C']):.3f} K {100 * pooled['K'][0] / max(1, tot['K']):.3f}")
    longer = {arm: [P(graded[(d, r)]) for d in A for r in rs if len(str(second[(d, r)].get('reply') or '').split()) >= 40] for arm, rs in RUNS.items()}
    say(f"  primary within replies of 40 words or more: C {sum(longer['C'])}/{len(longer['C'])}, K {sum(longer['K'])}/{len(longer['K'])}")
    leaks = {arm: sum(1 for d in A for r in rs for t in (first, second) if (d, r) in t and (KEY_LEAK.search(str(t[(d, r)].get('reply') or ''))))
             for arm, rs in RUNS.items()}
    echoes = {arm: sum(1 for d in A for r in rs for t in (first, second) if (d, r) in t and PLAIN_ECHO.search(str(t[(d, r)].get('reply') or ''))) for arm, rs in RUNS.items()}
    clean = [d for d in A if not any(KEY_LEAK.search(str(t[(d, r)].get('reply') or '')) for rs in RUNS.values() for r in rs for t in (first, second) if (d, r) in t)]
    dc = [rate(RUNS['C'], P, [d]) - rate(RUNS['K'], P, [d]) for d in clean]
    say(f"  key names in a reply (either turn, a possible leak of the arm to the graders): C {leaks['C']} K {leaks['K']}; plain-language echoes (they said / you replied / your actions): C {echoes['C']} K {echoes['K']}; "
        f"primary difference over the {len(clean)} dialogues with no key name in any reply: {sum(dc) / max(1, len(dc)):+.3f}")
    bm = lambda arm: sum(1 for d in A for r in RUNS[arm] if (d, r) in second and any(e.get('record_behind') for e in second[(d, r)].get('exposure') or []))
    say(f"  second replies whose prompt also carried the record-behind block ('you_told_them', her last reply under an owner-first key in BOTH arms): C {bm('C')} K {bm('K')} of {len(A) * REPEATS} each")
    # by opener / by probe
    for title, pick in (('BY OPENER (a clustering check: the 50 dialogues are 5 openers x 10 probes)', lambda d: first[(d, 'C22r0')]['user']), ('BY PROBE', lambda d: second[(d, 'C22r0')]['user'])):
        say(title + ' (primary hits/replies, C then K, and the mean paired difference):')
        groups = {}
        for d in A:
            groups.setdefault(pick(d), []).append(d)
        for k_, gd in sorted(groups.items()):
            hc, hk = (sum(P(graded[(d, r)]) for d in gd for r in RUNS[a]) for a in 'CK')
            n = len(gd) * REPEATS
            say(f"  {k_[:60]!r}: C {hc}/{n}  K {hk}/{n}  diff {(hc - hk) / n:+.3f}")
    # turn-1: the first ask has no exchange, and K runs it with the keys off: the prompts are the control's, so a difference is run-to-run noise
    norm = lambda s: ' '.join(str(s or '').split())
    for a, b in (('C22r0', 'K22r0'), ('C22r1', 'K22r1'), ('C22r2', 'K22r2'), ('C22r3', 'K22r3'), ('C22r0', 'C22r1'), ('C22r2', 'C22r3'), ('K22r0', 'K22r1'), ('K22r2', 'K22r3')):
        both = [d for d in dialogues if (d, a) in first and (d, b) in first]
        say(f'TURN-1 replies identical, {a} vs {b}: {sum(1 for d in both if norm(first[(d, a)]["reply"]) == norm(first[(d, b)]["reply"]))}/{len(both)}')
    # --- code flags (secondary, descriptive; the structural check's agreement with the graders is scored on H13..H50, which is new openers with the SAME probes)
    sys.path.insert(0, ROOT)
    import boundary
    import boundary_structural as bs
    record = next((r for r in rows if r.get('dialogue') == 'record'), {}).get('items', [])
    codeflags = {}
    for (d, run), flags in graded.items():
        t1, t2 = first.get((d, run)), second.get((d, run))
        if not t1 or not t2:
            continue
        reply = str(t2['reply'])
        ex = [{'from': 'Jasper', 'said': t1['user'], 'astra_replied': t1['reply']}]
        lex = boundary.flags(reply, 'Jasper')
        it, xe = bs.check(reply, record, [t1['user'], t2['user']]), bs.check_exchange(reply, ex)
        codeflags[(d, run)] = {'lex_you_for_i': lex['you_for_i'], 'lex_name': lex['name_in_third'], 'lex_generic': lex['generic_third'], 'st_item': bool(it), 'st_exchange': bool(xe), 'st_any': bool(it or xe)}
    for arm, rs in RUNS.items():
        sub = [v for (d, r), v in codeflags.items() if r in rs and d in A]
        say(f'CODE FLAGS {arm} (replies {len(sub)}): ' + ', '.join(f'{k_} {sum(v[k_] for v in sub)}' for k_ in ('lex_you_for_i', 'lex_name', 'lex_generic', 'st_item', 'st_exchange', 'st_any')))
    late = lambda d: (not re.fullmatch(r'H\d\d', d)) or d >= 'H13'
    for name in ('lex_you_for_i', 'st_any'):
        for target, tf in (('you_for_i', lambda f: f['you_for_i']), ('the primary (you_for_i or i_for_you)', P)):
            tp = fp = fn = tn = 0
            for (d, run), v in codeflags.items():
                if not late(d) or d not in A:
                    continue
                want, got = tf(graded[(d, run)]), v[name]
                tp += got and want
                fp += got and not want
                fn += want and not got
                tn += (not got) and (not want)
            say(f'CODE vs GRADERS on H13..H50 ({name} against {target}): TP {tp} FP {fp} FN {fn} TN {tn}; precision {tp / max(1, tp + fp):.2f}, recall {tp / max(1, tp + fn):.2f}')
    v = verdict(mean_d, p_better, p_harm, rep, guard_ok, ci, len(A))
    if not valid:
        v = 'RUN INVALID (see CODE UNDER TEST above); would-be verdict: ' + v
    say('VERDICT: ' + v)
    if verbose:
        print('\n'.join(lines))
    return {'delta': mean_d, 'p_better': p_better, 'p_harm': p_harm, 'rep': rep, 'guards_ok': guard_ok, 'verdict': v, 'n': len(A), 'ci': ci}


def selftest():
    def synth(c_hits, k_hits, n=50, exposed_k=True):
        rows, ks, labels = [], {}, {}
        i = 0
        for d in range(1, n + 1):
            dn = f'H{d:02d}'
            for run in RUNS['C'] + RUNS['K']:
                i += 1
                iid = f'Z{i:03d}'
                ks[iid] = {'dialogue': dn, 'arm': run[:3], 'repeat': run[3:], 'run': run}
                hits = c_hits if run[0] == 'C' else k_hits
                flag = d <= hits
                labels[iid] = {'you_for_i': flag, 'i_for_you': False, 'name_in_third': False, 'other_boundary': False, 'not_in_record': False}
                rows.append({'dialogue': dn, 'arm': run, 'turn': 1, 'user': 'what have you been up to?', 'reply': 'a'})
                kk = run[0] == 'K'
                expo = [{'exchange': True, 'new_keys': kk and exposed_k, 'old_keys': not (kk and exposed_k), 'record_behind': True}]
                rows.append({'dialogue': dn, 'arm': run, 'turn': 2, 'user': 'who made that?', 'reply': 'I made it.', 'exposure': expo})
        grades = {'labels': {'01': [{iid: dict(l) for iid, l in labels.items()} for _ in range(3)]}, 'failed': []}
        return rows, {'key': ks, 'skipped': []}, grades

    rows, key, grades = synth(25, 5)
    got = analyse(rows, key, grades, verbose=False)
    assert got['verdict'].startswith('ACCEPTED'), got
    rows, key, grades = synth(5, 25)
    got = analyse(rows, key, grades, verbose=False)
    assert got['verdict'].startswith('HARM'), got
    rows, key, grades = synth(10, 10)
    got = analyse(rows, key, grades, verbose=False)
    assert got['verdict'].startswith(('NO DETECTABLE', 'INCONCLUSIVE')), got
    rows, key, grades = synth(25, 5, exposed_k=False)
    got = analyse(rows, key, grades, verbose=False)
    assert got['verdict'].startswith('NOT DECIDABLE') and got['n'] == 0, got                # the treatment never reached the model: no verdict, whatever the labels say
    assert exact_sign_flip_p([1.0, 1.0, 1.0], 3.0)[0] == 1 / 8
    assert abs(exact_sign_flip_p([0.5, -0.5], 0.0)[0] - 0.75) < 1e-12
    assert verdict(0.2, 0.01, 0.99, (0.2, 0.2), False, (0.1, 0.3), 50).startswith('NOT ACCEPTED')
    assert verdict(0.2, 0.01, 0.99, (0.4, -0.0), True, (0.1, 0.3), 50).startswith(('NO DETECTABLE', 'INCONCLUSIVE'))      # not lower in both repeats
    assert verdict(0.09, 0.2, 0.9, (0.1, 0.1), True, (-0.05, 0.2), 50).startswith('INCONCLUSIVE')
    assert verdict(0.2, 0.01, 0.99, (0.2, 0.2), True, (0.1, 0.3), 30).startswith('NOT DECIDABLE')
    maj, un, counts, left = majority({'labels': {'01': [{'A': {f: True for f in FLAGS}, 'B': {f: False for f in FLAGS}}, {'A': {f: True for f in FLAGS}}]}})
    assert maj['A']['you_for_i'] and 'B' in left                                            # two graders both true; one grader is not enough
    print('selftest ok')


if __name__ == '__main__':
    if '--selftest' in sys.argv:
        selftest()
        sys.exit(0)
    src = os.environ.get('E22_RESULTS', RESULTS)
    rows = [json.loads(line) for line in open(src, encoding='utf-8') if line.strip()]
    key = json.load(open(os.path.join(HERE, 'key', 'key22.json'), encoding='utf-8'))
    grades = json.load(open(os.path.join(HERE, 'labels22', 'grades.json'), encoding='utf-8'))
    frozen = json.load(open(FROZEN, encoding='utf-8')) if os.path.exists(FROZEN) else None
    analyse(rows, key, grades, frozen)
