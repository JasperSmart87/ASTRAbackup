"""prompt_log.py -- the exact prompts she is given, kept for Jasper to read (Wren, 23 Oct 2026; bundle B1 P0; staged).

ASTRA_PROMPT_LOG (default 1; 0 = nothing is written). One JSON line per model call (llm.query and llm.query_tools),
written after the prompt is final (token fitting and any canvas image attached), before the model runs:
  at, call (query / query_tools), ptype, label (the chat_priority background or solo label), ask (the speaker of an
  _ask_her question, e.g. 'my wanting' / 'my easel'), model, temp, max_tokens, messages, tools (names + a hash only).
The system prompt is the same most of the time, so it is stored once per hash in system_prompts.jsonl and the record
keeps the hash (and the full text the first time). Images become "[image: N bytes]".
Secrets: every string is passed through redact() first -- API keys (sk-, ghp_, github_pat_, xox*, AKIA, Discord bot
tokens), Bearer / Authorization values, password= / token= / api_key= / secret= values, private key blocks and long
base64 runs are replaced with [redacted]. Nothing from the environment or runtime.json is ever read here.
Size: prompts.jsonl rotates at ASTRA_PROMPT_LOG_MB (default 20) MB into prompts.jsonl.1 .. .5 (the oldest is dropped);
system_prompts.jsonl is capped at 4 MB the same way. Never raises; a write failure costs only the record."""
import contextlib
import hashlib
import json
import os
import re
import threading
import time

BASE = os.path.dirname(os.path.abspath(__file__))
DIR = os.path.join(BASE, 'logs', 'prompts')
FILE = 'prompts.jsonl'
SYSFILE = 'system_prompts.jsonl'
KEEP = 5
_lock = threading.Lock()
_tl = threading.local()
_sys_seen = set()

_SECRET = [
    (re.compile(r'-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----', re.S), '[redacted private key]'),
    (re.compile(r'\b(?:sk|rk|pk)-(?:proj-|ant-|live-|test-)?[A-Za-z0-9_\-]{16,}'), '[redacted key]'),
    (re.compile(r'\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}'), '[redacted key]'),
    (re.compile(r'\bgithub_pat_[A-Za-z0-9_]{20,}'), '[redacted key]'),
    (re.compile(r'\bxox[abprs]-[A-Za-z0-9\-]{10,}'), '[redacted key]'),
    (re.compile(r'\bAKIA[0-9A-Z]{16}\b'), '[redacted key]'),
    (re.compile(r'\b[MNO][A-Za-z\d_\-]{23,27}\.[A-Za-z\d_\-]{6}\.[A-Za-z\d_\-]{27,40}\b'), '[redacted token]'),
    (re.compile(r'\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}'), '[redacted token]'),
    (re.compile(r'(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=\-]{12,}'), r'\1 [redacted]'),
    (re.compile(r'(?i)("?(?:authorization|x-api-key|api[_-]?key|access[_-]?token|refresh[_-]?token|token|secret|'
                r'client[_-]?secret|password|passwd|pwd)"?\s*[:=]\s*)("[^"]{4,}"|\'[^\']{4,}\'|[^\s,;&"\']{4,})'),
     r'\1[redacted]'),
    (re.compile(r'[A-Za-z0-9+/]{80,}={0,2}'), '[redacted long base64]'),
]


def on():
    return os.environ.get('ASTRA_PROMPT_LOG', '1').strip().lower() not in ('0', 'off', 'false', 'no')


def _cap_bytes():
    try:
        return max(1, min(500, int(os.environ.get('ASTRA_PROMPT_LOG_MB', '20')))) * 1_000_000
    except ValueError:
        return 20_000_000


def redact(text):
    s = str(text)
    for rx, rep in _SECRET:
        s = rx.sub(rep, s)
    return s


@contextlib.contextmanager
def asking(speaker):
    """_ask_her: tag the model calls made while this question is put to her."""
    prev = getattr(_tl, 'ask', None)
    _tl.ask = str(speaker or '') or None
    try:
        yield
    finally:
        _tl.ask = prev


def _content(c):
    if isinstance(c, str):
        return redact(c)
    if isinstance(c, list):
        out = []
        for part in c:
            if isinstance(part, dict) and part.get('type') in ('image_url', 'image', 'input_image'):
                raw = json.dumps(part, ensure_ascii=False)
                out.append({'type': part.get('type'), 'text': '[image: {} bytes]'.format(len(raw))})
            elif isinstance(part, dict):
                out.append({k: (redact(v) if isinstance(v, str) else v) for k, v in part.items()})
            else:
                out.append(redact(part))
        return out
    return redact(json.dumps(c, ensure_ascii=False, default=str)) if c is not None else None


def _label():
    try:
        import chat_priority as cp  # noqa: PLC0415
        return cp.solo_label() or cp.background_label()
    except Exception:  # noqa: BLE001
        return None


def _rotate(path, cap):
    try:
        if os.path.exists(path) and os.path.getsize(path) > cap:
            for i in range(KEEP, 0, -1):
                src = path if i == 1 else '{}.{}'.format(path, i - 1)
                dst = '{}.{}'.format(path, i)
                if os.path.exists(src):
                    os.replace(src, dst)
    except OSError:
        pass


def record(call, messages, ptype=None, model=None, tools=None, temp=None, max_tokens=None, d=None):
    """Write one record. Never raises."""
    if not on():
        return None
    try:
        d = d or DIR
        os.makedirs(d, exist_ok=True)
        msgs = []
        sys_hash = None
        for m in messages or []:
            if not isinstance(m, dict):
                continue
            role = m.get('role')
            c = _content(m.get('content'))
            if role == 'system' and isinstance(c, str):
                sys_hash = hashlib.sha256(c.encode('utf-8')).hexdigest()[:16]
                if sys_hash not in _sys_seen:
                    with _lock:
                        sp = os.path.join(d, SYSFILE)
                        _rotate(sp, 4_000_000)
                        with open(sp, 'a', encoding='utf-8') as fh:
                            fh.write(json.dumps({'at': time.time(), 'hash': sys_hash, 'text': c}, ensure_ascii=False) + '\n')
                    _sys_seen.add(sys_hash)
                msgs.append({'role': 'system', 'hash': sys_hash, 'chars': len(c)})
                continue
            row = {'role': role, 'content': c}
            if m.get('tool_calls'):
                row['tool_calls'] = _content(m.get('tool_calls'))
            if m.get('name'):
                row['name'] = m.get('name')
            msgs.append(row)
        rec = {'at': time.time(), 'when': time.strftime('%Y-%m-%d %H:%M:%S'), 'call': call, 'ptype': ptype,
               'label': _label(), 'ask': getattr(_tl, 'ask', None), 'model': model, 'temp': temp,
               'max_tokens': max_tokens, 'messages': msgs}
        if tools is not None:
            names = [str(((t or {}).get('function') or t or {}).get('name') or '') for t in tools if isinstance(t, dict)]
            rec['tools'] = {'names': names, 'hash': hashlib.sha256(
                json.dumps(tools, sort_keys=True, default=str).encode('utf-8')).hexdigest()[:16]}
        line = json.dumps(rec, ensure_ascii=False, default=str) + '\n'
        with _lock:
            p = os.path.join(d, FILE)
            _rotate(p, _cap_bytes())
            with open(p, 'a', encoding='utf-8') as fh:
                fh.write(line)
        return rec
    except Exception:  # noqa: BLE001
        return None
