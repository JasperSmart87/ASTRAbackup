"""Short-lived activity display. It never claims feelings or moves the body."""
from contextlib import contextmanager
import threading
import time
import uuid

_lock = threading.RLock()
_active = {}
_recent = None


@contextmanager
def doing(kind, label):
    global _recent
    key = str(uuid.uuid4())
    row = {'kind': kind, 'label': label, 'started_at': time.time(), 'status': 'active'}
    with _lock:
        _active[key] = row
    try:
        yield
    except BaseException:
        row['status'] = 'failed'
        raise
    finally:
        with _lock:
            _active.pop(key, None)
            _recent = dict(row, status='finished' if row['status'] == 'active' else row['status'], ended_at=time.time())


def snapshot():
    with _lock:
        rows = list(_active.values())
        # A human conversation takes precedence over background display.
        human = [r for r in rows if r['kind'] == 'conversation']
        current = (human or rows)[-1] if rows else None
        return {'current': dict(current) if current else None,
                'recent': dict(_recent) if _recent and time.time()-_recent['ended_at'] < 30 else None,
                'source': 'running application operations, not inferred emotion'}
