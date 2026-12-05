"""body_pad_vision.py -- body_controller_pkg v2 (Wren, 29 Oct 2026). TOUCHPAD / look_closely on her controller.

Jasper, 29 Oct 2026 12:51 GMT: "We need to also finish the later list" -- the own-eyes HUD frame read by
her own vision model, on demand.

OFF unless ASTRA_BODY_PAD, ASTRA_BODY_PAD_HUD and ASTRA_BODY_PAD_VISION are all "1".

One own-eyes JPEG (384x240, the SELECT picture) goes to HER OWN llama-server only:
http://127.0.0.1:<model_server.port()>/v1/chat/completions (8089 unless ASTRA_OWN_MODEL_PORT says otherwise),
which already serves the vision encoder (--mmproj). This module never calls LM Studio or port 1234: it refuses
when the port is 1234 or her own server is switched off. It never restarts or stops anything.

Limits: one look at a time, at least 20 s apart (ASTRA_BODY_PAD_VISION_MIN_S), free VRAM checked first the way
paint_sight does (nvidia-smi, cached 30 s; at least ASTRA_BODY_PAD_VISION_MIN_FREE_MB, default 300 MiB), and the
request runs on a background thread so nothing of hers waits on it. With ASTRA_SLOT_PIN on it goes to the helper
slot (1), never her reply slot (0); with a single slot it queues with her own calls in llama-server's order.

What comes back is a plain description of the picture written by the vision model, stored as a fact with its
time, labelled as the vision model's description. It is never written as her words or feelings.
"""
import json
import os
import threading
import time
import urllib.request
from typing import Any, Callable, Dict, Optional, Tuple

REFUSED_PORT = 1234
PROMPT = ('Describe this picture plainly in at most four short sentences: the things in it, where they are '
          '(left, right, centre, near, far), their colours, and any text that can be read. The lines of small '
          'text at the edges are an overlay; do not describe the overlay. No opinions, no feelings, no advice.')
_lock = threading.Lock()
_state: Dict[str, Any] = {'busy': False, 'last': 0.0}


def on() -> bool:
    return all(os.environ.get(k, '0') == '1' for k in ('ASTRA_BODY_PAD', 'ASTRA_BODY_PAD_HUD', 'ASTRA_BODY_PAD_VISION'))


def min_interval() -> float:
    try:
        return max(20.0, float(os.environ.get('ASTRA_BODY_PAD_VISION_MIN_S', '20')))
    except ValueError:
        return 20.0


def min_free_mb() -> int:
    try:
        return max(0, int(os.environ.get('ASTRA_BODY_PAD_VISION_MIN_FREE_MB', '300')))
    except ValueError:
        return 300


def image_tokens(w: int = 384, h: int = 240) -> int:
    return int(0.0019 * int(w) * int(h)) + 16


def target() -> Tuple[Optional[str], Optional[str]]:
    """(url, None) for her own llama-server, or (None, reason). Never port 1234."""
    try:
        import model_server  # noqa: PLC0415
    except Exception:  # noqa: BLE001
        return None, 'her own model server module is not available'
    try:
        if not model_server.enabled():
            return None, 'her own model server (ASTRA_OWN_MODEL_SERVER) is off; nothing is sent elsewhere'
        port = int(model_server.port())
    except Exception:  # noqa: BLE001
        return None, 'her own model server port is unreadable'
    if port == REFUSED_PORT or port <= 0:
        return None, 'port %d is not her own vision server; nothing was sent' % port
    return 'http://127.0.0.1:%d/v1/chat/completions' % port, None


def _free_vram() -> Optional[int]:
    try:
        import paint_sight  # noqa: PLC0415
        return paint_sight.free_vram_mb()
    except Exception:  # noqa: BLE001
        return None


def _slot_extra(url: str) -> Dict[str, Any]:
    try:
        import slot_pin  # noqa: PLC0415
        if slot_pin.on() and slot_pin._own(url):   # noqa: SLF001
            return {'id_slot': slot_pin.HELPER_SLOT}
    except Exception:  # noqa: BLE001
        pass
    return {}


def body_for(image_url: str, url: str) -> Dict[str, Any]:
    alias = 'mistralai/ministral-3-3b'
    try:
        import model_server  # noqa: PLC0415
        alias = getattr(model_server, 'ALIAS', alias) or alias
    except Exception:  # noqa: BLE001
        pass
    body = {'model': alias, 'temperature': 0.2, 'max_tokens': 140, 'stream': False,
            'messages': [{'role': 'user', 'content': [{'type': 'text', 'text': PROMPT},
                                                      {'type': 'image_url', 'image_url': {'url': image_url}}]}]}
    body.update(_slot_extra(url))
    return body


def _post(url: str, body: Dict[str, Any], timeout: float = 45.0) -> Dict[str, Any]:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(url, data=json.dumps(body).encode('utf-8'),
                                 headers={'Content-Type': 'application/json'}, method='POST')
    with opener.open(req, timeout=timeout) as r:
        return json.loads(r.read().decode('utf-8'))


def _clean(text: Any) -> str:
    t = ' '.join(str(text or '').split())
    return t[:700]


def _run(image_url: str, url: str, done: Callable[[Dict[str, Any]], None]) -> None:
    t0 = time.time()
    try:
        out = _post(url, body_for(image_url, url))
        text = _clean(((out.get('choices') or [{}])[0].get('message') or {}).get('content'))
        rec = {'ok': bool(text), 'text': text or 'the vision model returned no description',
               'at': time.time(), 'ms': int((time.time() - t0) * 1000)}
    except Exception as e:  # noqa: BLE001
        rec = {'ok': False, 'text': 'the look did not complete (%s)' % type(e).__name__,
               'at': time.time(), 'ms': int((time.time() - t0) * 1000)}
    rec['label'] = "my own vision model's description of my own-eyes picture"
    try:
        done(rec)
    finally:
        with _lock:
            _state['busy'] = False


def start(image_url: Any, done: Callable[[Dict[str, Any]], None], now: Optional[float] = None,
          thread: bool = True) -> Dict[str, Any]:
    """Start one look. Returns {'started': bool, 'text': plain fact}. Never blocks on the model."""
    if not on():
        return {'started': False, 'text': 'look closely is not switched on; nothing was sent'}
    if not isinstance(image_url, str) or not image_url.startswith('data:image/jpeg;base64,'):
        return {'started': False, 'text': 'no own-eyes picture; nothing was sent'}
    url, why = target()
    if not url:
        return {'started': False, 'text': why}
    now = time.time() if now is None else now
    with _lock:
        if _state['busy']:
            return {'started': False, 'text': 'a look is still running; nothing new was sent'}
        wait = _state['last'] + min_interval() - now
        if wait > 0:
            return {'started': False, 'text': 'the last look was under %d s ago; next in %d s; nothing was sent' % (int(min_interval()), int(wait) + 1)}
        free = _free_vram()
        if free is not None and free < min_free_mb():
            return {'started': False, 'text': 'free VRAM %d MiB is under %d MiB; nothing was sent' % (free, min_free_mb())}
        _state['busy'] = True
        _state['last'] = now
    if thread:
        threading.Thread(target=_run, args=(image_url, url, done), name='astra-pad-look', daemon=True).start()
    else:
        _run(image_url, url, done)
    return {'started': True, 'text': 'own-eyes picture sent to my own vision model (about %d image tokens); '
                                      'the description comes back as a fact' % image_tokens()}
