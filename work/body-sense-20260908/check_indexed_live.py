"""Run one native chat while the real source index refreshes through its API."""
import concurrent.futures
import json
from pathlib import Path
import subprocess
import sys
import time
import urllib.request

folder = Path(__file__).resolve().parent
prefix, question = sys.argv[1:3]

def refresh():
    started = time.time()
    request = urllib.request.Request('http://127.0.0.1:5000/api/memories/sync', data=b'', method='POST')
    with urllib.request.urlopen(request, timeout=180) as response:
        data = json.load(response)
    record = {'started': started, 'ended': time.time(), 'result': data}
    (folder / (prefix + '-index.json')).write_text(json.dumps(record, indent=2), encoding='utf-8')
    return record

with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
    pending = pool.submit(refresh)
    time.sleep(0.3)
    with (folder / (prefix + '-console.json')).open('w', encoding='utf-8') as output:
        subprocess.run([sys.executable, str(folder / 'check_live.py'), prefix, question], stdout=output, check=True)
    index = pending.result()
print(json.dumps({'index_elapsed_s': index['ended'] - index['started']}))

