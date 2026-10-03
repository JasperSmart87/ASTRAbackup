import json, time, urllib.request, sys
from pathlib import Path
root=Path(__file__).resolve().parents[2]; folder=Path(__file__).parent
prefix=sys.argv[1] if len(sys.argv)>1 else 'live2'
def call(path,data=None):
    request=urllib.request.Request('http://127.0.0.1:5000'+path,
        data=json.dumps(data).encode() if data is not None else None,
        headers={'Content-Type':'application/json'})
    with urllib.request.urlopen(request,timeout=180) as response:return json.load(response)
deadline=time.monotonic()+120
while time.monotonic()<deadline:
    try:
        call('/api/watch');break
    except Exception:time.sleep(3)
start=time.time(); print(json.dumps(call('/api/watch',{'on':True,'hwnd':724572})),flush=True)
deadline=time.monotonic()+150
while time.monotonic()<deadline:
    try:
        session=json.loads((root/'watch_session.json').read_text(encoding='utf-8'))
        if len(session.get('looks',[]))>=3 and session.get('heard'):break
    except (OSError,ValueError):session={}
    time.sleep(3)
(folder/(prefix+'-before-reply.json')).write_text(json.dumps(session,indent=2),encoding='utf-8')
print(json.dumps({'ready_after_s':time.time()-start,'looks':len(session.get('looks',[])),
                  'heard':len(session.get('heard',[]))}),flush=True)
question=('Watch test: What is happening in the window you are watching? '
          'Briefly describe the recent visible changes and what the speech is discussing. '
          'Be clear about anything the evidence does not establish.')
start=time.time()
result=call('/chat',{'text':question,'speaker':'Codex','speaker_kind':'agent','lipsync':True})
record={'question':question,'started':start,'elapsed_s':time.time()-start,'result':result}
(folder/(prefix+'-reply.json')).write_text(json.dumps(record,indent=2),encoding='utf-8')
print(json.dumps(record),flush=True)
