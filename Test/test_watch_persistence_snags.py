"""Failed Watch close/start retains the original session until durable archive."""
import ast
import json
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def watch(tmp_path, monkeypatch):
    path = ROOT / 'watch_memory.py'
    tree = ast.parse(path.read_text(encoding='utf-8-sig'))
    tree.body = [n for n in tree.body if not (isinstance(n, ast.ImportFrom) and n.module == 'log')
                 and not (isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'log' for t in n.targets))]
    scope = {'__name__': 'watch_snag_fixture', '__file__': str(path), 'log': Mock()}
    exec(compile(tree, str(path), 'exec'), scope)
    scope['LIVE_PATH'] = str(tmp_path / 'live.json')
    scope['EVENTS_PATH'] = str(tmp_path / 'events.jsonl')
    scope['VIDEO_ENTRIES_PATH'] = str(tmp_path / 'video.jsonl')
    monkeypatch.setitem(sys.modules, 'watch_timeline', SimpleNamespace(read=lambda *a, **k: {'total_events': 0}))
    monkeypatch.setitem(sys.modules, 'skills', SimpleNamespace(observe_how=lambda *a, **k: None))
    return SimpleNamespace(**scope), scope


def test_failed_close_preserves_disk_and_memory_for_retry(watch):
    api, scope = watch
    session = api.start('original video')
    api.note('original captured scene')
    before = Path(scope['LIVE_PATH']).read_bytes()
    append = scope['_append_event']
    scope['_append_event'] = Mock(side_effect=OSError('fixture disk full'))
    with pytest.raises(OSError):
        api.stop()
    assert Path(scope['LIVE_PATH']).read_bytes() == before
    assert scope['_session']['id'] == session['id']
    scope['_append_event'] = append
    kept = api.stop()
    assert kept['id'] == session['id'] and scope['_session'] is None
    assert not Path(scope['LIVE_PATH']).exists()
    assert len(Path(scope['EVENTS_PATH']).read_text().splitlines()) == 1


def test_failed_prior_archive_refuses_new_session(watch):
    api, scope = watch
    original = api.start('original video')
    api.note('captured scene')
    before = Path(scope['LIVE_PATH']).read_bytes()
    scope['_append_event'] = Mock(side_effect=OSError('fixture archive error'))
    with pytest.raises(OSError):
        api.start('replacement video')
    assert scope['_session']['id'] == original['id']
    assert Path(scope['LIVE_PATH']).read_bytes() == before


def test_retry_after_cleanup_error_does_not_duplicate_archive(watch):
    api, scope = watch
    api.start('original video')
    save = scope['_save_live']
    scope['_save_live'] = Mock(side_effect=OSError('fixture cleanup error'))
    with pytest.raises(OSError):
        api.stop()
    assert scope['_session'] is not None
    scope['_save_live'] = save
    api.stop()
    assert len(Path(scope['EVENTS_PATH']).read_text().splitlines()) == 1


def test_restart_loads_pending_session_before_opening_new_one(watch):
    api, scope = watch
    original = api.start('original video')
    api.note('captured scene')
    scope['_session'] = None
    replacement = api.start('new video')
    rows = [json.loads(line) for line in Path(scope['EVENTS_PATH']).read_text().splitlines()]
    assert rows[0]['id'] == original['id'] and replacement['id'] != original['id']


def test_corrupt_live_book_cannot_be_replaced(watch):
    api, scope = watch
    path = Path(scope['LIVE_PATH'])
    path.write_bytes(b'{broken retained state')
    with pytest.raises(ValueError):
        api.start('new video')
    assert path.read_bytes() == b'{broken retained state'


def test_audio_only_pending_session_is_retained(watch):
    api, scope = watch
    session = api.start('original video')
    scope['_session']['title'] = ''
    scope['_session']['heard'] = [{'text': 'retained audio words', 'at': 100}]
    result = api.stop()
    assert result['id'] == session['id'] and result['heard'][0]['text'] == 'retained audio words'


@pytest.mark.parametrize('retry', ['stop', 'start'])
def test_cleanup_retry_projects_and_returns_the_exact_archived_timing(watch, retry):
    api, scope = watch
    clock = [100]
    scope['time'] = SimpleNamespace(**vars(scope['time']))
    scope['time'].time = lambda: clock[0]
    original = api.start('original video')
    api.note('captured original scene')
    save = scope['_save_live']
    scope['_save_live'] = Mock(side_effect=OSError('fixture cleanup error'))
    clock[0] = 110
    with pytest.raises(OSError):
        api.stop()
    archived = json.loads(Path(scope['EVENTS_PATH']).read_text().strip())
    assert archived['ended'] == 110 and archived['seconds'] == 10
    scope['_save_live'] = save
    projected = []
    scope['_update_video_entry'] = lambda event: projected.append(dict(event)) or None
    clock[0] = 150
    kept = api.stop() if retry == 'stop' else api.start('replacement video')
    assert len(Path(scope['EVENTS_PATH']).read_text().splitlines()) == 1
    assert projected[0] == archived
    assert kept == archived if retry == 'stop' else kept['id'] != original['id']


def test_duplicate_archive_receipt_is_a_detached_canonical_snapshot(watch):
    api, scope = watch
    row = {'id': 'saved', 'ended': 110, 'seconds': 10, 'looks': [{'text': 'actual'}]}
    canonical = api._append_event(row)
    row['looks'][0]['text'] = 'mutated input'
    canonical['looks'][0]['text'] = 'mutated receipt'
    retry = api._append_event({'id': 'saved', 'ended': 150, 'seconds': 50, 'looks': []})
    assert retry['ended'] == 110 and retry['seconds'] == 10
    assert retry['looks'] == [{'text': 'actual'}]
