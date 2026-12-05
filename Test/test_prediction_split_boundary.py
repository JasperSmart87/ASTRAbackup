"""Chronological learner evaluation cannot score absent held-out observations."""
import importlib.util
from pathlib import Path
from unittest.mock import Mock

import pytest


@pytest.fixture
def learner(monkeypatch,tmp_path):
    source=Path(__file__).resolve().parent.parent/'predictions.py'
    spec=importlib.util.spec_from_file_location('actual_prediction_split',source)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module,'PATH',tmp_path/'predictions.sqlite3')
    monkeypatch.setattr(module,'_ledger',Mock())
    table=module.TableLearner('fixture only')
    for number in range(8):
        table.observe('lower' if number%2==0 else 'higher',0. if number%2==0 else 1.,at=number+1,source_id=str(number))
    return table


@pytest.mark.parametrize('fraction',[0.,-0.1,1.,2.,float('nan'),float('inf'),True,'0.3'])
def test_invalid_fraction_remains_unevaluated_and_history_is_unchanged(learner,fraction):
    before=learner.observations()
    result=learner.evaluate(holdout_fraction=fraction)
    assert result=={'evaluated':False,'reason':'invalid chronological held-out split','claims_learning':False}
    assert learner.observations()==before and learner.versions()==[]


@pytest.mark.parametrize('min_train',[0,-1,True,2.5,'4'])
def test_invalid_training_count_is_not_an_evaluation(learner,min_train):
    assert learner.evaluate(min_train=min_train)['evaluated'] is False


@pytest.mark.parametrize('fraction',[0.00001,0.3,0.99999])
def test_valid_fraction_uses_actual_nonempty_future_holdout_against_declared_baseline(learner,fraction):
    result=learner.evaluate(holdout_fraction=fraction)
    assert result['evaluated'] is True and result['train_n']>=4 and result['held_out_n']>=2
    assert result['train_n']+result['held_out_n']==8
    assert result['baseline']=='constant: training global mean'
    assert result['mae_model']==0 and result['claims_learning'] is True
    assert learner.versions()==[]  # Evaluation did not install parameters or discard observations.
