"""Replay saved tool results into prompts; tokenize locally without loading weights."""
import json
from pathlib import Path
import sys
from unittest.mock import Mock

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT))
import memory_agent
import daily_tools
from transformers import AutoTokenizer

tokenizer=AutoTokenizer.from_pretrained(ROOT/'models/ministral-3-3b-bf16',local_files_only=True)
for prefix in sys.argv[1:]:
    path=Path(__file__).parent
    journal=json.loads((path/(prefix+'-journal.json')).read_text())
    receipts=[row for row in journal['receipts'] if row.get('success')]
    model=Mock()
    model.query_tools.side_effect=[('',[{'function':{'name':row['arguments']['action'],
        'arguments':json.dumps(row['tool_arguments'])}}]) for row in receipts]+[('Checked.\nDONE',[])]
    execute=Mock(side_effect=[row['result'] for row in receipts])
    memory_agent.run(model,journal['request'],daily={'schema':daily_tools.SCHEMA,'execute':execute},
                     conversation={'emit':None})
    arguments=model.query_tools.call_args.kwargs
    messages=[{'role':'system','content':arguments['system']}]+arguments['history']
    encoding=tokenizer.apply_chat_template(messages,tools=arguments['tools'],add_generation_prompt=True)
    count=len(encoding['input_ids']) if hasattr(encoding,'keys') else len(encoding)
    result={'tokens':count,'limit':4096,'messages':messages,'tools':arguments['tools']}
    (path/(prefix+'-prompt-budget.json')).write_text(json.dumps(result,indent=2))
    print(prefix,count,'tokens',4096-count,'remaining',flush=True)
    assert count<=4096, 'Recorded body task still exceeds the native input limit'
