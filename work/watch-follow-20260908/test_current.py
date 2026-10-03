import json,time,urllib.request,sys
from pathlib import Path
folder=Path(__file__).parent
prefix=sys.argv[1] if len(sys.argv)>1 else 'live5'
def call(path,data=None):
    req=urllib.request.Request('http://127.0.0.1:5000'+path,
        data=json.dumps(data).encode() if data is not None else None,
        headers={'Content-Type':'application/json'})
    with urllib.request.urlopen(req,timeout=120) as r:return json.load(r)
for _ in range(30):
    try:call('/api/watch');break
    except Exception:time.sleep(2)
print(json.dumps(call('/api/watch',{'on':True,'hwnd':724572})),flush=True)
start=time.time()
while time.time()-start<120:
    status=call('/api/watch')
    if status.get('desc'):break
    time.sleep(2)
(folder/(prefix+'-before-reply.json')).write_text(json.dumps(status,indent=2),encoding='utf-8')
print(json.dumps(status),flush=True)
question='Watch test: Briefly describe the current view and whether a speech transcript is available. Use only the current evidence.'
start=time.time(); result=call('/chat',{'text':question,'speaker':'Codex','speaker_kind':'agent','lipsync':True})
record={'question':question,'started':start,'elapsed_s':time.time()-start,'result':result}
(folder/(prefix+'-reply.json')).write_text(json.dumps(record,indent=2),encoding='utf-8')
print(json.dumps(record),flush=True)
