"""Sensing enforced at the data boundary, per modality, with a cutoff; a separate research ablation at the branch's admission."""
from unittest.mock import Mock

import pytest

import commissioning as cm
import continuity_ledger as ledger
import research as rs


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(cm, 'PERMISSIONS_PATH', tmp_path / 'permissions.json')
    monkeypatch.setattr(ledger, 'PATH', tmp_path / 'ledger.sqlite3')
    monkeypatch.setattr(rs, '_SWITCH', {})
    monkeypatch.delenv('ASTRA_BRANCH_ID', raising=False)


def test_each_modality_is_its_own_switch_with_a_cutoff_and_the_umbrella_reads_them():
    p = cm.permissions()
    assert p['sensing_camera'] and p['sensing_microphone'] and p['sensing_sight'] and p['sensing'] and cm.cutoffs() == {}
    out = cm.revoke('sensing_sight', by='jasper', reason='privacy')
    assert out['cutoff'] is not None
    p = cm.permissions()
    assert p['sensing_sight'] is False and p['sensing_camera'] is True and p['sensing_microphone'] is True and p['sensing'] is False
    assert set(cm.cutoffs()) == {'sensing_sight'}
    adm = cm.admit_observation('sensing_sight')
    assert adm['accepted'] is False and adm['cutoff'] == cm.cutoffs()['sensing_sight'] and 'stay as history' in adm['note']
    assert cm.admit_observation('sensing_camera') == {'accepted': True}
    cm.grant('sensing_sight', by='jasper')
    assert cm.permissions()['sensing'] is True and cm.cutoffs() == {}
    cm.revoke('sensing', by='jasper')
    assert set(cm.cutoffs()) == set(cm.MODALITIES) and not any(cm.permissions()[m] for m in cm.MODALITIES)
    cm.grant('sensing', by='jasper')
    assert cm.permissions()['sensing'] is True
    with pytest.raises(cm.CommissioningError):
        cm.admit_observation('sensing_smell')


def test_sight_off_is_enforced_at_the_backend_boundary_and_history_keeps_its_time(monkeypatch):
    import interoception, percepts as pc
    monkeypatch.setattr(pc, '_STORE', None)
    interoception.note_sees(sees={'on': 'ball', 'things': [{'id': 'ball', 'leftOfMe': 2, 'away': 0.7}]})
    before_at = interoception._SEES_LIVE['at']
    assert pc.store().report()['estimates']['ball']['status'] == 'in_view'
    cm.revoke('sensing_sight', by='jasper')
    interoception.note_sees(sees={'on': 'lamp', 'things': [{'id': 'lamp', 'leftOfMe': 5, 'away': 1.0}]})
    interoception.note_sees(heartbeat=True)                                        # a heartbeat cannot refresh it either
    assert interoception._SEES_LIVE['at'] == before_at and interoception._SEES_LIVE['sees']['on'] == 'ball'
    assert pc.store().observe({'things': [{'id': 'lamp', 'leftOfMe': 5, 'away': 1.0}]}) == {'estimates': 0, 'skipped': 'sensing_sight is off'}
    assert 'lamp' not in pc.store().report()['estimates']
    cm.grant('sensing_sight', by='jasper')
    interoception.note_sees(sees={'on': 'lamp', 'things': [{'id': 'lamp', 'leftOfMe': 5, 'away': 1.0}]})
    assert interoception._SEES_LIVE['at'] > before_at and interoception._SEES_LIVE['sees']['on'] == 'lamp'


def test_the_sight_route_refuses_with_the_cutoff_and_the_vessel_is_told(monkeypatch):
    import app, interoception
    client = app.app.test_client()
    called = Mock()
    monkeypatch.setattr(interoception, 'note_sees', called)
    cm.revoke('sensing_sight', by='jasper')
    r = client.post('/vessel/sees', json={'sees': {'things': []}, 'at': 1.0})
    assert r.status_code == 200 and r.get_json() == {'ok': False, 'sensing': 'sight_off', 'cutoff': cm.cutoffs()['sensing_sight']}
    called.assert_not_called()
    block = app._sensing_block()
    assert block['sight'] is False and block['camera'] is True and block['microphone'] is True and 'sensing_sight' in block['cutoffs']
    cm.grant('sensing_sight', by='jasper')
    r = client.post('/vessel/sees', json={'sees': {'things': []}, 'at': 2.0})
    assert r.get_json() == {'ok': True} and called.call_count == 1


def test_camera_and_microphone_are_cut_at_their_sources_and_the_others_keep_working(monkeypatch):
    import app, eyes
    e = eyes.AstraEyes.__new__(eyes.AstraEyes)
    import threading
    e._capture_lock = threading.Lock()
    closed = Mock()
    e._close = closed
    e._snap_view = Mock(return_value={'ok': True})
    assert e.snap_view()['ok'] is True
    cm.revoke('sensing_camera', by='jasper')
    out = e.snap_view()
    assert out == {'ok': False, 'changed': False, 'diff': None, 'b64': None, 'sensing': 'camera_off'} and closed.called
    assert e._snap_view.call_count == 1                                            # no frame was read while off
    monkeypatch.setattr(app, '_MIC_OPEN', [True]); monkeypatch.setattr(app, '_EARS_MUTE_UNTIL', [0.0])
    assert app._ears_deaf() is False
    cm.revoke('sensing_microphone', by='jasper')
    assert app._ears_deaf() is True
    assert cm.permissions()['sensing_sight'] is True and cm.admit_observation('sensing_sight')['accepted'] is True
    assert cm.permissions()['movement'] is True                                   # stop and movement are untouched
    cm.grant('sensing_camera', by='jasper'); cm.grant('sensing_microphone', by='jasper')
    assert app._ears_deaf() is False and e.snap_view()['ok'] is True


def test_the_research_sight_ablation_acts_only_on_a_research_branch_at_its_admission(monkeypatch):
    import interoception, percepts as pc
    monkeypatch.setattr(pc, '_STORE', None)
    rs.ablate('sight_admission', reason='does sight reach deliberation?', owner='jasper')
    assert rs.branch_sight_ablated() is False                                       # canonical: the ablation has no effect
    interoception.note_sees(sees={'on': 'ball', 'things': [{'id': 'ball', 'leftOfMe': 2, 'away': 0.7}]})
    assert interoception._SEES_LIVE['sees']['on'] == 'ball' and cm.permissions()['sensing_sight'] is True
    monkeypatch.setenv('ASTRA_BRANCH_ID', 'research-3')
    assert rs.branch_sight_ablated() is True
    at = interoception._SEES_LIVE['at']
    interoception.note_sees(sees={'on': 'lamp', 'things': [{'id': 'lamp', 'leftOfMe': 5, 'away': 1.0}]})
    assert interoception._SEES_LIVE['sees']['on'] == 'ball' and interoception._SEES_LIVE['at'] == at
    assert pc.store().observe({'things': [{'id': 'lamp', 'leftOfMe': 5, 'away': 1.0}]})['skipped'].startswith('sight_admission ablated')
    rs.restore('sight_admission', owner='jasper')
    interoception.note_sees(sees={'on': 'lamp', 'things': [{'id': 'lamp', 'leftOfMe': 5, 'away': 1.0}]})
    assert interoception._SEES_LIVE['sees']['on'] == 'lamp'
