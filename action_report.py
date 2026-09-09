"""Exact operational status from receipts; creative content still comes from Astra."""


def describe(receipts):
    """Return a report only for daily actions. Personal replies keep their model path."""
    latest = {}
    errors = []
    for row in receipts:
        name = row.get('arguments', {}).get('action') or row.get('call', {}).get('name')
        if name in ('select_tools', 'finish_task', 'calculate', 'reason'):
            continue  # Loading a tool group is not a user-visible action outcome.
        if name in ('read_person', 'save_person', 'correct_person', 'search', 'search_actions', 'shared_work'):
            return None
        if not row.get('success'):
            errors.append(row.get('error', 'Action failed.'))
            continue
        result = row.get('result', {})
        args = row.get('tool_arguments', {})
        if name in ('create_activity', 'update_activity', 'read_activity'):
            verb = 'Read' if name == 'read_activity' else ('Created' if name == 'create_activity' else 'Saved')
            line = f"{verb} “{result['title']}” at revision {result['revision']} ({result['state']})."
            if name == 'create_activity' and not result.get('notebook'):
                line += ' The notebook has no saved text yet.'
            if result.get('next_step'):
                line += ' Next step: ' + result['next_step']
            if result.get('restored_from'):
                line += f" Restored notebook text from revision {result['restored_from']}."
            if name == 'read_activity' and result.get('current_revision', result['revision']) != result['revision']:
                line += f" Historical copy; current revision is {result['current_revision']}."
            if name == 'read_activity' and result.get('notebook'):
                line += '\n\n' + result['notebook']
            key = result['id']
        elif name == 'list_activities':
            line = '\n'.join(f"{i['title']} — {i['state']} (revision {i['revision']})." for i in result['activities']) or 'No saved activities are available.'
            key = name
        elif name == 'paint':
            canvas = result.get('canvas') or {}
            command = args.get('command')
            if command == 'look':
                line = result['text']
                key = 'paint_look'
            else:
                title = canvas.get('title', 'Untitled')
                if command == 'save' and canvas.get('saved_to') and not canvas.get('open'):
                    line = f"Saved “{title}” ({canvas.get('stroke_count', 0)} strokes).\n{canvas['saved_to']}"
                elif canvas.get('open'):
                    line = f"“{title}” is open with {canvas.get('stroke_count', 0)} strokes. The work is retained, but the finished image has not been saved."
                else:
                    line = f"The easel has no open canvas. Last title: “{title}”."
                key = name
        elif name == 'world':
            if result.get('text'):
                line = result['text']
            else:
                line = 'Live room inspection. ' if result.get('body_live') else 'Saved room inspection. The body is not live. '
                line += '\n'.join(f"{o['id']}: {o.get('colour', o['kind'])}; revision {o['revision']}; "
                                  f"visible {o['visible']}; distance {o['distance_m']} m; rendered revision {o['rendered_revision']}."
                                  for o in result.get('objects', []))
            key = name
        elif name == 'game':
            state = result['state']
            line = f"{state.get('game') or 'Game table'}: {state.get('outcome') or ('paused' if state.get('paused') else 'unfinished')}; {state.get('moves', 0)} moves."
            if result.get('board'):
                line += '\n```\n' + result['board'].strip() + '\n```'
            if result.get('simulation'):
                simulation = result['simulation']
                line += '\nSimulation only: ' + ', '.join(simulation['moves']) + ('. This would win.' if simulation['would_win'] else '. This does not win.')
            key = name
        elif name == 'observe_room':
            line = result['description']
            key = name
        elif name == 'repair_game_tool':
            if 'applied' in result:
                line = ('Applied the tested repair.' if result['applied'] else 'The repair was rejected. Source was retained.')
                line += f" Independent checks: {result['after']['passed']}/{result['after']['total']}."
            else:
                checks = result.get('independent_checks', {'passed': 0, 'total': 0})
                line = f"Inspected the game code. Independent checks: {checks['passed']}/{checks['total']}. No repair was applied."
            key = name
        elif name == 'rest':
            line = 'Rest started.'
            key = name
        elif name == 'wake_state':
            line = 'Astra is resting.' if result.get('asleep') else 'Astra is awake.'
            key = name
        elif name == 'inspect_workspace':
            line = 'Inspected the saved workspace: ' + ', '.join(i['id'] for i in result['objects']) + '.'
            if result.get('body', {}).get('live') is False:
                line += ' The 3D body is not reporting live state.'
            key = name
        else:
            return None
        latest[key] = line
    if not latest and not errors:
        return None
    lines = list(latest.values())
    if errors:
        lines.append('An action attempt failed during this turn: ' + str(errors[-1]).split('\n', 1)[0][:250])
    return '\n\n'.join(lines)
