"""Save timings for a native trial and report actual overlap with index work."""
import json
from pathlib import Path
import sys

folder = Path(__file__).resolve().parent
root = folder.parents[1]
prefix = sys.argv[1]
trial = json.loads((folder / (prefix + '-reply.json')).read_text(encoding='utf-8'))
rows = [json.loads(line) for line in (root / 'response_timing.jsonl').read_text(encoding='utf-8').splitlines() if line.strip()]
persist = next(row for row in rows if row['at'] >= trial['started'] and row['stage'] == 'chat.persist')
trace = persist['trace']
selected = [row for row in rows if row.get('trace') == trace]
start = persist['at'] - persist['elapsed_ms'] / 1000
indexes = [row for row in rows if row['stage'].startswith('memory.index_')
           and row['at'] >= start and row['at'] - row['elapsed_ms'] / 1000 <= persist['at']]
output = {'http_s': trial['elapsed_s'], 'trace': trace, 'incoming_persist': persist,
          'index_overlap': indexes, 'events': selected}
(folder / (prefix + '-timing.json')).write_text(json.dumps(output, indent=2), encoding='utf-8')
print(json.dumps({**{k: v for k, v in output.items() if k != 'events'},
                  'stages': [{k: r[k] for k in ('stage','elapsed_ms','since_start_ms') if k in r}
                             for r in selected if r['stage'] in ('memory.capture_lock_wait','memory.capture_write',
                             'conversation.archive','person.encounter','chat.persist','speech.playback_started',
                             'conversation.completion','speech.delivery')]}))
