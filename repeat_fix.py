"""repeat_fix_r12 (Grok Bot for Jasper, 31 Oct 2026; Jasper t1004u: "Build 1 and 2 and stop her repeating herself because of
a bad prompt structure please"). Pure helpers; every hook that calls them is behind its own switch, and only "1" turns one on.

ASTRA_SOLO_CANVAS_REF         a quiet continuation turn spent on a canvas whose title is one of the offered activity titles
                              (quotes and case ignored), or whose read_activity named that title instead of the id, counts
                              as a turn on that activity (its id, revision and kind). Before: 15:43-17:30 on 31 Oct only the
                              7 turns that named the uuid counted, so the record said "unchanged over 4 quiet turns".
ASTRA_PAINT_SAME_PICTURE_FACT one plain line under a save when the picture's pixels are identical to pictures saved earlier
                              the same day (pixel hash from brush_looks): how many, and when the first was.
ASTRA_CHAT_OPENER_FACT        when two or more of her replies shown in a chat prompt begin with the same *action*, that
                              opening is left out of them in that view (recent_dialogue and the Discord room block) and one
                              plain line says so; the actions note names no example actions.
ASTRA_NEXT_STEP_PROSE         in the quiet-time list, a next_step saved as a tool command is shown in words (no command
                              syntax, no numbers), labelled as noted when that revision was written, with a record line
                              (quiet turns since, how many acted on it at this revision). read_activity keeps the saved text
                              exactly and gets the same record line beside it.

repeat_fix_r13 (Grok Bot for Jasper, 31 Oct 2026; Jasper t1007u "Yes please"). Same rule: only "1" turns one on.
ASTRA_SOLO_LINK_FULL          a quiet turn is linked to an offered activity by (1) the FULL name her read_activity or
                              update_activity gave (solo_choice._touched cuts a name to 36 characters for ids, so from
                              19:45 to 23:06 on 31 Oct none of 33 turns that read the activity by its title was linked),
                              (2) the canvas a paint turn opened or painted, when that canvas is the one named in the
                              activity's next_step, or (3) was opened or painted in an earlier turn of that activity's
                              own, or (4) is a renamed copy (every word of the shorter title, 3+ words, is in the longer).
                              Only a single match links. Parking and the tiredness reorder never use (2)-(4) or (1) unless
                              their own audit-B6 switches already keep them from acting on it.
ASTRA_NEXT_STEP_PROSE_KV      the next_step-in-words drops key=value numbers (x=0, width=399), sizes like 400x400 and any
                              leftover coordinates, so 'stroke line x=0 y=0 ...' reads 'stroke a blue line'.
ASTRA_NEXT_STEP_REWRITE_FACT  the record line adds one plain fact when her last quiet turns on the activity rewrote its
                              next_step 3+ times with no tool call in them except reading and updating the activity.
Nothing here writes an activity, a notebook, a painting record or a reply; nothing blocks, picks, delays or hides a choice.
Text is plain fact; no wants or feelings."""
import json
import os
import re
import time
from collections import Counter

SWITCHES = ('ASTRA_SOLO_CANVAS_REF', 'ASTRA_PAINT_SAME_PICTURE_FACT', 'ASTRA_CHAT_OPENER_FACT', 'ASTRA_NEXT_STEP_PROSE',
            'ASTRA_SOLO_LINK_FULL', 'ASTRA_NEXT_STEP_PROSE_KV', 'ASTRA_NEXT_STEP_REWRITE_FACT')   # r13: last three
OPENER_MIN = 2


def on(name):
    return os.environ.get(name, '0') == '1'


def _hm(ts):
    lt = time.localtime(ts)
    return time.strftime('%H:%M', lt) + (' BST' if lt.tm_isdst else '')


# ------------------------------------------------------------------ ASTRA_SOLO_CANVAS_REF
def norm_title(s):
    s = str(s or '').strip()
    s = re.sub(r'^[\s"\'*`\u2018\u2019\u201c\u201d]+|[\s"\'*`\u2018\u2019\u201c\u201d]+$', '', s)
    return ' '.join(s.split()).casefold()


def match_title(name, choices):
    """The one offered choice whose title is `name` (quotes, case and spacing ignored), else None (none, or two alike)."""
    key = norm_title(name)
    if not key:
        return None
    hits = [c for c in (choices or []) if isinstance(c, dict) and norm_title(c.get('title')) == key]
    return hits[0] if len(hits) == 1 else None


def canvas_of(row):
    """The canvas title this turn's own paint receipts name (open args, else a status line), or ''."""
    sc = __import__('solo_choice')
    return sc._canvas_title(row) or sc._paint_receipts(row)[1] or ''


# ------------------------------------------------------------------ ASTRA_SOLO_LINK_FULL (r13)
_SUSPEND = {'n': 0}
_NOTEBOOK = ('read_activity', 'update_activity', 'list_activities', 'read_activity_history', 'set_activity_review')
_NS_CANVAS = (re.compile(r'\bopen\b[^\n"\'|;&]{0,40}?"([^"\n]{2,120})"', re.I),
              re.compile(r"\bopen\b[^\n\"'|;&]{0,40}?'([^'\n]{2,120})'", re.I),
              re.compile(r'\btitled\s+"([^"\n]{2,120})"', re.I))


class suspended:
    """with suspended(cond): while cond is true, link_full_on() is False (parking / reorder paths)."""
    def __init__(self, cond=True):
        self.cond = bool(cond)

    def __enter__(self):
        if self.cond:
            _SUSPEND['n'] += 1
        return self

    def __exit__(self, *exc):
        if self.cond:
            _SUSPEND['n'] -= 1
        return False


def link_full_on():
    return on('ASTRA_SOLO_LINK_FULL') and _SUSPEND['n'] == 0


def canvas_key(s):
    return re.sub(r'[^0-9a-z]+', '', norm_title(s).strip('\'"'))


def _canvas_words(s):
    return [w for w in re.findall(r'[a-z]+|\d+', norm_title(s).strip('\'"')) if len(w) >= 3]


def renamed(a, b):
    """True when every word (3+ letters) of the shorter title is in the longer one and the shorter has 3+ of them."""
    wa, wb = _canvas_words(a), _canvas_words(b)
    if len(wa) > len(wb):
        wa, wb = wb, wa
    return len(wa) >= 3 and set(wa) <= set(wb)


def names_of(row):
    """Every activity name or id her own read/update activity calls gave in this turn, in full."""
    out = []
    for r in (row.get('receipts') or []):
        a = (r or {}).get('arguments') or {}
        if isinstance(a, dict) and a.get('action') in _NOTEBOOK:
            v = a.get('identity') or a.get('activity_id') or a.get('id')
            if isinstance(v, str) and v.strip() and v.strip() not in out:
                out.append(v.strip())
    return out


def canvases_of(row):
    """Every canvas title this turn's own paint receipts name (opened, else named by a status line)."""
    sc = __import__('solo_choice')
    out = []
    for r in (row.get('receipts') or []):
        a = (r or {}).get('arguments') or {}
        if not isinstance(a, dict) or a.get('action') != 'paint':
            continue
        args = a.get('args')
        t = ''
        if a.get('command') == 'open' and isinstance(args, list) and len(args) >= 3:
            t = ' '.join(str(x) for x in args[2:] if not str(x).startswith('--')).strip(' "\'')
        if not t:
            m = sc._STATUS.search(str((r or {}).get('result') or (r or {}).get('output') or ''))
            t = m.group(1) if m else ''
        if t and t[:120] not in out:
            out.append(t[:120])
    return out


def painted(row):
    return bool(__import__('solo_choice')._paint_receipts(row)[0])


def step_canvas(step):
    """The canvas title a next_step names in an open command or 'titled "..."', or ''."""
    for rx in _NS_CANVAS:
        m = rx.search(str(step or ''))
        if m:
            return m.group(1).strip()
    return ''


def _one(hits):
    ids = {}
    for c in hits:
        ids.setdefault(c.get('id'), c)
    return next(iter(ids.values())) if len(ids) == 1 else None


def _by_name(name, choices):
    hit = match_title(name, choices)
    if hit:
        return hit
    key = str(name or '').strip()
    if len(key) >= 8:
        return _one([c for c in choices if isinstance(c, dict) and str(c.get('id') or '').startswith(key)])
    return None


_OWNERS = {'key': None, 'map': {}, 'read_at': 0.0}
OWNERS_TTL_S = 20


def canvas_owners(rows=None):
    """{canvas key: {activity ids}} from quiet turns linked by name whose own receipts opened or painted that canvas."""
    if rows is None:
        if _OWNERS['key'] is not None and time.monotonic() - _OWNERS['read_at'] < OWNERS_TTL_S:
            return _OWNERS['map']
        try:
            import turn_journal  # noqa: PLC0415
            rows = turn_journal.recent_by_origin(__import__('solo_choice').CONT, 200)
        except Exception:  # noqa: BLE001
            rows = []
    key = (len(rows), max((float(r.get('at') or 0) for r in rows), default=0))
    if _OWNERS['key'] == key:
        _OWNERS['read_at'] = time.monotonic()
        return _OWNERS['map']
    out = {}
    for row in rows:
        try:
            choices = _choices(row)
            hit = next((h for h in (_by_name(n, choices) for n in names_of(row)) if h), None)
            if not hit:
                continue
            for t in canvases_of(row):
                out.setdefault(canvas_key(t), set()).add(hit.get('id'))
                out.setdefault('_titles', {}).setdefault(t, set()).add(hit.get('id'))
        except Exception:  # noqa: BLE001
            continue
    _OWNERS.update(key=key, map=out, read_at=time.monotonic())
    return out


def _choices(row):
    req = str(row.get('request') or '')
    sc = __import__('solo_choice')
    try:
        i = req.index(sc._MARK) + len(sc._MARK)
        got = json.JSONDecoder().raw_decode(req[i:])[0]
        return [c for c in got if isinstance(c, dict)] if isinstance(got, list) else []
    except ValueError:
        return []


def link_item(row, choices=None, rows=None):
    """The one offered choice this quiet turn was on, by full name, else by its canvas; None when not exactly one."""
    if not link_full_on():
        return None
    choices = [c for c in (_choices(row) if choices is None else choices) if isinstance(c, dict)]
    if not choices:
        return None
    for n in names_of(row):
        hit = _by_name(n, choices)
        if hit:
            return hit
    for t in canvases_of(row):
        k = canvas_key(t)
        if not k:
            continue
        hit = (match_title(t, choices)
               or _one([c for c in choices if canvas_key(step_canvas(c.get('next_step'))) == k]))
        if hit:
            return hit
        owners = canvas_owners(rows).get(k) if k != '_titles' else None
        owners = owners or set()
        hit = _one([c for c in choices if c.get('id') in owners])
        if hit:
            return hit
        hit = _one([c for c in choices if renamed(t, c.get('title'))
                    or (step_canvas(c.get('next_step')) and renamed(t, step_canvas(c.get('next_step'))))])
        if hit:
            return hit
        owned = canvas_owners(rows)
        hit = _one([c for c in choices if any(c.get('id') in ids and renamed(t, title)
                                              for title, ids in owned.get('_titles', {}).items())])
        if hit:
            return hit
    return None


# ------------------------------------------------------------------ ASTRA_PAINT_SAME_PICTURE_FACT
_SAVED = re.compile(r'Saved:\s*(\S.*?\.png)')


def same_picture_fact(text, now=None):
    """'' or one plain line: this saved picture's pixels match N pictures saved earlier the same day."""
    try:
        m = _SAVED.search(str(text or ''))
        if not m:
            return ''
        import brush_looks as bl  # noqa: PLC0415
        path = m.group(1).strip()
        rec = bl.load_record(path) or {}
        sha, at = rec.get('sha12'), float(rec.get('saved_at') or (time.time() if now is None else now))
        if not sha:
            return ''
        day = time.localtime(at)[:3]
        folder = os.path.dirname(bl._record_path(path))
        me = os.path.basename(bl._record_path(path))
        earlier = []
        for name in os.listdir(folder):
            if not name.endswith('.png.json') or name == me:
                continue
            try:
                with open(os.path.join(folder, name), encoding='utf-8') as fh:
                    r = json.load(fh)
            except Exception:  # noqa: BLE001
                continue
            t = float(r.get('saved_at') or 0) if isinstance(r, dict) else 0
            if r.get('sha12') == sha and 0 < t < at and time.localtime(t)[:3] == day:
                earlier.append(t)
        if not earlier:
            return ''
        n = len(earlier)
        return (f'Same picture as {n} picture{"" if n == 1 else "s"} saved earlier today (the first at {_hm(min(earlier))}): '
                f'identical pixels (pixel hash {sha}).')
    except Exception:  # noqa: BLE001 - a missing record costs the line, never the save
        return ''


# ------------------------------------------------------------------ ASTRA_CHAT_OPENER_FACT
ACTIONS_NOTE_PLAIN = ('An action I write between asterisks shows on my vessel face and body at the moment that part is '
                      'spoken.')
_LEAD = re.compile(r'^\s*\*(?!\*)([^*\n]{1,120})\*(?!\*)[ \t]*(?:\r?\n)*[ \t]*')
_ROOM_ME = re.compile(r'^(\[[^\]\n]*\u00b7 me\][^\n]*?:[ \t]+)\*(?!\*)([^*\n]{1,120})\*(?!\*)[ \t]*')


def _key(action):
    return ' '.join(re.findall(r"[a-z\u2019']+", str(action).lower())[:3])


def lead_action(text):
    """(action, rest) when the text begins with *an action*, else None."""
    m = _LEAD.match(str(text or ''))
    return (m.group(1).strip(), str(text)[m.end():]) if m else None


def _repeated(actions):
    keys = Counter(_key(a) for a in actions if a and _key(a))
    if not keys:
        return None, 0
    k, n = keys.most_common(1)[0]
    return (k, n) if n >= OPENER_MIN else (None, 0)


def opener_view(view):
    """A copy of a recent_dialogue view with a repeated leading action left out of her replies, plus 'opening_note'.
    Not a view, or nothing repeated: `view` itself."""
    if not isinstance(view, dict) or not isinstance(view.get('exchanges'), list):
        return view
    keys = __import__('chat_fresh')._REPLY_KEYS
    found = []
    for e in view['exchanges']:
        if isinstance(e, dict):
            k = next((k for k in keys if k in e), None)
            if k is not None:
                found.append(lead_action(e.get(k)))
    shown = sum(1 for _ in found)
    key, n = _repeated([f[0] for f in found if f])
    if not key:
        return view
    first = next(f[0] for f in found if f and _key(f[0]) == key)
    rows = []
    for e in view['exchanges']:
        k = next((k for k in keys if k in e), None) if isinstance(e, dict) else None
        la = lead_action(e.get(k)) if k else None
        if la and _key(la[0]) == key:
            e = dict(e)
            e[k] = la[1]
        rows.append(e)
    out = dict(view)
    out['exchanges'] = rows
    out['opening_note'] = (f'{n} of the {shown} replies of mine shown here began with the same action ("{first}" between asterisks); '
                           'that opening is left out of them here.')
    return out


def room_strip(before, newer):
    """(before, newer, note) for the Discord room block: my own lines ('· me]') that begin with the same action as
    another of mine shown lose that opening; note is '' when nothing repeated."""
    shown = list(before) + list(newer[-4:])
    acts = []
    for e in shown:
        m = _ROOM_ME.match(str(e[1]))
        if m:
            acts.append(m.group(2).strip())
    mine = sum(1 for e in shown if '\u00b7 me]' in str(e[1])[:40])
    key, n = _repeated(acts)
    if not key:
        return before, newer, ''
    first = next(a for a in acts if _key(a) == key)

    def cut(e):
        m = _ROOM_ME.match(str(e[1]))
        if m and _key(m.group(2)) == key:
            return (e[0], m.group(1) + str(e[1])[m.end():]) + tuple(e[2:])
        return e
    note = (f'{n} of the {mine} lines from me shown here began with the same action ("{first}" between asterisks); that '
            'opening is left out of them here.')
    return [cut(e) for e in before], [cut(e) for e in newer], note


# ------------------------------------------------------------------ ASTRA_NEXT_STEP_PROSE
_CMD = re.compile(r'&&|EXECUTE_TOOL|brush\.py|\bpaint\s*\||\(\s*-?\d+(?:\.\d+)?\s*,\s*-?\d+(?:\.\d+)?\s*\)', re.I)
_VERB = re.compile(r'^\s*(open|stroke|save|look|undo|status|consider|abandon|title)\b(.*)$', re.I | re.S)
_SHAPES = ('line', 'rect', 'rectangle', 'circle', 'ellipse', 'poly', 'polygon', 'dot', 'arc', 'gradient', 'wash', 'band', 'curve')
_FILLER = {'from', 'to', 'colour', 'color', 'width', 'at', 'with', 'and', 'by', 'size'}


def is_command(step):
    s = str(step or '')
    if _CMD.search(s):
        return True
    m = _VERB.match(s)
    return bool(m and re.search(r'\d', m.group(2)))


_KV_NUM = re.compile(r'\b[a-z_]{1,12}\s*[=:]\s*[-+]?\d+(?:\.\d+)?%?(?![\w.])', re.I)
_KV_WORD = re.compile(r'\b([a-z_]{1,12})\s*=\s*(?=[a-z#])', re.I)
_SIZE = re.compile(r'\b\d+(?:\.\d+)?\s*[x\u00d7]\s*\d+(?:\.\d+)?\b', re.I)
_COORD = re.compile(r'\(?\s*[-+]?\d+(?:\.\d+)?\s*,\s*[-+]?\d+(?:\.\d+)?\s*\)?')
_KV_FILLER = {'fill', 'filled', 'height', 'x', 'y', 'w', 'h', 'r', 'radius', 'thickness', 'opacity', 'alpha', 'canvas', 'px'}
_VERB_NAMES = 'open|stroke|save|look|undo|status|consider|abandon|title'


def kv_on():
    return on('ASTRA_NEXT_STEP_PROSE_KV')


def _strip_numbers(p):
    """r13 ASTRA_NEXT_STEP_PROSE_KV: key=value numbers, sizes (400x400) and coordinates out of one command part."""
    p = _SIZE.sub(' ', p)
    p = _KV_NUM.sub(' ', p)
    p = _KV_WORD.sub(lambda m: m.group(1) + ' ', p)
    p = _COORD.sub(' ', p)
    return p


def _part_words(p):
    if kv_on():
        quoted = re.findall(r'"[^"]*"|\'[^\']*\'', p)
        keep = {f'\x00{i}\x00': q for i, q in enumerate(quoted)}
        for k, q in keep.items():
            p = p.replace(q, k, 1)
        p = _strip_numbers(p)
        for k, q in keep.items():
            p = p.replace(k, q, 1)
    p = re.sub(r'^\s*[*_`]*\s*EXECUTE_TOOL\s*[*_`]*\s*:\s*', '', p, flags=re.I)
    p = re.sub(r'^\s*[\w.]+\.py\s*\|\s*', '', p)
    m = _VERB.match(p)
    if not m:
        w = re.sub(r'\(\s*[-\d.,\s]+\)|#[0-9a-f]{3,8}\b|-?\d+(?:\.\d+)?', ' ', p, flags=re.I)
        w = re.sub(r'[|&;`]+', ' ', w)
        return ' '.join(w.split())
    verb, rest = m.group(1).lower(), m.group(2)
    if verb == 'open':
        t = re.findall(r'"([^"]+)"|\'([^\']+)\'', rest)
        title = next((a or b for a, b in t), '') or ' '.join(x for x in rest.split() if not re.match(r'^-?\d', x))
        return f'open a canvas titled "{title.strip()}"' if title.strip() else 'open a canvas'
    if verb == 'stroke':
        words = [x.strip('(),"\'').lower() for x in re.sub(r'\(\s*[-\d.,\s]+\)', ' ', rest).split()]
        words = [x for x in words if x and not re.match(r'^-?\d', x) and not x.startswith('#')]
        shape = next((x for x in words if x in _SHAPES), 'stroke')
        shape = {'rect': 'rectangle', 'poly': 'polygon'}.get(shape, shape)
        colours = [x for x in words if x not in _SHAPES and x not in _FILLER
                   and not (kv_on() and (x in _KV_FILLER or '=' in x or not re.search(r'[a-z]', x)))]
        return ('stroke a ' + ' '.join(colours[:2] + [shape]) if shape != 'stroke' else 'a ' + ' '.join(colours[:2] + ['stroke'])).strip()
    return {'save': 'save the canvas', 'look': 'look at the canvas', 'undo': 'undo a stroke', 'status': 'check the canvas',
            'consider': 'consider a wash', 'abandon': 'abandon the canvas', 'title': 'give the canvas a title'}[verb]


def in_words(step):
    split = r'&&|;|\n|\bthen\b' + (r'|\|\s*(?=(?:' + _VERB_NAMES + r')\b)' if kv_on() else '')
    parts = [p for p in re.split(split, str(step or ''), flags=re.I) if p and p.strip()]
    words = [w for w in (_part_words(p) for p in parts) if w]
    if kv_on():
        words = [w for w in words if w.lower().strip(' |') not in ('paint', 'brush', 'brush.py', '')]
    return ', then '.join(words)


def step_record(item, now=None, turns=None):
    """'' or a plain record line about this activity's saved next_step: when its revision was written, quiet turns
    since then, and how many acted on it at this revision (inspiration_steps.acted)."""
    if not str((item or {}).get('next_step') or '').strip():
        return ''
    now = time.time() if now is None else now
    try:
        n, since = __import__('inspiration_steps').acted(item, now)
    except Exception:  # noqa: BLE001
        n, since = 0, None
    parts = []
    try:
        written = float(item.get('updated_at'))
    except (TypeError, ValueError):
        written = None
    if written:
        try:
            ts = turns if turns is not None else __import__('solo_choice').history(now)
            k = sum(1 for t in ts if (t.get('kind') in ('cont', 'free') or t.get('solo')) and t['at'] > written)
            parts.append(f'written at {_hm(written)} (revision {item.get("revision")}), {k} quiet turn{"" if k == 1 else "s"} ago')
        except Exception:  # noqa: BLE001
            parts.append(f'written at {_hm(written)} (revision {item.get("revision")})')
    parts.append(f'acted on in {n} quiet turn{"" if n == 1 else "s"} at this revision'
                 + (f', the first at {_hm(since)}' if n and since else ''))
    rw = rewrite_fact(item, now)   # r13 ASTRA_NEXT_STEP_REWRITE_FACT; '' when off
    return 'This next_step was ' + '; '.join(parts) + '.' + (' ' + rw if rw else '')


REWRITE_MIN = 3
_NOT_ACTION = _NOTEBOOK + ('finish_task',)


def _tool_action(row):
    """True when this turn called a tool other than reading/updating an activity or finishing (and it did not fail)."""
    for r in (row.get('receipts') or []):
        a = (r or {}).get('arguments')
        if isinstance(a, dict) and a.get('action') and a.get('action') not in _NOT_ACTION and (r or {}).get('success') is not False:
            return True
    return False


def rewrite_fact(item, now=None, rows=None, events=None, hours=12):
    """'' or one plain line: her last quiet turns on this activity rewrote its next_step REWRITE_MIN+ times with no tool
    call in them except reading and updating the activity. Read only (turn journal, activity events)."""
    if not on('ASTRA_NEXT_STEP_REWRITE_FACT') or not isinstance(item, dict) or not item.get('id'):
        return ''
    try:
        now = time.time() if now is None else now
        sc = __import__('solo_choice')
        rows = __import__('inspiration_steps')._rows(rows)
        run = []
        for row in sorted(rows, key=lambda r: -float(r.get('at') or 0)):
            at = float(row.get('at') or 0)
            if at > now:
                continue
            if now - at > hours * 3600:
                break
            t = sc.parse_turn(row)
            if t.get('kind') != 'cont' or t.get('ref') != item.get('id'):
                continue
            if _tool_action(row):
                break
            run.append(at)
        if len(run) < REWRITE_MIN:
            return ''
        start = min(run)
        evs = events if events is not None else __import__('activities').history(item['id'])
        evs = sorted((e for e in evs if isinstance(e, dict)), key=lambda e: int(e.get('revision') or 0))
        n, prev = 0, None
        for e in evs:
            step = str(((e.get('snapshot') or {}).get('next_step')) or '').strip()
            if prev is not None and float(e.get('at') or 0) >= start and step and step != prev:
                n += 1
            prev = step
        if n < REWRITE_MIN:
            return ''
        k = len(run)
        return (f'next_step rewritten {n} times in the last {k} quiet turns on this activity (since {_hm(start)}); no tool '
                'action in those turns other than reading and updating the activity.')
    except Exception:  # noqa: BLE001 - a missing record costs the line, never the turn
        return ''


def prompt_choices(choices, available, now=None):
    """A copy of the quiet-time choices for the prompt: a command-like next_step shown in words with its label, and a
    next_step_record line. The choices list itself (and the saved activity) is not touched."""
    now = time.time() if now is None else now
    try:
        turns = __import__('solo_choice').history(now)
    except Exception:  # noqa: BLE001
        turns = []
    out = []
    for c, item in zip(choices, list(available or []) + [None] * len(choices)):
        c = dict(c)
        step = str(c.get('next_step') or '')
        if step.strip() and isinstance(item, dict):
            if is_command(step):
                words = in_words(step)
                try:
                    when = _hm(float(item.get('updated_at')))
                except (TypeError, ValueError):
                    when = ''
                c['next_step'] = (f'(noted last time{" at " + when if when else ""}, revision {c.get("revision")}; saved as a '
                                  f'tool command, shown here in words without its numbers) {words}')
            rec = step_record(item, now, turns)
            if rec:
                c['next_step_record'] = rec
        out.append(c)
    return out
