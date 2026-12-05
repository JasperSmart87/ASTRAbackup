"""Brush-session records (2026-09-17, Jasper's approval).

The brush workflow made pictures that the conversational side of her never
heard of: the easel's question, her answer, how the controller read it, the
canvas it opened, the strokes, the save. None of that was a turn, so none of
it reached the journal or the action catalogue, and a question about her art
found no artwork to refer to.

These records reuse the turn journal (origin "brush session", so the recent-
dialogue view leaves them alone) and keep each step apart with its actual
actor: the easel asked; she answered (raw text kept); the controller read the
answer as yes / no / unresolved (the reading is recorded, not asserted as her
choice); a canvas was opened with a title made from her words; strokes were
chosen by the native model inside the brush sitting and executed by brush.py;
the save was made by the sitting when she said FINISHED or its bounds ended.
A retrospective record (origin "brush session (retrospective)") says when it
was reconstructed and from what; it never invents a call, a choice or a reason.
"""
import os
import re
import time


def _record(kind, request, response, result, *, origin='brush session', speaker='the easel'):
    import turn_journal  # noqa: PLC0415
    receipts = [{'arguments': {'action': 'brush', 'event': kind}, 'success': bool(result.get('ok', True)), 'result': result}]
    tid = turn_journal.record(speaker, request, 'In progress.', [], origin=origin, completed=False)
    turn_journal.checkpoint(tid, receipts, response, completed=True)
    return tid


def record_decision(question, raw_reply, reading):
    """How the controller read her answer to the easel: True (yes), False (no) or None (unresolved). The raw reply is kept."""
    read = {True: 'yes', False: 'no'}.get(reading, 'unresolved')
    return _record('decision', question, str(raw_reply or ''),
                   {'ok': True, 'controller_reading': read,
                    'meaning': 'the controller\'s reading of her words under the yes/no contract; unresolved advances nothing; the words themselves are the record of what she said'})


def record_open(title, canvas, subject_source='her reply to the easel, its first words used as the title'):
    c = canvas or {}
    return _record('open', f'canvas opened: {title!r}', 'canvas open',
                   {'ok': bool(c), 'title': title, 'width': c.get('width'), 'height': c.get('height'),
                    'opened_at': c.get('opened_ts') or time.time(), 'subject_source': subject_source,
                    'actor': 'opened by the easel workflow (brush.py open) after her answer was read as yes'})


def record_save(title, strokes, save_output, *, finished_by):
    m = re.search(r'Saved:\s*(\S.*\.png)', str(save_output or ''))
    path = m.group(1).strip() if m else None
    return _record('save', f'painting saved: {title!r}', (str(save_output or '').splitlines() or [''])[0][:200],
                   {'ok': bool(path), 'title': title, 'strokes': int(strokes or 0), 'file': path, 'saved_at': time.time(),
                    'finished_by': finished_by,
                    'actor': 'strokes chosen by the native model in the brush sitting and executed by brush.py; the save made by the sitting'})


def record_abandon(title, strokes):
    return _record('abandon', f'canvas abandoned: {title!r}', 'abandoned, nothing saved',
                   {'ok': True, 'title': title, 'strokes': int(strokes or 0), 'at': time.time(),
                    'actor': 'she said abandon inside the brush sitting; brush.py discarded the canvas'})


def record_retrospective(title, *, file, strokes, saved_at, opened_at, question_at, raw_reply, controller_reading, evidence, unresolved):
    """A reconstruction from the log and the files on disk, marked as such. Nothing in it is a contemporaneous receipt."""
    return _record('save', f'painting saved (reconstructed): {title!r}', 'reconstructed from the log and the file; not a contemporaneous receipt',
                   {'ok': bool(file and os.path.exists(file)), 'title': title, 'file': file, 'strokes': strokes, 'saved_at': saved_at,
                    'opened_at': opened_at, 'easel_question_at': question_at, 'her_raw_reply': str(raw_reply or '')[:400],
                    'controller_reading_at_the_time': controller_reading, 'evidence': evidence,
                    'reconstructed_at': time.time(), 'retrospective': True, 'unresolved': unresolved,
                    'actor': 'strokes chosen by the native model in the brush sitting and executed by brush.py (from the workflow as it stood); which strokes and why: not recoverable'},
                   origin='brush session (retrospective)')


def _look_flags(file):
    """(look_kept, looked_since) for a saved file (brush_looks.look_status): is a look at it kept at all, and has she looked at it AFTER it was saved (a later look was made, or a kept look was read). Existence only; the text of a look is read by `paint look`, never copied
    into a record or a prompt here. The folder is derived from the picture's own path."""
    try:
        import brush_looks  # noqa: PLC0415
        st = brush_looks.look_status(file) if file else {'saved': False, 'later': False, 'viewed': False}
        return bool(st['saved'] or st['later']), bool(st['later'] or st['viewed'])
    except Exception:  # noqa: BLE001
        return False, False


def recent_artworks(limit=2):
    """The last saved paintings on record, newest last: a bounded reference, not the strokes."""
    import turn_journal  # noqa: PLC0415
    try:
        rows = turn_journal.recent_by_origin('brush session', 60)
    except Exception:  # noqa: BLE001
        return []
    saves = []
    for r in rows:
        if not str(r.get('origin') or '').startswith('brush session'):
            continue
        for rc in r.get('receipts') or []:
            a = rc.get('arguments') or {}
            if a.get('action') == 'brush' and a.get('event') == 'save' and rc.get('success'):
                res = rc.get('result') or {}
                saves.append({'title': res.get('title'), 'saved_at': res.get('saved_at'), 'strokes': res.get('strokes'),
                              'file': res.get('file'), 'exists': bool(res.get('file') and os.path.exists(str(res.get('file')))),
                              'actor': res.get('actor'), 'retrospective': bool(res.get('retrospective')),
                              'turn': str(r.get('id') or '')[:8]})
    saves.sort(key=lambda s: s.get('saved_at') or 0)
    saves = saves[-limit:]
    for sv in saves:
        sv['look_kept'], sv['looked_since'] = _look_flags(sv.get('file'))
    return saves


def artworks_block(limit=2):
    """What the grounded present carries when art is in question: a bounded reference plus the way to see more."""
    import brush_state  # noqa: PLC0415
    works = [{k: v for k, v in w.items() if k not in ('look_kept', 'looked_since')} for w in recent_artworks(limit)]      # the flags serve the records (life_record, barks); they are not a field of the prompt block
    open_now = brush_state.canvas() if hasattr(brush_state, 'canvas') else None
    return {'recent_saved': works or 'none on record',
            'canvas_open_now': ({'title': open_now.get('title'), 'strokes': len(open_now.get('strokes') or [])} if open_now else None),
            'meaning': ('saved paintings on her record, newest last; a file and a stroke count are records of making, not a look at the image. '
                        'paint look inspects the canvas that is open now, or with none open a SAVED picture (the newest, or the one args name); a saved file is what it is on disk. '
                        'A retrospective entry was reconstructed from the log and the file, not recorded at the time.')}
