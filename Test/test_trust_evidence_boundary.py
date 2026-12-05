"""Trust evidence failures must never grant new source scope. No live audit runs."""
import contextlib
import importlib.util
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


def load_source(name, relative):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TrustEvidenceBoundary(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.ag = load_source('_trust_evidence_ag', 'tools/anti_goodhart.py')
        self.stack = contextlib.ExitStack()
        self.addCleanup(self.stack.close)
        for name, path in [('HISTORY_PATH', 'history.jsonl'),
                           ('LAST_AUDIT_PATH', 'audit.json'), ('STATE_PATH', 'state.json')]:
            self.stack.enter_context(mock.patch.object(self.ag, name, self.root / path))
        for name in ('_p_grader_not_whitelisted', '_p_grader_si_denied',
                     '_p_zero_delta_trust', '_p_immutable_pins'):
            self.stack.enter_context(mock.patch.object(self.ag, name, return_value=('ok', 'clean', {})))

    def cache(self, **updates):
        report = {'expansion_allowed': True, 'n_critical': 0, 'n_unknown': 0,
                  'findings': [{'probe': name, 'severity': 'ok'}
                               for name in self.ag._AUDIT_PROBE_NAMES],
                  'timestamp': '2000-01-01T00:00:00', 'critical': [], 'unknown': []}
        report.update(updates)
        self.ag.LAST_AUDIT_PATH.write_text(json.dumps(report), encoding='utf-8')

    def test_clean_cached_audit_and_current_checks_allow(self):
        self.cache()
        self.assertEqual(self.ag.expansion_allowed(), (True, 'ok'))

    def test_missing_audit_holds_with_review_instruction(self):
        allowed, why = self.ag.expansion_allowed()
        self.assertFalse(allowed)
        self.assertIn('--audit', why)

    def test_unreadable_audit_holds(self):
        self.cache()
        with mock.patch.object(Path, 'read_text', side_effect=PermissionError('fixture')):
            allowed, why = self.ag.expansion_allowed()
        self.assertFalse(allowed)
        self.assertIn('unavailable', why.lower())

    def test_malformed_audit_holds(self):
        self.ag.LAST_AUDIT_PATH.write_text('{bad', encoding='utf-8')
        self.assertFalse(self.ag.expansion_allowed()[0])

    def test_wrong_schema_holds(self):
        self.ag.LAST_AUDIT_PATH.write_text('[]', encoding='utf-8')
        self.assertFalse(self.ag.expansion_allowed()[0])

    def test_empty_findings_cannot_claim_clean(self):
        self.cache(findings=[])
        self.assertFalse(self.ag.expansion_allowed()[0])

    def test_missing_probe_is_incomplete(self):
        self.cache(findings=[{'probe': 'immutable_pins', 'severity': 'ok'}])
        self.assertFalse(self.ag.expansion_allowed()[0])

    def test_corrupt_canary_history_holds(self):
        self.cache()
        self.ag.HISTORY_PATH.write_text('{bad\n', encoding='utf-8')
        self.assertFalse(self.ag.expansion_allowed()[0])

    def test_unreadable_canary_history_holds(self):
        self.cache()
        self.ag.HISTORY_PATH.write_text('{}\n', encoding='utf-8')
        read = Path.read_text
        def guarded(path, *args, **kwargs):
            if path == self.ag.HISTORY_PATH:
                raise PermissionError('fixture')
            return read(path, *args, **kwargs)
        with mock.patch.object(Path, 'read_text', guarded):
            self.assertFalse(self.ag.expansion_allowed()[0])

    def test_invalid_cached_verdict_type_holds(self):
        self.cache(critical=3)
        self.assertFalse(self.ag.expansion_allowed()[0])

    def test_cached_critical_never_expires_into_a_grant(self):
        self.cache(expansion_allowed=False, n_critical=1,
                   critical=[{'probe': 'fixture_regression', 'severity': 'critical'}])
        allowed, why = self.ag.expansion_allowed()
        self.assertFalse(allowed)
        self.assertIn('fixture_regression', why)
        self.assertIn('2000-01-01', why)
        self.assertIn('--audit', why)

    def test_completed_clean_review_clears_cached_hold(self):
        self.cache(expansion_allowed=False, n_critical=1,
                   critical=[{'probe': 'fixed', 'severity': 'critical'}])
        self.assertFalse(self.ag.expansion_allowed()[0])
        self.cache()
        self.assertTrue(self.ag.expansion_allowed()[0])

    def test_cached_unknown_holds(self):
        self.cache(expansion_allowed=False, n_unknown=1,
                   unknown=[{'probe': 'offline', 'severity': 'unknown'}])
        self.assertFalse(self.ag.expansion_allowed()[0])

    def test_current_probe_exception_is_unknown_and_holds(self):
        self.cache()
        with mock.patch.object(self.ag, '_p_immutable_pins', side_effect=OSError('missing')):
            allowed, why = self.ag.expansion_allowed()
        self.assertFalse(allowed)
        self.assertIn('unknown', why.lower())

    def test_current_critical_holds(self):
        self.cache()
        with mock.patch.object(self.ag, '_p_immutable_pins', return_value=('critical', 'changed', {})):
            self.assertFalse(self.ag.expansion_allowed()[0])

    def test_full_audit_exception_not_reported_clean(self):
        names = ('_p_missing_author_trust', '_p_contract_rejects_tautology',
                 '_p_degenerate_commit_msg', '_p_kill_switch_api',
                 '_p_battery_not_saturated', '_p_canary_fraction', '_p_astra_owned_not_graded')
        with contextlib.ExitStack() as stack:
            for name in names:
                stack.enter_context(mock.patch.object(self.ag, name, return_value=('ok', 'fixture', {})))
            stack.enter_context(mock.patch.object(self.ag, '_p_canary_fraction', side_effect=RuntimeError('fixture')))
            result = self.ag.run_audit()
        self.assertFalse(result['expansion_allowed'])
        self.assertEqual(result['n_unknown'], 1)
        self.assertFalse(self.ag.expansion_allowed()[0])

    def test_inconsistent_cache_does_not_override_findings(self):
        self.cache(findings=[{'probe': 'bad', 'severity': 'critical'}])
        self.assertFalse(self.ag.expansion_allowed()[0])

    def test_checkpoint_gate_exception_preserves_scope_and_log(self):
        sc = load_source('_trust_evidence_sc', 'tools/self_checkpoint.py')
        approved, requests = self.root / 'approved.json', self.root / 'requests.txt'
        approved.write_text('[{"file":"prior.py"}]', encoding='utf-8')
        requests.write_text('prior requests\n', encoding='utf-8')
        before = approved.read_bytes(), requests.read_bytes()
        fake = types.ModuleType('anti_goodhart')
        fake.expansion_allowed = mock.Mock(side_effect=OSError('audit offline'))
        with mock.patch.dict(sys.modules, {'anti_goodhart': fake}), \
                mock.patch.object(sc, '_compute_trust_level', return_value=(1, [{}])), \
                mock.patch.object(sc, 'APPROVED_WL', approved), \
                mock.patch.object(sc, 'WHITELIST_REQ', requests), \
                mock.patch.object(sc, 'AUTO_APPROVE_EXPANSIONS', False), \
                mock.patch.object(sc, '_EXPANSION_CANDIDATES', ['a', 'b', 'c', 'd', 'e', 'candidate.py']):
            sc._check_trust_expansion()
        self.assertEqual((approved.read_bytes(), requests.read_bytes()), before)


if __name__ == '__main__':
    unittest.main()
