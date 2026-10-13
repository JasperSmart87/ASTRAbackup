"""Capture, retained timeline, acoustic summary and shutdown boundaries with fakes."""
import base64
import copy
import json
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import numpy as np
import pytest

import screen_eyes as screen
import watch_timeline as timeline
import watch_memory
import tone
from chroma_runtime import ChromaRuntime


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(watch_memory, 'EVENTS_PATH', str(tmp_path / 'events.jsonl'))
    monkeypatch.setattr(tone, 'PATH', str(tmp_path / 'tone.json'))
    monkeypatch.setattr(tone, '_ROOT', str(tmp_path))
    monkeypatch.setattr(tone, '_learned', {'n': 0, 'hz': 180., 'wps': 2.4, 'rms': .04})
    monkeypatch.setattr(screen, '_grab_hwnd', lambda hwnd: (_ for _ in ()).throw(AssertionError('native capture forbidden')))
    monkeypatch.setattr(screen, '_grab_desktop', lambda hwnd: (_ for _ in ()).throw(AssertionError('desktop capture forbidden')))
    monkeypatch.setattr(screen, 'list_windows', lambda: (_ for _ in ()).throw(AssertionError('window inventory forbidden')))


def test_failed_capture_has_no_current_gaze_and_keeps_capture_age(monkeypatch):
    stamps = [100.]
    monkeypatch.setattr(screen.time, 'time', lambda: stamps[0])
    frame = np.zeros((64, 64, 3), dtype=np.uint8)
    frames = iter([frame, None])
    eyes = screen.ScreenEyes(grabber=lambda: next(frames))
    eyes.hwnd, eyes.title = 7, 'Fixture'
    first = eyes.snap_view(encode=False)
    stamps[0] = 105.
    failed = eyes.snap_view(encode=False)
    assert first['captured_at'] == 100.
    assert failed['ok'] is False and failed['captured_at'] is None
    assert failed['last_capture_at'] == 100. and failed['capture_age_s'] == 5.
    assert failed['follow']['fresh'] is False and failed['follow']['x'] is None
    assert failed['source'] == {'hwnd': 7, 'title': 'Fixture'}


def test_target_change_during_injected_capture_cannot_relabel_old_frame():
    eyes = screen.ScreenEyes()
    eyes.hwnd, eyes.title = 1, 'Old'
    def grab():
        eyes.set_target(hwnd=2, windows=[{'hwnd': 2, 'title': 'New'}])
        return np.ones((64, 64, 3), dtype=np.uint8)
    eyes._grabber = grab
    result = eyes.snap_view(encode=False)
    assert result['ok'] is False and result['b64'] is None
    assert result['source'] == {'hwnd': 2, 'title': 'New'}


@pytest.mark.parametrize('frame', [np.zeros((0, 10, 3)), np.zeros((10, 0, 3)), np.zeros((10, 10))])
def test_invalid_frame_is_unavailable_instead_of_a_capture_exception(frame):
    result = screen.ScreenEyes(grabber=lambda: frame).snap_view(encode=False)
    assert result['ok'] is False and result['captured_at'] is None


def test_capture_exception_returns_unavailable_without_stale_motion():
    eyes = screen.ScreenEyes(grabber=lambda: (_ for _ in ()).throw(OSError('fixture')))
    result = eyes.snap_view(encode=False)
    assert result['ok'] is False and result['follow']['fresh'] is False


@pytest.mark.parametrize('line', ['[]', 'null', '{"at":"yesterday"}', '{"at":NaN}', '{"at":-1}', '{"at":true}', '{"broken":'])
def test_damaged_timeline_is_visible_and_preserved(line):
    folder = timeline.folder('fixture'); folder.mkdir(parents=True)
    path = folder / 'timeline.jsonl'
    path.write_text(line + '\n', encoding='utf-8')
    with pytest.raises(RuntimeError, match='timeline'):
        timeline.all_events('fixture')
    with pytest.raises(RuntimeError, match='timeline'):
        timeline.read('fixture')
    assert path.read_text(encoding='utf-8') == line + '\n'


@pytest.mark.parametrize('at', [float('nan'), float('inf'), True, -1, None, 'later'])
def test_invalid_event_is_rejected_before_any_evidence_write(at):
    with pytest.raises((ValueError, RuntimeError)):
        timeline.append('fixture', {'at': at, 'text': 'fixture'})
    assert not (timeline.folder('fixture') / 'timeline.jsonl').exists()


def test_valid_unterminated_timeline_row_is_not_glued_to_next():
    folder = timeline.folder('fixture'); folder.mkdir(parents=True)
    (folder / 'timeline.jsonl').write_text('{"at":0,"text":"first"}', encoding='utf-8')
    timeline.append('fixture', {'at': 1, 'text': 'second'})
    assert [r['text'] for r in timeline.all_events('fixture')] == ['first', 'second']


def test_damaged_timeline_tail_blocks_append_without_erasing_it():
    folder = timeline.folder('fixture'); folder.mkdir(parents=True)
    path = folder / 'timeline.jsonl'; path.write_text('{"at":', encoding='utf-8')
    with pytest.raises(RuntimeError): timeline.append('fixture', {'at': 1})
    assert path.read_text(encoding='utf-8') == '{"at":'


def test_timeline_writes_are_durable_and_concurrent_read_is_complete(monkeypatch):
    flushed = []
    import os
    original = os.fsync
    monkeypatch.setattr(os, 'fsync', lambda fd: flushed.append(fd) or original(fd))
    def write(i):
        timeline.append('fixture', {'at': i, 'text': str(i)})
        assert all(isinstance(row, dict) for row in timeline.all_events('fixture'))
    with ThreadPoolExecutor(max_workers=6) as pool:
        list(pool.map(write, range(40)))
    assert [r['at'] for r in timeline.all_events('fixture')] == list(range(40))
    assert len(flushed) >= 40


def test_bad_frame_does_not_publish_a_record_or_valid_prefix_image():
    frames = [{'at': 1, 'b64': base64.b64encode(b'fixture').decode()}, {'at': 2, 'b64': '!!!'}]
    with pytest.raises((ValueError, RuntimeError)):
        timeline.append('fixture', {'at': 1}, frames)
    folder = timeline.folder('fixture')
    assert not folder.exists() or not list(folder.glob('*.jpg'))
    assert not (folder / 'timeline.jsonl').exists()


def test_valid_frames_are_durable_and_zero_timestamp_is_preserved(monkeypatch):
    import os
    flushed = []
    original = os.fsync
    monkeypatch.setattr(os, 'fsync', lambda fd: flushed.append(fd) or original(fd))
    frames = [{'at': at, 'b64': base64.b64encode(b'fixture-frame').decode()} for at in (0, 1)]
    row = timeline.append('fixture', {'at': 0, 'end': 1, 'kind': 'visual_pending'}, frames)
    assert timeline.read('fixture')['events'] == [row]
    assert len(flushed) == 3
    assert all((timeline.folder('fixture') / f['file']).read_bytes() == b'fixture-frame' for f in row['frames'])


def test_pitch_changes_across_short_windows_produce_a_descriptive_median():
    rate = 16000
    a = .2 * np.sin(2 * np.pi * 200 * np.arange(rate) / rate)
    b = .2 * np.sin(2 * np.pi * 300 * np.arange(rate) / rate)
    hz = tone.f0_hz(np.concatenate([a, b]), rate)
    assert 190 < hz < 310  # Summary estimate; this is not an identified speaker.


@pytest.mark.parametrize('pcm', [np.zeros(1600), np.random.default_rng(2).normal(0, .1, 1600)])
def test_silence_and_unvoiced_noise_have_no_pitch(pcm):
    assert tone.f0_hz(pcm) is None


def test_long_utterance_only_correlates_bounded_windows(monkeypatch):
    counts = []
    correlate = np.correlate
    def checked(a, b, **kwargs):
        counts.append(len(a))
        if len(a) > 2048: raise AssertionError('whole-utterance quadratic correlation')
        return correlate(a, b, **kwargs)
    monkeypatch.setattr(np, 'correlate', checked)
    rate = 16000
    pcm = .2 * np.sin(2 * np.pi * 220 * np.arange(rate * 30) / rate)
    assert 190 < tone.f0_hz(pcm, rate) < 250
    assert len(counts) <= 5 and max(counts) <= 2048


@pytest.mark.parametrize('pcm,rate', [(np.ones((10, 10)), 16000), (np.ones(1600) * np.nan, 16000), (np.ones(1600), 0)])
def test_invalid_audio_cannot_invent_measurements(pcm, rate):
    assert tone.measure(pcm, rate)['rms'] is None
    assert tone.f0_hz(pcm, rate) is None


def test_empty_measurement_never_increments_learning_or_creates_person():
    before = tone.snapshot()
    tone.learn(tone.measure(np.array([])), speaker='Fixture')
    assert tone.snapshot() == before
    assert not __import__('pathlib').Path(tone.PATH).exists()


def test_tone_snapshots_and_returned_learning_are_independent_deep_copies():
    returned = tone.learn({'hz': 200., 'wps': 2., 'rms': 0.}, speaker='Fixture')
    before = copy.deepcopy(tone._learned)
    returned['people']['fixture']['hz'] = -1
    snap = tone.snapshot(); snap['people'].clear()
    assert tone._learned == before


def test_zero_energy_baseline_remains_zero():
    tone._learned['rms'] = 0.
    tone.learn({'rms': 0.})
    assert tone.snapshot()['rms'] == 0.


def test_zero_energy_comparison_does_not_substitute_a_missing_baseline():
    tone._learned['rms'] = 0.
    tone._learned['people'] = {'fixture': {'n': 3, 'rms': 0.}}
    assert tone.describe('Fixture') == 'even'


@pytest.mark.parametrize('broken', ['job', 'client', 'log', 'terminate'])
def test_cleanup_failure_still_closes_every_resource_and_releases_ownership(broken):
    calls = []
    def action(name):
        calls.append(name)
        if name == broken: raise OSError('fixture ' + name)
    runtime = ChromaRuntime.__new__(ChromaRuntime)
    runtime.job = SimpleNamespace(Close=lambda: action('job'))
    alive = [True]
    def terminate(): action('terminate'); alive[0] = False
    def kill(): action('kill'); alive[0] = False
    runtime.process = SimpleNamespace(poll=lambda: None if alive[0] else 0,
        terminate=terminate, kill=kill, wait=lambda **kw: action('wait'))
    runtime.client = SimpleNamespace(close=lambda: action('client'))
    runtime.log = SimpleNamespace(close=lambda: action('log'))
    runtime.ownership = SimpleNamespace(release=lambda: action('ownership'))
    with pytest.raises(OSError): runtime.close()
    assert {'job', 'client', 'log', 'ownership'} <= set(calls)
    assert runtime.process.poll() is not None
    if broken == 'terminate': assert 'kill' in calls


def test_graceful_timeout_kills_process_without_masking_cleanup_success():
    import subprocess
    calls = []
    runtime = ChromaRuntime.__new__(ChromaRuntime)
    runtime.job = runtime.client = runtime.log = None
    alive = [True]
    def wait(**kwargs):
        if alive[0]: raise subprocess.TimeoutExpired('fixture', 5)
    def kill(): calls.append('kill'); alive[0] = False
    runtime.process = SimpleNamespace(poll=lambda: None if alive[0] else 0,
        terminate=lambda: calls.append('terminate'), kill=kill, wait=wait)
    runtime.ownership = SimpleNamespace(release=lambda: calls.append('ownership'))
    runtime.close()
    assert calls == ['terminate', 'kill', 'ownership']


def test_startup_failure_survives_a_cleanup_failure(tmp_path, monkeypatch):
    import chroma_runtime as chroma
    calls = []
    def broken_release(): calls.append('released'); raise OSError('fixture release')
    monkeypatch.setattr(chroma, 'FileLock', lambda path: SimpleNamespace(acquire=lambda **kw: None, release=broken_release))
    monkeypatch.setattr(chroma.Path, 'is_file', lambda path: False)
    with pytest.raises(RuntimeError, match='Chroma CLI is missing'):
        ChromaRuntime(tmp_path)
    assert calls == ['released']
