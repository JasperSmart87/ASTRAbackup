"""Withdraw the one audit contradicted by body50's saved native reply."""
import json
from pathlib import Path
import sys

folder = Path(__file__).resolve().parent
sys.path.insert(0, str(folder.parents[1]))
import claim_check

trial = json.loads((folder / 'body50-reply.json').read_text(encoding='utf-8'))
assert 'between the lower and upper bounds' in trial['result']['response']
assert not any(c['channel'] == 'effort' for c in claim_check.find_claims(trial['result']['response']))
rows = [r for r in claim_check._ledger_rows()
        if trial['started'] <= r.get('at', 0) <= trial['started'] + trial['elapsed_s'] + 1
        and r.get('channel') == 'effort' and r.get('direction') == 'low'
        and r.get('verdict') == 'contradicted']
assert len(rows) == 1, 'Require one exact audit match.'
identity = claim_check.record_id(rows[0])
changed = claim_check.retract(identity,
    'The reply described a scale reference, not low effort. Current effort 0.407 was correctly described as between bounds.',
    str(folder / 'body50-journal.json'))
record = {'original': rows[0], 'id': identity, 'correction_appended': changed,
          'still_used_for_feedback': any(claim_check.record_id(r) == identity for r in claim_check._active_ledger_rows())}
(folder / 'body50-audit-correction.json').write_text(json.dumps(record, indent=2), encoding='utf-8')
print(json.dumps(record))
