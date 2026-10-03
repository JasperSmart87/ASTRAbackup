"""Save native command-query receipts without model loading or movement."""
import json
from pathlib import Path
import sys
import urllib.request

folder=Path(__file__).resolve().parent
sys.path.insert(0,str(folder.parents[1]))
import turn_journal
import world_state

prefix=sys.argv[1]
trial=json.loads((folder/(prefix+'-reply.json')).read_text(encoding='utf-8'))
journal=next(row for row in turn_journal.recent(100)
             if row['request']==trial['question'] and row['at']>=trial['started'])
(folder/(prefix+'-journal.json')).write_text(json.dumps(journal,indent=2),encoding='utf-8')
world=json.load(urllib.request.urlopen('http://127.0.0.1:5000/api/world',timeout=5))
(folder/(prefix+'-world-after.json')).write_text(json.dumps(world,indent=2),encoding='utf-8')
print(json.dumps({'elapsed_s':trial['elapsed_s'],'response':trial['result'],
                  'receipts':[{k:r.get(k) for k in ('tool_arguments','result','success','error')}
                              for r in journal['receipts']]}))
