"""Replay ASTRA_SOLO_NOTES_FACTS on three of her quiet turns of 20 Oct (05:16, 05:46, 07:41 BST): the blocked note and the
wrap-up round text, old wording (as it was in her prompt / memory_agent) against the new. Reads only the fixture."""
import datetime, json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import solo_notes_facts as nf
FIX = json.loads((Path(__file__).parent / 'fixtures' / 'solo_notes_20261020.json').read_text(encoding='utf-8'))
TOOLS = ('finish_task', 'update_activity', 'set_activity_review', 'read_activity')
OLD_WRAP = ('\nThis is my wrap-up round: my action rounds are used up. I end my own work now: '
            'save a short truthful note of what I observed and my next step with update_activity '
            '(read_activity first if I need the current revision), or set_activity_review, '
            'then call finish_task. Nothing else runs this round.')
OLD_WRAP_SAVE = ('\nThis is my wrap-up round: my action rounds are used up. I end my own work now by saving: '
                 'update_activity with a short truthful note of what I observed and my next step '
                 '(read_activity first only if I need the current revision), or set_activity_review. '
                 'A successful save ends the turn; no separate finish_task is needed. '
                 'finish_task alone ends it without saving. Nothing else runs this round.')
prev = []
for t in FIX['turns']:
    when = datetime.datetime.fromtimestamp(t['at']).strftime('%H:%M')
    b = t['blocked_in_prompt']
    print(f'=== {when} blocked note')
    if b:
        err = b['why'].split('"')[1] if '"' in b['why'] else None
        st = nf.turn_state(prev)
        new = nf.blocked({'rev': 2 if when != '05:16' else 1, 'error': err, 'painted': True}, b['why'],
                         canvas=(st['open'], None) if st['open'] else None)
        print('OLD:', json.dumps(b, ensure_ascii=False)); print('NEW:', json.dumps(new, ensure_ascii=False))
    before_wrap = [r for r in t['receipts'] if not (isinstance(r.get('result'), dict) and r['result'].get('wrapup_round'))]
    print(f'=== {when} wrap-up round text (ASTRA_SOLO_WRAPUP_SAVE off / on)')
    print('OLD:', OLD_WRAP.strip()); print('NEW:', nf.wrapup_text(before_wrap, 8, TOOLS, False).strip())
    print('OLD (save):', OLD_WRAP_SAVE.strip()); print('NEW (save):', nf.wrapup_text(before_wrap, 8, TOOLS, True).strip())
    prev = t['receipts']
