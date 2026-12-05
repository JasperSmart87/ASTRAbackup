"""Replay the 11:37 turn's failed activity calls against a COPY of activities.sqlite3 (Wren, 20 Oct 2026).
Usage: python Test/replay_activity_title_choices.py <copy of activities.sqlite3>   -- run from a copy of the Astra root."""
import os, sys
sys.path.insert(0, os.getcwd())
import activities, daily_tools
activities.PATH = __import__('pathlib').Path(sys.argv[1])
T = 'Testing Subtle Green\u2192Blue Gradient Thresholds'
CALLS = [('read_activity', {'identity': T}),
         ('update_activity', {'identity': T, 'revision': 1, 'action': 'append', 'notebook': '**Next step:** Open a paint canvas for the gradient test.'}),
         ('create_activity', {'title': T, 'purpose': 'Draw a 10-step gradient from green to blue (each step 10% width) with labels marking perceived shifts.', 'scope': 'solo'})]
print('activities with this title in the copy:', len([i for i in activities.listing() if i['title'].casefold() == T.casefold()]))
os.environ['ASTRA_TASK_CAP'] = '0'   # copy only: the daily creation cap would otherwise refuse the create before the title note is reached
for sw in ('0', '1'):
    os.environ['ASTRA_ACTIVITY_TITLE_CHOICES'] = sw
    print(f'===== ASTRA_ACTIVITY_TITLE_CHOICES={sw}')
    for name, args in CALLS:
        try:
            r = daily_tools.execute(name, args, '', autonomous=True)
            print(f'{name}: OK id={r.get("id")} note={r.get("note")!r}')
        except Exception as e:  # noqa: BLE001
            print(f'{name}: FAILED ({len(str(e))} chars)\n{e}')
