import json
from pathlib import Path
import sys
import time
import urllib.request

sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
import body_sense

folder=Path(__file__).parent
prefix=sys.argv[1]
question=sys.argv[2]
before=body_sense.read()
started=time.time()
(folder/(prefix+'-before.json')).write_text(json.dumps(before,indent=2),encoding='utf-8')
request=urllib.request.Request('http://127.0.0.1:5000/chat',
    data=json.dumps({'text':question,'speaker':'Codex','speaker_kind':'agent','lipsync':True}).encode(),
    headers={'Content-Type':'application/json'})
with urllib.request.urlopen(request,timeout=240) as response:
    result=json.load(response)
record={'question':question,'started':started,'elapsed_s':time.time()-started,
        'result':result,'after':body_sense.read()}
(folder/(prefix+'-reply.json')).write_text(json.dumps(record,indent=2),encoding='utf-8')
print(json.dumps(record),flush=True)
