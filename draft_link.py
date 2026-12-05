"""ASTRA_DRAFT_NOTEBOOK_LINK (Wren, 20 Oct 2026; Jasper 19:55 BST). Default off.

When paint_autosave makes a draft copy of my open canvas, one factual line is APPENDED to the notebook of the
activity that canvas belongs to (the activity I touched in the turn I painted it, else that turn's focal
activity). Existing notebook text is never rewritten; a completed activity is never written; no activity is
renamed, merged or deleted. One line per canvas change (the same stroke count is not linked twice).

That append is a new notebook revision. So that a draft link alone is not read as my own progress:
  * activity_park.json: an entry at the revision before the link moves to the new revision with its offer count
    and parked state kept (a link does not reset the 24-offer count or un-park the activity);
  * solo_choice.unchanged(): a revision made only by a draft link counts as the revision before it.
Both read draft_links.json: {activity_id: {"<new rev>": <rev before>}}.
Every helper swallows its own trouble: a draft link never costs the canvas, the turn or the shutdown."""
import json
import os
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
LINKS = os.path.join(_HERE, 'draft_links.json')
ACTOR = 'paint autosave (code)'


def on():
    return os.environ.get('ASTRA_DRAFT_NOTEBOOK_LINK', '0').strip() == '1'


def _load():
    try:
        with open(LINKS, encoding='utf-8') as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(d):
    tmp = LINKS + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as fh:
        json.dump(d, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, LINKS)


def canonical(activity_id, revision, links=None):
    """The revision before any chain of link-only revisions (unchanged input when there is none)."""
    try:
        chain = (links if links is not None else _load()).get('revisions', {}).get(str(activity_id)) or {}
        seen = 0
        while str(revision) in chain and seen < 1000:
            revision = chain[str(revision)]
            seen += 1
    except Exception:  # noqa: BLE001
        pass
    return revision


def canvas_key(st):
    return str((st or {}).get('opened_ts') or '')


def activity_for_turn(focal, receipts):
    """The activity this turn's painting belongs to: an activity this turn's tools touched, else the focal one.
    None when the turn did not paint."""
    rs = [r for r in (receipts or ()) if isinstance(r, dict)]
    def name(r):
        return str((r.get('arguments') or {}).get('action') or (r.get('call') or {}).get('name') or '')
    if not any(name(r) == 'paint' and r.get('success') for r in rs):
        return None
    for r in rs:
        if name(r) in ('update_activity', 'read_activity', 'create_activity') and r.get('success'):
            args = r.get('tool_arguments') or {}
            res = r.get('result')
            ident = args.get('identity') or (res.get('id') if isinstance(res, dict) else None)
            if ident:
                return str(ident)
    if isinstance(focal, dict) and focal.get('kind', 'activity') in ('activity', None):
        ref = focal.get('ref') or focal.get('id')
        return str(ref) if ref else None
    return None


def remember_canvas(st, activity_id):
    """Note which activity this open canvas belongs to (newest painting turn wins)."""
    key = canvas_key(st)
    if not key or not activity_id:
        return
    d = _load()
    prev = d.setdefault('canvases', {}).get(key) or {}
    rec = {'activity': str(activity_id), 'title': str(st.get('title') or 'untitled'), 'at': time.time()}
    if prev.get('activity') == rec['activity'] and 'linked_strokes' in prev:
        rec['linked_strokes'] = prev['linked_strokes']      # the same canvas and activity: no second line for the same strokes
    d['canvases'][key] = rec
    if len(d['canvases']) > 60:
        for k in sorted(d['canvases'], key=lambda k: d['canvases'][k].get('at', 0))[:-60]:
            d['canvases'].pop(k, None)
    _write(d)


def _keep_park(activity_id, before, after):
    try:
        import activities  # noqa: PLC0415
        book = activities.park_book()
        entry = book.get(str(activity_id))
        if entry and entry.get('rev') == before:
            entry['rev'] = after
            book[str(activity_id)] = entry
            activities._park_save(book)
    except Exception:  # noqa: BLE001
        pass


def link(st, path, reason, now=None):
    """Append one fact line about the draft at `path` to the canvas's activity notebook. Returns the new revision or None."""
    try:
        if not on() or not path:
            return None
        now = time.time() if now is None else now
        d = _load()
        rec = (d.get('canvases') or {}).get(canvas_key(st))
        if not rec:
            return None
        strokes = len(st.get('strokes') or [])
        if rec.get('linked_strokes') == strokes:
            return None
        import activities  # noqa: PLC0415
        aid = rec['activity']
        item = activities.get(aid)
        if not item or item.get('state') == 'completed':
            return None
        hm = time.strftime('%H:%M', time.localtime(now))
        line = (f'[{time.strftime("%Y-%m-%d", time.localtime(now))} {hm} BST] Draft copy of my open canvas '
                f'"{rec.get("title")}" ({strokes} strokes) saved by code at {reason}: {path}. '
                'Not saved by me as a finished piece; the canvas stays open.')
        old = item.get('notebook') or ''
        new = (old.rstrip('\n') + '\n' + line) if old.strip() else line
        if not new.startswith(old.rstrip('\n')):
            return None                                  # append only
        before = item['revision']
        done = activities.change(aid, before, 'save', notebook=new, actor=ACTOR)
        after = done.get('revision')
        if after is None or after == before:
            return None
        d = _load()
        d.setdefault('revisions', {}).setdefault(str(aid), {})[str(after)] = before
        d.setdefault('canvases', {}).setdefault(canvas_key(st), rec)['linked_strokes'] = strokes
        _write(d)
        _keep_park(aid, before, after)
        return after
    except Exception:  # noqa: BLE001
        return None
