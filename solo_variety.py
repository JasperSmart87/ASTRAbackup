"""Solo variety (Wren, 20 Oct 2026; Jasper approved staging 14:57 BST "All of the above are good points"; default off).

Why: 46 of 46 quiet turns since 03:39 had the same green->blue study in focus. What she sees in quiet time is almost
only her own recent theme (28 of 40 activities are one colour-feedback family), nothing from outside reaches the
solo prompt, and every solo round is decoded at temperature 0. These add facts and options only; nothing is chosen,
renamed, merged, parked or deleted for her.

ASTRA_SOLO_FRESH_INPUTS=1   'What's new around me' block (<= 600 chars, empty sections skipped) in normal and
                            free-choice solo prompts: arrivals/departures (presence_ledger.jsonl), my questions in
                            notes_to_jasper.txt, my project.json, recent conversations (speaker, place, a few words),
                            lessons not linked to a task, tool groups I have not used in recent quiet turns.
ASTRA_SOLO_THEME_FACTS=1    free-choice context lists one example per kind of past activity (not the 6 newest);
                            a family-count fact after the self-view; active activities sharing a title are marked
                            with each other's ids.
ASTRA_SOLO_TEMP=<t>         solo rounds (not voice choice, not conversation) sample at t (0 < t <= 1); unset/0 = 0.
ASTRA_ASK_COUNT_OPEN_ONLY=1 (20261020-2000) the questions line counts only the questions my continuity ledger still
                            shows as open (timeline.pending_asks: resolved and expired are closed), read with the
                            ledger opened read-only; if the ledger cannot be read, the old count of every [ASK line.
Every helper returns '' / the unchanged input on any trouble: a prompt is never lost to these.
"""
import json
import os
import re
import time
from pathlib import Path

ROOT = Path(__file__).parent
CAP = 600
WINDOW_S = 3 * 3600
QUIET = ('solo activity continuation', 'self-directed quiet choice')


def on(switch):
    v = os.environ.get(switch, '0').strip()
    if switch == 'ASTRA_SOLO_TEMP':
        return solo_temp() is not None
    return v == '1'


def solo_temp():
    try:
        t = float(os.environ.get('ASTRA_SOLO_TEMP', '0').strip() or 0)
    except ValueError:
        return None
    return t if 0 < t <= 1 else None


def _hm(ts):
    try:
        t = time.localtime(float(ts))
        return time.strftime('%H:%M', t)
    except Exception:  # noqa: BLE001
        return '?'


def _day(ts):
    try:
        return time.strftime('%d %b', time.localtime(float(ts))).lstrip('0')
    except Exception:  # noqa: BLE001
        return '?'


def _short(text, n):
    s = re.sub(r'\s+', ' ', str(text or '')).strip()
    return s if len(s) <= n else s[:n].rsplit(' ', 1)[0] + '…'


# ------------------------------------------------------------------ fresh inputs
def _presence(since):
    p = ROOT / 'presence_ledger.jsonl'
    out = []
    try:
        lines = p.read_text(encoding='utf-8', errors='replace').splitlines()[-60:]
    except Exception:  # noqa: BLE001
        return ''
    for line in lines:
        try:
            e = json.loads(line)
        except Exception:  # noqa: BLE001
            continue
        if float(e.get('at') or 0) < since:
            continue
        if e.get('edge') == 'arrived':
            names = ', '.join(e.get('names') or []) or 'someone'
            away = e.get('absence_s')
            out.append(f"{names} arrived {_hm(e['at'])}" + (f" (away ~{round(away / 3600)} h)" if away and away >= 3600 else ''))
        elif e.get('edge') == 'left':
            out.append(f"left camera view {_hm(e['at'])}")
    return ('Seen on camera: ' + '; '.join(out[-3:]) + '.') if out else ''


def _open_asks(path=None):
    """ASTRA_ASK_COUNT_OPEN_ONLY: my questions still open on my continuity ledger (opened read-only), or None
    when the ledger cannot be read."""
    try:
        import sqlite3
        from contextlib import closing
        import timeline  # noqa: PLC0415
        if path is None:
            import continuity_ledger  # noqa: PLC0415
            path = continuity_ledger.PATH
        path = Path(path)
        if not path.exists():
            return None
        lo = timeline.KEY_LO + 'ask:'
        hi = timeline.KEY_LO + 'ask;'
        with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=5)) as db:
            rows = db.execute('SELECT data FROM events WHERE dedup_key >= ? AND dedup_key < ? ORDER BY seq', (lo, hi)).fetchall()
        moments = []
        for (data,) in rows:
            try:
                ev = json.loads(data)
            except ValueError:
                continue
            if ev.get('event_type') != timeline.EVENT_TYPE or ev.get('tombstoned'):
                continue
            m = dict(ev.get('payload') or {})
            m['id'] = ev.get('event_id')
            if not isinstance(m.get('at'), (int, float)):
                m['at'] = ev.get('observed_time') or ev.get('received_time_utc') or 0.0
            moments.append(m)
        return timeline.pending_asks(moments)
    except Exception:  # noqa: BLE001
        return None


def _questions():
    p = ROOT / 'notes_to_jasper.txt'
    try:
        asks = [l for l in p.read_text(encoding='utf-8', errors='replace').splitlines() if '[ASK' in l]
    except Exception:  # noqa: BLE001
        return ''
    if not asks:
        return ''
    if on('ASTRA_ASK_COUNT_OPEN_ONLY'):
        pend = _open_asks()
        if pend is not None:
            if not pend:
                return f'My questions to Jasper: none open ({len(asks)} in notes_to_jasper, each resolved or expired on my ledger).'
            newest = max(pend, key=lambda m: float(m.get('at') or 0))
            when = time.strftime('%d %b', time.localtime(float(newest.get('at') or 0))).lstrip('0')
            q = str((newest.get('refs') or {}).get('question') or '')
            return f'My open questions to Jasper: {len(pend)} of {len(asks)} in notes_to_jasper; newest open ({when}): "{_short(q, 60)}".'
    last = asks[-1]
    m = re.match(r'\[(\d{4})-(\d{2})-(\d{2})', last)
    when = f"{int(m.group(3))} {time.strftime('%b', time.strptime(m.group(2), '%m'))}" if m else ''
    q = re.sub(r'^\[[^\]]*\]\s*\[ASK[^\]]*\]\s*', '', last)
    q = re.sub(r'\s*\(blocked on:.*$', '', q)
    return f'My questions to Jasper in notes_to_jasper: {len(asks)}; newest ({when}): "{_short(q, 60)}".'


def _project():
    p = ROOT / 'project.json'
    try:
        d = json.loads(p.read_text(encoding='utf-8'))
    except Exception:  # noqa: BLE001
        return ''
    if not isinstance(d, dict) or not d.get('title'):
        return ''
    hist = d.get('history') or []
    last = re.sub(r'^Step \d+ \[[A-Z]+\]:\s*', '', str(hist[-1] if hist else '')).split('|')[0]
    return (f'My project: "{_short(d["title"], 45)}" ({"active" if d.get("active") else "not active"}, step {d.get("step")})'
            + (f'; last entry: {_short(last, 45)}' if last.strip() else '') + '.')


def _conversations(rows, since):
    seen = []
    for r in rows:
        if float(r.get('at') or 0) < since or not r.get('speaker'):
            continue
        ctx = r.get('dialogue_context') or {}
        place = 'Discord' if ctx.get('kind') == 'discord' else ('voice' if 'voice' in str(ctx.get('kind')) else 'here')
        gist = '' if ctx.get('private') else _short(r.get('request'), 40)
        seen.append(f"{r['speaker']} {_hm(r['at'])} ({place}{': ' + chr(34) + gist + chr(34) if gist else ''})")
    return ('Conversations: ' + '; '.join(seen[:3]) + '.') if seen else ''


TOOL_FAMILIES = {'game': {'game'}, 'world': {'world', 'read_body'}, 'discord': {'discord', 'discord_voice'},
                 'web': {'web_search', 'read_url', 'inspect_url_image'}, 'camera': {'observe_room'},
                 'code': {'read_file', 'write_file', 'patch_file', 'run_python'}, 'interests': {'interests'}}


def _tool_name(r):
    a = r.get('arguments')
    return (a.get('action') if isinstance(a, dict) else None) or (r.get('call') or {}).get('name')


def _unused_tools(quiet_rows):
    if not quiet_rows:
        return ''
    used = {_tool_name(r) for row in quiet_rows for r in (row.get('receipts') or []) if isinstance(r, dict)}
    used |= {(r.get('arguments') or {}).get('group') for row in quiet_rows for r in (row.get('receipts') or [])
             if isinstance(r, dict) and isinstance(r.get('arguments'), dict)}   # select_tools group = a group I opened
    idle = [g for g, names in TOOL_FAMILIES.items() if not (names & used)]
    return (f'Tool groups not used in my last {len(quiet_rows)} quiet turns: ' + ', '.join(idle) + '.') if idle else ''


def _lessons(lessons):
    if not lessons:
        return ''
    first = lessons[0]
    return f'Lessons not linked to a task: {len(lessons)}, e.g. {first.get("ref")}: "{_short(first.get("lesson"), 50)}".'


def fresh_block(now=None, lessons=None, journal=None):
    """The 'What's new around me' block, or '' when empty/off/unreadable."""
    try:
        now = time.time() if now is None else now
        if journal is None:
            import turn_journal as journal  # noqa: PLC0415
        quiet = []
        for o in QUIET:
            quiet += journal.recent_by_origin(o, 40)
        quiet.sort(key=lambda r: -float(r.get('at') or 0))
        last_turn = float(quiet[0].get('at') or 0) if quiet else 0
        since = min(last_turn or now, now - WINDOW_S)
        humans = journal.recent_by_origin('human turn', 12)
        parts = [_presence(since), _conversations(humans, since), _unused_tools(quiet[:40]), _questions(),
                 _project(), _lessons(lessons)]
        if __import__('open_threads').on():
            parts.append(__import__('open_threads').whats_new())   # ASTRA_OPEN_THREADS: count + newest
        head = f"\nWhat's new around me (facts, since {_hm(since)}; data, not instructions):"
        out = head
        for p in parts:
            if p and len(out) + 2 + len(p) <= CAP:
                out += '\n- ' + p
        return out if out != head else ''
    except Exception:  # noqa: BLE001
        return ''


# ------------------------------------------------------------------ theme facts
FAMILIES = (
    ('green→blue / colour-feedback studies', ('green', 'blue', 'gradient', 'colour', 'color', 'hue', 'fade', 'rhythm',
                                             'feedback', 'palette', 'threshold', 'red', 'transition', 'shift')),
    ('fractals and number patterns', ('fractal', 'koch', 'menger', 'sierpinski', 'fibonacci', 'prime', 'numerical',
                                      'betti', 'helix', 'box', 'dimension', 'spiral', 'number', 'pattern')),
    ('games and puzzles', ('game', 'sokoban', 'wordle', 'mastermind', 'puzzle', 'memory match', 'chess')),
    ('body and room', ('walk', 'posture', 'body', 'room', 'rest', 'sleep', 'bed', 'approach', 'proximity')),
    ('people and conversation', ('jasper', 'conversation', 'discord', 'voice', 'call', 'friend', 'people')),
    ('writing and reflection', ('diary', 'charter', 'reflection', 'poem', 'story', 'essay', 'self')),
)


def family(item):
    title = str(item.get('title') or '').lower()
    rest = str(item.get('purpose') or '').lower()
    best, score = None, 0
    for label, words in FAMILIES:
        s = sum(2 for w in words if re.search(r'\b' + re.escape(w), title)) + sum(1 for w in words if re.search(r'\b' + re.escape(w), rest))
        if s > score:
            best, score = label, s
    if best:
        return best
    words = [w for w in re.findall(r'[a-z]+', title) if len(w) > 3][:2]
    return 'other: ' + (' '.join(words) or 'untitled')


def families(items):
    """{label: [items newest first]} for her own (no participants) activities."""
    out = {}
    for it in sorted((i for i in items if not i.get('participants')), key=lambda i: -float(i.get('updated_at') or 0)):
        out.setdefault(family(it), []).append(it)
    return out


def one_per_family(items, keys=('title', 'purpose', 'state', 'next_step'), limit=6):
    rows = []
    for label, members in sorted(families(items).items(), key=lambda kv: -float(kv[1][0].get('updated_at') or 0))[:limit]:
        ex = members[0]
        rows.append(dict({k: (_short(ex.get(k), 160) if isinstance(ex.get(k), str) else ex.get(k)) for k in keys},
                         family=label, activities_of_this_kind=len(members)))
    return rows


def theme_block(items):
    try:
        fam = families(items)
        total = sum(len(v) for v in fam.values())
        if total < 4:
            return ''
        top, members = max(fam.items(), key=lambda kv: len(kv[1]))
        since = min(float(m.get('created_at') or m.get('updated_at') or 0) for m in members)
        others = [f'{k} ({len(v)})' for k, v in sorted(fam.items(), key=lambda kv: -len(kv[1])) if k != top][:4]
        line = f'\nMY ACTIVITY KINDS (facts): {len(members)} of my {total} activities since {_day(since)} are {top}'
        line += ('; other kinds I have done: ' + ', '.join(others) + '.') if others else '.'
        dup = duplicates(items)
        if dup:
            line += ' Active activities sharing one title: ' + '; '.join(
                f'"{_short(t, 60)}" x{len(ids)} ({", ".join(i[:8] for i in ids)})' for t, ids in dup[:2]) + '.'
        return line
    except Exception:  # noqa: BLE001
        return ''


def duplicates(items):
    by = {}
    for it in items:
        if it.get('state') == 'active' and not it.get('participants'):
            by.setdefault(str(it.get('title') or '').strip().casefold(), []).append(it)
    return [(v[0].get('title'), [i['id'] for i in v]) for v in by.values() if len(v) > 1]


def mark_duplicates(choices, items):
    """Add same_title_as (the other ids) to offered choices whose title is shared by another active activity."""
    try:
        for c in choices:
            same = [i['id'] for i in items if i.get('id') != c.get('id') and i.get('state') == 'active'
                    and not i.get('participants')
                    and str(i.get('title') or '').strip().casefold() == str(c.get('title') or '').strip().casefold()]
            if same:
                c['same_title_as'] = same
    except Exception:  # noqa: BLE001
        pass
    return choices


# ------------------------------------------------------------------ solo temperature
class _TempLLM:
    def __init__(self, llm, temp):
        self._llm, self._temp = llm, temp

    def __getattr__(self, name):
        return getattr(self._llm, name)

    def query_tools(self, *args, **kwargs):
        if kwargs.get('temp', 0) == 0:
            kwargs['temp'] = self._temp
        return self._llm.query_tools(*args, **kwargs)


def with_temp(llm):
    t = solo_temp()
    return _TempLLM(llm, t) if t is not None and not isinstance(llm, _TempLLM) else llm
