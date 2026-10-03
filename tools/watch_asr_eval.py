"""Known-text synthetic audio checks, plus optional unscored real audio replay.

Synthetic WER measures clean generated speech, not accuracy on YouTube speech.
No audio is played. Models run locally on CPU. Each mode uses identical PCM.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import statistics
import sys
import threading
import time
from types import SimpleNamespace
import wave
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

REFERENCES = [
    ('dev_temperature', 'The soup tastes saltier when it is warm. We used the same amount of salt in both bowls. We have not measured why the taste changed.'),
    ('dev_drinks', 'This drink tastes different from the bottled version. The amount of syrup and the amount of water can both change. We are comparing the taste, not making a new recipe.'),
    ('dev_negation', 'The door was already open before the worker arrived. We do not know who opened it. The recording does not show the cause.'),
    ('heldout_frequency', 'A train arrived every twelve seconds. That number is the interval between arrivals. We did not measure how long the journey took.'),
    ('heldout_claim', 'The company claims that the filter removes every contaminant. Independent tests have not happened. A claim is not the same as a measured result.'),
    ('heldout_change', 'First the red block was beside the cup. In the next image the block was on the shelf. We cannot see who moved it between the two images.'),
]

def words(text):
    return re.findall(r"[a-z0-9]+(?:'[a-z]+)?",text.lower())

def edit_count(reference, hypothesis):
    previous = list(range(len(hypothesis)+1))
    for i, expected in enumerate(reference,1):
        current = [i]
        for j, actual in enumerate(hypothesis,1):
            current.append(min(previous[j]+1,current[-1]+1,previous[j-1]+(expected != actual)))
        previous = current
    return previous[-1]

def read_pcm(path):
    import numpy as np
    from watch_law import to_whisper_pcm
    with wave.open(str(path),'rb') as wav:
        assert wav.getsampwidth() == 2
        x = np.frombuffer(wav.readframes(wav.getnframes()),dtype=np.int16).astype(np.float32)/32768
        if wav.getnchannels() > 1: x = x.reshape(-1,wav.getnchannels()).mean(axis=1)
        x, rate = to_whisper_pcm(x,wav.getframerate())
    return x, rate


def capture_frames(pcm,rate):
    import numpy as np
    import watch_hear as wh
    raw=np.clip(pcm*32768,-32768,32767).astype(np.int16).tobytes()+bytes(rate*2)
    frames=[]
    class Replay:
        position=0
        def read(self,count,**kwargs):
            value=raw[self.position:self.position+count*2]
            self.position+=count*2
            if len(value)!=count*2: raise EOFError('Replay complete')
            return value
    def enqueue(parts,sample_rate,queue,source,capture):
        frames.append((np.concatenate(parts),capture))
    with patch.object(wh,'_enqueue',enqueue):
        wh._capture(Replay(),rate,1,threading.Event(),None,{'excludes_astra':True})
    return frames

def main():
    p = argparse.ArgumentParser()
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--real-audio',type=Path)
    p.add_argument('--modes',default='current,beam5,rolling')
    args = p.parse_args()
    args.output.parent.mkdir(parents=True,exist_ok=True)
    audio_dir = args.output.parent/'known-speech'
    audio_dir.mkdir(exist_ok=True)
    import piper_runtime
    command = [str(Path(sys.executable).with_name('piper.exe')),'--model',str(ROOT/'en_GB-alba-medium.onnx')]
    cases = []
    for name, reference in REFERENCES:
        path = audio_dir/(name+'.wav')
        metadata = path.with_suffix('.json')
        if not path.exists() or not metadata.exists() or json.loads(metadata.read_text())['text'] != reference:
            piper_runtime.render(command,reference,path)
            metadata.write_text(json.dumps({'text':reference,'voice':command[-1]}),encoding='utf-8')
        cases.append((name,reference,path))
    if args.real_audio: cases.append(('real_unscored',None,args.real_audio))
    from faster_whisper import WhisperModel
    model = WhisperModel('base',device='cpu',compute_type='int8',cpu_threads=2,local_files_only=True)
    results = []
    for case_index, (name,reference,path) in enumerate(cases):
        pcm, rate = read_pcm(path)
        modes = args.modes.split(',')
        if case_index % 2: modes.reverse()
        for mode in modes:
            if mode in ('integrated','capture_integrated'):
                from watch_asr import RollingWatchASR
                def unexpected_fallback(*args,**kwargs):
                    raise AssertionError('Sample metadata should support the rolling decoder.')
                decoder=RollingWatchASR(SimpleNamespace(model=model,_stt_lock=threading.Lock(),
                                                       transcribe_pcm=unexpected_fallback))
            chunks=[]; previous_end=0
            if mode.startswith('capture_'):
                frames=capture_frames(pcm,rate)
            else:
                frames=[]
                for end in range(4*rate,len(pcm)+4*rate,4*rate):
                    end=min(end,len(pcm))
                    start=max(0,previous_end-int(0.35*rate)) if mode != 'rolling' else max(0,end-8*rate)
                    frames.append((pcm[start:end],{'id':name,'rate':rate,'start':start,'end':end}))
                    previous_end=end
            previous_end=0
            for audio,capture in frames:
                start,end=capture['start'],capture['end']
                started=time.perf_counter()
                if mode in ('integrated','capture_integrated'):
                    text=decoder.transcribe_watch_pcm(audio,rate=rate,captured_at=100+end/rate,
                        source={'pid':1},capture=capture) or ''
                    chunks.append({'start_s':start/rate,'end_s':end/rate,'text':text,
                                   'decode_s':time.perf_counter()-started})
                    previous_end=end
                    continue
                segments, info = model.transcribe(audio,language='en',
                    beam_size=5 if mode == 'beam5' else 1, condition_on_previous_text=False,
                    vad_filter=True,word_timestamps=(mode in ('rolling','timed')))
                segments=list(segments)
                if mode in ('rolling','timed'):
                    text=''.join(w.word for s in segments for w in (s.words or [])
                                 if start/float(rate)+w.end > previous_end/float(rate)+0.02).strip()
                else: text=' '.join(s.text for s in segments).strip()
                chunks.append({'start_s':start/rate,'end_s':end/rate,'text':text,
                    'decode_s':time.perf_counter()-started,
                    'avg_logprob':[s.avg_logprob for s in segments]})
                previous_end=end
            hypothesis=' '.join(c['text'] for c in chunks)
            errors=edit_count(words(reference),words(hypothesis)) if reference else None
            row={'case':name,'mode':mode,'reference':reference,'hypothesis':hypothesis,
                'audio_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
                'word_errors':errors,'reference_words':len(words(reference)) if reference else None,
                'wer':errors/len(words(reference)) if reference else None,
                'median_decode_s':statistics.median(c['decode_s'] for c in chunks),'chunks':chunks,
                'note':('Identical PCM; production capture segmentation.' if mode.startswith('capture_') else
                        'Identical PCM; fixed four-second cadence.')+' Synthetic WER is not real-world WER.'}
            results.append(row)
            args.output.write_text(json.dumps(results,indent=2),encoding='utf-8')
            print(json.dumps({k:v for k,v in row.items() if k != 'chunks'}),flush=True)

if __name__ == '__main__': main()
