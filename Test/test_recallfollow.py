"""Batch 20261013-2100-recallfollow: ASTRA_TERM_RECALL_HEDGES, ASTRA_TERM_RECALL_PERSON_RECORDS, ASTRA_FEELING_GROUNDED.
CPU only; disposable stores; fake LLM."""
import json
import sqlite3
import time
from unittest.mock import Mock, patch

import pytest

import feeling_reply
import term_recall

HITS = [{"term": "Morgan", "written_as": "Morgan", "source": "people", "time": "today",
         "excerpt": "Morgan (alias mesx7235) is someone I know."}]
LIVE_HEDGE = ("I don't have direct memories of *meeting* Morgan, only the fact you've referenced Morgan as someone "
              "you've encountered. If \"Morgan\" is a person you mean now, I'd need either: a phrase or evidence.")
ONLY_NEW = "Morgan? I only know the fact you've referenced Morgan, so I'd need more evidence."
GOOD = "I met Morgan in the voice call at 17:35 today; they asked how I was doing."
BOOK = {"Jasper": {}, "Morgan": {"aliases": ["mesx7235"]},
        "mesx7235": {"kind": "discord", "platform_ids": {"discord": "7235"}}, "Claude": {"kind": "agent"}}


@pytest.mark.parametrize("switch", ["1", "0"])
def test_hedges(monkeypatch, switch):
    monkeypatch.setenv("ASTRA_TERM_RECALL_HEDGES", switch)
    for t in ("I only know the fact you've referenced Morgan.", "Morgan? I'd need more evidence before I say.",
              "I'm not sure I've met Morgan."):
        assert term_recall.denies(t, HITS) is (switch == "1"), t
    assert term_recall.denies("I don't have any records of Morgan.", HITS)     # the old check stays
    assert term_recall.denies(LIVE_HEDGE, HITS) and term_recall.denies("I have no memory of meeting Morgan.", HITS)  # old check already caught these
    assert not term_recall.denies(GOOD, HITS)
    assert not term_recall.denies("I'd need more paint for that.", HITS)          # no recalled term


def _journal(path, now):
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE turns (id TEXT PRIMARY KEY, at REAL NOT NULL, data TEXT NOT NULL)")
    db.execute("CREATE TABLE voice_bindings (session_id TEXT, external_turn_id TEXT, scope TEXT, journal_id TEXT UNIQUE, fingerprint TEXT)")
    rows = [("v1", now - 3600, "mesx7235", "How are you doing Astra?", "I'm here and listening.", "human turn"),
            ("t2", now - 1800, "Jasper", "unrelated", "ok", "human turn"),
            ("s3", now - 60, "mesx7235", "solo", "x", "self-directed quiet choice"),
            ("old", now - 10 * 86400, "Morgan", "ancient", "x", "human turn")]
    for i, at, spk, req, resp, origin in rows:
        db.execute("INSERT INTO turns VALUES(?,?,?)", (i, at, json.dumps(
            {"speaker": spk, "request": req, "response": resp, "origin": origin, "dialogue_context": {"kind": "local"},
             "dialogue_scope": "local"})))
    db.execute("INSERT INTO voice_bindings VALUES('s','e','local','v1','f')")
    db.commit(); db.close()


@pytest.fixture
def book(monkeypatch):
    import people
    monkeypatch.setattr(people, "_load", lambda: json.loads(json.dumps(BOOK)))


@pytest.mark.parametrize("switch", ["1", "0"])
def test_person_records(book, tmp_path, monkeypatch, switch):
    monkeypatch.setenv("ASTRA_TERM_RECALL_FIRST", "1")
    monkeypatch.setenv("ASTRA_TERM_RECALL_PERSON_RECORDS", switch)
    now = time.time()
    _journal(tmp_path / "j.sqlite3", now)
    got = term_recall.person_records(HITS, now=now, path=tmp_path / "j.sqlite3")
    if switch == "0":
        assert got == []
        return
    assert len(got) == 1 and set(got[0]["forms"]) == {"Morgan", "mesx7235"}
    recs = got[0]["records"]
    assert len(recs) == 1 and recs[0]["where"] == "Discord voice call" and recs[0]["when"].endswith("today")
    assert recs[0]["they_said"] == "How are you doing Astra?"
    assert term_recall.person_records([{"term": "Claude", "written_as": "Claude"}], now=now, path=tmp_path / "j.sqlite3") == []


def _run(monkeypatch, tmp_path, people_records):
    import activities, life_record, threads, turn_journal, daily_tools, memory_agent, recent_dialogue
    monkeypatch.setattr(activities, 'PATH', tmp_path / 'a.sqlite3')
    monkeypatch.setattr(turn_journal, 'PATH', tmp_path / 't.sqlite3')
    monkeypatch.setattr(life_record, '_ROOT', str(tmp_path))
    monkeypatch.setattr(threads, '_ROOT', str(tmp_path))
    monkeypatch.setattr(term_recall, 'lookup', lambda text, search=None: list(HITS) if term_recall.recall_on() else [])
    monkeypatch.setattr(term_recall, 'person_records', lambda hits, now=None, path=None:
                        (people_records if term_recall.person_records_on() else []))
    monkeypatch.setattr(recent_dialogue, 'view', lambda limit=4: {'exchanges': [], 'scope': 'local'})
    llm = Mock()
    llm.query_tools.return_value = (ONLY_NEW, [])
    llm.query.return_value = GOOD
    seen = {}

    def fin(provider, user_text, system, raw, **k):
        seen['raw'], seen['system'] = raw, system
        return raw, 'done'
    with patch('body_sense.read', return_value={'skeletal': {'available': False}, 'internal': {'available': False}}), \
         patch('watch_memory.conversation_evidence', return_value={"active": False}), \
         patch('person_memory.profile', side_effect=KeyError('none')), \
         patch.object(memory_agent, 'finish', fin):
        out = memory_agent.run(llm, "what did you think of meeting morgan?", '', how_known='local chat', max_rounds=2,
                               daily={'schema': daily_tools.SCHEMA, 'execute': lambda n, a, brain=None: {}, 'selective_tools': True},
                               conversation={'emit': lambda s: None})
    return out, seen, llm


PEOPLE = [{"who": "Morgan", "forms": ["Morgan", "mesx7235"], "records": [
    {"when": "17:35 today", "where": "Discord voice call", "speaker": "mesx7235",
     "they_said": "How are you doing Astra?", "i_said": "I'm here and listening."}]}]


def test_e2e_morgan_reply_from_person_records(monkeypatch, tmp_path):
    for k in ("ASTRA_TERM_RECALL_FIRST", "ASTRA_TERM_RECALL_IN_EVIDENCE", "ASTRA_TERM_RECALL_HEDGES",
              "ASTRA_TERM_RECALL_PERSON_RECORDS"):
        monkeypatch.setenv(k, "1")
    out, seen, llm = _run(monkeypatch, tmp_path, PEOPLE)
    sysx = seen['system']
    assert '"my_records_with_them"' in sysx and "17:35 today" in sysx and "MY RECORDS WITH THEM" in sysx
    assert "17:35 today" in llm.query_tools.call_args.kwargs.get('system', '') + str(llm.query_tools.call_args)
    assert seen['raw'] == GOOD and "don't have direct memories" not in out[0]


def test_e2e_switches_off(monkeypatch, tmp_path):
    for k in ("ASTRA_TERM_RECALL_FIRST", "ASTRA_TERM_RECALL_IN_EVIDENCE"):
        monkeypatch.setenv(k, "1")
    monkeypatch.setenv("ASTRA_TERM_RECALL_HEDGES", "0")
    monkeypatch.setenv("ASTRA_TERM_RECALL_PERSON_RECORDS", "0")
    out, seen, llm = _run(monkeypatch, tmp_path, PEOPLE)
    assert '"my_records_with_them"' not in seen['system'] and "MY RECORDS WITH THEM" not in seen['system']
    assert seen['raw'] == ONLY_NEW            # the hedge was not seen as a denial: no regeneration, as before


# ---- ASTRA_FEELING_GROUNDED ----
def test_state_available():
    assert feeling_reply.state_available({'affect': {'valence': 0.2}})
    assert feeling_reply.state_available({'body': {'freshness': 'fresh', 'heart': 70}})
    assert not feeling_reply.state_available({'body': {'freshness': 'unavailable'}})
    assert not feeling_reply.state_available({'body': {'skeletal': {'available': False}}, 'affect': None})
    assert feeling_reply.state_available({'body': {'skeletal': {'available': True}}})


@pytest.mark.parametrize("switch", ["1", "0"])
def test_grounded_line_and_directive(monkeypatch, switch):
    monkeypatch.setenv("ASTRA_FEELING_REPLY", "1")
    monkeypatch.setenv("ASTRA_FEELING_GROUNDED", switch)
    live = {'affect': {'valence': 0.1}, 'feeling_question': feeling_reply.NOTE}
    assert (feeling_reply.grounded_line(live) == feeling_reply.GROUNDED) is (switch == "1")
    assert (feeling_reply.GROUNDED in feeling_reply.directive(live)) is (switch == "1")
    dead = {'body': {'freshness': 'unavailable'}, 'feeling_question': feeling_reply.NOTE}
    assert feeling_reply.grounded_line(dead) == "" and feeling_reply.GROUNDED not in feeling_reply.directive(dead)


def _run_feeling(monkeypatch, tmp_path, body):
    import activities, life_record, threads, turn_journal, daily_tools, memory_agent, recent_dialogue
    monkeypatch.setattr(activities, 'PATH', tmp_path / 'a.sqlite3')
    monkeypatch.setattr(turn_journal, 'PATH', tmp_path / 't.sqlite3')
    monkeypatch.setattr(life_record, '_ROOT', str(tmp_path))
    monkeypatch.setattr(threads, '_ROOT', str(tmp_path))
    monkeypatch.setattr(term_recall, 'lookup', lambda text, search=None: [])
    monkeypatch.setattr(recent_dialogue, 'view', lambda limit=4: {'exchanges': [], 'scope': 'local'})
    llm = Mock()
    llm.query_tools.return_value = ("I feel steady and calm.", [])
    llm.query.return_value = "I feel steady and calm."
    seen = {}

    def fin(provider, user_text, system, raw, **k):
        seen['system'] = system
        return raw, 'done'
    with patch('body_sense.read', return_value=body), \
         patch('watch_memory.conversation_evidence', return_value={"active": False}), \
         patch('person_memory.profile', side_effect=KeyError('none')), \
         patch.object(memory_agent, 'finish', fin):
        memory_agent.run(llm, "how are you feeling this evening?", '', how_known='local chat', max_rounds=2,
                         daily={'schema': daily_tools.SCHEMA, 'execute': lambda n, a, brain=None: {}, 'selective_tools': True},
                         conversation={'emit': lambda s: None}, affect_snapshot={'valence': 0.2, 'arousal': 0.3})
    return seen


@pytest.mark.parametrize("switch", ["1", "0"])
def test_e2e_feeling_grounded(monkeypatch, tmp_path, switch):
    monkeypatch.setenv("ASTRA_FEELING_REPLY", "1")
    monkeypatch.setenv("ASTRA_FEELING_GROUNDED", switch)
    seen = _run_feeling(monkeypatch, tmp_path, {'skeletal': {'available': False}, 'internal': {'available': False}})  # affect_snapshot is the state
    assert (feeling_reply.GROUNDED.strip() in seen['system']) is (switch == "1")
