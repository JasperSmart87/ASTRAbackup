"""ASTRA_PAINT_AUTOSAVE (Wren, 20 Oct 2026; Jasper 19:24 BST "Fix saving her work at turn end"). Default off.

At the end of a solo turn, a canvas still open with strokes is rendered to a DRAFT copy in
astra_workspace/brush/drafts (<title>_draft_<YYYYmmdd_HHMM>.png; the newest KEEP kept). The canvas stays open and
unchanged; her saved paintings folder is never written. Her next quiet turn carries one fact line about it, and the
wrap-up round says the canvas is open and unsaved. Saving it as a finished piece stays her own paint save.

ASTRA_PAINT_AUTOSAVE_ON_SHUTDOWN (20261020-2000, default off): a clean /api/shutdown makes the same draft copy
(same folder, newest KEEP kept) and leaves the same one-line fact for her next quiet turn, saying it was the
shutdown and that it was not saved as a finished piece. The canvas itself is left exactly as it was.
ASTRA_DRAFT_NOTEBOOK_LINK (draft_link.py, default off): each draft is also linked, append-only, in the notebook
of the activity the canvas belongs to.

ASTRA_PAINT_AUTOSAVE_FACTS (Wren P4, 22 Oct 2026; default 1, 0 = as above): when my own `save --draft` already
holds exactly the strokes on the canvas, no turn-end copy is made (the record says my draft covers it). The
next-turn line says the copy was made by the code at turn end, names my own latest draft when I kept one, and
gives the options (finish with save, keep my own draft with save --draft, abandon, or leave it open). A turn
that left the strokes exactly as at the last turn-end copy makes no new copy and no new line. The wrap-up line
says the same plainly. The canvas is never changed and nothing is saved as a finished piece."""
import json
import os
import time

KEEP = 40
_HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(_HERE, 'paint_drafts.json')


def on():
    return os.environ.get('ASTRA_PAINT_AUTOSAVE', '0').strip() == '1'


def _brush():
    from astra_tools import brush  # noqa: PLC0415
    return brush


def _drafts_dir():
    return os.path.join(_brush()._DIR, 'drafts')


def _load():
    try:
        with open(STATE, encoding='utf-8') as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def _write(rec):
    tmp = STATE + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as fh:
        json.dump(rec, fh, ensure_ascii=False)
    os.replace(tmp, STATE)


def _safe(title):
    s = ''.join(c for c in str(title or 'untitled') if c.isalnum() or c in ' -_').strip().replace(' ', '_')
    return (s[:50].rstrip('_-') or 'untitled')


def facts_on():
    return str(os.environ.get('ASTRA_PAINT_AUTOSAVE_FACTS', '1')).strip().lower() not in ('0', 'off', 'false', 'no')


def _sig(st):
    try:
        return _brush().strokes_sig(st)
    except Exception:  # noqa: BLE001
        return ''


def _hers_covers(st):
    """True when my own latest draft (save --draft) holds exactly the strokes on the canvas now."""
    sig = st.get('last_draft_sig')
    try:
        same = float(st.get('last_draft_ts') or 0) >= float(st.get('opened_ts') or 0)
    except (TypeError, ValueError):
        same = False
    return bool(sig) and same and sig == _sig(st)


def shutdown_on():
    return os.environ.get('ASTRA_PAINT_AUTOSAVE_ON_SHUTDOWN', '0').strip() == '1'


def after_turn(now=None, focal=None, receipts=None, reason='turn end'):
    """Draft copy of an open, unsaved canvas with strokes. Returns the draft path or ''."""
    try:
        now = time.time() if now is None else now
        brush = _brush()
        _dl = None
        try:
            import draft_link as _dl  # noqa: PLC0415
            if not _dl.on():
                _dl = None
        except Exception:  # noqa: BLE001
            _dl = None
        if not brush.TOOL_LOCK.acquire(timeout=10):
            return ''
        try:
            st = brush._load()
            if _dl is not None and receipts is not None and st and st.get('open'):
                _dl.remember_canvas(st, _dl.activity_for_turn(focal, receipts))
            if not st or not st.get('open') or not st.get('strokes'):
                return ''
            if facts_on() and _hers_covers(st):
                # ASTRA_PAINT_AUTOSAVE_FACTS: my own draft already holds these strokes; no second copy is made for me.
                _write({'path': '', 'own_draft': st.get('last_draft'), 'own_draft_ts': st.get('last_draft_ts'),
                        'title': str(st.get('title') or 'untitled'), 'opened_ts': st.get('opened_ts'),
                        'strokes': len(st.get('strokes') or []), 'at': now, 'shown': False, 'reason': reason,
                        'covered_by_mine': True})
                return ''
            if facts_on():
                _prev = _load()
                _now_sig = _sig(st)
                if (_now_sig and _prev.get('sig') == _now_sig and _prev.get('opened_ts') == st.get('opened_ts')
                        and _prev.get('path') and os.path.exists(_prev['path'])):
                    # ASTRA_PAINT_AUTOSAVE_FACTS: nothing changed since the last turn-end copy (a turn with no strokes);
                    # no second copy of the same strokes, and no new line for her.
                    return ''
            d = _drafts_dir()
            os.makedirs(d, exist_ok=True)
            path = os.path.join(d, '{}_draft_{}.png'.format(_safe(st.get('title')), time.strftime('%Y%m%d_%H%M', time.localtime(now))))
            brush._render(st, path)
        finally:
            brush.TOOL_LOCK.release()
        old = sorted((os.path.join(d, f) for f in os.listdir(d) if f.endswith('.png')), key=os.path.getmtime)
        for f in old[:-KEEP]:
            try:
                os.remove(f)
            except OSError:
                pass
        _rec = {'path': path, 'title': str(st.get('title') or 'untitled'), 'opened_ts': st.get('opened_ts'),
                'strokes': len(st.get('strokes') or []), 'at': now, 'shown': False, 'reason': reason}
        if facts_on():
            _rec['sig'] = _sig(st)
        if facts_on() and st.get('last_draft') and float(st.get('last_draft_ts') or 0) >= float(st.get('opened_ts') or 0):
            _rec.update(own_draft=st.get('last_draft'), own_draft_ts=st.get('last_draft_ts'),
                        own_draft_strokes_differ=True)
        _write(_rec)
        if _dl is not None:
            _dl.link(st, path, reason, now)
        return path
    except Exception:  # noqa: BLE001 - a draft is a convenience; it never costs the canvas
        return ''


def next_fact():
    """One fact line for the next quiet turn ('' once shown, or when she saved it herself since)."""
    try:
        rec = _load()
        if not rec or rec.get('shown'):
            return ''
        st = _brush()._load() or {}
        rec['shown'] = True
        _write(rec)
        if st.get('saved_to') and float(st.get('closed_ts') or 0) > float(rec.get('at') or 0):
            return ''
        hm = time.strftime('%H:%M', time.localtime(float(rec.get('at') or time.time())))
        if facts_on():
            return _fact_line(rec, st, hm)
        if rec.get('reason') == 'shutdown':
            return (f'\nMy canvas "{rec.get("title")}" was open when I was shut down at {hm} BST and was not saved by me as a '
                    f'finished piece; a draft copy is at {rec.get("path")} ({rec.get("strokes")} strokes).')
        return (f'\nMy canvas "{rec.get("title")}" from {hm} BST was not saved by me; a draft copy is at {rec.get("path")} '
                f'({rec.get("strokes")} strokes). The draft is not one of my saved paintings.')
    except Exception:  # noqa: BLE001
        return ''


_OPTIONS = ('Options, all mine: save (finish it as a painting), save --draft (keep a draft of my own, '
            'save --draft --title <name> to name it), abandon (close it), or leave it open as it is.')


def _same_canvas(rec, st):
    return bool(st.get('open')) and rec.get('opened_ts') == st.get('opened_ts')


def _fact_line(rec, st, hm):
    """ASTRA_PAINT_AUTOSAVE_FACTS: what happened at the end of my last turn, who did it, and my options."""
    title = rec.get('title')
    own = rec.get('own_draft') or ''
    own_hm = ''
    try:
        if rec.get('own_draft_ts'):
            own_hm = time.strftime('%H:%M', time.localtime(float(rec['own_draft_ts'])))
    except (TypeError, ValueError):
        own_hm = ''
    if rec.get('covered_by_mine'):
        s = (f'\nMy canvas "{title}" was open at the end of my last turn ({hm} BST, {rec.get("strokes")} strokes). '
             f'My own draft from {own_hm} BST already held those strokes ({own}), so the code made no copy. '
             'It is not saved as a finished painting.')
    else:
        who = 'when I was shut down' if rec.get('reason') == 'shutdown' else 'at the end of my last turn'
        s = (f'\nMy canvas "{title}" was open {who} ({hm} BST, {rec.get("strokes")} strokes); the code made a draft '
             f'copy of it then, not me: {rec.get("path")}. It is not saved as a finished painting.')
        if own:
            s += f' My own latest draft of it is {own} (from {own_hm} BST, fewer or different strokes).'
    if _same_canvas(rec, st):
        s += ' The canvas is still open. ' + _OPTIONS
    return s


def wrapup_fact():
    """Wrap-up round fact: an open canvas with strokes and no save yet ('' otherwise)."""
    try:
        st = _brush()._load() or {}
        if not st.get('open') or not st.get('strokes'):
            return ''
        if facts_on():
            t = st.get('title') or 'untitled'
            n = len(st.get('strokes') or [])
            if _hers_covers(st):
                return (f'\nMy canvas "{t}" is open with {n} strokes; my own draft ({st.get("last_draft")}) holds all of them, '
                        'so no copy is made when this turn ends. It is not saved as a finished painting; it stays open.')
            return (f'\nMy canvas "{t}" is open with {n} strokes and is not saved. When this turn ends the code makes a '
                    'draft copy of it (not a finished painting) and the canvas stays open; a draft of my own made with '
                    'save --draft in a later turn means no copy is made then.')
        return (f'\nMy canvas "{st.get("title") or "untitled"}" is open with {len(st.get("strokes") or [])} strokes and is not saved; '
                'paint save would keep it as a finished piece, and otherwise a draft copy is made when this turn ends.')
    except Exception:  # noqa: BLE001
        return ''


def on_shutdown():
    """ASTRA_PAINT_AUTOSAVE_ON_SHUTDOWN: app._clean_shutdown, after my cycle has finished. Draft path or ''."""
    if not shutdown_on():
        return ''
    return after_turn(reason='shutdown')
