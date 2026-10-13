"""Offline regressions: all records and generated work live in tmp_path."""
import builtins
import concurrent.futures
import json
import os
import runpy
import threading
import time
from pathlib import Path

import pytest


def deny_read(monkeypatch, target):
    original = builtins.open
    def guarded(path, mode='r', *args, **kwargs):
        if os.path.abspath(os.fspath(path)) == os.path.abspath(os.fspath(target)) and 'r' in mode:
            raise PermissionError('fixture locked existing evidence')
        return original(path, mode, *args, **kwargs)
    monkeypatch.setattr(builtins, 'open', guarded)


def jsonl(path, rows):
    path.write_text(''.join(json.dumps(row) + '\n' for row in rows), encoding='utf-8')


def test_adapter_read_failure_preserves_existing(monkeypatch, tmp_path):
    from adapter_ledger_io import AdapterLedger
    path = tmp_path / 'ledger.jsonl'
    path.write_text('{"revoked": true, "adapter": "old"}\n', encoding='utf-8')
    before = path.read_bytes()
    deny_read(monkeypatch, path)
    with pytest.raises(OSError):
        AdapterLedger(str(path)).record({'adapter': 'new', 'pending': True})
    assert path.read_bytes() == before


def test_adapter_invalid_encoding_is_not_replaced(tmp_path):
    from adapter_ledger_io import AdapterLedger
    path = tmp_path / 'ledger.jsonl'
    path.write_bytes(b'{"note": "\xff"}\n')
    before = path.read_bytes()
    with pytest.raises(UnicodeError):
        AdapterLedger(str(path)).record({'adapter': 'new'})
    assert path.read_bytes() == before


def test_adapter_two_instances_preserve_concurrent_records(tmp_path):
    from adapter_ledger_io import AdapterLedger
    path = tmp_path / 'ledger.jsonl'
    ledgers = [AdapterLedger(str(path)), AdapterLedger(str(path))]
    def append(i):
        ledgers[i % 2].record({'id': i})
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(append, range(60)))
    assert sorted(json.loads(line)['id'] for line in path.read_text().splitlines()) == list(range(60))


@pytest.fixture
def body_files(monkeypatch, tmp_path):
    import body_log as bl
    import body_digest as bd
    monkeypatch.setattr(bl, 'LOG_PATH', str(tmp_path / 'body.jsonl'))
    monkeypatch.setattr(bd, 'PATH', str(tmp_path / 'digest.jsonl'))
    monkeypatch.setattr(bl, '_last_trim', [0.0])
    monkeypatch.setattr(bl, '_last_note', [0.0])
    monkeypatch.setattr(bl, '_peak_pleasure', [None])
    monkeypatch.setattr(bl, '_pending_events', [])
    monkeypatch.setattr(bl, '_pending_arrived', [])
    monkeypatch.setattr(bl, '_pending_counts', {})
    return bl, bd


def test_digest_read_failure_preserves_existing(body_files, monkeypatch):
    bl, bd = body_files
    bd.fold_in([{'ts': time.time() - 200000, 'arousal': .3}])
    path = Path(bd.PATH)
    before = path.read_bytes()
    deny_read(monkeypatch, path)
    with pytest.raises(OSError):
        bd.fold_in([{'ts': time.time(), 'arousal': .4}])
    assert path.read_bytes() == before


def test_digest_corrupt_archive_is_held(body_files):
    bl, bd = body_files
    path = Path(bd.PATH)
    path.write_text('not valid json\n', encoding='utf-8')
    with pytest.raises(ValueError):
        bd.fold_in([{'ts': time.time(), 'arousal': .4}])
    assert path.read_text() == 'not valid json\n'


def test_digest_fold_is_idempotent_for_new_rows(body_files):
    bl, bd = body_files
    rows = [{'ts': time.time(), 'arousal': .3, 'events': ['touch']}]
    bd.fold_in(rows)
    bd.fold_in(rows)
    result = next(iter(bd.read_all().values()))
    assert result['rows'] == 1
    assert result['num']['arousal']['n'] == 1
    assert result['felt']['touch'] == 1


def test_legacy_digest_totals_are_preserved(body_files):
    bl, bd = body_files
    now = time.time()
    old = bd._blank(bd._day_of(now))
    bd._fold_row(old, {'ts': now - 60, 'arousal': .2})
    jsonl(Path(bd.PATH), [old])
    row = {'ts': now, 'arousal': .4}
    bd.fold_in([row])
    bd.fold_in([row])
    result = next(iter(bd.read_all().values()))
    assert result['rows'] == 2
    assert result['num']['arousal']['sum'] == pytest.approx(.6)


def test_trim_retry_does_not_double_fold_after_replace_failure(body_files, monkeypatch):
    bl, bd = body_files
    now = time.time()
    jsonl(Path(bl.LOG_PATH), [{'ts': now - 200000, 'arousal': .2}, {'ts': now, 'arousal': .4}])
    before = Path(bl.LOG_PATH).read_bytes()
    original = bl.os.replace
    def refuse_raw(source, target):
        if str(target) == bl.LOG_PATH:
            raise PermissionError('fixture raw replacement failure')
        return original(source, target)
    with monkeypatch.context() as patch:
        patch.setattr(bl.os, 'replace', refuse_raw)
        bl._trim(now)
    assert Path(bl.LOG_PATH).read_bytes() == before
    bl._last_trim[0] = 0
    bl._trim(now + 1)
    assert len(Path(bl.LOG_PATH).read_text().splitlines()) == 1
    assert bd.stats()['rows'] == 1


def test_partial_raw_read_does_not_trim_evidence(body_files, monkeypatch):
    bl, bd = body_files
    now = time.time()
    rows = [{'ts': now - 200000, 'arousal': .2}, {'ts': now, 'arousal': .4}]
    jsonl(Path(bl.LOG_PATH), rows)
    before = Path(bl.LOG_PATH).read_bytes()
    original = builtins.open
    class BrokenRead:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def __iter__(self):
            yield json.dumps(rows[0]) + '\n'
            raise OSError('fixture interrupted midway')
    def partial(path, mode='r', *args, **kwargs):
        if str(path) == bl.LOG_PATH and mode == 'r': return BrokenRead()
        return original(path, mode, *args, **kwargs)
    monkeypatch.setattr(builtins, 'open', partial)
    bl._trim(now)
    assert Path(bl.LOG_PATH).read_bytes() == before
    assert not Path(bd.PATH).exists()


def test_body_append_failure_keeps_pending_events(body_files, monkeypatch):
    bl, bd = body_files
    original = builtins.open
    def refuse(path, mode='r', *args, **kwargs):
        if str(path) == bl.LOG_PATH and mode == 'a': raise PermissionError('fixture append refused')
        return original(path, mode, *args, **kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(builtins, 'open', refuse)
        assert not bl.note({'intero': {'pleasure': .8}}, events=['noticed touch'])
    assert bl.note({'intero': {'pleasure': .1}})
    result = json.loads(Path(bl.LOG_PATH).read_text().splitlines()[0])
    assert result['events'] == ['noticed touch']
    assert result['pleasurePeak'] == .8


@pytest.fixture
def registry(monkeypatch):
    import action_registry as ar
    monkeypatch.setattr(ar, '_STATE', {'actions': [], 'at': 0., 'thing_ids': [], 'things_at': 0., 'things': []})
    monkeypatch.setenv('ASTRA_ACTION_REGISTRY', '1')
    return ar


def test_empty_action_declaration_clears_prior_capabilities(registry):
    registry.note(actions=[{'name': 'take', 'op': 'take', 'params': {'id': {'type': 'thing_id'}}}])
    registry.note(actions=None)
    assert registry.live()
    registry.note(actions=[])
    assert not registry.live()


def test_fresh_empty_sight_refuses_named_target(registry):
    registry.note(actions=[{'name': 'take', 'op': 'take', 'params': {'id': {'type': 'thing_id'}}}], things=[])
    operation, reason = registry.dispatch(['take', 'missing'])
    assert operation is None and 'nothing' in reason
    registry._STATE['things_at'] = time.time() - 21
    assert registry.dispatch(['take', 'missing']) == ({'op': 'take', 'id': 'missing'}, None)


def test_observation_retains_familiarity_without_execution_credit(monkeypatch, tmp_path):
    import skills as sk
    monkeypatch.setattr(sk, 'PATH', str(tmp_path / 'skills.json'))
    monkeypatch.setattr(sk, '_ROOT', str(tmp_path))
    for i in range(10):
        result = sk.observe_how('The speaker waits then talks with chat', title='Stream', sitting_id=str(i))
    rec = sk.get('wait_then_speak')
    assert result['how'] == 'wait_then_speak'
    assert rec['n_try'] == rec['n_ok'] == 0
    assert rec['stage'] == 'cognitive' and rec['contents'] == []
    assert rec['n_observed'] == 10 and len(rec['observed_contents']) == 10
    assert sk.replay() == 'replay: no practised skill yet'
    sk.observe_method('wait_then_speak', 'executed-A', ok=True)
    sk.observe_method('wait_then_speak', 'executed-B', ok=True)
    assert sk.get('wait_then_speak')['stage'] == 'associative'


def test_generated_goal_driver_persists_cycle_in_temporary_workspace(tmp_path, capsys):
    from goal_mode import GoalMode
    goal = GoalMode(str(tmp_path))
    goal.start('Measure the fixture hypothesis')
    # Only this reviewed static template runs; no archived/generated model code.
    module = runpy.run_path(goal.driver_path, run_name='fixture_goal_driver')
    assert module['main']() == 0
    assert json.loads(Path(goal.agenda_path).read_text())['cycles'] == 1
    assert 'NEXT COMMAND: HYPOTHESIZE:' in capsys.readouterr().out


@pytest.fixture
def watch_files(monkeypatch, tmp_path):
    import watch_memory as wm
    import watch_timeline as wt
    import skills as sk
    monkeypatch.setattr(wm, 'EVENTS_PATH', str(tmp_path / 'events.jsonl'))
    monkeypatch.setattr(wm, 'LIVE_PATH', str(tmp_path / 'live.json'))
    monkeypatch.setattr(wm, '_session', None)
    monkeypatch.setattr(sk, 'observe_how', lambda *a, **kw: {})
    monkeypatch.setattr(wt, 'read', lambda *a, **kw: {'total_events': 0})
    return wm


def test_populated_session_reopen_is_reentrant_and_archives(watch_files, monkeypatch):
    wm = watch_files
    # Bounded proof avoids leaving a deadlocked worker behind on the old source.
    assert wm._lock.acquire(timeout=.5)
    try:
        acquired_twice = wm._lock.acquire(timeout=.1)
        if acquired_twice: wm._lock.release()
    finally:
        wm._lock.release()
    assert acquired_twice, 'start -> _update_video_entry reacquires this lock'
    first = wm.start('Specific fixture video - YouTube')
    assert wm.note('First fixture frame')
    second = wm.start('Another fixture video - YouTube')
    assert second['id'] != first['id']
    saved = [json.loads(line) for line in Path(wm.EVENTS_PATH).read_text().splitlines()]
    assert saved[0]['id'] == first['id']
    assert wm.video_entries()[0]['latest_session_id'] == first['id']


def test_watch_archive_read_failure_keeps_prior_entries(watch_files, monkeypatch):
    wm = watch_files
    event = {'id': 'first', 'title': 'First fixture video', 'started': 1., 'ended': 2.}
    wm._update_video_entry(event)
    path = Path(wm._video_entries_path())
    before = path.read_bytes()
    deny_read(monkeypatch, path)
    with pytest.raises(OSError):
        wm._update_video_entry({'id': 'second', 'title': 'Second fixture video', 'started': 3., 'ended': 4.})
    assert path.read_bytes() == before


def test_watch_corrupt_archive_is_held(watch_files):
    wm = watch_files
    path = Path(wm._video_entries_path())
    path.write_text('broken archive row\n', encoding='utf-8')
    with pytest.raises(ValueError):
        wm._update_video_entry({'id': 'second', 'title': 'Second fixture video', 'started': 3., 'ended': 4.})
    assert path.read_text() == 'broken archive row\n'


def test_body_trim_and_append_are_one_transaction(body_files, monkeypatch):
    bl, bd = body_files
    now = time.time()
    jsonl(Path(bl.LOG_PATH), [{'ts': now - 200000, 'arousal': .2}])
    folding = threading.Event()
    allow_finish = threading.Event()
    original = bd.fold_in
    def slow_fold(rows):
        folding.set()
        assert allow_finish.wait(2), 'fixture release was not signaled'
        return original(rows)
    monkeypatch.setattr(bd, 'fold_in', slow_fold)
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        trim = pool.submit(bl._trim, now)
        assert folding.wait(2)
        note = pool.submit(bl.note, {'arousal': .4}, ['new event'])
        try:
            time.sleep(.05)
            assert not note.done(), 'append must wait for trim replacement'
        finally:
            allow_finish.set()
        trim.result(timeout=2)
        assert note.result(timeout=2)
    saved = [json.loads(line) for line in Path(bl.LOG_PATH).read_text().splitlines()]
    assert len(saved) == 1 and saved[0]['arousal'] == .4
    assert saved[0]['events'] == ['new event']
    assert bd.stats()['rows'] == 1


def test_concurrent_digest_folds_retain_all_rows(body_files):
    bl, bd = body_files
    now = time.time()
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(lambda i: bd.fold_in([{'ts': now + i, 'arousal': i / 100}]), range(30)))
    result = next(iter(bd.read_all().values()))
    assert result['rows'] == 30
    assert result['num']['arousal']['sum'] == pytest.approx(4.35)


def test_generated_goal_driver_retries_only_bounded_replace(tmp_path, monkeypatch):
    from goal_mode import GoalMode
    goal = GoalMode(str(tmp_path))
    goal.start('Fixture retry goal')
    module = runpy.run_path(goal.driver_path, run_name='fixture_goal_driver')
    original = os.replace
    attempts = []
    def temporarily_locked(source, target):
        attempts.append(str(target))
        if len(attempts) < 3:
            raise PermissionError('fixture brief lock')
        return original(source, target)
    monkeypatch.setattr(module['os'], 'replace', temporarily_locked)
    assert module['main']() == 0
    assert len(attempts) == 3
    assert json.loads(Path(goal.agenda_path).read_text())['cycles'] == 1


def test_completed_speech_admission_familiarity_and_dedup(monkeypatch, tmp_path):
    import skills as sk
    monkeypatch.setattr(sk, 'PATH', str(tmp_path / 'skills.json'))
    monkeypatch.setattr(sk, '_ROOT', str(tmp_path))
    text = 'A short sentence.'
    receipt = {'delivery_id': 'playback-1', 'delivery_status': 'finished',
               'finished': True, 'seconds': 2.3, 'text': text}
    assert sk.observe_completed_speech(text, receipt)['accepted']
    assert sk.get('speak_short')['n_ok'] == 0
    assert sk.get('speak_short')['n_observed'] == 1
    assert sk.observe_completed_speech(text, receipt, attempted=True)['duplicate']
    sk.try_skill('speak_short')
    open_attempt = sk.get('speak_short')['_open']
    receipt['delivery_id'] = 'playback-2'
    assert sk.observe_completed_speech(text, receipt, attempted=True)['executed_attempt']
    rec = sk.get('speak_short')
    assert rec['n_ok'] == 1 and rec['n_try'] == 2
    assert rec['_open'] == open_attempt
    long = 'a' * 221
    receipt.update(delivery_id='playback-3', text=long)
    assert not sk.observe_completed_speech(long, receipt, attempted=True)['short']
    assert sk.get('speak_short')['n_ok'] == 1 and sk.get('speak_short')['n_try'] == 3


@pytest.mark.parametrize('change', [
    {'delivery_id': ''}, {'delivery_status': 'cancelled'}, {'finished': False},
    {'seconds': 0}, {'seconds': float('nan')}, {'seconds': True}, {'text': 'stale text'},
])
def test_unverified_speech_never_gets_skill_credit(monkeypatch, tmp_path, change):
    import skills as sk
    monkeypatch.setattr(sk, 'PATH', str(tmp_path / 'skills.json'))
    monkeypatch.setattr(sk, '_ROOT', str(tmp_path))
    receipt = {'delivery_id': 'fresh-id', 'delivery_status': 'finished',
               'finished': True, 'seconds': 2.3, 'text': 'Actual sentence.'}
    receipt.update(change)
    assert not sk.observe_completed_speech('Actual sentence.', receipt, attempted=True)['accepted']
    assert sk.get('speak_short')['n_ok'] == sk.get('speak_short')['n_try'] == 0
    assert not Path(sk.PATH).exists()


def test_speech_receipt_and_credit_commit_in_one_write(monkeypatch, tmp_path):
    import skills as sk
    monkeypatch.setattr(sk, 'PATH', str(tmp_path / 'skills.json'))
    monkeypatch.setattr(sk, '_ROOT', str(tmp_path))
    original = sk._save
    writes = []
    def single_save(data, **kwargs):
        writes.append(data)
        if len(writes) > 1:
            return None  # fixture second-save failure mirrors old swallowed IO
        return original(data, **kwargs)
    monkeypatch.setattr(sk, '_save', single_save)
    receipt = {'delivery_id':'one-save','delivery_status':'finished','finished':True,'seconds':2.,'text':'Short.'}
    assert sk.observe_completed_speech('Short.', receipt, attempted=True)['accepted']
    assert len(writes) == 1
    saved = json.loads(Path(sk.PATH).read_text())['skills']['speak_short']
    assert saved['n_ok'] == saved['n_try'] == 1 and saved['speech_receipt_ids'] == ['one-save']


def test_speech_persistence_failure_does_not_claim_or_consume_credit(monkeypatch, tmp_path):
    import skills as sk
    monkeypatch.setattr(sk, 'PATH', str(tmp_path / 'skills.json'))
    monkeypatch.setattr(sk, '_ROOT', str(tmp_path))
    receipt = {'delivery_id':'retryable','delivery_status':'finished','finished':True,'seconds':2.,'text':'Short.'}
    with monkeypatch.context() as patch:
        patch.setattr(sk.os, 'replace', lambda *args: (_ for _ in ()).throw(PermissionError('fixture refused save')))
        assert not sk.observe_completed_speech('Short.', receipt, attempted=True)['accepted']
    assert not Path(sk.PATH).exists()
    assert sk.observe_completed_speech('Short.', receipt, attempted=True)['accepted']
    assert sk.get('speak_short')['n_ok'] == 1


@pytest.mark.parametrize('content', ['broken JSON', '{"skills": []}', '[{"skill":"old"}]'])
def test_existing_unreadable_skill_book_is_retained(monkeypatch, tmp_path, content):
    import skills as sk
    monkeypatch.setattr(sk, 'PATH', str(tmp_path / 'skills.json'))
    monkeypatch.setattr(sk, '_ROOT', str(tmp_path))
    Path(sk.PATH).write_text(content, encoding='utf-8')
    receipt = {'delivery_id':'new-receipt','delivery_status':'finished','finished':True,'seconds':2.,'text':'Short.'}
    assert not sk.observe_completed_speech('Short.', receipt, attempted=True)['accepted']
    with pytest.raises(ValueError):
        sk.observe_how('The presenter waits then speaks', sitting_id='fixture')
    assert Path(sk.PATH).read_text() == content


def test_skill_read_permission_failure_preserves_book(monkeypatch, tmp_path):
    import skills as sk
    monkeypatch.setattr(sk, 'PATH', str(tmp_path / 'skills.json'))
    monkeypatch.setattr(sk, '_ROOT', str(tmp_path))
    sk.observe_method('check_before_speak', 'performed-fixture', ok=True)
    before = Path(sk.PATH).read_bytes()
    deny_read(monkeypatch, sk.PATH)
    with pytest.raises(OSError):
        sk.score('check_before_speak', True)
    receipt = {'delivery_id':'new-receipt','delivery_status':'finished','finished':True,'seconds':2.,'text':'Short.'}
    assert not sk.observe_completed_speech('Short.', receipt, attempted=True)['accepted']
    assert Path(sk.PATH).read_bytes() == before
