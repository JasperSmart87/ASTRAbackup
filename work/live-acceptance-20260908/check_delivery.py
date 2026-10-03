import json
import time
import urllib.request
from pathlib import Path

OUT = Path(__file__).parent
ROOT = OUT.parents[1]
def short_score():
    return json.loads((ROOT/'skills.json').read_text(encoding='utf-8'))['skills']['speak_short']

for _ in range(30):
    try:
        urllib.request.urlopen('http://127.0.0.1:5000/',timeout=2).close()
        break
    except OSError:
        time.sleep(1)
else:
    raise RuntimeError('Server did not restart.')
before = short_score()
question = 'Please explain, in several complete sentences, how to check whether an old observation still applies. Include one example and the limit of checking it later.'
start = time.time()
response = json.load(urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:5000/chat',
    data=json.dumps({'text':question,'lipsync':False}).encode(), headers={'Content-Type':'application/json'}), timeout=300))
after = short_score()
row = {'request':question,'started':start,'response':response,'seconds':round(time.time()-start,2),
       'characters':len(response.get('response','')),'score_before':before,'score_after':after,
       'score_unchanged':before==after}
(OUT/'delivery-fix.json').write_text(json.dumps(row,indent=2),encoding='utf-8')
print(json.dumps({k:v for k,v in row.items() if not k.startswith('score_') or k=='score_unchanged'}),flush=True)
