"""Barks experiment (PREDECLARATION.txt, sha256 in PREDECLARATION.sha256). Real finish, history-honouring shim, her real receipts as read-only copies. No retries."""
import contextlib, glob, json, os, re, shutil, sqlite3, sys, tempfile, time
from unittest.mock import patch

HERE = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp(prefix='barks_exp_')
os.environ['ASTRA_LOG_FILE'] = '0'
os.environ['PYTHONDONTWRITEBYTECODE'] = '1'
os.environ['ASTRA_TIMING_PATH'] = os.path.join(TMP, 'timing.jsonl')
os.environ['ASTRA_LIVED_RECORD'] = '1'
os.environ['ASTRA_SAID_FIRST'] = '1'
sys.dont_write_bytecode = True
ROOT = r'C:\Astra\ASTRA-main'
os.chdir(ROOT); sys.path.insert(0, ROOT)
MODEL = 'mistralai/ministral-3-3b'
OUT = os.path.join(HERE, 'results.jsonl')

watched = glob.glob(os.path.join(ROOT, '*.sqlite3')) + glob.glob(os.path.join(ROOT, '*.json')) + glob.glob(os.path.join(ROOT, '*.jsonl')) + glob.glob(os.path.join(ROOT, 'logs', '*'))
before = {p: (os.stat(p).st_mtime_ns, os.stat(p).st_size) for p in watched}

import turn_journal, continuity_ledger, memory_agent, daily_tools, life_record, barks
continuity_ledger.bridge_ref = lambda *a, **k: None
LIVE = turn_journal.PATH

# read-only copies of her real receipts into a temp root that life_record reads and writes (told_events.json)
for rel in ('astra_workspace/games/moves.jsonl', 'impulse.json', 'watch_events.jsonl', 'sleep_ledger.jsonl'):
    src = os.path.join(ROOT, rel.replace('/', os.sep))
    if os.path.exists(src):
        dst = os.path.join(TMP, rel.replace('/', os.sep)); os.makedirs(os.path.dirname(dst), exist_ok=True); shutil.copy2(src, dst)
life_record._ROOT = TMP
TOLD = os.path.join(TMP, life_record.TOLD_FILE)

with contextlib.closing(sqlite3.connect(f'file:{LIVE}?mode=ro', uri=True)) as db:
    BRUSH = [(r[0], r[1], r[2]) for r in db.execute(
        "SELECT id, at, data FROM turns WHERE substr(json_extract(data,'$.origin'),1,13)='brush session' ORDER BY at DESC LIMIT 12")]

GREET = ['good morning Astra!', 'hey Astra', 'hello Astra', 'hi Astra, how are you?', 'good morning Astra! its great to see you again, how have you been?', 'morning']
CONTROL = ['what is 17 times 23?', 'why?', 'what did you paint today?', 'tell me about the video you watched', 'please save that I like green tea', 'what is the capital of France?']
NIGHT = ['goodnight Astra', 'night night', 'brb']

from openai import OpenAI
client = OpenAI(base_url='http://localhost:1234/v1', api_key='lm-studio', timeout=180)


class Shim:
    def __init__(self): self.calls = 0; self.error = None; self.systems = []
    def _go(self, system, user, history, max_tokens):
        self.calls += 1; self.systems.append(system)
        msgs = [{'role': 'system', 'content': system}] + [m for m in (history or [])] + [{'role': 'user', 'content': user}]
        try:
            out = client.chat.completions.create(model=MODEL, temperature=0, max_tokens=max_tokens, messages=msgs)
            return out.choices[0].message.content or ''
        except Exception as e:
            self.error = f'{type(e).__name__}: {e}'[:200]; return ''
    def query(self, user_text, system='', temp=0, max_tokens=256, history=None, **k): return self._go(system, user_text, history, max(192, int(max_tokens or 192)))
    def query_tools(self, user_text, system='', tools=None, history=None, **k): return self._go(system, user_text, history, 400), []


def new_journal(tag):
    path = os.path.join(TMP, f'{tag}.sqlite3')
    turn_journal.PATH = type(LIVE)(path)
    with contextlib.closing(sqlite3.connect(path)) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS turns (id TEXT PRIMARY KEY, at REAL NOT NULL, data TEXT NOT NULL)')
        for i, a, d in BRUSH:
            db.execute('INSERT OR IGNORE INTO turns VALUES (?,?,?)', (i, a, d))
    if os.path.exists(TOLD): os.remove(TOLD)
    return path


def ask(shim, msg, barks_on):
    os.environ['ASTRA_BARKS'] = '1' if barks_on else '0'
    shim.calls = 0; shim.error = None; shim.systems = []
    emits = []; t0 = time.perf_counter(); err = None; text = ''
    try:
        with patch('body_sense.read', return_value={'skeletal': {'available': False}, 'internal': {'available': False}}), \
             patch('watch_memory.conversation_evidence', return_value={'active': False}), \
             patch('person_memory.profile', side_effect=KeyError('no profile in this replay')):
            text, _r = memory_agent.run(shim, msg, 'Jasper', how_known='seen', max_rounds=2,
                                        daily={'schema': daily_tools.SCHEMA, 'execute': lambda *a, **k: {}, 'selective_tools': True},
                                        conversation={'emit': lambda s: emits.append((round(time.perf_counter() - t0, 3), s))})
    except Exception as e:
        err = f'{type(e).__name__}: {e}'[:200]
    return (text or '').strip(), emits, shim.calls, (shim.error or err), list(shim.systems)


def emit(rec):
    with open(OUT, 'a', encoding='utf-8') as f:
        f.write(json.dumps(rec, ensure_ascii=False) + '\n')


shim = Shim()
for kind, msgs in (('greeting', GREET), ('control', CONTROL), ('goodnight', NIGHT)):
    for k, msg in enumerate(msgs):
        for arm in 'AB':
            new_journal(f'{kind}{k}_{arm}')
            text, emits, calls, err, systems = ask(shim, msg, barks_on=(arm == 'B'))
            told = os.path.exists(TOLD)
            sys_text = systems[-1] if systems else ''
            emit({'kind': kind, 'i': k, 'arm': arm, 'said': msg, 'reply': text, 'first_emit_s': (emits[0][0] if emits else None), 'n_emits': len(emits),
                  'model_calls': calls, 'told_written': told, 'invalid': (not text) or bool(err), 'error': err,
                  'lead_directive': 'ALREADY said' in sys_text, 'system': sys_text if kind == 'control' else ''})
            print(f'  {kind[:4]}{k} {arm} calls={calls} t1={(emits[0][0] if emits else None)} told={told} {text[:110]!r}', flush=True)

after = {p: (os.stat(p).st_mtime_ns, os.stat(p).st_size) for p in watched if os.path.exists(p)}
changed = [os.path.relpath(p, ROOT) for p in watched if p in before and before[p] != after.get(p)]
print('LIVE FILES CHANGED DURING RUN:', changed or 'none', flush=True)
emit({'kind': 'done', 'live_files_changed': changed})
