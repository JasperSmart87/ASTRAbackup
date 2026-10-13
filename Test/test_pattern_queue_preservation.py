"""Pattern mining cannot erase an unavailable retained queue. No live evidence."""
import concurrent.futures
import contextlib
import importlib.util
import json
import tempfile
import threading
import types
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


class PatternQueuePreservation(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        spec = importlib.util.spec_from_file_location('_fixture_pattern_queue', ROOT / 'tools/pattern_aggregator.py')
        self.pa = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.pa)
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        for name, value in [('PROJECT', self.root), ('QUEUE_PATH', self.root/'queue.json'),
                            ('_verify_old_text_once', lambda *a: True)]:
            self.stack.enter_context(mock.patch.object(self.pa, name, value))
        self.stack.enter_context(mock.patch.object(self.pa, 'propose', return_value=[self.item('one')]))
        fake = types.ModuleType('dream_exec')
        class Allowed:
            def _si_is_denied(self, target): return False
            def _si_effective_whitelist(self): return ['allowed.py']
        fake.ChainExecutorMixin = Allowed
        self.stack.enter_context(mock.patch.dict(sys.modules, {'dream_exec': fake}))

    @staticmethod
    def item(identity):
        return {'id': identity, 'target_file': 'allowed.py', 'old_text': identity,
                'author': 'astra', 'status': 'pending'}

    def test_missing_queue_can_append(self):
        result = self.pa.emit_queue()
        self.assertEqual(result['appended'], 1)
        self.assertEqual(json.loads(self.pa.QUEUE_PATH.read_text())[0]['id'], 'one')

    def test_valid_prior_records_preserved(self):
        self.pa.QUEUE_PATH.write_text(json.dumps([self.item('retained')]))
        self.pa.emit_queue()
        self.assertEqual([r['id'] for r in json.loads(self.pa.QUEUE_PATH.read_text())], ['retained','one'])

    def test_malformed_existing_queue_holds_before_proposal(self):
        self.pa.QUEUE_PATH.write_bytes(b'{personal retained invalid')
        before = self.pa.QUEUE_PATH.read_bytes()
        result = self.pa.emit_queue()
        self.assertEqual(self.pa.QUEUE_PATH.read_bytes(), before)
        self.assertTrue(result['held'])
        self.assertFalse(result['available'])
        self.pa.propose.assert_not_called()

    def test_wrong_existing_schema_holds(self):
        self.pa.QUEUE_PATH.write_bytes(b'{"records":["retain"]}')
        before = self.pa.QUEUE_PATH.read_bytes()
        result = self.pa.emit_queue()
        self.assertTrue(result['held'])
        self.assertEqual(self.pa.QUEUE_PATH.read_bytes(), before)

    def test_unreadable_queue_holds(self):
        self.pa.QUEUE_PATH.write_text('[]')
        original = Path.read_text
        def read(path,*args,**kwargs):
            if path == self.pa.QUEUE_PATH: raise PermissionError('fixture')
            return original(path,*args,**kwargs)
        with mock.patch.object(Path,'read_text',read):
            result=self.pa.emit_queue()
        self.assertTrue(result['held'])
        self.assertEqual(self.pa.QUEUE_PATH.read_bytes(),b'[]')

    def test_replace_failure_preserves_queue_and_cleans_temporary(self):
        self.pa.QUEUE_PATH.write_text('[]')
        with mock.patch.object(self.pa.os,'replace',side_effect=OSError('fixture')):
            result=self.pa.emit_queue()
        self.assertTrue(result['held'])
        self.assertEqual(self.pa.QUEUE_PATH.read_bytes(),b'[]')
        self.assertEqual(sorted(p.name for p in self.root.iterdir()),['queue.json'])

    def test_same_process_parallel_emit_retains_every_item(self):
        def props(*args,**kwargs):
            return [self.item(threading.current_thread().name)]
        with mock.patch.object(self.pa,'propose',side_effect=props):
            with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
                results=list(pool.map(lambda _:self.pa.emit_queue(),range(32)))
        ids={row['id'] for row in json.loads(self.pa.QUEUE_PATH.read_text())}
        self.assertEqual(len(ids),sum(r['appended'] for r in results))
        self.assertGreaterEqual(len(ids),2)

    def test_cli_unavailable_is_not_success(self):
        self.pa.QUEUE_PATH.write_bytes(b'{retained')
        args=types.SimpleNamespace(emit_queue=True,top=3,json=False)
        with mock.patch.object(self.pa.argparse.ArgumentParser,'parse_args',return_value=args):
            self.assertEqual(self.pa.main(),3)

    def test_present_unreadable_source_does_not_claim_readable(self):
        source=self.root/'journal.txt'
        source.write_text('private fixture')
        original=Path.open
        def opening(path,*args,**kwargs):
            if path==source:raise PermissionError('fixture')
            return original(path,*args,**kwargs)
        with mock.patch.object(self.pa,'JOURNAL_PATH',source), \
                mock.patch.object(self.pa,'INTROSPECTION_PATH',self.root/'missing'), \
                mock.patch.object(self.pa,'_run_log_paths',return_value=[]), \
                mock.patch.object(Path,'open',opening):
            health=self.pa.evidence_health()
        self.assertTrue(health['journal']['present'])
        self.assertFalse(health['journal']['readable'])


if __name__=='__main__':unittest.main()
