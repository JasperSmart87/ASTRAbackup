"""Actual ComfyTool/native Oracle/Vessel seams, with disposable artifacts only."""
import json
import os
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest


class Backend:
    base_url = 'http://fixture.invalid'
    def __init__(self, images=None, error=False):
        self.images = [b'fixture backend image bytes'] if images is None else images
        self.error = error
        self.calls = []
    def ping(self):
        return True
    def run_workflow(self, workflow, parameters):
        self.calls.append((workflow, parameters))
        return ('COMFY ERROR: fixture' if self.error else 'fixture-prompt', self.images)


@pytest.fixture
def tool(tmp_path):
    from comfy_tool import ComfyTool
    workflows = tmp_path / 'workflows'
    workflows.mkdir()
    (workflows / 'txt2img.json').write_text('{"fixture": true}', encoding='utf-8')
    llm = SimpleNamespace(query=lambda *a, **kw: 'POSITIVE: fixture intent\nNEGATIVE: none')
    instance = ComfyTool(Backend(), llm, workflow_dir=str(workflows),
                        workspace=str(tmp_path / 'workspace'), default_model='fixture-model')
    return instance


def attach_native_oracle(tool, tmp_path, monkeypatch):
    from oracle import OracleConfig, PredictiveOracle
    oracle = PredictiveOracle(cfg=OracleConfig(state_path=str(tmp_path / 'oracle.json')))
    # Record invocation but retain the complete actual comparison/persistence method.
    receipts = []
    reconcile = oracle.reconcile
    def observed(prediction, actual, **kwargs):
        receipts.append((prediction, actual, kwargs))
        return reconcile(prediction, actual, **kwargs)
    monkeypatch.setattr(oracle, 'reconcile', observed)
    tool.oracle = oracle
    return oracle, receipts


def test_generation_uses_actual_native_oracle_prediction_and_reconcile(tool, tmp_path, monkeypatch):
    oracle, receipts = attach_native_oracle(tool, tmp_path, monkeypatch)
    moods = []
    tool.affect = SimpleNamespace(nudge=lambda **channels: moods.append(channels))
    response = tool.generate('fixture intent', workflow_hint='txt2img', seed=1, describe_result=False)
    assert 'Generated 1 image' in response
    assert len(receipts) == len(oracle.history) == 1
    prediction, actual, options = receipts[0]
    assert prediction.context_key.startswith('image-')
    assert 'fixture intent' in prediction.expectation or prediction.expectation == '(no forecast)'
    assert actual == 'Saved 1 image(s).' and options == {'outcome_is_good': True}
    assert not oracle._pending
    assert (tmp_path / 'oracle.json').is_file()
    assert len(moods) == 1 and 'valence' in moods[0]
    assert len(list((tmp_path / 'workspace/images').glob('*.png'))) == 1


@pytest.mark.parametrize('images,error', [([], False), ([], True)])
def test_missing_backend_output_is_graded_failure_never_saved_memory(tool, tmp_path, monkeypatch, images, error):
    oracle, receipts = attach_native_oracle(tool, tmp_path, monkeypatch)
    tool.bridge = Backend(images, error)
    stores = []
    tool.vessel = SimpleNamespace(add_memory=lambda *a, **kw: stores.append(a))
    assert 'failed' in tool.generate('fixture', workflow_hint='txt2img', describe_result=False).lower()
    assert receipts[0][2] == {'outcome_is_good': False}
    assert not stores and not oracle._pending


def test_failed_save_is_not_success_or_memory_evidence(tool, tmp_path, monkeypatch):
    oracle, receipts = attach_native_oracle(tool, tmp_path, monkeypatch)
    monkeypatch.setattr(tool, '_save_images', lambda *a: [])
    stores = []
    tool.vessel = SimpleNamespace(add_memory=lambda *a, **kw: stores.append(a))
    response = tool.generate('fixture', workflow_hint='txt2img', describe_result=False)
    assert 'no image artifact was saved' in response
    assert receipts[0][1] == 'Saved 0 image(s).'
    assert receipts[0][2]['outcome_is_good'] is False
    assert not stores and not oracle._pending


def test_missing_template_does_not_commit_a_forecast_or_backend_action(tool, tmp_path, monkeypatch):
    oracle, receipts = attach_native_oracle(tool, tmp_path, monkeypatch)
    assert 'not found' in tool.generate('fixture', workflow_hint='missing')
    assert not oracle._pending and not receipts and not tool.bridge.calls


def test_image_receipt_is_durable_through_actual_native_vessel_add_memory(tool, tmp_path, monkeypatch):
    import memory_catalog
    from vessel import Vessel
    monkeypatch.setattr(memory_catalog, 'PATH', tmp_path / 'catalog.sqlite3')
    vessel = Vessel.__new__(Vessel)  # no Chroma client, embeddings or model construction
    vessel.cfg = SimpleNamespace(salience_initial=1.0)
    vessel.collection = None
    vessel._lock = threading.RLock()
    vessel.working_memory = []
    vessel._working_records = []
    vessel.max_working_capacity = 5
    tool.vessel = vessel
    response = tool.generate('fixture intent', workflow_hint='txt2img', seed=2, describe_result=False)
    assert 'Memory   :' in response
    records = memory_catalog.search('IMAGE GENERATION', source='vessel')
    assert len(records) == 1
    row = records[0]
    assert row['locator'] == vessel._working_records[0]['id']
    assert 'fixture intent' in row['text']
    payload = row['payload']
    assert payload['source'] == 'ComfyTool' and payload['artifact_count'] == 1
    assert payload['status'] == 'TRUE'


def test_memory_write_failure_cannot_mint_a_memory_receipt(tool):
    def unavailable(*args, **kwargs):
        raise OSError('fixture storage unavailable')
    tool.vessel = SimpleNamespace(add_memory=unavailable)
    response = tool.generate('fixture', workflow_hint='txt2img', describe_result=False)
    assert 'Generated 1 image' in response
    assert 'Memory   :' not in response


@pytest.mark.parametrize('key', ['../escape', 'nested/name', 'C:/outside', '/outside',
                               '..', 'x' * 129, 'quoted"name'])
def test_workflow_hint_and_forge_names_are_bounded(tool, key):
    assert tool._load_workflow(key) is None
    assert 'ERROR:' in tool.generate('fixture', workflow_hint=key)
    assert 'ERROR:' in tool.forge_workflow(key, '{"fixture": true}')
    assert not tool.bridge.calls
    assert sorted(Path(tool.workflow_dir).iterdir()) == [Path(tool.workflow_dir) / 'txt2img.json']


def test_manifest_cannot_redirect_workflow_outside_configured_directory(tool, tmp_path):
    outside = tmp_path / 'outside.json'
    outside.write_text('{"private": "fixture"}', encoding='utf-8')
    tool._manifest = {'workflows': {'named': {'file': '../outside.json'}}}
    assert tool._load_workflow('named') is None
    assert not tool.bridge.calls
    assert outside.read_text(encoding='utf-8') == '{"private": "fixture"}'


def test_canonical_workflow_escape_is_refused(tool, tmp_path, monkeypatch):
    path = Path(tool.workflow_dir) / 'txt2img.json'
    realpath = os.path.realpath
    def redirected(value, *args, **kwargs):
        if os.path.normcase(os.path.abspath(value)) == os.path.normcase(str(path)):
            return str(tmp_path / 'outside.json')
        return realpath(value, *args, **kwargs)
    monkeypatch.setattr(os.path, 'realpath', redirected)
    assert tool._load_workflow('txt2img') is None


def test_save_creates_new_artifacts_preserving_existing_images(tool, tmp_path):
    image = tmp_path / 'workspace/images/existing.png'
    image.write_bytes(b'actual-existing-fixture')
    first = tool._save_images([b'new1'], 'txt2img', 1, 'fixture')
    second = tool._save_images([b'new2'], 'txt2img', 1, 'fixture')
    assert first != second
    assert image.read_bytes() == b'actual-existing-fixture'
    assert Path(first[0]).read_bytes() == b'new1'
    assert Path(second[0]).read_bytes() == b'new2'


def test_factory_resolves_current_brain_omega_oracle_without_network(tmp_path, monkeypatch):
    import comfy_tool
    import comfy_bridge
    oracle = SimpleNamespace(predict=lambda *a: None)
    bridge = Backend()
    monkeypatch.setattr(comfy_bridge, 'ComfyBridge', lambda **kw: bridge)
    captured = []
    def construct(**kwargs):
        captured.append(kwargs)
        return 'fixture tool'
    monkeypatch.setattr(comfy_tool, 'ComfyTool', construct)
    brain = SimpleNamespace(llm=object(), omega=SimpleNamespace(oracle=oracle), vessel=object(),
                            affect=object(), artificer=SimpleNamespace(eyes=None))
    cfg = SimpleNamespace(comfy=SimpleNamespace(enabled=True))
    assert comfy_tool.build_comfy_tool(brain, cfg) == 'fixture tool'
    assert captured[0]['oracle'] is brain.omega
    # The actual constructor unwraps Omega into its PredictiveOracle.
    monkeypatch.undo()
    instance = comfy_tool.ComfyTool(bridge, object(), oracle=brain.omega,
                                   workspace=str(tmp_path / 'isolated'))
    assert instance.oracle is oracle
