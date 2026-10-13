"""Body analysis uses authored samples only; the live reader is forbidden."""
import importlib.util
from pathlib import Path
from unittest.mock import Mock

import pytest

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def body():
    spec = importlib.util.spec_from_file_location('fixture_body_summary', ROOT/'astra_tools/body.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.rows = Mock(side_effect=AssertionError('no runtime body reads'))
    return module


def test_conditional_denominators_and_missing_samples_are_distinct(body):
    rows = [{'ts': 10, 'want': 'Left Alone', 'hrv': 4},
            {'ts': 130, 'want': 'left alone', 'hrv': 8},
            {'ts': 250, 'want': 'left alone', 'hrv': None},
            {'ts': None, 'want': 'left alone', 'hrv': 2},
            {'ts': 300, 'want': None, 'hrv': 99},
            {'ts': 310, 'want': '', 'hrv': 99},
            {'ts': 320, 'want': 'company', 'hrv': 10}, 'malformed']
    got = body.conditional_summary('hrv', condition='want', phrase='left alone', src=iter(rows), unit='ms')
    assert got['condition'] == {'channel':'want','value':None,'phrase':'left alone',
        'known':5,'missing':2,'matched':4,'unmatched':1,'share':.8}
    assert (got['row_count'], got['valid_rows'], got['malformed_rows']) == (8,7,1)
    assert (got['selected_rows'], got['n'], got['missing_samples']) == (4,2,2)
    assert got['missing_values'] == got['missing_timestamps'] == 1
    assert got['supported'] and got['mean'] == 6 and got['sd'] == 2
    assert got['unit'] == 'ms' and got['analysis'] == 'descriptive'
    assert got['coverage']['span_seconds'] == 120
    assert got['coverage']['continuous'] is False
    body.rows.assert_not_called()


@pytest.mark.parametrize('bad',[None,True,float('nan'),float('inf'),'5',10**1000])
def test_invalid_numeric_values_are_unknown_never_zero(body,bad):
    got = body.conditional_summary('hrv',src=[{'ts':1,'hrv':bad},{'ts':2,'hrv':0}])
    assert got['n']==1 and got['missing_values']==1 and not got['supported']
    assert 'mean' not in got


def test_all_unknown_conditions_do_not_measure_absence(body):
    got = body.conditional_summary('hrv',condition='want',value='quiet',src=[{'ts':1,'hrv':4}])
    assert got['condition']['share'] is None and got['condition']['missing']==1
    assert got['n']==0 and got['coverage']['span_seconds'] is None
    assert not got['supported'] and 'mean' not in got


def test_duplicate_time_and_invalid_time_cannot_claim_supported_measurement(body):
    got = body.conditional_summary('hrv',src=[{'ts':4,'hrv':1},{'ts':4,'hrv':9},
        {'ts':False,'hrv':3},{'ts':float('nan'),'hrv':4}])
    assert got['n']==2 and got['missing_timestamps']==2
    assert got['coverage']['duplicate_timestamps']==1
    assert got['coverage']['span_seconds'] is None and not got['supported']
    assert 'mean' not in got


def test_exact_condition_keeps_bool_separate_from_numeric_and_accepts_numeric_types(body):
    rows = [{'ts':1,'condition':True,'hrv':9},{'ts':2,'condition':1.,'hrv':4},
            {'ts':3,'condition':1,'hrv':6}]
    got = body.conditional_summary('hrv',condition='condition',value=1,src=rows)
    assert got['selected_rows']==2 and got['mean']==5


@pytest.mark.parametrize('kwargs',[{'min_samples':True},{'min_samples':0},
    {'condition':'want'},{'value':'quiet'},{'condition':'want','value':'quiet','phrase':'quiet'}])
def test_ambiguous_selection_is_refused(body,kwargs):
    with pytest.raises(ValueError): body.conditional_summary('hrv',src=[],**kwargs)


def test_help_teaches_summary_and_observed_time_boundary(body):
    text=body.computation_help()
    assert 'conditional_summary' in text and 'supported=True' in text and 'not continuous duration' in text
