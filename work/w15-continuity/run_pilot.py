"""W15 pilot: a sealed mechanical protocol and one bounded observational window on her live process."""
import json, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import pilot as pl
import continuity_ledger

OUT = Path(__file__).parent
WINDOW_S = 600.0
proto = pl.seal_protocol(
    endpoints=[
        {'name': 'pulse_alive', 'measure': 'shadow pulse ticks between consecutive samples', 'success_rule': 'ticks strictly increase in every consecutive pair of successful samples'},
        {'name': 'ledger_advances', 'measure': 'continuity ledger state_revision between consecutive samples', 'success_rule': 'revision never decreases; increases at least once in the window'},
        {'name': 'probes_ok', 'measure': 'model and chroma probe status per sample', 'success_rule': 'no sample shows stalled or error'},
        {'name': 'pulse_errors', 'measure': 'ledger_errors and probe_timeouts counters', 'success_rule': 'both stay at their first-sample value'},
        {'name': 'fetch_reliability', 'measure': 'state route fetch success', 'success_rule': 'no failed fetch in the window'},
    ],
    sample_design={'episodes': 1, 'conditions': ['live_canonical'], 'window_s': WINDOW_S, 'interval_s': 30.0,
                   'note': 'one observational episode on the live canonical instance; frames inside it are collapsed'},
    exclusions=['process restarted mid-episode', 'fewer than 5 successful samples'],
    analysis={'within_episode': 'last', 'test': 'rule per endpoint over the ordered samples; no significance test on one episode'},
    owner='claude on behalf of jasper', now=time.time())
(OUT / 'protocol.json').write_text(json.dumps(proto, indent=2, default=str), encoding='utf-8')
print('sealed', proto['protocol_id'], proto['hash'][:12], flush=True)

reg = pl.Registry(proto)
ep = 'live-window-1'
reg.attempt(ep, condition='live_canonical', started_at=time.time())
win = pl.observe_window(seconds=WINDOW_S, interval_s=30.0)
(OUT / 'window.json').write_text(json.dumps(win, indent=2, default=str), encoding='utf-8')
oks = [s for s in win['samples'] if s['ok']]
for s in win['samples']:
    reg.add_sample(ep, s)
trace = [f"state@{round(s['at'])}" for s in win['samples']]
if len(oks) < 5:
    reg.exclude(ep, rule='fewer than 5 successful samples')
elif any(s.get('ticks') is not None and s['ticks'] < 30 for s in oks[1:]) and False:
    pass
else:
    pairs = list(zip(oks, oks[1:]))
    results = {
        'pulse_alive': {'pass': all(b['ticks'] > a['ticks'] for a, b in pairs if a['ticks'] is not None and b['ticks'] is not None), 'first': oks[0]['ticks'], 'last': oks[-1]['ticks']},
        'ledger_advances': {'pass': all(b['ledger_revision'] >= a['ledger_revision'] for a, b in pairs) and oks[-1]['ledger_revision'] > oks[0]['ledger_revision'],
                            'first': oks[0]['ledger_revision'], 'last': oks[-1]['ledger_revision']},
        'probes_ok': {'pass': all(all(v == 'ok' for v in s['probes'].values()) for s in oks), 'statuses': sorted({v for s in oks for v in s['probes'].values()})},
        'pulse_errors': {'pass': all(s['ledger_errors'] == oks[0]['ledger_errors'] and s['probe_timeouts'] == oks[0]['probe_timeouts'] for s in oks),
                         'ledger_errors': oks[-1]['ledger_errors'], 'probe_timeouts': oks[-1]['probe_timeouts']},
        'fetch_reliability': {'pass': win['fetch_failures'] == 0, 'failures': win['fetch_failures'], 'samples': win['sample_count']},
    }
    reg.complete(ep, outcome={k: (1 if v['pass'] else 0) for k, v in results.items()}, trace=trace)
    mech = []
    for k, v in results.items():
        mech.append({'claim': f"{k}: {proto['endpoints'][[e['name'] for e in proto['endpoints']].index(k)]['success_rule']}",
                     'finding': 'positive' if v['pass'] else 'negative', 'evidence': v, 'trace': trace})
    health_labels = sorted({f"{k}={v}" for s in oks for k, v in s['health'].items()})
    mech.append({'claim': 'health labels seen during the window (fresh checks, not remembered pids)', 'finding': 'ambiguous',
                 'evidence': health_labels, 'trace': trace})
    tick_max = max((s.get('tick_wall_ms_max') or 0) for s in oks)
    mech.append({'claim': f'pulse tick wall time max {tick_max} ms against the 50 ms target', 'finding': 'positive' if tick_max <= 50 else 'negative',
                 'evidence': {'tick_wall_ms_max': tick_max}, 'trace': trace})
    dev = [{'claim': 'body packets are now their own ledger events (the pre-restart process counted 53 of 54 as duplicates of the first)',
            'finding': 'positive' if (oks[-1]['ledger_revision'] - oks[0]['ledger_revision']) > 0 else 'ambiguous',
            'evidence': {'earlier_process_duplicates': 53, 'earlier_process_appended': 55, 'this_window_revision_change': oks[-1]['ledger_revision'] - oks[0]['ledger_revision']},
            'trace': ['work/w04-continuity/W04_completion.md', 'commit 57ba511'] + trace[:2]}]
    rep = pl.report(reg, endpoints_results={k: reg.episode_level(k) for k in results},
                    mechanical=mech, native=[{'claim': 'no native trial was run in this pilot', 'finding': 'not_run', 'trace': ['this record']}],
                    developmental=dev, not_run=['held-out native trials (sealed prompts to her)', 'multi-day longitudinal period', 'ablated condition'])
    (OUT / 'pilot_report.json').write_text(json.dumps(rep, indent=2, default=str), encoding='utf-8')
    print(json.dumps({k: v['pass'] for k, v in results.items()}), 'samples', win['sample_count'], 'failures', win['fetch_failures'], flush=True)
print('denominators', json.dumps(reg.denominators()), flush=True)
