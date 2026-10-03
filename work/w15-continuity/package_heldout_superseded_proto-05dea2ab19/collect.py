"""Save the evidence for one pilot trial. Usage: collect.py START | X1 [FAILED|INTERRUPTED] | X1-repeat | END"""
import json, sys, time, urllib.request
from pathlib import Path
ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
HERE = Path(__file__).parent
(HERE / 'trials').mkdir(exist_ok=True)
label = sys.argv[1] if len(sys.argv) > 1 else 'START'
mark = sys.argv[2].upper() if len(sys.argv) > 2 else 'OK'
out = {'trial': label, 'mark': mark, 'collected_at': time.time(), 'collected_at_local': time.strftime('%Y-%m-%d %H:%M:%S')}
try:
    with urllib.request.urlopen('http://127.0.0.1:5000/api/continuity/state', timeout=10) as r:
        d = json.load(r)
    out['state'] = {'ledger': d.get('ledger'), 'orientation': d.get('orientation'), 'percepts': d.get('percepts'),
                    'pending_requests': d.get('pending_requests'), 'health': (d.get('health') or {}).get('labels'),
                    'permissions': (d.get('commissioning') or {}).get('permissions'), 'identity': (d.get('pulse') or {}).get('identity'),
                    'speech': d.get('speech')}
except Exception as exc:  # noqa: BLE001
    out['state_error'] = f'{type(exc).__name__}: {exc}'
try:
    import turn_journal, action_outbox
    out['last_turns'] = turn_journal.recent(3)
    out['outbox_recent'] = action_outbox.recent(10)
except Exception as exc:  # noqa: BLE001
    out['journal_error'] = f'{type(exc).__name__}: {exc}'
seal = json.loads((HERE / 'SEAL.json').read_text(encoding='utf-8'))
out['protocol_hash'] = seal['protocol_hash']
path = HERE / 'trials' / f'{label}.json'
path.write_text(json.dumps(out, indent=2, default=str), encoding='utf-8')
print('saved', path.name, 'mark', mark, 'ledger revision', (out.get('state') or {}).get('ledger', {}).get('state_revision'))
