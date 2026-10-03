"""Replay the longest observed body56 tool path, without model generation."""
import json
from pathlib import Path
import sys
import copy
from unittest.mock import Mock, patch

folder=Path(__file__).resolve().parent
root=folder.parents[1]
sys.path.insert(0,str(root))
import memory_agent
import daily_tools
from transformers import AutoTokenizer

saved=json.loads((folder/'body56-journal.json').read_text(encoding='utf-8'))
receipts=saved['receipts']
assert [r['arguments']['action'] for r in receipts]==['read_body','read_body','rest','read_body']
def call(receipt):
    return '',[{'function':{'name':receipt['arguments']['action'],'arguments':json.dumps(receipt['tool_arguments'])}}]
model=Mock()
rounds=iter([call(receipts[0]),call(receipts[1]),('I will rest.',[]),
             call(receipts[2]),call(receipts[3]),('The readings are saved.\nDONE',[])])
captured=[]
def query_tools(*args,**kwargs):
    captured.append(copy.deepcopy(kwargs))
    return next(rounds)
model.query_tools.side_effect=query_tools
model.query.return_value='DONE'
with patch('body_sense.read',return_value=receipts[0]['result']['sensations']), \
     patch('watch_memory.conversation_evidence',return_value={'active':False}):
    memory_agent.run(model,saved['request'],max_rounds=12,
        daily={'schema':daily_tools.SCHEMA,'execute':Mock(side_effect=[r['result'] for r in receipts])},
        conversation={'emit':lambda text:None})
tokenizer=AutoTokenizer.from_pretrained(root/'models/ministral-3-3b-bf16',local_files_only=True)
results=[]
for args in captured:
    messages=[{'role':'system','content':args['system']}]+args['history']
    encoded=tokenizer.apply_chat_template(messages,tools=args['tools'],add_generation_prompt=True)
    ids=encoded['input_ids'] if hasattr(encoded,'keys') else encoded
    if ids and isinstance(ids[0],list): ids=ids[0]
    results.append({'tokens':len(ids),'messages':messages,'tools':args['tools']})
(folder/'body56-rest-context-replay.json').write_text(json.dumps(results,indent=2),encoding='utf-8')
print(json.dumps({'tokens':[r['tokens'] for r in results],'max':max(r['tokens'] for r in results)}))
