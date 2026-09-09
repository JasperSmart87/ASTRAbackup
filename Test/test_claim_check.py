import json
import time

import pytest
import claim_check as check


@pytest.fixture(autouse=True)
def isolate(monkeypatch, tmp_path):
    monkeypatch.setattr(check, 'LEDGER', str(tmp_path / 'claims.jsonl'))
    monkeypatch.setattr(check, '_vocab', lambda: (['effort', 'alertness', 'sleepPressure'], {}))


@pytest.mark.parametrize('text', [
    'Current effort is 0.407, which is between the lower and upper bounds (between 0 and 1). '
    'It is not near a scale bound. Shoulder fatigue is high.',
    'My effort is near its lower bound.',
    'My effort is not high.',
    'My effort is measured. My alertness is low.',
    'My effort is measured; the display is highly detailed.',
])
def test_scale_references_and_other_clauses_do_not_claim_low_effort(text):
    assert not any(c['channel'] == 'effort' for c in check.find_claims(text))


def test_positive_and_negative_controls_still_extract_distinct_claims():
    claims = check.find_claims('My effort is high. My alertness is low, and my sleep pressure is high.')
    assert [(r['channel'], r['direction']) for r in claims] == [
        ('effort', 'high'), ('alertness', 'low'), ('sleepPressure', 'high')]
    assert all(r['claim_text'] for r in claims)


def test_decimal_does_not_end_a_clause():
    assert check._clauses('My effort is 0.407 and my alertness is low.') == [
        ' my effort is 0 407 ', ' my alertness is low ']


def test_correction_preserves_original_but_removes_false_feedback(tmp_path):
    wrong = {'kind': 'numeric', 'channel': 'effort', 'direction': 'low',
             'verdict': 'contradicted', 'why': 'incorrect audit', 'at': time.time()}
    right = {**wrong, 'direction': 'high', 'verdict': 'supported', 'why': 'valid audit'}
    original = json.dumps(wrong) + '\n' + json.dumps(right) + '\n'
    path = tmp_path / 'claims.jsonl'
    path.write_text(original, encoding='utf-8')
    identity = check.record_id(wrong)
    assert check.retract(identity, 'Scale name was treated as a claim.', 'native-trial.json')
    assert not check.retract(identity, 'Same correction.', 'native-trial.json')
    assert path.read_text(encoding='utf-8').startswith(original)
    assert len(check._ledger_rows()) == 3
    assert check.calibration()['n'] == 1
    assert check.calibration()['supported'] == 1
    assert 'incorrect audit' not in check.report()
    assert 'valid audit' in check.report()
    with pytest.raises(ValueError):
        check.retract('missing', 'No evidence match.', 'native-trial.json')


def test_future_records_keep_extracted_text_and_checker_version(monkeypatch):
    monkeypatch.setattr(check, '_judge', lambda claim: {**claim, 'verdict': 'cannot settle'})
    check.check('My effort is high.')
    row = check._ledger_rows()[0]
    assert row['checker_version'] == 2 and row['claim_text'] == 'my effort is high'
