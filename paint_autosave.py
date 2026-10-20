"""ASTRA_PAINT_AUTOSAVE (Wren, 20 Oct 2026; Jasper 19:24 BST "Fix saving her work at turn end"). Default off.

At the end of a solo turn, a canvas still open with strokes is rendered to a DRAFT copy in
astra_workspace/brush/drafts (<title>_draft_<YYYYmmdd_HHMM>.png; the newest KEEP kept). The canvas stays open and
unchanged; her saved paintings folder is never written. Her next quiet turn carries one fact line about it, and the
wrap-up round says the canvas is open and unsaved. Saving it as a finished piece stays her own paint save."""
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


def after_turn(now=None):
    """Draft copy of an open, unsaved canvas with strokes. Returns the draft path or ''."""
    try:
        now = time.time() if now is None else now
        brush = _brush()
        with brush.TOOL_LOCK:
            st = brush._load()
            if not st or not st.get('open') or not st.get('strokes'):
                return ''
            d = _drafts_dir()
            os.makedirs(d, exist_ok=True)
            path = os.path.join(d, '{}_draft_{}.png'.format(_safe(st.get('title')), time.strftime('%Y%m%d_%H%M', time.localtime(now))))
            brush._render(st, path)
        old = sorted((os.path.join(d, f) for f in os.listdir(d) if f.endswith('.png')), key=os.path.getmtime)
        for f in old[:-KEEP]:
            try:
                os.remove(f)
            except OSError:
                pass
        _write({'path': path, 'title': str(st.get('title') or 'untitled'), 'opened_ts': st.get('opened_ts'),
                'strokes': len(st.get('strokes') or []), 'at': now, 'shown': False})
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
        return (f'\nMy canvas "{rec.get("title")}" from {hm} BST was not saved by me; a draft copy is at {rec.get("path")} '
                f'({rec.get("strokes")} strokes). The draft is not one of my saved paintings.')
    except Exception:  # noqa: BLE001
        return ''


def wrapup_fact():
    """Wrap-up round fact: an open canvas with strokes and no save yet ('' otherwise)."""
    try:
        st = _brush()._load() or {}
        if not st.get('open') or not st.get('strokes'):
            return ''
        return (f'\nMy canvas "{st.get("title") or "untitled"}" is open with {len(st.get("strokes") or [])} strokes and is not saved; '
                'paint save would keep it as a finished piece, and otherwise a draft copy is made when this turn ends.')
    except Exception:  # noqa: BLE001
        return ''
