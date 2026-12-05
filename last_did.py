"""last_did.py -- when she last did each thing, from records that already exist (Wren, 23 Oct 2026; bundle B1 P2;
staged for Jasper). ASTRA_LAST_DID_READER (default 1; 0 = each place reads impulse.json last_done as before).

Before: her_choice.look_urges, impulse.block and the voice invite read only impulse.json 'last_done', which is set
when an urge-led easel sitting (or game) ends. At 08:08 on 23 Oct look_urges said painting was last done "18 h ago"
(22 Oct 14:05) although she had painted in her own turns all night and stroked a canvas at 08:09.
Interim reader (until a single activity ledger exists): the newest of
  * impulse.json last_done                 -- an urge-led sitting / game / Discord look
  * impulse.json last_painted (+ how)      -- her own solo strokes and saves (paint_wish.note_solo_paint)
  * the newest finished picture            -- brush/paintings/*.png mtime
  * the newest paint_journal.jsonl row     -- a sitting, or a solo turn with an open / stroke / save
Returns {'at': ts, 'how': words, 'source': which record} or None. Read only; never raises."""
import glob
import json
import os
import time

PAINT_CMDS = ('open', 'stroke', 'save', 'wash', 'fill', 'dot', 'line', 'curve', 'text', 'undo', 'title')
_TAIL = 262144


def on():
    return os.environ.get('ASTRA_LAST_DID_READER', '1').strip().lower() not in ('0', 'off', 'false', 'no')


def _brush_dir():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), 'astra_workspace', 'brush')


def _journal_newest(path):
    try:
        with open(path, 'rb') as fh:
            fh.seek(0, 2)
            n = fh.tell()
            fh.seek(max(0, n - _TAIL))
            lines = fh.read().decode('utf-8', 'replace').splitlines()
    except OSError:
        return None
    for ln in reversed(lines):
        try:
            r = json.loads(ln)
        except ValueError:
            continue
        if r.get('kind') == 'sitting':
            return float(r.get('ended') or r.get('began') or 0), 'easel sitting {!r}'.format(str(r.get('title') or '')[:60])
        if r.get('kind') == 'solo turn':
            calls = [c for c in (r.get('calls') or []) if str((c or {}).get('command')) in PAINT_CMDS]
            if calls:
                c = calls[-1]
                return float(c.get('at') or r.get('ended') or 0), 'solo ' + str(c.get('command'))
    return None


def last(kind, e=None, now=None, brush_dir=None):
    """The newest record of her doing `kind` (paint / play / discord / ...)."""
    try:
        e = e or {}
        cands = []
        if e.get('last_done'):
            cands.append((float(e['last_done']), 'urge-led ' + ('easel sitting' if kind == 'paint' else str(kind)), 'impulse.last_done'))
        if kind == 'paint':
            if e.get('last_painted'):
                cands.append((float(e['last_painted']), str(e.get('last_painted_how') or 'painting'), 'impulse.last_painted'))
            d = brush_dir or _brush_dir()
            try:
                pngs = glob.glob(os.path.join(d, 'paintings', '*.png'))
                if pngs:
                    p = max(pngs, key=os.path.getmtime)
                    cands.append((os.path.getmtime(p), 'finished picture saved', 'paintings'))
            except OSError:
                pass
            j = _journal_newest(os.path.join(d, 'paint_journal.jsonl'))
            if j and j[0]:
                cands.append((j[0], j[1], 'paint_journal'))
        now = time.time() if now is None else now
        cands = [c for c in cands if 0 < c[0] <= now + 60]
        if not cands:
            return None
        ts, how, src = max(cands)
        return {'at': ts, 'how': how, 'source': src}
    except Exception:  # noqa: BLE001
        return None


def ago(ts, now=None):
    now = time.time() if now is None else now
    s = max(0.0, now - float(ts or 0))
    if s < 90:
        return 'just now'
    if s < 3600:
        return '{} min ago'.format(int(s // 60))
    if s < 48 * 3600:
        return '{:.0f} h ago'.format(s / 3600)
    return '{:.0f} days ago'.format(s / 86400)


def words(kind, e=None, now=None):
    """'3 min ago (solo stroke)' or '' when there is no record."""
    r = last(kind, e, now)
    return '{} ({})'.format(ago(r['at'], now), r['how']) if r else ''
