"""Stop races and transport failures with fake calls, no gateway or models."""
import asyncio
import json
import struct
from types import SimpleNamespace

import pytest

from astra_voice import lock
from astra_voice.tests.test_runtime import make_runtime


def test_stop_during_join_notice_prevents_connection(tmp_path, monkeypatch):
    from astra_voice import runtime as mod
    import psutil
    from astra_voice.recv import apicheck
    monkeypatch.setattr(psutil, 'virtual_memory', lambda: SimpleNamespace(available=10**12))
    monkeypatch.setattr(apicheck, 'check_private_apis', lambda: {'ok': True})
    monkeypatch.setattr(mod, 'warm', lambda: None)
    class Decoder:
        def __init__(self, **kw): pass
        def start(self): pass
        def stop(self, timeout=10): return True
        def stats(self): return {}
    monkeypatch.setattr(mod, 'Transcriber', Decoder)
    async def run():
        runtime = make_runtime(tmp_path, monkeypatch)
        attempts, stopping = [], []
        class Channel:
            members = []
            async def connect(self, **kw):
                attempts.append(kw)
                raise AssertionError('a cancelled join attempted to connect')
        async def notice(channel, text):
            stopping.append(asyncio.create_task(runtime.leave('owner stop')))
            await asyncio.sleep(0)
            assert runtime.phase == 'stopping'
        runtime._send = notice
        await runtime.join(Channel(), object(), SimpleNamespace(display_name='owner'))
        await asyncio.gather(*stopping)
        assert attempts == []
        assert runtime.phase == 'idle'
    asyncio.run(run())


@pytest.mark.parametrize('failure', ['source', 'transport'])
def test_stop_failure_does_not_skip_disconnect_or_close_log(tmp_path, monkeypatch, failure):
    async def run():
        runtime = make_runtime(tmp_path, monkeypatch)
        vc, disconnected = runtime.vc, []
        def failed_stop(): raise OSError('fixture stop failure')
        if failure == 'transport':
            vc.stop = failed_stop
        else:
            runtime.source = SimpleNamespace(stop=failed_stop)
        async def disconnect(**kw): disconnected.append(kw)
        vc.disconnect = disconnect
        await runtime.leave()
        assert disconnected == [{'force': True}]
        assert runtime.vc is None and not runtime.log.is_open
        assert runtime.phase == 'failed'
        assert runtime.counters['stop_errors'] == 1
        assert 'OSError' in runtime.error
    asyncio.run(run())


def test_real_lock_probe_reports_inaccessible_storage(monkeypatch, tmp_path):
    def unavailable(path): raise PermissionError('fixture only')
    monkeypatch.setattr(lock, 'try_lock', unavailable)
    with pytest.raises(PermissionError):
        lock.held_by_other(str(tmp_path / 'lock'))


@pytest.mark.parametrize('delivery', [False, True])
def test_local_capability_requests_disable_proxies_and_redirects(monkeypatch, delivery):
    from astra_voice import runtime as mod
    class Reply:
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def read(self, limit): return json.dumps({'accepted': True, 'status': 'answered'}).encode()
    seen = []
    def opener(*handlers):
        seen.extend(handlers)
        return SimpleNamespace(open=lambda request, **kw: Reply())
    monkeypatch.setattr(mod.urllib.request, 'build_opener', opener)
    monkeypatch.setattr(mod.urllib.request, 'urlopen', lambda *a, **kw: Reply())
    call = mod.request_delivery if delivery else mod.request_turn
    call('http://127.0.0.1:5000', 'fixture-capability', {'session_id': 'fixture'})
    proxies = [handler for handler in seen if isinstance(handler, mod.urllib.request.ProxyHandler)]
    redirects = [handler for handler in seen if isinstance(handler, mod.urllib.request.HTTPRedirectHandler)]
    assert proxies and proxies[0].proxies == {}
    assert redirects
    request = mod.urllib.request.Request('http://127.0.0.1:5000', headers={'X-Astra-Voice': 'fixture-capability'})
    with pytest.raises(ValueError, match='redirect'):
        redirects[0].redirect_request(request, None, 302, 'redirect', {}, 'https://example.invalid')


@pytest.mark.parametrize('reason', [b'left', b'', b'bad\xff'])
def test_rtcp_bye_keeps_sources_and_optional_reason(reason):
    from astra_voice.recv.rtp import BYEPacket
    body = struct.pack('>II', 123, 456) + bytes([len(reason)]) + reason
    body += b'\0' * (-len(body) % 4)
    raw = struct.pack('>BBH', 0x82, 203, len(body)//4) + body
    packet = BYEPacket(raw)
    assert packet.ssrcs == (123, 456)
    assert packet.reason == reason.decode('utf-8', 'replace')
