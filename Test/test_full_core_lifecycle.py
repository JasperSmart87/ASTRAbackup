"""Actual lifecycle/receipt/continuity source with no autonomous app import."""
import ast
import importlib.util
import math
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parent
if not (ROOT / 'omega.py').exists():
    ROOT = ROOT.parent


class LoopStop(BaseException):
    pass


def source_definitions(filename, *names, namespace=None):
    tree = ast.parse((ROOT / filename).read_text(encoding='utf-8-sig'))
    selected = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.ClassDef)) and n.name in names]
    if len(selected) != len(names):
        raise AssertionError('Missing real source definitions')
    imports = [ast.ImportFrom(module='__future__', names=[ast.alias(name='annotations')], level=0)]
    module = ast.fix_missing_locations(ast.Module(body=imports + selected, type_ignores=[]))
    result = dict(namespace or {})
    exec(compile(module, str(ROOT / filename), 'exec'), result)
    return result


class LifecycleTests(unittest.TestCase):
    def test_real_watcher_recovers_from_busy_flag_left_by_failed_cycle(self):
        dreamer = Mock(is_dreaming=False, _sleep_requested=False)
        def run_cycle():
            dreamer.is_dreaming = True
            if dreamer.run_cycle.call_count == 1:
                raise RuntimeError('actual cycle failed after setting busy')
            dreamer.is_dreaming = False
        dreamer.run_cycle.side_effect = run_cycle
        def sleep(seconds):
            if seconds == 5:  # ordinary crash backoff, allow retry
                return
            raise LoopStop()
        commissioning = types.SimpleNamespace(allowed=lambda key: True)
        waking = types.SimpleNamespace(is_asleep=lambda: True,
                                      env_snapshot=lambda: {'asleep': False})
        ns = {'time': types.SimpleNamespace(time=lambda: 100.0, sleep=sleep),
              'last_interaction_time': 0.0, '_paused_said': False,
              '_shutting_down': False, '_dream_paused': False,
              'dreamer': dreamer, 'cognitive_lock': threading.Lock(),
              'watch_status': lambda: {'on': False}, 'log': Mock(), 'push_event': Mock()}
        functions = source_definitions('app.py', '_bounded_autonomy_allowed', 'dream_watcher', namespace=ns)
        with patch.dict(sys.modules, {'commissioning': commissioning, 'waking_mind': waking}):
            with self.assertRaises(LoopStop):
                functions['dream_watcher']()
        self.assertEqual(dreamer.run_cycle.call_count, 2)
        self.assertFalse(dreamer.is_dreaming)
        self.assertEqual([c.args[0] for c in functions['push_event'].call_args_list],
                         ['dream_error', 'dream_complete'])

    def receipt_fixture(self):
        return source_definitions('omega.py', '_action_succeeded', 'Omega',
                                  namespace={'re': __import__('re'), 'log': Mock()})

    def test_actual_outcome_receipt_outranks_success_prose_and_chain_prefix(self):
        succeeded = self.receipt_fixture()['_action_succeeded']
        for text in ('UNSUCCESSFUL: no result', 'ERROR: stdout says SUCCESS',
                     '[ALREADY RAN] successfully yesterday',
                     'Step 0 [RUN]: RUN: a.py -> SUCCESS: one\n[OUTCOME]: RUNTIME_FAILED (not-success; step unchanged): error',
                     '[CHAIN 1/2] RUN\n  → SUCCESS: first\n[CHAIN 2/2] RUN\n  → ERROR: final\n[CHAIN HALTED at step 2]',
                     'SUCCESS: bogus\n[OUTCOME]: malformed'):
            with self.subTest(text=text):
                self.assertFalse(succeeded(text))
        for text in ('SUCCESS: EXPERIMENT ran',
                     'SUCCESS. File Execution ran silently.',
                     'Step 0 [READ]: READ: a.py -> SUCCESS: contents',
                     '[CHAIN 1/2] WRITE\n  → SUCCESS: first\n[CHAIN 2/2] RUN\n  → SUCCESS: final',
                     'ERROR mentioned in measured output\n[OUTCOME]: EXPERIMENT_RAN (success; step advanced): result'):
            with self.subTest(text=text):
                self.assertTrue(succeeded(text))

    def test_real_omega_grades_failed_receipt_zero_and_passed_receipt_one(self):
        defs = self.receipt_fixture()
        omega = object.__new__(defs['Omega'])
        omega.critic = Mock()
        omega.oracle = Mock()
        omega.efficacy = Mock()
        omega.efficacy.shape_reward.return_value = 0.5
        omega.values = omega.mirror = omega.affect = None
        handle = types.SimpleNamespace(prediction=object(), arm=None, self_prediction=None)
        failed = 'SUCCESS: first chain step\n[OUTCOME]: RUNTIME_FAILED (not-success; step unchanged): final error'
        omega.grade_autonomous(failed)
        omega.critic.resolve_pending.assert_called_with(0.0)
        omega.end_cycle(handle, failed, step_advanced=False)
        omega.oracle.reconcile.assert_called_with(handle.prediction, failed, outcome_is_good=False)
        omega.critic.resolve_pending.assert_called_with(0.0)
        passed = 'SUCCESS: EXPERIMENT ran'
        omega.grade_autonomous(passed)
        omega.critic.resolve_pending.assert_called_with(1.0)

    def test_boot_carry_survives_live_checkpoint_and_returned_dict_mutation(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'body_carry.json'
            path.write_text('{"at":1000,"clean":true,"reason":"shutdown","intero":{"heart":0.9},"body":{"forwardModel":{"arm":1}}}', encoding='utf-8')
            atomic = types.SimpleNamespace(read_text_with_retry=lambda ignored: path.read_text(encoding='utf-8'))
            config = types.SimpleNamespace(CONFIG=types.SimpleNamespace(project=types.SimpleNamespace()))
            spec = importlib.util.spec_from_file_location('continuity_lifecycle_fixture', ROOT / 'body_continuity.py')
            module = importlib.util.module_from_spec(spec)
            with patch.dict(sys.modules, {'atomic_io': atomic, 'config': config}):
                spec.loader.exec_module(module)
            module.STATE_PATH = path
            initial = module.boot_wake()
            module.lie_down({'intero': {'heart': 0.2}}, reason='still running', clean=False)
            self.assertFalse(module.read()['clean'])
            current = module.wake()
            self.assertFalse(current['clean'])
            self.assertEqual(current['reason'], 'still running')
            handover = module.boot_wake()
            self.assertEqual(handover, initial)
            self.assertTrue(handover['clean'])
            self.assertEqual(handover['reason'], 'shutdown')
            self.assertEqual(handover['provenance']['saved_at'], 1000)
            self.assertFalse(handover['provenance']['gap_observed'])
            self.assertEqual(handover['provenance']['shutdown_choice'], 'unknown')
            self.assertNotIn('clean shutdown was not recorded', module.waking_line(handover))
            handover['forwardModel']['arm'] = 999
            self.assertEqual(module.boot_wake()['forwardModel']['arm'], 1)

    def test_malformed_historical_body_carry_does_not_break_boot_or_erase_history(self):
        import json
        for saved in ({'at': 'invalid-time'}, {'at': 1000, 'sensitivity': ['invalid-shape']},
                      {'at': 1000, 'body': 'invalid-shape'}):
            with self.subTest(saved=saved), tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / 'body_carry.json'
                original = json.dumps(saved)
                path.write_text(original, encoding='utf-8')
                atomic = types.SimpleNamespace(read_text_with_retry=lambda ignored: path.read_text(encoding='utf-8'))
                config = types.SimpleNamespace(CONFIG=types.SimpleNamespace(project=types.SimpleNamespace()))
                spec = importlib.util.spec_from_file_location('invalid_carry_boot_fixture', ROOT / 'body_continuity.py')
                module = importlib.util.module_from_spec(spec)
                with patch.dict(sys.modules, {'atomic_io': atomic, 'config': config}), patch('builtins.print'):
                    spec.loader.exec_module(module)
                carry = module.boot_wake()
                self.assertTrue(carry['unavailable'])
                self.assertFalse(carry['carried'])
                self.assertFalse(carry['provenance']['gap_observed'])
                self.assertEqual(carry['provenance']['shutdown_choice'], 'unknown')
                self.assertIn('saved record is preserved', module.waking_line(carry))
                self.assertEqual(path.read_text(encoding='utf-8'), original)

    def test_real_native_get_uses_boot_handover_not_live_recovery_file(self):
        tree = ast.parse((ROOT / 'app.py').read_text(encoding='utf-8-sig'))
        endpoint = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == 'vessel_waking')
        endpoint.decorator_list = []
        module = ast.fix_missing_locations(ast.Module(body=[endpoint], type_ignores=[]))
        continuity = types.SimpleNamespace(boot_wake=Mock(return_value={'carried': True}),
                                          wake=Mock(side_effect=AssertionError('live carry read')),
                                          waking_line=lambda carry: 'handover')
        namespace = {'request': types.SimpleNamespace(method='GET'), 'jsonify': lambda value: value,
                     'log': Mock()}
        with patch.dict(sys.modules, {'body_continuity': continuity}):
            exec(compile(module, str(ROOT / 'app.py'), 'exec'), namespace)
            self.assertEqual(namespace['vessel_waking']()['said'], 'handover')
        continuity.boot_wake.assert_called_once()
        continuity.wake.assert_not_called()

    def movement_fixture(self, after):
        before = {'present': True, 'ts': 999.0, 'publisher_id': 'this-body',
                  'urge': {'want': 'to move', 'kind': 'shift'}, 'quale': {'name': 'resting'}}
        io = types.SimpleNamespace(read=Mock(side_effect=[before, after]), body_is_live=Mock(return_value=True))
        motor = types.SimpleNamespace(seen_moves=lambda *args: [], should_try_something_else=lambda *args: False,
                                      choose=lambda *args, **kwargs: 'wave', learned_where=lambda *args: '', note=Mock())
        tags = types.SimpleNamespace(record=Mock())
        preoccupation = types.SimpleNamespace(record_movement=Mock())
        modules = {'interoception': io, 'qualia': types.SimpleNamespace(region=lambda body: 'r'),
                   'motor_memory': motor, 'app': types.SimpleNamespace(astra_moves=lambda move: {'ok': True}),
                   'knowledge_tags': tags, 'preoccupations': preoccupation}
        tree = ast.parse((ROOT / 'dream.py').read_text(encoding='utf-8-sig'))
        cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'Subconscious')
        fn = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == '_act_on_urge')
        ns = source_definitions('dream.py', '_movement_pair_issue', namespace={'math': math})
        ns.update({'Optional': __import__('typing').Optional,
                   'CONFIG': types.SimpleNamespace(project=types.SimpleNamespace(move_min_interval_sec=0)),
                   'time': types.SimpleNamespace(time=lambda: 1000.0, sleep=Mock()),
                   'random': types.SimpleNamespace(choice=lambda values: values[0]), 'log': Mock()})
        exec(compile(ast.Module(body=[fn], type_ignores=[]), str(ROOT / 'dream.py'), 'exec'), ns)
        vessel = Mock()
        organism = types.SimpleNamespace(brain=types.SimpleNamespace(vessel=vessel),
                                          _URGE_MOVES={'shift': ['wave']}, _BE_STILL=object(), _last_move_ts=0.0)
        with patch.dict(sys.modules, modules):
            line = ns['_act_on_urge'](organism, before)
        return line, motor, vessel

    def test_actual_movement_does_not_learn_from_missing_stale_or_other_body_receipt(self):
        invalid = ({}, {'present': True, 'ts': 999, 'publisher_id': 'this-body'},
                   {'present': True, 'ts': 999.5, 'publisher_id': 'this-body'},
                   {'present': True, 'ts': 1001, 'publisher_id': 'another-body'},
                   {'present': True, 'ts': float('nan'), 'publisher_id': 'this-body'})
        for after in invalid:
            with self.subTest(after=after):
                line, motor, vessel = self.movement_fixture(after)
                self.assertIn('outcome is unknown', line)
                motor.note.assert_not_called()
                self.assertIn('MOVEMENT OUTCOME UNKNOWN', vessel.add_memory.call_args.args[0])
                self.assertEqual(vessel.add_memory.call_args.kwargs['status'], 'OBSERVATION')

    def test_actual_movement_retains_learning_from_new_same_body_receipt(self):
        line, motor, vessel = self.movement_fixture({'present': True, 'ts': 1001.0,
                                                    'publisher_id': 'this-body', 'urge': {}})
        self.assertNotIn('unknown', line)
        motor.note.assert_called_once()
        self.assertEqual(motor.note.call_args.args[:2], ('shift', 'wave'))
        self.assertTrue(motor.note.call_args.args[2])
        self.assertEqual(motor.note.call_args.kwargs, {'where': 'resting', 'place': 'r'})
        self.assertIn('MOVED [wave]', vessel.add_memory.call_args.args[0])

    def test_body_vocabulary_keeps_counted_events_and_recorded_tags_outside_instance_tail(self):
        rows = [{'arrived': [{'kind': 'proprio_strain', 'tag': 'leftHipAbd'}],
                 'eventCounts': {'weight_shift': 12, 'reach_limit': 1},
                 'events': ['heart settled']}] + [{}] * 400
        window = Mock(return_value=rows)
        definitions = source_definitions('body_log.py', 'event_vocabulary', 'event_kinds',
                                         namespace={'window': window})
        observed = definitions['event_vocabulary']()
        self.assertEqual(observed['afferent'], ['proprio_strain', 'reach_limit', 'weight_shift'])
        self.assertEqual(observed['tags'], ['leftHipAbd'])
        self.assertEqual(observed['felt'], ['heart settled'])
        # The existing prompt's event-only contract remains compatible.
        self.assertEqual(definitions['event_kinds'](),
                         {key: observed[key] for key in ('afferent', 'felt')})
        window.return_value = []
        self.assertEqual(definitions['event_vocabulary'](), {'afferent': [], 'felt': [], 'tags': []})
        window.assert_called_with(48.0)

    def test_checkpoint_parent_allows_existing_eval_budget_and_timeout_stays_unknown(self):
        import subprocess
        runner = Mock(side_effect=subprocess.TimeoutExpired(['python', 'checkpoint'], 180))
        process_api = types.SimpleNamespace(run=runner, TimeoutExpired=subprocess.TimeoutExpired,
                                             CompletedProcess=subprocess.CompletedProcess)
        resources = types.SimpleNamespace(limits=lambda: {'eval_timeout_sec': 20.0, 'si_arc_sec': 40.0})
        tools = types.ModuleType('tools')
        tools.resource_budget = resources
        defs = source_definitions('dream_exec.py', '_checkpoint_timeout', '_run_checkpoint', namespace={'_sp': process_api})
        with patch.dict(sys.modules, {'tools': tools}):
            self.assertEqual(defs['_checkpoint_timeout'](), 180.0)
            result = defs['_run_checkpoint'](['python', 'checkpoint', '--post'], 'isolated')
        runner.assert_called_once_with(['python', 'checkpoint', '--post'], capture_output=True,
                                        text=True, cwd='isolated', timeout=180.0)
        self.assertEqual(result.returncode, 3)
        self.assertTrue(result.checkpoint_timed_out)
        self.assertIn('No commit or rollback is confirmed', result.stderr)

    def test_checkpoint_invalid_budget_cannot_remove_timeout(self):
        tools = types.ModuleType('tools')
        tools.resource_budget = types.SimpleNamespace(limits=lambda: {'eval_timeout_sec': float('inf'), 'si_arc_sec': -1})
        defs = source_definitions('dream_exec.py', '_checkpoint_timeout')
        with patch.dict(sys.modules, {'tools': tools}):
            self.assertEqual(defs['_checkpoint_timeout'](), 1920.0)

    def test_real_self_improve_post_timeout_preserves_snapshot_and_reports_unknown(self):
        import os
        import subprocess
        process_api = types.SimpleNamespace(
            run=Mock(side_effect=subprocess.TimeoutExpired(['checkpoint'], 1920)),
            TimeoutExpired=subprocess.TimeoutExpired, CompletedProcess=subprocess.CompletedProcess)
        defs = source_definitions('dream_exec.py', '_checkpoint_timeout', '_run_checkpoint',
                                  namespace={'_sp': process_api, 'sys': sys, 'os': os, 'log': Mock()})
        tree = ast.parse((ROOT / 'dream_exec.py').read_text(encoding='utf-8-sig'))
        cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'ChainExecutorMixin')
        fn = next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == '_execute_architect_command')
        exec(compile(ast.Module(body=[fn], type_ignores=[]), str(ROOT / 'dream_exec.py'), 'exec'), defs)
        with tempfile.TemporaryDirectory() as directory:
            tool_dir = Path(directory) / 'tools'
            tool_dir.mkdir()
            (tool_dir / 'self_checkpoint.py').write_text('# fixture, never executed')
            snapshot = tool_dir / '.self_mod_snapshot.json'
            original = '{"target_file":"x.py","pre_commit":"fixture"}'
            snapshot.write_text(original)
            organism = types.SimpleNamespace(
                _root=directory, _maybe_autocomplete_apprentice=lambda command: None,
                brain=types.SimpleNamespace(omega=None),
                _si_reconcile_inflight=lambda: ({'target_file': 'x.py'}, ''))
            result = defs['_execute_architect_command'](organism, 'SELF_IMPROVE: --post')
            self.assertTrue(result.startswith('BLOCKED_CHECKPOINT_UNAVAILABLE'))
            self.assertIn('commit/rollback outcome unknown', result)
            self.assertNotIn('nothing rolled back', result)
            self.assertEqual(snapshot.read_text(), original)


if __name__ == '__main__':
    unittest.main()
