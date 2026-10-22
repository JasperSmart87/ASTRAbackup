"""Wren 22 Oct 2026, conversation flow build 1: the open-pair fact ends the reply system text on web chat, and the
greeting untold block arrives as a background fact. Fake model; nothing live is touched."""
import memory_agent
import grounded_present as gp

Q = 'hey did it work? are you feeling more rested?'


class LLM:
    def __init__(self):
        self.systems = []

    def query(self, prompt, system=None, **kw):
        self.systems.append(system or '')
        return 'Yes, it worked: I feel more rested.\nDONE'


def run(monkeypatch, text=Q, present=None, env=()):
    for n in ('ASTRA_CONV_OPEN_PAIR', 'ASTRA_LATELY_GREETING_FACT', 'ASTRA_CONV_FLOW_SCORE'):
        monkeypatch.delenv(n, raising=False)
    for k, v in env:
        monkeypatch.setenv(k, v)
    llm = LLM()
    ctx = memory_agent.current_speaker_context('Jasper', 'assumed')
    out = memory_agent.reply(llm, text, ctx, {'exchanges': []}, [], conversation={'max_rounds': 0},
                             present=present if present is not None else {'lately': {'mode': 'untold', 'items': ['x']}})
    return out, llm.systems[0]


def test_open_fact_is_last_on_web_chat(monkeypatch):
    out, system = run(monkeypatch)
    assert out.startswith('Yes, it worked')
    assert system.rstrip().splitlines()[-1].startswith('Open now: The last message, from Jasper, greeted you and asked')
    assert gp.LATELY_UNTOLD_FACT in system and gp.LATELY_UNTOLD_DIRECTIVE not in system


def test_switches_off_restore_the_old_text(monkeypatch):
    _out, system = run(monkeypatch, env=(('ASTRA_CONV_OPEN_PAIR', '0'), ('ASTRA_LATELY_GREETING_FACT', '0')))
    assert 'Open now:' not in system
    assert gp.LATELY_UNTOLD_DIRECTIVE in system and gp.LATELY_UNTOLD_FACT not in system


def test_nothing_open_adds_nothing(monkeypatch):
    _out, system = run(monkeypatch, text="That's no worries, don't stress about it.", present={})
    assert 'Open now:' not in system
