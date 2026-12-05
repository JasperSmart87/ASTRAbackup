"""Exact operational status from receipts; creative content still comes from Astra."""


import re

# What she says when an action she tried did not work. The raw error was spoken to him (2026-09-27: "An action attempt failed during this turn:
# The local model returned no usable tool response." as the answer to his news about anime with his son): internals are not a reply.
_INTERNAL = re.compile(r"local model|no usable|tool response|tool arguments?|tool call|connection error|malformed|timed? ?out|timeout|refused|prompt \d+|input cap|context|tokens?\b|"
                       r"lm studio|status [45]\d\d|traceback|exception|json|schema|api", re.I)


def _log_hidden(error):
    """ASTRA_LOG_HIDDEN_ERROR (default on, Wren 2026-12-01): the generic failure line hides the real error from
    the chat, so the real error text is written to the log (first 600 chars). Off: nothing is logged, as before."""
    import os
    if os.environ.get('ASTRA_LOG_HIDDEN_ERROR', '1') == '0':
        return
    try:
        import log as _log
        _log.get_logger('ACTION_REPORT').warning('[HIDDEN_ERROR] ' + ' | '.join(str(error or '<empty>').split('\n'))[:600])
    except Exception:
        pass


def failure_line(error):
    """A first-person sentence for a failed action: the honest fact (it did not work, she could not finish) and no machine internals."""
    first = str(error or '').split('\n', 1)[0].strip()
    if not first or _INTERNAL.search(first):
        _log_hidden(error)   # ASTRA_LOG_HIDDEN_ERROR: the masked error goes to the log, never to her reply
        return "That did not go through on my side, so I could not finish it. Could you ask me again?"
    return "I could not finish that: " + first[:200]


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
        if name in ('create_activity', 'update_activity', 'read_activity', 'read_activity_history', 'set_activity_review'):
            verb = 'Read' if name in ('read_activity', 'read_activity_history') else ('Created' if name == 'create_activity' else 'Saved')
            if result.get('unchanged'):
                verb = 'Unchanged'
            if name == 'set_activity_review':
                verb = 'Saved review time for'
            line = f"{verb} “{result['title']}” at revision {result['revision']} ({result['state']})."
            if name == 'create_activity' and not result.get('notebook'):
                line += ' The notebook has no saved text yet.'
            if result.get('next_step'):
                line += ' Next step: ' + result['next_step']
            if result.get('restored_from'):
                line += f" Restored notebook text from revision {result['restored_from']}."
            if name in ('read_activity', 'read_activity_history') and result.get('current_revision', result['revision']) != result['revision']:
                line += f" Historical copy; current revision is {result['current_revision']}."
            if name in ('read_activity', 'read_activity_history') and result.get('notebook'):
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
        elif name == 'interests':
            item = result.get('interest', result)
            if 'interests' in result:
                line = 'Read ' + str(len(result['interests'])) + ' saved interests.'
            else:
                verb = 'Read' if args.get('action') == 'read' else 'Recorded'
                line = f"{verb} interest {item.get('title', '')!r} at revision {item.get('revision')} ({item.get('state')})."
            key = 'interest:' + str(item.get('id', 'list'))
        elif name == 'discord':
            if result.get('status') == 'queued':
                line = 'Discord action queued. Delivery has not been confirmed.'
            elif result.get('deliveries'):
                line = '\n'.join('Discord action ' + oid + ': ' + str(r.get('status', 'unknown'))
                                 + ('. ' + r['reason'] if r.get('reason') and r.get('status') == 'failed' else '.')
                                 for oid, r in result['deliveries'].items())
            elif args.get('action') == 'read':
                line = result.get('text', 'Read the local Discord mirror.')
            else:
                line = 'Discord bridge is ' + ('online.' if result.get('bridge', {}).get('alive') else 'offline.')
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
        lines.append(failure_line(errors[-1]))
    return '\n\n'.join(lines)
