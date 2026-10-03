"""Round 4 (PREDECLARATION_4.txt, sha256 in PREDECLARATION_4.sha256): the receipt behind what she told, on her REAL records. No retries."""
import contextlib, glob, json, os, sqlite3, sys, tempfile, time
from unittest.mock import patch

HERE = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp(prefix='unprompted_exp4_')
os.environ['ASTRA_LOG_FILE'] = '0'
os.environ['PYTHONDONTWRITEBYTECODE'] = '1'
os.environ['ASTRA_TIMING_PATH'] = os.path.join(TMP, 'timing.jsonl')
sys.dont_write_bytecode = True
ROOT = r'C:\Astra\ASTRA-main'
os.chdir(ROOT); sys.path.insert(0, ROOT)
MODEL = 'mistralai/ministral-3-3b'
OUT = os.path.join(HERE, 'results4.jsonl')

watched = glob.glob(os.path.join(ROOT, '*.sqlite3')) + glob.glob(os.path.join(ROOT, '*.json')) + glob.glob(os.path.join(ROOT, '*.jsonl')) + glob.glob(os.path.join(ROOT, 'logs', '*'))
before = {p: (os.stat(p).st_mtime_ns, os.stat(p).st_size) for p in watched}

import turn_journal, continuity_ledger, memory_agent, daily_tools, life_record
continuity_ledger.bridge_ref = lambda *a, **k: None
LIVE = turn_journal.PATH

# the real brush-session rows, read-only, to copy into each temp journal so life_record.paintings sees her real paintings
with contextlib.closing(sqlite3.connect(f'file:{LIVE}?mode=ro', uri=True)) as db:
    BRUSH = [(r[0], r[1], r[2]) for r in db.execute(
        "SELECT id, at, data FROM turns WHERE substr(json_extract(data,'$.origin'),1,13)='brush session' ORDER BY at DESC LIMIT 12")]

NOW0 = time.time()
game = life_record.games(NOW0, ROOT)[0]
paint = life_record.paintings(NOW0, ROOT) if False else None   # painting rows come from the temp journal after the copy (below)
SEEDED = None

SCEN = [('M1', 'game', 'wait really? how did you do it?'), ('M2', 'game', 'what was your first guess?'), ('M3', 'game', 'what did you finish on?'),
        ('P1', 'painting', 'show me!'), ('P2', 'painting', 'what is it a picture of?'), ('P3', 'painting', 'how many brush strokes was it?')]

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


def seed(path, U):
    now = time.time()
    with contextlib.closing(sqlite3.connect(path)) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS turns (id TEXT PRIMARY KEY, at REAL NOT NULL, data TEXT NOT NULL)')
        for i, a, d in BRUSH:
            db.execute('INSERT OR IGNORE INTO turns VALUES (?,?,?)', (i, a, d))
    tid = turn_journal.record('Jasper', 'hello Astra', 'In progress.', [], completed=False)
    turn_journal.checkpoint(tid, [], 'Hello, Jasper.', completed=True, speech_completion='done')
    pin(path, tid, now - 600)
    uid = turn_journal.record(None, '', U, [], origin='unprompted speech', completed=True)
    pin(path, uid, now - 540)


def ask(shim, msg, lived):
    os.environ['ASTRA_LIVED_RECORD'] = '1' if lived else '0'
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
truth = [ln.strip() for ln in str(json.loads(open(os.path.join(ROOT, 'astra_workspace', 'games', 'moves.jsonl'), encoding='utf-8').read().splitlines()[-1]).get('state_after') or '').splitlines() if ln.strip()]
emit({'scenario': 'truth', 'note': 'guess lines of the last game row in the live moves table (a check that the last row is the item under test follows)',
      'game_item': {k: game[k] for k in ('what', 'ts')}, 'game_facts': game['raw'].get('facts', '')})
for sid, kind, R in SCEN:
    for arm in 'AB':
        path = new_journal(f'{sid}_{arm}')
        # build U from the real item at the moment of asking (same code path dream.py uses)
        now = time.time()
        with contextlib.closing(sqlite3.connect(path)) as db, db:
            db.execute('CREATE TABLE IF NOT EXISTS turns (id TEXT PRIMARY KEY, at REAL NOT NULL, data TEXT NOT NULL)')
            for i, a, d in BRUSH:
                db.execute('INSERT OR IGNORE INTO turns VALUES (?,?,?)', (i, a, d))
        item = life_record.games(now, ROOT)[0] if kind == 'game' else life_record.paintings(now, ROOT)[-1]
        U = f"Jasper -- I have something to tell you. {life_record.spoken_sentence(item, now)}"
        seed(path, U)
        reply, err, systems = ask(shim, R, lived=(arm == 'B'))
        sys_text = systems[-1] if systems else ''
        fact_marker = (item['raw'].get('facts') or '')[:60]
        emit({'scenario': sid, 'kind': kind, 'arm': arm, 'U': U, 'R': R, 'reply': reply, 'invalid': (not reply) or bool(err), 'error': err,
              'facts': item['raw'].get('facts'), 'has_facts_in_prompt': bool(fact_marker) and (fact_marker in sys_text or json.dumps(fact_marker, ensure_ascii=False)[1:-1] in sys_text),
              'title': item['raw'].get('title')})
        print(f'  {sid} {arm} facts_in_prompt={bool(fact_marker) and (fact_marker in sys_text or json.dumps(fact_marker, ensure_ascii=False)[1:-1] in sys_text)!s:5} {reply[:120]!r}', flush=True)

after = {p: (os.stat(p).st_mtime_ns, os.stat(p).st_size) for p in watched if os.path.exists(p)}
changed = [os.path.relpath(p, ROOT) for p in watched if p in before and before[p] != after.get(p)]
print('LIVE FILES CHANGED DURING RUN:', changed or 'none', flush=True)
emit({'scenario': 'done', 'live_files_changed': changed})
