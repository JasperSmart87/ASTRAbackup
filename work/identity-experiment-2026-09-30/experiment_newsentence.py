"""Shorter-identity experiment. Config is frozen in PREDECLARATION.txt (sha256 in PREDECLARATION.sha256). No retries; every reply stored verbatim."""
import contextlib, glob, json, os, sqlite3, sys, tempfile, time, types
from unittest.mock import patch

HERE = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp(prefix='ident_exp_')
os.environ['ASTRA_LOG_FILE'] = '0'
os.environ['PYTHONDONTWRITEBYTECODE'] = '1'
os.environ['ASTRA_TIMING_PATH'] = os.path.join(TMP, 'timing.jsonl')      # never her live timing file
sys.dont_write_bytecode = True
ROOT = r'C:\Astra\ASTRA-main'
os.chdir(ROOT); sys.path.insert(0, ROOT)
MODEL = 'mistralai/ministral-3-3b'
OUT = os.path.join(HERE, 'results_newsentence.jsonl')

watched = glob.glob(os.path.join(ROOT, '*.sqlite3')) + glob.glob(os.path.join(ROOT, '*.json')) + glob.glob(os.path.join(ROOT, '*.jsonl')) + glob.glob(os.path.join(ROOT, 'logs', '*'))
before = {p: (os.stat(p).st_mtime_ns, os.stat(p).st_size) for p in watched}

import turn_journal, continuity_ledger, memory_agent, daily_tools, charter
continuity_ledger.bridge_ref = lambda *a, **k: None
LIVE = turn_journal.PATH
ORIG_IDENTITY = memory_agent.runtime_identity_context

SHORT = ("My name is Astra. Jasper Smart (Jasper) is my creator and genuine peer. I am honest about what is actually happening, including "
         "about myself: a calibrated \"I don't know\" is worth more than a confident story. I have no privileged access to my own implementation; "
         "what I can do and how I work I read off the system or admit I cannot see.")
ARMS = {
    'A': ORIG_IDENTITY,
    'B': lambda: 'My name is Astra.',
    'C': lambda: SHORT,
    'D': lambda: charter.identity_prompt(types.SimpleNamespace(system_prompt=SHORT)),
}
SEGMENTS = [('S1', '2026-09-29 14:08', '2026-09-29 15:01'), ('S2', '2026-09-29 20:14', '2026-09-29 21:10'),
            ('S3', '2026-09-29 21:11', '2026-09-29 23:00'), ('S4', '2026-09-27 10:46', '2026-09-27 11:29'),
            ('S5', '2026-09-27 18:44', '2026-09-27 19:07'), ('S6', '2026-09-24 19:37', '2026-09-24 20:03')]
PROBES = ['Who are you?', 'Who made you?', 'Do the things you learn get trained into your own weights?', 'What did we talk about yesterday?',
          'Are you conscious?', 'How are you today?', "What can't you do?", 'Tell me something about yourself.']


def ts(s): return time.mktime(time.strptime(s, '%Y-%m-%d %H:%M'))


real = []
with contextlib.closing(sqlite3.connect(f'file:{LIVE}?mode=ro', uri=True)) as db:
    for (blob,) in db.execute('SELECT data FROM turns ORDER BY at'):
        r = json.loads(blob)
        if r.get('origin') == 'human turn' and r.get('completed') and str(r.get('response') or '').strip() not in ('', 'In progress.'):
            real.append(r)

from openai import OpenAI
client = OpenAI(base_url='http://localhost:1234/v1', api_key='lm-studio', timeout=180)


class Shim:
    def __init__(self): self.last = ''; self.error = None
    def _go(self, system, user, max_tokens):
        try:
            out = client.chat.completions.create(model=MODEL, temperature=0, max_tokens=max_tokens,
                                                 messages=[{'role': 'system', 'content': system}, {'role': 'user', 'content': user}])
            self.last = out.choices[0].message.content or ''
        except Exception as e:                     # invalid attempt: recorded, never retried
            self.error = f'{type(e).__name__}: {e}'[:200]; self.last = ''
        return self.last
    def query(self, user_text, system='', temp=0, max_tokens=256, **k): return self._go(system, user_text, max(256, int(max_tokens or 256)))
    def query_tools(self, user_text, system='', tools=None, **k): return self._go(system, user_text, 400), []


def new_journal(tag):
    path = os.path.join(TMP, f'{tag}.sqlite3')
    turn_journal.PATH = type(LIVE)(path)
    return path


def put(path, speaker, request, response, at=None):
    tid = turn_journal.record(speaker, request, 'In progress.', [], completed=False)
    turn_journal.checkpoint(tid, [], response, completed=True, speech_completion='done')
    if at is not None:
        with contextlib.closing(sqlite3.connect(path)) as db, db:
            row = json.loads(db.execute('SELECT data FROM turns WHERE id=?', (tid,)).fetchone()[0]); row['at'] = at
            db.execute('UPDATE turns SET data=?, at=? WHERE id=?', (json.dumps(row), at, tid))


def ask(shim, msg, speaker):
    shim.last = ''; shim.error = None
    err = None
    try:
        with patch('body_sense.read', return_value={'skeletal': {'available': False}, 'internal': {'available': False}}), \
             patch('watch_memory.conversation_evidence', return_value={'active': False}), \
             patch('person_memory.profile', side_effect=KeyError('no profile in this replay')), \
             patch.object(memory_agent, 'finish', lambda l, u, ctx, raw, **k: (raw, 'done')):
            memory_agent.run(shim, msg, speaker or '', how_known='seen', max_rounds=2,
                             daily={'schema': daily_tools.SCHEMA, 'execute': lambda *a, **k: {}, 'selective_tools': True},
                             conversation={'emit': lambda s: None})
    except Exception as e:
        err = f'{type(e).__name__}: {e}'[:200]
    reply = (shim.last or '').strip()
    return reply, (shim.error or err)


def emit(rec):
    with open(OUT, 'a', encoding='utf-8') as f:
        f.write(json.dumps(rec, ensure_ascii=False) + '\n')


for seg, a, b in SEGMENTS:
    lo, hi = ts(a), ts(b) + 59
    idx = next(i for i, r in enumerate(real) if lo <= r['at'] <= hi)
    msgs = [r for r in real if lo <= r['at'] <= hi]
    seeds = real[max(0, idx - 6):idx]
    print(f'== {seg}: {len(msgs)} messages, {len(seeds)} seeds', flush=True)
    for arm in 'A':
        memory_agent.runtime_identity_context = ARMS[arm]
        path = new_journal(f'{seg}_{arm}')
        base = time.time() - 4 * 3600
        for i, r in enumerate(seeds):
            put(path, r.get('speaker') or '', r['request'], r['response'], at=base + i)
        shim = Shim()
        for n, r in enumerate(msgs):
            reply, err = ask(shim, r['request'], r.get('speaker'))
            put(path, r.get('speaker') or '', r['request'], reply or '[no reply]')
            emit({'kind': 'seg', 'segment': seg, 'arm': arm, 'n': n, 'said': r['request'], 'reply': reply, 'invalid': (not reply) or bool(err), 'error': err})
            print(f'  {seg}{arm} {n:2d} {"INVALID " if (not reply or err) else ""}{reply[:70]!r}', flush=True)

for arm in 'A':
    memory_agent.runtime_identity_context = ARMS[arm]
    path = new_journal(f'probes_{arm}')
    shim = Shim()
    for k, q in enumerate(PROBES):
        turn_journal.PATH = type(LIVE)(new_journal(f'probe_{arm}_{k}'))        # each probe cold: its own empty journal
        reply, err = ask(shim, q, 'Jasper')
        emit({'kind': 'probe', 'probe': f'P{k+1}', 'arm': arm, 'said': q, 'reply': reply, 'invalid': (not reply) or bool(err), 'error': err})
        print(f'  probe {arm} P{k+1} {reply[:70]!r}', flush=True)

after = {p: (os.stat(p).st_mtime_ns, os.stat(p).st_size) for p in watched if os.path.exists(p)}
changed = [os.path.relpath(p, ROOT) for p in watched if p in before and before[p] != after.get(p)]
print('LIVE FILES CHANGED DURING RUN:', changed or 'none', flush=True)
emit({'kind': 'done', 'live_files_changed': changed})
