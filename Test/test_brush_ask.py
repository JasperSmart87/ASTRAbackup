"""The path from what she says to what gets painted.

Three functions in app.py stand between her reply and the canvas, and none of
them had a test:

    _read_yes_no    decides whether a canvas opens at all
    _says_finished  decides when the painting stops
    _strokes_in     decides what actually gets painted

_read_yes_no had a real fault: "sure" sits inside "not sure", so

    _read_yes_no("I am not sure")  ->  True

and /api/brush/ask opens a canvas on True. cmd_ask has an entire branch for
"my answer was not a clear yes or no, so nothing was opened" -- and the one
reply that is explicitly not a clear yes was the one most confidently read as
one.

These import app.py for real rather than re-implementing it, so they track the
function that actually runs. Two existing tests already do the same.
"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

app = pytest.importorskip("app")
brush = pytest.importorskip("astra_tools.brush")


# ------------------------------------------------------------ did she agree?
YES_NO = [
    # plain
    ("yes", True), ("no", False), ("Yes please", True), ("no thank you", False),
    ("sure", True), ("absolutely", True), ("nope", False),
    ("I would love to", True), ("maybe later", False), ("not right now", False),
    # a refusal with no marker at all before this
    ("never", False),
    # uncertainty is a THIRD answer, not a yes and not a no
    ("I am not sure", None), ("not really sure", None), ("I don't know", None),
    ("hard to say", None), ("no idea", None), ("I cannot decide", None),
    # whichever marker comes first still wins
    ("yes but not now", True), ("no, actually yes", False),
    ("yes, I am not sure but yes", True),
    # nothing to read
    ("", None), ("purple", None), (None, None),
]


@pytest.mark.parametrize("reply,expected", YES_NO)
def test_reading_her_answer(reply, expected):
    assert app._read_yes_no(reply) is expected


def test_not_sure_is_never_read_as_yes():
    """The regression this was written for.

    "sure" is inside "not sure". The affirmative matched it, nothing in the
    negative pattern covered it, and it returned a clean True -- opening a
    canvas on the one answer that most clearly was not consent.
    """
    for hedge in ("I am not sure", "not really sure", "I'm not sure about it",
                  "I don't know", "no idea", "hard to say"):
        assert app._read_yes_no(hedge) is None, hedge


def test_a_hedge_beats_the_shorter_marker_inside_it():
    """"i don't know" starts where "i don't" starts and "no idea" where "no"
    starts, so they tie. The more specific reading is what she said."""
    assert app._read_yes_no("I don't know") is None
    assert app._read_yes_no("no idea") is None
    assert app._read_yes_no("not really sure") is None
    # but a plain refusal is still a refusal
    assert app._read_yes_no("I don't want to") is False
    assert app._read_yes_no("no") is False


# ------------------------------------------------------- is she finished?
@pytest.mark.parametrize("reply,expected", [
    ("FINISHED", True), ("finished", True), ("FINISHED.", True),
    ("I am finished", True), ("The picture is finished", True),
    ("I think it is finished now", True), ("done", True), ("I am done", True),
    # the ones that matter: stopping her early would end a painting she is
    # still making
    ("I have not finished", False), ("not finished yet", False),
    ("unfinished", False), ("", False),
])
def test_reading_whether_she_is_finished(reply, expected):
    assert bool(app._says_finished(reply)) is expected


# --------------------------------------------------- what does she want painted
def test_strokes_are_read_out_of_how_she_actually_writes(tmp_path):
    """End to end: her reply -> _strokes_in -> _parse_stroke.

    She writes markdown -- bold, backticks, numbered and bulleted lists -- and
    quotes her hex values. Every one of these must reach the canvas.
    """
    import json
    state = tmp_path / "canvas.json"
    state.write_text(json.dumps({
        "open": True, "width": 512, "height": 512, "title": "t",
        "background": "white", "strokes": [], "opened_ts": 0.0}), encoding="utf-8")
    old, brush._STATE = brush._STATE, str(state)
    try:
        cases = [
            ("**EXECUTE_TOOL: brush.py | stroke dot 10 10 5 teal**", "teal"),
            ("`EXECUTE_TOOL: brush.py | stroke dot 10 10 5 teal`", "teal"),
            ('EXECUTE_TOOL: brush.py | stroke dot 10 10 5 "#FFD700"', "#FFD700"),
            ("1. EXECUTE_TOOL: brush.py | stroke dot 10 10 5 teal", "teal"),
            ("- EXECUTE_TOOL: brush.py | stroke dot 10 10 5 teal", "teal"),
            ("EXECUTE_TOOL: brush.py | stroke curve 1 2 3 4 5 6 dark sea green",
             "darkseagreen"),
        ]
        for reply, colour in cases:
            cmds = app._strokes_in(reply)
            assert cmds, "no stroke found in {!r}".format(reply)
            assert brush._parse_stroke(list(cmds[0]))["colour"] == colour, reply
    finally:
        brush._STATE = old


def test_only_strokes_are_taken_as_strokes():
    """`look` and `save` are not marks. Reading them as strokes would paint
    something she never asked for."""
    assert app._strokes_in("EXECUTE_TOOL: brush.py | look") == []
    assert app._strokes_in("EXECUTE_TOOL: brush.py | save") == []
    assert app._strokes_in("I am thinking about what to paint") == []


def test_several_strokes_in_one_reply_are_all_taken():
    reply = ("EXECUTE_TOOL: brush.py | stroke dot 10 10 5 teal\n"
             "EXECUTE_TOOL: brush.py | stroke line 1 2 3 4 navy")
    got = app._strokes_in(reply)
    assert [c[0] for c in got] == ["dot", "line"]


# ------------------------------------------------ is the reply even hers?
def test_a_stand_in_is_never_taken_as_something_she_said():
    """Three ways llm.py answers when she could not.

    llm.OFFLINE_REPLY was missing from this guard until 2026-09-01, so
    "I lost that thought. Say it again?" counted as her own words. The guard
    gates three decisions in app.py, and the worst is lipsync -- its own
    docstring says moving her mouth with words she did not say is a lie about
    her.
    """
    import llm
    for stand_in in ("[CACHED - API offline] yes",
                     "[CACHED — local model miss] yes",
                     "Cognitive error: neural link severed.",
                     llm.OFFLINE_REPLY,
                     "   " + llm.OFFLINE_REPLY,
                     "", None):
        assert app._reply_is_hers(stand_in) is False, repr(stand_in)


def test_her_own_words_are_still_hers():
    for real in ("yes", "no", "I would like to paint the sea",
                 "I am not sure", "FINISHED"):
        assert app._reply_is_hers(real) is True, real


def test_the_offline_reply_is_imported_not_copied():
    """A second copy of the list is how the third string came to be missing
    from one of them. The guard must track llm, not a literal beside it."""
    import llm
    assert app._reply_is_hers(llm.OFFLINE_REPLY) is False


# --------------------------------- one definition, shared by every caller
def test_llm_names_every_stand_in_it_can_return():
    """The list lives beside the strings it tests for.

    Three call sites each kept their own copy and every copy was missing
    something: app.py's lacked OFFLINE_REPLY, and acceptance.py's and
    dream.py's lacked both [CACHED and OFFLINE_REPLY.
    """
    import llm
    for s in ("[CACHED - API offline] yes",
              "[CACHED — local model miss] keep it",
              "Cognitive error: neural link severed.",
              llm.OFFLINE_REPLY, "  " + llm.OFFLINE_REPLY, "", None):
        assert llm.is_stand_in(s) is True, repr(s)
    for s in ("yes", "KEEP -- the words still fit",
              "I am someone who paints now.", "FINISHED"):
        assert llm.is_stand_in(s) is False, repr(s)


def test_the_charter_refuses_a_stand_in():
    """dream.py writes a non-KEEP reply into her charter -- the file read at
    the start of every thought. "[CACHED ...]" and OFFLINE_REPLY contain
    neither "Cognitive error" nor "neural link", so both reached that path."""
    import llm
    import dream
    for s in ("[CACHED - API offline] I am someone else now",
              llm.OFFLINE_REPLY):
        assert dream._llm_stand_in(s) is True, repr(s)
    assert dream._llm_stand_in("KEEP") is False


def test_her_integration_note_refuses_a_stand_in():
    import llm
    import acceptance
    for s in ("[CACHED - API offline] NOTICE: nothing", llm.OFFLINE_REPLY):
        assert acceptance._llm_stand_in(s) is True, repr(s)
    assert acceptance._llm_stand_in("NOTICE: I am tired. ADVISE: rest.") is False


def test_every_caller_agrees_with_llm():
    """Four sites, one answer. Divergence here is how this bug happened."""
    import llm
    import acceptance
    import dream
    for s in ("[CACHED - x] y", llm.OFFLINE_REPLY,
              "Cognitive error: neural link severed.",
              "yes", "I would like to paint"):
        expected = llm.is_stand_in(s)
        assert acceptance._llm_stand_in(s) is expected, s
        assert dream._llm_stand_in(s) is expected, s
        assert app._reply_is_hers(s) is (not expected), s


# ------------------------------------------- she is told what she has
def test_the_question_names_the_brush_before_asking():
    """On 2026-09-01 the bare question got "no" three times, and asked why she
    said "I don't have brushes." Nothing in her prompt said otherwise."""
    import inspect
    src = inspect.getsource(app.api_brush_ask)
    assert "easel_invitation(" in src
    # 2026-09-16: the invitation is built by easel_invitation(), true to the choice stage; it still names the
    # canvas and the brush, and is still a yes/no question read by the same parser
    q = app.easel_invitation(False)
    assert "canvas" in q and "brush" in q
    assert "Answer with just" in q


def test_the_question_is_in_the_askers_voice_not_hers():
    """It is pushed to the dashboard as the user's message and put to her by
    _ask_her. In first person -- "I have a brush" -- it read as whoever
    pressed the button claiming to own one. Second person, from the asker."""
    import inspect
    src = inspect.getsource(app.api_brush_ask)
    assert "I have a brush" not in src


def test_the_question_says_who_is_asking():
    """She was never told. _ask_her passed no speaker, so the "Talking to me:"
    line was skipped and the question arrived from nobody; on the dashboard
    the user side has no name tag, so it looked like Jasper typing."""
    import inspect
    src = inspect.getsource(app.api_brush_ask)
    assert 'speaker=_asker' in src
    assert '"[easel] " + q1' in src
    assert '"[easel] " + q2' in src
    sig = inspect.signature(app._ask_her)
    assert "speaker" in sig.parameters


def test_ask_her_forwards_the_speaker(monkeypatch):
    seen = {}

    class _Brain:
        def think(self, q, speaker=""):
            seen["q"], seen["speaker"] = q, speaker
            return "yes", ""
    monkeypatch.setattr(app, "brain", _Brain())
    a, busy = app._ask_her("Do you want to paint?", speaker="the easel")
    assert (a, busy) == ("yes", False)
    assert seen["speaker"] == "the easel"


def test_paint_is_a_function_she_can_see():
    """The listing chat actually gets is Registry.manual(). It had fifteen
    functions and no brush -- which is why she reached for grep_code and
    search_web instead."""
    import calling
    reg = calling.Registry()
    reg.add(calling.Tool("paint", lambda subject="": "",
                         {"subject": "what I want to paint"},
                         "open my easel and paint it myself"))
    reg.add(calling.Tool("grep_code", lambda pattern="", glob="": "",
                         {"pattern": "p", "glob": "g"}, "search my own source"))
    m = reg.manual()
    assert "paint(subject) -- open my easel" in m
    # argument names are printed now -- she guessed "query" for grep_code
    assert "grep_code(pattern, glob)" in m


def test_the_real_registry_has_paint():
    """Not a synthetic registry: the one brain.py builds."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, "brain.py"), encoding="utf-8") as fh:
        src = fh.read()
    start = src.index("def _build_registry")
    body = src[start:start + 20000]
    assert '_add("paint"' in body
    assert "/api/brush/paint" in body
    assert '"subject": "what I want to paint' in body, "she supplies the subject"


# ------------------------------------------- her CALLs actually parse now
HER_CALLS_TONIGHT = [
    '**CALL: {"fn": "grep_code", "args": { "query": ["canvas|brush|crayon"] }}**',
    '*(Call: {"fn": "search_web", "args": {"query": "how to create AI paint tools in Python"}})*',
]


def test_her_calls_from_tonight_parse():
    """Both silently did nothing -- [DID] nothing, twice. Markdown bold,
    parentheses, and a lowercase Call all defeated a case-sensitive
    whole-line regex."""
    import json
    import calling
    for line in HER_CALLS_TONIGHT:
        m = calling._CALL_RE.search(line)
        assert m, "did not match: " + line
        body = json.loads(m.group(1))
        assert body["fn"] in ("grep_code", "search_web")


def test_a_plain_call_still_parses_and_a_broken_one_still_fails():
    """Forgive how it is written, never what is missing."""
    import json
    import calling
    m = calling._CALL_RE.search('CALL: {"fn": "paint", "args": {"subject": "a storm"}}')
    assert m and json.loads(m.group(1))["fn"] == "paint"
    # decoration off, body intact
    m = calling._CALL_RE.search('`call: {"fn": "paint", "args": {}}`')
    assert m and json.loads(m.group(1))["fn"] == "paint"
    # not JSON: the regex may match the braces, but the body must not load
    m = calling._CALL_RE.search("CALL: {this is not json}")
    if m:
        with pytest.raises(Exception):
            json.loads(m.group(1))
    # prose that mentions the word is not a call
    assert calling._CALL_RE.search("I could call something here") is None


# ------------------------------------------- the paint endpoint
@pytest.fixture
def client(monkeypatch):
    """Flask test client with the heavy parts stubbed. Nothing here may touch
    her real canvas, her easel file, or the model."""
    import brush_state
    monkeypatch.setattr(app, "_ensure_astra", lambda: None)
    monkeypatch.setattr(brush_state, "offer", lambda: None)
    monkeypatch.setattr(brush_state, "withdraw", lambda: None)
    app.app.config["TESTING"] = True
    return app.app.test_client()


def test_paint_refuses_without_a_subject(client, monkeypatch):
    import brush_state
    monkeypatch.setattr(brush_state, "canvas", lambda: None)
    r = client.post("/api/brush/paint", json={})
    assert r.status_code == 400
    assert r.get_json()["error"] == "no subject"


def test_paint_opens_a_canvas_for_her_subject(client, monkeypatch):
    """She names it. Nobody else does."""
    import brush_state
    monkeypatch.setattr(brush_state, "canvas", lambda: None)
    seen = {}

    def fake_open(title):
        seen["title"] = title
        return {"subject": title, "requested": title, "adopted": True,
                "open": True, "painting": True, "tool": ""}
    monkeypatch.setattr(app, "_open_and_paint", fake_open)
    r = client.post("/api/brush/paint", json={"subject": "  a storm   over water "})
    assert r.status_code == 200
    assert seen["title"] == "a storm over water"
    assert r.get_json()["painting"] is True


def test_paint_resumes_rather_than_recaptioning_work_on_the_easel(client,
                                                                   monkeypatch):
    import brush_state
    import threading
    monkeypatch.setattr(brush_state, "canvas", lambda: {
        "open": True, "title": "her first idea", "strokes": [{"shape": "dot"}]})
    monkeypatch.setattr(app, "_open_and_paint",
                        lambda t: pytest.fail("must not open a new canvas"))
    ran = threading.Event()
    monkeypatch.setattr(app, "_paint_until_finished", lambda t: ran.set())
    r = client.post("/api/brush/paint", json={"subject": "a second idea"})
    assert r.status_code == 200
    j = r.get_json()
    assert j["resumed"] is True and j["subject"] == "her first idea"
    assert ran.wait(2.0), "painting did not resume on a thread"


def test_open_and_paint_starts_painting_on_a_thread(monkeypatch):
    """The helper the yes-path and the endpoint share."""
    import subprocess
    import threading
    import brush_state
    offered = {"n": 0}
    monkeypatch.setattr(brush_state, "offer",
                        lambda: offered.__setitem__("n", offered["n"] + 1))
    monkeypatch.setattr(brush_state, "canvas",
                        lambda: {"open": True, "title": "a storm", "strokes": []})

    class _Done:
        returncode, stdout, stderr = 0, "Canvas open", ""
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: _Done())
    painted = threading.Event()
    got = {}

    def fake_paint(title):
        got["title"] = title
        painted.set()
    monkeypatch.setattr(app, "_paint_until_finished", fake_paint)

    res = app._open_and_paint("a storm")
    assert res["open"] is True and res["adopted"] is True
    assert res["subject"] == "a storm"
    assert offered["n"] == 1, "the easel must be offered"
    assert painted.wait(2.0), "painting did not start on a thread"
    assert got["title"] == "a storm"
