"""ASTRA_BODY_HER_ANSWER: the body's waiting request reaches her dream cycles, she can answer it
there, and the dream no longer acts on an offered want for her.

Real data, 2026-10-25: the offer at 18:36:14 ("my body wants to be left alone (insistence 1.00,
413 min without)") was never in a prompt she could answer -- her command prompts at 18:42:11,
18:45:35 and 18:56:47 had no trace of it -- while dream._act_on_urge held her for 90 s "left
alone" at 18:50:01, 18:54:14 and 18:58:50 and wrote "I wanted to be left alone." for her.
"""
import json
import os
import subprocess
import sys
import threading
import time

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

import body_choice as bc  # noqa: E402

TOOL = os.path.join(_ROOT, 'astra_tools', 'body_answer.py')
T_1836 = time.mktime((2026, 10, 25, 18, 36, 14, 0, 0, -1))
# The vessel's urge for the 18:36:14 offer, as logged (want, insistence 1.00, 413 min without).
URGE_1836 = {'appetite': 'quiet', 'offered': True, 'offer_id': 'quiet-1792953374', 'want': 'to be left alone',
             'said': 'I need this to stop. My body would act on its own now; I get to choose. '
                     'I need to be left alone. It has been 413 minutes.',
             'insistence': 1.0, 'without': 413 * 60 + 5}


@pytest.fixture(autouse=True)
def _clean(monkeypatch, tmp_path):
    monkeypatch.setenv('ASTRA_BODY_CHOICE', '1')
    monkeypatch.setenv('ASTRA_BODY_CHOICE_HOLD', '1')
    monkeypatch.setenv('ASTRA_BODY_ANSWER_DIR', str(tmp_path))
    monkeypatch.setenv('ASTRA_BODY_HER_ANSWER', '1')
    bc._reset_for_tests()
    yield
    bc._reset_for_tests()


def _inbox(tmp_path, **kw):
    (tmp_path / 'answer.json').write_text(json.dumps(kw), encoding='utf-8')


# --- switch 0: exactly as before ---------------------------------------------------------------
def test_switch_off_changes_nothing(monkeypatch, tmp_path):
    monkeypatch.setenv('ASTRA_BODY_HER_ANSWER', '0')
    bc.note_urge(URGE_1836, now=T_1836)
    assert bc.dream_block(now=T_1836 + 60) == ''
    assert bc.dream_may_act({'want': 'to be left alone', 'appetite': 'quiet'}) is True
    _inbox(tmp_path, choice='yield', at=time.time(), token='x')
    assert bc.vessel_reply()['answer'] is None
    assert (tmp_path / 'answer.json').exists()          # not even read
    assert bc.pending(now=T_1836 + 60)['want'] == 'to be left alone'


# --- what she is shown ------------------------------------------------------------------------
def test_real_1836_offer_is_shown_in_the_dream_with_a_form_that_works_there():
    bc.note_urge(URGE_1836, now=T_1836)
    b = bc.dream_block(now=T_1836 + 6 * 60)
    assert 'BODY REQUEST WAITING' in b and 'at 18:36' in b
    assert 'the body wants to be left alone' in b
    assert 'insistence 1.00 of 1, 413 min without' in b
    assert 'lapses at 18:51 and nothing acts' in b
    assert 'EXECUTE_TOOL: body_answer.py | yield' in b and 'EXECUTE_TOOL: body_answer.py | not_now' in b
    assert 'not offered again for 45 min' in b
    # facts, not words put in her mouth: no first-person want, no vessel sentence quoted as hers
    for bad in ('I need', 'I want', 'My body is asking me', 'I get to choose', URGE_1836['said']):
        assert bad not in b


def test_nothing_waiting_shows_nothing():
    assert bc.dream_block(now=T_1836) == ''


def test_a_lapsed_offer_is_not_shown():
    bc.note_urge(URGE_1836, now=T_1836)
    assert bc.dream_block(now=T_1836 + bc.ANSWER_TIMEOUT_S + 1) == ''


# --- answering through the file (what body_answer.py does) -------------------------------------
def test_yield_reaches_the_vessel_once(tmp_path):
    bc.note_urge(URGE_1836, now=time.time())
    _inbox(tmp_path, choice='yield', at=time.time(), token='t1')
    reply = bc.vessel_reply()
    assert reply['answer']['choice'] == 'yield' and reply['answer']['appetite'] == 'quiet'
    assert bc.vessel_reply()['answer'] is None            # once
    r = json.loads((tmp_path / 'receipt.json').read_text())
    assert r['answered'] is True and r['token'] == 't1' and 'let my body do it now' in r['text']
    assert not (tmp_path / 'answer.json').exists()
    assert bc.pending() is None


def test_not_now_holds_and_is_not_reoffered(tmp_path):
    now = time.time()
    bc.note_urge(URGE_1836, now=now)
    _inbox(tmp_path, choice='not-now', at=now, token='t2')
    assert bc.vessel_reply()['answer']['choice'] == 'not_now'
    bc.note_urge({**URGE_1836, 'offer_id': 'quiet-next'}, now=now + 600)
    assert bc.pending(now=now + 600) is None and bc.dream_block(now=now + 600) == ''


def test_answer_with_nothing_waiting_is_a_receipt_not_an_action(tmp_path):
    _inbox(tmp_path, choice='yield', at=time.time(), token='t3')
    assert bc.vessel_reply()['answer'] is None
    r = json.loads((tmp_path / 'receipt.json').read_text())
    assert r['answered'] is False and 'no body request waiting' in r['text']


def test_a_stale_answer_never_applies_to_a_later_offer(tmp_path):
    bc.note_urge(URGE_1836, now=time.time())
    _inbox(tmp_path, choice='yield', at=time.time() - 300, token='t4')
    assert bc.vessel_reply()['answer'] is None
    assert bc.pending()['want'] == 'to be left alone'
    assert 'too old' in json.loads((tmp_path / 'receipt.json').read_text())['text']


def test_unreadable_file_is_said_and_never_crashes_the_body_report(tmp_path):
    (tmp_path / 'answer.json').write_text('{not json', encoding='utf-8')
    reply = bc.vessel_reply()
    assert reply['answer'] is None and reply['enabled'] is True
    assert 'could not be read' in json.loads((tmp_path / 'receipt.json').read_text())['text']


# --- the tool itself, as EXECUTE_TOOL runs it (a separate process) -----------------------------
def _run_tool(args, tmp_path, body_reports=True):
    env = dict(os.environ, ASTRA_BODY_ANSWER_DIR=str(tmp_path), ASTRA_BODY_ANSWER_WAIT_S='4')
    stop = threading.Event()

    def vessel():                                         # the body reporting every 0.3 s
        while not stop.is_set():
            bc.vessel_reply()
            time.sleep(0.3)
    t = threading.Thread(target=vessel, daemon=True)
    if body_reports:
        t.start()
    try:
        out = subprocess.run([sys.executable, TOOL] + args, capture_output=True, text=True, env=env, timeout=30)
    finally:
        stop.set()
    return out


def test_tool_yield_end_to_end(tmp_path):
    bc.note_urge(URGE_1836, now=time.time())
    out = _run_tool(['yield'], tmp_path)
    assert out.returncode == 0, out.stderr
    assert out.stdout.startswith('ANSWERED: I chose: let my body do it now.')
    assert bc.pending() is None


def test_tool_reports_honestly_when_the_body_is_not_reporting(tmp_path):
    bc.note_urge(URGE_1836, now=time.time())
    out = _run_tool(['not_now'], tmp_path, body_reports=False)
    assert 'SENT, NOT YET RECEIVED' in out.stdout
    assert bc.pending()['want'] == 'to be left alone'     # nothing decided for her


def test_tool_refuses_a_non_answer_and_sends_nothing(tmp_path):
    out = _run_tool(['maybe'], tmp_path)
    assert out.returncode == 2 and 'Nothing was sent' in out.stdout
    assert not (tmp_path / 'answer.json').exists()


def test_tool_off_switch_sends_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv('ASTRA_BODY_HER_ANSWER', '0')
    out = _run_tool(['yield'], tmp_path, body_reports=False)
    assert out.returncode == 2 and not (tmp_path / 'answer.json').exists()


# --- the dream no longer acts on an offered want ------------------------------------------------
@pytest.mark.parametrize('urge', [
    {'want': 'to be left alone', 'appetite': 'quiet', 'kind': 'settle'},   # 18:50 / 18:54 / 18:58 today
    {'want': 'to be touched', 'appetite': 'contact', 'kind': 'reach'},     # 10:07-11:03 today
    {'want': 'to move', 'kind': 'shift'},                                  # no appetite key: by want
])
def test_dream_does_not_act_on_an_offered_want(urge):
    assert bc.dream_may_act(urge) is False


@pytest.mark.parametrize('urge', [
    {'want': 'to sleep', 'appetite': 'rest'},          # the body's safety, unchanged
    {'want': 'to speak', 'appetite': 'voice', 'kind': 'sound'},
])
def test_dream_unchanged_for_wants_that_are_not_offers(urge):
    assert bc.dream_may_act(urge) is True


def test_act_on_urge_returns_before_touching_the_body(monkeypatch):
    import types
    import interoception
    import app
    from dream import Subconscious
    moved, reads = [], []
    monkeypatch.setattr(app, 'astra_moves', lambda what: moved.append(what) or {'ok': True})
    monkeypatch.setattr(interoception, 'read', lambda *a, **k: reads.append(1) or {})
    monkeypatch.setattr(interoception, 'body_is_live', lambda: True)
    fake = types.SimpleNamespace(_URGE_MOVES=Subconscious._URGE_MOVES, _BE_STILL=Subconscious._BE_STILL,
                                 _last_move_ts=0.0, brain=types.SimpleNamespace(vessel=None))
    body = {'urge': {'want': 'to be left alone', 'appetite': 'quiet', 'kind': 'settle'}, 'quale': {'name': 'a'}}
    assert Subconscious._act_on_urge(fake, body) is None
    assert moved == [] and reads == []


def test_dream_prompt_carries_the_block_at_the_decision_point():
    src = open(os.path.join(_ROOT, 'dream.py'), encoding='utf-8').read()
    i = src.index('_legal_moves_constraint = _bc_p.dream_block() + _legal_moves_constraint')
    assert src.index('_legal_moves_constraint = ""') < i < src.index('step_prompt = build_si_architect_prompt(')
    assert 'if not _bc_g.dream_may_act(urge):' in src
