"""Native evidence contracts on disposable state; no models, services or sends."""
import copy
import json
import os
import sys
import threading
from types import SimpleNamespace

import pytest


@pytest.fixture
def body(tmp_path, monkeypatch):
    import interoception as module
    monkeypatch.setattr(module, 'STATE_PATH', tmp_path / 'interoception.json')
    monkeypatch.setattr(module, 'ANTICIPATION_PATH', tmp_path / 'anticipation.jsonl')
    monkeypatch.setattr(module, '_last_snapshot_at', [0.0])
    monkeypatch.setattr(module, '_last_carry', [0.0])
    monkeypatch.setattr(module, '_SEES_LIVE', {})
    monkeypatch.setattr(module, '_WATCH_LIVE', {})
    monkeypatch.setattr(module, '_MIRROR_LIVE', {})
    monkeypatch.setattr(module, '_carry_forward', lambda *args: None)
    monkeypatch.setattr(module, '_note_anticipation', lambda *args: None)
    monkeypatch.setitem(sys.modules, 'body_log', SimpleNamespace(note=lambda *a, **kw: None))
    monkeypatch.setitem(sys.modules, 'qualia', SimpleNamespace(note=lambda *a, **kw: None,
                                                          name_for=lambda *a: '', report=lambda **kw: ''))
    monkeypatch.setitem(sys.modules, 'proprioception', SimpleNamespace(record=lambda *a: None,
                                                                     describe=lambda: ''))
    monkeypatch.setitem(sys.modules, 'thermal', SimpleNamespace(drain_rests=lambda: []))
    return module


CALM = {'t': 1.0, 'mode': 'social', 'caption': 'A fixture calm body',
        'intero': {'heart': 0.3, 'muscle': 0.1}}


@pytest.mark.parametrize('packet', [None, [], {'intero': []}, {'quale': 'bad'},
    {'recent': {}}, {'t': '1'}, {'t': True}, {'intero': {'heart': float('nan')}},
    {'unknown': float('inf')}, {'unknown': object()}])
def test_invalid_snapshot_cannot_write_or_refresh_liveness(body, monkeypatch, packet):
    monkeypatch.setattr(body.time, 'time', lambda: 1000.0)
    body.record(copy.deepcopy(CALM))
    before = body.STATE_PATH.read_bytes()
    monkeypatch.setattr(body.time, 'time', lambda: 1300.0)
    state = body.record(packet)
    assert not body.snapshot_is_valid(packet)
    assert state['mode'] == 'social'
    assert body.STATE_PATH.read_bytes() == before
    assert body._last_snapshot_at == [1000.0]
    assert not body.body_is_live()


def test_legacy_optional_channels_and_valid_unknown_fields_remain_accepted(body):
    assert body.snapshot_is_valid({})
    assert body.snapshot_is_valid({**CALM, 'future_channel': {'value': 1.0}})
    state = body.record(CALM)
    assert state['present'] and body.body_is_live()


def test_failed_assembly_does_not_refresh_liveness(body, monkeypatch):
    body._last_snapshot_at[0] = 1.0
    monkeypatch.setattr(body, '_record_snapshot', lambda packet: (_ for _ in ()).throw(ValueError('fixture')))
    assert body.record(CALM)['present'] is False
    assert body._last_snapshot_at == [1.0]


def test_watch_overlay_does_not_depend_on_prior_sight_sample(body, monkeypatch):
    monkeypatch.setattr(body.time, 'time', lambda: 1000.0)
    body.note_watch({'on': True, 'title': 'fixture playback'})
    assert body.read()['watch']['title'] == 'fixture playback'
    assert not body._SEES_LIVE


def test_stale_describe_does_not_assert_old_caption_or_press(body, monkeypatch):
    monkeypatch.setattr(body.time, 'time', lambda: 1000.0)
    body.record({**CALM, 'touch': {'pressing': [{'zone': 'head', 'by': 'other',
                                              'intensity': .5, 'seconds': 3}]}})
    assert 'fixture calm body' in body.describe()
    monkeypatch.setattr(body.time, 'time', lambda: 1300.0)
    description = body.describe()
    assert 'historical' in description and 'not reporting live' in description
    assert 'pressing' not in description and 'fixture calm body' not in description


def test_snapshot_and_contact_rmw_are_serialized(body, monkeypatch):
    body.record(CALM)
    ready = threading.Event()
    release = threading.Event()
    contact_finished = threading.Event()
    real_read = body.read
    first = [True]
    def held_read():
        state = real_read()
        if threading.current_thread().name == 'snapshot' and first[0]:
            first[0] = False
            ready.set()
            assert release.wait(3)
        return state
    monkeypatch.setattr(body, 'read', held_read)
    snapshot = threading.Thread(name='snapshot', target=lambda: body.record({**CALM, 't': 2.0}))
    contact = threading.Thread(target=lambda: (body.note_contact('head_pat', zone='head'),
                                              contact_finished.set()))
    snapshot.start()
    assert ready.wait(3)
    contact.start()
    try:
        assert not contact_finished.wait(.05), 'contact must await full snapshot transaction'
    finally:
        release.set()
    snapshot.join(3)
    contact.join(3)
    assert not snapshot.is_alive() and not contact.is_alive()
    state = real_read()
    assert len(state['history']) == 2
    assert state['contacts'][-1]['kind'] == 'head_pat'


def test_literature_deadline_is_not_an_empty_search_result(monkeypatch):
    import literature
    monkeypatch.setattr(literature, 'translate', lambda *a, **kw: 'fixture query')
    def search(query, limit, status):
        status.update(timeout=True)
        return []
    monkeypatch.setattr(literature, 'search', search)
    result = literature.ask('fixture question')
    assert result['timeout'] is True
    text = literature.format_for_prompt(result)
    assert 'deadline' in text and 'No complete search result' in text
    assert 'indexes answered' not in text and 'hold no paper' not in text


def test_literature_abstracts_preserve_citation_markers_without_claiming_full_page():
    import literature
    result = {'papers': [{'title': 'Fixture paper', 'abstract': 'An abstract only',
                          'url': 'https://example.invalid/paper'}]}
    text = literature.format_as_search(result)
    assert '--- SEARCH SNIPPETS ---' in text
    assert '=== SOURCE: https://example.invalid/paper ===' in text
    assert '--- ABSTRACT EXCERPTS ---' in text
    assert 'FULL PAGE CONTENT' not in text


@pytest.fixture
def coder(tmp_path):
    from coder import Coder
    cortex = Coder(SimpleNamespace())
    cortex.base = str(tmp_path)
    (tmp_path / 'astra_workspace').mkdir()
    (tmp_path / 'astra_tools').mkdir()
    (tmp_path / 'astra_archives').mkdir()
    return cortex


@pytest.mark.parametrize('relative', ['node_modules/f.py', 'NoDe_MoDuLeS/f.py',
    '.venv/f.py', 'private.exe', 'private.dat', 'TRAITS.JSON'])
def test_native_coder_exact_paths_apply_same_forbidden_policy_as_inventory(coder, relative):
    path = __import__('pathlib').Path(coder.base) / 'astra_workspace' / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('fixture', encoding='utf-8')
    assert coder._resolve(relative) is None
    assert coder._resolve(relative, search_executable=True) is None
    assert str(path) not in list(coder._iter_files('*'))


def test_native_coder_preserves_executable_fallback_and_exact_read_precedence(coder):
    base = __import__('pathlib').Path(coder.base)
    experiments = base / 'astra_workspace' / 'paper' / 'experiments'
    experiments.mkdir(parents=True)
    path = experiments / 'exp_fixture.py'
    path.write_text('print(1)', encoding='utf-8')
    assert coder._resolve('../exp_fixture.py', search_executable=True) == str(path)
    assert coder._resolve('paper/experiments/exp_fixture') == str(path)
    assert coder._resolve('../exp_fixture.py') is None


def test_native_coder_rejects_canonical_escape_for_exact_and_fallback(coder, tmp_path, monkeypatch):
    path = tmp_path / 'astra_tools' / 'escaped.py'
    path.write_text('fixture', encoding='utf-8')
    outside = tmp_path.parent / 'private-external.py'
    original = os.path.realpath
    def realpath(value, *a, **kw):
        if os.path.normcase(os.path.abspath(value)) == os.path.normcase(str(path)):
            return str(outside)
        return original(value, *a, **kw)
    monkeypatch.setattr(os.path, 'realpath', realpath)
    assert coder._resolve('astra_tools/escaped.py') is None
    assert coder._resolve('escaped.py', search_executable=True) is None
    assert 'escaped.py' not in coder._list_astra_tools_inventory()


def make_mirror(tmp_path):
    from mirror import SelfModel, SelfModelConfig
    model = SelfModel(cfg=SelfModelConfig(state_path=str(tmp_path / 'mirror.json'),
                                        persistent_window=4, persistent_threshold=.3))
    for i in range(8):
        prediction = model.predict_self(f'fixture-{i}', situation={})
        model.reconcile_self(prediction, actual_arm='UNEXPECTED', actual_verb='WHISPER',
                             actual_reward=1.0 if prediction.predicted_reward < .5 else 0.0)
    return model


def test_dashboard_mirror_peeks_leave_research_question_for_active_cycle(tmp_path):
    from flask import Flask
    from glassmind import init_glassmind
    model = make_mirror(tmp_path)
    before = (tmp_path / 'mirror.json').read_bytes()
    app = Flask(__name__)
    init_glassmind(app, lambda: SimpleNamespace(omega=SimpleNamespace(mirror=model)))
    client = app.test_client()
    question = client.get('/omega/mirror').get_json()['meta_question']
    assert question in client.get('/omega/mirror.html').get_data(as_text=True)
    assert (tmp_path / 'mirror.json').read_bytes() == before
    assert not model._meta_questions_emitted
    assert model.meta_question() == question
    assert model.meta_question() is None


def test_omega_introspect_uses_non_consuming_mirror_contract(tmp_path, monkeypatch):
    import omega as module
    model = make_mirror(tmp_path)
    before = (tmp_path / 'mirror.json').read_bytes()
    facade = module.Omega.__new__(module.Omega)
    facade.oracle = SimpleNamespace(introspect=lambda: {})
    facade.exploration_pressure = lambda: .2
    facade.source_ledger = SimpleNamespace(snapshot=lambda: {})
    facade.values = None
    facade.mirror = model
    # This unrelated optional panel must not read the lived traits book.
    monkeypatch.setattr(os.path, 'exists', lambda path: False)
    question = facade.introspect()['self_meta_question']
    assert (tmp_path / 'mirror.json').read_bytes() == before
    assert model.meta_question() == question


@pytest.mark.parametrize('corrupt', [False, True])
def test_paper_dashboard_never_creates_or_repairs_books(tmp_path, corrupt):
    from flask import Flask
    from glassmind import init_glassmind
    workspace = tmp_path / 'workspace'
    if corrupt:
        paper = workspace / 'paper'
        paper.mkdir(parents=True)
        (paper / 'claims.json').write_text('{broken', encoding='utf-8')
    before = {str(p.relative_to(tmp_path)): p.read_bytes() for p in tmp_path.rglob('*') if p.is_file()}
    app = Flask(__name__)
    sub = SimpleNamespace(brain=SimpleNamespace(artificer=SimpleNamespace(workspace=str(workspace))))
    init_glassmind(app, lambda: sub)
    client = app.test_client()
    client.get('/omega/paper')
    client.get('/omega/paper.html')
    assert {str(p.relative_to(tmp_path)): p.read_bytes() for p in tmp_path.rglob('*') if p.is_file()} == before
    if not corrupt:
        assert not workspace.exists()


def test_paper_dashboard_renders_real_validated_fixture_without_writes(tmp_path):
    from flask import Flask
    from glassmind import init_glassmind
    paper = tmp_path / 'paper'
    paper.mkdir()
    data = {'question': 'Fixture question?', 'claims': [{'id': 'C1', 'text': 'Fixture claim',
             'status': 'hypothesis', 'confidence': .5, 'section': 'Findings'}], 'sections': {}, 'limitations': []}
    (paper / 'claims.json').write_text(json.dumps(data), encoding='utf-8')
    before = (paper / 'claims.json').read_bytes()
    app = Flask(__name__)
    sub = SimpleNamespace(brain=SimpleNamespace(artificer=SimpleNamespace(workspace=str(tmp_path))))
    init_glassmind(app, lambda: sub)
    response = app.test_client().get('/omega/paper').get_json()
    assert response['question'] == 'Fixture question?'
    assert 'Fixture claim' in response['markdown']
    assert response['claims'] == data['claims']
    assert (paper / 'claims.json').read_bytes() == before
    assert sorted(p.name for p in paper.iterdir()) == ['claims.json']


@pytest.mark.parametrize('store_fails', [False, True])
def test_loom_reports_only_concepts_accepted_by_memory_store(tmp_path, monkeypatch, store_fails):
    from loom import Loom, LoomConfig, Concept
    stored = []
    def add_memory(text, **metadata):
        if store_fails:
            raise OSError('fixture storage failure')
        stored.append((text, metadata))
    loom = Loom(SimpleNamespace(add_memory=add_memory), lambda *a, **kw: 'fixture',
                LoomConfig(min_cluster_size=2), lessons_path=str(tmp_path / 'lessons.txt'))
    concept = Concept(statement='Fixture concept', episode_ids=['a', 'b'], size=2)
    monkeypatch.setattr(loom, '_pull_episodes', lambda: [{'id': 'a'}, {'id': 'b'}])
    monkeypatch.setattr(loom, '_cluster', lambda episodes: [episodes])
    monkeypatch.setattr(loom, '_distil', lambda cluster: concept)
    for method in ('_scan_lessons_for_self_improve', '_scan_for_test_gaps', '_scan_for_eval_ownership'):
        monkeypatch.setattr(loom, method, lambda: None)
    result = loom.weave()
    assert result == ([] if store_fails else [concept])
    if stored:
        assert stored[0][1]['episode_ids'] == 'a,b'


@pytest.mark.parametrize('delta', [None, '0', True, float('nan'), float('inf'), -1.0, 0.0])
def test_loom_ownership_counts_only_explicit_finite_success_measurements(tmp_path, monkeypatch, delta):
    from loom import Loom
    tools = tmp_path / 'tools'
    tools.mkdir()
    rows = [{'target_file': 'fixture.py'} for _ in range(10)]
    if delta is not None:
        for row in rows:
            row['delta'] = delta
    (tools / 'self_mod_history.json').write_text(json.dumps(rows), encoding='utf-8')
    stored = []
    monkeypatch.setitem(sys.modules, 'self_eval', SimpleNamespace(_load_astra_extensions=lambda: {}))
    loom = Loom(SimpleNamespace(add_memory=lambda text, **kw: stored.append(text)),
                lambda *a, **kw: '', lessons_path=str(tmp_path / 'lessons.txt'))
    loom._scan_for_eval_ownership()
    assert len(stored) == (1 if delta == 0.0 and not isinstance(delta, bool) else 0)
