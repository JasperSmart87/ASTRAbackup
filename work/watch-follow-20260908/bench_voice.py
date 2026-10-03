import json, sys, time, subprocess, wave
from pathlib import Path
root=Path(__file__).resolve().parents[2];sys.path.insert(0,str(root))
import piper_runtime
folder=Path(__file__).parent
command=[str(root/'.venv/Scripts/piper.exe'),'--model',str(root/'en_GB-alba-medium.onnx'),
         '--config',str(root/'en_GB-alba-medium.onnx.json'),'--length_scale','1.08',
         '--noise_scale','0.55','--noise_w','0.40']
sentences=['The speaker is describing a small propulsion experiment.',
           'I can hear the discussion, but I cannot verify that claim.',
           'The current image shows a person holding a black box.']
results=[]
for mode in ('cli','resident'):
    for index, sentence in enumerate(sentences):
        output=folder/f'voice-{mode}-{index}.wav';started=time.perf_counter()
        if mode=='cli':
            subprocess.run(command+['--output_file',str(output)],input=sentence.encode(),
                check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=30,
                creationflags=subprocess.CREATE_NO_WINDOW)
        else:piper_runtime.render(command,sentence,output)
        elapsed=time.perf_counter()-started
        with wave.open(str(output),'rb') as wav:
            stats={'rate':wav.getframerate(),'width':wav.getsampwidth(),
                   'channels':wav.getnchannels(),'duration_s':wav.getnframes()/wav.getframerate()}
        record={'mode':mode,'index':index,'synthesis_s':elapsed,**stats}
        results.append(record);print(json.dumps(record),flush=True)
        (folder/'voice-bench.json').write_text(json.dumps(results,indent=2))
