"""Measure prompt construction using saved receipts and the local tokenizer only."""
import json
from pathlib import Path
import sys
from unittest.mock import Mock, patch

folder = Path(__file__).resolve().parent
root = folder.parents[1]
sys.path.insert(0, str(root))
import memory_agent
import daily_tools
import recovery_memory
from transformers import AutoTokenizer

tag = sys.argv[1]
saved = json.loads((folder / 'body51-journal.json').read_text(encoding='utf-8'))
receipts = saved['receipts'][:2]
if tag in ('fatigue-retention', 'fatigue-retention-replay'):
    receipts[1]['result']['recovery_history'] = recovery_memory.recent(2)
    if tag == 'fatigue-retention-replay':
        receipts[1]['result']['recovery_history'][0] = json.loads((folder/'body54-fatigue-replay.json').read_text(encoding='utf-8'))['record']
calls = [{'function': {'name': 'read_body', 'arguments': json.dumps(r['tool_arguments'])}} for r in receipts]
model = Mock()
model.query_tools.side_effect = [('', calls), ('', [{'function': {'name': 'finish_task', 'arguments': '{}'}}])]
model.query.return_value = 'DONE'
with patch('body_sense.read', return_value=receipts[0]['result']['sensations']), \
     patch('watch_memory.conversation_evidence', return_value={'active': False}):
    memory_agent.run(model, saved['request'], daily={'schema': daily_tools.SCHEMA,
                     'execute': Mock(side_effect=[r['result'] for r in receipts])},
                     conversation={'emit': lambda sentence: None})
args = model.query_tools.call_args_list[-1].kwargs
messages = [{'role': 'system', 'content': args['system']}] + args['history']
tokenizer = AutoTokenizer.from_pretrained(root / 'models/ministral-3-3b-bf16', local_files_only=True)
encoded = tokenizer.apply_chat_template(messages, tools=args['tools'], add_generation_prompt=True)
ids = encoded['input_ids'] if hasattr(encoded, 'keys') else encoded
if ids and isinstance(ids[0], list):
    ids = ids[0]
result = {'input_tokens': len(ids), 'messages': messages, 'tools': args['tools']}
(folder / ('body51-context-' + tag + '.json')).write_text(json.dumps(result, indent=2), encoding='utf-8')
print(json.dumps({'tag': tag, 'input_tokens': len(ids)}))
