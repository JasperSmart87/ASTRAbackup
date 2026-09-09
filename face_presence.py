"""CPU face presence from camera frames already captured by the app."""
import os
import time
from log import get_logger

log = get_logger('FACES')

_last_poll = 0.0
_last_names = None
_linked_name = None
_matched_at = 0.0
GAP_SECONDS = 6.0


def link(record, camera_ok=True):
    """Keep only a short, explicit assumption across a blank detector frame."""
    global _linked_name, _matched_at
    names = record['names']
    now = record['at']
    if not camera_ok or len(names) > 1 or any('unfamiliar' in n.lower() for n in names):
        _linked_name, _matched_at = None, 0.0
    elif len(names) == 1:
        _linked_name, _matched_at = names[0], now
    elif now - _matched_at > GAP_SECONDS:
        _linked_name, _matched_at = None, 0.0
    return dict(record, speaker=_linked_name, matched_at=_matched_at,
                speaker_how=('assumed, by sight' if names else 'assumed, recent sight; detector gap') if _linked_name else 'could not tell')


def speaker_from_presence(record, now=None):
    now = time.time() if now is None else now
    if not record or not 0 <= now - float(record.get('at', 0)) <= 8:
        return None, 'no recent face'
    if 'speaker' in record:
        if record['speaker'] and 0 <= now - record.get('matched_at', 0) <= GAP_SECONDS:
            return record['speaker'], record['speaker_how']
        return None, 'could not tell'
    # Frames from an explicit look action do not carry tracker metadata.
    names = record.get('names') or []
    if len(names) == 1 and 'unfamiliar' not in names[0].lower():
        return names[0], 'assumed, by sight'
    return None, 'could not tell'


def poll(frame, now=None):
    """Return a fresh presence record, or None when this poll is throttled."""
    global _last_poll, _last_names
    now = time.time() if now is None else now
    if now - _last_poll < 2.0:
        return None
    _last_poll = now
    faces = []
    if frame is not None and os.environ.get('ASTRA_FACES', '1') != '0':
        import astra_faces
        faces = astra_faces.identify(frame)
    names = [name for name, looking in faces]
    if names != _last_names:
        log.info(f"[FACES] camera presence: {names or 'no face identified'}")
        _last_names = names
    return link({'names': names, 'looking': any(looking for name, looking in faces),
                 'looking_names': [name for name, looking in faces if looking], 'at': now},
                camera_ok=frame is not None and os.environ.get('ASTRA_FACES','1') != '0')
