import sys, json, os
sys.stdout.reconfigure(encoding='utf-8')
os.environ['ASTRA_LOG_FILE']='0'
os.environ['ASTRA_TIMING_PATH']=r'C:\Users\Jaspe\AppData\Local\Temp\claude\C--Astra-ASTRA-main\71e5c41d-041d-41a4-b96d-e0082a4a8099\scratchpad\timing_tmp.jsonl'
sys.path.insert(0,'.')
from unittest.mock import Mock
import conversation_reply as cr
rows=[json.loads(l) for l in open('work/coherence-eval-2026-09-30/results_real_8b.jsonl',encoding='utf-8')]
r=[x for x in rows if x.get('dialogue')=='M28' and x.get('arm')=='Q6'][0]
raw1,raw2=r['raw_outputs'][0],r['raw_outputs'][1]
for pol in ('0','1'):
    os.environ['ASTRA_REPLY_POLISH']=pol
    m=Mock(); m.query.return_value=raw2
    spoken=[]
    d=cr.SentenceDelivery(spoken.append)
    text,status=cr.finish(m,r['user'],'Test',raw1,emit=d.emit,max_rounds=3)
    print('POLISH',pol,'status',status,'| tail:',repr(text[-260:]))
    print('   spoken last:',repr(spoken[-1][-120:]) if spoken else None)
print('reply in run:',repr(r['reply'][-200:]))
