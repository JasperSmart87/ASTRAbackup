"""Does the lived record change the PROMPT of a non-cue turn? No model is called: a recording shim captures the system string. The clock is frozen."""
import os, sys, tempfile
from unittest.mock import patch
os.environ['ASTRA_LOG_FILE'] = '0'; os.environ['PYTHONDONTWRITEBYTECODE'] = '1'
os.environ['ASTRA_TIMING_PATH'] = os.path.join(tempfile.mkdtemp(), 't.jsonl')
sys.dont_write_bytecode = True
os.chdir(r'C:\Astra\ASTRA-main'); sys.path.insert(0, r'C:\Astra\ASTRA-main')
import turn_journal, continuity_ledger, memory_agent, daily_tools, grounded_present as gp, life_record
continuity_ledger.bridge_ref = lambda *a, **k: None
turn_journal.PATH = type(turn_journal.PATH)(os.path.join(tempfile.mkdtemp(), 'j.sqlite3'))
_orig = gp.build
gp.build = lambda **k: _orig(**{**k, 'now': 1790000000.0})
os.environ['ASTRA_SITUATED'] = '0'


class Rec:
    def __init__(self): self.systems = []
    def query(self, user_text, system='', **k): self.systems.append(system); return 'ok'
    def query_tools(self, user_text, system='', tools=None, **k): self.systems.append(system); return 'ok', []


def system_for(msg, lived):
    os.environ['ASTRA_LIVED_RECORD'] = '1' if lived else '0'
    rec = Rec()
    with patch('body_sense.read', return_value={'skeletal': {'available': False}, 'internal': {'available': False}}), \
         patch('watch_memory.conversation_evidence', return_value={'active': False}), \
         patch('person_memory.profile', side_effect=KeyError('x')), \
         patch.object(memory_agent, 'finish', lambda l, u, ctx, raw, **k: (raw, 'done')):
        memory_agent.run(rec, msg, 'Jasper', how_known='seen', max_rounds=2,
                         daily={'schema': daily_tools.SCHEMA, 'execute': lambda *a, **k: {}, 'selective_tools': True}, conversation={'emit': lambda s: None})
    return rec.systems[-1]


for msg in ['hello Astra', 'All roses are flowers. Some flowers fade quickly. Does it follow that some roses fade quickly?', 'what is 17 times 23?', 'why?',
            'save that I like coffee', 'run a search on the anime', 'tell me about the video you just watched']:
    a, b = system_for(msg, False), system_for(msg, True)
    print(f'{"IDENTICAL" if a == b else "DIFFERENT":10s} {len(a):6d} chars  {msg[:60]!r}')
for msg in ['so what are you thinking about?', 'tell me your thoughts Astra']:
    a, b = system_for(msg, False), system_for(msg, True)
    print(f'{"IDENTICAL" if a == b else "differs (expected)":10s} +{len(b) - len(a)} chars with the record  {msg[:50]!r}')

import difflib
for msg in ['save that I like coffee', 'run a search on the anime']:
    a, b = system_for(msg, False), system_for(msg, False)          # SAME arm twice: does the prompt differ with the record OFF both times?
    print(f'\nsame arm twice, record off: {"IDENTICAL" if a == b else "DIFFERENT"} for {msg!r}')
    if a != b:
        sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag != 'equal': print('   ', tag, repr(a[max(0, i1-25):i2+10][:90]), '->', repr(b[max(0, j1-25):j2+10][:90])); break
