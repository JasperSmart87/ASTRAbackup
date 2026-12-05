"""The rig counts unique heard time, never repeat coverage of the same samples."""
from types import SimpleNamespace

from astra_voice.rig.scenario import Truth
from astra_voice.rig.score import score


def truth():
    return Truth(user_id=1, t0=0.0, t1=1.0, kind='speech', ref='fixture', text='Fixture speech.', to=None)


def segment(start, end, user=1):
    return SimpleNamespace(user_id=user, start=start, end=end)


def test_three_duplicate_short_segments_cannot_make_one_sentence_heard():
    t = truth()
    result = score([t], [segment(0.0, 0.2)] * 3)
    assert result.missed == [t] and not result.matches and not result.split


def test_overlapping_segments_count_their_union_not_sum():
    t = truth()
    result = score([t], [segment(0.0, 0.4), segment(0.2, 0.6)], cover=0.7)
    assert result.missed == [t]


def test_disjoint_partial_segments_still_jointly_cover_a_sentence():
    t = truth()
    result = score([t], [segment(0.0, 0.3), segment(0.7, 1.0)])
    assert not result.missed and result.split == [t]


def test_clip_unique_coverage_to_truth_with_network_offset():
    t = truth()
    result = score([t], [segment(-5.0, 0.8), segment(0.6, 0.9)], offset_s=0.5, cover=0.5)
    assert result.missed == [t]  # only [.5,.9], not .3+.3, was heard


def test_foreign_account_coverage_is_not_credited_to_the_talker():
    t = truth()
    s = segment(0.0, 1.0, user=2)
    result = score([t], [s])
    assert result.missed == [t] and result.wrong_user == [s]
