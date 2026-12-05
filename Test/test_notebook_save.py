"""ASTRA_NOTEBOOK_SAVE_FIX: her seven refused notes of 27 Oct 2026 (09:06-09:36 and 19:21-19:22 GMT),
replayed against a fresh activities store seeded like hers at the time (created + three saves, next_step '').
Off: each is refused exactly as live (baseline). On: each is saved, with plain facts in the receipt."""
import json, os, sys, time, uuid
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import activities, daily_tools, notebook_save, reappraise  # noqa: E402

CALLS = json.loads((Path(__file__).with_name('notebook_save_failing_calls.json')).read_text(encoding='utf-8'))
SEED = {'Pulse Weight and Rhythm Thresholds: A Quiet Reflection': ('f32fcfb2-d353-413b-b794-e6bb11d56484', [1344, 1639, 2317, 3028]),
        'FibPrimeGradient_5s Test Planning': ('172a59e6-f1ee-48ff-9071-432c408db38d', [755, 1685, 2517, 3198])}


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(activities, 'PATH', tmp_path / 'activities.sqlite3')
    for k in ('ASTRA_NOTEBOOK_SAVE_FIX', 'ASTRA_ACTIVITY_CHECK', 'ASTRA_COMPLETED_ACTIVITY_FACTS', 'ASTRA_FINISH_FIELDS',
              'ASTRA_ACTIVITY_ID_FIX', 'ASTRA_REAPPRAISE_WORDING', 'ASTRA_TASK_CAP'):
        monkeypatch.delenv(k, raising=False)
    now = time.time() - 3600
    with activities.database() as db:
        for title, (aid, lens) in SEED.items():
            item = {'id': aid, 'title': title, 'purpose': 'test', 'participants': [], 'state': 'active',
                    'notebook': '', 'next_step': '', 'outcome': '', 'revision': 0, 'created_at': now,
                    'updated_at': now, 'review_at': None}
            for i, n in enumerate(lens):
                item = dict(item, notebook=(chr(65 + i) * n), revision=i + 1)
                activities._store(db, item, 'created' if i == 0 else 'save', 'Astra')
    return activities


def _run(call):
    return daily_tools.execute('update_activity', dict(call['args']), '', autonomous=True)


def _aid(call):
    for title, (aid, _) in SEED.items():
        if call['args']['identity'] in (title, aid):
            return aid


@pytest.mark.parametrize('call', CALLS, ids=[c['when'][11:] for c in CALLS])
def test_off_refuses_like_live(store, call):
    with pytest.raises(ValueError) as e:
        _run(call)
    assert str(e.value).startswith('Notebook note not saved')
    assert store.get(_aid(call))['revision'] == 4          # dropped: nothing saved


@pytest.mark.parametrize('call', CALLS, ids=[c['when'][11:] for c in CALLS])
def test_on_saves_her_note(store, call, monkeypatch):
    monkeypatch.setenv('ASTRA_NOTEBOOK_SAVE_FIX', '1')
    before = store.get(_aid(call))
    out = _run(call)
    after = store.get(_aid(call))
    assert after['revision'] == 5 and out['revision'] == 5
    a = call['args']
    if a['action'] == 'append':
        assert after['notebook'] == before['notebook'].rstrip() + '\n\n' + a['notebook'].strip()
    else:
        assert after['notebook'] == a['notebook'].strip()
        assert 'revision 4' in out['note'] and 'restore_revision 4' in out['note']
    assert 'next_step field is empty and stayed the same over the last 4 saved notes' in out['note']
    assert 'Notebook note not saved' not in json.dumps(out)


def test_on_notes_are_facts_not_her_voice(store, monkeypatch):
    monkeypatch.setenv('ASTRA_NOTEBOOK_SAVE_FIX', '1')
    out = _run(CALLS[1])
    words = (' ' + out['note'].lower() + ' ').replace('.', ' ').replace(',', ' ')
    for w in (' i ', ' my ', ' me ', " i'm ", ' should ', ' must ', ' try ', ' please '):
        assert w not in words, w


def test_on_long_append_saves(store, monkeypatch):
    monkeypatch.setenv('ASTRA_NOTEBOOK_SAVE_FIX', '1')
    call = CALLS[0]
    assert len(call['args']['notebook']) > 1500
    assert _run(call)['revision'] == 5


def test_off_long_append_still_limited_when_not_stalled(store):
    # fresh activity, one save: the guard does not fire, the old 1500 limit does (unchanged off)
    it = store.create('fresh', 'p', notebook='x')
    with pytest.raises(ValueError, match='Notebook addition must be text of 1 to 1500'):
        daily_tools.execute('update_activity', {'identity': it['id'], 'revision': 1, 'action': 'append',
                                                'notebook': 'y' * 1600}, '', autonomous=True)


def test_on_other_refusals_still_say_why(store, monkeypatch):
    monkeypatch.setenv('ASTRA_NOTEBOOK_SAVE_FIX', '1')
    call = dict(CALLS[2], args=dict(CALLS[2]['args'], revision=3))
    with pytest.raises(ValueError) as e:
        _run(call)
    assert 'revision' in str(e.value).lower()


def test_on_facts_never_block(store, monkeypatch):
    monkeypatch.setenv('ASTRA_NOTEBOOK_SAVE_FIX', '1')
    real = activities.database
    calls = {'n': 0}
    def flaky():
        calls['n'] += 1
        if calls['n'] == 2:   # 1 = finding the activity, 2 = the facts read, 3 = the save
            raise RuntimeError('db busy')
        return real()
    monkeypatch.setattr(activities, 'database', flaky)
    out = _run(dict(CALLS[2], args=dict(CALLS[2]['args'], identity=_aid(CALLS[2]))))
    assert out['revision'] == 5


def test_on_no_note_when_nothing_to_say(store, monkeypatch):
    monkeypatch.setenv('ASTRA_NOTEBOOK_SAVE_FIX', '1')
    it = store.create('fresh2', 'p', notebook='x')
    out = daily_tools.execute('update_activity', {'identity': it['id'], 'revision': 1, 'action': 'append',
                                                  'notebook': 'more'}, '', autonomous=True)
    assert 'note' not in out and out['revision'] == 2


def test_on_conversation_path_unchanged(store, monkeypatch):
    monkeypatch.setenv('ASTRA_NOTEBOOK_SAVE_FIX', '1')
    out = daily_tools.execute('update_activity', dict(CALLS[2]['args']), '', autonomous=False)
    assert out['revision'] == 5 and 'note' not in out


def test_on_changing_next_step_no_stall_note(store, monkeypatch):
    monkeypatch.setenv('ASTRA_NOTEBOOK_SAVE_FIX', '1')
    out = _run(dict(CALLS[2], args=dict(CALLS[2]['args'], next_step='run the script')))
    assert 'note' not in out and store.get(_aid(CALLS[2]))['next_step'] == 'run the script'


def test_rev9_after_pause_also_refused_off_and_saved_on(store, monkeypatch):
    """Her live state now: f32fcfb2 rev5 pause then rev6-8 saves. Off: her next note there is refused too."""
    aid = SEED['Pulse Weight and Rhythm Thresholds: A Quiet Reflection'][0]
    store.change(aid, 4, 'pause')
    for r, n in ((5, 3494), (6, 4506), (7, 688)):
        store.change(aid, r, 'save', notebook='Z%d' % r * (n // 2))
    call = {'args': {'identity': aid, 'revision': 8, 'action': 'append', 'notebook': 'next note'}}
    with pytest.raises(ValueError, match='Notebook note not saved'):
        daily_tools.execute('update_activity', dict(call['args']), '', autonomous=True)
    monkeypatch.setenv('ASTRA_NOTEBOOK_SAVE_FIX', '1')
    assert daily_tools.execute('update_activity', dict(call['args']), '', autonomous=True)['revision'] == 9


def test_switch_only_1():
    for v, want in (('1', True), ('0', False), ('', False), ('true', False), ('on', False), ('yes', False)):
        os.environ['ASTRA_NOTEBOOK_SAVE_FIX'] = v
        assert notebook_save.on() is want
    del os.environ['ASTRA_NOTEBOOK_SAVE_FIX']
    assert notebook_save.on() is False
