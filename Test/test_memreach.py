"""Batch 20261013-1950-memreach: ASTRA_TERM_RECALL_NAMES and ASTRA_LOG_BRIDGE."""
import os, re, sys
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

RECORDS = [{"id": "m1", "source": "conversation_full", "time_label": "today",
            "text": "Yes. I've encountered SCG HMH: mesx7235 asked me to review the Zenodo SCG HMH community."},
           {"id": "m2", "source": "discord_voice", "time_label": "today",
            "text": "mesx7235 said: My name is Morgan. Nice to meet you. I said: You're welcome, Morgan."}]


def fake_search(query, limit=3):
    q = re.findall(r"[a-z0-9]+", str(query).lower())
    return [r for r in RECORDS if q and all(w in set(re.findall(r"[a-z0-9]+", r["text"].lower())) for w in q)][:limit]


@pytest.fixture(autouse=True)
def env(monkeypatch, tmp_path):
    for k in ("ASTRA_TERM_RECALL_FIRST", "ASTRA_TERM_RECALL_NAMES", "ASTRA_LOG_BRIDGE"):
        monkeypatch.setenv(k, "1")
    import people
    monkeypatch.setattr(people, "STATE_PATH", str(tmp_path / "people.json"))
    people.register_discord("222", "mesx7235")
    people.learn_given_name("mesx7235", "Morgan", source="test")


def test_lowercase_known_name_is_a_key_term():
    import term_recall as t
    assert "Morgan" in t.key_terms("hey astra, what did you think of meeting morgan?")
    hits = t.lookup("hey astra, what did you think of meeting morgan?", search=fake_search)
    assert hits and hits[0]["id" if "id" in hits[0] else "source"] and "Morgan" in hits[0]["excerpt"]


def test_unknown_lowercase_word_is_not_a_term():
    import term_recall as t
    assert t.key_terms("i'm tired and hungry tonight") == []


def test_names_switch_off(monkeypatch):
    import term_recall as t
    monkeypatch.setenv("ASTRA_TERM_RECALL_NAMES", "0")
    assert t.key_terms("what did you think of meeting morgan?") == []


def test_log_bridge_reaches_astra_log(monkeypatch):
    import log_bridge, log
    got = []

    class L:
        def info(self, m):
            got.append(m)
    monkeypatch.setattr(log, "get_logger", lambda name: L())
    log_bridge.logger("TERM_RECALL").info("[TERM_RECALL] my own memory mentions %s", "SCG HMH")
    assert got == ["[TERM_RECALL] my own memory mentions SCG HMH"]


def test_log_bridge_off_is_std_logging(monkeypatch):
    import logging, log_bridge
    monkeypatch.setenv("ASTRA_LOG_BRIDGE", "0")
    assert isinstance(log_bridge.logger("X"), logging.Logger)


class FakeLLM:
    def __init__(self):
        self.systems = []

    def query(self, prompt, system="", **kw):
        self.systems.append(system)
        return "Yes, SCG HMH: mesx7235 asked me to review the Zenodo SCG HMH community."


def test_e2e_discord_text_turn_recalls_scg_hmh():
    """A typed #general turn: Discord dialogue context, memory lookup first, reply evidence carries it."""
    import dialogue_context, memory_agent, term_recall
    ctx = {"kind": "discord", "guild_id": "1", "channel_id": "2", "private": False, "audience_ids": []}
    text = "astra have you heard of SCGHMH?"
    llm = FakeLLM()
    with dialogue_context.use(ctx):
        token = term_recall.set_turn(term_recall.lookup(text, search=fake_search))
        try:
            out = memory_agent.reply(llm, text, {}, [], [], conversation=None)
        finally:
            term_recall.reset(token)
    assert "my_own_memory_of_terms" in llm.systems[0] and "SCG HMH" in llm.systems[0]
    assert "SCG HMH" in out
