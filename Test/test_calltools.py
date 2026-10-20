"""calltools batch 2026-10-13 18:50: memory before web, key-term web queries, and the call fixes."""
import os, re, sys
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

RECORD = {"id": "m1", "source": "conversations", "time_label": "2 days ago",
          "text": "well im heading down there to help him wind some coils for his SCG HMH generator, no advice needed"}


def fake_search(query, limit=3):
    """memory_catalog.search's FTS rule: every query word is a word of the record."""
    words = set(re.findall(r"[a-z0-9]+", RECORD["text"].lower()))
    q = re.findall(r"[a-z0-9]+", str(query).lower())
    return [RECORD] if q and all(w in words for w in q) else []


@pytest.fixture(autouse=True)
def switches(monkeypatch):
    for k in ("ASTRA_TERM_RECALL_FIRST", "ASTRA_WEB_KEY_TERMS", "ASTRA_VOICE_STRICT_CONTEXT", "ASTRA_VOICE_ECHO_ANY",
              "ASTRA_VOICE_FILLER_QUIET", "ASTRA_VOICE_NAME_PREFIX_NOT_HERS", "ASTRA_VOICE_DROP_STALE",
              "ASTRA_VOICE_SPOKEN_CAP", "ASTRA_LEARN_GIVEN_NAMES", "ASTRA_LEARN_NAMES_EVERY_LINE"):
        monkeypatch.setenv(k, "1")


# ---- memory before web
def test_unspaced_transcript_finds_spaced_memory():
    import term_recall as t
    assert t.key_terms("Astra, have you heard the SCGHMH Concepts?")[0] == "SCGHMH"
    hits = t.lookup("Astra, have you heard the SCGHMH Concepts?", search=fake_search)
    assert hits and hits[0]["written_as"] == "SCG HMH"
    assert "SCG HMH" in t.prompt_block(hits) and "do not call it new" in t.prompt_block(hits)


def test_spaced_and_case_also_match():
    import term_recall as t
    assert t._spelled_in(RECORD["text"], "scg hmh") == "SCG HMH"
    assert t.lookup("what is SCG HMH?", search=fake_search)


def test_recall_off_is_old(monkeypatch):
    import term_recall as t
    monkeypatch.setenv("ASTRA_TERM_RECALL_FIRST", "0")
    assert t.lookup("SCGHMH?", search=fake_search) == [] and t.prompt_block([{"term": "x"}]) == ""


def test_no_terms_no_lookup():
    import term_recall as t
    calls = []
    assert t.lookup("I'm tired, how are you?", search=lambda q, limit=3: calls.append(q) or []) == [] and not calls


def test_web_fails_but_memory_answers():
    import term_recall as t
    hits = t.lookup("SCGHMH", search=fake_search)
    assert "I do remember SCG HMH" in t.remembered_line(hits)


# ---- web query from key terms
def test_web_query_puts_key_terms_first():
    import term_recall as t
    hits = t.lookup("have you heard the SCGHMH Concepts?", search=fake_search)
    q = t.web_query("find out more about it", "Can you google the internet to find out more about it?",
                    "Astra, have you heard the SCGHMH Concepts?", hits)
    assert q.startswith("SCGHMH") and "SCG HMH" in q and "it" not in q.split()


def test_web_query_kept_when_it_has_the_terms():
    import term_recall as t
    assert t.web_query("SCGHMH Concepts", "google SCGHMH", "", []) == "SCGHMH Concepts"


def test_web_query_off(monkeypatch):
    import term_recall as t
    monkeypatch.setenv("ASTRA_WEB_KEY_TERMS", "0")
    assert t.web_query("find out more about it", "SCGHMH", "", []) == "find out more about it"


def test_web_topic_vague_it_uses_last_query(monkeypatch):
    import web_answer
    s = [{"query": "SCGHMH Concepts"}]
    assert web_answer._topic("Can you google the internet to find out more about it?", s) == "SCGHMH Concepts"
    monkeypatch.setenv("ASTRA_WEB_KEY_TERMS", "0")
    assert web_answer._topic("Can you google the internet to find out more about it?", s) != "SCGHMH Concepts"


# ---- call fixes
def test_echo_any_catches_curly_and_long_echo():
    import voice_lean as vl
    long = ("You\u2019re asking about who\u2019s present in our call right now. From what I can see there are two "
            "people talking with me and both of them seem friendly and engaged.")
    assert vl.echo_without_substance(long)
    assert vl.strip_echo(long).startswith("From what I can see")
    assert vl.echo_without_substance("Jaspie, you're asking if I can browse. I can't, but I can read links.")
    assert not vl.echo_without_substance("You're right, and honestly I think colour carries temperature because we learn it from fire.")


def test_echo_any_off_is_old(monkeypatch):
    import voice_lean as vl
    monkeypatch.setenv("ASTRA_VOICE_ECHO_ANY", "0")
    long = "You\u2019re asking about who is here. " + "word " * 20
    assert not vl.echo_without_substance(long) and vl.strip_echo(long) == long


def test_strict_line_roster_and_no_camera():
    import voice_lean as vl
    v = {"speaker": "mesx7235", "speaker_called": "Morgan", "speaker_display": "mesx7235",
         "call_lines_called": [{"who": "him", "name": "Jaspie", "text": "hi"}, {"who": "him", "name": "Morgan", "text": "yo"}]}
    line = vl.strict_line(v)
    assert "Speaking to me now: Morgan" in line and "Jaspie" in line and "camera does not show" in line
    with vl.use(dict(v, lean=True)):
        ev = vl.strict_evidence({"voice_call": 1, "present": 2, "camera_view": 3, "my_own_memory_of_terms": 4})
    assert set(ev) == {"voice_call", "my_own_memory_of_terms"}


def test_strict_off(monkeypatch):
    import voice_lean as vl
    monkeypatch.setenv("ASTRA_VOICE_STRICT_CONTEXT", "0")
    assert vl.strict_line({"speaker": "x"}) == ""
    with vl.use({"speaker": "x"}):
        assert vl.strict_evidence({"present": 1}) == {"present": 1}


def test_spoken_cap_120(monkeypatch):
    from discord_voice_text import cap_chars
    long = "I remember the SCG HMH generator Morgan is building. It sounds like a big coil project, and I'd love to hear how it's going."
    out = cap_chars(long)
    assert len(out) <= 120 and out.endswith(".")
    monkeypatch.setenv("ASTRA_VOICE_SPOKEN_CAP", "0")
    assert cap_chars(long) == long


@pytest.mark.parametrize("text,filler", [("Okay.", True), ("Yeah, right.", True), ("Mm.", True), ("Okay?", False),
                                         ("Yes, it was for you", False), ("Okay, so why not?", False), ("No.", False)])
def test_filler(text, filler):
    from discord_voice_text import is_filler as _is_filler
    assert _is_filler(text) is filler


@pytest.fixture
def ppl(tmp_path, monkeypatch):
    import people
    monkeypatch.setattr(people, "STATE_PATH", str(tmp_path / "people.json"))
    people.register_discord("111", "Jaspie"); people._ensure  # noqa: B018
    d = people._load(); d["Jasper"] = {"name": "Jasper", "kind": "person"}; people._save(d)
    people.link("Jaspie", "Jasper")
    people.register_discord("222", "mesx7235")
    return people


def test_name_prefix_for_someone_else_is_not_hers(ppl):
    from astra_voice.calllog import _named_people
    from astra_voice.addressing import guess_addressee, HER
    parts = _named_people({"111": "Jaspie", "222": "mesx7235"})
    assert "Jasper" in parts["111"]
    who, conf, why = guess_addressee("Jasper, on a different note. I'm also thinking we haven't tried this.",
                                     "222", parts, ("astra",), [("astra-her", 0.0, 1.0)], t=2.0, her_id="astra-her")
    assert who == "111" and who != HER


def test_name_prefix_off_is_display_only(ppl, monkeypatch):
    from astra_voice.calllog import _named_people
    monkeypatch.setenv("ASTRA_VOICE_NAME_PREFIX_NOT_HERS", "0")
    assert _named_people({"111": "Jaspie"}) == {"111": "Jaspie"}


def test_names_learned_from_earlier_lines(ppl):
    import given_names
    lines = [{"who": "him", "name": "mesx7235", "text": "My name is Morgan. Nice to meet you."},
             {"who": "her", "name": "Astra", "text": "Was that for me?"},
             {"who": "him", "name": "mesx7235", "text": "Yes, it was for you Astra."}]
    assert given_names.observe_lines(lines, current=("mesx7235", "Yes, it was for you Astra.")) == ["mesx7235"]
    assert ppl.given_name("mesx7235") == "Morgan"


def test_every_line_off(ppl, monkeypatch):
    import given_names
    monkeypatch.setenv("ASTRA_LEARN_NAMES_EVERY_LINE", "0")
    assert given_names.observe_lines([{"who": "him", "name": "mesx7235", "text": "I'm Morgan"}]) == []


# ---- isolated end-to-end reply: memory_agent.reply with a fake model, voice turn, memory hit
class FakeLLM:
    def __init__(self):
        self.systems = []

    def query(self, prompt, system="", **kw):
        self.systems.append(system)
        if "REWRITE MY DRAFT" in system:
            return "Yes, I've heard of SCG HMH: you wound coils for Morgan's SCG HMH generator. How's it going?"
        return "You\u2019re asking if I know SCGHMH. I do, it's the SCG HMH generator you helped wind coils for."


def test_e2e_voice_reply_remembers_scg_hmh(ppl):
    import memory_agent, term_recall, voice_lean
    from discord_voice_text import cap_reply, cap_chars
    llm = FakeLLM()
    text = "Astra, have you heard the SCGHMH Concepts?"
    ctx = {"lean": True, "call_lines": [{"who": "him", "name": "mesx7235", "text": text}], "own": "", "avoid": "",
           "previous": [], "speaker": "mesx7235", "speaker_display": "mesx7235", "speaker_called": "Morgan",
           "call_lines_called": [{"who": "him", "name": "Morgan", "text": text}]}
    token = term_recall.set_turn(term_recall.lookup(text, search=fake_search))
    try:
        with voice_lean.use(ctx):
            raw = memory_agent.reply(llm, text, {}, [], [], conversation=None)
            spoken = voice_lean.check_and_rewrite(llm, text, raw)
    finally:
        term_recall.reset(token)
    first = llm.systems[0]
    assert "my_own_memory_of_terms" in first and "SCG HMH" in first
    spoken = cap_chars(cap_reply(spoken))
    assert "SCG HMH" in spoken and not re.match(r"you\W*re asking", spoken, re.I) and len(spoken) <= 120
