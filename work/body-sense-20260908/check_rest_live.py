"""Observe a native rest request. This script does not set body signals or rest state."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
import time
import urllib.request

root=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(root))
import body_sense

folder=Path(__file__).parent
prefix=sys.argv[1]
question='Start one minute of rest now. Use read_body once to check your posture after requesting rest. Report only what is confirmed so far. A saved timer is not completed recovery.'
if len(sys.argv)>2:
    question=sys.argv[2]
started=time.time()

def request():
    req=urllib.request.Request('http://127.0.0.1:5000/chat',
        data=json.dumps({'text':question,'speaker':'Codex','speaker_kind':'agent','lipsync':True}).encode(),
        headers={'Content-Type':'application/json'})
    with urllib.request.urlopen(req,timeout=240) as response:
        return {'result':json.load(response),'elapsed_s':time.time()-started}

samples=[]
with ThreadPoolExecutor(max_workers=1) as pool:
    future=pool.submit(request)
    deadline=started+95
    next_notice=started
    while time.time()<deadline:
        now=time.time()
        try:
            rest=json.loads((root/'chosen_rest.json').read_text(encoding='utf-8'))
        except (OSError,ValueError):
            rest=None
        if rest and rest.get('asleep_at',0)>=started:
            deadline=min(started+180,max(deadline,rest.get('chosen_until',0)+15))
        body=body_sense.read()
        samples.append({'at':now,'body':body,'rest_timer':rest})
        record={'question':question,'started':started,'samples':samples,
                'reply':future.result() if future.done() else None}
        (folder/(prefix+'.json')).write_text(json.dumps(record,indent=2),encoding='utf-8')
        if now>=next_notice:
            s=body['skeletal']
            print(json.dumps({'elapsed':round(now-started,1),'posture':s.get('posture',{}).get('name'),
                'version':s.get('learning',{}).get('measurement_version'),
                'fatigue_max':max(s.get('fatigue',{}).values(),default=None),
                'energy':body['internal'].get('levels',{}).get('energy'),
                'reply_done':future.done()}),flush=True)
            next_notice=now+15
        time.sleep(2)
    record['reply']=future.result()
    (folder/(prefix+'.json')).write_text(json.dumps(record,indent=2),encoding='utf-8')
    print(json.dumps({'complete':True,'samples':len(samples),'reply':record['reply']}),flush=True)
