"""Lesson promotion uses actual completion and persistence without an active model."""
import importlib.util
from pathlib import Path
import sys
import types
from unittest.mock import Mock

import pytest

ROOT=Path(__file__).resolve().parent.parent


@pytest.fixture
def module(monkeypatch):
    monkeypatch.setitem(sys.modules,'config',types.SimpleNamespace(CONFIG=object()))
    monkeypatch.setitem(sys.modules,'log',types.SimpleNamespace(get_logger=lambda _:Mock()))
    monkeypatch.setitem(sys.modules,'atomic_io',types.SimpleNamespace(replace_with_retry=lambda a,b:Path(a).replace(b)))
    outcome_spec=importlib.util.spec_from_file_location('outcome',ROOT/'outcome.py')
    outcome=importlib.util.module_from_spec(outcome_spec)
    monkeypatch.setitem(sys.modules,'outcome',outcome)
    outcome_spec.loader.exec_module(outcome)
    spec=importlib.util.spec_from_file_location('actual_curator_boundary',ROOT/'curator.py')
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(('last','admitted'),[
    ('UNSUCCESSFUL: did not run',False), ('unknown current outcome SUCCESS word',False),
    ('[OUTCOME]: COMMAND_RESULT (not-success; unknown=True)',False),
    ('SUCCESS: earlier\n[OUTCOME]: RUNTIME_FAILED (not-success; error=True)',False),
    ('[OUTCOME]: COMMAND_RESULT',False),('SUCCESS: executed',True),
    ('Step 3 [RUN]: RUN: file -> actual result\n[OUTCOME]: SCRIPT_RAN (success; output=True)',True)])
def test_actual_breakthrough_probe_requires_completed_receipt(module,last,admitted):
    rows=['ERROR: first failed','FAILED: second attempt',last]
    assert bool(module.Curator._find_success_after_failure(rows)) is admitted


def curator(module,tmp_path):
    cfg=types.SimpleNamespace(project=types.SimpleNamespace(lessons_path=str(tmp_path/'lessons.txt'),lessons_cap=3))
    owner=module.Curator(Mock(),Mock(),Mock(),cfg=cfg)
    owner.advantage_provider=lambda:-0.5
    owner._pick_candidate=lambda:{'kind':'pattern','evidence':['Observed recurring error']}
    owner._phrase_as_lesson=lambda _: 'Check measured output before claiming a result.'
    return owner


def test_failed_read_never_replaces_existing_lesson_book(module,tmp_path,monkeypatch):
    owner=curator(module,tmp_path)
    path=Path(owner.lessons_path)
    path.write_bytes(b'Original durable lesson\n')
    real_open=open
    def blocked(target,*args,**kwargs):
        if Path(target)==path and args and 'r' in args[0]: raise PermissionError('fixture unreadable')
        return real_open(target,*args,**kwargs)
    monkeypatch.setattr(module,'open',blocked,raising=False)
    assert owner.tick() is None
    assert path.read_bytes()==b'Original durable lesson\n'
    assert owner._cycles_since_write==1000


def test_failed_write_does_not_acknowledge_or_cool_down_new_lesson(module,tmp_path,monkeypatch):
    owner=curator(module,tmp_path)
    monkeypatch.setattr(module,'_atomic_write_lessons',Mock(side_effect=PermissionError('fixture failed write')))
    assert owner.tick() is None
    assert owner._cycles_since_write==1000
    assert not Path(owner.lessons_path).exists()


def test_negative_advantage_policy_and_actual_successful_persistence_are_preserved(module,tmp_path):
    owner=curator(module,tmp_path)
    lesson=owner.tick()
    assert lesson==module._POLICY_PREFIX+'Check measured output before claiming a result.'
    assert Path(owner.lessons_path).read_text().strip()==lesson
    assert owner._cycles_since_write==0
    assert owner.tick() is None


def test_fifo_cap_and_other_original_lines_are_retained_on_actual_append(module,tmp_path):
    owner=curator(module,tmp_path)
    path=Path(owner.lessons_path)
    path.write_text('Alpha unique original.\nBeta second sentence.\nGamma third knowledge.\n')
    owner._append_lesson('Delta fourth observation.')
    assert path.read_text().splitlines()==['Beta second sentence.','Gamma third knowledge.','Delta fourth observation.']
    assert not list(tmp_path.glob('*.tmp'))


def test_boolean_advantage_does_not_form_a_policy_lesson(module,tmp_path):
    owner=curator(module,tmp_path)
    owner.advantage_provider=lambda:True
    assert owner.tick() is None and not Path(owner.lessons_path).exists()


def test_bandit_weight_semantics_are_not_empirical_success_or_trial_claims(module,tmp_path):
    owner=curator(module,tmp_path)
    owner.omega=types.SimpleNamespace(efficacy=types.SimpleNamespace(arms={
        'fixture situation':{'REPAIR':[24.,2.]}}))
    candidate=owner._strong_bandit_arm()
    assert candidate['arm']=='REPAIR'
    assert 'alpha=24' in candidate['text'] and 'beta=2' in candidate['text']
    assert 'posterior mean=0.923' in candidate['text']
    assert 'has succeeded' not in candidate['text'] and 'across' not in candidate['text']
    assert 'not an observed success percentage or a count of trials' in candidate['text']


@pytest.mark.parametrize('weights',[[float('inf'),2],[24,float('nan')],[True,2],[24,-1]])
def test_invalid_bandit_weights_do_not_make_policy_evidence(module,tmp_path,weights):
    owner=curator(module,tmp_path)
    owner.omega=types.SimpleNamespace(efficacy=types.SimpleNamespace(arms={'fixture':{'REPAIR':weights}}))
    assert owner._strong_bandit_arm() is None


def test_uncertainty_marker_does_not_create_false_retrieval_overlap(module):
    assert module._tokens(module._POLICY_PREFIX+'Use a repair after an import failure.') == module._tokens('Use a repair after an import failure.')
