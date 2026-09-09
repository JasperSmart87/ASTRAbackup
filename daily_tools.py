"""Native daily-life tools. The model chooses actions; stores verify their effects."""
import time
import base64
import hashlib
import os
from pathlib import Path
import activities
import waking_mind
from response_timing import measured


def schema(name, description, properties=None, required=()):
    return {'type': 'function', 'function': {'name': name, 'description': description,
            'parameters': {'type': 'object', 'properties': properties or {},
                           'required': list(required), 'additionalProperties': False}}}


TEXT = {'type': 'string'}
ACTIVITY_ID = {'type': 'string', 'description': 'Saved notebook ID or its unique exact title'}
SCHEMA = [
    schema('calculate', 'Evaluate arithmetic exactly before answering or saving a calculated number. Choose the expression from the task facts. Supports parentheses and + - * / // % **. Returns an exact number or fraction; does not save anything.',
           {'expression': TEXT}, ['expression']),
    schema('read_body', 'Read body state, action feedback and sources. detail command checks the final status of a saved body command without moving; supply its command_id or omit for the latest saved attempt. Other details: learning for action costs, recovery for past rest, joints or internal for readings. Read before explaining action authorship; prediction scores do not identify it.',
           {'detail':{'type':'string','enum':['summary','joints','internal','learning','recovery','command']},
            'command_id':{'type':'string','description':'For detail command: copy the exact ID from the earlier receipt. Omit to read the latest saved body command.'},
            'recovery_limit':{'type':'integer','minimum':1,'maximum':8,
                              'description':'For recovery detail: number of recent rest records. Defaults to the latest record only.'}}),
    schema('world', 'Inspect durable room objects and live body distance. attend looks at an object; approach requests movement. Inspect again to confirm. Use the palette to colour the ball only while looking at it within 0.8 metres. A saved edit needs a later rendered_revision to confirm display.',
           {'action': {'type': 'string', 'enum': ['inspect', 'attend', 'approach', 'colour']},
            'retry':{'type':'boolean','description':'Only for a deliberate new attend/approach attempt. Otherwise a repeated same command in this turn reads its existing result without dispatching again.'},
            'identity': {'type': 'string', 'enum': ['ball', 'palette']},
            'colour': {'type': 'string', 'enum': ['blue', 'green', 'red', 'yellow', 'brown', 'white']},
            'revision': {'type': 'integer', 'description': 'Required for colour: copy the current object revision from inspect, including zero.'}}, ['action']),
    schema('repair_game_tool', 'Inspect or propose a small repair to the Sokoban simulation description. A candidate is applied only if independent board checks all pass and improve the score.',
           {'action': {'type': 'string', 'enum': ['inspect', 'propose']}, 'old_text': TEXT, 'new_text': TEXT}, ['action']),
    schema('list_activities', 'Find saved notebook activities and their IDs. For past game outcomes and drawings, use search_actions.'),
    schema('read_activity', 'Read a written notebook before editing. Omit revision for current text, or supply an earlier revision to inspect history. This is not a painting canvas.',
           {'identity': ACTIVITY_ID, 'revision': {'type': 'integer',
                'description': 'Historical version only. Omit this field to read the latest state before editing or after a conflict.'}}, ['identity']),
    schema('create_activity', 'Create a durable written notebook activity. Choose a title and purpose. Returns its real ID.',
           {'title': TEXT, 'purpose': TEXT}, ['title', 'purpose']),
    schema('update_activity', 'Edit a written notebook with its current revision. Notebook is complete replacement text. Omit fields to preserve them. action restore copies notebook text and next step from restore_revision into a new revision. This does not save a painting.',
           {'identity': ACTIVITY_ID, 'revision': {'type': 'integer'},
            'action': {'type': 'string', 'enum': ['save', 'pause', 'resume', 'finish', 'restore']},
            'restore_revision': {'type': 'integer'},
            'notebook': TEXT, 'next_step': TEXT, 'outcome': TEXT}, ['identity', 'revision', 'action']),
    schema('rest', 'Start a NEW timed rest when asked or when current body readings justify recovery. Changes the timer and starts a new record. To read a past rest, use read_body detail recovery without starting another rest. This does not confirm posture or recovery; use read_body to check. A human turn wakes Astra.',
           {'minutes': {'type': 'number', 'minimum': 1, 'maximum': 120,
                        'description':'Duration in minutes. One minute is minutes=1, not 60. Use the duration requested.'}, 'reason': TEXT}, ['minutes']),
    schema('wake_state', 'Read actual rest state and expiry.'),
    schema('observe_room', 'Capture a fresh physical camera image and describe it. Required for questions about what is visible now. This is not the virtual room.',
           {'question': TEXT}, ['question']),
    schema('inspect_workspace', 'Inspect real saved objects in the virtual workspace: notebooks, easel and game table. No physical camera.'),
    schema('game', 'Use the persistent game table. plan searches for and tests a winning sequence without moving. consider lists one-step options. simulate tests supplied moves. move executes one direction. A game is won only when its actual outcome is won.',
           {'action': {'type': 'string', 'enum': ['status', 'open', 'consider', 'simulate', 'plan', 'move', 'resign', 'undo', 'reset']},
            'name': {'type': 'string', 'enum': ['sokoban', 'mastermind', 'wordle']},
            'seed': {'type': 'integer'}, 'move': TEXT,
            'moves': {'type': 'array', 'items': {'type': 'string', 'enum': ['up', 'down', 'left', 'right']}, 'maxItems': 12,
                      'description': 'For simulate: a planned sequence. No real move is executed.'},
            'direction': {'type': 'string', 'enum': ['up', 'down', 'left', 'right']}}, ['action']),
    schema('paint', 'Read, draw on or SAVE A PAINTING CANVAS. status gives commands. open args: width height title. stroke args: shape, coordinates, colour. look inspects pixels. consider args: desired colour (or flatter), desired change from 0 to 1; returns recommended wash strength. save finishes the image.',
           {'command': {'type': 'string', 'enum': ['status', 'open', 'stroke', 'look', 'consider', 'undo', 'save']},
            'args': {'type': 'array', 'items': TEXT}}, ['command']),
]


@measured('tool.execute')
def execute(name, args, speaker='', brain=None):
    if name == 'calculate':
        from calculation import calculate
        return calculate(**args)
    if name == 'read_body':
        import world_state
        if args.get('detail') == 'command':
            return world_state.read_command(args.get('command_id'))
        if 'command_id' in args:
            raise ValueError('Use detail command to read a saved command_id. No action was requested.')
        import body_sense
        import recovery_memory
        sensations = body_sense.read()
        command = getattr(brain, '_last_body_command', None) if brain else None
        if command and command.get('command_id') and command.get('target') and command.get('action'):
            command.update(world_state.command_outcome(command))
        feedback = None
        if command:
            feedback,sensations=body_sense.command_feedback(command,sensations,
                cancelled=getattr(brain,'_conversation_cancelled',None) or (lambda:False))
        if command and command.get('command_id') and command.get('target') and command.get('action'):
            command.update(world_state.command_outcome(command))
        return {'body_subject':'Astra','body_live': sensations['skeletal']['available'],
                **({'recovery_history': recovery_memory.recent(args.get('recovery_limit',1))} if args.get('detail') == 'recovery' else {}),
                'posture': sensations['skeletal'].get('posture'), 'sensations':sensations,
                'action_requested_this_turn': {k:v for k,v in command.items() if k not in ('body_before','body_feedback','body_result')} if command else None,
                'body_feedback':feedback,
                'actions': [{**event, 'deliberate_model_choice':
                             (None if event['source'] == 'unknown' else event['source'] == 'astra_choice')}
                            for event in world_state.body_history(limit=4, command_id=command.get('command_id') if command else None,
                                since=command.get('requested_at', 0) if command else 0,
                                publisher_id=sensations['skeletal'].get('publisher_id'))]
                           if sensations['skeletal'].get('available') and sensations['skeletal'].get('publisher_id') else [],
                'action_history_limit':4,
                'interpretation': 'Action source records identify the issuing system. requested or dispatched is not proof of completed motion. body_automatic means the body controller acted, not a deliberate language-model choice. unknown means no source was recorded. Prediction accuracy cannot determine who chose movement.'}
    if name == 'world':
        import world_state
        import body_sense
        args=dict(args)
        retry=args.pop('retry',False)
        if type(retry) is not bool:
            raise ValueError('retry must be true or false.')
        previous=getattr(brain,'_last_body_command',None) if brain is not None else None
        if (not retry and previous and previous.get('action')==args.get('action')
                and previous.get('target')==args.get('identity','ball')):
            previous.update(world_state.command_outcome(previous))
            feedback,_=body_sense.command_feedback(previous,body_sense.read(),cancelled=lambda:True)
            return {'queued':False,'completed':previous['movement_completed'],'reused_command':True,
                    'command':{k:v for k,v in previous.items() if k not in ('body_before','body_feedback','body_result')},
                    'completion_status':previous['completion_status'],'outcome':previous['outcome'],
                    'body_feedback':feedback,
                    'text':'No new command was sent. This is the existing attempt. Explain its result, or choose retry=true only for an intentional new attempt.'}
        before=body_sense.read() if args.get('action') in ('attend','approach') else None
        result = world_state.tool(**args)
        if brain is not None and result.get('command'):
            brain._last_body_command = {**result['command'], 'movement_completed': result.get('completed', False),
                                        'outcome': result.get('body_result', {}).get('outcome'),
                                        'completion_status':result.get('completion_status','pending'),
                                        **({'dispatched_at':result['dispatched_at']} if 'dispatched_at' in result else {}),
                                        'body_before':before}
        if before and result.get('command'):
            probe={**result['command'],'body_before':before,
                   **({'dispatched_at':result['dispatched_at']} if 'dispatched_at' in result else {})}
            # The world call already waited for the body. Do not add another wait here.
            result['body_feedback'],_=body_sense.command_feedback(probe,body_sense.read(),cancelled=lambda:True)
            if brain is not None and result['body_feedback']['status']=='observed':
                brain._last_body_command['body_feedback']=result['body_feedback']
        return result
    if name == 'repair_game_tool':
        import game_repair
        return game_repair.tool(**args)
    if name in ('game', 'paint', 'inspect_workspace'):
        return _creative(name, args, speaker, brain)
    if name == 'list_activities':
        items = activities.listing()
        permitted = {i['id'] for i in activities.listing(speaker)} if speaker else set()
        return {'activities': [{k: v for k, v in item.items() if k != 'notebook'}
                               for item in items if not item['participants'] or item['id'] in permitted]}
    if name == 'read_activity':
        current = _accessible(args['identity'], speaker)
        version = args.get('revision')
        item = _version(current['id'], version) if version is not None else current
        return dict(item, current_revision=current['revision'], previous_revision=current['revision']-1 or None,
                    snapshot_kind='historical' if item['revision'] != current['revision'] else 'current',
                    editing=('Historical snapshot. Call read_activity with identity only, no revision, before editing.'
                             if item['revision'] != current['revision'] else
                             'Current snapshot. Use this revision for an edit. Preserve fields the user did not ask to change.'))
    if name == 'create_activity':
        return activities.create(args['title'], args['purpose'], participant=speaker)
    if name == 'update_activity':
        current = _accessible(args['identity'], speaker)
        args = dict(args, identity=current['id'])
        if args.get('action') == 'restore':
            old = _version(args['identity'], args.get('restore_revision'))
            return dict(activities.change(args['identity'], args['revision'], 'save',
                                          notebook=old['notebook'], next_step=old['next_step'],
                                          actor=f"Astra: restored text from revision {old['revision']}"),
                        restored_from=old['revision'])
        args = {k: v for k, v in args.items() if k != 'restore_revision'}
        return activities.change(**args)
    if name == 'rest':
        import body_sense
        import recovery_memory
        before = body_sense.read()
        state = waking_mind.request_rest(**args)
        try:
            recording = {'recovery_record_id': recovery_memory.start(state, before)}
        except Exception as error:
            recording = {'recovery_record_error': str(error)[:160]}
        if brain is not None:
            brain._last_body_command = {
                'action':'rest','source':'astra_choice','requested_at':state['asleep_at'],
                'chosen_until':state['chosen_until'],'body_before':before,
                'completion_status':'timer_saved','movement_completed':False,
                'meaning':'Timer saved. A later body reading is needed to observe posture; full recovery is not established.',
                **recording}
        return {**state, 'renderer_request': waking_mind.renderer_rest(),
                **recording,
                'body_confirmed': False,
                'verification': 'Rest timer saved. The renderer receives it on its next body update. Use read_body to verify lying posture and measured recovery; the timer alone proves neither.'}
    if name == 'wake_state':
        waking_mind.env_sleep_tick()
        return waking_mind.env_snapshot()
    if name == 'observe_room':
        eyes = getattr(getattr(brain, 'artificer', None), 'eyes', None)
        if eyes is None:
            raise ValueError('Camera is unavailable. No current visual evidence.')
        view = eyes.snap_view(still_mean_bar=-1.0)
        captured_at = time.time()
        if not view.get('ok') or not view.get('b64'):
            raise ValueError('Camera capture failed. No current visual evidence.')
        image_bytes = base64.b64decode(view['b64'])
        image_hash = hashlib.sha256(image_bytes).hexdigest()
        evidence_dir = os.environ.get('ASTRA_CAMERA_EVIDENCE_DIR', '')
        image_path = None
        if evidence_dir:
            folder = Path(evidence_dir)
            folder.mkdir(parents=True, exist_ok=True)
            image_path = folder / (image_hash + '.jpg')
            image_path.write_bytes(image_bytes)
        description = brain.llm.vision(
            'Describe only visible evidence that answers this question. Do not infer names or unseen objects. '
            + args['question'], view['b64'], max_tokens=180)
        if not description:
            raise ValueError('Vision model unavailable. The image has not been interpreted.')
        return {'source': 'physical camera', 'captured_at': captured_at,
                'image_sha256': image_hash, 'image_path': str(image_path) if image_path else None,
                'description': description, 'kind': 'model interpretation of captured image'}
    raise ValueError('Unknown daily tool.')


def _version(identity, revision):
    if type(revision) is not int or revision < 1:
        raise ValueError('Supply a saved integer revision of at least 1.')
    for event in activities.history(identity):
        if event['revision'] == revision:
            return event['snapshot']
    raise ValueError('That notebook revision does not exist.')


def _accessible(identity, speaker):
    try:
        item = activities.get(identity)
    except ValueError:
        matches = [i for i in activities.listing() if i['title'].casefold() == str(identity).strip().casefold()]
        if len(matches) != 1:
            raise ValueError('List activities and choose an ID. A title must match exactly one notebook.')
        item = matches[0]
    if item['participants']:
        if not speaker or item['id'] not in {i['id'] for i in activities.listing(speaker)}:
            raise ValueError('This shared activity belongs to another participant. Confirm who is speaking first.')
    return item


def _creative(name, args, speaker, brain):
    from astra_tools.games import _table
    from astra_tools import brush
    if name == 'inspect_workspace':
        import proprioception
        body = proprioception.read()
        return {'source': 'saved virtual workspace; no physical-room or avatar-position claim',
                'body': {'live': bool(body.get('present')) and not body.get('stale', False),
                         'last_report_at': body.get('ts'),
                         'posture': body.get('posture') if body.get('present') else None},
                'objects': [
                    {'id': 'notebooks', 'kind': 'saved activities', 'state': execute('list_activities', {}, speaker)},
                    {'id': 'easel', 'kind': 'editable canvas', 'state': _canvas_summary(brush._load()), 'actions': ['paint']},
                    {'id': 'game_table', 'kind': 'game board', 'state': _game_summary(_table), 'actions': ['game']}]}
    if name == 'game':
        with _table._LOCK:
            action = args['action']
            if action == 'move' and ('moves' in args or ('direction' in args and 'move' in args)):
                raise ValueError('Supply one move using either direction or move, not a sequence or both fields. No move was executed.')
            if action == 'move' and 'direction' in args and args['direction'] not in ('up', 'down', 'left', 'right'):
                raise ValueError('Supply exactly one direction: up, down, left or right. No move was executed.')
            if action == 'plan' and any(key in args for key in ('moves', 'move', 'direction')):
                raise ValueError('plan searches for a new winning sequence. To test supplied moves, use action simulate. No plan was tested.')
            if action == 'consider' and any(key in args for key in ('moves', 'move', 'direction')):
                raise ValueError('consider lists the four one-step options; it does not test supplied moves. '
                                 'Use action simulate with a moves list to test your requested plan. No plan was tested.')
            if action == 'status':
                text = _table.status_text()
            elif action in ('simulate', 'plan'):
                current = _table.load()
                if not current or current['game'] != 'sokoban' or current.get('outcome'):
                    raise ValueError('Sequence simulation needs an unfinished Sokoban board.')
                from astra_tools.games import sokoban, planning
                if action == 'plan':
                    candidate = planning.find_plan(current, cancelled=getattr(brain, '_conversation_cancelled', None))
                    result = {'state': _game_summary(_table), 'board': sokoban.render(current['state']),
                              'plan': {k: v for k, v in candidate.items() if k != 'simulation'},
                              'text': 'Read-only search. The saved board has not changed. To execute a found plan, call the game function with action move and one direction from plan.moves at a time. The function name is game.'}
                    if candidate.get('simulation'):
                        result['simulation'] = candidate['simulation']
                    return result
                moves = args.get('moves', [])
                if not isinstance(moves, list) or not 1 <= len(moves) <= 12:
                    raise ValueError('Supply one to twelve directions to simulate.')
                return {'state': _game_summary(_table), 'board': sokoban.render(current['state']),
                        'simulation': planning.simulate(current, moves),
                        'text': 'Simulation only. The saved board has not changed.'}
            elif action == 'open':
                current = _table.load()
                if current and current.get('outcome') is None:
                    raise ValueError('A game is already open. Continue it or explicitly resign first.')
                text = _table.open_game(args['name'], args.get('seed'))
            elif action in ('play', 'consider', 'move', 'resign', 'undo', 'reset'):
                if not _table.load() or _table.load().get('outcome') is not None:
                    raise ValueError('No active game. Open one first.')
                count = len(_table.moves())
                command = ('move ' + args['direction']) if action == 'move' and 'direction' in args else (
                    args['move'] if action in ('move', 'play') else action)
                if action == 'move' and _table.load()['game'] == 'sokoban':
                    if command not in ('up', 'down', 'left', 'right', 'move up', 'move down', 'move left', 'move right'):
                        raise ValueError('Supply exactly one Sokoban move. No move was executed.')
                text, _ = _table.play(command)
                rows = _table.moves()
                if len(rows) <= count or rows[-1].get('outcome') == 'illegal':
                    raise ValueError(text)
            else:
                raise ValueError('Unknown game action.')
            current = _table.load()
            return {'text': text, 'state': _game_summary(_table),
                    'board': _table._module(current['game']).render(current['state']) if current else None}
    with brush.TOOL_LOCK:
        brush.VISION_CLIENT = getattr(brain, 'llm', None)
        command = args['command']
        if command not in ('status', 'open', 'stroke', 'look', 'consider', 'undo', 'save'):
            raise ValueError('Unknown paint command.')
        before = brush._load()
        if command == 'consider':
            if not before or not before.get('open'):
                raise ValueError('No canvas is open for a wash prediction.')
            if not args.get('args'):
                raise ValueError('For consider, supply args: desired colour or flatter, then desired change from 0 to 1.')
        if command == 'open' and before and before.get('open'):
            raise ValueError('A canvas is already open. Continue it or save it before opening another.')
        tokens = list(args.get('args', []))
        if command == 'stroke':
            # Native calls sometimes group coordinates as "10 20". The CLI
            # parser needs individual tokens; splitting supplies no new values.
            tokens = [word for token in tokens for word in str(token).split()]
            if tokens:
                tokens[0] = {'rectangle': 'rect', 'polygon': 'poly'}.get(tokens[0].lower(), tokens[0])
        text = brush.main([command] + tokens)
        after = brush._load()
        if command in ('open', 'stroke', 'undo', 'save') and before == after:
            raise ValueError(text[:1500])
        if command != 'status':
            text = text.split('WHAT I CAN DO NEXT:', 1)[0].rstrip()
        return {'text': text[:2500], 'canvas': _canvas_summary(after)}


def _game_summary(table):
    state = table.summary()
    if 'recorded' in state:
        state['ledger_records_all_games'] = state.pop('recorded')
    return state


def _canvas_summary(state):
    if not state:
        return None
    return dict({k: v for k, v in state.items() if k != 'strokes'},
                stroke_count=len(state.get('strokes', [])), recent_strokes=state.get('strokes', [])[-3:])
