"""Actual permission reads and writes, exclusively in temporary fixture books."""
import importlib.util
import json
from pathlib import Path
from unittest.mock import Mock

import pytest


@pytest.fixture
def permissions(monkeypatch,tmp_path):
    source=Path(__file__).resolve().parent.parent/'commissioning.py'
    spec=importlib.util.spec_from_file_location('actual_permission_boundary',source)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module,'PERMISSIONS_PATH',tmp_path/'permissions.json')
    monkeypatch.setattr(module,'_ledger',Mock())
    return module


@pytest.mark.parametrize('payload',[
    b'{broken',b'[]',b'{"sensing_camera":"false"}',b'{"sensing_microphone":1}',
    b'{"movement":null}',b'{"proactive_speech":"true"}',b'{"_cutoffs":[]}',
    b'{"_cutoffs":{"sensing_camera":true}}',b'{"_cutoffs":{"sensing_camera":NaN}}',
    b'{"unknown_metadata":Infinity}',b'\xff'])
def test_invalid_existing_book_denies_every_permission_and_refuses_replacement(permissions,payload):
    path=permissions.PERMISSIONS_PATH
    path.write_bytes(payload)
    assert not any(permissions.permissions().values())
    assert permissions.admit_observation('sensing_camera')['accepted'] is False
    assert permissions.cutoffs()=={}
    with pytest.raises(permissions.CommissioningError):
        permissions.grant('sensing_microphone',by='fixture person')
    with pytest.raises(permissions.CommissioningError):
        permissions.revoke('movement',by='fixture person')
    assert path.read_bytes()==payload
    permissions._ledger.assert_not_called()


def test_genuinely_absent_installation_keeps_native_defaults_without_write(permissions):
    assert permissions.permissions()==permissions.DEFAULT_PERMISSIONS
    assert not permissions.PERMISSIONS_PATH.exists()
    assert permissions.cutoffs()=={}
    with pytest.raises(permissions.CommissioningError):
        permissions._write({'movement':'true'})
    assert not permissions.PERMISSIONS_PATH.exists()


def test_legacy_sensing_umbrella_preserves_off_and_explicit_modality_overrides(permissions):
    permissions.PERMISSIONS_PATH.write_text(json.dumps({'sensing':False,'future_metadata':{'preserved':'yes'}}))
    result=permissions.permissions()
    assert result['sensing'] is False
    assert all(result[name] is False for name in permissions.MODALITIES)
    permissions.grant('sensing_camera',by='fixture person')
    result=permissions.permissions()
    assert result['sensing_camera'] is True and result['sensing_microphone'] is False and result['sensing'] is False
    assert json.loads(permissions.PERMISSIONS_PATH.read_text())['future_metadata']=={'preserved':'yes'}
    permissions.grant('sensing',by='fixture person')
    assert all(permissions.permissions()[name] for name in permissions.MODALITIES)


def test_valid_revocation_cutoff_and_gated_enablement_contract_survive(permissions):
    assert permissions.revoke('sensing',by='fixture person')['allowed'] is False
    result=permissions.cutoffs()
    assert set(result)==set(permissions.MODALITIES) and all(value>0 for value in result.values())
    assert permissions.enable('bounded_autonomy',by='fixture person',configuration_id='actual-config',
        gates_result={'passed':True,'configuration_id':'actual-config'})['allowed'] is True
    assert permissions.permissions()['bounded_autonomy'] is True


def test_permission_read_failure_is_closed_bounded_and_does_not_touch_book(permissions,monkeypatch,capsys):
    permissions.PERMISSIONS_PATH.write_bytes(b'{"movement":false}')
    before=permissions.PERMISSIONS_PATH.read_bytes()
    real_read=Path.read_text
    def blocked(path,*args,**kwargs):
        if path==permissions.PERMISSIONS_PATH: raise PermissionError('fixture unreadable')
        return real_read(path,*args,**kwargs)
    monkeypatch.setattr(Path,'read_text',blocked)
    monkeypatch.setattr(permissions.time,'monotonic',lambda:100.)
    for _ in range(100): assert not permissions.allowed('sensing_camera')
    assert capsys.readouterr().out.count('permission book unavailable')==1
    with pytest.raises(permissions.CommissioningError): permissions._write({'movement':True})
    assert permissions.PERMISSIONS_PATH.read_bytes()==before
