"""Ask a real conversation question just after background vision starts."""
import json, sys, time, runpy
from pathlib import Path
prefix=sys.argv[1] if len(sys.argv)>1 else 'playing9'
started=time.time()
deadline=started+35
found=False
while time.time()<deadline:
    lines=Path('response_timing.jsonl').read_text().splitlines()[-30:]
    for line in lines:
        try:event=json.loads(line)
        except ValueError:continue
        if (event.get('at',0)>started and event.get('stage')=='gpu.queue_wait'
                and event.get('worker')=='vision' and event.get('acquired')):
            found=True;break
    if found:break
    time.sleep(.1)
if not found:raise RuntimeError('No background vision start was observed.')
sys.argv=['test_playing.py',prefix,
    'What is the speaker explaining now? Describe only what you can support from the latest video and audio.']
runpy.run_path(str(Path(__file__).with_name('test_playing.py')),run_name='__main__')
