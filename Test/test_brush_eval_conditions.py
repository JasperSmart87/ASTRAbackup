"""Test the evaluator. Synthetic cases here are never Astra learning evidence."""
import copy
import numpy as np
from tools import brush_eval


def rows():
    return [{'before': {'mean_rgb': [.5]*3, 'std_rgb': [spread]*3, 'coverage': .5},
             'action': {'alpha': alpha, 'colour_rgb': [0, 0, 1]}, 'meta': {}}
            for spread, alpha in zip((.015, .05, .13, .28, .5), (.1, .25, .4, .55, .7))]


class Oracle:
    def __init__(self, kind='exact'):
        self.kind = kind

    def predict(self, features):
        result = []
        for row in features:
            factor = 1 - row[10] if self.kind == 'exact' else 1 + row[10] if self.kind == 'reversed' else 1
            result.append([0, 0, 0, *(np.asarray(row[3:6])*factor), 0])
        return np.asarray(result)


def test_exact_wash_rule_can_fail_cross_canvas_correlation_but_pass_paired_check():
    cases = rows()
    original = copy.deepcopy(cases)
    alpha = [r['action']['alpha'] for r in cases]
    exact_spread = [(1-r['action']['alpha'])*r['before']['std_rgb'][0] for r in cases]
    assert np.corrcoef(alpha, exact_spread)[0, 1] > .9
    assert brush_eval.paired_alpha_check(Oracle(), cases)['pass']
    assert cases == original


def test_wrong_direction_and_constant_predictions_fail():
    for kind in ('reversed', 'constant'):
        assert not brush_eval.paired_alpha_check(Oracle(kind), rows())['pass']


def test_too_few_informative_cases_cannot_pass():
    assert not brush_eval.paired_alpha_check(Oracle(), rows()[:4])['pass']
    cases = rows()
    for row in cases:
        row['before']['std_rgb'] = [0, 0, 0]
    assert not brush_eval.paired_alpha_check(Oracle(), cases)['pass']
