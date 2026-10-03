"""Send a real request to Astra and retain the response with store state."""
import json
import sys
import time
import urllib.request
from pathlib import Path

base = 'http://127.0.0.1:5000'
for _ in range(30):
    try:
        urllib.request.urlopen(base, timeout=2).close()
        break
    except OSError:
        time.sleep(1)
started = time.time()
request = {'text': sys.argv[1], 'lipsync': False}
if len(sys.argv) > 2:
    request['speaker'] = sys.argv[2]
response = json.load(urllib.request.urlopen(urllib.request.Request(
    base + '/chat', data=json.dumps(request).encode(), headers={'Content-Type': 'application/json'}), timeout=300))
activities = json.load(urllib.request.urlopen(base + '/api/activities'))
row = {'at': started, 'request': request, 'response': response,
       'seconds': round(time.time()-started, 2), 'store': activities}
with Path(__file__).with_name('live-probes.jsonl').open('a', encoding='utf-8') as stream:
    stream.write(json.dumps(row) + '\n')
print(json.dumps(row, indent=2), flush=True)
