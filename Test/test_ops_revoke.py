"""Wire: Jasper's revoke command (tools/astra_ops.py revoke, ASTRA_OPS_REVOKE)."""
import importlib.util
import json
from pathlib import Path

import pytest

import commissioning
import continuity_ledger as ledger


def ops():
    path = Path(__file__).resolve().parents[1] / 'tools' / 'astra_ops.py'
    spec = importlib.util.spec_from_file_location('astra_ops_under_test', path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(commissioning, 'PERMISSIONS_PATH', tmp_path / 'permissions.json')
    monkeypatch.setattr(ledger, 'PATH', tmp_path / 'ledger.sqlite3')


def test_revoke_takes_effect_at_the_next_check_and_is_recorded(capsys):
    assert commissioning.allowed('movement') is True
    assert ops().main(['revoke', 'movement', '--reason', 'testing the kill switch']) == 0
    out = json.loads(capsys.readouterr().out)
    assert out['permission'] == 'movement' and out['allowed'] is False and out['by'] == 'jasper'
    assert commissioning.allowed('movement') is False
    assert commissioning.allowed('proactive_speech') is True


def test_revoking_sensing_cuts_every_modality_with_a_cutoff():
    assert ops().main(['revoke', 'sensing', '--reason', 'privacy']) == 0
    perms = commissioning.permissions()
    assert perms['sensing'] is False and not any(perms[m] for m in commissioning.MODALITIES)
    assert set(commissioning.cutoffs()) == set(commissioning.MODALITIES)


def test_unknown_name_and_blank_reason_change_nothing(capsys):
    assert ops().main(['revoke', 'flying', '--reason', 'x']) == 1
    assert ops().main(['revoke', 'movement', '--reason', '   ']) == 2
    assert commissioning.allowed('movement') is True


def test_switch_off_refuses(monkeypatch):
    monkeypatch.setenv('ASTRA_OPS_REVOKE', '0')
    assert ops().main(['revoke', 'movement', '--reason', 'x']) == 2
    assert commissioning.allowed('movement') is True


def test_permissions_listing_is_read_only(capsys):
    assert ops().main(['permissions']) == 0
    assert json.loads(capsys.readouterr().out)['permissions']['movement'] is True
    assert not commissioning.PERMISSIONS_PATH.exists()
