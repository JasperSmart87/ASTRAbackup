"""ASTRA_SOLO_SELF_VIEW (Wren, 20 Oct 2026; default 0 = off, the prompt is exactly as before): a short view of my own
recent solo activity, read from my own records, added to a quiet-time prompt only when something in it is notable.

Why (night of 19-20 Oct): 27 of 27 quiet turns from 05:16 to 07:54 (and every one back to 03:39) were on one gradient test
under six canvas titles, every turn used all 8 action rounds and was ended in the wrap-up round, 12 paint steps failed
(an `open` size written "800px", `clear` inside `stroke`, a gradient with named colour keys), and none of that was in front
of her: each prompt showed one activity and its next_step. This block is facts only -- counts, titles, times and the
tools' own error text -- with no advice, no limit and no block. Whether she goes on or moves on stays her own choice.

Reads only: the turn journal (her quiet turns and their tool receipts) and project.json. Writes nothing.
  ASTRA_SOLO_SELF_VIEW=1          on
  ASTRA_SOLO_SELF_VIEW_HOURS      look-back, default 6 (1..48)
  ASTRA_SOLO_SELF_VIEW_TURNS      most quiet turns looked at, default 30 (4..100)
  ASTRA_SOLO_SELF_VIEW_CHARS      cap on the block, default 1000 (300..2000)
Shown only when the same activity is in >= 4 of those turns, or >= 3 tool steps failed in them."""
import datetime
import json
import os
import re
import time
from difflib import SequenceMatcher

QUIET = ('solo activity continuation', 'self-directed quiet choice')
MAX_ROUNDS = 8          # daily_agenda.step: memory_agent.run(..., max_rounds=8) for a solo turn
SAME_MIN = 4
FAILED_MIN = 3
_STOP = {'the', 'a', 'an', 'of', 'to', 'and', 'for', 'with', 'from', 'in', 'on', 'my', 'test', 'tests', 'testing', 'v'}


def on():
    return os.environ.get('ASTRA_SOLO_SELF_VIEW', '0').strip() == '1'


def _int(name, default, lo, hi):
    try:
        return max(lo, min(hi, int(os.environ.get(name, str(default)))))
    except ValueError:
        return default


def _clock(t, now):
    d = datetime.datetime.fromtimestamp(t)
    return d.strftime('%H:%M') if d.date() == datetime.datetime.fromtimestamp(now).date() else d.strftime('%d %b %H:%M')


def _short(text, n):
    text = re.sub(r'\s+', ' ', str(text or '')).strip()
    return text if len(text) <= n else text[:n - 1].rstrip() + '…'


def _stem(word):
    for end in ('ings', 'ing', 'es', 's'):
        if len(word) > len(end) + 3 and word.endswith(end):
            return word[:-len(end)]
    return word


def words(title):
    """Content words of a title, versions and numbers dropped: 'Gradient_Threshold_Test_v4' -> {'gradient', 'threshold'}."""
    t = re.sub(r'([a-z])([A-Z])', r'\1 \2', str(title or ''))
    t = re.sub(r'[_\-→>/]+', ' ', t).lower()
    t = re.sub(r'\bv\d+\b|\d+', ' ', t)
    return {_stem(w) for w in re.findall(r'[a-z]{2,}', t) if w not in _STOP}


def similar(a, b):
    """Two titles name the same activity: most of the shorter one's words are in the longer one, or the strings are close."""
    wa, wb = words(a), words(b)
    if wa and wb and len(wa & wb) / min(len(wa), len(wb)) >= 0.6:
        return True
    return SequenceMatcher(None, ' '.join(sorted(wa)), ' '.join(sorted(wb))).ratio() >= 0.8


def _args(receipt):
    a = receipt.get('tool_arguments')
    if isinstance(a, dict) and a:
        return a
    call = receipt.get('call') if isinstance(receipt.get('call'), dict) else {}
    raw = call.get('arguments')
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return {'raw': raw}
    if isinstance(raw, dict):
        return raw
    a = receipt.get('arguments')
    return a if isinstance(a, dict) else {}


def _tool(receipt):
    call = receipt.get('call') if isinstance(receipt.get('call'), dict) else {}
    return call.get('name') or (receipt.get('arguments') or {}).get('action') or 'tool'


def _text(receipt):
    r = receipt.get('result')
    return r.get('text', '') if isinstance(r, dict) else (r if isinstance(r, str) else '')


def _titles(receipt):
    """Canvas or activity titles a receipt names (its call or its result)."""
    out = []
    a = _args(receipt)
    tool = _tool(receipt)
    if tool == 'paint' and a.get('command') == 'open':
        args = a.get('args')
        args = args if isinstance(args, list) else [args] if args else []
        rest = ' '.join(str(x) for x in args)
        m = re.search(r"title=([^,]+)", rest)
        rest = m.group(1) if m else re.sub(r'^[\s\d,x]+(?:px)?\s*', '', re.sub(r'\b\w+=\S+', '', rest)).strip()
        if rest:
            out.append(rest)
    text = _text(receipt)
    for pat in (r"Canvas '([^']+)' is open", r"titled '([^']+)'", r'paintings\\\d{8}_\d{6}_([^\\\n]+?)\.png'):
        out += re.findall(pat, text)
    r = receipt.get('result')
    if isinstance(r, dict) and tool in ('read_activity', 'update_activity', 'create_activity', 'set_activity_review') and r.get('title'):
        out.append(r['title'])
    return [t.replace('_', ' ').strip() for t in out if t and t.strip()]


def _ran_out(turn):
    for r in turn.get('receipts') or []:
        if not isinstance(r, dict):
            continue
        if isinstance(r.get('result'), dict) and r['result'].get('wrapup_round'):
            return True
        if ((r.get('planning_strategy') or {}).get('round_index') or 0) > MAX_ROUNDS:
            return True
    return False


def _project(path=None):
    """The open project.json item and its last error line, if its last history entry failed."""
    try:
        if path is None:
            path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'project.json')
        with open(path, encoding='utf-8') as fh:
            p = json.load(fh)
        if not p.get('active'):
            return None
        hist = p.get('history') or []
        last = str(hist[-1]) if hist else ''
        if not re.search(r'ERROR|FAILED|Traceback', last):
            return None
        err = re.search(r'(\w+(?:Error|Exception): [^\n\\"]{3,140})', last)
        return {'title': p.get('title') or '', 'step': p.get('step'), 'error': err.group(1) if err else _short(last, 120),
                'at': os.path.getmtime(path)}
    except Exception:  # noqa: BLE001 - no project, no line
        return None


def facts(turns, now=None):
    """The numbers behind the block, from quiet turns given newest first (turn_journal rows)."""
    now = time.time() if now is None else now
    hours = _int('ASTRA_SOLO_SELF_VIEW_HOURS', 6, 1, 48)
    limit = _int('ASTRA_SOLO_SELF_VIEW_TURNS', 30, 4, 100)
    quiet = [t for t in turns if isinstance(t, dict) and t.get('origin') in QUIET and t.get('completed', True)
             and now - float(t.get('at') or 0) <= hours * 3600 and float(t.get('at') or 0) < now][:limit]
    quiet = sorted(quiet, key=lambda t: float(t.get('at') or 0))           # oldest first from here on
    groups = []                                                            # [{'titles': Counter-like dict, 'turns': set}]
    turn_titles = []
    for i, t in enumerate(quiet):
        names = [n for r in t.get('receipts') or [] if isinstance(r, dict) for n in _titles(r)]
        turn_titles.append(names)
        for n in names:
            g = next((g for g in groups if any(similar(n, k) for k in g['titles'])), None)
            if g is None:
                g = {'titles': {}, 'turns': set()}
                groups.append(g)
            g['titles'][n] = g['titles'].get(n, 0) + 1
            g['turns'].add(i)
    # one activity seen under titles that only meet through a third (v1 ~ v2 ~ threshold): merge groups that share a title's words
    merged = True
    while merged:
        merged = False
        for a in groups:
            for b in groups:
                if a is not b and any(similar(x, y) for x in a['titles'] for y in b['titles']):
                    for k, v in b['titles'].items():
                        a['titles'][k] = a['titles'].get(k, 0) + v
                    a['turns'] |= b['turns']
                    groups.remove(b)
                    merged = True
                    break
            if merged:
                break
    top = max(groups, key=lambda g: len(g['turns']), default=None)
    saved, opened, current, notebook_saves = [], [], None, 0
    fails = {}
    nfail, fail_turns = 0, set()
    for i, t in enumerate(quiet):
        at = float(t.get('at') or 0)
        for r in t.get('receipts') or []:
            if not isinstance(r, dict):
                continue
            tool, a, text = _tool(r), _args(r), _text(r)
            if r.get('success') is False:
                nfail += 1
                fail_turns.add(i)
                cmd = a.get('command') or a.get('action') or ''
                err = str(r.get('error') or '').split('\n', 1)[0].strip()
                key = (tool, cmd, err[:90])
                g = fails.setdefault(key, {'n': 0, 'call': '', 'err': err, 'tool': tool, 'cmd': cmd})
                g['n'] += 1
                if not g['call']:
                    args = a.get('args')
                    g['call'] = ' '.join(str(x) for x in args) if isinstance(args, list) else str(args or a.get('raw') or '')
                continue
            if tool == 'paint':
                m = re.search(r'Saved: .*?paintings\\\d{8}_\d{6}_([^\\\n]+?)\.png\n(\d+) stroke', text)
                if m:
                    saved.append((at, m.group(1).replace('_', ' '), int(m.group(2))))
                    current = None
                m = re.search(r"Canvas open: \S+, \w+, titled '([^']+)'", text)
                if m:
                    current = (m.group(1).replace('_', ' '), at)
                    opened.append(current[0])
                m = re.search(r"Canvas '([^']+)' is open", text)
                if m and (current is None or current[0] != m.group(1).replace('_', ' ')):
                    current = (m.group(1).replace('_', ' '), at)
                if 'No canvas is open' in text or 'has no open canvas' in text:
                    current = None
            elif tool in ('update_activity', 'set_activity_review'):
                notebook_saves += 1
    return {'turns': len(quiet), 'first_at': float(quiet[0]['at']) if quiet else None,
            'same': ({'turns': len(top['turns']), 'titles': sorted(top['titles'], key=lambda k: -top['titles'][k])} if top else None),
            'saved': saved, 'opened': opened, 'open_now': current, 'notebook_saves': notebook_saves,
            'ran_out': sum(1 for t in quiet if _ran_out(t)),
            'failed': nfail, 'failed_turns': len(fail_turns),
            'fail_groups': sorted(fails.values(), key=lambda g: -g['n'])}


def block(turns, now=None, project_path=None):
    """The prompt block, or '' when nothing is notable (or there are no quiet turns)."""
    now = time.time() if now is None else now
    f = facts(turns, now)
    n = f['turns']
    same = f['same']['turns'] if f['same'] else 0
    if not n or (same < SAME_MIN and f['failed'] < FAILED_MIN):
        return ''
    since = _clock(f['first_at'], now)
    lines = [f'MY RECENT SOLO ACTIVITY (from my own records: my last {n} quiet turns, since {since}; facts only):']
    if f['same'] and same >= 2:
        t = f['same']['titles']
        names = ', '.join(f'"{_short(x, 34)}"' for x in t[:2]) + (f' and {len(t) - 2} similar title(s)' if len(t) > 2 else '')
        lines.append(f'- Same activity in {same} of {n} turns: {names}.')
    s = f['saved']
    saved = (f'{len(s)} painting(s) saved' + (f', newest "{_short(s[-1][1], 34)}" at {_clock(s[-1][0], now)}' if s else '')
             + (f'; {f["notebook_saves"]} activity notebook save(s)' if f['notebook_saves'] else '; no activity notebook saves'))
    if f['open_now']:
        saved += f'; open, not saved: "{_short(f["open_now"][0], 34)}" (since {_clock(f["open_now"][1], now)})'
    lines.append(f'- Finished or saved: {saved}.')
    if f['ran_out']:
        lines.append(f'- Rounds: {f["ran_out"]} of {n} turns reached the {MAX_ROUNDS}-action-round limit before my own stop.')
    if f['failed']:
        parts = []
        for g in f['fail_groups'][:2]:
            call = ' '.join(x for x in (g['tool'], g['cmd'] if g['cmd'] != g['tool'] else '', g['call']) if x)
            parts.append(f'{g["n"]}x `{_short(call, 30)}`: "{_short(g["err"].replace("That stroke did not parse: ", ""), 104)}"')
        lines.append(f'- Failed tool steps: {f["failed"]} in {f["failed_turns"]} turn(s); most often ' + '; '.join(parts) + '.')
    p = _project(project_path)
    if p:
        lines.append(f'- Open project (project.json, step {p["step"]}): "{_short(p["title"], 48)}"; last result {_clock(p["at"], now)}: {_short(p["error"], 64)}.')
    cap = _int('ASTRA_SOLO_SELF_VIEW_CHARS', 1000, 300, 2000)
    out = ''
    for line in lines:
        if len(out) + len(line) + 1 > cap:
            line = _short(line, max(0, cap - len(out) - 1))
            if len(line) >= 20:
                out += '\n' + line
            break
        out += '\n' + line
    return out


def for_prompt(now=None):
    """Read my quiet turns from the journal and return the block ('' when off, nothing notable, or unreadable)."""
    if not on():
        return ''
    import turn_journal
    limit = _int('ASTRA_SOLO_SELF_VIEW_TURNS', 30, 4, 100)
    rows = []
    for origin in QUIET:
        rows += turn_journal.recent_by_origin(origin, limit)
    rows.sort(key=lambda r: -float(r.get('at') or 0))
    return block(rows, now)
