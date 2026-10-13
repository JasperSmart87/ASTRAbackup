"""Atomic status replacement against real Windows scratch held readers."""
import errno
import os
import stat
import threading
import time

import pytest
import discord_voice_state as state


@pytest.fixture
def scratch(tmp_path, monkeypatch):
    monkeypatch.setenv('ASTRA_VOICE_DIR', str(tmp_path))
    old = {'phase': 'idle', 'ts': 1000.0}
    state.write(old)
    return tmp_path, old


@pytest.mark.skipif(os.name != 'nt', reason='Real Windows open-file sharing semantics')
def test_windows_reader_released_during_retry_allows_atomic_heartbeat(scratch, monkeypatch):
    folder, old = scratch
    ready, collided = threading.Event(), threading.Event()
    original = os.replace
    failures = []
    def hold_reader():
        with (folder/'runtime.json').open('r', encoding='utf-8'):
            ready.set()
            assert collided.wait(2)
        # Closing the real handle releases Windows' replacement denial.
    reader = threading.Thread(target=hold_reader)
    reader.start()
    assert ready.wait(2)
    def replace(source, destination):
        try:
            return original(source, destination)
        except PermissionError as error:
            failures.append(error.winerror)
            collided.set()
            raise
    monkeypatch.setattr(os, 'replace', replace)
    new = {'phase': 'listening', 'ts': 1001.0}
    try:
        state.write(new)
    finally:
        collided.set()
        reader.join(2)
    assert not reader.is_alive()
    assert failures and set(failures) <= {5, 32, 33}
    assert state.read() == new
    assert not list(folder.glob('.voice-*'))


@pytest.mark.skipif(os.name != 'nt', reason='Real Windows open-file sharing semantics')
def test_persistent_windows_reader_retains_old_status_and_cleans_temporary(scratch, monkeypatch):
    folder, old = scratch
    original = os.replace
    calls = []
    def replace(source, destination):
        calls.append((source, destination))
        return original(source, destination)
    monkeypatch.setattr(os, 'replace', replace)
    with (folder/'runtime.json').open('r', encoding='utf-8'):
        with pytest.raises(PermissionError) as caught:
            state.write({'phase': 'listening', 'ts': 1001.0})
    assert caught.value.winerror in (5, 32, 33)
    assert len(calls) == 3 and len({source for source, _ in calls}) == 1
    assert state.read() == old
    assert not list(folder.glob('.voice-*'))


@pytest.mark.skipif(os.name != 'nt', reason='Real Windows read-only destination denial')
def test_real_readonly_destination_denial_is_not_bypassed(scratch, monkeypatch):
    folder, old = scratch
    path = folder/'runtime.json'
    original = os.replace
    calls = []
    def replace(source, destination):
        calls.append((source, destination))
        return original(source, destination)
    monkeypatch.setattr(os, 'replace', replace)
    os.chmod(path, stat.S_IREAD)
    try:
        with pytest.raises(PermissionError) as caught:
            state.write({'phase': 'listening', 'ts': 1001.0})
    finally:
        os.chmod(path, stat.S_IREAD | stat.S_IWRITE)
    assert caught.value.winerror == 5 and len(calls) == 3
    assert state.read() == old and not list(folder.glob('.voice-*'))


@pytest.mark.parametrize('winerror', [5, 32, 33])
def test_persistent_replacement_denial_propagates_after_two_bounded_waits(scratch, monkeypatch, winerror):
    folder, old = scratch
    error = PermissionError(errno.EACCES, 'Synthetic persistent permission denial')
    error.winerror = winerror
    calls, waits = [], []
    def denied(source, destination):
        calls.append((source, destination))
        raise error
    monkeypatch.setattr(os, 'replace', denied)
    monkeypatch.setattr(time, 'sleep', waits.append)
    with pytest.raises(PermissionError) as caught:
        state.write({'phase': 'listening', 'ts': 1001.0})
    assert caught.value is error
    assert len(calls) == 3 and len({source for source, _ in calls}) == 1
    assert waits == [.02, .04] and sum(waits) < .1
    assert state.read() == old
    assert not list(folder.glob('.voice-*'))


@pytest.mark.parametrize('winerror', [None, 2, 19, 87])
def test_unrelated_permission_errors_are_not_retried(scratch, monkeypatch, winerror):
    folder, old = scratch
    error = PermissionError(errno.EACCES, 'Synthetic unrelated permission error')
    if winerror is not None:
        error.winerror = winerror
    calls, waits = [], []
    def denied(source, destination):
        calls.append((source, destination))
        raise error
    monkeypatch.setattr(os, 'replace', denied)
    monkeypatch.setattr(time, 'sleep', waits.append)
    with pytest.raises(PermissionError) as caught:
        state.write({'phase': 'listening', 'ts': 1001.0})
    assert caught.value is error and len(calls) == 1 and waits == []
    assert state.read() == old and not list(folder.glob('.voice-*'))


def test_invalid_payload_never_retries_or_replaces_existing_status(scratch, monkeypatch):
    folder, old = scratch
    calls, waits = [], []
    monkeypatch.setattr(os, 'replace', lambda *args: calls.append(args))
    monkeypatch.setattr(time, 'sleep', waits.append)
    with pytest.raises(ValueError):
        state.write({'ts': float('nan')})
    assert calls == [] and waits == []
    assert state.read() == old and not list(folder.glob('.voice-*'))


def test_permission_denial_before_replacement_is_never_retried(scratch, monkeypatch):
    folder, old = scratch
    error = PermissionError(errno.EACCES, 'Synthetic tempfile creation denied')
    error.winerror = 5
    calls, waits = [], []
    def denied(**kwargs):
        calls.append(kwargs)
        raise error
    monkeypatch.setattr(state.tempfile, 'mkstemp', denied)
    monkeypatch.setattr(time, 'sleep', waits.append)
    with pytest.raises(PermissionError) as caught:
        state.write({'phase': 'listening', 'ts': 1001.0})
    assert caught.value is error and len(calls) == 1 and waits == []
    assert state.read() == old and not list(folder.glob('.voice-*'))
