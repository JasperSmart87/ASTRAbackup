"""Private, opt-in staging of exact persona evidence for human review.

The ordinary turn journal contains only hashes. This module stores the exact
fitted model input and raw output outside the repository, encrypted for the
current Windows user, and never marks any reply suitable for training.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
from pathlib import Path
import re
import time
import uuid


_UUID = re.compile(r'^[0-9a-f-]{36}$')
_PROJECTIONS = ('speaker_context', 'recent_dialogue', 'present',
                'model_receipts', 'available_tool_names')
_MAX_RECORD = 512 * 1024
# Allow a realistic manual-review yield before removing unreviewed staging.
# Reviewed drafts and their evidence snapshots have a separate no-auto-delete
# policy; see tools/persona_escrow_review.py.
_MAX_FILES = 512
_MAX_TOTAL = 384 * 1024 * 1024
_MAX_AGE = 90 * 24 * 3600


def enabled() -> bool:
    return os.environ.get('ASTRA_PERSONA_ESCROW') == '1'


def default_directory() -> Path:
    local = os.environ.get('LOCALAPPDATA')
    if os.name != 'nt' or not local:
        raise RuntimeError('Private persona escrow requires Windows LOCALAPPDATA.')
    return Path(local) / 'Astra' / 'PersonaEscrow'


def _sha_json(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(',', ':')).encode('utf-8')).hexdigest()


def _user_sid():
    import win32api
    import win32con
    import win32security
    token = win32security.OpenProcessToken(win32api.GetCurrentProcess(),
                                           win32con.TOKEN_QUERY)
    return win32security.GetTokenInformation(token, win32security.TokenUser)[0]


def _lock_windows(path: Path) -> None:
    import win32con
    import win32security
    sid = _user_sid()
    dacl = win32security.ACL()
    dacl.AddAccessAllowedAceEx(win32security.ACL_REVISION,
                               win32con.CONTAINER_INHERIT_ACE | win32con.OBJECT_INHERIT_ACE,
                               win32con.GENERIC_ALL, sid)
    win32security.SetNamedSecurityInfo(
        str(path), win32security.SE_FILE_OBJECT,
        win32security.DACL_SECURITY_INFORMATION |
        win32security.PROTECTED_DACL_SECURITY_INFORMATION,
        None, None, dacl, None)


def _verify_windows(path: Path) -> None:
    import win32security
    security = win32security.GetNamedSecurityInfo(
        str(path), win32security.SE_FILE_OBJECT,
        win32security.DACL_SECURITY_INFORMATION |
        win32security.OWNER_SECURITY_INFORMATION)
    dacl = security.GetSecurityDescriptorDacl()
    sid = _user_sid()
    control, _ = security.GetSecurityDescriptorControl()
    if (dacl is None or dacl.GetAceCount() < 1
            or any(dacl.GetAce(index)[0][0] != 0 or dacl.GetAce(index)[2] != sid
                   for index in range(dacl.GetAceCount()))
            or not (control & win32security.SE_DACL_PROTECTED)):
        raise PermissionError('Persona escrow directory is not owner-only.')


def _verify_windows_file(path: Path) -> None:
    import win32security
    security = win32security.GetNamedSecurityInfo(
        str(path), win32security.SE_FILE_OBJECT,
        win32security.DACL_SECURITY_INFORMATION)
    dacl = security.GetSecurityDescriptorDacl()
    sid = _user_sid()
    if (dacl is None or dacl.GetAceCount() < 1
            or any(dacl.GetAce(index)[0][0] != 0 or dacl.GetAce(index)[2] != sid
                   for index in range(dacl.GetAceCount()))):
        raise PermissionError('Persona escrow file is not owner-only.')


def secure_directory(path: Path, *, create: bool = False) -> Path:
    """Return an owner-only directory, or refuse access without touching it."""
    path = Path(path).absolute()
    if path.is_symlink():
        raise PermissionError('Persona escrow cannot be a link.')
    if create:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.mkdir(exist_ok=True)
        if os.name == 'nt':
            _lock_windows(path)
        else:
            path.chmod(0o700)
    if not path.is_dir() or path.is_symlink():
        raise FileNotFoundError('Persona escrow directory is unavailable.')
    if os.name == 'nt':
        _verify_windows(path)
    elif path.stat().st_mode & 0o077:
        raise PermissionError('Persona escrow directory is not owner-only.')
    return path


def _encode(raw: bytes) -> tuple[str, bytes]:
    if os.name == 'nt':
        import win32crypt
        return 'dpapi-user', win32crypt.CryptProtectData(
            raw, 'Astra persona escrow v1', None, None, None, 0x1)
    return 'owner-only', raw


def _decode(cipher: str, raw: bytes) -> bytes:
    if os.name == 'nt' and cipher == 'dpapi-user':
        import win32crypt
        return win32crypt.CryptUnprotectData(raw, None, None, None, 0x1)[1]
    if os.name != 'nt' and cipher == 'owner-only':
        return raw
    raise ValueError('Unsupported persona escrow protection.')


def validate_record(anchor: dict, context: dict) -> None:
    """Recompute every exact-input and grounded-projection digest."""
    if not isinstance(anchor, dict) or not isinstance(context, dict):
        raise ValueError('Persona escrow record is incomplete.')
    for key in ('schema_version', 'turn_id', 'generation_id', 'path',
                'runtime_identity_sha256', 'system_template_sha256',
                'user_message_sha256', 'input_messages_sha256',
                'generation_output_sha256', 'visible_reply_sha256',
                'generation_output_kind', 'context_complete'):
        if anchor.get(key) != context.get(key):
            raise ValueError('Persona escrow anchor differs from exact context.')
    if anchor.get('schema_version') != 1 or anchor.get('context_complete') is not True:
        raise ValueError('Persona escrow anchor is not complete.')
    path = anchor.get('path')
    if (path not in ('primary_native', 'secondary_reply')
            or anchor.get('generation_output_kind') != (
                'native_content' if path == 'primary_native' else 'text_content')):
        raise ValueError('Persona escrow generation path is invalid.')
    if not (_UUID.fullmatch(str(anchor.get('turn_id'))) and
            _UUID.fullmatch(str(anchor.get('generation_id')))):
        raise ValueError('Persona escrow identity is invalid.')
    if _sha_json({'messages': context.get('input_messages'),
                  'tools': context.get('input_tools')}) != anchor.get('input_messages_sha256'):
        raise ValueError('Persona escrow model input differs from anchor.')
    if (not isinstance(context.get('input_messages'), list)
            or not context['input_messages']
            or not isinstance(context.get('input_tools'), list)
            or (path == 'primary_native' and not context['input_tools'])
            or (path == 'secondary_reply' and context['input_tools'])):
        raise ValueError('Persona escrow model input is incomplete.')
    output = context.get('generation_output')
    user = context.get('user_message')
    if not isinstance(output, str) or not isinstance(user, str):
        raise ValueError('Persona escrow text is invalid.')
    if (hashlib.sha256(output.encode('utf-8')).hexdigest() != anchor.get('generation_output_sha256')
            or hashlib.sha256(user.encode('utf-8')).hexdigest() != anchor.get('user_message_sha256')):
        raise ValueError('Persona escrow text differs from anchor.')
    hashes = anchor.get('projection_hashes')
    if not isinstance(hashes, dict) or set(hashes) != set(_PROJECTIONS):
        raise ValueError('Persona escrow projections are incomplete.')
    if any(_sha_json(context.get(key)) != hashes[key] for key in _PROJECTIONS):
        raise ValueError('Persona escrow projection differs from anchor.')
    from persona_context_capture import visible_shas
    shas = visible_shas(output, user)
    if shas is None or anchor.get('visible_reply_sha256') not in shas:
        raise ValueError('Persona escrow output is not a complete visible reply.')


def _record_name(anchor: dict) -> str:
    return f"{anchor['turn_id']}.{anchor['generation_id']}.escrow"


def _prune(directory: Path, keep: Path) -> None:
    now = time.time()
    files = sorted((p for p in directory.glob('*.escrow')
                    if p.is_file() and not p.is_symlink()),
                   key=lambda p: p.stat().st_mtime, reverse=True)
    total = 0
    for index, path in enumerate(files):
        size = path.stat().st_size
        total += size
        if path == keep:
            continue
        if index >= _MAX_FILES or total > _MAX_TOTAL or now - path.stat().st_mtime > _MAX_AGE:
            path.unlink()


def store_record(anchor: dict, context: dict, *, directory: Path | None = None) -> Path | None:
    """Atomically stage one validated record; fail closed without log content."""
    if not enabled():
        return None
    validate_record(anchor, context)
    directory = secure_directory(directory or default_directory(), create=True)
    payload = {'schema_version': 1, 'captured_at': time.time(),
               'anchor': anchor, 'context': context}
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True,
                     separators=(',', ':')).encode('utf-8')
    if len(raw) > _MAX_RECORD:
        raise ValueError('Persona escrow record exceeds the private size limit.')
    cipher, protected = _encode(raw)
    wrapped = json.dumps({'schema_version': 1, 'cipher': cipher,
                          'sha256': hashlib.sha256(raw).hexdigest(),
                          'payload': base64.b64encode(protected).decode('ascii')},
                         sort_keys=True).encode('utf-8')
    target = directory / _record_name(anchor)
    if target.exists():
        raise FileExistsError('Persona escrow record already exists.')
    temporary = directory / ('.' + uuid.uuid4().hex + '.tmp')
    try:
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'wb') as stream:
            stream.write(wrapped)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
        if os.name == 'nt':
            _verify_windows(directory)
            try:
                _verify_windows_file(target)
            except Exception:
                target.unlink(missing_ok=True)
                raise
        _prune(directory, target)
        return target
    finally:
        if temporary.exists():
            temporary.unlink()


def read_record(path: Path) -> dict:
    """Decrypt and hash-check one record from a verified private directory."""
    path = Path(path).absolute()
    secure_directory(path.parent, create=False)
    if path.is_symlink() or not path.is_file() or path.suffix != '.escrow':
        raise ValueError('Persona escrow record path is invalid.')
    if os.name == 'nt':
        _verify_windows_file(path)
    if path.stat().st_size > 2 * _MAX_RECORD:
        raise ValueError('Persona escrow record is too large.')
    wrapper = json.loads(path.read_bytes())
    if wrapper.get('schema_version') != 1:
        raise ValueError('Persona escrow envelope is invalid.')
    raw = _decode(wrapper.get('cipher'), base64.b64decode(wrapper['payload'], validate=True))
    if hashlib.sha256(raw).hexdigest() != wrapper.get('sha256'):
        raise ValueError('Persona escrow payload hash differs.')
    record = json.loads(raw)
    if record.get('schema_version') != 1 or path.name != _record_name(record['anchor']):
        raise ValueError('Persona escrow payload identity differs.')
    validate_record(record['anchor'], record['context'])
    return record
