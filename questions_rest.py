"""Inspiration stage C (Wren, 22 Oct 2026): PLAN item 7, held questions close or age out. ASTRA_INSPIRE_QUESTIONS
(default 1; 0 = body_questions exactly as before).

  * An open body question older than ASTRA_INSPIRE_QUESTIONS_HOURS (72) with no answer is set aside: status 'rested',
    rested_at, rested_for. Its text, seed, checks and everything else stay as they were; nothing is deleted, merged
    or renamed. body_questions_restore.jsonl keeps the row as it was, and restore(qid) reopens it.
  * An open question that carries the verdict 'unfalsifiable' is closed the same way (rested_for says so).
  * Only her own answer, a reading or a person's testimony counts as an answer; a diary page is not read here.
"""
import json
import os
import time
from pathlib import Path

RESTORE_NAME = 'body_questions_restore.jsonl'


def on():
    return os.environ.get('ASTRA_INSPIRE_QUESTIONS', '1').strip().lower() not in ('0', 'off', 'false', 'no')


def hours():
    try:
        return max(1.0, min(24 * 60.0, float(os.environ.get('ASTRA_INSPIRE_QUESTIONS_HOURS', '72'))))
    except ValueError:
        return 72.0


def _restore_path(state_path):
    return Path(state_path).with_name(RESTORE_NAME)


def rest_old(questions, state_path, now=None):
    """Mark rows in place; returns how many were set aside (the caller saves)."""
    if not on():
        return 0
    now = time.time() if now is None else now
    limit = hours() * 3600
    picked = []
    for q in questions:
        if q.get('status') != 'open':
            continue
        if str(q.get('verdict') or '') == 'unfalsifiable':
            picked.append((q, 'closed: its verdict is unfalsifiable'))
        elif now - float(q.get('born') or now) > limit:
            picked.append((q, f'open {hours():.0f} h with no answer'))
    if not picked:
        return 0
    try:                                   # the restore note first; without it nothing changes
        with open(_restore_path(state_path), 'a', encoding='utf-8') as fh:
            for q, why in picked:
                fh.write(json.dumps({'at': round(now, 3), 'id': q.get('id'), 'reason': why, 'before': dict(q)},
                                    ensure_ascii=False) + '\n')
    except OSError:
        return 0
    for q, why in picked:
        q['status'] = 'rested'
        q['rested_at'] = round(now, 3)
        q['rested_for'] = why + '; restorable from ' + RESTORE_NAME
    try:
        __import__('log_bridge').logger('astra.inspire').info(
            f'[INSPIRE_QUESTIONS] set aside {len(picked)} held question(s): ' + '; '.join(
                f"{why}: {str(q.get('text') or '')[:60]}" for q, why in picked[:3]))
    except Exception:  # noqa: BLE001
        pass
    return len(picked)


def restore(qid, questions, state_path):
    """Reopen a rested question exactly as it was (in place; the caller saves). True if found."""
    try:
        notes = [json.loads(l) for l in open(_restore_path(state_path), encoding='utf-8') if l.strip()]
    except (OSError, ValueError):
        return False
    note = next((n for n in reversed(notes) if n.get('id') == qid), None)
    if not note:
        return False
    for q in questions:
        if q.get('id') == qid and q.get('status') == 'rested':
            q.clear()
            q.update(note['before'])
            return True
    return False
