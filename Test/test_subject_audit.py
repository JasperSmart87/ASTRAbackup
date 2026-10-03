from unittest.mock import patch
import body_curiosity as body
import threshold_audit as audit


def test_live_match_score_rejects_scaffold_and_single_word_matches():
    assert body._subject_overlap_score(set(), {'word'}) is None
    assert body._subject_overlap_score({'higher','than','offer'}, {'higher','than','point'}) is None
    assert body._subject_overlap_score({'touch','warm'}, {'touch','cold'}) is None
    assert body._subject_overlap_score({'touch','warm','hand'}, {'touch','warm','skin'}) == 2/3


def test_audit_uses_the_live_matcher_and_labels_its_proxy():
    rows = [{'text':str(i),'born':1000+i,'parent':'p' if i%2 else None} for i in range(8)]
    with patch.object(audit,'MIN_SAMPLES',1), patch.object(body,'load',return_value=rows), \
         patch.object(body,'SUBJECT_COOLDOWN_S',100), patch.object(body,'_subject_words',return_value={'same','words'}), \
         patch.object(body,'_subject_overlap_score',return_value=None) as score:
        result = audit.check_subject_overlap()
    assert score.call_count == 28
    assert result['rests_repeats'] == 0
    assert result['rests_new_subjects'] == 0
    assert 'proxy' in result['label_basis']
