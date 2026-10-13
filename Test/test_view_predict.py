"""ASTRA_VIEW_PREDICT (2026-10-13): predict before a turn toward a thing, score on the next sight."""
import daily_tools
import percepts
import world_state


def _sees(things):
    return {'things': things}


def test_predict_then_score(monkeypatch):
    st = percepts.PerceptStore()
    monkeypatch.setattr(percepts, '_STORE', st)
    st.last_sees = _sees([{'id': 'ball', 'leftOfMe': 60}, {'id': 'door', 'leftOfMe': -60}])
    monkeypatch.setattr(world_state, 'tool', lambda **a: {'queued': True})
    out = daily_tools.execute('world', {'action': 'attend', 'identity': 'ball'})
    vp = out['view_prediction']
    assert vp['turn_left_deg'] == 60 and 'door' in vp['expected_to_leave'] and 'ball' in vp['expected_to_stay']
    st.observe(_sees([{'id': 'ball', 'leftOfMe': 0}]), {'left': ['door'], 'entered': []})
    assert st.predictions[-1]['scored']['hits'] == ['door']


def test_not_in_view_no_prediction(monkeypatch):
    st = percepts.PerceptStore()
    monkeypatch.setattr(percepts, '_STORE', st)
    monkeypatch.setattr(world_state, 'tool', lambda **a: {'queued': True})
    out = daily_tools.execute('world', {'action': 'attend', 'identity': 'ball'})
    assert 'view_prediction' not in out and not st.predictions


def test_switch_off(monkeypatch):
    monkeypatch.setenv('ASTRA_VIEW_PREDICT', '0')
    st = percepts.PerceptStore()
    monkeypatch.setattr(percepts, '_STORE', st)
    st.last_sees = _sees([{'id': 'ball', 'leftOfMe': 60}])
    monkeypatch.setattr(world_state, 'tool', lambda **a: {'queued': True})
    out = daily_tools.execute('world', {'action': 'attend', 'identity': 'ball'})
    assert 'view_prediction' not in out and not st.predictions
