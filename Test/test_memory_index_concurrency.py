import json
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
import memory_catalog as memory


@pytest.fixture
def archive(tmp_path,monkeypatch):
    monkeypatch.setattr(memory,'ROOT',tmp_path)
    monkeypatch.setattr(memory,'PATH',tmp_path/'catalog.sqlite3')
    monkeypatch.setattr(memory,'SOURCES',('people.json',))
    monkeypatch.setattr(memory,'_INDEX_BATCH',1)
    path=tmp_path/'people.json'
    path.write_text(json.dumps({'entries':[{'text':'original record'}]}))
    memory.sync()
    return path


def test_capture_can_commit_between_batches_without_publishing_partial_source(archive,monkeypatch):
    archive.write_text(json.dumps({'entries':[{'text':'replacement first'},{'text':'replacement second'}]}))
    staged=threading.Event();release=threading.Event()
    original=memory._stage_batch
    def pause(db,rows):
        original(db,rows)
        if not staged.is_set():
            staged.set()
            assert release.wait(5)
    monkeypatch.setattr(memory,'_stage_batch',pause)
    with ThreadPoolExecutor(2) as pool:
        refresh=pool.submit(memory.sync)
        try:
            assert staged.wait(5)
            write=pool.submit(memory.capture,'conversation_full','new',{},'new conversation')
            identity=write.result(timeout=2)
            assert memory.read(identity)['text']=='new conversation'
            assert memory.search('original',source='people.json')
            assert not memory.search('replacement',source='people.json')
        finally:release.set()
        assert not refresh.result(timeout=5)['errors']
    assert not memory.search('original',source='people.json')
    assert len(memory.search('replacement',source='people.json'))==2
    assert memory.search('original',source='people.json',history=True)


def test_interrupted_staging_preserves_current_source_and_retries(archive,monkeypatch):
    archive.write_text(json.dumps({'entries':[{'text':'replacement first'},{'text':'replacement second'}]}))
    original=memory._stage_batch
    def stop(db,rows):
        original(db,rows)
        raise RuntimeError('interrupted after committed batch')
    monkeypatch.setattr(memory,'_stage_batch',stop)
    with pytest.raises(RuntimeError):memory.sync()
    assert memory.search('original',source='people.json')
    assert not memory.search('replacement',source='people.json')
    monkeypatch.setattr(memory,'_stage_batch',original)
    assert not memory.sync()['errors']
    assert len(memory.search('replacement',source='people.json'))==2


def test_source_parsing_does_not_hold_capture_lock(archive,monkeypatch):
    archive.write_text(json.dumps({'entries':[{'text':'changed'}]}))
    parsing=threading.Event();release=threading.Event()
    original=memory._rows
    def pause(*args,**kwargs):
        parsing.set()
        assert release.wait(5)
        yield from original(*args,**kwargs)
    monkeypatch.setattr(memory,'_rows',pause)
    with ThreadPoolExecutor(2) as pool:
        refresh=pool.submit(memory.sync)
        try:
            assert parsing.wait(5)
            write=pool.submit(memory.capture,'conversation_full','during-parse',{},'retained during parsing')
            assert memory.read(write.result(timeout=2))['text']=='retained during parsing'
        finally:release.set()
        assert not refresh.result(timeout=5)['errors']
