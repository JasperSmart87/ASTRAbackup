"""Append-only per-session Watch evidence, separate from bounded live context."""
import base64
import json
import math
import os
from pathlib import Path
import re
import threading
import uuid

from filelock import FileLock

_lock = threading.RLock()


class TimelineError(RuntimeError):
    """Retained timeline damage must not be mistaken for missing evidence."""


def folder(session):
    import watch_memory
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,80}', str(session)):
        raise ValueError('Invalid Watch session id')
    return Path(watch_memory.EVENTS_PATH).parent / 'watch_timelines' / str(session)


def _at(value):
    if isinstance(value, bool):
        raise ValueError('invalid capture time')
    try:
        at = float(value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError('invalid capture time') from None
    if not math.isfinite(at) or at < 0:
        raise ValueError('invalid capture time')
    return at


def _row(value):
    if not isinstance(value, dict):
        raise ValueError('expected an event object')
    _at(value.get('at'))
    if 'end' in value and _at(value['end']) < _at(value['at']):
        raise ValueError('event ends before it starts')
    return value


def _constant(value):
    raise ValueError('nonfinite JSON number')


def _rows(path):
    try:
        with path.open(encoding='utf-8-sig') as stream:
            result = []
            for index, line in enumerate(stream, 1):
                if not line.strip():
                    continue
                try:
                    result.append(_row(json.loads(line, parse_constant=_constant)))
                except ValueError:
                    raise TimelineError(f'Watch timeline: invalid event at line {index}') from None
            return sorted(result, key=lambda row: _at(row['at']))
    except FileNotFoundError:
        return []
    except (OSError, UnicodeError):
        raise TimelineError('Watch timeline: unreadable evidence') from None


def _separator(path):
    """Validate an unterminated tail before adding a newline; preserve torn data."""
    try:
        with path.open('rb') as stream:
            stream.seek(0, os.SEEK_END)
            pos = stream.tell()
            if not pos:
                return ''
            stream.seek(-1, os.SEEK_END)
            if stream.read(1) == b'\n':
                return ''
            data = b''
            while pos > 0 and b'\n' not in data:
                width = min(pos, 4096); pos -= width
                stream.seek(pos); data = stream.read(width) + data
            tail = data.rsplit(b'\n', 1)[-1].decode('utf-8-sig').strip()
            if tail:
                _row(json.loads(tail, parse_constant=_constant))
            return '\n'
    except FileNotFoundError:
        return ''
    except (ValueError, UnicodeError, OSError):
        raise TimelineError('Watch timeline: damaged or unreadable tail; append blocked') from None


def append(session, event, frames=None):
    row = dict(_row(event))
    prepared = []
    if frames:
        prefix = uuid.uuid4().hex
        row['frames'] = []
        # Validate every frame and the serialized event before publishing any
        # file, so bad input cannot leave a plausible partial sequence.
        for i, frame in enumerate(frames):
            if not isinstance(frame, dict):
                raise ValueError('Invalid Watch frame')
            _at(frame.get('at'))
            raw = base64.b64decode(frame['b64'], validate=True)
            if not raw:
                raise ValueError('Empty Watch frame')
            name = f'{prefix}-{i}.jpg'
            prepared.append((name, raw))
            row['frames'].append({'file': name, 'at': frame['at']})
    encoded = json.dumps(row, ensure_ascii=False, allow_nan=False) + '\n'
    with _lock:
        target = folder(session); target.mkdir(parents=True, exist_ok=True)
        with FileLock(str(target / '.timeline.lock'), timeout=10):
            path = target / 'timeline.jsonl'
            separator = _separator(path)
            for name, raw in prepared:
                with (target / name).open('xb') as stream:
                    stream.write(raw); stream.flush(); os.fsync(stream.fileno())
            with path.open('a', encoding='utf-8') as stream:
                stream.write(separator + encoded)
                stream.flush(); os.fsync(stream.fileno())
    return row


def all_events(session):
    with _lock:
        target = folder(session)
        path = target / 'timeline.jsonl'
        if not path.exists():
            return []
        # Same writer lock also protects readers in a second native process
        # from observing a record halfway through its write.
        with FileLock(str(target / '.timeline.lock'), timeout=10):
            return _rows(path)


def read(session, offset=0, limit=12):
    rows = all_events(session)
    offset = max(0, int(offset)); limit = max(1, min(24, int(limit)))
    selected = rows[offset:offset + limit]
    return {'session_id': session, 'events': selected, 'total_events': len(rows),
            'next_offset': offset + limit if offset + limit < len(rows) else None,
            'guidance': 'Ordered captured evidence, not a complete video transcript. Visual entries are model interpretations of the referenced frames. Audio remains separately sourced. Do not invent actions across gaps.'}
