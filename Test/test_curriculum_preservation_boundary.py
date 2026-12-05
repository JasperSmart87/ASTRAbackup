"""Curriculum preparation uses fixture state and never borrows live source."""
import contextlib
import importlib.util
import json
import tempfile
import unittest
import types
from pathlib import Path
from unittest import mock
import pytest

@pytest.fixture(autouse=True)
def _fix175_gate_off(monkeypatch):
    """fix175: this file tests the legacy write path itself; the self-edit gate (ASTRA_SELF_EDIT_GATE,
    default on) holds these writes for Jasper and is covered by tests/test_fix175.py."""
    monkeypatch.setenv("ASTRA_SELF_EDIT_GATE", "0")


ROOT=Path(__file__).resolve().parents[1]


class CurriculumPreservationBoundary(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        (self.root/'tools/curriculum_sandbox').mkdir(parents=True)
        spec=importlib.util.spec_from_file_location('_fixture_curriculum',ROOT/'tools/curriculum.py')
        self.cu=importlib.util.module_from_spec(spec);spec.loader.exec_module(self.cu)
        self.stack=contextlib.ExitStack();self.addCleanup(self.stack.close)
        for name,value in [('PROJECT',self.root),('TASKS_PATH',self.root/'tasks.json'),
                           ('QUEUE_PATH',self.root/'queue.json'),('APPROVED_WL',self.root/'approved.json'),
                           ('LESSONS',self.root/'lessons.txt'),('STATE_PATH',self.root/'state.json'),
                           ('ATTEMPTS_PATH',self.root/'attempts.jsonl')]:
            self.stack.enter_context(mock.patch.object(self.cu,name,value))
        self.stack.enter_context(mock.patch.object(self.cu,'run_checker',return_value=(False,'fixture failure')))
        self.target=self.root/'tools/curriculum_sandbox/si_rate_tag.py'
        self.target.write_bytes(b'CURRICULUM_SI_LEVEL = 0\n')

    def task(self,target='tools/curriculum_sandbox/si_rate_tag.py'):
        return {'id':'fixture','si_actionable':True,'solvable':True,'status':'open',
                'target_file':target,'old_text':'CURRICULUM_SI_LEVEL = 0',
                'new_text':'CURRICULUM_SI_LEVEL = 1','checker':'si_sandbox_rate',
                'need_fix':True,'solver_attempts':1,'solver_success_rate':0.5}

    def write_tasks(self,rows):
        self.cu.TASKS_PATH.write_text(json.dumps({'version':1,'tasks':rows}),encoding='utf-8')

    def test_verifier_holds_without_target_write_or_import(self):
        before=self.target.read_bytes()
        write=Path.write_text
        def guarded(path,*args,**kwargs):
            if path==self.target:raise AssertionError('actual target must not be written')
            return write(path,*args,**kwargs)
        with mock.patch.object(Path,'write_text',guarded):
            ok,why=self.cu._verify_si_fix('tools/curriculum_sandbox/si_rate_tag.py',
                                        'CURRICULUM_SI_LEVEL = 0','CURRICULUM_SI_LEVEL = 1','si_sandbox_rate')
        self.assertFalse(ok)
        self.assertIn('unavailable',why)
        self.cu.run_checker.assert_not_called()
        self.assertEqual(self.target.read_bytes(),before)

    def test_seed_unverified_is_held_without_source_execution(self):
        before=self.target.read_bytes()
        result=self.cu.seed_si_actionable(force=True)
        self.assertEqual(result['created'],0)
        self.assertEqual(self.target.read_bytes(),before)
        held=[t for t in self.cu.load_tasks() if t.get('verification_status')=='unavailable']
        self.assertTrue(held)
        self.assertTrue(all(not t['solvable'] for t in held))
        self.cu.run_checker.assert_not_called()

    def test_corrupt_tasks_hold_all_mutations(self):
        self.cu.TASKS_PATH.write_bytes(b'{retain taskbook')
        before=self.cu.TASKS_PATH.read_bytes()
        result=self.cu.emit_si_queue()
        self.assertTrue(result['held'])
        self.assertEqual(self.cu.TASKS_PATH.read_bytes(),before)
        self.assertFalse(self.cu.QUEUE_PATH.exists())
        self.assertFalse(self.cu.APPROVED_WL.exists())

    def test_unreadable_tasks_hold(self):
        self.write_tasks([]);before=self.cu.TASKS_PATH.read_bytes();read=Path.read_text
        def guarded(path,*args,**kwargs):
            if path==self.cu.TASKS_PATH:raise PermissionError('fixture')
            return read(path,*args,**kwargs)
        with mock.patch.object(Path,'read_text',guarded):result=self.cu.emit_si_queue()
        self.assertTrue(result['held'])
        self.assertEqual(self.cu.TASKS_PATH.read_bytes(),before)

    def test_corrupt_queue_holds_before_seed(self):
        self.write_tasks([]);before=self.cu.TASKS_PATH.read_bytes()
        self.cu.QUEUE_PATH.write_bytes(b'{retain queue')
        result=self.cu.emit_si_queue()
        self.assertTrue(result['held'])
        self.assertEqual(self.cu.QUEUE_PATH.read_bytes(),b'{retain queue')
        self.assertEqual(self.cu.TASKS_PATH.read_bytes(),before)
        self.cu.run_checker.assert_not_called()

    def test_invalid_persisted_target_cannot_widen_scope(self):
        self.write_tasks([self.task('dream_exec.py')]);before=self.cu.TASKS_PATH.read_bytes()
        (self.root/'dream_exec.py').write_text('CURRICULUM_SI_LEVEL = 0')
        result=self.cu.emit_si_queue()
        self.assertTrue(result['held'])
        self.assertEqual(self.cu.TASKS_PATH.read_bytes(),before)
        self.assertFalse(self.cu.APPROVED_WL.exists())
        self.assertFalse(self.cu.QUEUE_PATH.exists())

    def test_direct_whitelist_traversal_is_refused(self):
        with self.assertRaises(self.cu.CurriculumUnavailable):
            self.cu._ensure_sandbox_whitelisted('../outside.py')
        self.assertFalse(self.cu.APPROVED_WL.exists())

    def test_corrupt_approved_scope_is_preserved(self):
        self.write_tasks([self.task()]);before=self.cu.TASKS_PATH.read_bytes()
        self.cu.APPROVED_WL.write_bytes(b'{retain scope')
        result=self.cu.emit_si_queue()
        self.assertTrue(result['held'])
        self.assertEqual(self.cu.APPROVED_WL.read_bytes(),b'{retain scope')
        self.assertEqual(self.cu.TASKS_PATH.read_bytes(),before)

    def test_verified_existing_authored_task_can_emit_without_reverification_claim(self):
        self.write_tasks([self.task()])
        with mock.patch.object(self.cu,'seed_si_actionable',return_value={}):
            result=self.cu.emit_si_queue()
        self.assertEqual(result['appended'],1)
        queue=json.loads(self.cu.QUEUE_PATH.read_text())
        self.assertEqual(queue[0]['target_file'],'tools/curriculum_sandbox/si_rate_tag.py')
        scope=json.loads(self.cu.APPROVED_WL.read_text())
        self.assertEqual(scope[0]['file'],queue[0]['target_file'])
        self.assertTrue(scope[0]['revalidate'])

    def test_tasks_atomic_replace_failure_retains_original(self):
        self.write_tasks([self.task()]);before=self.cu.TASKS_PATH.read_bytes()
        with mock.patch.object(self.cu.os,'replace',side_effect=OSError('fixture')):
            with self.assertRaises(self.cu.CurriculumUnavailable):
                self.cu.save_tasks([])
        self.assertEqual(self.cu.TASKS_PATH.read_bytes(),before)

    def test_cli_unavailable_queue_is_not_success(self):
        self.cu.QUEUE_PATH.write_bytes(b'{retain')
        args=types.SimpleNamespace(seed=False,propose=False,solve=False,emit_queue=True,max_emit=0)
        with mock.patch.object(self.cu.argparse.ArgumentParser,'parse_args',return_value=args):
            self.assertEqual(self.cu.main(),3)

    def test_mismatched_persisted_checker_holds_retained_taskbook(self):
        task=self.task();task['checker']='si_sandbox_import'
        self.write_tasks([task]);before=self.cu.TASKS_PATH.read_bytes()
        result=self.cu.emit_si_queue()
        self.assertTrue(result['held'])
        self.assertEqual(self.cu.TASKS_PATH.read_bytes(),before)
        self.cu.run_checker.assert_not_called()


if __name__=='__main__':unittest.main()
