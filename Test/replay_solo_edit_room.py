"""ASTRA_SOLO_EDIT_ROOM replay (Wren, 27 Oct 2026): the real patch_file / write_file calls of the 26-27 Oct solo
turns (Test/fixtures/solo_edit_room_20261026.json, read from turn_journal), run again through code_tools on a
temporary copy of each file as she last read it, with the switch off and on.

python Test/replay_solo_edit_room.py   prints, per call, what she saw (journal), what code gives at 0 and at 1."""
import json
import os
import re
import sys
import tempfile
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
FIXTURE = HERE / 'fixtures' / 'solo_edit_room_20261026.json'
EDIT_TURNS = ('7af99b22', '548bdb09', '1a902262', '703a0295')
_NUM = re.compile(r'^\d+\| ?', re.M)


def load():
    return json.loads(FIXTURE.read_text(encoding='utf-8'))


def turn(prefix, data=None):
    data = data or load()
    return next(v for k, v in data.items() if k.startswith(prefix))


def name_of(r):
    return (r.get('arguments') or {}).get('action') or (r.get('call') or {}).get('name')


def args_of(r):
    if isinstance(r.get('tool_arguments'), dict):
        return dict(r['tool_arguments'])
    raw = (r.get('call') or {}).get('arguments')
    if isinstance(raw, str):
        try:
            value = json.loads(raw)
        except json.JSONDecodeError:
            return None
        return value if isinstance(value, dict) else None
    return None


def file_text(read_receipt):
    """The whole file as one full read_file page showed it, or None (paged / folder / failed)."""
    res = read_receipt.get('result') or {}
    if not read_receipt.get('success') or res.get('kind') == 'folder' or 'text' not in res:
        return None
    if res.get('start_line', 1) != 1 or res.get('next_start_line') is not None:
        return None
    rows = res['text'].split('\n') if res['text'] else []
    return '\n'.join(_NUM.sub('', r, count=1) for r in rows) + ('\n' if rows else '')


def artificer(workspace):
    import artificer as _a
    from config import CONFIG
    art = _a.Artificer.__new__(_a.Artificer)
    art.lock, art._tool_cache, art.cfg, art.exec_cfg = threading.RLock(), {}, CONFIG, CONFIG.execution
    art.workspace = str(workspace)
    art.tools_dir = os.path.join(str(workspace), 'astra_tools')
    art.archives_dir = os.path.join(str(workspace), 'astra_archives')
    return art


def _call(art, name, args):
    import code_tools
    try:
        if name == 'patch_file':
            return True, code_tools.patch_file(art, args.get('path'), args.get('old'), args.get('new'))
        return True, code_tools.write_file(art, args.get('path'), args.get('content'))
    except ValueError as error:
        return False, str(error)


def _set(env, value):
    if value is None:
        env.pop('ASTRA_SOLO_EDIT_ROOM', None)
    else:
        env['ASTRA_SOLO_EDIT_ROOM'] = value


def replay_turn(prefix, data=None):
    """[{index, name, path, journal_error, off, on}] for every patch_file/write_file call of the turn whose
    arguments were readable. The file state comes from her last full read (or, before any read, the next one
    when nothing changed it in between); successful calls are replayed so the state moves as it did."""
    import code_tools
    t = turn(prefix, data)
    receipts = t['receipts']
    rows = []
    saved = os.environ.get('ASTRA_SOLO_EDIT_ROOM')
    with tempfile.TemporaryDirectory() as tmp:
        art = artificer(tmp)
        known = set()

        def norm(path):
            try:
                return code_tools._resolve(art, path)
            except ValueError:
                return None, None

        def put(path, text):
            full, safe = norm(path)
            if full:
                os.makedirs(os.path.dirname(full), exist_ok=True)
                with open(full, 'w', encoding='utf-8', newline='') as h:
                    h.write(text)
                known.add(safe)

        try:
            for i, r in enumerate(receipts):
                name = name_of(r)
                if name == 'read_file':
                    text = file_text(r)
                    if text is not None:
                        put((r.get('result') or {}).get('path') or args_of(r).get('path'), text)
                    continue
                if name not in ('patch_file', 'write_file'):
                    continue
                args = args_of(r)
                if args is None:
                    continue           # unreadable (cut-off) arguments: covered by the finish_reason test
                full, safe = norm(args.get('path')) if isinstance(args.get('path'), str) else (None, None)
                if safe and safe not in known and not r.get('success'):
                    for later in receipts[i + 1:]:       # no read yet: the next read, if nothing changed it
                        if name_of(later) in ('patch_file', 'write_file') and later.get('success'):
                            break
                        if name_of(later) == 'read_file' and file_text(later) is not None and \
                                norm((later.get('result') or {}).get('path') or '')[1] == safe:
                            put(safe, file_text(later))
                            break
                before = None
                if full and os.path.isfile(full):
                    before = Path(full).read_bytes()
                _set(os.environ, None)
                ok0, off = _call(art, name, args)
                after0 = Path(full).read_bytes() if full and os.path.isfile(full) else None
                if full and before is not None:
                    Path(full).write_bytes(before)
                elif full and after0 is not None and before is None:
                    os.remove(full)
                _set(os.environ, '1')
                ok1, on = _call(art, name, args)
                if full and before is not None and not r.get('success'):
                    Path(full).write_bytes(before)
                if r.get('success') and full and os.path.isfile(full) and safe:
                    known.add(safe)
                rows.append({'index': i, 'name': name, 'path': args.get('path'), 'journal_success': bool(r.get('success')),
                             'journal_error': r.get('error'), 'off_ok': ok0, 'off': off, 'on_ok': ok1, 'on': on})
        finally:
            _set(os.environ, saved)
    return rows


def main():
    data = load()
    for prefix in EDIT_TURNS:
        t = turn(prefix, data)
        print('=' * 100)
        print(f"turn {prefix} ({t['label_gmt']} GMT)")
        for row in replay_turn(prefix, data):
            if row['journal_success']:
                continue
            same = row['off'] == row['journal_error']
            print('-' * 100)
            print(f"receipt {row['index']} {row['name']} {row['path']}  off == journal: {same}")
            print('BEFORE (switch 0):\n' + str(row['off']))
            print('AFTER (switch 1):\n' + str(row['on']))


if __name__ == '__main__':
    main()
