import json,time,urllib.request,sys
from pathlib import Path
prefix=sys.argv[1]
def call(data=None):
    req=urllib.request.Request('http://127.0.0.1:5000/api/watch',
        data=json.dumps(data).encode() if data is not None else None,
        headers={'Content-Type':'application/json'})
    with urllib.request.urlopen(req,timeout=5) as response:return json.load(response)
for _ in range(40):
    try:call({'on':True,'hwnd':724572});break
    except Exception:time.sleep(2)
for _ in range(60):
    result=call()
    if result.get('desc'):
        Path(__file__).with_name(prefix+'-ready.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
        print(json.dumps(result),flush=True)
        break
    time.sleep(2)
