import json
from pathlib import Path

folder = Path(__file__).parent
reply = json.loads((folder/'playing7-reply.json').read_text())
events = [json.loads(line) for line in Path('response_timing.jsonl').read_text().splitlines()]
events = [e for e in events if e['at'] >= reply['started']]
windows = []
for event in events:
    if event['stage'] == 'speech.audio_playback':
        windows.append((event['at']-event['elapsed_ms']/1000, event['at']))
session = json.loads(Path('watch_session.json').read_text())
overlap = [h for h in session.get('heard', []) if any(
    h['at'] >= start and h['at']-h.get('duration_s', 0) <= end for start,end in windows)]
result = {'playback_windows':windows, 'overlapping_audio':overlap, 'reply':reply['result']['response']}
(folder/'audio-during-speech.json').write_text(json.dumps(result,indent=2))
print(json.dumps(result,indent=2))
