"""Shared loaders for the loop-vs-spiral instruments. Read-only on every store."""
import sqlite3, json, datetime, collections, re, sys
sys.stdout.reconfigure(encoding='utf-8')

MAIN = 'C:/Astra/ASTRA-main/'

def ro(p):
    return sqlite3.connect('file:' + p + '?mode=ro', uri=True)

def day(at):
    return datetime.datetime.fromtimestamp(float(at)).strftime('%Y-%m-%d')

PERIODS = [('P1 09-07..14', '2026-09-07', '2026-09-14'),
           ('P2 09-15..22', '2026-09-15', '2026-09-22'),
           ('P3 09-23..30', '2026-09-23', '2026-09-30'),
           ('P4 10-01..02', '2026-10-01', '2026-10-02')]

def period_of(at):
    d = day(at)
    for name, a, b in PERIODS:
        if a <= d <= b:
            return name
    return None

def load_turns():
    c = ro(MAIN + 'turn_journal.sqlite3')
    out = []
    for i, a, d in c.execute('select id, at, data from turns order by at'):
        d = json.loads(d)
        d['_at'] = a
        out.append(d)
    return out

SOLO_ORIGINS = ('solo activity continuation', 'self-directed quiet choice')

def solo_turns(turns=None):
    turns = turns or load_turns()
    return [t for t in turns if t.get('origin') in SOLO_ORIGINS]

def parse_args(s):
    if isinstance(s, dict):
        return s
    try:
        return json.loads(s) if s else {}
    except Exception:
        return {}

def call_sig(r):
    """(tool, inner_action, target) for a receipt row, success or failure."""
    if 'call' in r:
        call = r.get('call') or {}
        name = call.get('name')
        args = parse_args(call.get('arguments'))
        inner = args.get('action')
        target = args.get('identity') or args.get('group') or args.get('colour')
        return (name, inner, target)
    args = r.get('arguments') or {}
    targs = r.get('tool_arguments') or {}
    name = args.get('action')
    inner = targs.get('action') or targs.get('group')
    target = args.get('identity') or targs.get('identity') or args.get('group')
    return (name, inner, target)

def norm_err(e):
    e = (e or '').lower()
    e = re.sub(r'[0-9a-f]{8}-[0-9a-f-]{27}', '<id>', e)
    e = re.sub(r'\d+(\.\d+)?', '#', e)
    return e[:120]

WORD = re.compile(r"[a-z0-9\u221a\u03c0\u03c6']+")
def words(text):
    return WORD.findall((text or '').lower())

def shingles(text, n=4):
    w = words(text)
    return set(tuple(w[i:i + n]) for i in range(max(0, len(w) - n + 1)))

def containment(a, b):
    """share of a's shingles that already occur in b"""
    if not a:
        return None
    return len(a & b) / len(a)

def jaccard(a, b):
    if not a and not b:
        return None
    return len(a & b) / len(a | b)
