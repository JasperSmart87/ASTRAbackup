"""Factual image observations for Watch. This path does not author speech."""
import os
import time
import json
import base64
import threading
import re
from pathlib import Path

_lock = threading.Lock()
_key = None
_cached = None
_evidence_count = 0


def classified_caption(result):
    """Use the model's view class; non-scenes cannot supply scene actions."""
    match = re.match(r'^\s*(?:VIEW\s*:\s*)?(END_SCREEN|VIDEO END SCREEN|MENU/PAGE|MENU|UNCLEAR|SCENE|VIDEO SCENE)\b[\s:.-]*', result, re.I)
    if not match:
        return 'observation', result
    kind = match[1].upper()
    if kind in ('MENU', 'MENU/PAGE'):
        return 'menu', 'Menu or page visible. No active video scene has been identified.'
    if kind in ('END_SCREEN', 'VIDEO END SCREEN'):
        return 'end_screen', 'Video end screen visible. No active video scene has been identified.'
    if kind == 'UNCLEAR':
        return 'unclear', 'The current view could not be identified.'
    return 'scene', result[match.end():].strip() or 'A scene was identified, but no details were returned.'


def clear():
    global _key, _cached
    with _lock:
        _key, _cached = None, None


def frame_payload(shot, session_id=None):
    """Describe one current moment; Watch memory retains the scene chronology.

    Earlier image inputs made the small VLM copy an earlier person into a
    later advert. A detail image is from this same capture, never another time.
    """
    global _key
    current = {'b64':shot['b64'], 'at':shot.get('captured_at') or time.time()}
    with _lock:
        _key = (session_id, shot.get('title'))
        payload = {'images':[current['b64']], 'max_edge':768, 'context_edge':384,
                   'max_sentences':2, 'background':True,
                   'captured_at':[current['at']]}
        if shot.get('detail_b64'):
            payload['detail_index'] = len(payload['images'])
            payload['images'].append(shot['detail_b64'])
            payload['captured_at'].append(current['at'])
        return payload


def describe(art, shot, session_id=None):
    global _cached, _evidence_count
    if not shot.get('ok') or not shot.get('b64'):
        return 'VISION UNAVAILABLE: selected window has no frame.'
    payload = frame_payload(shot, session_id)
    cache_key = (session_id, shot.get('title'), shot['b64'])
    with _lock:
        if session_id and _cached and _cached[0] == cache_key and time.time()-_cached[2] < 60:
            shot['view_kind'] = _cached[3]
            return _cached[1]
    prompt = (
        'Classify the current view: SCENE, MENU, END_SCREEN, or UNCLEAR. '
        'For SCENE, describe only the main video picture in two short factual sentences. '
        'Report clearly visible subjects and objects. Ignore browser controls, page text and thumbnails. '
        'Do not guess hidden posture, intent or sound. Any detail crop is from the same current frame.'
    )
    started = time.time()
    result = art.llm.vision(prompt, payload, max_tokens=100)
    evidence = os.environ.get('ASTRA_WATCH_EVIDENCE_DIR', '').strip()
    # Opt-in debugging must not record the user's window indefinitely.
    if evidence and _evidence_count < 120:
        _evidence_count += 1
        try:
            folder = Path(evidence)
            folder.mkdir(parents=True, exist_ok=True)
            name = str(time.time_ns())
            (folder / (name + '.jpg')).write_bytes(base64.b64decode(shot['b64']))
            input_files = []
            for i, frame in enumerate(payload['images']):
                filename = name + f'-input-{i+1}.jpg'
                (folder / filename).write_bytes(base64.b64decode(frame))
                input_files.append(filename)
            (folder / (name + '.json')).write_text(json.dumps({
                'started':started, 'elapsed_s':time.time()-started,
                'title':shot.get('title'), 'description':result,
                'captured_at':payload['captured_at'], 'max_edge':payload['max_edge'],
                'context_edge':payload['context_edge'],
                'detail_box':shot.get('detail_box'), 'detail_index':payload.get('detail_index'),
                'input_files':input_files,
            }, indent=2), encoding='utf-8')
        except (OSError, ValueError):
            pass
    result = str(result or '').strip()
    if not result or result.startswith(('VISION UNAVAILABLE', 'SYSTEM ERROR', 'ERROR:')):
        return result
    kind, description = classified_caption(result)
    shot['view_kind'] = kind
    caption = description if description.startswith('PICTURE:') else 'PICTURE: ' + description
    with _lock:
        if session_id and _key == (session_id, shot.get('title')):
            _cached = (cache_key, caption, time.time(), kind)
    return caption
