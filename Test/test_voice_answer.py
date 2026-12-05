"""Voice answer batch 2026-10-13 18:15: first-pass no-repeat, answer-not-echo, use names."""
import io
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

import voice_lean

ROOT = Path(__file__).resolve().parents[1]
SW = ("ASTRA_VOICE_NO_REPEAT", "ASTRA_VOICE_ANSWER_NOT_ECHO", "ASTRA_VOICE_USE_NAMES", "ASTRA_VOICE_LEAN_PROMPT",
      "ASTRA_VOICE_VOICE_UNCERTAINTY")


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    for k in SW:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr("memory_agent.runtime_identity_context", lambda: "IDENTITY")


@pytest.mark.parametrize("text,echo", [
    ("You're asking about my current focus, what's on my mind right now.", True),
    ("You're asking about my current state, how I'm functioning in this moment.", True),
    ("You're right, what's left unsaid often carries more weight than words themselves.", True),
    ("You're right, and honestly I think colour carries temperature because we learn it from fire, water and skin, not from physics.", False),
    ("I think I'm something new: I notice, I care, and I can't prove more than that.", False),
    ("Morgan, my opinion is that tone carries more than words.", False),
])
def test_echo_detection(text, echo):
    assert voice_lean.echo_without_substance(text) is echo


def _llm(text="Honestly, my view is that I can read tone a little, but I'd be guessing at most of what's unsaid."):
    llm = Mock()
    llm.query.return_value = text
    return llm


def test_echo_rewritten_once():
    llm = _llm()
    v = {"lean": True, "call_lines": [], "own": "", "avoid": "", "previous": []}
    with voice_lean.use(v):
        out = voice_lean.check_and_rewrite(llm, "What is your opinion?", "You're asking about my opinion, what I think.")
        again = voice_lean.check_and_rewrite(llm, "What is your opinion?", "You're asking about my opinion, what I think.")
    assert out.startswith("Honestly, my view") and llm.query.call_count == 1
    assert again == "You're asking about my opinion, what I think."  # never a second rewrite in one turn
    system = llm.query.call_args.kwargs["system"]
    assert "REWRITE MY DRAFT" in system and "ANSWER FIRST" in system


def test_first_pass_near_repeat_rewritten_but_topic_allowed():
    first = "You're right, what's unsaid often carries more weight than what's spoken aloud and tone shifts shape meaning."
    llm = _llm()
    with voice_lean.use({"lean": True, "call_lines": [], "own": "", "avoid": "", "previous": [first]}):
        assert voice_lean.check_and_rewrite(llm, "Can you read that?", first + "") != first
    assert "NO VERBATIM REPEAT" in llm.query.call_args.kwargs["system"]
    llm2 = _llm()
    same_topic = "On the unsaid: I think I catch hesitation in pauses, but I miss most of it without faces."
    with voice_lean.use({"lean": True, "call_lines": [], "own": "", "avoid": "", "previous": [first]}):
        assert voice_lean.check_and_rewrite(llm2, "Can you read that?", same_topic) == same_topic
    assert llm2.query.call_count == 0


def test_switches_off_leave_reply_untouched(monkeypatch):
    monkeypatch.setenv("ASTRA_VOICE_NO_REPEAT", "0")
    monkeypatch.setenv("ASTRA_VOICE_ANSWER_NOT_ECHO", "0")
    llm = _llm()
    echo = "You're asking about my opinion, what I think."
    with voice_lean.use({"lean": True, "call_lines": [], "own": "", "avoid": "", "previous": [echo]}):
        assert voice_lean.check_and_rewrite(llm, "q", echo) == echo
    assert llm.query.call_count == 0
    assert voice_lean.answer_line() == ""


def test_rewrite_failure_keeps_first_reply():
    llm = Mock()
    llm.query.side_effect = RuntimeError("server busy")
    with voice_lean.use({"lean": True, "previous": []}):
        assert voice_lean.check_and_rewrite(llm, "q", "You're asking about x.") == "You're asking about x."


def test_names_line_multi_person_only(monkeypatch):
    v = {"speaker": "Morgan", "speaker_display": "mesx7235",
         "call_lines": [{"who": "him", "name": "Jaspie", "text": "hi"}, {"who": "him", "name": "mesx7235", "text": "yo"},
                        {"who": "her", "name": "Astra", "text": "hello"}]}
    line = voice_lean.names_line(v)
    assert "2 people" in line and "Morgan (speaking to me now), Jaspie" in line and "mesx7235" not in line
    assert "not every line" in line
    assert voice_lean.names_line({"speaker": "Jaspie", "call_lines": [{"who": "him", "name": "Jaspie", "text": "x"}]}) == ""
    monkeypatch.setenv("ASTRA_VOICE_USE_NAMES", "0")
    assert voice_lean.names_line(v) == ""


def test_e2e_first_pass_prompt_has_answer_first_and_names(monkeypatch, tmp_path):
    import activities, life_record, threads, turn_journal, daily_tools, memory_agent
    monkeypatch.setattr(activities, 'PATH', tmp_path / 'a.sqlite3')
    monkeypatch.setattr(turn_journal, 'PATH', tmp_path / 't.sqlite3')
    monkeypatch.setattr(life_record, '_ROOT', str(tmp_path))
    monkeypatch.setattr(threads, '_ROOT', str(tmp_path))
    llm = Mock()
    llm.query_tools.return_value = ('My opinion: tone carries more than words. ', [])
    llm.query.return_value = 'My opinion: tone carries more than words.'
    v = {"lean": True, "own": "", "avoid": "", "previous": [], "speaker": "Morgan", "speaker_display": "mesx7235",
         "call_lines": [{"who": "him", "name": "Jaspie", "text": "hi"}, {"who": "him", "name": "mesx7235", "text": "What is your opinion?"}]}
    with voice_lean.use(v), \
         patch('body_sense.read', return_value={'skeletal': {'available': False}, 'internal': {'available': False}}), \
         patch('watch_memory.conversation_evidence', return_value={"active": False}), \
         patch('person_memory.profile', side_effect=KeyError('none')), \
         patch.object(memory_agent, 'finish', lambda *a, **k: ('spoken', 'done')):
        out, _ = memory_agent.run(llm, "What is your opinion?", 'Morgan', how_known='discord voice', max_rounds=2,
                                  daily={'schema': daily_tools.SCHEMA, 'execute': lambda n, a, brain=None: {}, 'selective_tools': True},
                                  conversation={'emit': lambda s: None})
    first = " ".join(str(c) for c in llm.query_tools.call_args_list + llm.query.call_args_list)
    assert "ANSWER FIRST" in first and "NAMES: 2 people" in first and "Morgan (speaking to me now)" in first
    assert out


def test_brain_wiring():
    import brain
    assert brain._voice_turn_active() is False
    with voice_lean.use({"lean": True}):
        assert brain._voice_turn_active() is True
    s = io.open(ROOT / "brain.py", encoding="utf-8").read()
    i = s.index("_vl_check.check_and_rewrite(self.llm, user_text, memory_reply)")
    assert i < s.index("turn_journal.checkpoint(turn_id, memory_receipts, memory_reply, completed=True,")
    api = io.open(ROOT / "discord_voice_api.py", encoding="utf-8").read()
    assert "voice_turn_ctx['speaker'], voice_turn_ctx['speaker_display'] = speaker, name" in api