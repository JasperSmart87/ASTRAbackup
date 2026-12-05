"""SI curriculum policy fixtures use a complete temporary project/state tree.

Behavioral solvability is currently unavailable; a stored, previously verified
authored-sandbox task may still be emitted. No live sandbox is armed/restored.
"""
import contextlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock
import pytest

@pytest.fixture(autouse=True)
def _fix175_gate_off(monkeypatch):
    """fix175: this file tests the legacy write path itself; the self-edit gate (ASTRA_SELF_EDIT_GATE,
    default on) holds these writes for Jasper and is covered by tests/test_fix175.py."""
    monkeypatch.setenv("ASTRA_SELF_EDIT_GATE", "0")


ROOT=Path(__file__).resolve().parents[1]


class CurriculumEmitSI(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        (self.root/'tools/curriculum_sandbox').mkdir(parents=True)
        spec=importlib.util.spec_from_file_location('_isolated_emit_curriculum',ROOT/'tools/curriculum.py')
        self.cu=importlib.util.module_from_spec(spec);spec.loader.exec_module(self.cu)
        self.stack=contextlib.ExitStack();self.addCleanup(self.stack.close)
        for name,value in [('PROJECT',self.root),('TASKS_PATH',self.root/'tasks.json'),
                           ('QUEUE_PATH',self.root/'queue.json'),('APPROVED_WL',self.root/'approved.json'),
                           ('LESSONS',self.root/'lessons.txt')]:
            self.stack.enter_context(mock.patch.object(self.cu,name,value))
        self.target=self.root/'tools/curriculum_sandbox/si_rate_tag.py'
        self.target.write_bytes(b'CURRICULUM_SI_LEVEL = 0\n')

    def test_previously_verified_authored_task_emits_in_isolated_tree(self):
        task={'id':'verified-fixture','si_actionable':True,'solvable':True,'status':'open',
              'checker':'si_sandbox_rate','target_file':'tools/curriculum_sandbox/si_rate_tag.py',
              'old_text':'CURRICULUM_SI_LEVEL = 0','new_text':'CURRICULUM_SI_LEVEL = 1',
              'need_fix':True,'solver_attempts':1,'solver_success_rate':0.5}
        self.cu.save_tasks([task])
        before=self.target.read_bytes()
        with mock.patch.object(self.cu,'seed_si_actionable',return_value={}), \
                mock.patch.object(self.cu,'run_checker',return_value=(False,'fixture')):
            result=self.cu.emit_si_queue(max_items=3)
        self.assertEqual(result['appended'],1)
        queue=json.loads(self.cu.QUEUE_PATH.read_text())
        self.assertEqual(queue[0]['author'],'astra')
        self.assertEqual(queue[0]['target_file'],task['target_file'])
        self.assertEqual(json.loads(self.cu.APPROVED_WL.read_text())[0]['file'],task['target_file'])
        self.assertEqual(self.target.read_bytes(),before)

    def test_solvability_is_held_without_borrowing_source(self):
        before=self.target.read_bytes()
        with mock.patch.object(self.cu,'run_checker',side_effect=AssertionError('must not execute source')):
            ok,why=self.cu._verify_si_fix('tools/curriculum_sandbox/si_rate_tag.py',
                                        'CURRICULUM_SI_LEVEL = 0','CURRICULUM_SI_LEVEL = 1',
                                        'si_sandbox_rate')
        self.assertFalse(ok)
        self.assertIn('verifier unavailable',why)
        self.assertEqual(self.target.read_bytes(),before)


if __name__=='__main__':unittest.main()
