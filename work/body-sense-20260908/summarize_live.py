"""Read saved native trials and timing logs. No model or body commands."""
import collections
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import turn_journal
import recovery_memory

prefix = sys.argv[1]
folder = Path(__file__).parent
cycle = json.loads((folder / (prefix + '-cycle.json')).read_text())
journal = next(row for row in turn_journal.recent(100)
               if row['at'] >= cycle['started'] and row['request'] == cycle['question'])
(folder / (prefix + '-journal.json')).write_text(json.dumps(journal, indent=2))
rest_ids = {r.get('result', {}).get('recovery_record_id') for r in journal['receipts']}
recovery = [row for row in recovery_memory.recent(8) if row['id'] in rest_ids]
(folder / (prefix + '-recovery.json')).write_text(json.dumps(recovery, indent=2))
timings = [json.loads(line) for line in (ROOT / 'response_timing.jsonl').read_text().splitlines()]
end = cycle['started'] + cycle['reply']['elapsed_s']
root = min((r for r in timings if r['stage'] == 'http.chat' and r['at'] >= cycle['started']),
           key=lambda r: abs(r['at'] - end))
rows = [r for r in timings if r.get('trace') == root['trace']]
stages = collections.defaultdict(list)
for row in rows:
    stages[row['stage']].append(row)
summary = {
    'trace': root['trace'], 'text_elapsed_s': cycle['reply']['elapsed_s'],
    'response': journal['response'], 'speech_completion': journal.get('speech_completion'),
    'actions': [{'tool': r.get('arguments', r.get('call')), 'success': r.get('success'),
                 'error': r.get('error')} for r in journal['receipts']],
    'timing': {stage: {'count': len(items),
        'total_ms': round(sum(r.get('elapsed_ms', 0) for r in items), 2),
        'first_since_start_ms': items[0].get('since_start_ms'),
        'last_since_start_ms': items[-1].get('since_start_ms')}
        for stage, items in stages.items()},
    'model_calls': [r for r in rows if r['stage'] == 'model.generate'],
    'observed_publishers': sorted({s['body']['skeletal'].get('publisher_id')
        for s in cycle['samples'] if s['body']['skeletal'].get('publisher_id')}),
    'skeletal_unavailable_samples': sum(not s['body']['skeletal']['available'] for s in cycle['samples']),
}
(folder / (prefix + '-summary.json')).write_text(json.dumps(summary, indent=2))
print(json.dumps({key: summary[key] for key in ('text_elapsed_s', 'speech_completion', 'actions',
      'observed_publishers', 'skeletal_unavailable_samples')}, indent=2))
