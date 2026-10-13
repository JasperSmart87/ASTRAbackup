"""Exercise the real retained organs and watcher functions without hardware.

Only hardware/model boundaries are fake. App functions are compiled directly
from their real source AST to avoid importing and booting the autonomous app.
"""
import ast
import importlib.util
import struct
import sys
import tempfile
import threading
import types
import unittest
import wave
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parent
if not (ROOT / 'eyes.py').exists():
    ROOT = ROOT.parent


class LoopStop(BaseException):
    pass


def load_organ(name, modules):
    spec = importlib.util.spec_from_file_location('guard_' + name, ROOT / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, modules):
        spec.loader.exec_module(module)
    return module


def source_functions(*names, namespace=None):
    source = ast.parse((ROOT / 'app.py').read_text(encoding='utf-8-sig'))
    chosen = [item for item in source.body if isinstance(item, ast.FunctionDef) and item.name in names]
    if len(chosen) != len(names):
        raise AssertionError('Missing actual app functions: ' + repr(names))
    result = dict(namespace or {})
    exec(compile(ast.Module(body=chosen, type_ignores=[]), str(ROOT / 'app.py'), 'exec'), result)
    return result


class FullCoreGuardTests(unittest.TestCase):
    def setUp(self):
        self.permissions = {'sensing_camera': True, 'retained_recording': True,
                            'sensing_microphone': True, 'proactive_speech': True,
                            'bounded_autonomy': True}
        self.commissioning = types.ModuleType('commissioning')
        self.commissioning.allowed = lambda key: self.permissions[key]
        self.cv2 = types.ModuleType('cv2')
        self.capture = Mock()
        self.capture.isOpened.return_value = True
        self.capture.get.return_value = 2
        self.capture.read.side_effect = [(True, object()), (False, None)]
        self.writer = Mock()
        self.writer.isOpened.return_value = True
        self.cv2.VideoCapture = Mock(return_value=self.capture)
        self.cv2.VideoWriter = Mock(return_value=self.writer)
        self.cv2.VideoWriter_fourcc = Mock(return_value=1)
        self.cv2.CAP_PROP_FRAME_WIDTH = 1
        self.cv2.CAP_PROP_FRAME_HEIGHT = 2
        self.whisper = types.ModuleType('faster_whisper')
        self.whisper.WhisperModel = Mock(return_value=Mock())
        self.pa = types.ModuleType('pyaudio')
        self.pa.paInt16 = 8
        self.audio = Mock()
        self.stream = Mock()
        self.audio.open.return_value = self.stream
        self.audio.get_default_input_device_info.return_value = {'name': 'fixture', 'index': 0}
        self.pa.PyAudio = Mock(return_value=self.audio)
        self.timing = types.ModuleType('response_timing')
        self.timing.measured = lambda name: lambda function: function
        self.timing.record = Mock()
        self.speech_ledger = types.ModuleType('speech_ledger')
        self.speech_ledger.ledger = Mock(return_value=Mock())
        self.modules = {'commissioning': self.commissioning, 'cv2': self.cv2,
                        'pyaudio': self.pa, 'faster_whisper': self.whisper,
                        'numpy': None, 'response_timing': self.timing,
                        'speech_ledger': self.speech_ledger, 'token_account': None}
        self.module_patch = patch.dict(sys.modules, self.modules)
        self.module_patch.start()
        self.addCleanup(self.module_patch.stop)
        self.eyes = load_organ('eyes', self.modules)
        self.ears = load_organ('ears', self.modules)
        self.mouth = load_organ('mouth', self.modules)

    def test_recording_denied_before_device_or_writer_for_either_switch(self):
        for denied in ('sensing_camera', 'retained_recording'):
            with self.subTest(denied=denied):
                self.permissions[denied] = False
                self.assertFalse(self.eyes.AstraEyes().record_video('unused.mp4'))
                self.cv2.VideoCapture.assert_not_called()
                self.cv2.VideoWriter.assert_not_called()
                self.permissions[denied] = True

    def test_video_revocation_during_acquisition_never_retains_frame(self):
        def revoke_on_read():
            self.permissions['retained_recording'] = False
            return True, object()
        self.capture.read.side_effect = revoke_on_read
        self.assertFalse(self.eyes.AstraEyes().record_video('unused.mp4'))
        self.writer.write.assert_not_called()
        self.capture.release.assert_called_once()
        self.writer.release.assert_called_once()

    def test_video_read_error_and_release_error_still_close_writer(self):
        self.capture.read.side_effect = RuntimeError('device disconnected')
        self.capture.release.side_effect = RuntimeError('already disconnected')
        self.assertFalse(self.eyes.AstraEyes().record_video('unused.mp4'))
        self.capture.release.assert_called_once()
        self.writer.release.assert_called_once()

    def test_video_writer_failure_releases_camera(self):
        self.cv2.VideoWriter.side_effect = RuntimeError('writer unavailable')
        self.assertFalse(self.eyes.AstraEyes().record_video('unused.mp4'))
        self.capture.release.assert_called_once()

    def test_video_success_and_invalid_duration(self):
        eyes = self.eyes.AstraEyes()
        for duration in (float('inf'), float('nan'), 0, -1, 'invalid'):
            self.assertFalse(eyes.record_video('unused.mp4', duration))
        self.cv2.VideoCapture.assert_not_called()
        self.assertTrue(eyes.record_video('unused.mp4', 1))
        self.writer.write.assert_called_once()
        self.capture.release.assert_called_once()
        self.writer.release.assert_called_once()

    def test_lazy_ears_do_not_load_or_acquire_until_commissioning_grant(self):
        self.permissions['sensing_microphone'] = False
        ears = self.ears.AstraEars(lazy=True)
        self.assertIsNone(ears.listen())
        self.whisper.WhisperModel.assert_not_called()
        self.pa.PyAudio.assert_not_called()
        self.permissions['sensing_microphone'] = True
        self.assertIsNone(ears.listen(should_stop=lambda: True))
        self.assertIsNone(ears.listen(should_stop=lambda: True))
        self.whisper.WhisperModel.assert_called_once_with('base', device='cpu', compute_type='int8')
        self.pa.PyAudio.assert_called_once()
        self.assertEqual(self.audio.open.call_count, 2)
        self.stream.read.assert_not_called()

    def test_mic_revocation_discards_inflight_audio_and_releases_stream(self):
        ears = self.ears.AstraEars(lazy=True)
        ears._finish = Mock()
        def revoke_on_read(*args, **kwargs):
            self.permissions['sensing_microphone'] = False
            return struct.pack('<1024h', *([1000] * 1024))
        self.stream.read.side_effect = revoke_on_read
        self.stream.stop_stream.side_effect = RuntimeError('device disappeared')
        self.assertIsNone(ears.listen())
        ears._finish.assert_not_called()
        self.stream.stop_stream.assert_called_once()
        self.stream.close.assert_called_once()
        self.assertIsNone(ears._stream)

    def test_real_build_astra_preserves_all_organs_with_lazy_microphone(self):
        source = ast.parse((ROOT / 'main.py').read_text(encoding='utf-8-sig'))
        build = next(node for node in source.body if isinstance(node, ast.FunctionDef)
                     and node.name == 'build_astra')
        collaborators = ('LLMClient', 'StateManager', 'Vessel', 'AffectManager',
                         'Artificer', 'Coder', 'Persona', 'Jurist',
                         'BackgroundReasoner', 'Brain', 'Subconscious', 'Omega',
                         'Loom', 'CounterfactualDreamer', 'Curator', 'CopingStrategies',
                         'Whisper', 'Compass', 'activate_bridge', 'AstraMouth', 'Participant')
        namespace = {name: Mock(name=name) for name in collaborators}
        namespace.update({'CONFIG': types.SimpleNamespace(ensure_dirs=Mock(),
                          voice=types.SimpleNamespace(piper_bin='fixture', whisper_model='base',
                          whisper_device='cpu', whisper_compute_type='int8', wake_name='Astra',
                          cooldown_s=1, attention_window_s=1)),
                          'log': Mock(), '_step': Mock(), 'console_print': Mock(),
                          'AstraEyes': self.eyes.AstraEyes, 'AstraEars': self.ears.AstraEars,
                          '_TRUST_FRONTIER_AVAILABLE': False, '_build_comfy': None})
        exec(compile(ast.Module(body=[build], type_ignores=[]), str(ROOT / 'main.py'), 'exec'), namespace)
        self.permissions['sensing_microphone'] = False
        parts = namespace['build_astra']()
        self.assertIsInstance(parts['ears'], self.ears.AstraEars)
        self.whisper.WhisperModel.assert_not_called()
        self.pa.PyAudio.assert_not_called()
        # Full core collaborators are retained; existing predictive organs are
        # reused rather than creating a second Omega at dashboard boot.
        for name in ('Brain', 'Subconscious', 'Persona', 'Curator', 'CopingStrategies', 'activate_bridge'):
            namespace[name].assert_called_once()
        namespace['Omega'].attach.assert_not_called()
        self.permissions['sensing_microphone'] = True
        self.assertIsNone(parts['ears'].listen(should_stop=lambda: True))
        self.whisper.WhisperModel.assert_called_once()

    def test_mic_revoked_while_model_initializes_never_opens_device(self):
        ears = self.ears.AstraEars(lazy=True)
        def initialize_then_revoke(*args, **kwargs):
            self.permissions['sensing_microphone'] = False
            return Mock()
        self.whisper.WhisperModel.side_effect = initialize_then_revoke
        self.assertIsNone(ears.listen())
        self.audio.open.assert_not_called()

    def test_permission_failure_denies_physical_acquisition(self):
        self.commissioning.allowed = Mock(side_effect=OSError('permissions unreadable'))
        self.assertFalse(self.eyes.AstraEyes().record_video('unused.mp4'))
        self.assertIsNone(self.ears.AstraEars(lazy=True).listen())
        self.cv2.VideoCapture.assert_not_called()
        self.audio.open.assert_not_called()

    def speech_fixture(self):
        mouth = self.mouth.AstraMouth.__new__(self.mouth.AstraMouth)
        mouth._lock = threading.Lock()
        mouth._parse_tone = Mock(return_value=[])
        mouth._harvest_tone_directions = Mock(return_value=[])
        mouth._extract_sound_cues = Mock(return_value=([], 'Hello'))
        mouth._clean_text = Mock(return_value='Hello')
        mouth._speak_locked = Mock(return_value=1.0)
        mouth._play_sound = Mock()
        return mouth

    def test_disabled_speech_blocks_canonical_chat_synthesis_and_sound(self):
        self.permissions['proactive_speech'] = False
        mouth = self.speech_fixture()
        self.assertEqual(mouth.speak('Hello [[SOUND: laugh]]'), 0.0)
        mouth._parse_tone.assert_not_called()
        mouth._speak_locked.assert_not_called()
        mouth._play_sound.assert_not_called()
        self.speech_ledger.ledger.assert_not_called()
        self.assertEqual(mouth._play_wav('missing.wav'), 0.0)
        self.pa.PyAudio.assert_not_called()

    def test_enabled_speech_keeps_existing_real_path(self):
        mouth = self.speech_fixture()
        self.assertEqual(mouth.speak('Hello'), 1.0)
        mouth._speak_locked.assert_called_once_with('Hello')

    def test_playback_revocation_stops_next_chunk_and_cleans_all_handles(self):
        mouth = self.speech_fixture()
        self.audio.get_format_from_width.return_value = 8
        def revoke_on_write(data):
            self.permissions['proactive_speech'] = False
        self.stream.write.side_effect = revoke_on_write
        self.stream.stop_stream.side_effect = RuntimeError('disconnected')
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'fixture.wav'
            with wave.open(str(path), 'wb') as output:
                output.setnchannels(1)
                output.setsampwidth(2)
                output.setframerate(16000)
                output.writeframes(b'\x00\x00' * 4096)
            self.assertEqual(mouth._play_wav(str(path)), 0.128)
        self.stream.write.assert_called_once()
        self.stream.close.assert_called_once()
        self.audio.terminate.assert_called_once()
        self.assertTrue(mouth.last_speech['cancelled'])
        self.assertEqual(mouth.last_speech['reason'], 'speech permission revoked')

    def watcher_fixture(self):
        waking = types.ModuleType('waking_mind')
        waking.is_asleep = lambda: True
        waking.env_snapshot = lambda: {'asleep': False}
        self.module_patch.stop()
        self.modules['waking_mind'] = waking
        self.module_patch = patch.dict(sys.modules, self.modules)
        self.module_patch.start()
        dreamer = Mock(is_dreaming=False, _sleep_requested=False)
        self.addCleanup(self.module_patch.stop)
        namespace = {'time': types.SimpleNamespace(time=lambda: 100.0,
                      sleep=lambda seconds: (_ for _ in ()).throw(LoopStop())),
                     'last_interaction_time': 0.0, '_paused_said': False,
                     '_shutting_down': False, '_dream_paused': False,
                     'dreamer': dreamer, 'cognitive_lock': threading.Lock(),
                     'watch_status': lambda: {'on': False}, 'log': Mock(),
                     'push_event': Mock(), '_impulse_on': lambda: True,
                     '_games_on': lambda: True}
        functions = source_functions('_bounded_autonomy_allowed', 'dream_watcher',
                                     '_impulse_step', '_game_free_time_step', namespace=namespace)
        return functions, dreamer

    def test_actual_dream_watcher_honors_switch_then_runs_existing_cycle(self):
        functions, dreamer = self.watcher_fixture()
        self.permissions['bounded_autonomy'] = False
        with self.assertRaises(LoopStop):
            functions['dream_watcher']()
        dreamer.run_cycle.assert_not_called()
        self.permissions['bounded_autonomy'] = True
        with self.assertRaises(LoopStop):
            functions['dream_watcher']()
        dreamer.run_cycle.assert_called_once()
        functions['push_event'].assert_called_once_with('dream_complete', {'summary': 'Dream cycle completed.'})

    def test_failed_permission_blocks_all_actual_unattended_entry_points(self):
        functions, dreamer = self.watcher_fixture()
        self.commissioning.allowed = Mock(side_effect=OSError('unreadable'))
        with self.assertRaises(LoopStop):
            functions['dream_watcher']()
        dreamer.run_cycle.assert_not_called()
        # These return before importing optional tools or touching any state.
        self.assertEqual(functions['_impulse_step'](), 'off')
        self.assertEqual(functions['_game_free_time_step'](), 'off')

    def test_pause_blocks_actual_dream_impulse_and_game_free_time(self):
        functions, dreamer = self.watcher_fixture()
        functions['_dream_paused'] = True
        with self.assertRaises(LoopStop):
            functions['dream_watcher']()
        dreamer.run_cycle.assert_not_called()
        self.assertEqual(functions['_impulse_step'](), 'off')
        self.assertEqual(functions['_game_free_time_step'](), 'off')

    def test_camera_off_is_silent_and_clears_previous_light(self):
        waking = Mock()
        eyes = Mock()
        eyes.snap_view.return_value = {'ok': False, 'sensing': 'camera_off'}
        functions = source_functions('_poll_sleep_camera', namespace={
            '_last_light': [99], 'log': Mock(), 'time': Mock()})
        self.assertEqual(functions['_poll_sleep_camera'](eyes, waking, -float('inf')), -float('inf'))
        waking.note_camera_unavailable.assert_called_once_with('camera_off')
        waking.note_light.assert_not_called()
        self.assertIsNone(functions['_last_light'][0])
        functions['log'].warning.assert_not_called()
        functions['time'].monotonic.assert_not_called()

    def test_actual_camera_failure_is_rate_limited_and_never_becomes_brightness(self):
        waking = Mock()
        eyes = Mock()
        eyes.snap_view.return_value = {'ok': False}
        clock = Mock()
        clock.monotonic.side_effect = [100, 101, 131]
        functions = source_functions('_poll_sleep_camera', namespace={
            '_last_light': [99], 'log': Mock(), 'time': clock})
        last = -float('inf')
        for number in range(3):
            last = functions['_poll_sleep_camera'](eyes, waking, last)
        self.assertEqual(last, 131)
        self.assertEqual(functions['log'].warning.call_count, 2)
        self.assertEqual(waking.note_camera_unavailable.call_count, 3)
        waking.note_light.assert_not_called()

    def waking_fixture(self):
        atomic = types.ModuleType('atomic_io')
        atomic.replace_with_retry = Mock()
        atomic.read_text_with_retry = Mock(side_effect=FileNotFoundError)
        modules = {**self.modules, 'atomic_io': atomic}
        waking = load_organ('waking_mind', modules)
        waking._rest_loaded_path = waking.REST_PATH
        return waking

    def test_light_unknown_before_acquisition_and_after_camera_off(self):
        waking = self.waking_fixture()
        self.assertIsNone(waking.env_snapshot()['light_mean'])
        self.assertIsNone(waking.env_snapshot()['dark'])
        waking.note_light(2, 4, now=1_000_000)
        self.assertTrue(waking.env_snapshot()['dark'])
        waking.note_camera_unavailable('camera_off')
        state = waking.env_snapshot()
        self.assertIsNone(state['light_mean'])
        self.assertIsNone(state['dark'])
        self.assertFalse(state['light_available'])
        self.assertEqual(state['light_status'], 'camera_off')
        self.assertFalse(waking.env_sleep_tick(now=1_000_100))

    def test_camera_off_preserves_real_chosen_rest(self):
        waking = self.waking_fixture()
        waking._env.update(asleep=True, asleep_at=1_000_000,
                           chosen_until=1_000_600, rest_reason='chosen rest')
        waking.note_camera_unavailable('camera_off')
        self.assertTrue(waking.env_sleep_tick(now=1_000_100))
        self.assertEqual(waking._env['chosen_until'], 1_000_600)


if __name__ == '__main__':
    unittest.main()
