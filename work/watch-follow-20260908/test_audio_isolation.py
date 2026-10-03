import sys, threading, time, wave, json, winsound
from pathlib import Path
import numpy as np
root=Path(__file__).resolve().parents[2];sys.path.insert(0,str(root))
from process_audio import ProcessAudioStream
import pyaudiowpatch as pa
from watch_hear import find_loopback
folder=Path(__file__).parent
rate=48000; frequency=1009; duration=4
samples=np.sin(2*np.pi*frequency*np.arange(rate*duration)/rate)*.04
tone=folder/'isolation-tone.wav'
with wave.open(str(tone),'wb') as f:
    f.setnchannels(1);f.setsampwidth(2);f.setframerate(rate)
    f.writeframes((samples*32767).astype(np.int16).tobytes())
outputs={}
with ProcessAudioStream(724572) as selected:
    audio=pa.PyAudio(); index=find_loopback(audio)[0]
    other=audio.open(format=pa.paInt16,channels=2,rate=rate,input=True,input_device_index=index,frames_per_buffer=1024)
    def record(name, stream):
        blocks=[stream.read(1024,exception_on_overflow=False) for _ in range(180)]
        outputs[name]=np.frombuffer(b''.join(blocks),dtype=np.int16).astype(np.float64).reshape(-1,2).mean(axis=1)/32768
    threads=[threading.Thread(target=record,args=('selected',selected)),threading.Thread(target=record,args=('computer',other))]
    for thread in threads:thread.start()
    winsound.PlaySound(str(tone),winsound.SND_FILENAME|winsound.SND_ASYNC)
    for thread in threads:thread.join(8)
    winsound.PlaySound(None,0)
    other.stop_stream();other.close();audio.terminate()
def energy(x):
    # Compare narrowband energy around the injected frequency. The ordinary
    # loopback must hear it, while selected application capture must reject it.
    power=np.abs(np.fft.rfft(x*np.hanning(len(x))))**2
    hz=np.fft.rfftfreq(len(x),1/rate)
    return float(power[(hz>frequency-3)&(hz<frequency+3)].sum())
result={'source':selected.source,'tone_hz':frequency,
        'rms':{k:float(np.sqrt(np.mean(v*v))) for k,v in outputs.items()},
        'tone_energy':{k:energy(v) for k,v in outputs.items()}}
result['rejection_db']=10*np.log10(result['tone_energy']['computer']/max(result['tone_energy']['selected'],1e-15))
(folder/'audio-isolation.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
print(json.dumps(result),flush=True)
