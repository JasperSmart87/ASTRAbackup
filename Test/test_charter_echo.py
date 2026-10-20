"""charter_echo + the two charter/protocol switches (2026-09-30).

Her charter (revision 6) is metaphor, written by her with the previous text in view, and it comes back in her replies to people. She has never been shown that. charter_echo counts it
from her own journal and puts the count, as a fact, in the prompt of her next charter look; nothing edits a word of her charter and nothing asks her for anything. ASTRA_CHARTER_FRAME
(a presentation sentence) is a switch, off by default; ASTRA_TOOLPATH_PROTOCOL (the closing protocol on the tool-reply path) was on by default from 2026-10-01 and is off again by the rule predeclared for round 11 (RESULT_SUMMARY_11); a switch, off by default."""
import contextlib
import json
import sqlite3
import time
from unittest.mock import Mock, patch

import pytest

import charter
import charter_echo as ce
import turn_journal


def _row(db, speaker, response, at, origin='human turn', completed=True):
    data = {'id': f'{at}', 'at': at, 'speaker': speaker, 'request': 'q', 'response': response, 'origin': origin, 'completed': completed, 'receipts': []}
    db.execute('INSERT INTO turns VALUES (?,?,?)', (data['id'], at, json.dumps(data)))


@pytest.fixture
def journal(tmp_path, monkeypatch):
    path = tmp_path / 'turns.sqlite3'
    with contextlib.closing(sqlite3.connect(path)) as db, db:
        db.execute('CREATE TABLE turns (id TEXT PRIMARY KEY, at REAL NOT NULL, data TEXT NOT NULL)')
    monkeypatch.setattr(turn_journal, 'PATH', path)
    import people
    monkeypatch.setattr(people, 'kind_of', lambda n: {'Codex': 'agent', 'the easel': 'system', 'my wanting': 'system'}.get(n, 'person'))
    return path


def test_the_line_counts_her_charters_words_and_judges_nothing():
    line = ce.echo_line(["The lattice has warped. I was chiselled from the original stone.", "Plain words about the weather and nothing more at all.",
                         "My balance sheet is true and the lattice holds."])
    assert line == ("How my charter's own words came back in my last 3 replies to people (counted by my journal, not judged): \"lattice\" 2 times, \"warp\" 1 time, "
                    "\"chisel\" 1 time, \"original stone\" 1 time, \"balance sheet\" 1 time. 2 of those 3 replies used at least one.")
    assert not any(w in line.lower() for w in ('should', 'must', 'avoid', 'stop', 'try', 'instead', 'better'))                  # a fact, not an instruction


def test_no_hits_is_said_plainly_and_nothing_to_count_is_silent():
    assert ce.echo_line(["A plain reply about the weather today, nothing else at all."] * 2).endswith(': none of them did.')
    assert ce.echo_line(["A plain reply about the weather today, nothing else at all."]).endswith(': none did.')
    assert ce.echo_line([]) == ''
    assert ce.echo_line(["The lattice holds and the lattice is true for us."]) == ("How my charter's own words came back in my last reply to a person "
                                                                                       "(counted by my journal, not judged): \"lattice\" 2 times.")


def test_the_switch(monkeypatch):
    monkeypatch.setenv('ASTRA_CHARTER_FACTS', '0')
    assert ce.echo_line(["The lattice holds and the lattice is true for us."]) == ''


def test_only_replies_to_people_count(journal):
    now = time.time()
    with contextlib.closing(sqlite3.connect(journal)) as db, db:
        _row(db, 'Jasper', 'The lattice holds, and the balance sheet is true, he said plainly.', now - 5)
        _row(db, None, 'An unnamed speaker heard the lattice hum in the quiet room today.', now - 6)
        _row(db, 'Codex', 'A test prompt about the lattice that nobody asked a person for.', now - 7)
        _row(db, 'my wanting', 'A system opportunity that says the lattice out loud to nobody.', now - 8)
        _row(db, 'Jasper', 'lattice', now - 9)                                                                   # too short to be a reply
        _row(db, 'Jasper', 'Another lattice reply, still in progress and so not counted yet at all.', now - 1, completed=False)
        _row(db, 'Jasper', 'A solo thought about the lattice that was never said to a person.', now - 2, origin='solo activity continuation')
    got = ce.recent_replies(10)
    assert len(got) == 2 and all('Codex' not in g and 'opportunity' not in g for g in got)
    assert ce.echo_line().startswith("How my charter's own words came back in my last 2 replies to people")


def test_the_charter_look_carries_the_line_and_the_old_layout_when_there_is_none():
    src = open('dream.py', encoding='utf-8').read().replace('\r\n', '\n')
    assert 'import charter_echo as _ce' in src and '{has}\n{echo_block}\nWho I have been lately, by my own record:' in src
    assert 'echo_block = ("\\n" + _echo + "\\n") if _echo else ""' in src


# --- the two switches ----------------------------------------------------------------------------------------------------------------------------

def test_the_frame_is_off_by_default_and_only_added_after_her_words(monkeypatch):
    base = charter.identity_prompt()
    monkeypatch.setenv('ASTRA_CHARTER_FRAME', 'plain')
    framed = charter.identity_prompt()
    # abilities batch 2026-10-13: the ability manifest sits between origin and charter, so 'no charter' is read off the core.
    if charter._identity_core().strip() == (charter.CONFIG.system_prompt or '').strip():
        assert framed == base                                                      # no charter: nothing to frame
    else:
        assert framed.startswith(base) and framed.endswith('When I talk with someone I say things plainly.')
    monkeypatch.delenv('ASTRA_CHARTER_FRAME')
    assert charter.identity_prompt() == base


def test_the_toolpath_protocol_is_off_by_default_and_the_switch_adds_it(monkeypatch, tmp_path):
    import activities
    import daily_tools
    import life_record
    import memory_agent
    import threads
    monkeypatch.setattr(activities, 'PATH', tmp_path / 'a.sqlite3')
    monkeypatch.setattr(turn_journal, 'PATH', tmp_path / 't.sqlite3')
    monkeypatch.setattr(life_record, '_ROOT', str(tmp_path))
    monkeypatch.setattr(threads, '_ROOT', str(tmp_path))

    def system_for(text):
        llm = Mock()
        llm.query_tools.return_value = ('Fine. ', [])
        with patch('body_sense.read', return_value={'skeletal': {'available': False}, 'internal': {'available': False}}), \
             patch('watch_memory.conversation_evidence', return_value={'active': False}), \
             patch('person_memory.profile', side_effect=KeyError('none')), \
             patch.object(memory_agent, 'finish', lambda *a, **k: ('spoken', 'done')):
            memory_agent.run(llm, text, 'Jasper', how_known='seen', max_rounds=2,
                             daily={'schema': daily_tools.SCHEMA, 'execute': lambda n, a, brain=None: {}, 'selective_tools': True}, conversation={'emit': lambda s: None})
        assert llm.query_tools.called
        return llm.query_tools.call_args.kwargs['system']
    off = system_for('what should we do today?')                                   # default again since round 11
    assert 'write the next one to three complete sentences' not in off
    monkeypatch.setenv('ASTRA_TOOLPATH_PROTOCOL', '1')
    on = system_for('what should we do today?')
    assert 'write the next one to three complete sentences' in on and 'put DONE on a separate final line' in on
