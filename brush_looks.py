"""Looks at her saved paintings, kept (2026-10-03, Jasper: she needs the right tools to ask the right questions).

Before this, the only description of a finished picture was made at the moment of saving ('What the finished picture looks like'), shown once and overwritten by the next look: canvas_state holds ONE description, for the
one image looked at last. A question such as "can you see the picture you drew and let me know what you thought of it?" had no instrument: `paint look` needed an open canvas and `open` starts a new blank one. This
store keeps, per saved picture, what is known about it from OUTSIDE her wording: the file, the title and time she saved it, the stroke count, numbers MEASURED from the pixels (brush_predictor.measure: no language),
every look at it with when and how it was made (the look held when it was saved: source 'save'; a look made later, from the file: source 'later') and every time a kept look was read (views).

One small JSON file per picture, astra_workspace/brush/looks/<picture file name>.json, beside the paintings folder (the folder is derived from the picture's own path, so a moved or test folder carries its own
records). One file per picture means a damaged or locked file costs one picture, and two pictures never share a read-modify-write. A write goes to a unique temp file and is moved into place, retried a few times when
Windows refuses because a reader has the file open. A file that exists but is NOT a readable record (not JSON, not an object) is set aside as <name>.corrupt-<time> before anything is written; a file that cannot be
read for any other reason (a lock, a permission) is left alone and the write is refused: it is never replaced by a record that holds only the new note. Writers return False instead of raising: a failed note loses a
note, never a painting. Within one process the read-modify-write is serialised by a lock; across processes (the app and a brush.py subprocess) the window is a few milliseconds and the cost of a lost update is one note.

What it does not do: judge anything, say what she thought, or touch the open canvas's single description in canvas_state. A look is the vision model's description: the same multimodal weights as her words, so only the
measured numbers are strictly non-language; each look says its source. The look 'held when it was saved' can be the description of identical pixels made earlier in the sitting (brush._look reuses a description of an
unchanged image), so it is a look at THIS picture's pixels, not necessarily made at the moment of saving. No model call here.

What leaves this module toward her prompts and records is only an existence fact (look_status: whether a look was held at saving, whether one was made later, whether a kept look was read), never the text of a look."""
import json
import os
import re
import threading
import time

_ROOT = os.path.dirname(os.path.abspath(__file__))
_DIR = os.path.join(_ROOT, 'astra_workspace', 'brush')      # the default brush folder for pictures() / choose(); a picture's own path decides where ITS record lives
CAP_LOOKS = 6                                               # looks kept per picture, the one held at saving first and never pushed out
CAP_VIEWS = 6
_STAMP = re.compile(r'^(\d{8})_(\d{6})_(.*)\.png$', re.I)
_LOCK = threading.Lock()
_COUNTER = [0]


def _brush_dir_of(file):
    """The brush folder a picture file belongs to: <brush>/paintings/<file>.png -> <brush>."""
    return os.path.dirname(os.path.dirname(os.path.abspath(str(file))))


def _record_path(file):
    return os.path.join(_brush_dir_of(file), 'looks', os.path.basename(str(file)) + '.json')


def sha12(img):
    import brush_predictor  # noqa: PLC0415
    return brush_predictor.pixels_sha256(img)[:12]


def measure_whole(img):
    """Numbers from the pixels alone (mean and spread of colour, coverage, luminance): no language involved."""
    import brush_predictor  # noqa: PLC0415
    w, h = img.size
    m = brush_predictor.measure(img, (0, 0, w, h))
    mean = m.get('mean_rgb') or [0, 0, 0]
    return {'mean_rgb': [round(v, 3) for v in mean], 'std_rgb': [round(v, 3) for v in (m.get('std_rgb') or [])],
            'coverage': round(float(m.get('coverage') or 0.0), 3),
            'luminance': round(0.2126 * mean[0] + 0.7152 * mean[1] + 0.0722 * mean[2], 3), 'size': [w, h]}


def _clean(text, cap=900):
    return ' '.join(str(text or '').split())[:cap]


def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


# ------------------------------------------------------------------------------------------------------------------------------ one record
def _repair(r):
    """A record whose fields have the wrong type is repaired field by field (looks and views to lists of dicts, numbers to numbers, title to text, measure to an object) so one bad field costs that field only."""
    r['looks'] = [x for x in (r.get('looks') if isinstance(r.get('looks'), list) else []) if isinstance(x, dict) and x.get('text')]
    r['views'] = [x for x in (r.get('views') if isinstance(r.get('views'), list) else []) if isinstance(x, dict)]
    if not _num(r.get('saved_at')):
        r.pop('saved_at', None)
    if not _num(r.get('strokes')):
        r.pop('strokes', None)
    if not isinstance(r.get('title'), str):
        r.pop('title', None)
    if not isinstance(r.get('measure'), dict):
        r.pop('measure', None)
    return r


def load_record(file):
    """The record of one picture, or None (absent, unreadable or not a record)."""
    r = None
    for attempt in range(4):
        try:
            with open(_record_path(file), encoding='utf-8') as fh:
                r = json.load(fh)
            break
        except PermissionError:                                 # Windows: a writer's replace is in flight; an unread record is not an absent one
            time.sleep(0.03 * (attempt + 1))
        except Exception:  # noqa: BLE001
            return None
    return _repair(r) if isinstance(r, dict) else None


def _read_for_update(file):
    """(record, ok): the record to update; ok False means the file exists but could not be read for a reason that is not 'it is not a record' (a lock, a permission): the caller must not write."""
    path = _record_path(file)
    try:
        with open(path, encoding='utf-8') as fh:
            raw = json.load(fh)
    except FileNotFoundError:
        return {'looks': [], 'views': []}, True
    except (ValueError, UnicodeDecodeError):                    # not JSON: a damaged file, set aside below
        raw = None
    except OSError:
        return None, False
    if isinstance(raw, dict):
        return _repair(raw), True
    _COUNTER[0] += 1
    try:
        os.replace(path, '{}.corrupt-{}-{}'.format(path, int(time.time()), _COUNTER[0]))
    except OSError:
        return None, False                                      # it could not even be set aside: do not write over it
    return {'looks': [], 'views': []}, True


def _write_record(file, rec):
    path = _record_path(file)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    _COUNTER[0] += 1
    tmp = '{}.tmp-{}-{}-{}'.format(path, os.getpid(), threading.get_ident(), _COUNTER[0])
    with open(tmp, 'w', encoding='utf-8') as fh:
        json.dump(rec, fh, ensure_ascii=False, indent=1)
    for attempt in range(4):
        try:
            os.replace(tmp, path)
            return True
        except PermissionError:                                 # Windows: a reader has the file open
            time.sleep(0.05 * (attempt + 1))
    try:
        os.remove(tmp)
    except OSError:
        pass
    return False


def _update(file, change):
    """Read the record, apply change(record), write it back; False when it could not be read or written (never raises)."""
    try:
        with _LOCK:
            rec, ok = _read_for_update(file)
            if not ok:
                return False
            change(rec)
            return _write_record(file, rec)
    except Exception:  # noqa: BLE001
        return False


def _fit(looks):
    """At most CAP_LOOKS looks: the one held at saving first and always kept, then the newest later ones."""
    saved = [x for x in looks if x.get('source') == 'save'][:1]
    rest = [x for x in looks if x.get('source') != 'save'][-(CAP_LOOKS - len(saved)):]
    return saved + rest


def note_save(sha, *, file, title, saved_at, strokes, text, ok, measure=None):
    """The picture was just saved: its file, title, time, strokes, measured numbers and the look held at saving (kept only when it is a real look: ok). True when written."""
    def change(rec):
        rec.update({'file': str(file), 'title': str(title or ''), 'saved_at': float(saved_at), 'strokes': int(strokes or 0), 'sha12': sha})
        if measure:
            rec['measure'] = measure
        rec['looks'] = [x for x in rec['looks'] if x.get('source') != 'save']
        if ok and _clean(text):
            rec['looks'].insert(0, {'text': _clean(text), 'at': round(float(saved_at), 3), 'source': 'save'})
        rec['looks'] = _fit(rec['looks'])
    return _update(file, change)


def note_look(sha, text, *, file, source='later', at=None, title=None, measure=None):
    """A look at a saved picture made later, from its file. Only a real look is kept (the caller screens failure strings). True when written."""
    def change(rec):
        rec.setdefault('file', str(file))
        rec.setdefault('sha12', sha)
        if title and not rec.get('title'):
            rec['title'] = str(title)
        if measure and not rec.get('measure'):
            rec['measure'] = measure
        rec['looks'].append({'text': _clean(text), 'at': round(float(at or time.time()), 3), 'source': source})
        rec['looks'] = _fit(rec['looks'])
    return _update(file, change)


def note_view(file, at=None):
    """A KEPT look at this picture was read (paint look answered from the store without making a new look). Existence and time only; nothing of the look is copied."""
    def change(rec):
        rec['views'].append({'at': round(float(at or time.time()), 3)})
        rec['views'] = rec['views'][-CAP_VIEWS:]
    return _update(file, change)


def stored_look(file):
    """The look held at saving if there is one, else the newest later look, else None: {'text', 'at', 'source'}."""
    looks = (load_record(file) or {}).get('looks') or []
    saved = [x for x in looks if x.get('source') == 'save']
    return saved[0] if saved else (looks[-1] if looks else None)


def look_status(file):
    """{'saved': a look held at saving is kept, 'later': a look made after saving is kept, 'viewed': a kept look has been read since}: existence only, never the text."""
    r = load_record(file) or {}
    looks = r.get('looks') or []
    return {'saved': any(x.get('source') == 'save' for x in looks), 'later': any(x.get('source') != 'save' for x in looks), 'viewed': bool(r.get('views'))}


def has_stored_look(file):
    s = look_status(file)
    return s['saved'] or s['later']


# ------------------------------------------------------------------------------------------------------------------------------ the pictures
def _title_from_name(name):
    m = _STAMP.match(name)
    stem = m.group(3) if m else os.path.splitext(name)[0]
    return stem.replace('_', ' ').strip()


def _stamp_from_name(name, fallback):
    m = _STAMP.match(name)
    if m:
        try:
            return time.mktime(time.strptime(m.group(1) + m.group(2), '%Y%m%d%H%M%S'))
        except (ValueError, OverflowError):
            pass
    return fallback


def pictures(limit=None, directory=None):
    """Saved pictures on disk, newest LAST: {'file', 'title', 'saved_at', 'strokes', 'looks': [...], 'measure'}. The folder is the authority for which pictures exist; a record adds what is known about one."""
    out = []
    folder = os.path.join(directory or _DIR, 'paintings')
    try:
        names = sorted(n for n in os.listdir(folder) if n.lower().endswith('.png'))
    except OSError:
        return out
    for n in names:
        full = os.path.join(folder, n)
        r = load_record(full) or {}
        try:
            mtime = os.path.getmtime(full)
        except OSError:
            mtime = 0.0
        out.append({'file': full, 'title': r.get('title') or _title_from_name(n), 'saved_at': r.get('saved_at') or _stamp_from_name(n, mtime), 'strokes': r.get('strokes'),
                    'looks': list(r.get('looks') or []), 'measure': r.get('measure')})
    out.sort(key=lambda p: (p['saved_at'], p['file']))
    return out[-limit:] if limit else out


def _norm(s):
    return re.sub(r'[^a-z0-9]+', '', str(s or '').lower())


def choose(args, directory=None):
    """Which saved picture a request means: nothing or 'saved'/'last'/'newest' -> the newest; a number n -> the n-th newest (1 = newest); other words -> the newest whose title or file name contains them (compared on
    letters and digits only; a full title also matches a picture saved before records existed, whose title is rebuilt from a file name cut at 60 characters). Returns (picture or None, explanation of the choice)."""
    pics = pictures(directory=directory)
    if not pics:
        return None, 'no picture has been saved yet'
    if args is None:
        args = []
    elif not isinstance(args, (list, tuple)):
        args = [args]
    words = [str(a).strip() for a in args if str(a).strip()]
    key = ' '.join(words).lower()
    how = f' (paint look with no arguments looks at the newest; a number counts from the newest: 1 is the newest of {len(pics)})'
    if not key or key in ('saved', 'last', 'newest', 'latest', 'recent'):
        return pics[-1], 'the newest saved picture'
    if re.fullmatch(r'\d{1,3}', key):
        n = int(key)
        if 1 <= n <= len(pics):
            return pics[-n], f'saved picture number {n} counting from the newest'
        return None, f'there is no saved picture number {key}{how}'
    nk = _norm(key)
    for p in reversed(pics):
        nt = _norm(p['title'])
        if nk and (nk in nt or nk in _norm(os.path.basename(p['file'])) or (len(nt) >= 12 and nk.startswith(nt))):
            return p, 'the newest saved picture whose title or file name contains ' + repr(key)
    return None, 'no saved picture matches ' + repr(key) + how
