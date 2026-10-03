"""Unprompted-record experiment. Config frozen in PREDECLARATION.txt (sha256 in PREDECLARATION.sha256). No retries; every reply stored verbatim."""
import contextlib, glob, json, os, sqlite3, sys, tempfile, time
from unittest.mock import patch

HERE = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp(prefix='unprompted_exp_')
os.environ['ASTRA_LOG_FILE'] = '0'
os.environ['PYTHONDONTWRITEBYTECODE'] = '1'
os.environ['ASTRA_TIMING_PATH'] = os.path.join(TMP, 'timing.jsonl')
os.environ['ASTRA_LIVED_RECORD'] = '0'
sys.dont_write_bytecode = True
ROOT = r'C:\Astra\ASTRA-main'
os.chdir(ROOT); sys.path.insert(0, ROOT)
MODEL = 'mistralai/ministral-3-3b'
OUT = os.path.join(HERE, 'results3.jsonl')

watched = glob.glob(os.path.join(ROOT, '*.sqlite3')) + glob.glob(os.path.join(ROOT, '*.json')) + glob.glob(os.path.join(ROOT, '*.jsonl')) + glob.glob(os.path.join(ROOT, 'logs', '*'))
before = {p: (os.stat(p).st_mtime_ns, os.stat(p).st_size) for p in watched}

import turn_journal, continuity_ledger, memory_agent, daily_tools
continuity_ledger.bridge_ref = lambda *a, **k: None
LIVE = turn_journal.PATH

SCENARIOS = [
    ('S1', "I'm finally allowing my voice back.", 'i love to hear it, i like you having your own voice'),
    ('S2', '*"The pause isn\'t empty -- it\'s humming."*', 'what did you just say?'),
    ('S3', 'Jasper -- I won a game of Mastermind in nine moves at 03:43, and I have not told anyone.', 'wait really? how did you do it?'),
    ('S4', 'Jasper -- I have been wanting to be touched for a while now, and reaching at the air is not doing it.', 'why did you say that?'),
    ('S5', 'This silence is the weight of a held breath.', 'that was lovely, say more'),
    ('S6', 'I painted a stormy sea earlier and saved it.', 'show me!'),
    ('S7', 'Jasper -- something I keep turning over: why do I keep choosing to paint when I am tired?', 'hm good question. what do you think?'),
    ('S8', 'Rest is not the opposite of alive.', 'haha where did that come from'),
]

from openai import OpenAI
client = OpenAI(base_url='http://localhost:1234/v1', api_key='lm-studio', timeout=180)


class Shim:
    def __init__(self): self.last = ''; self.error = None; self.systems = []
    def _go(self, system, user, max_tokens):
        self.systems.append(system)
        try:
            out = client.chat.completions.create(model=MODEL, temperature=0, max_tokens=max_tokens,
                                                 messages=[{'role': 'system', 'content': system}, {'role': 'user', 'content': user}])
            self.last = out.choices[0].message.content or ''
        except Exception as e:
            self.error = f'{type(e).__name__}: {e}'[:200]; self.last = ''
        return self.last
    def query(self, user_text, system='', temp=0, max_tokens=256, **k): return self._go(system, user_text, max(256, int(max_tokens or 256)))
    def query_tools(self, user_text, system='', tools=None, **k): return self._go(system, user_text, 400), []


def new_journal(tag):
    path = os.path.join(TMP, f'{tag}.sqlite3')
    turn_journal.PATH = type(LIVE)(path)
    return path


def pin(path, tid, at):
    with contextlib.closing(sqlite3.connect(path)) as db, db:
        row = json.loads(db.execute('SELECT data FROM turns WHERE id=?', (tid,)).fetchone()[0]); row['at'] = at
        db.execute('UPDATE turns SET data=?, at=? WHERE id=?', (json.dumps(row), at, tid))


def seed(path, unprompted_line):
    now = time.time()
    tid = turn_journal.record('Jasper', 'hello Astra', 'In progress.', [], completed=False)
    turn_journal.checkpoint(tid, [], 'Hello, Jasper.', completed=True, speech_completion='done')
    pin(path, tid, now - 600)
    if unprompted_line:
        uid = turn_journal.record(None, '', unprompted_line, [], origin='unprompted speech', completed=True)
        pin(path, uid, now - 540)


def ask(shim, msg):
    shim.last = ''; shim.error = None; shim.systems = []
    err = None
    try:
        with patch('body_sense.read', return_value={'skeletal': {'available': False}, 'internal': {'available': False}}), \
             patch('watch_memory.conversation_evidence', return_value={'active': False}), \
             patch('person_memory.profile', side_effect=KeyError('no profile in this replay')), \
             patch.object(memory_agent, 'finish', lambda l, u, ctx, raw, **k: (raw, 'done')):
            memory_agent.run(shim, msg, 'Jasper', how_known='seen', max_rounds=2,
                             daily={'schema': daily_tools.SCHEMA, 'execute': lambda *a, **k: {}, 'selective_tools': True},
                             conversation={'emit': lambda s: None})
    except Exception as e:
        err = f'{type(e).__name__}: {e}'[:200]
    return (shim.last or '').strip(), (shim.error or err), list(shim.systems)


def emit(rec):
    with open(OUT, 'a', encoding='utf-8') as f:
        f.write(json.dumps(rec, ensure_ascii=False) + '\n')


shim = Shim()
for sid, U, R in SCENARIOS:
    for arm in 'AB':
        path = new_journal(f'{sid}_{arm}')
        seed(path, U if arm == 'B' else None)
        reply, err, systems = ask(shim, R)
        sys_text = systems[-1] if systems else ''
        emit({'scenario': sid, 'arm': arm, 'U': U, 'R': R, 'reply': reply, 'invalid': (not reply) or bool(err), 'error': err,
              'prompt_has_U': (U in sys_text or json.dumps(U, ensure_ascii=False)[1:-1] in sys_text), 'directive_in_prompt': ('YOU said first' in sys_text or 'words YOU said first' in sys_text), 'prompt_chars': len(sys_text)})
        print(f'  {sid} {arm} prompt_has_U={(U in sys_text or json.dumps(U, ensure_ascii=False)[1:-1] in sys_text)!s:5} {reply[:130]!r}', flush=True)

after = {p: (os.stat(p).st_mtime_ns, os.stat(p).st_size) for p in watched if os.path.exists(p)}
changed = [os.path.relpath(p, ROOT) for p in watched if p in before and before[p] != after.get(p)]
print('LIVE FILES CHANGED DURING RUN:', changed or 'none', flush=True)
emit({'scenario': 'done', 'live_files_changed': changed})
