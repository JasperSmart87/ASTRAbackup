"""sqlitewal_pkg (Wren for Jasper, 16 Nov 2026; t1473u "id like to not lose any writes", t1475u "yes please").

One way to open her SQLite stores. ASTRA_SQLITE_WAL (default on; "0" = exactly the old per-module connect):
  - the file is put in WAL journal mode once per process (it stays WAL on disk; readers no longer block writers,
    and a writer no longer blocks readers), and every connection waits ASTRA_SQLITE_BUSY_TIMEOUT_MS (default 30000)
    for a lock instead of the old 5-10 s;
  - the module's CREATE ... IF NOT EXISTS schema runs once per process per file, not on every open;
  - read_only=True opens the file with mode=ro, so a read never takes a write lock or a write transaction.
short_timeout(ms) lets the no-lost-write spool (sqlite_spool) retry with a short wait."""
import contextvars
import os
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path

_INIT_DONE = set()
_WAL_DONE = set()
_WAL_TRIED = {}
_STATE_LOCK = threading.Lock()
_SHORT = contextvars.ContextVar('astra_sqlite_short_timeout_ms', default=None)


def _log():
    try:
        import log_bridge  # noqa: PLC0415
        return log_bridge.logger('SQLITE')
    except Exception:  # noqa: BLE001 -- outside the app tree: std logging only
        import logging  # noqa: PLC0415
        return logging.getLogger('SQLITE')


def wal_on():
    return os.environ.get('ASTRA_SQLITE_WAL', '1').strip() != '0'


def busy_ms():
    try:
        return max(1000, min(300000, int(os.environ.get('ASTRA_SQLITE_BUSY_TIMEOUT_MS', '30000'))))
    except ValueError:
        return 30000


@contextmanager
def short_timeout(ms):
    token = _SHORT.set(int(ms))
    try:
        yield
    finally:
        _SHORT.reset(token)


def _key(path):
    try:
        return str(Path(path).resolve())
    except OSError:
        return str(path)


def _ensure_wal(db, path, key):
    """PRAGMA journal_mode=WAL needs a brief exclusive lock; a busy file is tried again on a later open."""
    if key in _WAL_DONE:
        return
    try:
        mode = str(db.execute('PRAGMA journal_mode=WAL').fetchone()[0]).lower()
    except sqlite3.OperationalError as error:
        mode = 'error: ' + str(error)
    if mode == 'wal':
        with _STATE_LOCK:
            first = key not in _WAL_DONE
            _WAL_DONE.add(key)
        if first:
            _log().info('%s journal_mode=wal, busy timeout %d ms' % (Path(path).name, busy_ms()))
    else:
        with _STATE_LOCK:
            n = _WAL_TRIED[key] = _WAL_TRIED.get(key, 0) + 1
        if n in (1, 10, 100):
            _log().warning('%s not switched to WAL yet (%s); tried again on a later open' % (Path(path).name, mode))


def connect(path, *, timeout=10.0, isolation_level='', init=None, read_only=False):
    """A sqlite3 connection to `path`. `timeout` and running `init` on every open are the old behaviour, used
    only when ASTRA_SQLITE_WAL is "0". `init(db)` creates the schema."""
    path = Path(path)
    if not wal_on():
        db = sqlite3.connect(str(path), timeout=timeout, isolation_level=isolation_level)
        if init is not None:
            try:
                init(db)
            except BaseException:
                db.close()
                raise
        return db
    ms = _SHORT.get() or busy_ms()
    key = _key(path)
    existed = path.exists()
    if read_only and existed and key in _WAL_DONE and (init is None or key in _INIT_DONE):
        db = sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=ms / 1000.0,
                             isolation_level=isolation_level)
        db.execute('PRAGMA busy_timeout=%d' % ms)
        return db
    db = sqlite3.connect(str(path), timeout=ms / 1000.0, isolation_level=isolation_level)
    try:
        db.execute('PRAGMA busy_timeout=%d' % ms)
        _ensure_wal(db, path, key)
        if init is not None and (key not in _INIT_DONE or not existed):
            init(db)
            if db.in_transaction:
                db.commit()
            with _STATE_LOCK:
                _INIT_DONE.add(key)
    except BaseException:
        db.close()
        raise
    return db


def journal_mode(path):
    """Read-only look at a file's journal mode (for checks); never changes it."""
    from contextlib import closing  # noqa: PLC0415
    with closing(sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True, timeout=5)) as db:
        return str(db.execute('PRAGMA journal_mode').fetchone()[0]).lower()
