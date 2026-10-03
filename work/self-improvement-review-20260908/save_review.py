"""Archive the superseded diagnostic and record its reviewed replacement."""
import json
import os
import sys
from pathlib import Path
from datetime import datetime, timezone

root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root))
from threshold_audit import check_subject_overlap

work = Path(__file__).parent
paths = [root / 'threshold_audit.json', root / 'tools/whitelist_requests.txt',
         root / 'tools/self_mod_reviews.json']
originals = {p: p.read_bytes() if p.exists() else None for p in paths}
for p, data in originals.items():
    if data is not None:
        backup = work / (p.name + '.before')
        if not backup.exists():
            backup.write_bytes(data)
finding = check_subject_overlap()
assert finding['verdict'] == 'holds', finding
assert finding['current'] == 0.4
finding.update(
    reviewed_at=datetime.now(timezone.utc).isoformat(),
    review_title='Repeat-question audit corrected',
    review_summary=(
        'The audit used different rules from the live check. With the rules aligned, '
        f"0.4 blocks {finding['rests_repeats']:.0%} of follow-ups and "
        f"{finding['rests_new_subjects']:.0%} of root questions. The earlier warning is withdrawn."),
    action='No setting or permission change is needed. Review examples labelled by meaning before any later tuning.',
    previous_verdict='MEASURE CANNOT SEPARATE',
)
audit = json.loads(originals[paths[0]])
audit['findings'] = [finding if f.get('name') == finding['name'] else f for f in audit['findings']]
blocks = [b.strip() for b in originals[paths[1]].decode('utf-8').split('---') if b.strip()]
remaining = [b for b in blocks if not (b.startswith('THRESHOLD HER OWN DATA CANNOT DEFEND')
             and 'body_questions_subject_overlap' in b)]
assert len(blocks) - len(remaining) == 1
reviews = json.loads(originals[paths[2]]) if originals[paths[2]] else []
reviews.append(finding)
outputs = [json.dumps(audit, indent=2), '\n---\n'.join(remaining) + ('\n---\n' if remaining else ''),
           json.dumps(reviews, indent=2)]
for p in paths:
    assert (p.read_bytes() if p.exists() else None) == originals[p], f'{p} changed; stop'
for p, content in zip(paths, outputs):
    temp = p.with_suffix(p.suffix + '.review-tmp')
    temp.write_text(content, encoding='utf-8')
    os.replace(temp, p)
(work / 'current-audit.json').write_text(json.dumps(finding, indent=2), encoding='utf-8')
print(json.dumps(finding, indent=2))
