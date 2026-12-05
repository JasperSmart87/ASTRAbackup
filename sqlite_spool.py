"""sqlitewal_pkg stage 3 (Wren for Jasper, 16 Nov 2026; t1473u "id like to not lose any writes").

ASTRA_SQLITE_SPOOL (default on; "0" = a busy database raises to the caller exactly as before). A registered write
(memory_catalog capture -- touch and vessel memories go through it -- and the turn journal's record, checkpoint,
present and record_delivery) that still finds its database locked after the busy timeout and a few short retries is
appended, fsynced, to <database>.spool.jsonl beside the file, and a background writer applies the spool in order.
While a database has a spool waiting, its new writes join the end of the spool so the order is kept. A write the
database refuses on replay for a reason other than a lock (for example its turn is gone) is kept in
<database>.spool.rejected.jsonl with the reason, never silently dropped. Any spool left by an earlier run is
flushed when its module is imported at startup. Log lines: [SQLITE_SPOOL] spooled / flushed / rejected."""
import json
import os
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import sqlite_conn

_HANDLERS = {}
_FLUSH_LOCKS = {}
_APPEND_LOCKS = {}
_WAKE = threading.Event()
_THREAD = {'t': None}
_MAX_PER_FLUSH = 100
_START_LOCK = threading.Lock()


def _log():
    return sqlite_conn._log()


def on():
    return os.environ.get('ASTRA_SQLITE_SPOOL', '1').strip() != '0'


def _retries():
    try:
        return max(0, min(10, int(os.environ.get('ASTRA_SQLITE_RETRIES', '3'))))
    except ValueError:
        return 3


def is_busy(error):
    if not isinstance(error, sqlite3.OperationalError):
        return False
    text = str(error).lower()
    return 'locked' in text or 'busy' in text


def register(name, path_fn, ops):
    """path_fn() -> the database Path (read each time, so tests that move PATH move the spool too)."""
    _HANDLERS[name] = (path_fn, dict(ops))
    _FLUSH_LOCKS.setdefault(name, threading.Lock())
    _APPEND_LOCKS.setdefault(name, threading.Lock())
    if on() and pending(name):
        _start()
        _WAKE.set()


def spool_path(name):
    p = Path(_HANDLERS[name][0]())
    return p.with_name(p.name + '.spool.jsonl')


def pending(name):
    try:
        return spool_path(name).stat().st_size > 0
    except OSError:
        return False


@contextmanager
def _file_lock(path, timeout=60.0):
    """Cross-process lock on <spool>.lock (byte 0). Released when the handle closes, also if the process dies."""
    lp = str(path) + '.lock'
    f = open(lp, 'a+b')
    locked = False
    deadline = time.monotonic() + timeout
    try:
        while True:
            try:
                if os.name == 'nt':
                    import msvcrt  # noqa: PLC0415
                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl  # noqa: PLC0415
                    fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                locked = True
                break
            except OSError:
                if time.monotonic() > deadline:
                    break   # better to write the line unlocked than to lose it
                time.sleep(0.05)
        yield locked
    finally:
        if locked:
            try:
                if os.name == 'nt':
                    import msvcrt  # noqa: PLC0415
                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl  # noqa: PLC0415
                    fcntl.flock(f.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
        f.close()


def _append(name, op, payload, reason):
    path = spool_path(name)
    entry = {'v': 1, 'db': name, 'op': op, 'spooled_at': time.time(), 'pid': os.getpid(),
             'reason': str(reason)[:200], 'payload': payload}
    line = json.dumps(entry, ensure_ascii=False, default=str)
    path.parent.mkdir(parents=True, exist_ok=True)
    with _APPEND_LOCKS[name], _file_lock(path):
        with open(path, 'a', encoding='utf-8') as f:
            f.write(line + '\n')
            f.flush()
            os.fsync(f.fileno())
        waiting = _count(path)
    _log().warning('[SQLITE_SPOOL] %s %s spooled (%s); %d waiting in %s; the background writer will apply it'
                   % (name, op, str(reason)[:120], waiting, path.name))
    _start()
    _WAKE.set()


def _count(path):
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return sum(1 for line in f if line.strip())
    except OSError:
        return 0


def write(name, op, payload, fallback=None):
    """Apply one registered write now; if the database stays locked, spool it. Returns the handler's value,
    or `fallback` when spooled. Errors other than a lock reach the caller unchanged."""
    handler = _HANDLERS[name][1][op]
    if not on():
        return handler(payload)
    if pending(name):
        flush(name, block=False)
        if pending(name):
            _append(name, op, payload, 'earlier writes to this database are still waiting in the spool')
            return fallback
    last = None
    for attempt in range(_retries() + 1):
        try:
            if attempt == 0:
                return handler(payload)
            with sqlite_conn.short_timeout(2000):
                return handler(payload)
        except sqlite3.OperationalError as error:
            if not is_busy(error):
                raise
            last = error
            time.sleep((0.2, 0.5, 1.0)[min(attempt, 2)])
    try:
        _append(name, op, payload, f'{last} after {_retries() + 1} tries')
    except Exception:  # noqa: BLE001 -- the spool itself failed: the caller gets the database error, as before
        raise last
    return fallback


def flush(name, block=True):
    """Apply waiting spool lines in order. Stops at the first one still locked. Returns how many were applied."""
    if name not in _HANDLERS or not pending(name):
        return 0
    lock = _FLUSH_LOCKS[name]
    if not lock.acquire(blocking=block, timeout=30 if block else -1):
        return 0
    applied = rejected = left = 0
    first_at = None
    try:
        path = spool_path(name)
        ops = _HANDLERS[name][1]
        with _APPEND_LOCKS[name], _file_lock(path) as locked:
            if not locked:
                return 0
            try:
                with open(path, 'r', encoding='utf-8') as f:
                    lines = [line for line in f.read().splitlines() if line.strip()]
            except OSError:
                return 0
            done = 0
            for line in lines[:_MAX_PER_FLUSH]:
                try:
                    entry = json.loads(line)
                    handler = ops[entry['op']]
                except (ValueError, KeyError, TypeError) as error:
                    _reject(path, line, f'unreadable spool line: {error}')
                    rejected += 1
                    done += 1
                    continue
                first_at = first_at or entry.get('spooled_at')
                try:
                    with sqlite_conn.short_timeout(5000):
                        handler(entry['payload'], replay=entry)
                    applied += 1
                except sqlite3.OperationalError as error:
                    if is_busy(error):
                        break
                    _reject(path, line, str(error))
                    rejected += 1
                except Exception as error:  # noqa: BLE001 -- refused on replay: kept with its reason
                    _reject(path, line, f'{type(error).__name__}: {error}')
                    rejected += 1
                done += 1
            if done:
                rest = lines[done:]
                if rest:
                    tmp = path.with_name(path.name + '.tmp')
                    with open(tmp, 'w', encoding='utf-8') as f:
                        f.write('\n'.join(rest) + '\n')
                        f.flush()
                        os.fsync(f.fileno())
                    os.replace(tmp, path)
                else:
                    with open(path, 'w', encoding='utf-8') as f:
                        f.flush()
                        os.fsync(f.fileno())
                left = len(rest)
        if applied or rejected:
            since = time.strftime('%H:%M:%S', time.localtime(first_at)) if first_at else '?'
            _log().info('[SQLITE_SPOOL] %s flushed %d spooled write(s) (oldest spooled at %s)%s; %d left'
                        % (name, applied, since, f', {rejected} rejected' if rejected else '', left))
        return applied
    finally:
        lock.release()


def _reject(path, line, reason):
    out = path.with_name(path.name.replace('.spool.jsonl', '.spool.rejected.jsonl'))
    try:
        with open(out, 'a', encoding='utf-8') as f:
            f.write(json.dumps({'rejected_at': time.time(), 'reason': str(reason)[:300], 'line': line},
                               ensure_ascii=False) + '\n')
            f.flush()
            os.fsync(f.fileno())
    except OSError:
        pass
    _log().warning('[SQLITE_SPOOL] a spooled write was refused on replay (%s); kept in %s' % (str(reason)[:160], out.name))


def _loop():
    while True:
        _WAKE.wait(2.0)
        _WAKE.clear()
        for name in list(_HANDLERS):
            try:
                if pending(name):
                    flush(name)
            except Exception as error:  # noqa: BLE001 -- the writer must keep running
                _log().error('[SQLITE_SPOOL] %s flush stopped: %s; tried again shortly' % (name, error))
                time.sleep(2.0)


def _start():
    with _START_LOCK:
        t = _THREAD['t']
        if t is None or not t.is_alive():
            t = threading.Thread(target=_loop, name='astra-sqlite-spool', daemon=True)
            _THREAD['t'] = t
            t.start()
