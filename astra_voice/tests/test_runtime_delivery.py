"""Real PCM-source completion gated at the integrated runtime, no models or gateway."""
import asyncio

import numpy as np
import pytest

from astra_voice.tests.test_runtime import make_runtime


@pytest.mark.parametrize('outcome', ['complete', 'partial', 'send_error', 'interrupted'])
def test_runtime_reports_only_completed_actual_source_frames(tmp_path, monkeypatch, outcome):
    from astra_voice import runtime as mod
    from astra_voice.tts_source import PiperSource
    receipts = []
    monkeypatch.setattr(mod, 'PiperSource', lambda text: PiperSource(
        text, chunks=lambda unused: iter([(24000, np.ones(2400, dtype=np.float32) * .1)])))
    monkeypatch.setattr(mod, 'request_delivery', lambda url, secret, body: receipts.append(body) or {'accepted': True})
    async def run():
        runtime = make_runtime(tmp_path, monkeypatch)
        def play(source, after, **kw):
            assert source.join(1)
            if outcome == 'partial':
                source.read()
            else:
                while source.read():
                    pass
            if outcome == 'interrupted':
                runtime._interrupted_sources.add(id(source))
            after(OSError('fixture') if outcome == 'send_error' else None)
        runtime.vc.play = play
        await runtime._speak(runtime.epoch, 'Hello.', 33, turn_id='call:1')
        rows = [row for row in runtime.log.read_call() if row.get('k') == 'her']
        assert len(rows) == 1
        complete = outcome == 'complete'
        assert rows[0]['playback_complete'] is complete
        assert bool(receipts) is complete
        if complete:
            assert receipts[0]['audio_frames'] == 5
            assert receipts[0]['seconds'] == .1
            assert receipts[0]['text'] == 'Hello.'
            assert runtime.counters['playback_receipts'] == 1
        else:
            assert runtime.counters['incomplete_playback'] == 1
        assert runtime.source is None
    asyncio.run(run())
