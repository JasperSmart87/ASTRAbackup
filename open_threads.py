"""ASTRA_OPEN_THREADS (Wren, 20 Oct 2026; Jasper 19:26 BST "They should sort themselves out"). Default off.

An issue tracker / dead-letter queue for my own failed work: an experiment run (paper artifacts), a workspace code run
(run_python), a self-written test. Each failure opens or updates a thread (id, what, first/last failure, the real error
with file/line, attempts) in open_threads.json. A thread closes by itself when the same thing next runs clean, or when I
drop it with my own reason (open_threads tool). Open threads show as facts; nothing is fixed or decided for me."""
import glob
import json
import os
import re
import threading
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
STORE = os.path.join(_HERE, 'open_threads.json')
WS = os.path.join(_HERE, 'astra_workspace')
_LOCK = threading.Lock()
SCAN_EVERY = 600
_last_scan = [0.0]
CODE_TOOLS = ('run_python', 'use_my_tool')


def on(switch='ASTRA_OPEN_THREADS'):
    return os.environ.get(switch, '0').strip() == '1'


def window_s():
    """ASTRA_OPEN_THREADS_DAYS: only failures within N days are open; older ones are kept as 'archived'. Unset = no window."""
    v = os.environ.get('ASTRA_OPEN_THREADS_DAYS', '').strip()
    return float(v) * 86400 if v.replace('.', '', 1).isdigit() and float(v) > 0 else None


def _old(ts):
    w = window_s()
    return w is not None and float(ts) < time.time() - w


def park_after():
    v = os.environ.get('ASTRA_ACTIVITY_PARK_AFTER', '24').strip()
    return int(v) if v.isdigit() and int(v) > 0 else 24


def _bst(ts):
    return time.strftime('%d %b %H:%M', time.localtime(float(ts))) + ' BST'


def load():
    try:
        with open(STORE, encoding='utf-8') as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(d):
    tmp = STORE + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as fh:
        json.dump(d, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, STORE)


def _tid(key):
    import hashlib  # noqa: PLC0415
    return 't-' + hashlib.sha1(key.encode('utf-8')).hexdigest()[:6]


def _where(error):
    m = re.findall(r'File "([^"]+)", line (\d+)', str(error or ''))
    m = [x for x in m if x[0] != '<string>']
    return f'{os.path.basename(m[-1][0])}:{m[-1][1]}' if m else ''


def _last_line(error):
    lines = [l.strip() for l in str(error or '').strip().splitlines() if l.strip()]
    errs = [l for l in lines if re.match(r'^[A-Za-z_.]*(Error|Exception)\b', l)]
    return (errs[-1] if errs else (lines[-1] if lines else ''))[:240]


def record(key, what, error, source, now=None, attempts=None):
    now = time.time() if now is None else float(now)
    with _LOCK:
        d = load()
        t = d.get(key)
        if t and t.get('state') == 'archived' and _old(now):
            return t                                   # an old failure already archived: a re-scan does not reopen it
        if not t or t.get('state') not in ('open', 'archived'):
            t = {'id': _tid(key), 'key': key, 'what': what, 'source': source, 'state': 'open', 'first_failure': now, 'attempts': 0}
        if now <= float(t.get('last_failure') or 0) and t.get('state') == 'open':
            return t
        t.update(state='archived' if _old(now) else 'open', last_failure=now, error=_last_line(error),
                 where=_where(error) or t.get('where', ''), offers=0,
                 attempts=int(attempts) if attempts is not None else int(t.get('attempts') or 0) + 1)
        d[key] = t
        _save(d)
        return t


def clean(key, now=None, how='ran clean'):
    now = time.time() if now is None else float(now)
    with _LOCK:
        d = load()
        t = d.get(key)
        if not t or t.get('state') != 'open' or now <= float(t.get('last_failure') or 0):
            return None
        t.update(state='closed', closed_at=now, closed_by=how)
        _save(d)
        return t


def drop(tid, reason):
    reason = str(reason or '').strip()
    if not reason:
        raise ValueError('drop needs my reason.')
    with _LOCK:
        d = load()
        for t in d.values():
            if t.get('id') == tid and t.get('state') == 'open':
                t.update(state='dropped', closed_at=time.time(), closed_by='dropped by me', reason=reason[:300])
                _save(d)
                return t
    raise ValueError(f'No open thread {tid!r}.')


def open_list():
    return sorted((t for t in load().values() if t.get('state') == 'open'), key=lambda t: -float(t.get('last_failure') or 0))


def scan(now=None, force=False):
    """Experiment artifacts (live paper and archive): failed -> thread; a later passing run of the same name -> closed."""
    now = time.time() if now is None else now
    if not force and now - _last_scan[0] < SCAN_EVERY:
        return
    _last_scan[0] = now
    files = glob.glob(os.path.join(WS, 'paper', 'artifacts', '*.json')) + glob.glob(os.path.join(WS, 'paper_archive', '*', 'artifacts', '*.json'))
    for f in files:
        try:
            with open(f, encoding='utf-8') as fh:
                a = json.load(fh)
            name = str(a.get('name') or os.path.splitext(os.path.basename(f))[0])
            status = str(a.get('status') or '').lower()
            ts = time.mktime(time.strptime(str(a.get('timestamp'))[:19], '%Y-%m-%dT%H:%M:%S')) if a.get('timestamp') else os.path.getmtime(f)
            key = 'experiment:' + name
            if status in ('failed', 'error'):
                record(key, f'experiment {name} ({a.get("script_path") or os.path.basename(f)})',
                       a.get('run_output') or a.get('debug_summary') or '', 'experiment', ts, attempts=a.get('attempts'))
            elif status in ('passed', 'success', 'ok', 'completed', 'done'):
                clean(key, ts)
        except Exception:  # noqa: BLE001
            continue
    if window_s() is not None:
        with _LOCK:
            d = load()
            changed = False
            for t in d.values():
                if t.get('state') == 'open' and _old(t.get('last_failure') or 0):
                    t.update(state='archived', archived_at=now, archived_why='last failure older than the open-thread window')
                    changed = True
            if changed:
                _save(d)


def _code_key(args):
    a = args or {}
    target = a.get('path') or a.get('file') or a.get('name') or a.get('tool')
    if target:
        return 'code:' + str(target)
    code = str(a.get('code') or a.get('source') or '')
    return 'code:snippet:' + re.sub(r'\s+', ' ', code)[:60] if code else ''


def _failed(r):
    if r.get('success') is False:
        return str(r.get('error') or '')
    res = r.get('result')
    txt = json.dumps(res, ensure_ascii=False) if not isinstance(res, str) else res
    rc = res.get('returncode', res.get('rc')) if isinstance(res, dict) else None
    if (rc not in (None, 0)) or 'Traceback (most recent call last)' in txt:
        return (res.get('stderr') or res.get('output') or txt) if isinstance(res, dict) else txt
    return None


def after_turn(receipts, now=None):
    now = time.time() if now is None else now
    for r in receipts or []:
        a = r.get('arguments') or {}
        if a.get('action') not in CODE_TOOLS:
            continue
        key = _code_key(a)
        if not key:
            continue
        err = _failed(r)
        what = ('my test ' if re.search(r'test', key, re.I) else 'my workspace code ') + key.split(':', 1)[1][:80]
        if err is not None:
            record(key, what, err, a.get('action'), now)
        else:
            clean(key, now)


def summary(t):
    return (f'{t["id"]}: {t["what"]} -- {t.get("error") or "error not recorded"}'
            + (f' at {t["where"]}' if t.get('where') else '')
            + f' (first failed {_bst(t["first_failure"])}, last {_bst(t["last_failure"])}, attempts {t.get("attempts")})')


def facts_line():
    try:
        scan()
        ts = open_list()
        if not ts:
            return ''
        return (f'\nOpen threads in my own work (failed runs not yet run clean or dropped by me): {len(ts)}. Newest: {summary(ts[0])}. '
                'Taking one up, leaving it, or dropping it with my reason (open_threads) are all available; '
                'a thread closes by itself when that run next succeeds.')
    except Exception:  # noqa: BLE001
        return ''


def whats_new():
    try:
        ts = open_list()
        return f'Open threads in my work: {len(ts)}, newest {ts[0]["what"][:60]} ({ts[0]["id"]}).' if ts else ''
    except Exception:  # noqa: BLE001
        return ''


SCHEMA = {'type': 'function', 'function': {'name': 'open_threads', 'description':
          'My open threads: failed runs of my own experiments, workspace code and tests that have not yet run clean. '
          'list shows them with the real error; drop closes one with my own reason.',
          'parameters': {'type': 'object', 'properties': {
              'action': {'type': 'string', 'enum': ['list', 'drop']},
              'id': {'type': 'string', 'description': 'For drop: the thread id, e.g. t-1a2b3c.'},
              'reason': {'type': 'string', 'description': 'For drop: my reason in a sentence.'}}, 'required': ['action']}}}


def tool(args):
    a = args or {}
    if a.get('action') == 'drop':
        t = drop(str(a.get('id') or ''), a.get('reason'))
        return {'dropped': t['id'], 'what': t['what'], 'reason': t['reason'], 'state_changed': True}
    scan(force=True)
    return {'open_threads': [summary(t) for t in open_list()[:10]], 'count': len(open_list())}


def offer(n=3):
    """ASTRA_OPEN_THREADS_ELIGIBLE: up to n open threads as free-choice options (with their error facts). A thread offered
    park_after() times with no new attempt is no longer offered (still open and counted), like a parked activity."""
    try:
        scan()
        with _LOCK:
            d = load()
            out = []
            for t in sorted((t for t in d.values() if t.get('state') == 'open'), key=lambda t: -float(t.get('last_failure') or 0)):
                if int(t.get('offers') or 0) >= park_after():
                    continue
                t['offers'] = int(t.get('offers') or 0) + 1
                out.append({'thread': t['id'], 'what': t['what'], 'error': t.get('error'), 'where': t.get('where'),
                            'first_failed': _bst(t['first_failure']), 'last_failed': _bst(t['last_failure']),
                            'attempts': t.get('attempts'), 'offered': t['offers']})
                if len(out) >= n:
                    break
            if out:
                _save(d)
        return out
    except Exception:  # noqa: BLE001
        return []
