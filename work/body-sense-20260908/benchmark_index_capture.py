"""Compare foreground durable writes during a controlled index refresh."""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor

folder=Path(__file__).resolve().parent
sys.path.insert(0,str(folder.parents[1]))
import memory_catalog
import response_timing


def measure(module):
    with tempfile.TemporaryDirectory() as temporary:
        root=Path(temporary)
        module.ROOT=root;module.PATH=root/'catalog.sqlite3';module.SOURCES=('sample.jsonl',)
        response_timing.PATH=root/'timing.jsonl'
        rows=[{'at':i+1,'text':f'Observation {i}: '+('target, movement and recorded body state. '*12)} for i in range(8000)]
        source=root/'sample.jsonl'
        source.write_text('\n'.join(map(json.dumps,rows))+'\n')
        module.sync()
        with source.open('a') as stream:stream.write(json.dumps({'text':'new observation'})+'\n')
        started=threading.Event()
        hook='_stage_batch' if hasattr(module,'_stage_batch') else '_put'
        original=getattr(module,hook)
        def observe(*args,**kwargs):
            started.set()
            return original(*args,**kwargs)
        setattr(module,hook,observe)
        times=[]
        with ThreadPoolExecutor(1) as pool:
            begin=time.perf_counter();refresh=pool.submit(module.sync)
            assert started.wait(30)
            for i in range(12):
                during=not refresh.done()
                before=time.perf_counter()
                identity=module.capture('conversation_full',str(i),{},'Full retained message '+str(i))
                elapsed=time.perf_counter()-before
                assert module.read(identity)['text']=='Full retained message '+str(i)
                times.append({'started_during_index':during,'ms':round(elapsed*1000,3)})
                time.sleep(.02)
            report=refresh.result(timeout=60)
        with module.database() as db:
            count=db.execute("SELECT count(*) FROM memories WHERE source='sample.jsonl' AND current=1").fetchone()[0]
        assert count==8001 and not report['errors']
        return {'sync_and_capture_s':round(time.perf_counter()-begin,3),'captures':times,'current_records':count}


spec=importlib.util.spec_from_file_location('before',folder/'memory_catalog_before_latency.py')
before=importlib.util.module_from_spec(spec);spec.loader.exec_module(before)
results={}
for label,module in [('before',before),('after',memory_catalog)]:
    results[label]=measure(module)
    print(json.dumps({label:results[label]}),flush=True)
(folder/'index-capture-benchmark.json').write_text(json.dumps(results,indent=2))
