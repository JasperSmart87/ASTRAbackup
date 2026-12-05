"""ASTRA_PAINT_SEE_CANVAS (Wren, 20 Oct 2026; staged for Jasper's review, default off).

Puts the newest rendered canvas (384 px, the same JPEG the `look` vision call
sees) into her own paint conversation, so the model that chooses the strokes
sees the pixels instead of only a description of them.

- Solo turns (llm.query_tools): after a round whose newest tool results include
  a successful paint stroke / look / undo, the image rides on that newest paint
  result. Only the wire copy of the messages changes; history never stores an
  image, so there is only ever one image -- the latest.
- A sitting at the easel (app._paint_sitting -> llm.query): inside
  `with for_next_query():` the image rides on the round's request.
- Never on the local in-process route (it takes text only).
- Skipped, with a log line, when the image would not fit the working context
  (estimate: prompt + answer room + image <= 16384 - 16), when free VRAM is
  under ASTRA_PAINT_SEE_CANVAS_MIN_FREE_MB, or when no canvas is open.

Measured 20 Oct 2026 on llama-server b11580 (Ministral-3-8B + mmproj-F16):
the canvas `look` call is 625 prompt tokens for an 800x300 canvas (384x144
JPEG) and 741 for 800x600 (384x288); the same request without the image is
552 tokens (Mistral's default system prompt included), so the image costs 73
and 189 tokens. The estimate below (0.0019 x pixels + 16) is above both (121,
226) and gives 296 for a square 384x384.
"""
import base64
import io
import json
import logging
import os
import subprocess
import threading
import time
from contextlib import contextmanager
from copy import deepcopy

log = logging.getLogger("PAINT_SIGHT")
try:  # Astra's logger when inside the app tree
    from log import get_logger as _gl  # noqa: PLC0415
    log = _gl("PAINT_SIGHT")
except Exception:  # noqa: BLE001
    pass

MAX_EDGE = 384
QUALITY = 70
WORKING_DEFAULT = 16384
LOOK_COMMANDS = ('stroke', 'look', 'undo')
_local = threading.local()
_vram = {'at': 0.0, 'free': None}


def on():
    return os.environ.get('ASTRA_PAINT_SEE_CANVAS', '0').strip() == '1'


def min_free_mb():
    try:
        return max(0, int(os.environ.get('ASTRA_PAINT_SEE_CANVAS_MIN_FREE_MB', '200')))
    except ValueError:
        return 200


def image_tokens(w, h):
    fixed = os.environ.get('ASTRA_PAINT_SEE_CANVAS_TOKENS', '').strip()
    if fixed.isdigit():
        return int(fixed)
    return int(0.0019 * int(w) * int(h)) + 16


def _working():
    try:
        import token_account  # noqa: PLC0415
        return int(token_account.WORKING)
    except Exception:  # noqa: BLE001
        return WORKING_DEFAULT


def free_vram_mb(now=None):
    """Free MiB on GPU 0 from nvidia-smi, cached 30 s; None when unreadable."""
    now = time.time() if now is None else now
    if now - _vram['at'] < 30:
        return _vram['free']
    free = None
    try:
        out = subprocess.run(['nvidia-smi', '--query-gpu=memory.free', '--format=csv,noheader,nounits'],
                             capture_output=True, text=True, timeout=5,
                             creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        free = int(out.stdout.strip().splitlines()[0])
    except Exception:  # noqa: BLE001
        free = None
    if free is None:
        # ASTRA_GPU_NEUTRAL: no nvidia-smi (AMD, or no NVIDIA driver): ask torch, only if it already runs a GPU here
        try:
            import gpu_vendor  # noqa: PLC0415
            free = gpu_vendor.fallback_free_mb()
        except Exception:  # noqa: BLE001
            free = None
    _vram.update(at=now, free=free)
    return free


def vram_ok():
    free = free_vram_mb()
    return free is None or free >= min_free_mb(), free


def canvas_image():
    """(data_url, w, h) of the open canvas at 384 px, or None when none is open."""
    from astra_tools import brush  # noqa: PLC0415
    st = brush._load()
    if not st or not st.get('open'):
        return None
    img = brush._render(st)
    small = img.copy()
    small.thumbnail((MAX_EDGE, MAX_EDGE))
    buf = io.BytesIO()
    small.convert('RGB').save(buf, format='JPEG', quality=QUALITY)
    url = 'data:image/jpeg;base64,' + base64.b64encode(buf.getvalue()).decode('ascii')
    return url, small.size[0], small.size[1]


def _gate(prompt_tokens, answer_tokens, image=None):
    """(image tuple, None) when it may go, else (None, reason)."""
    ok, free = vram_ok()
    if not ok:
        return None, 'free VRAM {} MiB is under {} MiB'.format(free, min_free_mb())
    image = image if image is not None else canvas_image()
    if not image:
        return None, 'no canvas is open'
    _url, w, h = image
    cost = image_tokens(w, h)
    total = int(prompt_tokens or 0) + int(answer_tokens or 0) + cost
    if total > _working() - 16:
        return None, 'it would not fit ({} prompt + {} answer + {} image > {})'.format(
            prompt_tokens, answer_tokens, cost, _working() - 16)
    return image, None


def _with_image(text, url):
    return [{'type': 'text', 'text': str(text or '')},
            {'type': 'image_url', 'image_url': {'url': url}}]


def _call_commands(messages):
    """tool_call_id -> paint command, from the assistant turn that owns the trailing tool block."""
    out = {}
    for m in messages:
        if m.get('role') == 'assistant' and isinstance(m.get('tool_calls'), list):
            for c in m['tool_calls']:
                fn = (c or {}).get('function') or {}
                if fn.get('name') != 'paint':
                    continue
                args = fn.get('arguments')
                try:
                    args = json.loads(args) if isinstance(args, str) else (args or {})
                except ValueError:
                    args = {}
                out[c.get('id')] = str(args.get('command') or '')
    return out


def _failed(content):
    try:
        j = json.loads(content) if isinstance(content, str) else {}
    except ValueError:
        return False
    return isinstance(j, dict) and j.get('success') is False


def attach_to_tools(messages, prompt_tokens, answer_tokens, image=None):
    """Solo turn: image on the newest successful paint stroke/look/undo result, if that is the newest tool block."""
    if not on() or not messages or messages[-1].get('role') != 'tool':
        return messages
    try:
        from local_runtime import local_only  # noqa: PLC0415
        if local_only():
            return messages
    except Exception:  # noqa: BLE001
        pass
    cmds = _call_commands(messages)
    i = len(messages) - 1
    target = None
    while i >= 0 and messages[i].get('role') == 'tool':
        m = messages[i]
        if (target is None and m.get('name') == 'paint' and cmds.get(m.get('tool_call_id')) in LOOK_COMMANDS
                and isinstance(m.get('content'), str) and not _failed(m['content'])):
            target = i
        i -= 1
    if target is None:
        return messages
    image, why = _gate(prompt_tokens, answer_tokens, image)
    if not image:
        log.info('[PAINT_SIGHT] canvas image not shown: {}'.format(why))
        _journal(False, where='solo', why=why)
        return messages
    url, w, h = image
    out = deepcopy(messages)
    out[target]['content'] = _with_image(out[target]['content'], url)
    _journal(True, w, h, where='solo')
    log.info('[PAINT_SIGHT] newest canvas ({}x{}, ~{} tok est.) shown with the paint result'.format(
        w, h, image_tokens(w, h)))
    return out


@contextmanager
def for_next_query():
    """A sitting round: the next llm.query on this thread may carry the canvas."""
    _local.want = True
    try:
        yield
    finally:
        _local.want = False


def attach_to_query(messages, prompt_tokens, answer_tokens, ptype='', image=None):
    """Sitting round: image on the round's own request (the last user message)."""
    if not getattr(_local, 'want', False):
        return messages
    _local.want = False                      # one image, one call
    if not on() or not messages or messages[-1].get('role') != 'user':
        return messages
    try:
        from local_runtime import local_only  # noqa: PLC0415
        if local_only():
            return messages
        import local_architect as _la  # noqa: PLC0415
        if _la.should_route_local(ptype) and _la.architect_local_enabled():
            log.info('[PAINT_SIGHT] canvas image not shown: this call goes to the local text route')
            return messages
    except Exception:  # noqa: BLE001
        pass
    if not isinstance(messages[-1].get('content'), str):
        return messages
    image, why = _gate(prompt_tokens, answer_tokens, image)
    if not image:
        log.info('[PAINT_SIGHT] canvas image not shown: {}'.format(why))
        _journal(False, where='sitting', why=why)
        return messages
    url, w, h = image
    out = deepcopy(messages)
    out[-1]['content'] = _with_image(out[-1]['content'], url)
    _journal(True, w, h, where='sitting')
    log.info('[PAINT_SIGHT] newest canvas ({}x{}, ~{} tok est.) shown with the sitting round'.format(
        w, h, image_tokens(w, h)))
    return out


def _journal(attached, w=None, h=None, where='', why=''):
    """ASTRA_PAINT_JOURNAL: whether the canvas image went with this call, and its size (never the image)."""
    try:
        import paint_journal  # noqa: PLC0415
        paint_journal.note_image(attached, w, h, where=where, why=why)
    except Exception:  # noqa: BLE001
        pass
