"""turn_cache.py -- latency_pkg (Wren for Jasper, 4 Nov 2026). Reuse of reads that are exactly the same within one turn.

Nothing here changes, drops, shortens, reorders or relabels anything she is shown. Every cache returns the very value
a fresh computation would return from the same inputs:
  * a query embedding is reused only for the exact same text, embedder mode and model (a deterministic function);
  * the BOOKS / BODY_STATE text is reused only while every file it is read from is unchanged (size + mtime_ns), the
    date is the same and the same ASTRA_* settings are in force; the body reading passed in must be equal too;
  * the astra_workspace file list is reused only while no directory in it has changed (any file added, removed or
    renamed changes its directory's mtime), and never for longer than WORKSPACE_TTL_S.
Switches (User env vars, each on only when exactly "1"; all off = the code paths of before, untouched):
  ASTRA_DELEGATE_REUSE        the turn's caches stay valid across the hand-off from memory_agent to brain's delegated
                              rebuild (off: they are emptied at the hand-off, so brain rebuilds every read as today).
  ASTRA_ONE_EMBED_PER_TURN    one query embedding per exact text per turn.
  ASTRA_TURN_RECORD_CACHE     BOOKS (record.for_chat) and BODY_STATE (self_state.for_prompt) built once per turn while
                              their source files are unchanged; shared by the tool round, the continuation and the
                              delegated path.
  ASTRA_WORKSPACE_LIST_CACHE  the astra_workspace walk in brain's delegated path, validated by directory mtimes.
Code here never writes her wants or feelings, never writes any of her files and never calls a model.
"""
from __future__ import annotations

import contextlib
import contextvars
import hashlib
import json
import os
import threading
import time

_ROOT = os.path.dirname(os.path.abspath(__file__))
_TURN = contextvars.ContextVar('astra_latency_turn', default=None)
WORKSPACE_TTL_S = 300.0
_WS = {}
_WS_LOCK = threading.Lock()
SWITCHES = ('ASTRA_DELEGATE_REUSE', 'ASTRA_ONE_EMBED_PER_TURN', 'ASTRA_TURN_RECORD_CACHE', 'ASTRA_WORKSPACE_LIST_CACHE')


def _on(name):
    return os.environ.get(name, '0').strip() == '1'


def reuse_on():
    return _on('ASTRA_DELEGATE_REUSE')


def embed_on():
    return _on('ASTRA_ONE_EMBED_PER_TURN')


def record_on():
    return _on('ASTRA_TURN_RECORD_CACHE')


def ws_on():
    return _on('ASTRA_WORKSPACE_LIST_CACHE')


def _log():
    try:
        from log import get_logger
        return get_logger('LATENCY')
    except Exception:  # noqa: BLE001
        return None


def announce():
    """One '[LATENCY] <switch>=1 read at load' line (the logger adds the tag) per switch that is on; none when off."""
    lg = _log()
    if lg is None:
        return
    for n in SWITCHES + ('ASTRA_TIMING_SPANS',):
        if _on(n):
            lg.info(f'{n}=1 read at load')


# ------------------------------------------------------------------ the turn scope
@contextlib.contextmanager
def turn(kind):
    """One turn's caches. Nested calls (memory_agent.run inside brain.think) join the outer turn. All switches off:
    nothing is created and nothing happens."""
    if _TURN.get() is not None or not (reuse_on() or embed_on() or record_on()):
        yield None
        return
    state = {'kind': str(kind), 'embed': {}, 'memo': {}, 'hits': {}, 'misses': {}, 'handoff': None}
    token = _TURN.set(state)
    try:
        yield state
    finally:
        _TURN.reset(token)
        if state['hits'] or state['misses']:
            lg = _log()
            if lg is not None:
                lg.info(f"turn caches ({state['kind']}): reused {_fmt(state['hits'])}; built {_fmt(state['misses'])}"
                        + (f"; hand-off {state['handoff']}" if state['handoff'] else ''))


def _fmt(d):
    return ', '.join(f'{k} {v}' for k, v in sorted(d.items())) or 'none'


def _count(state, which, name):
    state[which][name] = state[which].get(name, 0) + 1


def handoff():
    """memory_agent delegated to brain's own rebuild. ASTRA_DELEGATE_REUSE on: what this turn already built stays
    valid for it. Off: emptied here, so the rebuild reads everything again exactly as before."""
    state = _TURN.get()
    if state is None:
        return
    if reuse_on():
        state['handoff'] = f"kept {len(state['embed'])} embedding(s), {len(state['memo'])} record text(s)"
    else:
        state['embed'].clear()
        state['memo'].clear()
        state['handoff'] = 'emptied (ASTRA_DELEGATE_REUSE off)'


def current():
    return _TURN.get()


# ------------------------------------------------------------------ query embeddings
def embed_get(key):
    state = _TURN.get()
    if state is None or not embed_on():
        return None
    vec = state['embed'].get(key)
    if vec is not None:
        _count(state, 'hits', 'embedding')
        return list(vec)
    return None


def embed_put(key, vec):
    state = _TURN.get()
    if state is None or not embed_on():
        return
    _count(state, 'misses', 'embedding')
    state['embed'][key] = list(vec)


# ------------------------------------------------------------------ record texts (BOOKS / BODY_STATE)
def _stat(path):
    try:
        st = os.stat(path)
        return (path, st.st_size, st.st_mtime_ns)
    except OSError:
        return (path, None, None)


def _stats(paths):
    out = []
    for p in paths:
        p = str(p)
        out.append(_stat(p))
        for sib in (p + '.tmp', p + '.bak'):
            if os.path.exists(sib):
                out.append(_stat(sib))
    return tuple(out)


def _env_key():
    """The ASTRA_* settings in force, as one digest (never shown or stored anywhere)."""
    h = hashlib.sha256()
    for k in sorted(k for k in os.environ if k.startswith('ASTRA_')):
        h.update(k.encode('utf-8', 'replace') + b'=' + os.environ.get(k, '').encode('utf-8', 'replace') + b'\0')
    return h.hexdigest()


def _p(name):
    return os.path.join(_ROOT, name)


def books_key():
    """Everything record.for_chat() reads: body_questions, people, qualia, sleep ledger, friction; today's date."""
    people = os.environ.get('ASTRA_PEOPLE_PATH') or _p('people.json')
    return ('books', time.strftime('%Y-%m-%d'), _env_key(),
            _stats([_p('body_questions.json'), people, _p('qualia.json'), _p('sleep_ledger.jsonl'), _p('friction.json')]))


# Keys interoception adds from live overlays (mirror, sight, watch). self_state.physical/emotional and qualia.region
# never read them, so they are left out of the comparison of two body readings.
_OVERLAY_ONLY = ('mirror', 'sees_age_s', 'sees', 'did', 'doing', 'seeChange', 'watch')


def body_state_key(body):
    """Everything self_state.for_prompt(body) reads: the body reading (or interoception.json when none is passed),
    the sleep ledger, affect, qualia, acceptance, body questions, friction, preoccupations; date; ASTRA_* settings."""
    if isinstance(body, dict):
        try:
            b = json.dumps({k: v for k, v in body.items() if k not in _OVERLAY_ONLY}, sort_keys=True, default=repr)
        except Exception:  # noqa: BLE001
            return None
        src = ('given', hashlib.sha256(b.encode('utf-8', 'replace')).hexdigest())
    elif body is None:
        src = ('live',) + _stats([_p('interoception.json')])
    else:
        return None
    acc = os.environ.get('ASTRA_ACCEPTANCE_PATH') or _p('acceptance_state.json')
    return ('body_state', src, time.strftime('%Y-%m-%d'), _env_key(),
            _stats([_p('sleep_ledger.jsonl'), _p('affect.json'), _p('qualia.json'), acc, _p('acceptance_state.json'),
                    _p('body_questions.json'), _p('friction.json'), _p('preoccupations.json')]))


def _memo(name, key_fn, build):
    """build() once per turn while key_fn() is unchanged (ASTRA_TURN_RECORD_CACHE). The text is kept only if nothing it
    reads changed while it was being built. Off, outside a turn, or no key: build(), exactly as before."""
    state = _TURN.get()
    if state is None or not record_on():
        return build()
    key = key_fn()
    if key is None:
        return build()
    k = (name, key)
    if k in state['memo']:
        _count(state, 'hits', name)
        return state['memo'][k]
    value = build()
    if isinstance(value, str) and key_fn() == key:
        state['memo'][k] = value
    _count(state, 'misses', name)
    return value


def memo_books(build):
    return _memo('books', books_key, build)


def memo_body_state(body, build):
    return _memo('body_state', lambda: body_state_key(body), build)


# ------------------------------------------------------------------ astra_workspace listing
def _walk(top):
    files, dirs = [], {}
    for root, _, names in os.walk(top):
        try:
            dirs[root] = os.stat(root).st_mtime_ns
        except OSError:
            dirs[root] = None
        for name in names:
            files.append(os.path.relpath(os.path.join(root, name), top))
    return sorted(files), dirs


def _unchanged(dirs):
    for d, m in dirs.items():
        try:
            if os.stat(d).st_mtime_ns != m:
                return False
        except OSError:
            return False
    return True


def workspace_files(top):
    """The same sorted relative paths as brain's os.walk loop. Reused only while every directory's mtime is the same
    as when it was walked (a new, removed or renamed file changes it) and for at most WORKSPACE_TTL_S."""
    top = str(top)
    now = time.time()
    with _WS_LOCK:
        entry = _WS.get(top)
    if entry and now - entry['at'] < WORKSPACE_TTL_S and entry['dirs'] and _unchanged(entry['dirs']):
        state = _TURN.get()
        if state is not None:
            _count(state, 'hits', 'workspace_list')
        return list(entry['files'])
    before = {}
    try:
        before = os.stat(top).st_mtime_ns
    except OSError:
        before = None
    files, dirs = _walk(top)
    if before is not None and dirs.get(top) == before:
        with _WS_LOCK:
            _WS[top] = {'at': now, 'files': list(files), 'dirs': dirs}
    else:
        with _WS_LOCK:
            _WS.pop(top, None)
    state = _TURN.get()
    if state is not None:
        _count(state, 'misses', 'workspace_list')
    return files
