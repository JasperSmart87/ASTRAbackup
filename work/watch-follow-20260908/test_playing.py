import json, sys, time, urllib.request
from pathlib import Path

folder = Path(__file__).parent
prefix = sys.argv[1]
question = sys.argv[2]
def call(path, data=None):
    req = urllib.request.Request('http://127.0.0.1:5000' + path,
        data=json.dumps(data).encode() if data is not None else None,
        headers={'Content-Type':'application/json'})
    with urllib.request.urlopen(req, timeout=120) as response:
        return json.load(response)
before = call('/api/watch')
session = json.loads(Path('watch_session.json').read_text(encoding='utf-8'))
started = time.time()
(folder / (prefix + '-evidence.json')).write_text(
    json.dumps({'at': started, 'status':before, 'session':session}, indent=2), encoding='utf-8')
print(json.dumps(before), flush=True)
result = call('/chat', {'text':question, 'speaker':'Codex', 'speaker_kind':'agent', 'lipsync':True})
record = {'question':question, 'started':started, 'elapsed_s':time.time()-started, 'result':result}
(folder / (prefix + '-reply.json')).write_text(json.dumps(record, indent=2), encoding='utf-8')
print(json.dumps(record), flush=True)
