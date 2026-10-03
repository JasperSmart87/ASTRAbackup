import pathlib
import subprocess
import time
folder=pathlib.Path(__file__).resolve().parent
root=folder.parents[1]
until=time.monotonic()+55
while time.monotonic()<until:
    result=subprocess.run([str(root/'.venv/Scripts/py-spy.exe'),'dump','--pid','16520'],capture_output=True,text=True)
    chunks=result.stdout.split('Thread ')
    active=next((c for c in chunks if 'memory_index_watcher' in c and ('sync (' in c or 'sync_databases (' in c)),None)
    if active:
        (folder/'live52-index-active.txt').write_text(result.stdout,encoding='utf-8')
        print(active,flush=True)
        break
    time.sleep(1)
else:
    print('No active index frame observed in this bounded interval.',flush=True)
