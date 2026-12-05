"""CPU face presence from camera frames already captured by the app."""
import os
import time
from collections import deque
from log import get_logger

log = get_logger('FACES')

_last_poll = 0.0
_last_names = None
_linked_name = None
_matched_at = 0.0
GAP_SECONDS = 30.0
_history = deque(maxlen=64)


def _blank_hold_on():
    return os.environ.get('ASTRA_SPEAKER_BLANK_HOLD', '1') != '0'


def _held_how(age):
    return f'assumed, by sight (last seen {max(0, int(round(age)))}s ago, not in frame now)'


def link(record, camera_ok=True):
    """Attribute only a face identified in this frame.

    A previous match can remain history, but a blank frame is not evidence
    that the same person is still present or authored a new message.

    ASTRA_SPEAKER_BLANK_HOLD (2026-10-08, default on): his face drops out of
    frame for a poll or two every few seconds, and two typed turns that
    morning (07:27:17, 07:29:51) landed on such a blank and went in as
    speaker=''. A working-camera frame with NO face now keeps the last single
    named match for GAP_SECONDS after it was seen, said as such. An unfamiliar
    face, several faces or the camera being down still clear it at once.
    Touch attribution (recent_identity) reads _history and is not affected.
    """
    global _linked_name, _matched_at
    names = record['names']
    now = record['at']
    held = bool(_blank_hold_on() and camera_ok and not names and _linked_name
                and 0 <= now - _matched_at <= GAP_SECONDS)
    if held:
        pass
    elif not camera_ok or len(names) != 1 or any('unfamiliar' in n.lower() for n in names):
        _linked_name, _matched_at = None, 0.0
    else:
        _linked_name, _matched_at = names[0], now
    out = dict(record, speaker=_linked_name, matched_at=_matched_at,
               speaker_how=(_held_how(now - _matched_at) if held else
                            'assumed, by sight' if _linked_name else 'could not tell'))
    if held:
        out['held'] = True
    return out


def speaker_from_presence(record, now=None):
    now = time.time() if now is None else now
    if not record or not 0 <= now - float(record.get('at', 0)) <= 8:
        return None, 'no recent face'
    if 'speaker' in record:
        if record['speaker'] and 0 <= now - record.get('matched_at', 0) <= GAP_SECONDS:
            if record.get('held') and _blank_hold_on():
                return record['speaker'], _held_how(now - record['matched_at'])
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
    note_names(names, now)
    _cam_ok = frame is not None and os.environ.get('ASTRA_FACES','1') != '0'
    _rec = link({'names': names, 'looking': any(looking for name, looking in faces),
                 'looking_names': [name for name, looking in faces if looking], 'at': now},
                camera_ok=_cam_ok)
    try:  # ASTRA_CAMERA_LOG: who/how many/looking, no images
        import percept_log as _pl
        _pl.note_camera(_rec, camera_ok=_cam_ok)
    except Exception as _ple:  # noqa: BLE001
        log.debug(f'camera percept not written: {_ple}')
    return _rec


def note_names(names, at):
    """Keep a short trail of who each poll saw, for attributing a contact."""
    _history.append((float(at), [str(n) for n in names or []]))


# The original 20 s identity window. Inside it the rules and wording are unchanged
# ('seen on camera'); a wider ASTRA_TOUCH_IDENTITY_WINDOW_S only adds the older sightings.
_FRESH_S = 20.0


def recent_identity(window_s=None, now=None):
    """Who the camera saw in the last window_s seconds (ASTRA_TOUCH_IDENTITY_WINDOW_S, 120;
    set it to 20 for the old behaviour).

    The most recent frame with exactly one named face wins over 'someone unfamiliar';
    a frame with several named faces is ambiguous and names nobody.
    A sighting older than _FRESH_S counts only if it is the one named person anywhere in
    the window (no guessing between people), and its 'how' says how long before the
    touch it was. 'Someone unfamiliar' still needs a frame within _FRESH_S.
    """
    now = time.time() if now is None else now
    if window_s is None:
        try:
            window_s = float(os.environ.get('ASTRA_TOUCH_IDENTITY_WINDOW_S', '120'))
        except ValueError:
            window_s = 120.0
    frames = [(at, names) for at, names in reversed(list(_history)) if 0 <= now - at <= window_s]
    unfamiliar = False
    for at, names in frames:
        named = [n for n in names if 'unfamiliar' not in n.lower()]
        if len(named) == 1:
            age = now - at
            if age <= _FRESH_S:
                return named[0], 'seen on camera'
            others = {n for _, ns in frames for n in ns if 'unfamiliar' not in n.lower()} - {named[0]}
            if others:
                return None, 'several faces seen'
            return named[0], f'seen on camera about {int(round(age))} s before the touch'
        if len(named) > 1:
            return None, 'several faces seen'
        unfamiliar = unfamiliar or (bool(names) and now - at <= _FRESH_S)
    return ('someone unfamiliar', 'seen on camera') if unfamiliar else (None, 'no face seen')
