import importlib
import json
from unittest.mock import Mock
import pytest
import activities
import daily_tools
import interests
import memory_agent
import activity_presence
from astra_tools.games import _table, memory_match


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(activities, 'PATH', tmp_path/'activities.sqlite3')
    monkeypatch.setattr(_table, 'DIR', str(tmp_path/'games'))


def test_hidden_cards_never_reach_tools_and_attempts_survive_reload():
    result = daily_tools.execute('game', {'action':'open','name':'memory_match','seed':73})
    assert 'seed 73' not in result['text'] and result['state']['seed'] is None
    state = _table.load()['state']
    view = memory_match.public(state)
    assert all(c['face'] is None for c in view['cards'])
    a = 0
    b = next(i for i,v in enumerate(state['cards']) if v != state['cards'][a])
    daily_tools.execute('game', {'action':'move','position':a+1})
    daily_tools.execute('game', {'action':'move','position':b+1})
    assert _table.load()['state']['attempts'] == 1
    _table.pause('restart')
    c = next(i for i in range(12) if i not in (a,b))
    daily_tools.execute('game', {'action':'move','position':c+1})
    view = memory_match.public(_table.load()['state'])
    assert view['cards'][a]['face'] is None and view['cards'][b]['face'] is None
    assert view['attempts'] == 1 and len(view['observations']) == 3
    assert not _table.summary()['paused']


def test_matching_can_be_won_using_only_observed_cards():
    daily_tools.execute('game', {'action':'open','name':'memory_match','seed':91})
    # A real observation-only player explores unseen positions and recalls pairs.
    for _ in range(100):
        result = daily_tools.execute('game', {'action':'status'})
        if result['state']['outcome']:
            break
        view = memory_match.public(_table.load()['state'])
        matched = {c['position'] for c in view['cards'] if c['matched']}
        seen = {o['position']:o['face'] for o in view['observations'] if o['position'] not in matched}
        visible = [c for c in view['cards'] if c['face'] and not c['matched']]
        if len(visible) == 1:
            first = visible[0]
            pick = next((p for p,face in seen.items() if p != first['position'] and face == first['face']), None)
            excluded = matched | {first['position']}
        else:
            pick = next((p for p,face in seen.items() if list(seen.values()).count(face)>1), None)
            excluded = matched
        if pick is None:
            pick = next((p for p in range(1,13) if p not in excluded and p not in seen), None)
        if pick is None:
            pick = next(p for p in range(1,13) if p not in excluded)
        daily_tools.execute('game', {'action':'move','position':pick})
    assert _table.summary()['outcome'] == 'won'
    assert _table.summary()['best_pair_attempts'] >= 6
    assert memory_match.public(_table.load()['state'])['pairs'] == 6


def test_invalid_flip_never_changes_board_or_score():
    state = memory_match.new(1)
    for command in (['flip','0'], ['flip','13'], ['flip','a'], ['reset'], ['flip','1','2']):
        with pytest.raises(_table.Illegal):
            memory_match.act(state, command)
        assert state['attempts'] == 0 and state['visible'] == []
    flipped, _, _ = memory_match.act(state, ['flip','1'])
    with pytest.raises(_table.Illegal):
        memory_match.act(flipped, ['flip','1'])


def receipt(success=True):
    return {'arguments':{'action':'calculate'}, 'tool_arguments':{'expression':'3*4'},
            'success':success,'result':{'value':12} if success else None,'error':None if success else 'failed'}


def test_interest_evidence_provenance_decay_and_free_retirement():
    item = interests.tool('propose',title='Patterns',question='Which patterns repeat?',autonomous=True)
    assert item['state']=='tentative' and item['voluntary_reviews']==0
    same = interests.tool('propose',title='PATTERNS')
    assert same['id']==item['id']
    with pytest.raises(ValueError,match='observed'):
        interests.tool('review',identity=item['id'],revision=1,reflection='I liked it',turn_id='one')
    item = interests.tool('review',identity=item['id'],revision=1,reflection='The calculation returned 12.',
        evidence_steps=[1],receipts=[receipt()],evaluation=2,state='active',autonomous=True,turn_id='one')
    with pytest.raises(ValueError,match='already reviewed'):
        interests.tool('review',identity=item['id'],revision=2,reflection='Again',evidence_steps=[1],
                       receipts=[receipt()],turn_id='one')
    assert item['voluntary_reviews']==1
    old_relevance = interests.listing(now=item['updated_at']+28*86400)[0]['recent_relevance']
    assert old_relevance == .5
    item = interests.tool('set_state',identity=item['id'],revision=2,state='retired',reflection='I choose to leave it.')
    assert item['state']=='retired' and item['observed_reviews']==1
    read = interests.tool('read',identity=item['id'])
    assert read['events'][0]['evidence'][0]['result']=={'value':12}


def test_user_directed_review_does_not_count_as_voluntary_and_failures_stay_failures():
    item=interests.tool('propose',title='Shapes')
    result=interests.tool('review',identity=item['id'],revision=1,reflection='The attempt failed.',
        evaluation=-1,evidence_steps=[1],receipts=[receipt(False)],turn_id='human',autonomous=False)
    assert result['voluntary_reviews']==0
    assert interests.tool('read',identity=item['id'])['events'][0]['evidence'][0]['success'] is False


def call(name, **args):
    return '', [{'id':name,'function':{'name':name,'arguments':json.dumps(args)}}]


def test_native_interest_project_cycle_retains_records_across_module_reload():
    model = Mock()
    ids = {}
    def choose(*args,**kwargs):
        step = model.query_tools.call_count
        if step == 1: return call('select_tools',group='interests')
        if step == 2: return call('interests',action='propose',title='Number patterns',question='What repeats?')
        if step == 3:
            ids['interest']=interests.listing()[0]['id']
            return call('calculate',expression='3*4')
        if step == 4: return call('interests',action='review',identity=ids['interest'],revision=1,
            evidence_steps=[3],reflection='3 times 4 returned 12.',evaluation=1,state='active')
        return call('finish_task')
    model.query_tools.side_effect=choose
    _, receipts=memory_agent.run(model,'Choose a small investigation.',max_rounds=8,
        daily={'schema':daily_tools.SCHEMA,'execute':daily_tools.execute,'autonomous':True,'selective_tools':True,'turn_id':'test-cycle'})
    assert any(r.get('success') and r.get('arguments',{}).get('action')=='interests' for r in receipts)
    assert interests.listing()[0]['voluntary_reviews']==1
    project=activities.create('Pattern experiment','Investigate repeatable arithmetic',notebook='Observed 3*4=12.',next_step='Test 4*4.')
    linked=interests.tool('link_project',identity=ids['interest'],revision=2,activity_id=project['id'])
    importlib.reload(interests)
    assert interests.listing()[0]['projects']==[project['id']]
    assert activities.get(project['id'])['next_step']=='Test 4*4.'
    assert linked['revision']==3


def test_interest_cannot_forge_application_evidence():
    model=Mock()
    model.query_tools.side_effect=[call('interests',action='propose',title='Forged',autonomous=True), call('finish_task')]
    _, receipts=memory_agent.run(model,'Review interests',daily={'schema':daily_tools.SCHEMA,
        'execute':daily_tools.execute,'autonomous':True})
    assert any('Unknown interest fields' in r.get('error','') for r in receipts)
    assert interests.listing()==[]


def test_presence_releases_on_error_and_human_takes_priority():
    with pytest.raises(RuntimeError):
        with activity_presence.doing('game','Playing'):
            assert activity_presence.snapshot()['current']['kind']=='game'
            with activity_presence.doing('conversation','Listening'):
                assert activity_presence.snapshot()['current']['kind']=='conversation'
            raise RuntimeError('test')
    assert activity_presence.snapshot()['current'] is None
    assert activity_presence.snapshot()['recent']['status']=='failed'


def test_live_sitting_keeps_board_and_discards_move_after_interruption():
    from astra_tools.games import _runner
    _table.open_game('memory_match', 17)
    _table.play('flip 1')
    before = _table.load()
    interrupted = [False]
    def ask(prompt):
        assert 'memory' in prompt.lower()
        interrupted[0] = True
        return 'PLAY: flip 2'
    result = _runner.run_puzzle('wordle', 999, ask, resume=True,
                                cancelled=lambda: interrupted[0])
    after = _table.load()
    assert result['outcome'] == 'paused'
    assert after['game'] == 'memory_match' and after['seed'] == 17
    assert after['state'] == before['state'] and after['moves'] == before['moves']
    assert after['paused']


def test_life_status_exposes_only_observed_cards(monkeypatch):
    from flask import Flask
    import activity_api, waking_mind
    monkeypatch.setattr(waking_mind, 'env_snapshot', lambda: {'asleep':False})
    _table.open_game('memory_match', 37)
    server = Flask(__name__)
    with server.test_request_context('/api/life/status'):
        data = activity_api.life_status().get_json()
    assert data['game']['seed'] is None
    assert all(card['face'] is None for card in data['game']['visible']['cards'])
    assert 'state' not in data['game']
    assert data['interests'] == [] and data['projects'] == []
