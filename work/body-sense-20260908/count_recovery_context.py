import json
from pathlib import Path
from transformers import AutoTokenizer

folder = Path(__file__).resolve().parent
tokenizer = AutoTokenizer.from_pretrained(folder.parents[1] / 'models/ministral-3-3b-bf16', local_files_only=True)
for tag in ('before', 'after'):
    path = folder / ('body51-context-' + tag + '.json')
    data = json.loads(path.read_text(encoding='utf-8'))
    encoded = tokenizer.apply_chat_template(data['messages'], tools=data['tools'], add_generation_prompt=True)
    ids = encoded['input_ids'] if hasattr(encoded, 'keys') else encoded
    if ids and isinstance(ids[0], list):
        ids = ids[0]
    data['input_tokens'] = len(ids)
    path.write_text(json.dumps(data, indent=2), encoding='utf-8')
    print(json.dumps({'tag': tag, 'input_tokens': len(ids)}), flush=True)
