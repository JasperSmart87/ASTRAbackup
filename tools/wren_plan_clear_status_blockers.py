"""ASTRA_PLAN_CLEAR_STATUS_BLOCKERS (Jasper, 23 Oct 2026 23:41 BST): one-time, reversible state step on goal_stack.json.

Removes from each plan step only the blockers that came from status checks that found nothing new
(CONTINUITY_RECHECKED, or CONTINUITY_REPORTED carrying "UNCHANGED SINCE THE PREVIOUS STATUS CHECK" or
"(grade=neutral)"). A step that was "blocked" becomes "pending" only when no other blocker remains on it.
Nothing else in goal_stack.json changes; no other file is read or written except the backup and the report.

Run with her stopped:  python tools\\wren_plan_clear_status_blockers.py <goal_stack.json> <backup_dir> [--dry-run]
The backup is a byte copy of goal_stack.json; rollback restores it byte-for-byte.
Switch ASTRA_PLAN_CLEAR_STATUS_BLOCKERS=0 -> the step does not run (it changes nothing).
"""
import hashlib
import json
import os
import shutil
import sys

SAME_MARK = 'UNCHANGED SINCE THE PREVIOUS STATUS CHECK'


def is_status_blocker(text):
    t = str(text or '')
    if t.startswith('CONTINUITY_RECHECKED:'):
        return True
    return t.startswith('CONTINUITY_REPORTED:') and (SAME_MARK in t or '(grade=neutral)' in t)


def clear(data):
    """Returns (new data, report rows). data is not modified."""
    data = json.loads(json.dumps(data))
    rows = []
    for sg in data.get('subgoals') or []:
        before = list(sg.get('blockers') or [])
        kept = [b for b in before if not is_status_blocker(b)]
        old_status = sg.get('status')
        sg['blockers'] = kept
        if old_status == 'blocked' and not kept:
            sg['status'] = 'pending'
        rows.append({'id': sg.get('id'), 'removed': len(before) - len(kept), 'kept_real': len(kept),
                     'status_before': old_status, 'status_after': sg.get('status')})
    return data, rows


def main(argv):
    if os.environ.get('ASTRA_PLAN_CLEAR_STATUS_BLOCKERS', '1').strip().lower() in ('0', 'off', 'false', 'no'):
        print('ASTRA_PLAN_CLEAR_STATUS_BLOCKERS=0: not run, nothing changed')
        return 0
    path, backup_dir = argv[1], argv[2]
    dry = '--dry-run' in argv
    raw = open(path, 'rb').read()
    new, rows = clear(json.loads(raw.decode('utf-8')))
    for r in rows:
        print('{id}: removed {removed} status-check blocker(s), {kept_real} other blocker(s) kept, '
              '{status_before} -> {status_after}'.format(**r))
    if dry:
        print('DRY RUN: nothing written')
        return 0
    os.makedirs(backup_dir, exist_ok=True)
    bk = os.path.join(backup_dir, 'goal_stack.json')
    if os.path.exists(bk):
        print('REFUSE: a backup already exists at ' + bk + ' (this step has run before); nothing written')
        return 1
    shutil.copyfile(path, bk)
    sha = hashlib.sha256(raw).hexdigest()
    if hashlib.sha256(open(bk, 'rb').read()).hexdigest() != sha:
        print('REFUSE: backup copy does not match; nothing written')
        return 1
    open(os.path.join(backup_dir, 'goal_stack.json.sha256'), 'w').write(sha + '\n')
    sys.path.insert(0, os.path.dirname(os.path.abspath(path)))
    from state import _atomic_write_json  # her own writer: same format as goal_stack.py writes
    _atomic_write_json(path, new)
    open(os.path.join(backup_dir, 'clear_report.json'), 'w', encoding='utf-8').write(json.dumps(rows, indent=2))
    print('WRITTEN; backup sha256 ' + sha)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
