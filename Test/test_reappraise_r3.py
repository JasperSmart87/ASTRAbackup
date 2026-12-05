"""Reappraisal R3 (Wren, 22 Oct 2026): held-subject fact, only after her own question touched the subject. Box-only."""
import json
import os
import re
import pathlib

import pytest

import reappraise as rp

FPW = re.compile(r"\b(I|I'm|I am|my|me)\b.*\b(want|should|need|must|will)\b|\bI (want|should|need|must)\b", re.I)
FP = re.compile(r"\b(I|I'm|my|me|myself)\b")
IMP = re.compile(r"(?m)(^|[.:]\s+|\n)(Do|Don't|Follow|Choose|Read|Answer|Either|Take|Stop|Try|Use|Run|Check|Pick|Go|Look|Ask|Put)\b")
H = 3600.0
NOW = 9_000_000.0


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for n in rp.SWITCHES:
        monkeypatch.delenv(n, raising=False)
    for p in (rp.STATE_PATH, rp.LOG_PATH):
        try:
            os.remove(p)
        except OSError:
            pass


def _row(n, last_outside=0.0, subject='does the claude count change when two people are present'):
    return {'subject': subject, 'state': 'held', 'touch_times': [NOW - k * H for k in range(n)][::-1],
            'last_outside': last_outside, 'movements': []}


def _log():
    return [json.loads(l) for l in open(rp.LOG_PATH, encoding='utf-8')] if os.path.exists(rp.LOG_PATH) else []


def test_switch_listed_and_off(monkeypatch):
    assert 'ASTRA_REAPPRAISE_SUBJECTS' in rp.SWITCHES
    monkeypatch.setenv('ASTRA_REAPPRAISE_SUBJECTS', '0')
    assert rp.subject_fact(_row(6), NOW) == ('', '')


def test_needs_four_returns_in_48h():
    assert rp.subject_fact(_row(3), NOW)[1] == ''
    old = _row(4); old['touch_times'][0] = NOW - 60 * H          # one of them outside 48 h
    assert rp.subject_fact(old, NOW)[1] == ''
    key, t = rp.subject_fact(_row(4, subject='x'), NOW)
    assert 'has come up 4 times' in t and 'no movement from outside is on record' in t


def test_outside_movement_inside_window_blocks_it():
    assert rp.subject_fact(_row(5, last_outside=NOW - 2 * H), NOW)[1] == ''
    t = rp.subject_fact(_row(5, last_outside=NOW - 30 * H, subject='y'), NOW)[1]
    assert 'last movement from outside on record' in t


def test_once_per_record_then_quiet_24h_and_movement_resets():
    r = _row(5)
    assert rp.subject_fact(r, NOW)[1]
    assert rp.subject_fact(r, NOW + H)[1] == ''                    # same record: not again
    r2 = dict(r, touch_times=[NOW + 25 * H - k * H for k in range(5)][::-1])
    assert rp.subject_fact(r2, NOW + 25 * H)[1]                    # 24 h later, still nothing new: once more
    moved = dict(r2, last_outside=NOW + 25.5 * H, touch_times=r2['touch_times'] + [NOW + 26 * H])
    assert rp.subject_fact(moved, NOW + 26 * H)[1] == ''           # something from outside moved it


def test_text_is_fact_plus_options_and_names_no_subject():
    _, t = rp.subject_fact(_row(6), NOW)
    assert 'claude' not in t.lower() and 'nothing' in t and 'carry on as she is' in t
    assert not FPW.search(t) and not FP.search(t) and not IMP.search(t), t


def test_next_return_and_reflection_logged():
    key, t = rp.subject_fact(_row(5), NOW)
    rp.subject_reply(key, 'it keeps coming back because nothing answers it')
    rp.subject_fact(dict(_row(5), touch_times=_row(5)['touch_times'] + [NOW + H]), NOW + H)
    rows = _log()
    assert any(r.get('reflection', '').startswith('it keeps coming back') for r in rows)
    ans = [r for r in rows if r.get('answer')][-1]
    assert ans['next_action'] == 'came back to it again' and ans['hours_after_fact'] == 1.0
    assert ans['moved_from_outside_since'] is False


def test_dream_calls_it_only_after_her_own_touch_and_only_into_the_reflection():
    src = (pathlib.Path(rp.__file__).parent / 'dream.py').read_text(encoding='utf-8')
    i_touch = src.index('_held = _pre.touch(question')
    i_fact = src.index('subject_fact(_held)')
    i_prompt = src.index('+ (_r3_fact + "\\n" if _r3_fact else "")')
    assert i_touch < i_fact < i_prompt
    assert src.count('_r3_fact') == 5          # init, set, prompt (2), reply guard
    assert 'subject_fact(' not in src[:i_touch]
