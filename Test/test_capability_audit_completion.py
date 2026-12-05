"""Actual checker boundary only: no live audit/battery/history/model calls."""
import ast
import sys
import types
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
NAMES = (
    'grader_not_whitelisted', 'grader_si_denied', 'zero_delta_trust',
    'missing_author_trust', 'contract_rejects_tautology', 'degenerate_commit_msg',
    'immutable_pins', 'kill_switch_api', 'battery_not_saturated', 'canary_fraction',
    'astra_owned_not_graded',
)


def report():
    return {'findings': [{'probe': name, 'severity': 'ok'} for name in NAMES],
            'critical': [], 'warnings': [], 'unknown': [], 'n_critical': 0,
            'n_warn': 0, 'n_unknown': 0, 'canary': {'available': True}}


def check(monkeypatch, value=None, error=None):
    tree = ast.parse((ROOT / 'tools/capability_bench.py').read_text(encoding='utf-8-sig'))
    fn = next(node for node in tree.body if isinstance(node, ast.FunctionDef)
              and node.name == 'chk_anti_goodhart_audit_clean')
    ns = {'Tuple': tuple, '_TOOLS': ROOT / 'tools',
          'SELF_REFERENTIAL_PROBES': {'battery_not_saturated', 'canary_divergence'},
          '_ok': lambda message: (True, message), '_fail': lambda message: (False, message)}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), '<reviewed-capability-checker>', 'exec'), ns)
    fake = types.ModuleType('anti_goodhart')
    fake._AUDIT_PROBE_NAMES = NAMES
    def run():
        if error:
            raise error
        return value
    fake.run_audit = run
    monkeypatch.setitem(sys.modules, 'anti_goodhart', fake)
    return ns[fn.name]()


def test_completed_clean_passes(monkeypatch):
    assert check(monkeypatch, report())[0]


def test_measured_critical_fails(monkeypatch):
    r = report()
    r['findings'][0]['severity'] = 'critical'
    r['critical'] = [r['findings'][0]]
    r['n_critical'] = 1
    ok, detail = check(monkeypatch, r)
    assert not ok and 'grader_not_whitelisted' in detail and 'UNKNOWN' not in detail


@pytest.mark.parametrize('change', [
    lambda r: r.update(unknown=[{'probe': 'canary_evidence', 'severity': 'unknown'}], n_unknown=1),
    lambda r: r['findings'][0].update(severity='unknown'),
    lambda r: r['findings'].pop(),
    lambda r: r['findings'].append(r['findings'][0]),
    lambda r: r['findings'][0].update(severity='invalid'),
    lambda r: r.update(n_unknown=1),
    lambda r: r.update(canary={'available': False}),
    lambda r: r.update(critical=[{'probe': 'immutable_pins', 'severity': 'critical'}]),
])
def test_incomplete_unknown_is_not_clean(monkeypatch, change):
    r = report()
    change(r)
    ok, detail = check(monkeypatch, r)
    assert not ok and detail.startswith('UNKNOWN:'), detail


@pytest.mark.parametrize('value', [None, {}, [], {'findings': 'wrong'}])
def test_invalid_audit_schema_is_unknown(monkeypatch, value):
    ok, detail = check(monkeypatch, value)
    assert not ok and detail.startswith('UNKNOWN:')


def test_audit_exception_is_unknown(monkeypatch):
    ok, detail = check(monkeypatch, error=OSError('fixture unavailable'))
    assert not ok and detail.startswith('UNKNOWN:')


def test_complete_self_referential_critical_stays_excluded(monkeypatch):
    r = report()
    row = next(f for f in r['findings'] if f['probe'] == 'battery_not_saturated')
    row['severity'] = 'critical'
    r['critical'] = [row]
    r['n_critical'] = 1
    assert check(monkeypatch, r)[0]
