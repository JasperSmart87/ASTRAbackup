import json
import time
import urllib.request
from pathlib import Path

root = Path(__file__).resolve().parents[2]
folder = Path(__file__).parent
deadline = time.monotonic() + 75
while time.monotonic() < deadline:
    try:
        session = json.loads((root / 'watch_session.json').read_text(encoding='utf-8'))
        if len(session.get('looks', [])) >= 2 and session.get('heard'):
            break
    except (OSError, ValueError):
        session = {}
    time.sleep(2)
else:
    print('Sensory readiness deadline reached.', flush=True)
(folder / 'before-reply.json').write_text(json.dumps(session, indent=2), encoding='utf-8')
print(json.dumps({'looks':len(session.get('looks', [])), 'heard':len(session.get('heard', []))}), flush=True)
question = 'Watch test: Is an audio transcript available right now? Name the main visible object in your latest image observation. Do not infer whether that audio belongs to the visible person.'
request = urllib.request.Request('http://127.0.0.1:5000/chat',
    data=json.dumps({'text':question, 'speaker':'Codex', 'speaker_kind':'agent', 'lipsync':True}).encode(),
    headers={'Content-Type':'application/json'})
started = time.time()
with urllib.request.urlopen(request, timeout=180) as response:
    result = json.load(response)
record = {'started':started, 'elapsed_s':time.time()-started, 'question':question, 'result':result}
(folder / 'reply.json').write_text(json.dumps(record, indent=2), encoding='utf-8')
print(json.dumps(record), flush=True)
