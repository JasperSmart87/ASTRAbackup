import json
import time
import urllib.request
from pathlib import Path

OUT = Path(__file__).parent
BASE = 'http://127.0.0.1:5000'

def get(path):
    return json.load(urllib.request.urlopen(BASE+path, timeout=15))

cases = [
    ('arithmetic', 'Test question: a shop starts with 120 items, sells two fifths of them, receives 24, then discards one quarter of the stock now present. How many items remain?', 72),
    ('logic', 'Test question: all merins are silver. No silver object is wooden. Some merins are round. Does it follow that some round objects are not wooden? Explain briefly.', 'entailed'),
    ('new_rule', 'Test question: define p dax q as 2*p + q*q. What is (3 dax 2) dax (1 dax 3)?', 141),
    ('speech', 'Explain why a remembered observation can become wrong. Give one everyday example and explain how to check it.', None),
]
(OUT/'before.json').write_text(json.dumps({'activities':get('/api/activities'),'world':get('/api/world')},indent=2),encoding='utf-8')
for name, question, expected in cases:
    request = {'text':question, 'lipsync':True}
    start = time.time()
    print(json.dumps({'started':name,'at':start}),flush=True)
    try:
        response = json.load(urllib.request.urlopen(urllib.request.Request(BASE+'/chat',
            data=json.dumps(request).encode(),headers={'Content-Type':'application/json'}),timeout=300))
    except Exception as error:
        (OUT/(name+'-error.json')).write_text(json.dumps({'error':str(error),'request':request}),encoding='utf-8')
        raise  # Do not retry a still-running server request.
    elapsed = time.time()-start
    status = get('/api/daily/status')
    turns = [t for t in status['turns'] if t.get('request') == question and t.get('at',0) >= start-2]
    row = {'request':request,'expected':expected,'response':response,'seconds':round(elapsed,2),'turns':turns}
    (OUT/(name+'.json')).write_text(json.dumps(row,indent=2),encoding='utf-8')
    print(json.dumps({'case':name,'response':response,'seconds':round(elapsed,2)}),flush=True)
(OUT/'after.json').write_text(json.dumps({'activities':get('/api/activities'),'world':get('/api/world')},indent=2),encoding='utf-8')
