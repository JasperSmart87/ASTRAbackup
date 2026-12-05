"""ASTRA_ACTIVITY_TITLE_CHOICES (Wren, 20 Oct 2026; Jasper approved 11:48 BST; default off).

When a title given as an activity identity matches more than one saved activity, the failed receipt lists every
match with facts only -- id, created time, state, revision, notebook entries, a short snippet of its last entry --
so she can call again with the id she chooses. Nothing is picked for her. create_activity with a title that already
exists still creates (her choice) and its receipt says how many activities already carry that title, with their ids.
Never raises out of the formatting helpers: on any trouble the caller's old message stands.
"""
import os
import re
import time

MAX_LISTED = 6
SNIPPET = 140


def on():
    return os.environ.get('ASTRA_ACTIVITY_TITLE_CHOICES', '0').strip() == '1'


def id_list_on():
    """ASTRA_ACTIVITY_ID_LIST (Wren, 4 Nov 2026; only "1"): her activity lists and the duplicate-title refusal show each
    activity's id with when it was created and how old it is. Facts only; nothing is picked, merged, renamed or deleted."""
    return os.environ.get('ASTRA_ACTIVITY_ID_LIST', '0').strip() == '1'


def age(ts, now=None):
    try:
        s = max(0.0, float(now if now is not None else time.time()) - float(ts))
    except Exception:  # noqa: BLE001
        return 'age unknown'
    if s < 3600:
        return f'{int(s // 60)} min old'
    if s < 172800:
        return f'{int(s // 3600)} h old'
    return f'{int(s // 86400)} days old'


def created_tag(item, now=None):
    """'03 Nov 21:10 GMT, 10 h old' -- the created time and age of one activity."""
    ts = (item or {}).get('created_at')
    if not ts:
        return 'created time unknown'
    return f'{_when(ts)}, {age(ts, now)}'


def _when(ts):
    try:
        t = time.localtime(float(ts))
        return time.strftime('%d %b %H:%M', t) + (' BST' if t.tm_isdst > 0 else ' GMT')
    except Exception:  # noqa: BLE001
        return 'unknown'


def _entries(item, activities):
    """(entries, last) -- saved revisions that changed the notebook text, and the newest notebook paragraph."""
    text = str(item.get('notebook') or '')
    parts = [p for p in re.split(r'\n\s*\n', text) if p.strip()]
    last = re.sub(r'\s+', ' ', parts[-1]).strip() if parts else ''
    if len(last) > SNIPPET:
        last = last[:SNIPPET].rsplit(' ', 1)[0] + ' ...'
    n = None
    try:
        prev, n = '', 0
        for ev in activities.history(item['id']):
            nb = str((ev.get('snapshot') or {}).get('notebook') or '')
            if nb.strip() and nb != prev:
                n += 1
            prev = nb
    except Exception:  # noqa: BLE001
        n = None
    return n, last


def same_title(title, activities):
    folded = str(title or '').strip().casefold()
    if not folded:
        return []
    return sorted((i for i in activities.listing() if str(i.get('title', '')).casefold() == folded),
                  key=lambda i: i.get('created_at') or 0)


def choice_message(identity, matches, activities, speaker=''):
    """The receipt text for a title that names several activities; None means: use the old message."""
    try:
        permitted = None
        matches = sorted(matches, key=lambda i: i.get('created_at') or 0)
        lines = [f'{len(matches)} saved activities are titled "{str(identity).strip()[:120]}"; a title must match '
                 'exactly one notebook, so nothing was read or changed. Each one, oldest first; call again with '
                 'identity set to the id you choose:']
        for item in matches[:MAX_LISTED]:
            if item.get('participants'):
                if permitted is None:
                    permitted = {i['id'] for i in activities.listing(speaker)} if speaker else set()
                if item['id'] not in permitted:
                    lines.append(f"- id {item['id']}: shared with another participant (details withheld)")
                    continue
            n, last = _entries(item, activities)
            count = 'notebook entries ' + (str(n) if n is not None else 'unknown')
            tail = (', last entry: "' + last + '"') if last else ', notebook empty'
            lines.append('- id {}: created {}, state {}, revision {}, {}{}'.format(
                item['id'], (created_tag(item) if id_list_on() else _when(item.get('created_at'))), item.get('state'), item.get('revision'), count, tail))
        if len(matches) > MAX_LISTED:
            lines.append(f'- and {len(matches) - MAX_LISTED} more with this title (list_activities shows every id).')
        return '\n'.join(lines)
    except Exception:  # noqa: BLE001
        return None


def create_note(existing):
    if not existing:
        return None
    ids = [i['id'] for i in existing[:MAX_LISTED]]
    more = f' and {len(existing) - MAX_LISTED} more' if len(existing) > MAX_LISTED else ''
    return (f'{len(existing)} other saved activit{"y" if len(existing) == 1 else "ies"} already had this exact title '
            f'({", ".join(ids)}{more}). This new one was created as asked; a title given as identity will now name '
            f'{len(existing) + 1} activities, so use ids.')
