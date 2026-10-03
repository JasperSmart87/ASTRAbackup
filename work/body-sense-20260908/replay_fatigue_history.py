"""Replay saved renderer observations into an isolated recorder, never live state."""
import json
from pathlib import Path
import sys
import tempfile

folder=Path(__file__).resolve().parent
sys.path.insert(0,str(folder.parents[1]))
import recovery_memory as memory

source=json.loads((folder/'body54-recovery-observations.json').read_text(encoding='utf-8'))
episodes=[r['episode'] for r in source['observations'] if r.get('episode')]
first, final=episodes[0], episodes[-1]
state={'asleep':True,'asleep_at':first['started_at'],'chosen_until':first['planned_until'],'rest_reason':'Saved-data replay'}

def body(sample):
    return {'skeletal':{'available':True,'sampled_at':sample['at'],'publisher_id':sample['publisher_id'],
                       'learning':{'measurement_version':sample['measurement_version']},
                       'posture':{'name':sample['posture']},'fatigue':sample['fatigue_reported']},
            'internal':{'available':True,'sampled_at':sample['at'],'publisher_id':sample['publisher_id'],
                        'levels':{'energy':sample['energy']}}}

with tempfile.TemporaryDirectory() as temporary:
    memory.PATH=Path(temporary)/'recovery.sqlite3'
    memory.start(state,body(first['baseline']),now=first['started_at'])
    samples={r['latest']['at']:r['latest'] for r in episodes if r.get('latest')}
    for stamp,sample in sorted(samples.items()):
        memory.observe(body(sample),state,now=stamp)
    memory.observe({}, {}, now=final['planned_until']+1)
    result=memory.recent(now=final['planned_until']+2)[0]
    model=memory.model_view([result])[0]
assert result['energy_change']==.68
assert result['latest']['fatigue_reported']=={}
for joint in ('leftShoulder','rightShoulder'):
    reading=result['fatigue_observations'][joint]
    assert reading['last_observed']==.0313 and reading['delta_from_baseline']==-.9687
    assert not reading['in_latest_sample']
output={'source_episode':first['id'],'isolated_replay':True,'record':result,'model_view':model}
(folder/'body54-fatigue-replay.json').write_text(json.dumps(output,indent=2),encoding='utf-8')
print(json.dumps({'unique_samples':len(samples),'energy_change':result['energy_change'],
                  'shoulder':result['fatigue_observations']['leftShoulder']}))
