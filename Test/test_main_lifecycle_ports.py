"""Run current main-app boundaries without importing its autonomous runtime."""
import ast
from collections import deque
from pathlib import Path
import sys
import threading
import types
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parent.parent


class ExitObserved(BaseException):
    pass


def definitions(*names, namespace=None):
    tree = ast.parse((ROOT/'app.py').read_text(encoding='utf-8-sig'))
    selected = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in names]
    if len(selected) != len(names):
        raise AssertionError('Missing actual runtime definition')
    for node in selected:
        node.decorator_list = []  # Timing instrumentation is outside these boundaries.
    scope = dict(namespace or {})
    exec(compile(ast.fix_missing_locations(ast.Module(body=selected, type_ignores=[])), str(ROOT/'app.py'), 'exec'), scope)
    return scope


class MainLifecyclePorts(unittest.TestCase):
    def test_actual_microphone_exit_records_clean_body_and_mind_before_exit(self):
        calls = []
        body = {'present': True, 'publisher_id': 'test-body'}
        modules = {
            'reflexes': types.SimpleNamespace(get=lambda kind: 'fixture goodbye'),
            'interoception': types.SimpleNamespace(read=lambda: body),
            'body_continuity': types.SimpleNamespace(lie_down=lambda state, **kw: calls.append(('carry', state, kw))),
            'sleep_ledger': types.SimpleNamespace(
                _record_clean_exit=lambda reason, **kw: calls.append(('ledger', reason, kw)),
                mark_exit_already_recorded=lambda: calls.append(('recorded',))),
        }
        def exit_process(code):
            calls.append(('exit', code))
            raise ExitObserved()
        vessel = types.SimpleNamespace(persist=lambda: calls.append(('persist',)))
        state = types.SimpleNamespace(flush=lambda: calls.append(('flush',)))
        scope = definitions('_clean_shutdown', 'audio_process_loop', namespace={
            '_shutting_down': False, '_voice_buffer': deque([('EXIT', 'stop now')]),
            '_voice_buffer_lock': threading.Lock(), 'dreamer': types.SimpleNamespace(is_dreaming=False),
            'cognitive_lock': threading.Lock(), 'console_print': Mock(), 'log': Mock(),
            'mouth': types.SimpleNamespace(speak=lambda text: calls.append(('say', text))),
            'push_event': Mock(), 'vessel': vessel, 'state': state,
            'time': types.SimpleNamespace(sleep=Mock()), 'os': types.SimpleNamespace(_exit=exit_process),
        })
        with patch.dict(sys.modules, modules):
            with self.assertRaises(ExitObserved):
                scope['audio_process_loop']()
        self.assertTrue(scope['_shutting_down'])
        self.assertEqual([row[0] for row in calls], ['say', 'carry', 'ledger', 'recorded', 'persist', 'flush', 'exit'])
        self.assertEqual(calls[1], ('carry', body, {'reason': 'shutdown', 'clean': True}))
        self.assertEqual(calls[2], ('ledger', 'asked to stop by voice', {'initiated_by': 'the microphone'}))
        self.assertEqual(calls[-1], ('exit', 0))

    def test_unavailable_light_does_not_assert_witnessed_empty_room(self):
        presence = types.SimpleNamespace(observe_record=Mock(return_value=[]))
        waking = types.SimpleNamespace(env_snapshot=lambda: {'dark': None})
        scope = definitions('_presence_step', namespace={
            'os': types.SimpleNamespace(environ={}), 'brain': None, 'log': Mock()})
        with patch.dict(sys.modules, {'presence_episodes': presence, 'waking_mind': waking}):
            scope['_presence_step']({'present': False})
            presence.observe_record.assert_called_with({'present': False}, lit=False)
            waking.env_snapshot = lambda: {'dark': False}
            scope['_presence_step']({'present': False})
            presence.observe_record.assert_called_with({'present': False}, lit=True)

    def test_pause_and_permission_denial_reach_all_unattended_entrypoints(self):
        commissioning = types.SimpleNamespace(allowed=Mock(return_value=True))
        scope = definitions('_bounded_autonomy_allowed', '_discord_free_time_step', '_impulse_step',
                            '_game_free_time_step', '_activity_review_step', '_impulse_free', namespace={
            '_dream_paused': True, '_shutting_down': False,
            '_discord_on': lambda: True, '_impulse_on': lambda: True, '_games_on': lambda: True})
        with patch.dict(sys.modules, {'commissioning': commissioning}):
            for name in ('_discord_free_time_step', '_impulse_step', '_game_free_time_step', '_activity_review_step'):
                self.assertEqual(scope[name](), 'off', name)
            self.assertEqual(scope['_impulse_free'](), 'autonomous work paused')
            scope['_dream_paused'] = False
            commissioning.allowed.return_value = False
            self.assertEqual(scope['_discord_free_time_step'](), 'off')
            scope['_shutting_down'] = True
            commissioning.allowed.return_value = True
            self.assertFalse(scope['_bounded_autonomy_allowed']())

    def test_blueprint_uses_current_brain_exact_reply_guard_and_same_lock(self):
        tree = ast.parse((ROOT/'app.py').read_text(encoding='utf-8-sig'))
        registration = next(node for node in tree.body if isinstance(node, ast.Expr)
                            and isinstance(node.value, ast.Call)
                            and isinstance(node.value.func, ast.Attribute)
                            and node.value.func.attr == 'register_blueprint'
                            and any(isinstance(child, ast.Name) and child.id == 'create_voice_blueprint'
                                    for child in ast.walk(node)))
        factory = Mock(return_value='blueprint')
        app = Mock()
        lock = threading.Lock()
        scope = {'app': app, 'create_voice_blueprint': factory, 'brain': None,
                 '_ensure_astra': Mock(), 'cognitive_lock': lock,
                 'os': __import__('os'), '__file__': str(ROOT/'app.py'),
                 '_reply_is_hers': lambda text: text == 'actual words'}
        exec(compile(ast.Module(body=[registration], type_ignores=[]), str(ROOT/'app.py'), 'exec'), scope)
        args = factory.call_args.kwargs
        self.assertIs(args['cognitive_lock'], lock)
        self.assertIs(args['ensure_ready'], scope['_ensure_astra'])
        self.assertIsNone(args['get_brain']())
        scope['brain'] = object()
        self.assertIs(args['get_brain'](), scope['brain'])
        self.assertTrue(args['reply_allowed']('actual words'))
        self.assertFalse(args['reply_allowed']('[SYSTEM: cached answer]'))
        app.register_blueprint.assert_called_once_with('blueprint')

    def test_explicit_discord_request_does_not_bypass_shutdown_but_is_not_unattended_work(self):
        discord = types.SimpleNamespace(new_messages=Mock(return_value=[]))
        scope = definitions('_discord_free_time_step', namespace={
            '_discord_on': lambda: True, '_bounded_autonomy_allowed': lambda: False,
            '_shutting_down': False, 'cognitive_lock': threading.Lock(),
            '_sitting_in_progress': lambda: False, 'watch_status': lambda: {'on': False},
            '_MIC_OPEN': [False], '_in_conversation': lambda threshold: False,
            '_settled': lambda threshold: True, '_discord_cfg': lambda key, default: default,
        })
        with patch.dict(sys.modules, {'discord_state': discord}):
            self.assertEqual(scope['_discord_free_time_step'](), 'off')
            discord.new_messages.assert_not_called()
            self.assertEqual(scope['_discord_free_time_step'](explicit=True), 'nothing new')
            discord.new_messages.assert_called_once()
            scope['_shutting_down'] = True
            self.assertEqual(scope['_discord_free_time_step'](explicit=True), 'off')


if __name__ == '__main__':
    unittest.main()
