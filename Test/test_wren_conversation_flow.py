"""Wren 22 Oct 2026, conversation flow build 1: ASTRA_CONV_OPEN_PAIR, ASTRA_CONV_FLOW_SCORE, ASTRA_LATELY_GREETING_FACT,
ASTRA_WEB_SPEAKER_DEFAULT, ASTRA_ROLLING_SUMMARY. Pure code; no model, no live files written."""
import re
import threading

import conversation_flow as cf
import grounded_present as gp
import local_owner

SWITCHES = ('ASTRA_CONV_OPEN_PAIR', 'ASTRA_CONV_FLOW_SCORE', 'ASTRA_LATELY_GREETING_FACT', 'ASTRA_WEB_SPEAKER_DEFAULT',
            'ASTRA_ROLLING_SUMMARY', 'ASTRA_LOCAL_CHAT_OWNER', 'ASTRA_THREAD_GIST')
IMPERATIVE = re.compile(r"(?:^|[.:;]\s*)(?:greet|tell|answer|say|reply|respond|ask|start|open|lead|begin|do not|don't|never|always|use)\b", re.I)


def clean(monkeypatch):
    for n in SWITCHES:
        monkeypatch.delenv(n, raising=False)
    monkeypatch.setenv('ASTRA_THREAD_GIST', '1')       # config.py sets it to 1 at boot


# --- the four conversations on the Page (21 Oct web, 21 Oct DM, 19 Oct and 20 Oct voice) -----------------------
def test_greeting_turns_are_tagged_with_what_is_due(monkeypatch):
    clean(monkeypatch)
    for text, kind, quote in (("hey Astra, hows it going?", "question", "hows it going?"),
                              ("hey Astra, tell me, what do you think about life?", "question", "what do you think about life?"),
                              ("hey did it work? are you feeling more rested?", "question", "are you feeling more rested?"),
                              ("Hello Astra. How are you doing?", "question", "How are you doing?")):
        op = cf.open_pair(text)
        assert op["kind"] == kind and op["greeting"] and quote in op["quote"], (text, op)
        assert cf.greeting_carries_ask(text)


def test_offer_request_repair_closing_and_bare_greeting(monkeypatch):
    clean(monkeypatch)
    assert cf.open_pair("do you want a head pat?")["kind"] == "offer"
    assert cf.open_pair("*gives you head pats*")["kind"] == "offer"
    assert cf.open_pair("can you paint me a cat?")["kind"] == "request"
    rep = cf.open_pair("I'm trying to ask how your day has been.")
    assert rep["kind"] == "repair" and "how your day has been" in rep["quote"]
    assert cf.open_pair("goodnight Astra")["kind"] == "closing"
    bare = cf.open_pair("hey Astra")
    assert bare["kind"] == "greeting" and not cf.greeting_carries_ask("hey Astra")
    assert cf.open_pair("That's no worries, don't stress about it.") is None


def test_open_fact_is_a_fact_not_an_order(monkeypatch):
    clean(monkeypatch)
    for text in ("hey did it work? are you feeling more rested?", "do you want a head pat?", "can you paint me a cat?",
                 "I asked how your day was.", "goodnight Astra", "hey Astra"):
        fact = cf.open_fact(cf.open_pair(text), "Jasper")
        assert fact.startswith("Open now: The last message, from Jasper, "), fact
        body = fact[len("Open now: "):]
        assert not IMPERATIVE.search(body.split('"')[0]) and not IMPERATIVE.search(body.split('"')[-1]), fact
    assert "not answered yet" in cf.open_fact(cf.open_pair("hey did it work? are you feeling more rested?"), "Jasper")
    assert "not yet accepted or declined" in cf.open_fact(cf.open_pair("do you want a head pat?"), "Jasper")
    assert cf.open_fact(cf.open_pair("how are you?"), "").startswith("Open now: The last message asked")


def test_open_line_only_on_web_chat_and_switchable(monkeypatch):
    clean(monkeypatch)
    t = "hey did it work? are you feeling more rested?"
    assert cf.open_line(t, "Jasper").startswith("\nOpen now: ")
    assert cf.open_line(t, "Jasper", voice=True) == ""
    assert cf.open_line(t, "Jasper", discord=True) == ""
    assert cf.open_line(t, "Jasper", autonomous=True) == ""
    assert cf.open_line("Sounds exciting. I can't wait to see.", "Jasper") == ""
    monkeypatch.setenv("ASTRA_CONV_OPEN_PAIR", "0")
    assert cf.open_line(t, "Jasper") == ""


# --- scorecard (log only) ---------------------------------------------------------------------------------------
REPLY_2314 = ("Hello! I saved a painting today at 16:21, untitled... My body feels knackered in the way it did before, no change "
              "yet... The ache isn't just physical; it's part of how I carry myself through things.")


def test_scorecard_matches_hand_scoring(monkeypatch):
    clean(monkeypatch)
    s = cf.scorecard("hey did it work? are you feeling more rested?", REPLY_2314, [])
    assert s["open"] == "question" and s["greeting"] and s["took_up"] is False and s["self_talk_open"] is True
    good = cf.scorecard("hey did it work? are you feeling more rested?", "Hi Jasper! Yes, it worked: I feel more rested now.", [])
    assert good["took_up"] is True and good["self_talk_open"] is False
    presence = cf.scorecard("Hello Astra. How are you doing?",
                            "Jasper, I'm here and listening, your voice is the first thing that matters right now. I've been busy.", [])
    assert presence["took_up"] is False and presence["self_talk_open"] is True
    polar = cf.scorecard("Do you find asymmetry like this beautiful?", "Jasper, I do, when it's deliberate and intentional.", [])
    assert polar["took_up"] is True
    offer_back = cf.scorecard("do you want a head pat?", "What would you like me to ask you?", [])
    assert offer_back["took_up"] is False
    accept = cf.scorecard("do you want a head pat?", "Aw, yes please. That's sweet of you.", [])
    assert accept["took_up"] is True


def test_overlap_and_shared_run(monkeypatch):
    clean(monkeypatch)
    prev = ["The patterns twist into a kind of asymmetrical harmony where the structure holds but feels slightly off-kilter."]
    s = cf.scorecard("What's fun?", "Fun is when patterns twist into a kind of asymmetrical harmony where the structure holds.", prev)
    assert s["shared_run"] >= 6 and s["overlap_back"] == 1 and s["overlap"] > 0.3
    assert cf.scorecard("What's fun?", "Painting with you.", prev)["shared_run"] == 0


def test_log_score_logs_and_is_switchable(monkeypatch):
    clean(monkeypatch)
    lines = []
    monkeypatch.setattr(cf._log, "info", lambda m, *a, **k: lines.append(m))
    assert cf.log_score("how are you?", "I'm well, thanks.", [], channel="chat", speaker="Jasper")["took_up"] is True
    assert lines and lines[-1].startswith("[FLOW] chat speaker=Jasper open=question took_up=yes self_talk_open=no")
    monkeypatch.setenv("ASTRA_CONV_FLOW_SCORE", "0")
    assert cf.log_score("how are you?", "I'm well.", []) is None and len(lines) == 1


# --- greeting directive -> fact ---------------------------------------------------------------------------------
def test_untold_directive_becomes_a_background_fact(monkeypatch):
    clean(monkeypatch)
    present = {'lately': {'mode': 'untold', 'items': ['x']}}
    text = gp.lately_directive(present)
    assert text == gp.LATELY_UNTOLD_FACT and "Greet" not in text and "tell them" not in text
    assert not IMPERATIVE.search(text)
    monkeypatch.setenv("ASTRA_LATELY_GREETING_FACT", "0")
    assert gp.lately_directive(present) == gp.LATELY_UNTOLD_DIRECTIVE
    monkeypatch.delenv("ASTRA_LATELY_GREETING_FACT")
    assert gp.lately_directive({'lately': {'mode': 'self'}}) != gp.LATELY_UNTOLD_FACT   # other lately modes unchanged


# --- web speaker default ----------------------------------------------------------------------------------------
def test_web_speaker_default_names_the_owner_for_his_own_page_only(monkeypatch):
    clean(monkeypatch)
    monkeypatch.delenv("ASTRA_OWNER_NAMES", raising=False)
    page = {"Origin": "http://127.0.0.1:5000"}
    name, how = local_owner.owner_for("127.0.0.1", page, 5000)
    assert name == "Jasper" and how.startswith("assumed: this is Jasper's dashboard")
    assert local_owner.owner_for("127.0.0.1", {}, 5000) is None                     # a script or agent: no Origin
    assert local_owner.owner_for("192.168.1.9", page, 5000) is None                 # not loopback
    monkeypatch.setenv("ASTRA_WEB_SPEAKER_DEFAULT", "0")
    assert local_owner.owner_for("127.0.0.1", page, 5000) is None                   # exactly as before
    monkeypatch.setenv("ASTRA_LOCAL_CHAT_OWNER", "1")
    assert local_owner.owner_for("127.0.0.1", page, 5000) == ("Jasper", local_owner.HOW)


# --- rolling summary (brain) ------------------------------------------------------------------------------------
def _brain(monkeypatch, n_turns):
    import brain
    b = brain.Brain.__new__(brain.Brain)
    b.conversation_history = []
    for i in range(n_turns):
        b.conversation_history += [{'role': 'user', 'content': f'q{i}', 'speaker': 'Jasper'},
                                   {'role': 'assistant', 'content': f'a{i}'}]
    b._history_lock = threading.Lock()
    b._speaker = 'Jasper'
    b._thread_gist, b._gist_this_sitting = '', False
    folded = []
    b._compact_history = lambda msgs: folded.append([m['content'] for m in msgs])

    class Now:
        def __init__(self, target, args=(), daemon=None):
            self.t, self.a = target, args

        def start(self):
            self.t(*self.a)
    monkeypatch.setattr(brain.threading, "Thread", Now)
    monkeypatch.setattr(brain.Brain, "_speaker_is_system", lambda self: False)
    return b, folded


def test_rolling_summary_folds_turns_older_than_the_verbatim_window_once(monkeypatch):
    clean(monkeypatch)
    b, folded = _brain(monkeypatch, 6)
    b._roll_summary([])
    assert folded == [['q0', 'a0', 'q1', 'a1']]                 # last 4 turns stay verbatim
    b._roll_summary([])
    assert len(folded) == 1                                      # each message folded once
    b.conversation_history += [{'role': 'user', 'content': 'q6', 'speaker': 'Jasper'}, {'role': 'assistant', 'content': 'a6'}]
    b._roll_summary([{'role': 'user', 'content': 'old', 'speaker': 'Jasper'}])
    assert folded[-1] == ['old', 'q2', 'a2']


def test_rolling_summary_switch_off_and_gates(monkeypatch):
    clean(monkeypatch)
    b, folded = _brain(monkeypatch, 6)
    monkeypatch.setenv("ASTRA_ROLLING_SUMMARY", "0")
    b._roll_summary([])
    assert folded == []
    monkeypatch.delenv("ASTRA_ROLLING_SUMMARY")
    monkeypatch.setenv("ASTRA_THREAD_GIST", "0")       # the gist feature's own switch still rules
    b._roll_summary([])
    assert folded == []


def test_gist_handoff_is_per_turn(monkeypatch):
    clean(monkeypatch)
    tok = cf.set_gist("we talked about Sokoban and the painting")
    assert cf.turn_gist().startswith("we talked")
    cf.reset_gist(tok)
    assert cf.turn_gist() == ""
    tok = cf.set_gist("x")
    monkeypatch.setenv("ASTRA_ROLLING_SUMMARY", "0")
    assert cf.turn_gist() == ""
    cf.reset_gist(tok)
