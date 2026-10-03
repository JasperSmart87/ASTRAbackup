"""Representative assembled input for the artwork integration (development only: mock model; reads her real journal and
brush records read-only; nothing put to her, no painting). Writes artwork_example.md beside this file."""
import json, os, sys
from pathlib import Path
from unittest.mock import Mock, patch
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.environ['ASTRA_LOG_FILE'] = '0'
import memory_agent, token_account, daily_tools, grounded_present as gp, brush_journal

QUESTION = 'what do you think of your art?'
llm = Mock(); llm.query_tools.return_value = ('dev ', [])
seen = {}
with patch('body_sense.read', return_value={'skeletal': {'available': False}, 'internal': {'available': False}}), \
     patch('watch_memory.conversation_evidence', return_value={'active': False}), \
     patch('person_memory.profile', side_effect=KeyError('none')), \
     patch.object(memory_agent, 'finish', lambda l, u, ctx, c, **k: seen.setdefault('finish', []).append(ctx) or ('dev', 'done')):
    memory_agent.run(llm, QUESTION, 'Jasper', how_known='seen', max_rounds=2,
                     daily={'schema': daily_tools.SCHEMA, 'execute': lambda n, a, brain=None: {}, 'selective_tools': True},
                     conversation={'emit': lambda s: None})
system = llm.query_tools.call_args.kwargs['system']
offered = sorted(t['function']['name'] for t in llm.query_tools.call_args.kwargs['tools'])
present = [json.loads(l.split(gp.HEADER, 1)[1]) for l in system.split('\n') if gp.HEADER in l][0]
msgs = [{'content': system}, {'content': QUESTION}] + [{'content': json.dumps(t)} for t in llm.query_tools.call_args.kwargs['tools']]
out = ['# Artwork integration: what the art question now receives (development only)', '',
       f'Question: "{QUESTION}" from Jasper, against her real records as they stand (read-only).', '',
       f'Tools offered in the first round: {offered}', '',
       '## The artworks reference inside the grounded present', '```json', json.dumps(present.get('artworks'), indent=1, ensure_ascii=False), '```',
       'Unknowns carried: ' + json.dumps([u for u in present['unknowns'] if 'artwork' in u]), '',
       'What it establishes: which saved paintings are on her record (title, time, strokes, file, whether it exists), that the two of 2026-09-17 are reconstructed entries, '
       'the actor at each step as far as the record goes, and that the image was not inspected this turn. What it does not supply: an opinion, a look at the picture, or a reason for anything.', '',
       f'Complete input of the tool round: ~{token_account.estimate_messages(msgs)} tokens (estimate, tool schema included) of {token_account.WORKING}; the reference itself ~{token_account.estimate(json.dumps(present.get("artworks")))} tokens.',
       '', '## The two retrospective records as she can reach them', '```json', json.dumps(brush_journal.recent_artworks(2), indent=1, ensure_ascii=False, default=str), '```']
(Path(__file__).parent / 'artwork_example.md').write_text('\n'.join(out), encoding='utf-8')
print('example written; offered', offered, 'input ~', token_account.estimate_messages(msgs))
