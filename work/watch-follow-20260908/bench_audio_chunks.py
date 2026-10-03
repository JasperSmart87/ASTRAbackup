"""Capture selected application audio once; compare ASR on the same PCM."""
import json
import sys
import time
import wave
from pathlib import Path
from unittest.mock import patch
import threading

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
FOLDER=Path(__file__).parent
import numpy as np
from process_audio import ProcessAudioStream
import watch_hear as wh
from watch_law import to_whisper_pcm

path=FOLDER/'audio-chunks-source.wav'
if not path.exists():
    with ProcessAudioStream(724572) as stream:
        started=time.time(); raw=[]
        for _ in range(int(stream.rate/1024*24)):
            raw.append(stream.read(1024))
        with wave.open(str(path),'wb') as output:
            output.setparams((2,2,48000,0,'NONE','not compressed'))
            output.writeframes(b''.join(raw))
        (FOLDER/'audio-chunks-source.json').write_text(json.dumps(
            {'started':started,'source':stream.source,'duration_s':len(raw)*1024/48000},indent=2))

with wave.open(str(path),'rb') as audio:
    rate=audio.getframerate(); channels=audio.getnchannels()
    original=audio.readframes(audio.getnframes())
    duration=audio.getnframes()/rate
# A synthetic silent tail flushes the last real phrase. It is never transcribed
# as new speech; its only role is ending the finite replay through capture code.
original += bytes(int(rate)*channels*2)

class Replay:
    def __init__(self): self.position=0
    def read(self,frames,**kwargs):
        end=self.position+frames*channels*2
        result=original[self.position:end]
        self.position=end
        if len(result)!=frames*channels*2: raise EOFError('Replay complete')
        return result

from faster_whisper import WhisperModel
model=WhisperModel('base',device='cpu',compute_type='int8',cpu_threads=2,local_files_only=True)
results=[]
for seconds in (4,8):
    replay=Replay(); segments=[]
    def enqueue(parts,sample_rate,*args):
        segments.append((np.concatenate(parts), replay.position/(channels*2*rate)))
    with patch.object(wh,'MAX_S',seconds),patch.object(wh,'_enqueue',enqueue):
        wh._capture(replay,rate,channels,threading.Event(),None,{'excludes_astra':True})
    rows=[]
    for pcm,end in segments:
        x,_=to_whisper_pcm(pcm,rate); started=time.perf_counter()
        output,info=model.transcribe(x,language='en',beam_size=1,condition_on_previous_text=False,vad_filter=True)
        text=' '.join(segment.text for segment in output).strip()
        row={'start_s':round(end-len(pcm)/rate,3),'end_s':round(min(end,duration),3),
             'transcribe_s':time.perf_counter()-started,'text':text}
        rows.append(row);print(json.dumps({'max_s':seconds,**row}),flush=True)
    results.append({'max_s':seconds,'duration_s':duration,'clips':rows})
    (FOLDER/'audio-chunks-bench.json').write_text(json.dumps(results,indent=2))
