"""Activity routes share the existing local-operator boundary."""
from flask import jsonify, render_template, request, Response
from people_api import blueprint
import activities


@blueprint.get('/life')
def life_page():
    return render_template('life.html')


@blueprint.get('/api/life/status')
def life_status():
    import activity_presence
    import interests
    import waking_mind
    from astra_tools.games import _table
    table = _table.load()
    game = _table.summary()
    if table:
        module = _table._module(table['game'])
        game['board'] = module.render(table['state'])
        if table['game'] == 'memory_match':
            game['visible'] = module.public(table['state'])
    return jsonify(presence=activity_presence.snapshot(), interests=interests.listing(),
                   projects=[a for a in activities.listing() if not a.get('participants')],
                   game=game, rest=waking_mind.env_snapshot())


@blueprint.get('/api/world')
def world_get():
    import world_state
    return jsonify(world_state.snapshot())


@blueprint.get('/api/body/actions')
def body_action_history():
    import world_state
    return jsonify(actions=world_state.body_history(20))


@blueprint.post('/api/world/body')
def world_body():
    import world_state
    import body_telemetry
    _,admission=body_telemetry.record_owned(request.get_json(),world_state.observe)
    return jsonify(ok=admission['accepted'],body_feed=admission)


@blueprint.get('/api/daily/status')
def daily_status():
    import waking_mind
    import turn_journal
    import action_report
    import activity_review
    import commissioning
    turns = turn_journal.recent(10)
    for turn in turns:
        turn['action_status'] = action_report.describe(turn['receipts']) or 'No daily action was recorded.'
    return jsonify(rest=waking_mind.env_snapshot(), turns=turns,
                   activity_reviews=activity_review.recent(),
                   activity_review_permitted=commissioning.allowed('bounded_autonomy'))


@blueprint.get('/activities')
def activities_page():
    return render_template('activities.html')


@blueprint.get('/api/activities')
def activity_list():
    return jsonify(activities=activities.listing(request.args.get('participant', '')))


@blueprint.post('/api/activities')
def activity_create():
    data = request.get_json()
    return jsonify(activities.create(data.get('title'), data.get('purpose'),
                                      data.get('participant', ''), actor='local operator',
                                      notebook=data.get('notebook', ''), next_step=data.get('next_step', ''),
                                      review_after_minutes=data.get('review_after_minutes'))), 201


@blueprint.get('/api/activities/<identity>')
def activity_get(identity):
    return jsonify(activities.get(identity))


@blueprint.post('/api/activities/<identity>')
def activity_change(identity):
    data = request.get_json()
    return jsonify(activities.change(identity, data.get('revision'), data.get('action'),
                   data.get('notebook'), data.get('next_step'), data.get('outcome', ''),
                   actor='local operator', review_after_minutes=data.get('review_after_minutes')))


@blueprint.get('/api/activities/<identity>/history')
def activity_history(identity):
    return jsonify(events=activities.history(identity))


@blueprint.get('/api/activities/<identity>/evidence')
def activity_evidence(identity):
    import activity_evidence as evidence
    return jsonify(evidence.trace(identity))


@blueprint.get('/api/activities/<identity>/notebook')
def activity_notebook(identity):
    item = activities.get(identity)
    return Response('# '+item['title']+'\n\n'+item['notebook']+'\n', mimetype='text/markdown',
                    headers={'Content-Disposition': 'attachment; filename="notebook.md"',
                             'Cache-Control': 'no-store'})
