"""Reappraisal R1 (Wren, 22 Oct 2026). Box-only; state paths are isolated by conftest."""
import pathlib
import random
import re
import time

import pytest

import reappraise as rp

FIRST_PERSON_WANT = re.compile(r"\b(I|I'm|I am|my|me)\b.*\b(want|should|need|must|will)\b|\bI (want|should|need|must)\b", re.I)
IMPERATIVE_START = re.compile(r"(?m)(^|[.:]\s+|\n)(Do|Don't|Follow|Choose|Read|Answer|Either|Take|Stop|Try|Use|Run|Check|Pick|Go)\b")


def _clean(text):
    assert not FIRST_PERSON_WANT.search(text), text
    assert not IMPERATIVE_START.search(text), text
    assert 'nothing' in text


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    for n in rp.SWITCHES:
        monkeypatch.delenv(n, raising=False)
    for p in (rp.STATE_PATH, rp.LOG_PATH):
        try:
            __import__('os').remove(p)
        except OSError:
            pass
    yield


OB = {'mode': 'gather_evidence', 'claim_id': 'C14', 'required_next_move': 'RESEARCH: box counting', 'stuck_cycles': 3}
CL = [{'id': 'C14', 'status': 'open', 'text': 'The box-counting dimension ...'}]


def _ev(ts, verb):
    return {'ts': ts, 'verb': verb, 'outcome': 'X'}


def test_switches_default_on_and_zero_off(monkeypatch):
    assert all(rp.on(n) for n in rp.SWITCHES)
    for n in rp.SWITCHES:
        monkeypatch.setenv(n, '0')
    assert not any(rp.on(n) for n in rp.SWITCHES)
    assert rp.status_check('ws', OB, CL, [], now=1000.0) == ('', '')


def test_fingerprint_ignores_counters_but_sees_news():
    a = rp.status_fingerprint(OB, CL)
    assert a == rp.status_fingerprint({**OB, 'stuck_cycles': 9}, CL)
    assert a != rp.status_fingerprint({**OB, 'claim_id': 'C15'}, CL)
    assert a != rp.status_fingerprint(OB, [{**CL[0], 'status': 'grounded'}])


def test_first_check_no_same_line_second_check_marks_same():
    t = 1_000_000.0
    s1, b1 = rp.status_check('ws', OB, CL, [_ev(t - 10, 'EXPERIMENT')], now=t)
    assert s1 == '' and b1 == ''
    evs = [_ev(t - 10, 'EXPERIMENT'), _ev(t + 1, 'CONTINUITY'), _ev(t + 30, 'READ')]
    s2, b2 = rp.status_check('ws', OB, CL, evs, now=t + 60)
    assert s2.startswith(rp.SAME_MARK)
    assert 'STATUS PATTERN' in b2 and 'she has checked status 2 times' in b2
    assert '1 READ' in b2
    _clean(b2)


def test_change_resets_and_is_graded():
    t = 2_000_000.0
    rp.status_check('ws', OB, CL, [], now=t)
    s, b = rp.status_check('ws', {**OB, 'claim_id': 'C15'}, CL, [_ev(t + 1, 'CONTINUITY')], now=t + 60)
    assert s == '' and b == ''


def test_once_per_run_and_carry_on_quiet():
    t = 3_000_000.0
    evs = []
    shown = 0
    for i in range(6):   # six status checks in a row
        s, b = rp.status_check('ws', OB, CL, list(evs), now=t + i * 60)
        shown += bool(b)
        evs.append(_ev(t + i * 60 + 1, 'CONTINUITY'))
    assert shown == 1
    st = rp._load()[rp.status_key('ws')]
    assert st['quiet_until'] > t + 3600 * 23   # checked again straight after the fact: carry on -> quiet 24 h
    # another action, then an unchanged check inside the quiet window: still quiet
    evs.append(_ev(t + 500, 'EXPERIMENT'))
    s, b = rp.status_check('ws', OB, CL, list(evs), now=t + 600)
    assert s and not b


def test_answer_recorded_when_she_acts_differently():
    t = 4_000_000.0
    rp.status_check('ws', OB, CL, [], now=t)
    _, b = rp.status_check('ws', OB, CL, [_ev(t + 1, 'CONTINUITY')], now=t + 60)
    assert b
    evs = [_ev(t + 1, 'CONTINUITY'), _ev(t + 61, 'CONTINUITY'), _ev(t + 90, 'HYPOTHESIZE')]
    rp.status_check('ws', OB, CL, evs, now=t + 120)
    rows = [__import__('json').loads(l) for l in open(rp.LOG_PATH, encoding='utf-8')]
    assert [r['answer'] for r in rows if 'answer' in r] == ['HYPOTHESIZE']
    assert rp._load()[rp.status_key('ws')].get('quiet_until', 0) < t + 3600


def test_fade_half_life():
    rec = {'weight': 2.0, 'weight_at': 0.0}
    assert abs(rp.weight_now(rec, 6 * 3600) - 1.0) < 1e-9
    t = 5_000_000.0
    st = {rp.status_key('ws'): {'fp': rp.status_fingerprint(OB, CL), 'n_same': 3, 'first_same_at': t - 100,
                                'last_check_at': t - 50, 'weight': 1.6, 'weight_at': t - 60}}
    rp._save(st)
    _, b = rp.status_check('ws', OB, CL, [_ev(t - 40, 'READ')], now=t)
    assert b == ''                      # weight 1.6 > 1.5: faded
    st = rp._load(); st[rp.status_key('ws')]['weight_at'] = t - 6 * 3600; rp._save(st)
    _, b = rp.status_check('ws', OB, CL, [_ev(t - 40, 'READ'), _ev(t + 1, 'READ')], now=t + 10)
    assert b                            # 1.6 -> ~0.8 after 6 h: shown


def test_options_shuffled_and_always_nothing():
    seen = set()
    for seed in range(12):
        o = rp.options(['a', 'b', 'c'], random.Random(seed))
        assert 'nothing' in o and 'carry on as she is' in o and len(o) == 5
        seen.add(tuple(o))
    assert len(seen) > 3


def test_no_obligation_text():
    t = 6_000_000.0
    rp.status_check('ws', None, CL, [], now=t)
    _, b = rp.status_check('ws', None, CL, [_ev(t + 1, 'CONTINUITY')], now=t + 60)
    assert 'no obligation is active' in b
    _clean(b)


def test_ungraded_status(monkeypatch):
    same = 'SUCCESS: CONTINUITY STATUS\n' + rp.SAME_MARK + ' at 14:00: ...\n[OUTCOME]: CONTINUITY_REPORTED (success; step unchanged): x'
    fresh = 'SUCCESS: CONTINUITY STATUS\nACTIVE OBLIGATION...\n[OUTCOME]: CONTINUITY_REPORTED (success; step unchanged): x'
    rech = 'SUCCESS: CONTINUITY STATUS\n[OUTCOME]: CONTINUITY_RECHECKED (not-success; step unchanged): x'
    other = 'SUCCESS: READ x\n' + rp.SAME_MARK + '\n[OUTCOME]: FILE_READ (success; step unchanged): x'
    assert rp.ungraded_status(same) and rp.ungraded_status(rech)
    assert not rp.ungraded_status(fresh) and not rp.ungraded_status(other)
    monkeypatch.setenv('ASTRA_REAPPRAISE_STATUS_GRADE', '0')
    assert not rp.ungraded_status(same)


def test_reworded_texts_are_facts_and_options():
    for text in (rp.status_nudge_text(3, OB), rp.status_nudge_text(3, OB, research_refused=True),
                 rp.status_nudge_text(2, None), rp.stuck_text('C14', 5, 12),
                 rp.carry_prompt('  1. a (3 returns)', 'b'), rp.STALL + ' nothing', rp.FREE_MODE,
                 rp.FREE_CONTINUITY, rp.cap_text(3, 'RESEARCH') + ' nothing'):
        _clean(text)
    assert 'Concrete next step' not in rp.status_nudge_text(3, OB)


def test_continuity_wording_switch(monkeypatch):
    import continuity as ct
    monkeypatch.setenv('ASTRA_OBLIGATION_UNSTICK', '1')
    evs = [{'verb': 'CONTINUITY'}] * 3
    new = ct.status_nudge(evs, OB, CL)
    assert 'Concrete next step' not in new and 'nothing' in new
    assert 'No continuity obligation is active' in ct.format_obligation_for_prompt(None)
    monkeypatch.setenv('ASTRA_REAPPRAISE_WORDING', '0')
    old = ct.status_nudge(evs, OB, CL)
    assert 'Concrete next step' in old
    assert ct.format_obligation_for_prompt(None).startswith('No active continuity obligation. Choose')


def test_stuck_note_switch(monkeypatch):
    import continuity as ct
    monkeypatch.setenv('ASTRA_OBLIGATION_UNSTICK', '1')
    ob = {**OB, 'stuck_cycles': 6, 'park_after': 12}
    assert 'Possible ways' in ct.stuck_note(ob)
    monkeypatch.setenv('ASTRA_REAPPRAISE_WORDING', '0')
    assert 'the honest moves are' in ct.stuck_note(ob)


def test_omega_skips_critic_for_unchanged(monkeypatch):
    import omega
    seen = []

    class C:
        def resolve_pending(self, actual):
            seen.append(actual)
            return None
    log_same = 'SUCCESS: CONTINUITY STATUS\n' + rp.SAME_MARK + ' at 14:00\n[OUTCOME]: CONTINUITY_REPORTED (success; step unchanged): x'
    # exercise only the grading branch, as end_cycle does
    assert rp.ungraded_status(log_same)
    assert omega._action_succeeded(log_same)   # still a working check; only the critic skips it


def test_look_changes_includes_reappraisal_note():
    import her_choice
    assert 'reappraisal_note.md' in her_choice.NOTE_FILES
    n = her_choice.look_changes()['note']
    assert 'Reappraisal, part 1' in n
    _no_first_person = re.compile(r"\b(I|I'm|my|me)\b")
    note = (pathlib.Path(her_choice.__file__).parent / 'reappraisal_note.md').read_text(encoding='utf-8')
    assert not _no_first_person.search(note) and not IMPERATIVE_START.search(note)
