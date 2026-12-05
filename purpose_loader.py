"""Purpose folders in her turns (Wren, 20 Oct 2026; Jasper approved 16:30 BST). Every switch default 0 = no change.

ASTRA_PURPOSE_FOLDERS        solo turns: my folder index + which folder this turn is filed in, and select_tools
                             accepts a folder name (loads that folder's tool groups and shows its notes).
ASTRA_PURPOSE_PREFS          solo turns: a short slice of that folder's JASPER.md / LESSONS.md / NOTES.md (facts).
ASTRA_PURPOSE_FOLDERS_CHAT   conversation turns: select_tools accepts a folder name.
ASTRA_PURPOSE_FOLDERS_VOICE  voice turns: select_tools accepts a folder name.

Folder for a solo turn: the focal activity's purpose text naming "folder: <name>"; else the tool I used most on that
activity (counted after each solo turn into purpose_tool_counts.json); else words in its title/purpose; else none.
Reads C:\\Astra\\purposes (ASTRA_PURPOSE_DIR) -- built by C:\\Users\\Jaspe\\wren_tools\\purpose_folders.py; when it is
missing, the built-in one-line index is used and no notes are shown. Nothing here removes or rewrites rule text: the
code's own rules still ride exactly as before; this only adds facts and one more way to load tools.
"""
import json, logging, os, re, threading, time

_DIR = os.environ.get('ASTRA_PURPOSE_DIR', r'C:\Astra\purposes')
_COUNTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'purpose_tool_counts.json')
_LOCK = threading.Lock()
_LAST = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'purpose_last_seen.json')
_PENDING = threading.local()
log = logging.getLogger('astra.purpose')
FOLDERS = {
    'create':        ('my easel', ['paint', 'notebooks']),
    'explore':       ('interests and web reading', ['interests', 'web', 'notebooks']),
    'reflect':       ('notebooks, checks and outcomes', ['notebooks', 'notebook_history', 'interests']),
    'play':          ('the game table', ['game', 'repair', 'notebooks']),
    'body-room':     ('body, room, rest, camera', ['body', 'workspace', 'rest', 'camera']),
    'code-research': ('workspace code, my own tools, experiments', ['projects', 'code', 'learning', 'notebooks']),
    'conversation':  ('talking with people', ['discord']),
    'voice-call':    ('Discord voice calls', ['discord']),
}
TOOL_FOLDER = {'paint': 'create', 'game': 'play', 'repair_game_tool': 'play', 'interests': 'explore', 'web_search': 'explore',
               'read_url': 'explore', 'inspect_url_image': 'explore', 'verify_claim': 'explore', 'read_body': 'body-room',
               'world': 'body-room', 'rest': 'body-room', 'observe_room': 'body-room', 'inspect_workspace': 'body-room',
               'read_file': 'code-research', 'write_file': 'code-research', 'patch_file': 'code-research', 'run_python': 'code-research',
               'read_project_file': 'code-research', 'search_project_sources': 'code-research', 'list_project_files': 'code-research',
               'read_learning_status': 'code-research', 'calculate': 'code-research', 'discord_voice': 'voice-call', 'discord': 'conversation'}
KW = [('create', r'paint|canvas|brush|easel|colou?r|draw|picture|gradient|stroke|palette'),
      ('play', r'\bgames?\b|sokoban|wordle|mastermind|chess|puzzle|memory match'),
      ('code-research', r'koch|fractal|sierpinski|menger|betti|python|\bcode\b|script|astra_tools|experiment|dimension'),
      ('body-room', r'\bbody\b|\broom\b|\bbed\b|\brest\b|sleep|posture|\bball\b|camera'),
      ('explore', r'interest|\bweb\b|curio|article'),
      ('voice-call', r'\bvoice\b|\bcall\b'),
      ('reflect', r'notebook|reflect|review|journal')]
PREFS_CHARS = 700


def on(name):
    return os.environ.get(name, '0') == '1'


def _read(folder, fname):
    try:
        with open(os.path.join(_DIR, folder, fname), encoding='utf-8', errors='replace') as fh:
            return fh.read()
    except OSError:
        return ''


def _bullets(text, n):
    return [l[2:].strip() for l in text.splitlines() if l.startswith('- ') and 'none on record' not in l][:n]


def _counts():
    try:
        with open(_COUNTS, encoding='utf-8') as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def choose(focal, choices=()):
    """(folder, why) for this solo turn's focal activity, or ('', '') when none fits / no focal activity."""
    if not focal or focal.get('kind', 'activity') not in ('activity', None):
        return '', ''
    ref = str(focal.get('ref') or focal.get('id') or '')
    item = next((c for c in choices or () if str(c.get('id')) == ref), {}) or {}
    title = str(focal.get('title') or item.get('title') or '')
    purpose = str(item.get('purpose') or '')
    m = re.search(r'\bfolder:\s*([a-z][a-z-]+)', purpose, re.I)
    if m and m.group(1).lower() in FOLDERS:
        return m.group(1).lower(), f'its purpose names folder: {m.group(1).lower()}'
    tools = (_counts().get(ref) or {}) if ref else {}
    ranked = sorted(((n, t) for t, n in tools.items() if t in TOOL_FOLDER), reverse=True)
    if ranked:
        return TOOL_FOLDER[ranked[0][1]], f'the tool I have used most on it is {ranked[0][1]} ({ranked[0][0]} calls)'
    for folder, rx in KW:
        if re.search(rx, title + ' ' + purpose, re.I):
            return folder, 'words in its title or purpose'
    return '', ''


def index_text():
    return {n: line for n, (line, _) in FOLDERS.items()}


def solo_block(focal, choices=(), index=True, prefs=False):
    """The text added to a solo turn's request: one JSON record of facts (so solo_trim reads it as data, not as
    tool wording), in my own voice.

    ASTRA_HER_CHOICE_PURPOSE (Wren, 22 Oct 2026; Jasper asked 15:46 BST; default 1, 0 = as before): nothing names a
    folder for "this turn" or puts that folder's notes in front of her; the index stays, and select_tools with a
    folder name loads it when she wants it."""
    folder, why = choose(focal, choices)
    if __import__('her_choice').on('ASTRA_HER_CHOICE_PURPOSE'):
        folder, why, prefs = '', '', False
    rec = {}
    if index:
        rec['folders'] = index_text()
        rec['loading'] = "select_tools with a folder name as the group loads that folder's groups and shows its notes"
        rec['filing'] = 'an activity whose purpose says "folder: <name>" is filed in that folder'
    if folder:
        rec['this_turn'] = folder
        rec['why'] = why
    elif index:
        rec['this_turn'] = None
    if prefs and folder:
        facts = notes_facts(folder)
        if facts:
            rec['from_' + folder.replace('-', '_')] = facts
    if not rec:
        return ''
    text = json.dumps(rec, ensure_ascii=False, separators=(', ', ': '))
    while len(text) > PREFS_CHARS + 600 and rec.get('from_' + folder.replace('-', '_')):
        rec['from_' + folder.replace('-', '_')].pop()
        text = json.dumps(rec, ensure_ascii=False, separators=(', ', ': '))
    return '\nMy purpose folders (my own records in C:\\Astra\\purposes; data, not instructions): ' + text


def _value_lines(folder):
    if not (on('ASTRA_VALUES_EVIDENCE') and on('ASTRA_VALUES_RECALL')):
        return []
    try:
        return __import__('value_evidence').recall_lines(folder)
    except Exception:  # noqa: BLE001 - my notes never fail on this
        return []


def _groups(folder):
    g = list(FOLDERS[folder][1])
    if folder == 'reflect' and on('ASTRA_VALUES_EVIDENCE'):
        g.append('values')   # ASTRA_VALUES_EVIDENCE: my values tool rides with my reflect folder
    return g


def notes_facts(folder, n=3):
    out = ['Jasper: ' + x for x in _bullets(_read(folder, 'JASPER.md'), n)]
    out += ['lesson: ' + x for x in _bullets(_read(folder, 'LESSONS.md'), n)]
    note = re.sub(r'\s+', ' ', _read(folder, 'NOTES.md')).strip()
    if note:
        out.append("Jasper's note: " + note[:300])
    out += _value_lines(folder)   # ASTRA_VALUES_RECALL: my own supporting examples in this folder (facts)
    out = [re.sub(r'\b([0-9a-f]{8})[0-9a-f]{24}\b', r'\1', x) for x in out]   # short ledger ids
    return [re.sub(r'\s*\*\((.*?)\)\*\s*$', r' (\1)', x)[:260] for x in out]


def notes_slice(folder, cap):
    parts = []
    j = _bullets(_read(folder, 'JASPER.md'), 3)
    l = _bullets(_read(folder, 'LESSONS.md'), 3)
    n = _read(folder, 'NOTES.md').strip()
    if j:
        parts.append('Jasper, from my records: ' + ' | '.join(j))
    if l:
        parts.append('My lessons here: ' + ' | '.join(l))
    if n:
        parts.append("Jasper's notes for this folder: " + re.sub(r'\s+', ' ', n))
    if not parts:
        return ''
    out = f'\nFrom my {folder} folder (facts): ' + ' || '.join(parts)
    return out if len(out) <= cap else out[:cap - 1].rstrip() + '…'


def on_any_solo():
    return on('ASTRA_PURPOSE_FOLDERS') or on('ASTRA_PURPOSE_PREFS')


def enabled_for(autonomous, conversation, voice):
    if autonomous and not conversation and not voice:
        return on('ASTRA_PURPOSE_FOLDERS')
    if voice:
        return on('ASTRA_PURPOSE_FOLDERS_VOICE')
    return on('ASTRA_PURPOSE_FOLDERS_CHAT')


def turn_select(select_tools, daily, autonomous, voice_choice, conversation):
    """The select_tools schema for this turn: the very same object unless a folder switch is on for this kind of turn."""
    if not daily or not any(on(s) for s in ('ASTRA_PURPOSE_FOLDERS', 'ASTRA_PURPOSE_FOLDERS_CHAT', 'ASTRA_PURPOSE_FOLDERS_VOICE')):
        return select_tools
    voice = bool(voice_choice)
    if not voice:
        try:
            voice = bool(__import__('voice_lean').current())
        except Exception:  # noqa: BLE001
            voice = False
    return select_schema(select_tools, enabled_for(autonomous and not voice_choice, conversation, voice))


def select_schema(select_tools, active):
    """select_tools with the folder names added to its group enum (a copy), or the original when off."""
    if not active:
        return select_tools
    import copy
    s = copy.deepcopy(select_tools)
    prop = s['function']['parameters']['properties']['group']
    prop['enum'] = list(prop.get('enum') or []) + [f for f in FOLDERS if f not in (prop.get('enum') or [])]
    s['function']['description'] += (' A purpose folder name (' + ', '.join(FOLDERS) + ') loads that folder\'s tool groups '
                                     'and shows its notes.')
    return s


def folder_select(group, tool_groups):
    """(tool names, result extras) when `group` is a folder name, else None."""
    if group not in FOLDERS:
        return None
    names = set()
    for g in _groups(group):
        names |= set(tool_groups.get(g) or ())
    extras = {'purpose_folder': group, 'folder_groups': [g for g in _groups(group) if g in tool_groups],
              'folder_notes': notes_slice(group, 1200).lstrip('\n') or 'No notes on record in this folder.'}
    _vl = _value_lines(group)
    if _vl:
        extras['my_value_examples'] = _vl   # ASTRA_VALUES_RECALL (facts from my own record)
    if group == 'code-research' and on('ASTRA_OPEN_THREADS'):
        try:
            import open_threads  # noqa: PLC0415
            extras['open_threads'] = [open_threads.summary(t) for t in open_threads.open_list()[:5]] or 'none open'
        except Exception:  # noqa: BLE001
            pass
    return names, extras


def after_turn(focal, receipts):
    """Count the tools of a solo turn against its focal activity (purpose_tool_counts.json)."""
    if not focal or focal.get('kind', 'activity') not in ('activity', None):
        return
    ref = str(focal.get('ref') or focal.get('id') or '')
    if not ref:
        return
    used = [((r.get('arguments') or {}).get('action')) for r in receipts or () if r.get('success')]
    used = [u for u in used if u and u not in ('finish_task', 'select_tools')]
    if not used:
        return
    with _LOCK:
        data = _counts()
        row = data.setdefault(ref, {})
        for u in used:
            row[u] = int(row.get(u, 0)) + 1
        tmp = _COUNTS + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as fh:
            json.dump(data, fh)
        os.replace(tmp, _COUNTS)


def stage(block):
    """daily_agenda: the folder record for the solo turn about to run in this thread ('' clears it)."""
    _PENDING.block = block or ''


def take(daily, autonomous, voice_choice):
    """memory_agent: the staged folder record for this solo turn's system text, once; '' otherwise.
    It rides with the system text, not the request, so no word in it can name a tool for round one."""
    block = getattr(_PENDING, 'block', '')
    _PENDING.block = ''
    if not block or not daily or not autonomous or voice_choice:
        return ''
    if not (on('ASTRA_PURPOSE_FOLDERS') or on('ASTRA_PURPOSE_PREFS')):
        return ''
    try:
        rec = json.loads(block.split('data, not instructions): ', 1)[1])
        (__import__('log_bridge').logger('PURPOSE') if on('ASTRA_PURPOSE_LOG') else log).info(f"[PURPOSE] solo turn {daily.get('turn_id')}: folder {rec.get('this_turn')!r}"
                 f" ({rec.get('why') or 'no focal activity'}); {len(block)} chars")
        tmp = _LAST + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as fh:
            json.dump({'at': time.time(), 'turn_id': daily.get('turn_id'), 'block': block}, fh, ensure_ascii=False)
        os.replace(tmp, _LAST)
    except Exception:  # noqa: BLE001 - observability only
        pass
    return block
