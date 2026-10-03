import json,sys
from pathlib import Path
folder=Path(__file__).parent;prefix=sys.argv[1]
reply=json.loads((folder/(prefix+'-reply.json')).read_text())
events=[]
for line in Path('response_timing.jsonl').read_text().splitlines():
    try:events.append(json.loads(line))
    except ValueError:pass
chat=next(e for e in events if e['stage']=='http.chat' and e['at']>=reply['started']
          and e['at']<reply['started']+reply['elapsed_s']+2)
events=[e for e in events if e.get('trace')==chat['trace']]
def first(stage):
    return next((round(e['at']-reply['started'],3) for e in events if e['stage']==stage),None)
result={'reply_s':reply['elapsed_s'],'first_sentence_s':first('speech.sentence_ready'),
        'first_audio_s':first('speech.playback_started'),
        'completion':reply['result'].get('speech_completion'),
        'gpu_wait_ms':[e['elapsed_ms'] for e in events if e['stage']=='gpu.queue_wait'],
        'synthesis_ms':[e['elapsed_ms'] for e in events if e['stage']=='speech.synthesis']}
(folder/(prefix+'-timing.json')).write_text(json.dumps(result,indent=2))
print(json.dumps(result))
