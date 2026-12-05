"""ASTRA_ABILITY_MANIFEST: what she can do, read off code and switches, in her identity and dream prompts."""
import os
from unittest.mock import Mock, patch

import pytest


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    import abilities
    abilities._cache.update(key=None, lines=None, state=None)
    monkeypatch.setenv("ASTRA_DISCORD", "1")
    monkeypatch.delenv("ASTRA_ABILITY_MANIFEST", raising=False)
    yield


def _fake_view(fresh=False, connected=False):
    snap = {"channel_id": "1", "humans": [{"display_name": "Jasper"}]}
    if connected:
        snap["connected_channel_id"] = "1"
    return {"fresh": fresh, "snapshot": snap}


def test_voice_says_can_and_unknown_when_no_fresh_reading():
    import abilities
    with patch("discord_voice_choice.view", return_value=_fake_view()):
        block = abilities.prompt_block()
    assert "I CAN join a Discord voice room" in block
    assert "unknown" in block


def test_voice_connected_and_available():
    import abilities
    with patch("discord_voice_choice.view", return_value=_fake_view(True, True)):
        assert "I am connected" in abilities.refresh(force=True)["state"]["voice"]["line"]
    with patch("discord_voice_choice.view", return_value=_fake_view(True, False)):
        assert "1 people" in abilities.refresh(force=True)["state"]["voice"]["line"]


def test_probe_failure_is_reported_not_guessed():
    import abilities
    with patch("discord_voice_choice.view", side_effect=RuntimeError("db")):
        st = abilities.refresh(force=True)["state"]
    assert st["voice"]["status"] == "unknown" and "check failed" in st["voice"]["line"]


def test_discord_off_says_off(monkeypatch):
    import abilities
    monkeypatch.setenv("ASTRA_DISCORD", "0")
    st = abilities.refresh(force=True)["state"]
    assert st["voice"]["status"] == "off" and "I CAN join" in st["voice"]["line"]


def test_lists_real_tools_and_astra_tools():
    import abilities, daily_tools
    with patch("discord_voice_choice.view", return_value=_fake_view()):
        block = abilities.prompt_block()
    for s in daily_tools.SCHEMA[:3]:
        assert s["function"]["name"] in block
    assert "fractals" in block


def test_budget_under_600_tokens():
    import abilities
    with patch("discord_voice_choice.view", return_value=_fake_view(True, True)):
        block = abilities.prompt_block()
    print("ABILITY_BLOCK_CHARS", len(block), "EST_TOKENS", abilities.estimate_tokens(block))
    assert abilities.estimate_tokens(block) <= 600


def test_switch_off_identity_prompt_unchanged(monkeypatch):
    import charter
    monkeypatch.setenv("ASTRA_ABILITY_MANIFEST", "0")
    assert charter.identity_prompt() == charter._identity_core()
    monkeypatch.setenv("ASTRA_ABILITY_MANIFEST", "1")
    with patch("discord_voice_choice.view", return_value=_fake_view()):
        assert "WHAT I CAN DO" in charter.identity_prompt()


def test_cache_refreshes_on_switch_change(monkeypatch):
    import abilities
    with patch("discord_voice_choice.view", return_value=_fake_view()):
        a = abilities.refresh()
        b = abilities.refresh()
        assert a["built_at"] == b["built_at"]
        monkeypatch.setenv("ASTRA_GAMES", "1")
        c = abilities.refresh()
        assert c["state"]["games"]["status"] == "on"


def test_e2e_reply_prompt_carries_voice_ability(monkeypatch, tmp_path):
    import activities, life_record, threads, turn_journal, daily_tools, memory_agent
    monkeypatch.setattr(activities, 'PATH', tmp_path / 'a.sqlite3')
    monkeypatch.setattr(turn_journal, 'PATH', tmp_path / 't.sqlite3')
    monkeypatch.setattr(life_record, '_ROOT', str(tmp_path))
    monkeypatch.setattr(threads, '_ROOT', str(tmp_path))
    llm = Mock()
    llm.query_tools.return_value = ('Yes, I can join voice. ', [])
    llm.query.return_value = 'Yes, I can join voice.'
    with patch('body_sense.read', return_value={'skeletal': {'available': False}, 'internal': {'available': False}}), \
         patch('watch_memory.conversation_evidence', return_value={'active': False}), \
         patch('person_memory.profile', side_effect=KeyError('none')), \
         patch('discord_voice_choice.view', return_value=_fake_view()), \
         patch.object(memory_agent, 'finish', lambda *a, **k: ('spoken', 'done')):
        memory_agent.run(llm, 'Can you join a voice call with us?', 'Jasper', how_known='seen', max_rounds=2,
                         daily={'schema': daily_tools.SCHEMA, 'execute': lambda n, a, brain=None: {}, 'selective_tools': True},
                         conversation={'emit': lambda s: None})
    sent = " ".join(str(c) for c in llm.query_tools.call_args_list + llm.query.call_args_list)
    assert "I CAN join a Discord voice room" in sent


def test_dream_toolkit_block_carries_manifest():
    import dream
    obj = type("D", (), {"_root": os.path.dirname(os.path.abspath(dream.__file__))})()
    with patch("discord_voice_choice.view", return_value=_fake_view()):
        out = dream.Subconscious._toolkit_capability_block(obj)
    assert "WHAT I CAN DO" in out and "TOOLKIT CAPABILITY" in out


def _intro_fn():
    import io, re, logging, textwrap, os as _os
    from pathlib import Path
    s = io.open(Path(__file__).resolve().parents[1] / "app.py", encoding="utf-8").read()
    i = s.index("        if os.environ.get(\"ASTRA_INTRO_MULTIWORD\"")
    j = s.index("    _named_kind = _nkind", i)
    code = "def f(user_message):\n    _named=''\n    _how_named=''\n" + textwrap.indent(textwrap.dedent(s[i:j]), "    ") + "\n    return _named\n"
    env = {"re": re, "os": _os, "log": logging.getLogger("t")}
    exec(code, env)
    return env["f"]


@pytest.mark.parametrize("msg,want", [
    ("Hi Astra, it's Astra Keeper", "Astra Keeper"),
    ("it's Liam", "Liam"),
    ("Hey Astra, Jasper here", "Jasper"),
    ("Hey Astra, Nothing here", ""),
    ("this is Morgan", "Morgan"),
    ("Hey Astra, I'm Astra Keeper.", "Astra Keeper"),
    ("it's cold", ""),
])
def test_intro_its_and_here(monkeypatch, msg, want):
    monkeypatch.delenv("ASTRA_INTRO_MULTIWORD", raising=False)
    assert _intro_fn()(msg) == want


def test_camera_ability_is_stated():
    import abilities
    with patch("discord_voice_choice.view", return_value=_fake_view()):
        assert "I CAN look through my camera" in abilities.prompt_block()


def test_charter_stays_last_and_manifest_follows_origin(monkeypatch):
    import charter
    origin = charter.CONFIG.system_prompt
    monkeypatch.setattr(charter, "_identity_core", lambda cfg=None: origin + "\n\nCHARTER WORDS. When I talk with someone I say things plainly.")
    with patch("discord_voice_choice.view", return_value=_fake_view()):
        p = charter.identity_prompt()
    assert p.startswith(origin) and p.endswith("I say things plainly.")
    assert p.index("WHAT I CAN DO") < p.index("CHARTER WORDS")
