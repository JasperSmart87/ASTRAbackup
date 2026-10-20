"""Batch 20261013-2010-recallreply: ASTRA_TERM_RECALL_IN_EVIDENCE in memory_agent's no-tool reply step."""
from unittest.mock import Mock, patch
import pytest

import term_recall

HITS = [{"term": "Morgan", "written_as": "Morgan", "source": "discord_voice", "time": "today",
         "excerpt": "mesx7235 said: My name is Morgan. Nice to meet you. I said: You're welcome, Morgan."}]
DENIAL = ("I don't have any records or memories of meeting someone named Morgan. My conversation history shows "
          "exchanges with unknown speakers, but none were identified as Morgan.")
GOOD = "Meeting Morgan in the voice call was lovely: they introduced themselves and asked me about SCG HMH."
EARLIER = {"exchanges": [{"speaker": None, "they_said": "hey astra, what did you think of meeting morgan?",
                          "astra_replied": DENIAL}], "scope": "local"}


def test_denies_and_supersede():
    assert term_recall.denies(DENIAL, HITS) and not term_recall.denies(GOOD, HITS)
    assert not term_recall.denies("I don't have any records of the weather.", HITS)
    out = term_recall.supersede_denials(EARLIER, HITS)
    assert "superseded" in out["exchanges"][0]["astra_replied"] and EARLIER["exchanges"][0]["astra_replied"] == DENIAL


def _run(monkeypatch, tmp_path):
    import activities, life_record, threads, turn_journal, daily_tools, memory_agent, recent_dialogue
    monkeypatch.setattr(activities, 'PATH', tmp_path / 'a.sqlite3')
    monkeypatch.setattr(turn_journal, 'PATH', tmp_path / 't.sqlite3')
    monkeypatch.setattr(life_record, '_ROOT', str(tmp_path))
    monkeypatch.setattr(threads, '_ROOT', str(tmp_path))
    monkeypatch.setattr(term_recall, 'lookup', lambda text, search=None: list(HITS) if term_recall.recall_on() else [])
    monkeypatch.setattr(recent_dialogue, 'view', lambda limit=4: {k: (list(v) if isinstance(v, list) else v) for k, v in EARLIER.items()})
    llm = Mock()
    llm.query_tools.return_value = (DENIAL, [])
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
    return out, seen


def test_e2e_morgan_reply_uses_memory(monkeypatch, tmp_path):
    for k in ("ASTRA_TERM_RECALL_FIRST", "ASTRA_TERM_RECALL_IN_EVIDENCE"):
        monkeypatch.setenv(k, "1")
    out, seen = _run(monkeypatch, tmp_path)
    sysx = seen['system']
    assert '"my_own_memory_of_terms"' in sysx and sysx.index('"my_own_memory_of_terms"') < sysx.index('"recent_dialogue"')
    assert "My name is Morgan" in sysx and "superseded" in sysx and "MY OWN MEMORY OUTRANKS" in sysx
    assert DENIAL not in sysx
    assert seen['raw'] == GOOD and "Morgan" in out[0] and "don't have any records" not in out[0]


def test_switch_off_is_old_step(monkeypatch, tmp_path):
    monkeypatch.setenv("ASTRA_TERM_RECALL_FIRST", "1")
    monkeypatch.setenv("ASTRA_TERM_RECALL_IN_EVIDENCE", "0")
    out, seen = _run(monkeypatch, tmp_path)
    assert seen['raw'] == DENIAL and '"my_own_memory_of_terms"' not in seen['system'] and "MY OWN MEMORY OUTRANKS" not in seen['system']
