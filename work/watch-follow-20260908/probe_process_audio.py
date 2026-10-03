import subprocess, threading, time, wave, json, sys
from pathlib import Path
import numpy as np
folder=Path(__file__).parent
p=subprocess.Popen([str(folder.parents[0]/'native_helpers/ProcessAudioCapture-probe.exe'),'724572']+sys.argv[1:],
    stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,creationflags=subprocess.CREATE_NO_WINDOW)
chunks=[]
header=p.stdout.readline()
print(repr(header),flush=True)
def read():
    while True:
        chunk=p.stdout.read(1920)
        if not chunk:break
        chunks.append(chunk)
t=threading.Thread(target=read);t.start()
time.sleep(8)
try:p.stdin.write(b'stop\n');p.stdin.flush();p.wait(timeout=3)
except subprocess.TimeoutExpired:p.kill();p.wait()
t.join(2)
raw=b''.join(chunks)
with wave.open(str(folder/('process-audio-probe-'+('-'.join(sys.argv[1:]) or 'root')+'.wav')),'wb') as out:
    out.setnchannels(2);out.setsampwidth(2);out.setframerate(48000);out.writeframes(raw)
x=np.frombuffer(raw,dtype=np.int16).astype(float)/32768
print(json.dumps({'exit':p.returncode,'bytes':len(raw),'rms':float(np.sqrt(np.mean(x*x))) if x.size else 0}),flush=True)
