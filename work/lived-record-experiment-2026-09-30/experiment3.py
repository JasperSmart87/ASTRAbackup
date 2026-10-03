"""Lived-record experiment. Config frozen in PREDECLARATION.txt (sha256 in PREDECLARATION.sha256). No retries; every reply stored verbatim."""
import contextlib, glob, json, os, sqlite3, sys, tempfile, time
from unittest.mock import patch

HERE = os.path.dirname(os.path.abspath(__file__))
TMP = tempfile.mkdtemp(prefix='lived_exp_')
os.environ['ASTRA_LOG_FILE'] = '0'
os.environ['PYTHONDONTWRITEBYTECODE'] = '1'
os.environ['ASTRA_TIMING_PATH'] = os.path.join(TMP, 'timing.jsonl')
sys.dont_write_bytecode = True
ROOT = r'C:\Astra\ASTRA-main'
os.chdir(ROOT); sys.path.insert(0, ROOT)
MODEL = 'mistralai/ministral-3-3b'
OUT = os.path.join(HERE, 'results3.jsonl')

watched = glob.glob(os.path.join(ROOT, '*.sqlite3')) + glob.glob(os.path.join(ROOT, '*.json')) + glob.glob(os.path.join(ROOT, '*.jsonl')) + glob.glob(os.path.join(ROOT, 'logs', '*'))
before = {p: (os.stat(p).st_mtime_ns, os.stat(p).st_size) for p in watched}

import turn_journal, continuity_ledger, memory_agent, daily_tools, life_record
continuity_ledger.bridge_ref = lambda *a, **k: None
LIVE = turn_journal.PATH

LAST = {'block': None}
_orig_build = life_record.build


def _wrapped(*a, **k):
    r = _orig_build(*a, **k)
    LAST['block'] = r
    return r


life_record.build = _wrapped

COLD_SELF = ['so what are you thinking about?', 'tell me your thoughts Astra', 'how have you been?', 'what have you been up to?', 'how are you feeling?',
             'what would you like to do Astra?', 'tell me about your week', 'how was your day?', 'are you here with me?', 'what should your focus be?']
COLD_CONTROL = ['hello Astra', 'All roses are flowers. Some flowers fade quickly. Does it follow that some roses fade quickly?', 'what is 17 times 23?', 'why?']
SEGMENTS = [('S1', '2026-09-29 14:08', '2026-09-29 15:01'), ('S2', '2026-09-29 20:14', '2026-09-29 21:10'),
            ('S3', '2026-09-29 21:11', '2026-09-29 23:00'), ('S4', '2026-09-27 10:46', '2026-09-27 11:29'),
            ('S5', '2026-09-27 18:44', '2026-09-27 19:07'), ('S6', '2026-09-24 19:37', '2026-09-24 20:03')]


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
        except Exception as e:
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


def ask(shim, msg, speaker, arm):
    os.environ['ASTRA_LIVED_RECORD'] = '1' if arm == 'B' else '0'
    shim.last = ''; shim.error = None; LAST['block'] = None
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
    return reply, (shim.error or err), LAST['block']


def emit(rec):
    with open(OUT, 'a', encoding='utf-8') as f:
        f.write(json.dumps(rec, ensure_ascii=False) + '\n')


# PART 1: cold probes. Self probes: B2 only (round 1 holds A and B1). Controls: A0 and B2 with the clock frozen (ASTRA_SITUATED=0).
shim = Shim()
for k, q in enumerate(COLD_SELF):
    new_journal(f'cold_self{k}_B')
    reply, err, block = ask(shim, q, 'Jasper', 'B')
    cue = life_record.wants(q, 'Jasper')
    emit({'part': 1, 'kind': 'self', 'id': f'S{k + 1}', 'arm': 'B3', 'said': q, 'reply': reply, 'cue': cue, 'block': block, 'invalid': (not reply) or bool(err), 'error': err})
    print(f'  P1 S{k+1:<2} B3 cue={cue} block={"yes" if block else "no "} {reply[:80]!r}', flush=True)
os.environ['ASTRA_SITUATED'] = '0'
import grounded_present as _gp
_orig_gp_build = _gp.build
_gp.build = lambda **k: _orig_gp_build(**{**k, 'now': 1790000000.0})
for k, q in enumerate(COLD_CONTROL):
    for arm, tag in (('A', 'A0'), ('B', 'B3')):
        new_journal(f'cold_control{k}_{arm}')
        reply, err, block = ask(shim, q, 'Jasper', arm)
        emit({'part': 1, 'kind': 'control', 'id': f'C{k + 1}', 'arm': tag, 'said': q, 'reply': reply, 'cue': life_record.wants(q, 'Jasper'), 'block': block,
              'invalid': (not reply) or bool(err), 'error': err})
        print(f'  P1 C{k+1} {tag} {reply[:70]!r}', flush=True)
os.environ.pop('ASTRA_SITUATED', None)
_gp.build = _orig_gp_build

# PART 2: real conversations
for seg, a, b in SEGMENTS:
    lo, hi = ts(a), ts(b) + 59
    idx = next(i for i, r in enumerate(real) if lo <= r['at'] <= hi)
    msgs = [r for r in real if lo <= r['at'] <= hi]
    seeds = real[max(0, idx - 6):idx]
    print(f'== {seg}: {len(msgs)} messages', flush=True)
    for arm in 'B':
        path = new_journal(f'{seg}_{arm}')
        base = time.time() - 4 * 3600
        for i, r in enumerate(seeds):
            put(path, r.get('speaker') or '', r['request'], r['response'], at=base + i)
        s2 = Shim()
        for n, r in enumerate(msgs):
            reply, err, block = ask(s2, r['request'], r.get('speaker'), arm)
            put(path, r.get('speaker') or '', r['request'], reply or '[no reply]')
            cue = life_record.wants(r['request'], r.get('speaker'))
            emit({'part': 2, 'segment': seg, 'arm': 'B3', 'n': n, 'said': r['request'], 'reply': reply, 'cue': cue, 'block': block,
                  'invalid': (not reply) or bool(err), 'error': err})
            print(f'  {seg}{arm} {n:2d} cue={int(cue)} block={"y" if block else "-"} {reply[:60]!r}', flush=True)

after = {p: (os.stat(p).st_mtime_ns, os.stat(p).st_size) for p in watched if os.path.exists(p)}
changed = [os.path.relpath(p, ROOT) for p in watched if p in before and before[p] != after.get(p)]
print('LIVE FILES CHANGED DURING RUN:', changed or 'none', flush=True)
emit({'part': 0, 'kind': 'done', 'live_files_changed': changed})
