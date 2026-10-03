"""Apply the user's requested local continuity configuration after real checks."""
import hashlib
import json
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import commissioning
EVIDENCE = ROOT / 'work/w16-continuity'
expected = json.loads((EVIDENCE/'release-source-hashes.json').read_text())
changed = [name for name, digest in expected.items()
           if hashlib.sha256((ROOT/name).read_bytes()).hexdigest() != digest]
if changed:
    raise SystemExit('Source changed since final verification: '+', '.join(changed))
backup = commissioning.backup_now(ROOT/'memory_backups/w16-live-enable-final')
(EVIDENCE/'backup-final.json').write_text(json.dumps(backup, indent=2))
if any(value != 'ok' for value in backup['stores'].values()):
    raise SystemExit('A final backup failed its integrity check.')
baseline = [line.split()[1] for line in
            (ROOT/'work/conversation-integration/failed_now.txt').read_text().splitlines()
            if line.startswith('FAILED ')]
gates = commissioning.gates(baseline_failures=baseline)
(EVIDENCE/'gates-final.json').write_text(json.dumps(gates, indent=2))
if not gates['passed']:
    raise SystemExit('Enablement refused: '+', '.join(gates['failed']))
result = commissioning.enable('bounded_autonomy',
    by='Jasper (explicit request, implemented through Codex)',
    gates_result=gates, configuration_id=gates['configuration_id'])
result['authorization'] = 'then do what you need to, make it happen please'
result['source_hashes'] = expected
(EVIDENCE/'enablement.json').write_text(json.dumps(result, indent=2))
print(json.dumps({k:v for k,v in result.items() if k != 'source_hashes'}, indent=2))
