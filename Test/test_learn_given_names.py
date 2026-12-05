import importlib, json, os, sys
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))


@pytest.fixture
def mods(tmp_path, monkeypatch):
    monkeypatch.setenv("ASTRA_LEARN_GIVEN_NAMES", "1")
    monkeypatch.delenv("ASTRA_OWNER_DISCORD_IDS", raising=False)
    import people, given_names, voice_lean
    monkeypatch.setattr(people, "STATE_PATH", str(tmp_path / "people.json"))
    return people, given_names, voice_lean


@pytest.mark.parametrize("text,want", [
    ("I'm Morgan", ("self", "Morgan")), ("Hey, I'm Morgan.", ("self", "Morgan")),
    ("my name is Morgan by the way", ("self", "Morgan")), ("You can call me Mo", ("self", "Mo")),
    ("Call me Morgan!", ("self", "Morgan")), ("this is Morgan", ("intro", "Morgan")),
    ("Guys, meet Sam.", ("intro", "Sam")),
])
def test_detects_clear_introductions(mods, text, want):
    assert mods[1].detect(text) == want


@pytest.mark.parametrize("text", [
    "I'm tired", "I'm Tired", "I'm fine thanks", "I'm going out", "I'm Morgan's friend", "I think I'm Morgan",
    "this is great", "This is Great", "I am Astra", "call me later", "I'm so tired", "I'm not sure",
    "I'm Sorry", "I'm Listening", "im morgan", "This is why", "I'm Here",
])
def test_rejects_non_names(mods, text):
    assert mods[1].detect(text) is None


def test_owner_never_renamed(mods):
    people, gn, _ = mods
    people.register_discord("111", "Jaspie")
    assert gn.observe("Jaspie", "I'm Morgan") == ""
    assert people.given_name("Jaspie") == ""


def test_name_of_someone_else_refused(mods):
    people, gn, _ = mods
    people.register_discord("111", "Jaspie"); people.register_discord("222", "mesx7235")
    assert gn.observe("mesx7235", "I'm Jaspie") == ""


def test_intro_only_when_one_other(mods):
    people, gn, _ = mods
    people.register_discord("111", "Jaspie"); people.register_discord("222", "mesx7235")
    people.register_discord("333", "other")
    assert gn.observe("Jaspie", "this is Morgan", others=["mesx7235", "other"]) == ""
    assert gn.observe("Jaspie", "this is Morgan", others=["Jaspie", "mesx7235"]) == "mesx7235"
    assert people.given_name("mesx7235") == "Morgan"


def test_alias_kept_and_key_unchanged(mods):
    people, gn, _ = mods
    people.register_discord("222", "mesx7235")
    gn.observe("mesx7235", "I'm Morgan")
    d = json.load(open(people.STATE_PATH))
    assert "mesx7235" in d and d["mesx7235"]["aliases"] == ["Morgan"]
    assert people.register_discord("222", "mesx7235") == "mesx7235"


def test_switch_off_is_old_behaviour(mods, monkeypatch):
    people, gn, vl = mods
    people.register_discord("222", "mesx7235")
    monkeypatch.setenv("ASTRA_LEARN_GIVEN_NAMES", "0")
    assert gn.observe("mesx7235", "I'm Morgan") == ""
    assert "given_name" not in json.load(open(people.STATE_PATH))["mesx7235"]
    assert gn.called("mesx7235") == "mesx7235" and gn.how_known_note("mesx7235") == ""


def test_e2e_im_morgan_then_prompt_calls_them_morgan(mods):
    """The discord_voice_api turn steps, isolated: register, observe, build ctx, render the prompt."""
    people, gn, vl = mods
    people.register_discord("111", "Jaspie")
    lines = [{"who": "him", "name": "Jaspie", "text": "say hi"}, {"who": "her", "name": "Astra", "text": "Hi!"},
             {"who": "him", "name": "mesx7235", "text": "I'm Morgan"}]
    speaker = people.register_discord("222", "mesx7235")
    assert gn.observe(speaker, "I'm Morgan", others=["Jaspie"]) == "mesx7235"
    # next turn
    lines.append({"who": "him", "name": "mesx7235", "text": "what do you think about rain?"})
    ctx = {"lean": True, "call_lines": lines, "own": "", "avoid": "", "previous": [],
           "speaker": speaker, "speaker_display": "mesx7235",
           "speaker_called": gn.called(speaker), "call_lines_called": gn.relabel(lines)}
    block = vl.prompt_block(ctx)
    assert "Morgan (speaking to me now), Jaspie" in block
    assert '"name": "Morgan"' in block and "mesx7235" not in block
    assert "I call them Morgan" in gn.how_known_note(speaker)
