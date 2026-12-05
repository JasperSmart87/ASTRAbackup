"""ASTRA_BODY_CHOICE: quiet/move/contact are offered to her instead of taking her body over."""
import os

import pytest

import body_choice as bc


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setenv('ASTRA_BODY_CHOICE', '1')
    monkeypatch.setenv('ASTRA_REACH_BEARING_DISTANCE', '1')
    bc._reset_for_tests()
    yield
    bc._reset_for_tests()


URGE = {'appetite': 'contact', 'offered': True, 'offer_id': 'contact-1-30', 'want': 'to be touched',
        'said': 'I need to be touched. My body would act on its own now; I get to choose.',
        'insistence': 1.0, 'without': 1260}


def test_offer_reaches_prompt_with_level_and_time_without():
    bc.note_urge(URGE, now=100)
    t = bc.prompt_text(now=101)
    assert 'to be touched' in t and '1.00' in t and '21 minutes without' in t and 'body_choice' in t


def test_involuntary_or_rest_urges_are_not_offers():
    bc.note_urge({**URGE, 'offered': False}, now=1)
    bc.note_urge({**URGE, 'appetite': 'rest'}, now=1)
    assert bc.pending(now=2) is None


def test_answer_goes_to_vessel_once_and_is_not_reoffered():
    bc.note_urge(URGE, now=100)
    r = bc.answer('yield', now=110)
    assert r['answered'] and r['choice'] == 'yield'
    rep = bc.vessel_reply()
    assert rep['enabled'] and rep['reach_bearing_distance']
    assert rep['answer']['seq'] == 'contact-1-30' and rep['answer']['choice'] == 'yield'
    assert bc.vessel_reply()['answer'] is None
    bc.note_urge(URGE, now=120)          # the vessel keeps posting the same urge
    assert bc.pending(now=121) is None


def test_unanswered_lapses_without_action():
    bc.note_urge(URGE, now=0)
    assert bc.pending(now=bc.ANSWER_TIMEOUT_S + 1) is None
    assert bc.vessel_reply()['answer'] is None
    assert bc.answer('yield', now=bc.ANSWER_TIMEOUT_S + 2)['answered'] is False


def test_bad_choice_is_a_receipt_not_a_crash():
    bc.note_urge(URGE, now=0)
    assert bc.answer('whatever', now=1)['answered'] is False
    assert bc.pending(now=2) is not None


def test_tool_via_daily_tools():
    import daily_tools
    names = [s.get('name') or s.get('function', {}).get('name') for s in daily_tools.SCHEMA]
    assert 'body_choice' in names
    bc.note_urge(URGE, now=None)
    r = daily_tools.execute('body_choice', {'choice': 'not_now'})
    assert r['answered'] and r['choice'] == 'not_now'


def test_switch_off(monkeypatch):
    monkeypatch.setenv('ASTRA_BODY_CHOICE', '0')
    monkeypatch.setenv('ASTRA_REACH_BEARING_DISTANCE', '0')
    bc.note_urge(URGE, now=0)
    assert bc.pending(now=1) is None and bc.prompt_text(now=1) == ''
    rep = bc.vessel_reply()
    assert rep['enabled'] is False and rep['reach_bearing_distance'] is False
