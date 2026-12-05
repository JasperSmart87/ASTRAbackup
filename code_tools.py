"""Native waking code tools: read, write, patch and run files in my own workspace.

Thin wrappers over the existing Artificer backend (2026-10-07, Jasper approved
step 3 of the tools audit). Every path goes through Artificer._secure_path:
relative only, no '..', resolved (links included) inside astra_workspace. These
tools never reach Astra's own source; SELF_IMPROVE stays the only path there.

ASTRA_NATIVE_CODE_TOOLS=0 removes the group everywhere. Discord turns get it
only with ASTRA_CODE_TOOLS_DISCORD=1 (default off): a Discord user must not be
able to make her write or run code.
"""
import difflib
import os
import re
import sys
import time

CODE_TOOL_NAMES = frozenset({'read_file', 'write_file', 'patch_file', 'run_python'})
READ_LINES = 200          # lines per read_file page
READ_CHARS = 6000         # characters per read_file page
WRITE_CHARS = 100_000
OUT_CHARS = 2500          # run_python output kept for the model
MAX_ARGS = 8


def enabled():
    return os.environ.get('ASTRA_NATIVE_CODE_TOOLS', '1') != '0'


def discord_enabled():
    return enabled() and os.environ.get('ASTRA_CODE_TOOLS_DISCORD', '0') == '1'


def offered(daily, discord):
    """Whether this turn's daily tool set may carry the code group at all."""
    if not daily or not enabled():
        return False
    if daily.get('autonomous') and daily.get('voice_choice'):
        return False
    return discord_enabled() if discord else True


def _schema(name, description, properties, required):
    return {'type': 'function', 'function': {'name': name, 'description': description,
            'parameters': {'type': 'object', 'properties': properties,
                           'required': list(required), 'additionalProperties': False}}}


_PATH = {'type': 'string', 'description': 'Path inside your workspace, like notes/demo.py'}
CODE_SCHEMAS = [
    _schema('read_file', 'Read a text file in your workspace. Lines come numbered.',
            {'path': _PATH, 'start_line': {'type': 'integer', 'minimum': 1}}, ['path']),
    _schema('write_file', 'Create a file in your workspace, or replace one. A replacement that drops much existing work is refused; use patch_file.',
            {'path': _PATH, 'content': {'type': 'string'}}, ['path', 'content']),
    _schema('patch_file', 'Replace text in a workspace file. Copy old exactly from read_file, without line numbers.',
            {'path': _PATH, 'old': {'type': 'string'}, 'new': {'type': 'string'}}, ['path', 'old', 'new']),
    _schema('run_python', 'Run a .py file in your workspace. Returns its output and exit code.',
            {'path': _PATH, 'args': {'type': 'array', 'items': {'type': 'string'}, 'maxItems': MAX_ARGS}}, ['path']),
]

_VERB = r'(?:read|open|show|view|look\s+at|write|create|make|save|edit|change|fix|patch|modify|update|run|execute|test|debug)'
_NOUN = r'(?:files?|scripts?|programs?|code|python|[\w./\\-]+\.py)'
_CODE_WORDS = re.compile(r'\b' + _VERB + r'\b.{0,60}?(?<![\w.])' + _NOUN + r'\b|(?<![\w.])[\w/\\-]+\.py\b|(?:^|[.,;!?]\s*|\b(?:please|you|now|then|and|just|go|to)\s+)run\s+(?:it|that|this)\b', re.I)
_SOURCE_WORDS = re.compile(r'\b(?:your|my|astra.?s|her)\s+(?:own\s+)?(?:source|code|codebase|repo|repository|modules?)\b'
                           r'|\bsource\s*code\b|\bcodebase\b|\brepo(?:s|sitory|sitories)?\b|\bproject\s+files\b|\b(?:adas|odysseus)\b', re.I)


def wants_code(text):
    return bool(_CODE_WORDS.search(str(text or '')))


_PY_NAME = re.compile(r'(?<![\w./\\-])([\w-]+\.py)\b', re.I)
_REPO = os.path.dirname(os.path.abspath(__file__))


def wants_source(text):
    """Wording about her own source: the read-only project tools stay offered (a named
    .py file that exists in her repo, like brain.py, counts)."""
    text = str(text or '')
    if _SOURCE_WORDS.search(text):
        return True
    return any(os.path.isfile(os.path.join(_REPO, m.group(1))) for m in _PY_NAME.finditer(text))


def extend_daily(daily):
    """Add the code schemas; execution goes through daily_tools.execute (with the brain)."""
    result = dict(daily)
    result['schema'] = [s for s in daily.get('schema', []) if s['function']['name'] not in CODE_TOOL_NAMES] + CODE_SCHEMAS
    if __import__('solo_edit_room').on():   # ASTRA_SOLO_EDIT_ROOM: patch_file says whole-file replacement exists
        result['schema'] = __import__('solo_edit_room').patch_schemas(result['schema'])
    return result


# ------------------------------------------------------------------ execution
def _artificer(brain):
    art = getattr(brain, 'artificer', None)
    if art is None or not hasattr(art, '_secure_path'):
        raise ValueError('Code tools are unavailable here: no workspace backend. Nothing was done.')
    return art


def _fields(args, allowed, required):
    if not isinstance(args, dict):
        raise ValueError('Tool arguments must be an object.')
    extra = sorted(set(args) - set(allowed))
    if extra:
        raise ValueError(f"Unknown field {', '.join(extra)}. Use only {', '.join(allowed)}. Nothing was done.")
    missing = [k for k in required if k not in args]
    if missing:
        raise ValueError(f"Missing {', '.join(missing)}. Needs {', '.join(required)}. Nothing was done.")


def _resolve(art, path):
    if not isinstance(path, str) or not path.strip() or '\x00' in path:
        raise ValueError('Give a relative path inside your workspace, like notes/demo.py. Nothing was done.')
    try:
        full, safe = art._secure_path(path.strip())
    except ValueError as error:
        raise ValueError(f'{error} Only files inside your workspace are reachable; use a relative path like '
                         f'notes/demo.py. Nothing was done.') from None
    if not safe:
        raise ValueError('Give a file path, not the workspace folder itself. Nothing was done.')
    return full, safe


def _near(art, safe):
    names = []
    skip = getattr(sys.modules.get(type(art).__module__), '_ART_WALK_SKIP', set())
    for root, dirs, files in os.walk(art.workspace):
        dirs[:] = [d for d in dirs if d not in skip and not d.startswith('.')]
        for f in files:
            names.append(os.path.relpath(os.path.join(root, f), art.workspace).replace('\\', '/'))
        if len(names) >= 3000:
            break
    close = difflib.get_close_matches(safe, names, n=3, cutoff=0.5)
    base = os.path.basename(safe).casefold()
    close += [n for n in names if os.path.basename(n).casefold() == base and n not in close][:2]
    return (' Closest workspace files: ' + ', '.join(close) + '.') if close else ''


# ASTRA_CODE_SHADOW_WARN (2026-10-17, Jasper approved; default off): a workspace path under
# astra_tools/ or astra_archives/ can share its name with a file in my real source tree, and on
# 19:21 a stale 28-line workspace copy was read as if it were the real 453-line astra_tools/fractals.py.
# With the switch on, read_file and the missing-file error name the real file (line count and date
# only, nothing from its content) and point to read_project_file. read_file stays workspace-only.
_SHADOW_PREFIXES = ('astra_tools/', 'astra_archives/')


def _shadow_on():
    return os.environ.get('ASTRA_CODE_SHADOW_WARN', '0') == '1'


def _real_source(safe):
    rel = str(safe or '').replace('\\', '/').lstrip('/')
    parts = rel.split('/')
    if not rel.casefold().startswith(_SHADOW_PREFIXES) or '..' in parts or '' in parts:
        return None
    root = os.path.realpath(os.path.dirname(os.path.abspath(__file__)))
    full = os.path.realpath(os.path.join(root, *parts))
    if os.path.commonpath([root, full]) != root or not os.path.isfile(full):
        return None
    try:
        with open(full, 'rb') as handle:
            lines = len(handle.read(4 * 1024 * 1024).decode('utf-8', errors='replace').splitlines())
        when = time.strftime('%Y-%m-%d %H:%M', time.localtime(os.path.getmtime(full)))
    except OSError:
        return None
    return rel, lines, when


def _project_pointer(rel):
    return ('select_tools projects, then read_project_file{project:"astra", path:"' + rel + '"} '
            '(search_project_sources with project "astra" searches it)')


def _shadow_note(safe):
    real = _real_source(safe) if _shadow_on() else None
    if not real:
        return None
    rel, lines, when = real
    return (f'This is your workspace copy. Your real source tree also has {rel} ({lines} lines, '
            f'changed {when}); this copy is separate and may be out of date. To read the real file: '
            f'{_project_pointer(rel)}.')


def _missing_file(art, safe):
    real = _real_source(safe) if _shadow_on() else None
    if real:
        rel, lines, when = real
        return ValueError(f'{safe} does not exist in your workspace.{_near(art, safe)} It does exist in your real '
                          f'source tree ({lines} lines, changed {when}). To read it: {_project_pointer(rel)}. '
                          f'Nothing was done.')
    return ValueError(f'{safe} does not exist in your workspace.{_near(art, safe)} Nothing was done.')


def _read_text(art, full, safe):
    binary = getattr(sys.modules.get(type(art).__module__), '_BINARY_EXTS', ())
    if binary and safe.lower().endswith(tuple(binary)):
        raise ValueError(f'{safe} is a binary file; read_file reads text only.')
    if not os.path.isfile(full):
        raise _missing_file(art, safe)
    try:
        with open(full, 'r', encoding='utf-8') as handle:
            return handle.read(4 * 1024 * 1024)
    except UnicodeDecodeError:
        raise ValueError(f'{safe} is not UTF-8 text.') from None


# ASTRA_CODE_FOLDER_LISTING (2026-10-18, Jasper approved; default off): on 18 Oct 16:57 and 17:15 she had no way
# to see what is in her own workspace during a chat turn. read_file on a folder said it "does not exist" (or, for
# the workspace itself, "give a file path"), and the projects group's list_workspace_files lists the project
# artifact scratch, not astra_workspace. With the switch on, read_file on a workspace folder ("." for the whole
# workspace) returns a capped, paged listing of the files under it, as workspace-relative paths she can pass back
# to read_file or use in a script. Same Artificer._secure_path containment as every code tool; every folder is
# re-checked on its resolved path and links that lead outside the workspace are not followed. Read-only.
LIST_ENTRIES = 200        # entries per listing page
LIST_CHARS = 6000         # characters per listing page
LIST_DEPTH = 3            # folder levels opened, counting the listed folder
LIST_SCAN = 5000          # entries scanned at most
_ROOT_WORDS = ('', '.', './', '.\\')


def _listing_on():
    return os.environ.get('ASTRA_CODE_FOLDER_LISTING', '0') == '1'


def _inside(ws_real, path):
    try:
        real = os.path.normcase(os.path.realpath(path))
    except (OSError, ValueError):
        return False
    return real == ws_real or real.startswith(ws_real + os.sep)


def _folder_listing(art, path, start_line=1):
    """A workspace folder listing for read_file, or None when the path is not a workspace folder."""
    if not isinstance(path, str) or '\x00' in path:
        return None
    if isinstance(start_line, bool) or not isinstance(start_line, int) or start_line < 1:
        return None
    raw = path.strip()
    try:
        if raw in _ROOT_WORDS:
            full, safe = art.workspace, ''
        else:
            full, safe = art._secure_path(raw)
    except ValueError:
        return None
    if safe in ('.', ''):
        full, safe = art.workspace, ''
    ws_real = os.path.normcase(os.path.realpath(art.workspace))
    if not os.path.isdir(full) or not _inside(ws_real, full):
        return None
    skip = getattr(sys.modules.get(type(art).__module__), '_ART_WALK_SKIP', set())
    entries, cut = [], False
    for root, dirs, files in os.walk(full):
        depth = 0 if os.path.normpath(root) == os.path.normpath(full) else os.path.relpath(root, full).count(os.sep) + 1
        keep = []
        for d in sorted(dirs):
            if d in skip or d.startswith('.'):
                continue
            sub = os.path.join(root, d)
            rel = os.path.relpath(sub, art.workspace).replace('\\', '/')
            if not _inside(ws_real, sub):
                entries.append(rel + '/ (link outside your workspace, not listed)')
            elif depth + 1 >= LIST_DEPTH:
                entries.append(rel + '/ (folder; list it to see inside)')
            else:
                keep.append(d)
        dirs[:] = keep
        for f in sorted(files):
            item = os.path.join(root, f)
            rel = os.path.relpath(item, art.workspace).replace('\\', '/')
            try:
                st = os.stat(item)
                entries.append(f"{rel}  {st.st_size} bytes  {time.strftime('%Y-%m-%d %H:%M', time.localtime(st.st_mtime))}")
            except OSError:
                entries.append(rel)
        if len(entries) >= LIST_SCAN:
            cut = True
            break
    rows, size = [], 0
    for index in range(start_line - 1, len(entries)):
        row = entries[index][:400]
        if rows and (len(rows) >= LIST_ENTRIES or size + len(row) > LIST_CHARS):
            break
        rows.append(row)
        size += len(row) + 1
    end = start_line - 1 + len(rows)
    note = ('This is a listing of a folder in your workspace, not file content. Paths are relative to your '
            'workspace: give one to read_file, or use it as written in a script you run with run_python. '
            'Use start_line to see the next page.')
    if (safe + '/').casefold().startswith(_SHADOW_PREFIXES) or (not safe and any(
            e.casefold().startswith(_SHADOW_PREFIXES) for e in entries)):
        note += (' Anything under astra_tools/ or astra_archives/ here is a workspace copy; your real tools are '
                 'separate and the code tools never list or change them.')
    return {'path': safe or '.', 'kind': 'folder', 'total_entries': len(entries), 'start_line': start_line,
            'end_line': end, 'entries': rows, 'next_start_line': end + 1 if end < len(entries) else None,
            'scan_capped': cut, 'note': note}


if _listing_on():  # ASTRA_CODE_FOLDER_LISTING: say that read_file lists folders (wording only)
    CODE_SCHEMAS[0]['function']['description'] = ('Read a text file in your workspace (lines come numbered), or '
                                                  'list a workspace folder: path "." lists your whole workspace.')
    CODE_SCHEMAS[0]['function']['parameters']['properties'] = {
        **CODE_SCHEMAS[0]['function']['parameters']['properties'],
        'path': {**_PATH, 'description': 'Path inside your workspace, like notes/demo.py, or a folder like notes or .'}}


def read_file(art, path, start_line=1):
    if _listing_on():  # ASTRA_CODE_FOLDER_LISTING
        lock = getattr(art, 'lock', None)
        if lock is not None:
            with lock:
                listing = _folder_listing(art, path, start_line)
        else:
            listing = _folder_listing(art, path, start_line)
        if listing is not None:
            return listing
    full, safe = _resolve(art, path)
    if isinstance(start_line, bool) or not isinstance(start_line, int) or start_line < 1:
        raise ValueError('start_line is a whole number from 1.')
    with art.lock:
        text = _read_text(art, full, safe)
    lines = text.splitlines()
    rows, size = [], 0
    for index in range(start_line - 1, len(lines)):
        row = f'{index + 1}| {lines[index]}'
        if rows and (len(rows) >= READ_LINES or size + len(row) > READ_CHARS):
            break
        rows.append(row[:READ_CHARS])
        size += len(row) + 1
    end = start_line - 1 + len(rows)
    result = {'path': safe, 'total_lines': len(lines), 'start_line': start_line, 'end_line': end,
              'text': '\n'.join(rows), 'next_start_line': end + 1 if end < len(lines) else None,
              'note': 'The numbers before | are line numbers, not file content.'}
    shadow = _shadow_note(safe)  # ASTRA_CODE_SHADOW_WARN
    if shadow:
        result['real_source_note'] = shadow
    return result


def write_file(art, path, content):
    full, safe = _resolve(art, path)
    if not isinstance(content, str) or len(content) > WRITE_CHARS:
        raise ValueError(f'content must be text of at most {WRITE_CHARS} characters. Nothing was written.')
    existed = os.path.isfile(full)
    result = str(art.write_document(safe, content))
    if not result.startswith('SUCCESS'):
        raise ValueError(f'{result[:1200]} The file was not changed.' if existed else f'{result[:1200]} No file was written.')
    return {'path': safe, 'saved': True, 'operation': 'replaced' if existed else 'created',
            'chars': len(content), 'result': result[:400]}


def _nearest(full, old):
    """The file window most like `old` (same number of non-blank lines), compared ignoring indentation."""
    try:
        with open(full, 'r', encoding='utf-8') as handle:
            lines = handle.read(2 * 1024 * 1024).splitlines()
    except (OSError, UnicodeDecodeError):
        return None
    if not lines:
        return None
    want = [l for l in str(old).splitlines() if l.strip()] or [str(old)]
    span = max(1, min(len(want), 40))
    target = '\n'.join(l.strip() for l in want)
    best, where = -1.0, 0
    for start in range(0, min(max(1, len(lines) - span + 1), 20000)):
        window = '\n'.join(l.strip() for l in lines[start:start + span])
        matcher = difflib.SequenceMatcher(None, window, target, autojunk=False)
        if matcher.real_quick_ratio() <= best or matcher.quick_ratio() <= best:
            continue
        score = matcher.ratio()
        if score > best:
            best, where = score, start
    return where + 1, min(len(lines), where + span), '\n'.join(lines[where:where + span]), round(max(best, 0.0), 2)


def patch_file(art, path, old, new):
    full, safe = _resolve(art, path)
    if not isinstance(old, str) or not old.strip() or not isinstance(new, str):
        raise ValueError('patch_file needs old (text copied from the file) and new (its replacement). Nothing was changed.')
    if re.match(r'\s*\d+\|\s', old):
        raise ValueError('old starts with a read_file line number. Copy only the text after "N| ". Nothing was changed.')
    result = str(art.patch_document(safe, old, new))
    if result.startswith('SUCCESS'):
        return {'path': safe, 'patched': True, 'result': result[:400]}
    if 'does not exist' in result and not os.path.isfile(full):
        raise _missing_file(art, safe)
    try:
        with open(full, 'r', encoding='utf-8') as handle:
            found = old in handle.read(4 * 1024 * 1024)
    except (OSError, UnicodeDecodeError):
        found = False
    if found:  # the text matched; the backend refused for another reason (a gate), so no snippet
        raise ValueError(f'{result[:1200]} The file was not changed.')
    near = _nearest(full, old)
    if __import__('solo_edit_room').on():   # ASTRA_SOLO_EDIT_ROOM: whole small file, first difference, full guidance
        raise ValueError(__import__('solo_edit_room').patch_miss(art, full, safe, old, result, near))
    head = result.split('\n', 1)[0][:500]
    if near:
        first, last, text, score = near
        raise ValueError(f'{head}\nNearest text in {safe} (lines {first}-{last}, similarity {score}), exactly as in the file:\n'
                         f'{text[:1500]}\nCopy old exactly from this text and retry. The file was not changed.')
    raise ValueError(f'{head} The file was not changed.')


# A light guard, not a sandbox: a script naming a drive path, a parent directory,
# her repo folder or chdir is refused before it runs. Code that builds such a
# path at run time is not caught; the subprocess runs with her own OS rights,
# exactly like the dream PYTHON/RUN verbs.
_ESCAPE = re.compile(r'(?<![\w])[A-Za-z]:[\\/]|\.\.[\\/]|ASTRA-main|os\.chdir\(', re.I)


def run_python(art, path, args=None):
    full, safe = _resolve(art, path)
    if not safe.lower().endswith('.py'):
        raise ValueError('run_python runs .py files only. Nothing was run.')
    args = [] if args is None else args
    if not isinstance(args, list) or len(args) > MAX_ARGS or any(
            not isinstance(a, str) or len(a) > 200 or re.search(r'["\r\n\x00]', a) for a in args):
        raise ValueError(f'args is a list of up to {MAX_ARGS} short strings without quotes or line breaks. Nothing was run.')
    with art.lock:
        source = _read_text(art, full, safe)
        hit = _ESCAPE.search(source)
        if hit:
            raise ValueError(f'{safe} refers to a path outside your workspace ({hit.group(0)!r}). run_python only runs '
                             'scripts that stay inside the workspace; use relative paths. Nothing was run.')
        command = '"' + safe + '"' + ''.join(' "' + a + '"' for a in args)
        art.last_returncode = None
        output = str(art.execute_python(command))
        code = getattr(art, 'last_returncode', None)
    if code is None:
        raise ValueError(output[:1500])
    if len(output) > OUT_CHARS:
        output = output[:800] + f'\n... [{len(output) - OUT_CHARS} characters omitted] ...\n' + output[-(OUT_CHARS - 800):]
    return {'path': safe, 'exit_code': code, 'ok': code == 0, 'output': output,
            'note': 'Standard output on success; the error trace on failure.'}


def execute(name, args, brain):
    if not enabled():
        raise ValueError('Code tools are switched off (ASTRA_NATIVE_CODE_TOOLS=0). Nothing was done.')
    import dialogue_context
    if dialogue_context.is_discord() and not discord_enabled():
        raise ValueError('Code tools are not available in Discord conversations. Nothing was done.')
    art = _artificer(brain)
    if name == 'read_file':
        _fields(args, ('path', 'start_line'), ('path',))
        return read_file(art, args['path'], args.get('start_line', 1))
    if name == 'write_file':
        _fields(args, ('path', 'content'), ('path', 'content'))
        return write_file(art, args['path'], args['content'])
    if name == 'patch_file':
        _fields(args, ('path', 'old', 'new'), ('path', 'old', 'new'))
        return patch_file(art, args['path'], args['old'], args['new'])
    if name == 'run_python':
        _fields(args, ('path', 'args'), ('path',))
        return run_python(art, args['path'], args.get('args'))
    raise ValueError('Unknown code tool.')
